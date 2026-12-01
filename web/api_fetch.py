#!/usr/bin/env python3
"""CG API Fetch - cg-queue + fetch worker + queue/errors/backups/fetch-status logic.
Split from web/api.py v2.0.1, no logic stripped, no logic changed.
English only in code, comments, logs.
"""
from __future__ import annotations
import json
import sqlite3
import subprocess
import threading
import time
import uuid
from pathlib import Path
import importlib.util as _ilu
from api_common import ROOT, APP_ROOT, DB_DIR, CG_CFG, FETCH_MAX_WORKERS, FETCH_TIMEOUT, _pool_dir, _db_path, log_error, _record_download, parse_spec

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
            if done % 1000 == 0:
                save_checkpoint(job_id, done, len(specs), "DOWNLOADING")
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

def queue_rows():
    db = _db_path()
    if db is None:
        return []
    con = sqlite3.connect(str(db))
    try:
        try:
            rows = con.execute(
                "SELECT job_id, specs, status, created_at, started_at, finished_at, owner, waiters, result "
                "FROM cg_queue ORDER BY created_at DESC LIMIT 50"
            ).fetchall()
        except Exception:
            return []
        out = []
        for r in rows:
            try:
                specs = json.loads(r[1] or "[]")
            except Exception:
                specs = []
            out.append({"job_id": r[0], "specs": specs, "status": r[2],
                        "created_at": r[3], "started_at": r[4], "finished_at": r[5],
                        "owner": r[6], "waiters": r[7], "result": r[8]})
        return out
    finally:
        con.close()

def error_rows():
    db = _db_path()
    if db is None:
        return []
    con = sqlite3.connect(str(db))
    try:
        try:
            rows = con.execute(
                "SELECT time, tool, std, level, message, status FROM cg_errors "
                "ORDER BY time DESC LIMIT 50"
            ).fetchall()
        except Exception:
            return []
        return [{"time": r[0], "tool": r[1], "std": r[2],
                 "level": r[3], "message": r[4], "status": r[5]} for r in rows]
    finally:
        con.close()

def backup_rows():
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
        return out
    except Exception as e:
        return {"error": str(e)[:200]}

def fetch_status_result(job_id):
    job = _fetch_job_get(job_id)
    if not job:
        try:
            if _get_cg_queue() is not None:
                _q = _get_cg_queue().status(job_id)
                if _q:
                    return {"job_id": job_id, "status": _q.get("status"), "total": len(json.loads(_q.get("specs") or "[]")), "done": 0, "specs": json.loads(_q.get("specs") or "[]"), "waiters": _q.get("waiters"), "dedup_via": "cg-queue", "eta_sec": 0, "eta_text": "queued"}, 200
        except Exception:
            pass
        return {"error": "job not found", "job_id": job_id}, 404
    eta_sec, eta_text = _eta_for(job)
    return {"job_id": job_id, **job, "eta_sec": eta_sec, "eta_text": eta_text}, 200

def start_fetch_job(specs):
    """Enqueue via cg-queue or in-memory. Returns (payload_dict, http_code)."""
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
            return {"job_id": queue_job_id, "status": _mem.get("status"), "total": _mem.get("total"), "done": _mem.get("done", 0), "specs": _mem.get("specs"), "dedup": True, "dedup_via": "cg-queue", "eta_sec": eta_sec, "eta_text": eta_text, "message": "Same spec set already queued, returning existing job_id"}, 200
        return {"job_id": queue_job_id, "status": queue_status, "total": len(specs), "done": 0, "specs": specs, "dedup": True, "dedup_via": "cg-queue", "message": "Same spec set already queued (persistent), returning existing job_id"}, 200
    job_id = queue_job_id if queue_job_id is not None else f"fetch-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    _fetch_job_set(job_id, status="QUEUED", done=0, total=len(specs), specs=specs)
    with _FETCH_LOCK:
        for s in specs:
            _SPEC_TO_JOB[s] = job_id
    th = threading.Thread(target=_fetch_worker_guarded, args=(job_id, specs), daemon=True)
    th.start()
    return {"job_id": job_id, "status": "QUEUED", "total": len(specs), "specs": specs}, 200

if __name__ == "__main__":
    print("DO NOT run this file directly. Run web/api.py only.", flush=True)
    raise SystemExit(2)

def save_checkpoint(job_id, done, total, status="DOWNLOADING"):
    """Task 5 checkpoint every 1000: BEGIN/COMMIT to DB, so kill mid 10k/100k does not lose done count."""
    try:
        db = _db_path()
        if db is None:
            return
        con = sqlite3.connect(str(db), timeout=10)
        try:
            con.execute("CREATE TABLE IF NOT EXISTS cg_checkpoints (id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT DEFAULT '', done INTEGER DEFAULT 0, total INTEGER DEFAULT 0, time REAL DEFAULT 0, time_ns INTEGER DEFAULT 0, status TEXT DEFAULT '')")
            con.execute("INSERT INTO cg_checkpoints (job_id, done, total, time, time_ns, status) VALUES (?,?,?,?,?,?)", (job_id, int(done), int(total), time.time(), time.time_ns(), status))
            con.commit()
        finally:
            con.close()
    except Exception as e2:
        print(f"[CG-API] save_checkpoint failed: {e2}", flush=True)

def get_last_checkpoint(job_id):
    try:
        db = _db_path()
        if db is None:
            return None
        con = sqlite3.connect(str(db))
        try:
            r = con.execute("SELECT job_id, done, total, time, time_ns, status FROM cg_checkpoints WHERE job_id = ? ORDER BY id DESC LIMIT 1", (job_id,)).fetchone()
            if not r:
                return None
            return {"job_id": r[0], "done": r[1], "total": r[2], "time": r[3], "time_ns": r[4], "status": r[5]}
        finally:
            con.close()
    except Exception:
        return None
