#!/usr/bin/env python3
"""CG API Common - config + pool + DB + spec validation + token + rate limit.
Split from web/api.py v2.0.1, no logic stripped, no logic changed.
English only in code, comments, logs.
"""
from __future__ import annotations
import json
import os
import re
import sqlite3
import threading
import time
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

if __name__ == "__main__":
    print("DO NOT run this file directly. Run web/api.py only.", flush=True)
    raise SystemExit(2)

def log_error_v2(tool, std="", level="ERROR", message="", status="OPEN", error_code="", request_id="", stack=""):
    """Same as log_error, plus error_code / request_id / stack / time_ns INTEGER."""
    try:
        db = _db_path()
        if db is None:
            print(f"[CG-API] DB missing/0-byte, NOT creating new file: {message[:120]}", flush=True)
            return None
        now = time.time()
        con = sqlite3.connect(str(db), timeout=int(CG_CFG.get("db", {}).get("timeout_sec", 10)))
        try:
            con.execute(
                "INSERT INTO cg_errors (time, tool, std, level, message, status, error_code, request_id, stack, time_ns) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (now, tool, std, level, message, status, error_code, request_id, stack, time.time_ns()),
            )
            con.commit()
        finally:
            con.close()
    except Exception as e2:
        print(f"[CG-API] log_error_v2 failed: {e2} | original: {message[:120]}", flush=True)
    return None
