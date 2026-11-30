#!/usr/bin/env python3
"""cg-timing: shared timing for all CG tools. INTEGER ns only.

Rule: cg_timings stores INTEGER ns only. Never float seconds.
  start_ns, end_ns, duration_ns = INTEGER ns
  duration_s = INTEGER whole seconds (duration_ns // 1_000_000_000)
  No REAL / float anywhere.

Old DBs have duration_s REAL (from round(ns/1e9, 6)). log_timing()
migrates that table once: rebuild with duration_s INTEGER, copy old
rows with CAST(duration_s AS INTEGER), drop old, rename. After that,
all inserts are INTEGER.
"""
import sqlite3
import time
from pathlib import Path

def now_ns():
    return time.time_ns()

def _db_path():
    """Return live central.db path, relative to ROOT only."""
    try:
        _p = Path(__file__).resolve().parent
        while _p != _p.parent and not (_p / "config" / "cg-config.yaml").exists():
            _p = _p.parent
        root = _p
        cfg_file = root / "config" / "cg-config.yaml"
        if cfg_file.exists():
            try:
                import yaml as _yaml
                cfg = _yaml.safe_load(cfg_file.read_text()) or {}
                cfg_db = cfg.get("storage", {}).get("db_path", "")
                if cfg_db:
                    p = Path(cfg_db)
                    if p.is_absolute():
                        p = root / "db" / p.name
                    else:
                        p = root / p
                    if p.exists() and p.stat().st_size > 0:
                        return p
            except Exception:
                pass
        cand = root / "db" / "central.db"
        if cand.exists() and cand.stat().st_size > 0:
            return cand
        return cand
    except Exception:
        return Path("db") / "central.db"

def _ensure_schema(cur):
    cols = cur.execute("PRAGMA table_info(cg_timings)").fetchall()
    if not cols:
        cur.execute(
            "CREATE TABLE cg_timings ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "tool TEXT, operation TEXT, file TEXT, repo TEXT, "
            "start_ns INTEGER, end_ns INTEGER, "
            "duration_ns INTEGER, duration_s INTEGER, "
            "status TEXT, size INTEGER, note TEXT)"
        )
        return
    # cols: (cid, name, type, notnull, default, pk)
    col_type = {c[1]: (c[2] or "").upper() for c in cols}
    if col_type.get("duration_s") != "INTEGER":
        # Migrate: rebuild table with duration_s INTEGER, keep old rows.
        cur.execute(
            "CREATE TABLE cg_timings_new ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "tool TEXT, operation TEXT, file TEXT, repo TEXT, "
            "start_ns INTEGER, end_ns INTEGER, "
            "duration_ns INTEGER, duration_s INTEGER, "
            "status TEXT, size INTEGER, note TEXT)"
        )
        cur.execute(
            "INSERT INTO cg_timings_new "
            "(id, tool, operation, file, repo, start_ns, end_ns, "
            "duration_ns, duration_s, status, size, note) "
            "SELECT id, tool, operation, file, repo, "
            "CAST(start_ns AS INTEGER), CAST(end_ns AS INTEGER), "
            "CAST(duration_ns AS INTEGER), CAST(duration_s AS INTEGER), "
            "status, CAST(size AS INTEGER), note FROM cg_timings"
        )
        cur.execute("DROP TABLE cg_timings")
        cur.execute("ALTER TABLE cg_timings_new RENAME TO cg_timings")

def log_timing(tool, operation, fname, start_ns, end_ns, status, size=0, repo=""):
    dur_ns = int(end_ns - start_ns)
    dur_s = dur_ns // 1_000_000_000
    try:
        db = _db_path()
        if db is None or not db.exists() or db.stat().st_size == 0:
            return dur_s
        con = sqlite3.connect(str(db))
        cur = con.cursor()
        _ensure_schema(cur)
        cur.execute(
            "INSERT INTO cg_timings "
            "(tool, operation, file, repo, start_ns, end_ns, "
            "duration_ns, duration_s, status, size, note) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (tool, operation, fname, repo,
             int(start_ns), int(end_ns),
             dur_ns, dur_s, status, int(size), ""),
        )
        con.commit()
        con.close()
    except Exception:
        pass
    return dur_s
