#!/usr/bin/env python3
"""cg-scheduler: one run per schedule, wrapper only.
Steps: backup DB + config, then run cg-custodian once.
All pool logic lives in cg-custodian.py, this file only orders it.
Log goes to central.db cg_actions only. No jsonl. Merged with custodian actions.
"""
import json
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
import time

def log_timing(tool, operation, fname, start_ns, end_ns, status, size=0, repo=""):
    # Delegate to shared cg_timing. INTEGER ns only, no REAL/float.
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).parent))
    from cg_timing import log_timing as _shared
    return _shared(tool, operation, fname, start_ns, end_ns, status, size, repo)

def _root():
    _p = Path(__file__).absolute().parent
    while _p != _p.parent and not (_p / "config" / "cg-config.yaml").exists():
        _p = _p.parent
    return _p

ROOT = _root()

def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    return {"cmd": " ".join(cmd), "returncode": r.returncode, "stdout": r.stdout.strip(), "stderr": r.stderr.strip()}

def main():
    t_start = time.time_ns()
    dry = "--dry-run" in sys.argv
    lock = ROOT / "logs" / "scheduler.lock"
    if lock.exists():
        print({"ok": False, "error": "scheduler already running, lock exists"})
        return 2
    lock.parent.mkdir(exist_ok=True)
    lock.write_text(datetime.now(timezone.utc).isoformat())
    try:
        ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        (ROOT / "backups").mkdir(exist_ok=True)
        db_path = ROOT / "db" / "central.db"
        if db_path.exists():
            shutil.copy(db_path, ROOT / "backups" / f"central.db.{ts}-scheduler.bak")
        cfg_path = ROOT / "config" / "cg-config.yaml"
        if cfg_path.exists():
            shutil.copy(cfg_path, ROOT / "backups" / f"cg-config.yaml.{ts}-scheduler.bak")
        mode = "--dry-run" if dry else "--apply"
        custodian = run([sys.executable, str(ROOT / "tools" / "cg-custodian.py"), mode])
        report = {"ok": True, "ts": ts, "mode": mode, "custodian": custodian}
        dur = log_timing("cg-scheduler", "scheduler_run", "pool", t_start, time.time_ns(), "OK", 0, "")
        report["duration_s"] = dur
        try:
            db = ROOT / "db" / "central.db"
            if db.exists() and db.stat().st_size > 0:
                con = sqlite3.connect(str(db), timeout=10)
                try:
                    con.execute(
                        "CREATE TABLE IF NOT EXISTS cg_actions (id INTEGER PRIMARY KEY AUTOINCREMENT, time REAL, tool TEXT, action TEXT, file TEXT, size INTEGER, mtime REAL, extra TEXT)"
                    )
                    con.execute(
                        "INSERT INTO cg_actions (time, tool, action, file, size, mtime, extra) VALUES (?,?,?,?,?,?,?)",
                        (time.time(), "cg-scheduler", "SCHEDULER_RUN", "pool", 0, 0.0, json.dumps(report)),
                    )
                    con.commit()
                finally:
                    con.close()
        except Exception:
            pass
        print(report)
        return 0
    finally:
        if lock.exists():
            lock.unlink()

if __name__ == "__main__":
    sys.exit(main())
