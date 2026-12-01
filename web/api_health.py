#!/usr/bin/env python3
"""CG API Health - health_payload + config_payload + stats.
Split from web/api.py v2.0.1, no logic stripped.
Fix v2.1.0: health probe uses unique filename per request, not shared .write_probe.
Old shared name caused race: 10 threads write/delete same file, false ERROR pool dir.
Fix v2.1.0: probe failure is status, not ERROR. Read-only or missing pool
reports writable False + error string only, never log_error, never spam DB.
English only in code, comments, logs.
"""
from __future__ import annotations
import os
import sqlite3
import time
import uuid
from pathlib import Path
from api_common import ROOT, CG_CFG, _pool_dir, _cap_gb, _db_path, DB, log_error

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
            probe = pool_p / f".write_probe-{os.getpid()}-{uuid.uuid4().hex[:8]}"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            data_writable = True
        except OSError as e:
            data_error = str(e)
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
        "version": "2.1.0",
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
        "version": "2.1.0",
        "cg_root": str(ROOT),
        "pool": str(_pool_dir()),
        "pool_dir": str(_pool_dir()),
        "cap_gb": _cap_gb(),
        "db_path": str(DB),
    }

def stats_payload():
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
    return {"pool": {"files": pool_files, "total_bytes": pool_total, "root": str(pool_p)}, "folders": folders, "last_scan": scans}

if __name__ == "__main__":
    print("DO NOT run this file directly. Run web/api.py only.", flush=True)
    raise SystemExit(2)
