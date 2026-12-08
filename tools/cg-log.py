#!/usr/bin/env python3
"""
cg-log.py - CG error log writer, single place only: central.db cg_errors. (CG 3.1.0)

Language: English only (code, comments, logs).
Chat with the owner is Malay, code is English - for 【entity-GitHub¦canonical_name=GitHub】 / DockerHub.

Rules:
    1. Print for user to see + carbon-copy to DB. If DB is down, print only.
    2. Single place only: central.db, table cg_errors. No jsonl, no second file.
    3. Every function has try/except. log_error must NEVER crash its caller.
    4. One config file only: config/cg-config.yaml. No hardcode.
    5. DO NOT hardcode absolute mounts in PY. Use ROOT + relative paths.
    6. DO NOT create a new DB. If DB is missing / 0-byte, return None, print only.
    7. Timing is INTEGER ns only. Use time.time_ns(). No float seconds for timing.
       Column time is kept for backward compatibility only and is derived
       from time_ns. Column time_ns is the truth.
    8. log_error accepts error_code, request_id, stack, endpoint, method,
       duration_ns so API and CLI share one writer. No separate copy needed.

NOTE: Tools in this repo carry their own local log_error() copy on purpose,
because tools/ is not mounted inside the container. This file is the
canonical implementation for direct CLI use and for any caller that CAN
import it. Keep both copies in sync.
"""
import argparse
import sqlite3
import time
import traceback
from pathlib import Path

# Paths - resolve ROOT as folder containing config/cg-config.yaml
_p = Path(__file__).resolve().parent
while _p != _p.parent and not (_p / "config" / "cg-config.yaml").exists():
    _p = _p.parent
ROOT = _p
DB_DIR = ROOT / "db"
CONFIG_FILE = ROOT / "config" / "cg-config.yaml"

# Config - single YAML
try:
    import yaml as _yaml
    _CFG_PATH = CONFIG_FILE
    CG_CFG = _yaml.safe_load(_CFG_PATH.read_text()) or {} if _CFG_PATH.exists() else {}
except Exception:
    CG_CFG = {}
    _CFG_PATH = None

def _resolve_db():
    """Return live central.db path. code/central.db is LAST - it is a backup, not live DB."""
    try:
        candidates = []
        cfg_db = CG_CFG.get("storage", {}).get("db_path", "")
        if cfg_db:
            p = Path(cfg_db)
            if p.is_absolute():
                p = DB_DIR / p.name
            else:
                p = ROOT / p
            candidates.append(p)
        candidates.append(DB_DIR / "central.db")
        candidates.append(ROOT / "code" / "central.db")
        for cand in candidates:
            try:
                if cand.exists() and cand.stat().st_size > 0:
                    return cand
            except Exception:
                continue
        return None
    except Exception:
        return None

DB = _resolve_db()

def _db_ok(_db):
    try:
        return _db is not None and _db.exists() and _db.stat().st_size > 0
    except Exception:
        return False

def ensure_db():
    """Return open connection, or None if DB missing / 0-byte. Never create a new DB."""
    global DB
    try:
        if DB is None:
            DB = _resolve_db()
        if not _db_ok(DB):
            return None
        c = sqlite3.connect(str(DB), timeout=int(CG_CFG.get("db", {}).get("timeout_sec", 10)))
        try:
            c.execute(
                "CREATE TABLE IF NOT EXISTS cg_errors"
                "(id INTEGER PRIMARY KEY AUTOINCREMENT, time REAL, tool TEXT, std TEXT, "
                "level TEXT, message TEXT, status TEXT DEFAULT 'OPEN', "
                "error_code TEXT DEFAULT '', request_id TEXT DEFAULT '', stack TEXT DEFAULT '', "
                "time_ns INTEGER DEFAULT 0, endpoint TEXT DEFAULT '', method TEXT DEFAULT '', duration_ns INTEGER DEFAULT NULL)"
            )
            c.commit()
        except Exception:
            pass
        return c
    except Exception:
        return None

def log_error(tool, std="", level="ERROR", message="", status="OPEN", error_code="", request_id="", stack="", endpoint="", method="", duration_ns=None, time_ns=None):
    """Carbon-copy: print for user + write DB. If DB is down, print only. Never crash caller."""
    if time_ns is None:
        try:
            time_ns = time.time_ns()
        except Exception:
            time_ns = 0
    try:
        time_ns = int(time_ns)
    except Exception:
        time_ns = 0
    try:
        time_sec = time_ns / 1000000000
    except Exception:
        time_sec = 0.0
    if error_code is None:
        error_code = ""
    if request_id is None:
        request_id = ""
    if stack is None:
        stack = ""
    if endpoint is None:
        endpoint = ""
    if method is None:
        method = ""
    if duration_ns is not None:
        try:
            duration_ns = int(duration_ns)
        except Exception:
            duration_ns = None
    row = {"time": time_sec, "time_ns": time_ns, "tool": tool, "std": std, "level": level, "message": message, "status": status, "error_code": error_code, "request_id": request_id, "stack": stack, "endpoint": endpoint, "method": method, "duration_ns": duration_ns}
    try:
        c = ensure_db()
        if c is None:
            print(f"[CG-LOG] DB missing/0-byte, NOT creating new file: {message[:120]}", flush=True)
            return row
        try:
            c.execute(
                "INSERT INTO cg_errors(time, tool, std, level, message, status, error_code, request_id, stack, time_ns, endpoint, method, duration_ns) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (row["time"], tool, std, level, message, status, error_code, request_id, stack, time_ns, endpoint, method, duration_ns),
            )
            c.commit()
        finally:
            try:
                c.close()
            except Exception:
                pass
    except Exception as e2:
        print(f"[CG-LOG] DB WRITE FAILED, no fallback file: {e2} | row={row} | {traceback.format_exc()[:500]}", flush=True)
    return row

def log_info(tool, std="", message="", error_code="", request_id="", stack="", endpoint="", method="", duration_ns=None, time_ns=None):
    """INFO-level wrapper. Never crash caller."""
    try:
        return log_error(tool, std, "INFO", message, "INFO", error_code, request_id, stack, endpoint, method, duration_ns, time_ns)
    except Exception:
        try:
            fallback_ns = time.time_ns()
        except Exception:
            fallback_ns = 0
        return {"time": fallback_ns / 1000000000, "time_ns": fallback_ns, "tool": tool, "std": std, "level": "INFO", "message": message, "status": "INFO", "error_code": error_code, "request_id": request_id, "stack": stack, "endpoint": endpoint, "method": method, "duration_ns": duration_ns}

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--tool", required=True)
    ap.add_argument("--std", default="")
    ap.add_argument("--level", default="ERROR")
    ap.add_argument("--msg", required=True)
    ap.add_argument("--status", default="OPEN")
    ap.add_argument("--error-code", default="")
    ap.add_argument("--request-id", default="")
    ap.add_argument("--stack", default="")
    ap.add_argument("--endpoint", default="")
    ap.add_argument("--method", default="")
    ap.add_argument("--duration-ns", type=int, default=None)
    ap.add_argument("--time-ns", type=int, default=None)
    a = ap.parse_args()
    print(f"[{a.tool}] {a.level}: {a.msg}", flush=True)
    log_error(a.tool, a.std, a.level, a.msg, a.status, a.error_code, a.request_id, a.stack, a.endpoint, a.method, a.duration_ns, a.time_ns)
