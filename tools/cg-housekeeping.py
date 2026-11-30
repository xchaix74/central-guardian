#!/usr/bin/env python3
"""
CG Housekeeping - CHECK ONLY, deletes nothing. (CG 1.1)

Language: English only (code, comments, logs).
Chat with the owner is Malay, code is English - for 【entity-GitHub¦canonical_name=GitHub】 / DockerHub.

Rules:
    1. Keep print for user to see + carbon-copy to DB.
    2. Single place only: central.db, table cg_errors. No jsonl.
    3. Every function has try/except, in except call log_error().
    4. One config file only: config/cg-config.yaml. No hardcode.
    5. DO NOT hardcode absolute mounts in PY. Use ROOT + relative paths.
    6. Age = now - cg_files.last_used ONLY. NEVER mtime / atime (broken after restore 20 Nov).
    7. CHECK ONLY. Janitor deletes, housekeeping never deletes.
    8. Scan cg_files table only. DO NOT scan pip-cache / hf-cache / apt-cache.
    9. PROTECT list is exact match only, never substring.

Thresholds (from YAML janitor section, defaults per agreement):
  Small 0-100 MB: WARN 7 days, DELETE 30 days.
  Large >100 MB: WARN 30 days, DELETE 90 days.
"""
import sqlite3
import time
import traceback
from pathlib import Path
import sys
try:
    sys.path.insert(0, str(Path(__file__).parent))
    from cg_timing import log_timing, now_ns
except Exception:
    import time as _time
    def now_ns():
        return _time.time_ns()
    def log_timing(tool, operation, fname, start_ns, end_ns, status, size=0, repo=""):
        return (end_ns - start_ns) // 1_000_000_000

# Paths - resolve ROOT as folder containing config/cg-config.yaml
_p = Path(__file__).resolve().parent
while _p != _p.parent and not (_p / "config" / "cg-config.yaml").exists():
    _p = _p.parent
ROOT = _p
DB_DIR = ROOT / "db"
CONFIG_FILE = ROOT / "config" / "cg-config.yaml"

# Config - single YAML, loaded ONCE
try:
    import yaml as _yaml
    _CFG_PATH = CONFIG_FILE
    CG_CFG = _yaml.safe_load(_CFG_PATH.read_text()) or {} if _CFG_PATH.exists() else {}
except Exception:
    CG_CFG = {}
    _CFG_PATH = None

# PROTECT: exact package_name + version pairs. Never substring.
# Dia2 exact versions - janitor must never delete these.
PROTECT = [
    ("nvidia-cudnn-cu12", "9.19.0.56"),
    ("nvidia-nccl-cu12", "2.28.9"),
    ("nvidia-nvshmem-cu12", "3.4.5"),
    ("nvidia-cufft-cu12", "11.4.1.4"),
]

def _db_path_for():
    """Return live central.db path."""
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
    return DB_DIR / "central.db"

def log_error(tool, std="", level="ERROR", message="", status="OPEN"):
    """
    Print + carbon-copy to cg_errors. Local implementation on purpose:
    DO NOT import tools/cg-log.py - tools is not mounted in container.
    """
    try:
        db = _db_path_for()
        if db is None or not db.exists() or db.stat().st_size == 0:
            print(f"[CG-HOUSEKEEPING] DB missing/0-byte, NOT creating new file: {message[:120]}", flush=True)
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
        print(f"[CG-HOUSEKEEPING] log_error failed: {e2} | original: {message[:120]}", flush=True)
    return None

def _is_protected(package_name, version, filename):
    """Exact match only: (package_name, version) must equal a PROTECT pair."""
    try:
        if not package_name or not version:
            return False
        norm_pkg = package_name.lower().replace("-", "_")
        for prot_pkg, prot_ver in PROTECT:
            if norm_pkg == prot_pkg.lower().replace("-", "_") and str(version).strip() == prot_ver:
                return True
        return False
    except Exception:
        return False

def main():
    t_start = now_ns()
    try:
        cfg = CG_CFG.get("janitor", {}) if isinstance(CG_CFG, dict) else {}
        small_warn = float(cfg.get("small_warn_days", 7))
        small_del = float(cfg.get("small_delete_days", 30))
        big_warn = float(cfg.get("large_warn_days", 30))
        big_del = float(cfg.get("large_delete_days", 90))
        now = time.time()
        db = _db_path_for()
        con = sqlite3.connect(str(db), timeout=int(CG_CFG.get("db", {}).get("timeout_sec", 10)))
        try:
            con.row_factory = sqlite3.Row
            # Age from last_used ONLY. Rows with no last_used get age 0 (never DELETE).
            # NEVER fall back to mtime - broken after restore 20 Nov.
            con.execute(
                "UPDATE cg_files SET age_days = CASE WHEN last_used IS NOT NULL AND last_used > 0 "
                "THEN (? - last_used)/86400.0 ELSE 0.0 END",
                (now,),
            )
            con.commit()
            rows = con.execute(
                "SELECT path, name AS filename, original, size, last_used, age_days "
                "FROM cg_files WHERE status != 'DELETED' ORDER BY age_days DESC"
            ).fetchall()
            warn, delete = [], []
            for r in rows:
                try:
                    name = r["filename"] or Path(r["path"] or "").name
                    # cg_files has no package_name/version cols: parse wheel original name-version-...
                    _orig = r["original"] or ""
                    _parts = _orig.split("-")
                    _pkg = _parts[0] if len(_parts) >= 1 else _orig
                    _ver = _parts[1] if len(_parts) >= 2 else ""
                    if _is_protected(_pkg, _ver, name):
                        continue
                    size_mb = (r["size"] or 0) / 1024 / 1024
                    age = r["age_days"] or 0
                    w, d = (small_warn, small_del) if size_mb <= 100 else (big_warn, big_del)
                    if age >= d:
                        delete.append((name, round(size_mb, 1), round(age, 1)))
                    elif age >= w:
                        warn.append((name, round(size_mb, 1), round(age, 1)))
                except Exception as e_row:
                    print(f"[CG-HOUSEKEEPING] SKIP row error: {e_row}", flush=True)
                    continue
            print(
                f"HOUSEKEEPING check only | files={len(rows)} | WARN={len(warn)} | "
                f"WILL DELETE (if janitor runs)={len(delete)}",
                flush=True,
            )
            for n, s, a in warn[:20]:
                print(f"WARN: {n} {s}MB age {a}d", flush=True)
            for n, s, a in delete[:20]:
                print(f"WOULD DELETE (dry-run check): {n} {s}MB age {a}d", flush=True)
            log_timing("cg-housekeeping", "check", "", t_start, now_ns(), "OK", 0, "")
            # Record to cg_errors as INFO, not a delete.
            try:
                con.execute(
                    "INSERT INTO cg_errors(time, tool, std, level, message, status) VALUES (?,?,?,?,?,?)",
                    (now, "CG", "housekeeping", "INFO",
                     f"housekeeping check files={len(rows)} warn={len(warn)} delete_candidate={len(delete)}", "OPEN"),
                )
                con.commit()
            except Exception as e_log:
                print(f"[CG-HOUSEKEEPING] LOG FAILED: {e_log}", flush=True)
        finally:
            con.close()
    except Exception as e:
        print(f"[CG-HOUSEKEEPING] ERROR: {e}", flush=True)
        log_error("cg-housekeeping", "", "ERROR", f"housekeeping crash: {e} | {traceback.format_exc()}", "OPEN")
        log_timing("cg-housekeeping", "check", "", t_start, now_ns(), "ERROR", 0, "")

if __name__ == "__main__":
    main()
