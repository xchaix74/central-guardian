#!/usr/bin/env python3
"""
Central Guardian - Health Check (CG 1.1)

Language: English only (code, comments, logs).
Chat with the owner is Malay, code is English - for GitHub / DockerHub.

One command, one report:
    API (http) + DB (cg_files table) + disk + cap + gate (BLOCKED) +
    janitor last run + queue (QUEUED/RUNNING) + recent errors.

Usage:
    python3 tools/cg-health.py
    python3 tools/cg-health.py --json
    python3 tools/cg-health.py --quiet   # exit code only, for cron / orchestrator

Exit codes: 0 = OK, 1 = WARN (cap high, janitor stale, queue stuck), 2 = FAIL (DB/API down, BLOCKED)
"""
import argparse
import json
import shutil
import sqlite3
import sys
import time
import traceback
import urllib.request
from pathlib import Path
try:
    sys.path.insert(0, str(Path(__file__).parent))
    from cg_timing import log_timing, now_ns
except Exception:
    import time as _time
    def now_ns():
        return _time.time_ns()
    def log_timing(tool, operation, fname, start_ns, end_ns, status, size=0, repo=""):
        return (end_ns - start_ns) // 1_000_000_000

_p = Path(__file__).resolve().parent
while _p != _p.parent and not (_p / "config" / "cg-config.yaml").exists():
    _p = _p.parent
ROOT = _p
DB_DIR = ROOT / "db"
CONFIG_FILE = ROOT / "config" / "cg-config.yaml"

try:
    import yaml as _yaml
    CG_CFG = _yaml.safe_load(CONFIG_FILE.read_text()) or {} if CONFIG_FILE.exists() else {}
except Exception:
    CG_CFG = {}

def _central_root():
    """Return central root, relative to ROOT only. Absolute config value is rejected."""
    try:
        raw = CG_CFG.get("storage", {}).get("central_root", "")
        if raw:
            p = Path(raw)
            if not p.is_absolute():
                cand = ROOT / p
                if cand.exists():
                    return cand
        return ROOT
    except Exception:
        return ROOT

def _db_path():
    """Return live central.db path, or None if missing / 0-byte."""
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
    for cand in candidates:
        try:
            if cand.exists() and cand.stat().st_size > 0:
                return cand
        except Exception:
            continue
    return None

def log_error(tool, std="", level="ERROR", message="", status="OPEN"):
    """Print + carbon-copy to cg_errors. If DB is down, print only."""
    try:
        db = _db_path()
        if db is None:
            print(f"[CG-HEALTH] DB missing/0-byte, NOT creating new file: {message[:120]}", flush=True)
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
        print(f"[CG-HEALTH] log_error failed: {e2} | original: {message[:120]}", flush=True)
    return None

def _check_api():
    """Check API /api/health. Returns (ok, detail)."""
    try:
        host = CG_CFG.get("http", {}).get("host", "127.0.0.1")
        port = int(CG_CFG.get("http", {}).get("port", 8440))
        url = f"http://{host}:{port}/api/health"
        with urllib.request.urlopen(url, timeout=5) as r:
            data = json.loads(r.read().decode())
        ok = bool(data.get("db", {}).get("ok"))
        return ok, {"url": url, "db_ok": ok, "db_files": data.get("db", {}).get("files", 0)}
    except Exception as e:
        return False, {"error": str(e)[:200]}

def _check_db():
    """Check DB: cg_files count, total size, cap, recent errors, janitor last run."""
    try:
        db = _db_path()
        if db is None:
            return False, {"error": "central.db not found or 0-byte"}
        con = sqlite3.connect(str(db), timeout=10)
        try:
            files = con.execute("SELECT COUNT(*) FROM cg_files").fetchone()[0]
            total = con.execute("SELECT COALESCE(SUM(size),0) FROM cg_files").fetchone()[0]
            cap_gb = int(CG_CFG.get("storage", {}).get("cap_gb", 200))
            total_gb = round(total / (1024 ** 3), 3)
            cap_pct = round(total_gb / cap_gb * 100, 1) if cap_gb else 0
            # Recent errors (last 24h)
            day_ago = time.time() - 86400
            try:
                errors_24h = con.execute(
                    "SELECT COUNT(*) FROM cg_errors WHERE time > ?", (day_ago,)
                ).fetchone()[0]
            except Exception:
                errors_24h = -1
            # Janitor last run: latest cg_errors row from cg-janitor, or latest janitor action
            janitor_last = None
            janitor_age_h = None
            try:
                row = con.execute(
                    "SELECT MAX(time) FROM cg_errors WHERE tool LIKE '%janitor%'"
                ).fetchone()[0]
                if row:
                    janitor_last = row
                    janitor_age_h = round((time.time() - row) / 3600, 1)
            except Exception:
                pass
            # Queue counts, if table exists
            queue = {"queued": 0, "running": 0}
            try:
                q = con.execute(
                    "SELECT status, COUNT(*) FROM cg_queue GROUP BY status"
                ).fetchall()
                for st, n in q:
                    if st == "QUEUED":
                        queue["queued"] = n
                    if st == "RUNNING":
                        queue["running"] = n
            except Exception:
                queue = {"error": "cg_queue table missing"}
            return True, {
                "db_path": str(db), "files": files, "total_gb": total_gb,
                "cap_gb": cap_gb, "cap_pct": cap_pct,
                "errors_24h": errors_24h,
                "janitor_last_ts": janitor_last, "janitor_age_h": janitor_age_h,
                "queue": queue,
            }
        finally:
            con.close()
    except Exception as e:
        return False, {"error": str(e)[:200]}

def _check_disk():
    """Check disk usage of central root."""
    try:
        central = _central_root()
        usage = shutil.disk_usage(str(central))
        return True, {
            "path": str(central),
            "total_gb": round(usage.total / (1024 ** 3), 1),
            "used_gb": round(usage.used / (1024 ** 3), 1),
            "free_gb": round(usage.free / (1024 ** 3), 1),
            "used_pct": round(usage.used / usage.total * 100, 1) if usage.total else 0,
        }
    except Exception as e:
        return False, {"error": str(e)[:200]}

def _check_gate():
    """Check BLOCKED gate file."""
    try:
        central = _central_root()
        blocked = (central / "BLOCKED").exists()
        return (not blocked), {"blocked": blocked, "path": str(central / "BLOCKED")}
    except Exception as e:
        return False, {"error": str(e)[:200]}

def run_health():
    """Run all checks. Returns (overall, checks dict). overall in OK/WARN/FAIL."""
    try:
        api_ok, api = _check_api()
        db_ok, db = _check_db()
        disk_ok, disk = _check_disk()
        gate_ok, gate = _check_gate()
        checks = {"api": {"ok": api_ok, **api}, "db": {"ok": db_ok, **db},
                  "disk": {"ok": disk_ok, **disk}, "gate": {"ok": gate_ok, **gate}}
        # Overall: FAIL if DB/API down or BLOCKED. WARN if cap high, janitor stale, queue stuck.
        if not db_ok or not api_ok or not gate_ok:
            overall = "FAIL"
        else:
            overall = "OK"
            cap_pct = db.get("cap_pct", 0)
            if cap_pct >= 90:
                overall = "WARN"
                checks["warn"] = checks.get("warn", []) + [f"cap {cap_pct}% >= 90%"]
            elif cap_pct >= 70:
                overall = "WARN"
                checks["warn"] = checks.get("warn", []) + [f"cap {cap_pct}% >= 70%"]
            jan_age = db.get("janitor_age_h")
            if jan_age is not None and jan_age > 48:
                overall = "WARN"
                checks["warn"] = checks.get("warn", []) + [f"janitor last run {jan_age}h ago (>48h)"]
            q = db.get("queue", {})
            if isinstance(q, dict) and q.get("running", 0) > 5:
                overall = "WARN"
                checks["warn"] = checks.get("warn", []) + [f"queue RUNNING={q.get('running')} (>5, may be stuck)"]
        checks["overall"] = overall
        checks["time"] = time.time()
        return overall, checks
    except Exception as e:
        print(f"[CG-HEALTH] ERROR run: {e}", flush=True)
        log_error("cg-health", "", "ERROR", f"health crash: {e} | {traceback.format_exc()}", "OPEN")
        return "FAIL", {"overall": "FAIL", "error": str(e)[:200]}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true", help="Print JSON only")
    ap.add_argument("--quiet", action="store_true", help="No output, exit code only")
    a = ap.parse_args()
    try:
        overall, checks = run_health()
        if a.quiet:
            return {"OK": 0, "WARN": 1, "FAIL": 2}[overall]
        if a.json:
            print(json.dumps(checks, indent=2), flush=True)
        else:
            print(f"[CG-HEALTH] overall={overall}", flush=True)
            print(f"  API : ok={checks['api']['ok']} files={checks['api'].get('db_files', '?')}", flush=True)
            print(f"  DB  : ok={checks['db']['ok']} files={checks['db'].get('files', '?')} total={checks['db'].get('total_gb', '?')}GB cap={checks['db'].get('cap_pct', '?')}% errors24h={checks['db'].get('errors_24h', '?')}", flush=True)
            print(f"  DISK: ok={checks['disk']['ok']} used={checks['disk'].get('used_pct', '?')}% free={checks['disk'].get('free_gb', '?')}GB", flush=True)
            print(f"  GATE: ok={checks['gate']['ok']} blocked={checks['gate'].get('blocked', '?')}", flush=True)
            print(f"  JANITOR: last={checks['db'].get('janitor_age_h', 'never')}h ago", flush=True)
            print(f"  QUEUE: {checks['db'].get('queue', {})}", flush=True)
            if checks.get("warn"):
                for w in checks["warn"]:
                    print(f"  WARN: {w}", flush=True)
        return {"OK": 0, "WARN": 1, "FAIL": 2}[overall]
    except Exception as e:
        print(f"[CG-HEALTH] ERROR main: {e}", flush=True)
        log_error("cg-health", "", "ERROR", f"cg-health crash: {e} | {traceback.format_exc()}", "OPEN")
        return 2

if __name__ == "__main__":
    _t0 = now_ns()
    _rc = main()
    _st = {0: "OK", 1: "WARN", 2: "FAIL"}.get(_rc, "FAIL")
    log_timing("cg-health", "health", "", _t0, now_ns(), _st, 0, "")
    sys.exit(_rc)
