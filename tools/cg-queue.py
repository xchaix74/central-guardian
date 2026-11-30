#!/usr/bin/env python3
"""
CG Queue - RFC-0001. One job per unique spec set. 1000 identical requests = 1 job. (CG 1.1)

Language: English only (code, comments, logs).
Chat with the owner is Malay, code is English - for 【entity-GitHub¦canonical_name=GitHub】 / DockerHub.

Problem this fixes:
    Before: every POST /api/fetch created a new job_id, even for identical specs.
    1000 dev.sh asking for the same file = 1000 jobs, 1000 downloads of the same wheel.
    After: enqueue() dedups on sorted specs. Same specs = same job_id, status QUEUED.
    First requester runs the job. The other 999 wait on the same job_id.

Rules:
    1. Keep print for user to see + carbon-copy to DB.
    2. Single place only: central.db, table cg_errors. No jsonl.
    3. Every function has try/except, in except call log_error().
    4. One config file only: config/cg-config.yaml. No hardcode.
    5. DO NOT hardcode absolute mounts in PY. Use ROOT + relative paths.
    6. Queue table is cg_queue in central.db. No second DB.
    7. Age / ordering by created_at (queue time), never mtime / atime.

Table cg_queue:
    job_id TEXT PRIMARY KEY, specs TEXT (JSON sorted list), status TEXT,
    created_at REAL, started_at REAL, finished_at REAL,
    owner TEXT (first requester), waiters INTEGER, result TEXT
Status flow: QUEUED -> RUNNING -> READY | FAILED | TIMEOUT
"""
import argparse
import hashlib
import json
import sqlite3
import sys
import time
import traceback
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

_p = Path(__file__).absolute().parent
while _p != _p.parent and not (_p / "config" / "cg-config.yaml").exists():
    _p = _p.parent
ROOT = _p
DB_DIR = ROOT / "db"
CONFIG_FILE = ROOT / "config" / "cg-config.yaml"

try:
    import yaml as _yaml
    _CFG_PATH = ROOT / "config" / "cg-config.yaml"
    CG_CFG = _yaml.safe_load(_CFG_PATH.read_text()) or {} if _CFG_PATH.exists() else {}
except Exception:
    CG_CFG = {}
    _CFG_PATH = None

def _db_path_for():
    """Return live central.db path."""
    candidates = []
    cfg_db = CG_CFG.get("storage", {}).get("db_path", "")
    if cfg_db:
        _cp = Path(cfg_db)
        if _cp.is_absolute():
            candidates.append(ROOT / "db" / _cp.name)
        else:
            candidates.append(ROOT / _cp)
    candidates.append(ROOT / "db" / "central.db")
    for cand in candidates:
        try:
            if cand.exists() and cand.stat().st_size > 0:
                return cand
        except Exception:
            continue
    return ROOT / "db" / "central.db"

def log_error(tool, std="", level="ERROR", message="", status="OPEN"):
    """Print + carbon-copy to cg_errors. Local implementation on purpose."""
    try:
        db = _db_path_for()
        if db is None or not db.exists() or db.stat().st_size == 0:
            print(f"[CG-QUEUE] DB missing/0-byte, NOT creating new file: {message[:120]}", flush=True)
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
        print(f"[CG-QUEUE] log_error failed: {e2} | original: {message[:120]}", flush=True)
    return None

def _ensure_table(con):
    """Create cg_queue table if missing. Idempotent."""
    try:
        con.execute(
            "CREATE TABLE IF NOT EXISTS cg_queue ("
            "job_id TEXT PRIMARY KEY, specs TEXT NOT NULL, status TEXT NOT NULL, "
            "created_at REAL, started_at REAL, finished_at REAL, "
            "owner TEXT, waiters INTEGER DEFAULT 1, result TEXT)"
        )
        con.commit()
    except Exception as e:
        print(f"[CG-QUEUE] ERROR ensure table: {e}", flush=True)
        log_error("cg-queue", "", "ERROR", f"ensure table failed: {e} | {traceback.format_exc()}", "OPEN")
        raise

def _job_id_for(specs):
    """Deterministic job_id from sorted specs. Same specs = same job_id."""
    try:
        norm = sorted([s.strip() for s in specs if s and s.strip()])
        h = hashlib.sha256(json.dumps(norm).encode()).hexdigest()[:12]
        return f"cgq-{h}", norm
    except Exception as e:
        print(f"[CG-QUEUE] ERROR job_id: {e}", flush=True)
        log_error("cg-queue", "", "ERROR", f"job_id failed: {e} | {traceback.format_exc()}", "OPEN")
        raise

def enqueue(specs, owner=""):
    """Enqueue specs. Returns (job_id, is_new, status). Dedup on sorted specs."""
    try:
        job_id, norm = _job_id_for(specs)
        if not norm:
            return None, False, "INVALID"
        db = _db_path_for()
        con = sqlite3.connect(str(db), timeout=int(CG_CFG.get("db", {}).get("timeout_sec", 10)))
        try:
            _ensure_table(con)
            row = con.execute("SELECT status, waiters FROM cg_queue WHERE job_id=?", (job_id,)).fetchone()
            if row:
                # Same job already exists and is not finished - join as waiter.
                if row[0] in ("QUEUED", "RUNNING"):
                    con.execute("UPDATE cg_queue SET waiters=waiters+1 WHERE job_id=?", (job_id,))
                    con.commit()
                    print(f"[CG-QUEUE] DEDUP: {job_id} already {row[0]}, waiters={row[1]+1} (owner={owner})", flush=True)
                    return job_id, False, row[0]
                # Finished job - return it, do not re-run. Caller checks status.
                print(f"[CG-QUEUE] REUSE: {job_id} already {row[0]}", flush=True)
                return job_id, False, row[0]
            now = time.time()
            con.execute(
                "INSERT INTO cg_queue (job_id, specs, status, created_at, owner, waiters) VALUES (?,?,?,?,?,1)",
                (job_id, json.dumps(norm), "QUEUED", now, owner),
            )
            con.commit()
            print(f"[CG-QUEUE] ENQUEUED: {job_id} specs={len(norm)} owner={owner}", flush=True)
            return job_id, True, "QUEUED"
        finally:
            con.close()
    except Exception as e:
        print(f"[CG-QUEUE] ERROR enqueue: {e}", flush=True)
        log_error("cg-queue", "", "ERROR", f"enqueue failed: {e} | {traceback.format_exc()}", "OPEN")
        raise

def status(job_id):
    """Return queue row dict or None."""
    try:
        db = _db_path_for()
        con = sqlite3.connect(str(db), timeout=int(CG_CFG.get("db", {}).get("timeout_sec", 10)))
        try:
            _ensure_table(con)
            con.row_factory = sqlite3.Row
            row = con.execute("SELECT * FROM cg_queue WHERE job_id=?", (job_id,)).fetchone()
            return dict(row) if row else None
        finally:
            con.close()
    except Exception as e:
        print(f"[CG-QUEUE] ERROR status: {e}", flush=True)
        log_error("cg-queue", "", "ERROR", f"status failed {job_id}: {e} | {traceback.format_exc()}", "OPEN")
        raise

def claim_next():
    """Claim oldest QUEUED job -> RUNNING. Returns job dict or None. FIFO."""
    try:
        db = _db_path_for()
        con = sqlite3.connect(str(db), timeout=int(CG_CFG.get("db", {}).get("timeout_sec", 10)))
        try:
            _ensure_table(con)
            con.row_factory = sqlite3.Row
            row = con.execute(
                "SELECT * FROM cg_queue WHERE status='QUEUED' ORDER BY created_at ASC LIMIT 1"
            ).fetchone()
            if not row:
                return None
            now = time.time()
            con.execute(
                "UPDATE cg_queue SET status='RUNNING', started_at=? WHERE job_id=? AND status='QUEUED'",
                (now, row["job_id"]),
            )
            con.commit()
            print(f"[CG-QUEUE] CLAIMED: {row['job_id']} -> RUNNING", flush=True)
            return dict(row)
        finally:
            con.close()
    except Exception as e:
        print(f"[CG-QUEUE] ERROR claim: {e}", flush=True)
        log_error("cg-queue", "", "ERROR", f"claim_next failed: {e} | {traceback.format_exc()}", "OPEN")
        raise

def finish(job_id, new_status, result=""):
    """Mark job READY / FAILED / TIMEOUT. Returns True if updated."""
    try:
        if new_status not in ("READY", "FAILED", "TIMEOUT"):
            print(f"[CG-QUEUE] ERROR finish: invalid status {new_status}", flush=True)
            return False
        db = _db_path_for()
        con = sqlite3.connect(str(db), timeout=int(CG_CFG.get("db", {}).get("timeout_sec", 10)))
        try:
            _ensure_table(con)
            cur = con.execute(
                "UPDATE cg_queue SET status=?, finished_at=?, result=? WHERE job_id=? AND status IN ('QUEUED','RUNNING')",
                (new_status, time.time(), result, job_id),
            )
            con.commit()
            if cur.rowcount > 0:
                print(f"[CG-QUEUE] FINISHED: {job_id} -> {new_status}", flush=True)
            else:
                print(f"[CG-QUEUE] FINISH skipped: {job_id} not QUEUED/RUNNING (already finished or unknown)", flush=True)
            return cur.rowcount > 0
        finally:
            con.close()
    except Exception as e:
        print(f"[CG-QUEUE] ERROR finish: {e}", flush=True)
        log_error("cg-queue", "", "ERROR", f"finish failed {job_id}: {e} | {traceback.format_exc()}", "OPEN")
        raise

def list_queue(limit=20):
    """List recent queue rows, newest first."""
    try:
        db = _db_path_for()
        con = sqlite3.connect(str(db), timeout=int(CG_CFG.get("db", {}).get("timeout_sec", 10)))
        try:
            _ensure_table(con)
            con.row_factory = sqlite3.Row
            rows = con.execute(
                "SELECT * FROM cg_queue ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            con.close()
    except Exception as e:
        print(f"[CG-QUEUE] ERROR list: {e}", flush=True)
        log_error("cg-queue", "", "ERROR", f"list_queue failed: {e} | {traceback.format_exc()}", "OPEN")
        raise

def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_enq = sub.add_parser("enqueue")
    p_enq.add_argument("--spec", action="append", default=[], required=True)
    p_enq.add_argument("--owner", default="")
    p_st = sub.add_parser("status")
    p_st.add_argument("--job-id", required=True)
    sub.add_parser("claim")
    p_fin = sub.add_parser("finish")
    p_fin.add_argument("--job-id", required=True)
    p_fin.add_argument("--status", required=True, choices=["READY", "FAILED", "TIMEOUT"])
    p_fin.add_argument("--result", default="")
    p_list = sub.add_parser("list")
    p_list.add_argument("--limit", type=int, default=20)
    a = ap.parse_args()
    try:
        if a.cmd == "enqueue":
            job_id, is_new, st = enqueue(a.spec, owner=a.owner)
            print(f"job_id={job_id} new={is_new} status={st}", flush=True)
            return 0
        if a.cmd == "status":
            row = status(a.job_id)
            print(json.dumps(row, indent=2) if row else f"NOT FOUND: {a.job_id}", flush=True)
            return 0 if row else 1
        if a.cmd == "claim":
            row = claim_next()
            print(json.dumps(row, indent=2) if row else "NO QUEUED JOB", flush=True)
            return 0
        if a.cmd == "finish":
            ok = finish(a.job_id, a.status, a.result)
            return 0 if ok else 1
        if a.cmd == "list":
            for r in list_queue(a.limit):
                print(f"{r['job_id']} {r['status']} waiters={r['waiters']} specs={r['specs'][:80]}", flush=True)
            return 0
        return 1
    except Exception as e:
        print(f"[CG-QUEUE] ERROR main: {e}", flush=True)
        log_error("cg-queue", "", "ERROR", f"cg-queue crash: {e} | {traceback.format_exc()}", "OPEN")
        return 1

if __name__ == "__main__":
    _t0 = now_ns()
    _rc = main()
    _cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    log_timing("cg-queue", f"queue_{_cmd}" if _cmd else "queue", _cmd, _t0, now_ns(), "OK" if _rc == 0 else "FAIL", 0, "")
    sys.exit(_rc)
