#!/usr/bin/env python3
"""CG API Health - health_payload + config_payload + stats.
Centralized DB: this file MUST NOT call sqlite3.connect.
It reads through db_read from api_common, and only once per cache TTL.
Health is read only. It never writes to pool, never writes any test file,
never calls log_error. A failed check is status in JSON, not a new ERROR row.
English only in code, comments, logs.
"""
from __future__ import annotations
import os
import threading
import time
from pathlib import Path
from api_common import ROOT, CG_CFG, _pool_dir, _cap_gb, _db_path, DB, db_read

_CACHE = {
    "at_ns": 0,
    "db_ok": False,
    "db_files": 0,
    "db_error": "",
    "pool_ok": False,
    "pool_files": 0,
    "pool_total": 0,
    "data_writable": False,
    "data_error": "",
    "total_gb": 0,
    "folders": [],
    "last_scan": [],
}
_CACHE_LOCK = threading.Lock()
_CACHE_TTL_NS = 60 * 1000000000

def _pool_scan():
    """Scan pool once. Called only on cache refresh, never per request."""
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
        except Exception:
            pool_ok = False
    return pool_p, pool_ok, pool_files, pool_total

def _refresh_cache(force=False):
    """Refresh cached health numbers. At most once per TTL unless forced."""
    now_ns = time.time_ns()
    with _CACHE_LOCK:
        if not force and _CACHE["at_ns"] != 0 and (now_ns - _CACHE["at_ns"]) < _CACHE_TTL_NS:
            return dict(_CACHE)
        db = _db_path()
        db_ok = False
        db_files = 0
        db_error = ""
        if db is not None:
            try:
                rows = db_read("SELECT COUNT(*) FROM cg_files")
                if rows:
                    db_files = int(rows[0][0] or 0)
                    db_ok = True
            except Exception as e:
                db_error = str(e)
        else:
            db_error = "central.db not found"
        pool_p, pool_ok, pool_files, pool_total = _pool_scan()
        total_gb = round(pool_total / (1024 ** 3), 3) if pool_total else 0
        if total_gb == 0 and db_ok:
            try:
                rows = db_read("SELECT COALESCE(SUM(size),0) FROM cg_files")
                if rows:
                    total_gb = round((rows[0][0] or 0) / (1024 ** 3), 3)
            except Exception as e:
                if not db_error:
                    db_error = str(e)
        data_writable = False
        data_error = ""
        if pool_ok:
            try:
                data_writable = os.access(str(pool_p), os.W_OK)
            except Exception as e:
                data_error = str(e)
        else:
            data_error = "pool dir not found"
        folders = []
        scans = []
        if db_ok:
            try:
                folders = db_read(
                    'SELECT folder, COUNT(*), COALESCE(SUM(size),0), '
                    'SUM(status="CORRUPT" OR status="QUARANTINE") FROM cg_files GROUP BY folder'
                )
            except Exception:
                folders = []
            try:
                scans = db_read("SELECT * FROM scans ORDER BY id DESC LIMIT 1")
            except Exception:
                scans = []
        _CACHE["at_ns"] = now_ns
        _CACHE["db_ok"] = db_ok
        _CACHE["db_files"] = db_files
        _CACHE["db_error"] = db_error
        _CACHE["pool_ok"] = pool_ok
        _CACHE["pool_files"] = pool_files
        _CACHE["pool_total"] = pool_total
        _CACHE["data_writable"] = data_writable
        _CACHE["data_error"] = data_error
        _CACHE["total_gb"] = total_gb
        _CACHE["folders"] = folders
        _CACHE["last_scan"] = scans
        return dict(_CACHE)

def health_payload():
    snap = _refresh_cache()
    pool_p = _pool_dir()
    cap = _cap_gb()
    total_gb = snap["total_gb"]
    return {
        "connection": "ok",
        "version": os.environ.get("CG_VERSION", "3.0.0"),
        "db": {"ok": snap["db_ok"], "files": snap["db_files"], "error": snap["db_error"]},
        "data": {"ok": snap["pool_ok"], "writable": snap["data_writable"], "error": snap["data_error"]},
        "cache": {"ok": snap["pool_ok"], "writable": snap["data_writable"], "root": str(pool_p), "pool": str(pool_p)},
        "pool": {"ok": snap["pool_ok"], "writable": snap["data_writable"], "files": snap["pool_files"], "total_gb": total_gb, "root": str(pool_p), "error": snap["data_error"]},
        "blocked": (ROOT / "BLOCKED").exists(),
        "cap_gb": cap,
        "total_gb": total_gb,
        "cap_pct": round((total_gb / cap * 100), 1) if cap else 0,
        "time": time.time(),
    }

def config_payload():
    return {
        "version": os.environ.get("CG_VERSION", "3.0.0"),
        "cg_root": str(ROOT),
        "pool": str(_pool_dir()),
        "pool_dir": str(_pool_dir()),
        "cap_gb": _cap_gb(),
        "db_path": str(DB),
    }

def stats_payload():
    snap = _refresh_cache()
    pool_p = _pool_dir()
    return {"pool": {"files": snap["pool_files"], "total_bytes": snap["pool_total"], "root": str(pool_p)}, "folders": snap["folders"], "last_scan": snap["last_scan"]}

if __name__ == "__main__":
    print("DO NOT run this file directly. Run web/api.py only.", flush=True)
    raise SystemExit(2)
