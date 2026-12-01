#!/usr/bin/env python3
"""
Central Guardian - Web API (CG 2.0.1)

Language: English only (code, comments, logs, API messages).
Chat with the owner is Malay, code is English - for 【entity-GitHub¦canonical_name=GitHub】 / DockerHub.

Endpoints:
  GET  /                  -> web panel
  GET  /app.js            -> web panel JS
  GET  /api/health        -> DB + pool dir + cap + total (pool is source of truth)
  GET  /api/config        -> CG config for clients, ROOT + pool, version 2.0.1
  GET  /api/stats         -> pool counts + DB folders
  GET  /api/search?q=     -> search pool filenames first, then DB
  GET  /api/lookup?q=     -> lookup_one from cg-lookup V2, includes suggestions
  GET  /api/fetch-status?job_id= -> QUEUED / DOWNLOADING / READY / FAILED + ETA
  POST /api/scan          -> run custodian dry-run / pool verify
  POST /api/repair        -> run custodian repair
  POST /api/fetch         -> body JSON list ["NAME==VERSION", ...] -> job_id

CG 2.0.0 rules:
    - One pool, one guardian. Pool is 1 flat folder, no 8 buckets, no 5 tiers, no 2-digit folders.
    - Pool filename carries sha1, .pieces for >=10MB only. DB is light index only, rebuildable.
    - One config file only: config/cg-config.yaml, auto-reloaded (hot: cap, workers, timeout).
    - DO NOT hardcode host storage mounts in PY. Use ROOT + relative paths. No /central.
    - No .resolve(), use .absolute(). Preserve symlink path as-is.
    - Validate spec BEFORE queue. Invalid spec -> HTTP 400 INVALID_* , no download.
    - Dedup: same spec already QUEUED/DOWNLOADING -> return same job_id, no second download.
    - Dedup: wheel already in pool -> SKIP download, copy from pool.
    - Fetch delegates to tools/cg-fetch.py so S2 PyPI JSON -> Simple + pool save apply.
    - Every fetch attempt is recorded in downloads table (job_id, package, version, spec, error).
    - Every error is recorded in cg_errors table. No second log file.
"""
from pathlib import Path
import json
import os
import re
import sqlite3
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util as _ilu

# CG Queue (Batch 2a): persistent dedup. tools/cg-queue.py has a hyphen, load via importlib.
# LAZY load: must NOT run at import time, ROOT is not defined yet at this point in the file.
# Paths are derived from __file__ so this works before ROOT exists.
_CG_QUEUE = None
_CG_QUEUE_TRIED = False
def _get_cg_queue():
    global _CG_QUEUE, _CG_QUEUE_TRIED
    if _CG_QUEUE is not None:
        return _CG_QUEUE
    if _CG_QUEUE_TRIED:
        return None
    _CG_QUEUE_TRIED = True
    try:
        here = Path(__file__).absolute()
        cands = [
            here.parents[2] / "tools" / "cg-queue.py",
            here.parents[1] / "tools" / "cg-queue.py",
        ]
        for cand in cands:
            if cand.exists():
                spec = _ilu.spec_from_file_location("cg_queue", str(cand))
                mod = _ilu.module_from_spec(spec)
                spec.loader.exec_module(mod)
                _CG_QUEUE = mod
                print(f"[CG-API] cg-queue loaded from {cand}", flush=True)
                return mod
        print("[CG-API] cg-queue file not found in any candidate path, using in-memory dedup", flush=True)
    except Exception as _e:
        print(f"[CG-API] cg-queue load failed, falling back to in-memory dedup: {_e}", flush=True)
    return None
from urllib.parse import urlparse, parse_qs

# CG Lookup engine (Batch 2a+ + S3): single brain. api-search + api-lookup both use this, no duplicate logic.
_CG_LOOKUP = None
_CG_LOOKUP_TRIED = False
def _get_cg_lookup():
    global _CG_LOOKUP, _CG_LOOKUP_TRIED
    if _CG_LOOKUP is not None:
        return _CG_LOOKUP
    if _CG_LOOKUP_TRIED:
        return None
    _CG_LOOKUP_TRIED = True
    try:
        here = Path(__file__).absolute()
        cands = [here.parents[2] / "tools" / "cg-lookup.py", here.parents[1] / "tools" / "cg-lookup.py"]
        for cand in cands:
            if cand.exists():
                spec = _ilu.spec_from_file_location("cg_lookup", str(cand))
                mod = _ilu.module_from_spec(spec)
                spec.loader.exec_module(mod)
                _CG_LOOKUP = mod
                print(f"[CG-API] cg-lookup loaded from {cand}", flush=True)
                return mod
        print("[CG-API] cg-lookup not found, search falls back to LIKE", flush=True)
    except Exception as _e:
        print(f"[CG-API] cg-lookup load failed: {_e}", flush=True)
    return None

def _parse_single_word(q, lk):
    try:
        n, v = lk.parse_spec(q)
        if v is not None:
            return n, v
    except Exception:
        pass
    m = re.match(r"^(.+)-(\d+(?:\.\d+)*)$", q.strip())
    if m:
        return m.group(1), m.group(2)
    try:
        n, v = lk.parse_spec(q)
        return n, v
    except Exception:
        return q, None

# Paths - find ROOT as folder containing config/cg-config.yaml, no resolve()
_p = Path(__file__).absolute().parent
while _p != _p.parent and not (_p / "config" / "cg-config.yaml").exists():
    _p = _p.parent
ROOT = _p
WEB_DIR = Path(__file__).absolute().parent
APP_ROOT = Path(__file__).absolute().parents[1]
DB_DIR = ROOT / "db"
CONFIG_FILE = ROOT / "config" / "cg-config.yaml"

# Config - single YAML, auto-reload on change
try:
    import yaml as _yaml
except Exception:
    _yaml = None

_cfg_path = ROOT / "config" / "cg-config.yaml"
_cfg = {}
if _yaml is not None and _cfg_path.exists():
    try:
        _cfg = _yaml.safe_load(_cfg_path.read_text()) or {}
    except Exception:
        _cfg = {}
CG_CFG = _cfg
FETCH_MAX_WORKERS = int(_cfg.get("fetch", {}).get("workers", 2))
FETCH_TIMEOUT = int(_cfg.get("fetch", {}).get("timeout_per_wheel", 300))
_cfg_mtime = _cfg_path.stat().st_mtime if _cfg_path.exists() else 0

def _pool_dir():
    for cand in [Path("/pool"), ROOT.parent / "cg-cache" / "pool", ROOT / "cg-cache" / "pool", ROOT / "pool"]:
        if cand.exists():
            return cand
    return ROOT.parent / "cg-cache" / "pool"

def _cap_gb():
    try:
        pool_cfg = CG_CFG.get("pool", {}) or {}
        if "max_total_gb" in pool_cfg:
            return int(pool_cfg.get("max_total_gb", 200))
        return int(CG_CFG.get("storage", {}).get("cap_gb", 200))
    except Exception:
        return 200

POOL_DIR = _pool_dir()
WHEELS_DIR = POOL_DIR
CACHE_DIR = POOL_DIR

def _reload_config_if_changed():
    """Hot-reload cap, fetch workers, timeout. Port/host/db_path are COLD."""
    global CG_CFG, FETCH_MAX_WORKERS, FETCH_TIMEOUT, _cfg_mtime, POOL_DIR, WHEELS_DIR, CACHE_DIR
    try:
        if not _cfg_path.exists():
            return False
        m = _cfg_path.stat().st_mtime
        if m == _cfg_mtime:
            return False
        if _yaml is None:
            return False
        new_cfg = _yaml.safe_load(_cfg_path.read_text()) or {}
        old_port = CG_CFG.get("http", {}).get("port")
        _cfg_mtime = m
        CG_CFG = new_cfg
        FETCH_MAX_WORKERS = int(new_cfg.get("fetch", {}).get("workers", 2))
        FETCH_TIMEOUT = int(new_cfg.get("fetch", {}).get("timeout_per_wheel", 300))
        POOL_DIR = _pool_dir()
        WHEELS_DIR = POOL_DIR
        CACHE_DIR = POOL_DIR
        if new_cfg.get("http", {}).get("port") != old_port:
            print("[CG] YAML port changed, restart required for new port", flush=True)
        print(
            f"[CG] config auto-reloaded, fetch.workers={FETCH_MAX_WORKERS}, "
            f"cap_gb={_cap_gb()}",
            flush=True,
        )
        return True
    except Exception as e:
        print(f"[CG] config reload failed, using old config: {e}", flush=True)
        return False

def _db_path():
    """Return live central.db path, or None if missing / 0-byte."""
    candidates = []
    cfg_db = CG_CFG.get("storage", {}).get("db_path", "")
    if cfg_db:
        p = Path(cfg_db)
        if p.is_absolute():
            p = ROOT / "db" / p.name
        else:
            p = ROOT / p
        candidates.append(p)
    candidates.append(ROOT / "db" / "central.db")
    for cand in candidates:
        try:
            if cand.exists() and cand.stat().st_size > 0:
                return cand
        except Exception:
            continue
    return None

DB = _db_path() or (ROOT / "db" / "central.db")

def log_error(tool, std="", level="ERROR", message="", status="OPEN"):
    """Print + carbon-copy to cg_errors. If DB is down, print only."""
    try:
        db = _db_path()
        if db is None:
            print(f"[CG-API] DB missing/0-byte, NOT creating new file: {message[:120]}", flush=True)
            return None
        con = sqlite3.connect(str(db), timeout=int(CG_CFG.get("db", {}).get("timeout_sec", 10)))
        try:
            con.execute(
                "INSERT INTO cg_errors (time, tool, std, level, message, status) VALUES (?,?,?,?,?,?)",
                (time.time(), tool, std, level, message, status),
            )
            con.commit()
        finally:
            con.close()
    except Exception as e2:
        print(f"[CG-API] log_error failed: {e2} | original: {message[:120]}", flush=True)
    return None

def _record_download(job_id, package, version, spec, status, error_code="", error_msg=""):
    """Record one fetch attempt in downloads table. Best-effort, never crash fetch."""
    try:
        db = _db_path()
        if db is None:
            return
        con = sqlite3.connect(str(db), timeout=10)
        try:
            cols = [r[1] for r in con.execute("PRAGMA table_info(downloads)")]
            if "job_id" not in cols:
                return
            con.execute(
                "INSERT INTO downloads (job_id, package_name, version, spec, status, error_code, error_msg, time) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (job_id, package, version, spec, status, error_code, error_msg, time.time()),
            )
            con.commit()
        finally:
            con.close()
    except Exception:
        pass

PKG_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?$")
VER_RE = re.compile(r"^\d+(\.\d+)*([a-zA-Z0-9.+-]+)?$")

def parse_spec(spec):
    """
    Parse "NAME==VERSION".
    Returns (package, version, ok, error_code, error_msg).
    """
    if not isinstance(spec, str) or "==" not in spec:
        return None, None, False, "MISSING_SPEC", "Format must be NAME==VERSION"
    pkg, ver = spec.split("==", 1)
    pkg = pkg.strip()
    ver = ver.strip()
    if not pkg or not ver:
        return pkg, ver, False, "MISSING_SPEC", "Format must be NAME==VERSION, package or version is empty"
    if "/" in pkg or "\\" in pkg or ".." in pkg:
        return pkg, ver, False, "INVALID_PACKAGE", f"Package name contains path traversal: {pkg}"
    if not PKG_RE.match(pkg):
        return pkg, ver, False, "INVALID_PACKAGE", f"Invalid package name: {pkg}"
    if not VER_RE.match(ver):
        return pkg, ver, False, "INVALID_VERSION", f"Invalid version (not PEP440): {ver}"
    if len(pkg) > 200 or len(ver) > 100:
        return pkg, ver, False, "INVALID_SPEC", "Spec too long"
    return pkg, ver, True, "", ""

def validate_specs(specs):
    """Validate whole list. Returns (ok, error_code, error_msg, parsed_list)."""
    if not isinstance(specs, list) or not specs:
        return False, "MISSING_SPEC", "Body must be a non-empty list [\"NAME==VERSION\", ...]", []
    parsed = []
    for s in specs:
        pkg, ver, ok, code, msg = parse_spec(s)
        if not ok:
            return False, code, msg, []
        parsed.append((pkg, ver, s))
    return True, "", "", parsed

def health_payload():
    db = _db_path()
    db_ok = False
    db_files = 0
    db_error = ""
    if db is not None:
        try:
            con = sqlite3.connect(str(db))
            try:
                db_files = con.execute("SELECT COUNT(*) FROM cg_files").fetchone()[0]
                db_ok = True
            finally:
                con.close()
        except Exception as e:
            db_error = str(e)
    else:
        db_error = "central.db not found"
    pool_p = _pool_dir()
    pool_ok = pool_p.exists()
    pool_files = 0
    pool_total = 0
    if pool_ok:
        try:
            for f in pool_p.iterdir():
                if not f.is_file():
                    continue
                if f.name.endswith(".pieces") or f.name.endswith(".damaged"):
                    continue
                pool_files += 1
                try:
                    pool_total += f.stat().st_size
                except Exception:
                    pass
        except Exception as e:
            pool_ok = False
            db_error = str(e)
    data_ok = pool_ok
    data_writable = False
    data_error = ""
    if data_ok:
        try:
            probe = pool_p / ".write_probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            data_writable = True
        except OSError as e:
            data_error = str(e)
            print(f"[CG-API] ERROR pool dir: {e}", flush=True)
            log_error("cg-api", "", "ERROR", f"pool dir failed: {e}", "OPEN")
    else:
        data_error = "pool dir not found"
    blocked = (ROOT / "BLOCKED").exists()
    cap = _cap_gb()
    total_gb = round(pool_total / (1024 ** 3), 3) if pool_total else 0
    if total_gb == 0 and db_ok and db is not None:
        try:
            con = sqlite3.connect(str(db))
            try:
                row = con.execute("SELECT COALESCE(SUM(size),0) FROM cg_files").fetchone()[0]
                total_gb = round((row or 0) / (1024 ** 3), 3)
            finally:
                con.close()
        except Exception as e:
            print(f"[CG-API] ERROR status check: {e}", flush=True)
            log_error("cg-api", "", "ERROR", f"status check failed: {e}", "OPEN")
    return {
        "connection": "ok",
        "version": "2.0.1",
        "db": {"ok": db_ok, "files": db_files, "error": db_error},
        "data": {"ok": data_ok, "writable": data_writable, "error": data_error},
        "cache": {"ok": data_ok, "writable": data_writable, "root": str(pool_p), "pool": str(pool_p)},
        "pool": {"ok": data_ok, "writable": data_writable, "files": pool_files, "total_gb": total_gb, "root": str(pool_p), "error": data_error},
        "blocked": blocked,
        "cap_gb": cap,
        "total_gb": total_gb,
        "cap_pct": round((total_gb / cap * 100), 1) if cap else 0,
        "time": time.time(),
    }

def config_payload():
    return {
        "version": "2.0.1",
        "cg_root": str(ROOT),
        "pool": str(_pool_dir()),
        "pool_dir": str(_pool_dir()),
        "cap_gb": _cap_gb(),
        "db_path": str(DB),
    }

CG_API_TOKEN = os.environ.get("CG_API_TOKEN", "")

def _check_token(handler):
    try:
        client_ip = handler.client_address[0] if hasattr(handler, "client_address") else ""
    except Exception:
        client_ip = ""
    if CG_API_TOKEN:
        got = handler.headers.get("X-CG-Token", "")
        return got == CG_API_TOKEN
    return client_ip in ("127.0.0.1", "::1", "localhost")

_RATE_LIMIT = {}
_RATE_LOCK = threading.Lock()

def _check_rate_limit(handler, key, limit=30, window=60):
    try:
        ip = handler.client_address[0] if hasattr(handler, "client_address") else "unknown"
    except Exception:
        ip = "unknown"
    now = time.time()
    k = (ip, key)
    with _RATE_LOCK:
        lst = _RATE_LIMIT.get(k, [])
        lst = [x for x in lst if now - x < window]
        if len(lst) >= limit:
            _RATE_LIMIT[k] = lst
            return False
        lst.append(now)
        _RATE_LIMIT[k] = lst
        return True

_FETCH_JOBS = {}
_FETCH_LOCK = threading.Lock()
_FETCH_SEMAPHORE = threading.Semaphore(max(1, FETCH_MAX_WORKERS))
_SPEC_TO_JOB = {}

def _fetch_job_get(job_id):
    with _FETCH_LOCK:
        return dict(_FETCH_JOBS.get(job_id, {}))

def _fetch_job_set(job_id, **kw):
    with _FETCH_LOCK:
        _FETCH_JOBS.setdefault(job_id, {}).update(kw)

def _eta_for(job):
    """Simple ETA: remaining specs * 12s average (1 download ~10s at 135 Mbps for ~169 MB)."""
    total = int(job.get("total", 0))
    done = int(job.get("done", 0))
    remaining = max(0, total - done)
    eta_sec = remaining * 12
    if eta_sec == 0:
        return 0, "ready"
    if eta_sec < 60:
        return eta_sec, f"~{eta_sec}s"
    return eta_sec, f"~{eta_sec // 60}m {eta_sec % 60}s"

def _fetch_worker(job_id, specs):
    _fetch_job_set(job_id, status="DOWNLOADING", done=0, total=len(specs))
    fetch_py = ROOT / "tools" / "cg-fetch.py"
    if not fetch_py.exists():
        alt = APP_ROOT / "tools" / "cg-fetch.py"
        if alt.exists():
            fetch_py = alt
    DB_DIR.mkdir(parents=True, exist_ok=True)
    lock_path = DB_DIR / f".fetch-{job_id}.lock"
    try:
        lock_path.write_text("\n".join(specs) + "\n", encoding="utf-8")
    except Exception as e:
        _fetch_job_set(job_id, status="FAILED", error=str(e), done=0)
        return
    done = 0
    try:
        timeout = max(FETCH_TIMEOUT, 60) * max(1, len(specs))
        out = subprocess.run(
            ["python3", str(fetch_py), "--lock", str(lock_path), "--wheels", str(_pool_dir())],
            capture_output=True, text=True, timeout=timeout,
        )
        if out.returncode != 0:
            err = (out.stderr or out.stdout)[-500:]
            _fetch_job_set(job_id, status="FAILED", error=err, done=done)
            try:
                if _get_cg_queue() is not None:
                    _get_cg_queue().finish(job_id, "FAILED", err[:200])
            except Exception:
                pass
            for spec in specs:
                pkg, ver, _ok, _code, _msg = parse_spec(spec)
                _record_download(job_id, pkg, ver, spec, "FAILED", "CG_FETCH_FAILED", err[:500])
            log_error("cg-api", "", "ERROR", f"fetch FAILED via cg-fetch: {err[:200]}", "OPEN")
            return
        for spec in specs:
            pkg, ver, _ok, _code, _msg = parse_spec(spec)
            _record_download(job_id, pkg, ver, spec, "READY")
            done += 1
            _fetch_job_set(job_id, status="DOWNLOADING", done=done)
    except Exception as e:
        _fetch_job_set(job_id, status="FAILED", error=str(e), done=done)
        try:
            if _get_cg_queue() is not None:
                _get_cg_queue().finish(job_id, "FAILED", str(e)[:200])
        except Exception:
            pass
        for spec in specs:
            pkg, ver, _ok, _code, _msg = parse_spec(spec)
            _record_download(job_id, pkg, ver, spec, "FAILED", "FETCH_EXCEPTION", str(e)[:500])
        log_error("cg-api", "", "ERROR", f"fetch FAILED: {e}", "OPEN")
        return
    finally:
        try:
            lock_path.unlink()
        except Exception:
            pass
    _fetch_job_set(job_id, status="READY", done=done)
    try:
        if _get_cg_queue() is not None:
            _get_cg_queue().finish(job_id, "READY", "all specs fetched")
    except Exception:
        pass
    with _FETCH_LOCK:
        for s in specs:
            if _SPEC_TO_JOB.get(s) == job_id:
                del _SPEC_TO_JOB[s]

def _fetch_worker_guarded(job_id, specs):
    """Respect FETCH_MAX_WORKERS: extra jobs wait on semaphore, CG keeps running."""
    with _FETCH_SEMAPHORE:
        _fetch_worker(job_id, specs)

# HTTP handler - single public entrypoint. do_GET is routing only.
class H(BaseHTTPRequestHandler):
    def _send(self, obj, code=200):
        b = json.dumps(obj, indent=2).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _send_file(self, path, ctype):
        try:
            b = Path(path).read_bytes()
        except FileNotFoundError as e:
            print(f"[CG-API] ERROR static not found: {e}", flush=True)
            log_error("cg-api", "", "ERROR", f"static not found: {e}", "OPEN")
            return self._send({"error": "not found"}, 404)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _handle_root(self, u):
        return self._send_file(WEB_DIR / "index.html", "text/html; charset=utf-8")

    def _handle_app_js(self, u):
        return self._send_file(WEB_DIR / "app.js", "application/javascript; charset=utf-8")

    def _handle_health(self, u):
        return self._send(health_payload())

    def _handle_config(self, u):
        if not _check_token(self):
            return self._send({"error": "unauthorized, missing or invalid X-CG-Token", "error_code": "UNAUTHORIZED"}, 401)
        return self._send(config_payload())

    def _handle_stats(self, u):
        pool_p = _pool_dir()
        pool_files = 0
        pool_total = 0
        if pool_p.exists():
            try:
                for f in pool_p.iterdir():
                    if not f.is_file():
                        continue
                    if f.name.endswith(".pieces") or f.name.endswith(".damaged"):
                        continue
                    pool_files += 1
                    try:
                        pool_total += f.stat().st_size
                    except Exception:
                        pass
            except Exception:
                pass
        db = _db_path()
        folders = []
        scans = []
        if db is not None:
            try:
                con = sqlite3.connect(str(db))
                try:
                    folders = con.execute(
                        'SELECT folder, COUNT(*), COALESCE(SUM(size),0), '
                        'SUM(status="CORRUPT" OR status="QUARANTINE") FROM cg_files GROUP BY folder'
                    ).fetchall()
                    try:
                        scans = con.execute("SELECT * FROM scans ORDER BY id DESC LIMIT 1").fetchall()
                    except Exception:
                        scans = []
                finally:
                    con.close()
            except Exception:
                folders = []
        return self._send({"pool": {"files": pool_files, "total_bytes": pool_total, "root": str(pool_p)}, "folders": folders, "last_scan": scans})

    def _handle_lookup(self, u):
        if not _check_rate_limit(self, "lookup", 30, 60):
            return self._send({"error": "rate limit, too many requests", "error_code": "RATE_LIMIT"}, 429)
        qq = parse_qs(u.query)
        q = qq.get("q", [""])[0]
        imp = qq.get("import", [""])[0]
        scan = qq.get("scan", [""])[0]
        lk = _get_cg_lookup()
        if lk is None:
            return self._send({"error": "cg-lookup engine not found", "error_code": "LOOKUP_MISSING"}, 500)
        if imp:
            if imp == "cudnn":
                return self._send({"import": "cudnn", "found": False, "note": "cudnn is NOT a Python import. It is a C library inside nvidia-cudnn-cu12. Try: /api/lookup?q=nvidia-cudnn-cu12==9.19.0.56"})
            dist = lk.IMPORT_MAP.get(imp, imp)
            r = lk.lookup_one(dist, None)
            r["import"] = imp
            r["distribution"] = dist
            return self._send(r)
        if scan:
            imps = lk.extract_imports(scan)
            results = []
            for im in imps:
                dist = lk.IMPORT_MAP.get(im, im)
                rr = lk.lookup_one(dist, None)
                rr["import"] = im
                rr["distribution"] = dist
                results.append(rr)
            return self._send({"scan": scan, "imports": results})
        if not q:
            return self._send({"error": "missing q, e.g. /api/lookup?q=torch==2.11.0 or ?import=torch", "error_code": "BAD_SPEC"}, 400)
        if " " in q.strip() or "\t" in q:
            return self._send({"error": "q must be 1 word, no space. Use cudnn-9.19.0.56, not cudnn 9.19.0.56", "error_code": "BAD_SPEC"}, 400)
        name, ver = _parse_single_word(q, lk)
        r = lk.lookup_one(name, ver)
        return self._send(r)

    def _handle_search(self, u):
        if not _check_rate_limit(self, "search", 30, 60):
            return self._send({"error": "rate limit, too many requests", "error_code": "RATE_LIMIT"}, 429)
        q = parse_qs(u.query).get("q", [""])[0]
        exact_s = parse_qs(u.query).get("exact", ["true"])[0].lower()
        if not q.strip():
            return self._send({"error": "missing q, e.g. /api/search?q=torch", "error_code": "BAD_SPEC"}, 400)
        if " " in q.strip() or "\t" in q:
            return self._send({"error": "q must be 1 word, no space. Use cudnn-9.19.0.56, not cudnn 9.19.0.56", "error_code": "BAD_SPEC"}, 400)
        if exact_s not in ("true", "false"):
            return self._send({"error": "exact must be true or false", "error_code": "BAD_SPEC"}, 400)
        if exact_s == "false" and not _check_token(self):
            return self._send({"error": "unauthorized, exact=false needs X-CG-Token", "error_code": "UNAUTHORIZED"}, 401)
        pool_p = _pool_dir()
        pool_rows = []
        if pool_p.exists():
            try:
                ql = q.lower()
                for f in pool_p.iterdir():
                    if not f.is_file():
                        continue
                    if f.name.endswith(".pieces") or f.name.endswith(".damaged"):
                        continue
                    if ql in f.name.lower():
                        try:
                            sz = f.stat().st_size
                        except Exception:
                            sz = 0
                        pool_rows.append((str(f), "", sz, "OK"))
                        if len(pool_rows) >= 100:
                            break
            except Exception:
                pool_rows = []
        if exact_s == "false":
            return self._send(pool_rows[:100])
        lk = _get_cg_lookup()
        if lk is not None and q.strip():
            try:
                name, ver = _parse_single_word(q, lk)
                if ver is None:
                    if pool_rows:
                        return self._send(pool_rows)
                    r0 = lk.lookup_one(name, None)
                    if r0.get("suggestions"):
                        return self._send({"rows": [], "suggestions": r0.get("suggestions")})
                    return self._send([])
                r = lk.lookup_one(name, ver)
                if r.get("found"):
                    rows = [(f["path"], "", int(f["size_mb"] * 1024 * 1024), f["status"]) for f in r.get("files", [])]
                    return self._send(rows)
                if pool_rows:
                    return self._send(pool_rows)
                if r.get("suggestions"):
                    return self._send({"rows": [], "suggestions": r.get("suggestions")})
                return self._send([])
            except Exception:
                pass
        if pool_rows:
            return self._send(pool_rows)
        db = _db_path()
        if db is None:
            return self._send([])
        con = sqlite3.connect(str(db))
        try:
            rows = con.execute(
                "SELECT path, checksum AS sha256, size, status FROM cg_files WHERE path LIKE ? OR name LIKE ? OR original LIKE ? LIMIT 100",
                (f"%{q}%", f"%{q}%", f"%{q}%"),
            ).fetchall()
        finally:
            con.close()
        return self._send(rows)

    def _handle_queue(self, u):
        db = _db_path()
        if db is None:
            return self._send([])
        con = sqlite3.connect(str(db))
        try:
            try:
                rows = con.execute(
                    "SELECT job_id, specs, status, created_at, started_at, finished_at, owner, waiters, result "
                    "FROM cg_queue ORDER BY created_at DESC LIMIT 50"
                ).fetchall()
            except Exception:
                return self._send([])
            out = []
            for r in rows:
                try:
                    specs = json.loads(r[1] or "[]")
                except Exception:
                    specs = []
                out.append({"job_id": r[0], "specs": specs, "status": r[2],
                            "created_at": r[3], "started_at": r[4], "finished_at": r[5],
                            "owner": r[6], "waiters": r[7], "result": r[8]})
            return self._send(out)
        finally:
            con.close()

    def _handle_errors(self, u):
        db = _db_path()
        if db is None:
            return self._send([])
        con = sqlite3.connect(str(db))
        try:
            try:
                rows = con.execute(
                    "SELECT time, tool, std, level, message, status FROM cg_errors "
                    "ORDER BY time DESC LIMIT 50"
                ).fetchall()
            except Exception:
                return self._send([])
            return self._send([{"time": r[0], "tool": r[1], "std": r[2],
                                "level": r[3], "message": r[4], "status": r[5]} for r in rows])
        finally:
            con.close()

    def _handle_backups(self, u):
        try:
            raw = CG_CFG.get("backup", {}).get("dest_dir", "backups")
            cands = []
            if Path(raw).is_absolute():
                cands.append(Path(raw))
            else:
                cands.append(ROOT / raw)
            bdir = next((c for c in cands if c.exists()), cands[0])
            out = []
            if bdir.exists():
                for f in sorted(bdir.glob("cg-backup-*.tar.gz"), key=lambda x: x.stat().st_mtime, reverse=True)[:20]:
                    out.append({"name": f.name, "size_mb": round(f.stat().st_size / (1024 * 1024), 2),
                                "mtime": f.stat().st_mtime})
            return self._send(out)
        except Exception as e:
            return self._send({"error": str(e)[:200]}, 500)

    def _handle_fetch_status(self, u):
        job_id = parse_qs(u.query).get("job_id", [""])[0]
        job = _fetch_job_get(job_id)
        if not job:
            try:
                if _get_cg_queue() is not None:
                    _q = _get_cg_queue().status(job_id)
                    if _q:
                        return self._send({"job_id": job_id, "status": _q.get("status"), "total": len(__import__("json").loads(_q.get("specs") or "[]")), "done": 0, "specs": __import__("json").loads(_q.get("specs") or "[]"), "waiters": _q.get("waiters"), "dedup_via": "cg-queue", "eta_sec": 0, "eta_text": "queued"})
            except Exception:
                pass
            return self._send({"error": "job not found", "job_id": job_id}, 404)
        eta_sec, eta_text = _eta_for(job)
        return self._send({"job_id": job_id, **job, "eta_sec": eta_sec, "eta_text": eta_text})

    def do_GET(self):
        _reload_config_if_changed()
        u = urlparse(self.path)
        if u.path in ("/", "/index.html"):
            return self._handle_root(u)
        if u.path == "/app.js":
            return self._handle_app_js(u)
        if u.path in ("/favicon.ico", "/favicon.svg"):
            return self._send_file(WEB_DIR / "favicon.svg", "image/svg+xml")
        if u.path == "/api/health":
            return self._handle_health(u)
        if u.path == "/api/config":
            return self._handle_config(u)
        if u.path == "/api/stats":
            return self._handle_stats(u)
        if u.path == "/api/lookup":
            return self._handle_lookup(u)
        if u.path == "/api/search":
            return self._handle_search(u)
        if u.path == "/api/queue":
            return self._handle_queue(u)
        if u.path == "/api/errors":
            return self._handle_errors(u)
        if u.path == "/api/backups":
            return self._handle_backups(u)
        if u.path == "/api/fetch-status":
            return self._handle_fetch_status(u)
        if self.path not in ("/favicon.ico", "/favicon.svg"):
            log_error("cg-api", "", "ERROR", f"404 GET not found: {self.path}", "OPEN")
        return self._send({"error": "not found"}, 404)

    def do_POST(self):
        _reload_config_if_changed()
        if self.path in ("/api/scan", "/api/repair", "/api/fetch"):
            if not _check_token(self):
                return self._send({"error": "unauthorized, missing or invalid X-CG-Token", "error_code": "UNAUTHORIZED"}, 401)
        if self.path in ("/api/scan", "/api/repair"):
            cust = ROOT / "tools" / "cg-custodian.py"
            verify = ROOT / "tools" / "cg-pool-verify.py"
            if cust.exists():
                cmd = ["python3", str(cust)]
                if self.path == "/api/scan":
                    cmd.append("--dry-run")
            elif verify.exists():
                cmd = ["python3", str(verify)]
            else:
                return self._send({"error": "custodian / pool-verify not found", "error_code": "CUSTODIAN_MISSING"}, 500)
            out = subprocess.run(cmd, capture_output=True, text=True)
            return self._send({"stdout": out.stdout, "stderr": out.stderr, "returncode": out.returncode})
        if self.path == "/api/fetch":
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b"[]"
                specs = json.loads(body.decode() or "[]")
            except Exception as e:
                return self._send({"error": f"bad json: {e}", "error_code": "BAD_JSON"}, 400)
            ok, code, msg, _parsed = validate_specs(specs)
            if not ok:
                log_error("cg-api", "", "ERROR", f"{code}: {msg} | specs={str(specs)[:300]}", "OPEN")
                return self._send({"error": msg, "error_code": code}, 400)
            queue_job_id = None
            queue_is_new = True
            queue_status = "QUEUED"
            try:
                if _get_cg_queue() is not None:
                    queue_job_id, queue_is_new, queue_status = _get_cg_queue().enqueue(specs, owner="api/fetch")
            except Exception as _qe:
                print(f"[CG-API] queue enqueue failed, falling back: {_qe}", flush=True)
            if queue_job_id is not None and not queue_is_new:
                _qrow = None
                try:
                    _qrow = _get_cg_queue().status(queue_job_id) if _get_cg_queue() is not None else None
                except Exception:
                    _qrow = None
                _mem = _fetch_job_get(queue_job_id)
                if _mem:
                    eta_sec, eta_text = _eta_for(_mem)
                    return self._send({"job_id": queue_job_id, "status": _mem.get("status"), "total": _mem.get("total"), "done": _mem.get("done", 0), "specs": _mem.get("specs"), "dedup": True, "dedup_via": "cg-queue", "eta_sec": eta_sec, "eta_text": eta_text, "message": "Same spec set already queued, returning existing job_id"})
                return self._send({"job_id": queue_job_id, "status": queue_status, "total": len(specs), "done": 0, "specs": specs, "dedup": True, "dedup_via": "cg-queue", "message": "Same spec set already queued (persistent), returning existing job_id"})
            job_id = queue_job_id if queue_job_id is not None else f"fetch-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
            _fetch_job_set(job_id, status="QUEUED", done=0, total=len(specs), specs=specs)
            with _FETCH_LOCK:
                for s in specs:
                    _SPEC_TO_JOB[s] = job_id
            th = threading.Thread(target=_fetch_worker_guarded, args=(job_id, specs), daemon=True)
            th.start()
            return self._send({"job_id": job_id, "status": "QUEUED", "total": len(specs), "specs": specs})
        log_error("cg-api", "", "ERROR", f"404 POST not found: {self.path}", "OPEN")
        return self._send({"error": "not found"}, 404)

    def log_message(self, *a):
        pass

if __name__ == "__main__":
    port = int(os.environ.get("PORT", CG_CFG.get("http", {}).get("port", 8440)))
    host = os.environ.get("HOST", CG_CFG.get("http", {}).get("host", "127.0.0.1"))
    print(f"central-guardian web API on {host}:{port}", flush=True)
    ThreadingHTTPServer.request_queue_size = 1024
    ThreadingHTTPServer((host, port), H).serve_forever()
