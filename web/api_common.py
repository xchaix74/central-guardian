#!/usr/bin/env python3
"""CG API Common - config + pool + DB + spec validation + token + rate limit.
Centralized DB: this file is the ONLY place that opens central.db.
Other web files MUST NOT call sqlite3.connect directly.
They must use db_open / db_read / db_write_error / log_debug from here.
English only in code, comments, logs.
"""
from __future__ import annotations
import json
import os
import re
import sqlite3
import threading
import time
import traceback
import uuid
from contextlib import contextmanager
from pathlib import Path

_p = Path(__file__).absolute().parent
while _p != _p.parent and not (_p / "config" / "cg-config.yaml").exists():
    _p = _p.parent
ROOT = _p
WEB_DIR = Path(__file__).absolute().parent
APP_ROOT = Path(__file__).absolute().parents[1]
DB_DIR = ROOT / "db"
CONFIG_FILE = ROOT / "config" / "cg-config.yaml"

try:
    from masking import mask_text as _mask_text
except Exception:
    def _mask_text(x):
        return str(x or '')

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
try:
    from balloon import BalloonPool as _BalloonPool, balloon_limits_from_config as _balloon_limits
    _bl = _balloon_limits(_cfg)
    BALLOON = _BalloonPool(total_max=int(_bl.get("total_max", 8)))
    BALLOON_LIMITS = _bl
except Exception as _be:
    print(f"[CG] balloon init failed, using default 8: {_be}", flush=True)
    BALLOON = None
    BALLOON_LIMITS = {"total_max": 8, "normal_workers": 7, "balloon_total": 8}
try:
    from fairshare import FairShare as _FairShare
    FAIRSHARE = _FairShare(total_workers=int(BALLOON_LIMITS.get("total_max", 8)) if BALLOON is not None else 8)
except Exception as _fe:
    print(f"[CG] fairshare init failed: {_fe}", flush=True)
    FAIRSHARE = None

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
    global CG_CFG, FETCH_MAX_WORKERS, FETCH_TIMEOUT, _cfg_mtime, POOL_DIR, WHEELS_DIR, CACHE_DIR, BALLOON, BALLOON_LIMITS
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
        try:
            from balloon import balloon_limits_from_config as _bl2
            _bl_new = _bl2(new_cfg)
            if int(_bl_new.get("total_max", 8)) != int(BALLOON_LIMITS.get("total_max", 8)):
                from balloon import BalloonPool as _BP2
                BALLOON = _BP2(total_max=int(_bl_new.get("total_max", 8)))
                BALLOON_LIMITS = _bl_new
                print(f"[CG] balloon limits reloaded, total_max={_bl_new.get('total_max')}", flush=True)
        except Exception as _be2:
            print(f"[CG] balloon reload failed: {_be2}", flush=True)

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

def new_request_id():
    """New request id, 12 hex chars. One id follows one request from start to end."""
    return uuid.uuid4().hex[:12]

def _now_ns():
    """Current time as INTEGER nanoseconds. Never float seconds."""
    return time.time_ns()

def debug_enabled():
    """Debug toggle. Default False. Silence when False."""
    try:
        env = os.environ.get("CG_DEBUG", "")
        if env != "":
            return env.strip().lower() in ("1", "true", "yes", "on")
        dbg = CG_CFG.get("debug", {})
        if isinstance(dbg, bool):
            return dbg
        if isinstance(dbg, dict):
            return bool(dbg.get("enabled", False))
        return False
    except Exception:
        return False

def _build_stack(exc=None):
    """Build a masked stack trace. Never return empty for ERROR level."""
    try:
        if exc is not None:
            text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
            if text.strip():
                return _mask_text(text[-4000:])
        frames = traceback.extract_stack()[:-2]
        lines = []
        for f in frames[-12:]:
            lines.append(f"File {f.filename}, line {f.lineno}, in {f.name}: {f.line or ''}")
        text = "\n".join(lines)
        if text.strip():
            return _mask_text(text[-4000:])
        return _mask_text("stack unavailable - called outside exception and outside stack")
    except Exception:
        return _mask_text("stack build failed")

def _db_timeout_sec():
    try:
        return int(CG_CFG.get("db", {}).get("timeout_sec", 10))
    except Exception:
        return 10

def _ensure_schema(con):
    """Create cg_debug table and missing indexes. Best effort, never crash caller."""
    try:
        con.execute(
            "CREATE TABLE IF NOT EXISTS cg_debug ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "time REAL, time_ns INTEGER, request_id TEXT, tool TEXT, "
            "endpoint TEXT, method TEXT, message TEXT, "
            "start_ns INTEGER, end_ns INTEGER, duration_ns INTEGER)"
        )
        con.execute("CREATE INDEX IF NOT EXISTS idx_cg_debug_request ON cg_debug(request_id)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_cg_debug_time ON cg_debug(time_ns)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_cg_errors_error_code ON cg_errors(error_code)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_cg_errors_request ON cg_errors(request_id)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_cg_errors_endpoint ON cg_errors(endpoint)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_cg_errors_status_code ON cg_errors(status, error_code)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_cg_files_checksum ON cg_files(checksum)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_cg_files_path ON cg_files(path)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_cg_debug_endpoint ON cg_debug(endpoint)")
    except Exception:
        pass

@contextmanager
def db_open(mode="ro"):
    """Centralized DB open. ONLY place that calls sqlite3.connect in web code.

    mode ro = read only, rw = read write.
    Always closes in finally, even on error.
    Sets WAL + busy_timeout so readers do not block writer.
    """
    db = _db_path()
    if db is None:
        raise FileNotFoundError("central.db missing or 0-byte")
    if mode == "ro":
        uri = f"file:{db}?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=_db_timeout_sec(), check_same_thread=False)
    else:
        con = sqlite3.connect(str(db), timeout=_db_timeout_sec(), check_same_thread=False)
    try:
        try:
            con.execute("PRAGMA journal_mode=WAL")
        except Exception:
            pass
        try:
            con.execute(f"PRAGMA busy_timeout={int(_db_timeout_sec() * 1000)}")
        except Exception:
            pass
        try:
            con.execute("PRAGMA synchronous=NORMAL")
        except Exception:
            pass
        if mode == "rw":
            _ensure_schema(con)
        yield con
        if mode == "rw":
            try:
                con.commit()
            except Exception:
                pass
    finally:
        try:
            con.close()
        except Exception:
            pass

def db_read(sql, params=()):
    """Centralized read. Returns list of rows. Never crashes caller."""
    try:
        with db_open("ro") as con:
            return con.execute(sql, params).fetchall()
    except Exception:
        return []

def log_error(tool, std="", level="ERROR", message="", status="OPEN", error_code="", request_id="", stack="", exc=None, endpoint="", method="", client="", duration_ns=None, start_ns=None):
    """Write ONE error row to cg_errors. ERROR only. Never DEBUG here.

    Message is stored clean, without [req=...] prefix.
    request_id / endpoint / method / duration_ns / error_code live in own columns,
    so GROUP BY message gives true counts per cause.
    If DB is down, print only. Never call log_error from inside health check.
    """
    try:
        time_ns = _now_ns()
        if start_ns is not None:
            try:
                duration_ns = int(time_ns - int(start_ns))
            except Exception:
                pass
        if not request_id:
            request_id = new_request_id()
        if not error_code:
            if exc is not None:
                error_code = type(exc).__name__ or "EXCEPTION"
            elif level in ("ERROR", "CRITICAL"):
                error_code = "ERROR"
            else:
                error_code = level or "LOG"
        if level == "DEBUG":
            return request_id
        if not stack:
            stack = _build_stack(exc)
        try:
            clean_message = _mask_text(str(message or ""))
            stack = _mask_text(stack)
        except Exception:
            clean_message = "***"
            stack = "***"
        try:
            with db_open("rw") as con:
                cols = [r[1] for r in con.execute("PRAGMA table_info(cg_errors)")]
                if "time_ns" in cols:
                    con.execute(
                        "INSERT INTO cg_errors (time, tool, std, level, message, status, error_code, request_id, stack, time_ns, endpoint, method, duration_ns) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (time_ns / 1000000000.0, tool, std, level, clean_message, status, error_code, request_id, stack, int(time_ns), endpoint or "", method or "", int(duration_ns) if duration_ns is not None else None),
                    )
                else:
                    con.execute(
                        "INSERT INTO cg_errors (time, tool, std, level, message, status, error_code, request_id, stack) VALUES (?,?,?,?,?,?,?,?,?)",
                        (time_ns / 1000000000.0, tool, std, level, clean_message, status, error_code, request_id, stack),
                    )
        except Exception as e2:
            print(f"[CG-API] log_error failed: {e2} | original: {clean_message[:200]}", flush=True)
            print(f"[CG-API] stack: {stack[:500]}", flush=True)
        return request_id
    except Exception as e3:
        print(f"[CG-API] log_error fatal: {e3}", flush=True)
        return request_id or ""

def log_debug(tool, std="", message="", endpoint="", method="", client="", request_id="", duration_ns=None, start_ns=None):
    """Debug trace. Silence when debug=false. When debug=true, write ONE row at end to cg_debug.

    Never writes to cg_errors. Never writes start + end as 2 rows.
    Caller passes start_ns, this function writes one row with start_ns / end_ns / duration_ns.
    """
    try:
        if not debug_enabled():
            return request_id or ""
        end_ns = _now_ns()
        if start_ns is not None:
            try:
                duration_ns = int(end_ns - int(start_ns))
            except Exception:
                pass
        if not request_id:
            request_id = new_request_id()
        try:
            clean_message = _mask_text(str(message or ""))
        except Exception:
            clean_message = "***"
        try:
            with db_open("rw") as con:
                con.execute(
                    "INSERT INTO cg_debug (time, time_ns, request_id, tool, endpoint, method, message, start_ns, end_ns, duration_ns) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (end_ns / 1000000000.0, int(end_ns), request_id, tool, endpoint or "", method or "", clean_message, int(start_ns) if start_ns is not None else None, int(end_ns), int(duration_ns) if duration_ns is not None else None),
                )
        except Exception:
            pass
        return request_id
    except Exception:
        return request_id or ""

def _record_download(job_id, package, version, spec, status, error_code="", error_msg=""):
    """Record one fetch attempt in downloads table. Best-effort, never crash fetch."""
    try:
        with db_open("rw") as con:
            cols = [r[1] for r in con.execute("PRAGMA table_info(downloads)")]
            if "job_id" not in cols:
                return
            con.execute(
                "INSERT INTO downloads (job_id, package_name, version, spec, status, error_code, error_msg, time) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (job_id, package, version, spec, status, error_code, error_msg, time.time()),
            )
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

CG_API_TOKEN = os.environ.get("CG_API_TOKEN", "")

def _auth_enabled():
    try:
        return bool((CG_CFG.get("auth", {}) or {}).get("auth_enabled", False))
    except Exception:
        return False

def _client_token():
    try:
        tok = str((CG_CFG.get("auth", {}) or {}).get("client_token", "") or "")
        if tok:
            return tok
        return CG_API_TOKEN
    except Exception:
        return CG_API_TOKEN

def _check_token(handler):
    try:
        client_ip = handler.client_address[0] if hasattr(handler, "client_address") else ""
    except Exception:
        client_ip = ""
    if not _auth_enabled():
        return True
    want = _client_token()
    if not want:
        return False
    got = handler.headers.get("X-CG-Token", "")
    return got == want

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

if __name__ == "__main__":
    print("DO NOT run this file directly. Run web/api.py only.", flush=True)
    raise SystemExit(2)

