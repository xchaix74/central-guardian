#!/usr/bin/env python3
"""
CG Janitor - OWNER delete only. (CG 1.1)

Language: English only (code, comments, logs).
Chat with the owner is Malay, code is English - for GitHub / DockerHub.

Rules:
    1. Keep print for user to see + carbon-copy to DB.
    2. Single place only: central.db, table cg_errors. No jsonl.
    3. Every function has try/except, in except call log_error().
    4. One config file only: config/cg-config.yaml. No hardcode.
    5. DO NOT hardcode absolute mounts in PY. Use ROOT + relative paths.
    6. Age = now - cg_files.last_used ONLY. NEVER mtime / atime. Recompute here,
     never trust stale age_days.
    7. Janitor deletes, housekeeping only checks. Janitor runs once daily 03:00,
     called by orchestrator.
    8. dry_run_first=true until verified - then owner sets it false in YAML.
    9. PROTECT list is exact match only, never substring.
    10. Delete ONLY wheel / archive files (.whl, .tar.gz, .zip) inside the pool.
      NEVER delete .body files, hash-named files with no wheel extension,
      or anything outside the pool. A .body file may belong to another file.
    11. cg_errors prune: delete ONLY status RESOLVED older than
      janitor.errors_delete_days from config. NEVER delete OPEN rows,
      any age. Unread / unresolved errors survive until owner reads
      and resolves them.

Thresholds (from YAML janitor section, defaults per agreement):
  Small 0-100 MB: DELETE 30 days.
  Large >100 MB: DELETE 90 days.
  Errors: DELETE RESOLVED only, older than errors_delete_days (default 90).
"""
import sqlite3
import time
import traceback
from pathlib import Path

# Paths - resolve ROOT as folder containing config/cg-config.yaml
_p = Path(__file__).absolute().parent
while _p != _p.parent and not (_p / "config" / "cg-config.yaml").exists():
    _p = _p.parent
ROOT = _p
DB_DIR = ROOT / "db"
POOL_DIR = ROOT.parent / "cg-cache" / "pool"
WHEELS_DIR = POOL_DIR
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
PROTECT = [
    ("nvidia-cudnn-cu12", "9.19.0.56"),
    ("nvidia-nccl-cu12", "2.28.9"),
    ("nvidia-nvshmem-cu12", "3.4.5"),
    ("nvidia-cufft-cu12", "11.4.1.4"),
]

# Only these extensions may be deleted. Everything else is skipped.
DELETABLE_SUFFIXES = (".whl", ".tar.gz", ".zip")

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
            print(f"[CG-JANITOR] DB missing/0-byte, NOT creating new file: {message[:120]}", flush=True)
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
        print(f"[CG-JANITOR] log_error failed: {e2} | original: {message[:120]}", flush=True)
    return None

def _is_protected(package_name, version):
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

def _is_deletable_filename(filename):
    """Only wheel / archive files may be deleted. Skip .body, hash files, no extension."""
    try:
        lower = (filename or "").lower()
        return lower.endswith(DELETABLE_SUFFIXES)
    except Exception:
        return False

def main():
    try:
        j = CG_CFG.get("janitor", {}) if isinstance(CG_CFG, dict) else {}
        dry = bool(j.get("dry_run_first", True))
        small_del = float(j.get("small_delete_days", 30))
        big_del = float(j.get("large_delete_days", 90))
        errors_del = float(j.get("errors_delete_days", 90))
        now = time.time()
        db = _db_path_for()
        con = sqlite3.connect(str(db), timeout=int(CG_CFG.get("db", {}).get("timeout_sec", 10)))
        try:
            con.row_factory = sqlite3.Row
            # Recompute age from last_used ONLY. Rows with no last_used get age 0 (never DELETE).
            con.execute(
                "UPDATE cg_files SET age_days = CASE WHEN last_used IS NOT NULL AND last_used > 0 "
                "THEN (? - last_used)/86400.0 ELSE 0.0 END",
                (now,),
            )
            con.commit()
            rows = con.execute(
                "SELECT path, name AS filename, original, size, last_used, age_days "
                "FROM cg_files WHERE status != 'DELETED'"
            ).fetchall()
            to_del = []
            skipped_non_wheel = 0
            skipped_outside = 0
            for r in rows:
                try:
                    name = r["filename"] or Path(r["path"] or "").name
                    _orig = r["original"] or ""
                    _parts = _orig.split("-")
                    _pkg = _parts[0] if len(_parts) >= 1 else _orig
                    _ver = _parts[1] if len(_parts) >= 2 else ""
                    if _is_protected(_pkg, _ver):
                        continue
                    if not _is_deletable_filename(_orig or name):
                        skipped_non_wheel += 1
                        continue
                    size_mb = (r["size"] or 0) / 1024 / 1024
                    age = r["age_days"] or 0
                    limit = small_del if size_mb <= 100 else big_del
                    if age >= limit:
                        to_del.append(r)
                except Exception as e_row:
                    print(f"[CG-JANITOR] SKIP row error: {e_row}", flush=True)
                    continue
            print(
                f"JANITOR {'DRY-RUN' if dry else 'LIVE'} | candidates={len(to_del)} | "
                f"skipped_non_wheel={skipped_non_wheel} | skipped_outside={skipped_outside} | dry_run_first={dry}",
                flush=True,
            )
            deleted = 0
            for r in to_del:
                try:
                    raw_path = r["path"] or ""
                    # Resolve DB path to real filesystem path, relative to ROOT only.
                    # Old DB rows may carry a host prefix - strip it, keep relative part only.
                    p = Path(raw_path)
                    if p.is_absolute():
                        try:
                            p.relative_to(POOL_DIR.absolute())
                        except Exception:
                            p = POOL_DIR / p.name
                    else:
                        p = POOL_DIR / p.name
                    # Safety: must be inside WHEELS_DIR, never delete outside.
                    try:
                        p.absolute().relative_to(WHEELS_DIR.absolute())
                    except Exception:
                        skipped_outside += 1
                        continue
                    print(
                        f"{'WOULD DELETE (dry-run)' if dry else 'DELETE'}: {p.name} "
                        f"{round((r['size'] or 0)/1024/1024,1)}MB age {round(r['age_days'] or 0,1)}d",
                        flush=True,
                    )
                    if not dry:
                        try:
                            if p.exists():
                                p.unlink()
                            con.execute("DELETE FROM cg_files WHERE path=?", (r["path"],))
                            deleted += 1
                        except Exception as e_del:
                            print(f"FAILED TO DELETE: {p} {e_del}", flush=True)
                            log_error("cg-janitor", "", "ERROR", f"FAILED TO DELETE {p}: {e_del}", "OPEN")
                except Exception as e_item:
                    print(f"[CG-JANITOR] SKIP candidate error: {e_item}", flush=True)
                    continue
            if not dry:
                con.commit()
                # DB bloat: prune cg_errors - RESOLVED only, older than config.
                # OPEN rows are NEVER deleted here, any age.
                try:
                    con.execute(
                        "DELETE FROM cg_errors WHERE status = 'RESOLVED' AND time < ?",
                        (now - errors_del * 86400,),
                    )
                    con.commit()
                    con.execute("VACUUM")
                except Exception as e_vac:
                    print(f"VACUUM FAILED: {e_vac}", flush=True)
                    log_error("cg-janitor", "", "ERROR", f"VACUUM FAILED: {e_vac}", "OPEN")
            else:
                print(f"JANITOR done | deleted=0 | dry_run=True - nothing deleted, this was a dry-run", flush=True)
            try:
                con.execute(
                    "INSERT INTO cg_errors(time, tool, std, level, message, status) VALUES (?,?,?,?,?,?)",
                    (now, "CG", "janitor", "INFO",
                     f"janitor dry={dry} candidates={len(to_del)} deleted={deleted} skipped_non_wheel={skipped_non_wheel}", "OPEN"),
                )
                con.commit()
            except Exception as e_log:
                print(f"[CG-JANITOR] LOG FAILED: {e_log}", flush=True)
        finally:
            con.close()
    except Exception as e:
        print(f"[CG-JANITOR] ERROR: {e}", flush=True)
        log_error("cg-janitor", "", "ERROR", f"janitor crash: {e} | {traceback.format_exc()}", "OPEN")

if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:
        try:
            import sys as _sys
            _sys.stdout.close()
        except Exception:
            pass
        raise SystemExit(0)
