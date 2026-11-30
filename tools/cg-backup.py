#!/usr/bin/env python3
"""
Central Guardian - Backup (CG 1.1)

Language: English only (code, comments, logs).
Chat with the owner is Malay, code is English - for 【entity-GitHub¦canonical_name=GitHub】 / DockerHub.

What is backed up:
    central.db (via sqlite3 backup API, safe while DB is in use)
    code/ + tools/ + config/cg-config.yaml
What is NOT backed up:
    wheels/ (re-downloadable via /api/fetch + cg-queue dedup)
    data/*.tmp, __pycache__

Usage:
    python3 tools/cg-backup.py                # full backup + prune old
    python3 tools/cg-backup.py --dry-run     # show what would be backed up, write nothing
    python3 tools/cg-backup.py --list         # list existing backups
    python3 tools/cg-backup.py --keep-days 30 # override YAML retention for this run

Config (config/cg-config.yaml, backup: block, all optional):
    backup:
      dir: backups              # relative to ROOT, or absolute
      keep_days: 14
      keep_count: 10            # keep at most N newest, 0 = no count limit

Exit codes: 0 = OK, 1 = WARN (backup made but prune failed), 2 = FAIL
"""
import argparse
import shutil
import sqlite3
import sys
import tarfile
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
CONFIG_FILE = ROOT / "config" / "cg-config.yaml"

try:
    import yaml as _yaml
    CG_CFG = _yaml.safe_load(CONFIG_FILE.read_text()) or {} if CONFIG_FILE.exists() else {}
except Exception:
    CG_CFG = {}

def _db_path():
    """Return live central.db path, or None if missing / 0-byte."""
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
    return None

def log_error(tool, std="", level="ERROR", message="", status="OPEN"):
    """Print + carbon-copy to cg_errors. If DB is down, print only."""
    try:
        db = _db_path()
        if db is None:
            print(f"[CG-BACKUP] DB missing/0-byte, NOT creating new file: {message[:120]}", flush=True)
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
        print(f"[CG-BACKUP] log_error failed: {e2} | original: {message[:120]}", flush=True)
    return None

def _backup_dir():
    """Resolve backup dir from YAML. Relative -> under ROOT."""
    try:
        raw = CG_CFG.get("backup", {}).get("dir", "backups")
        p = Path(raw)
        if p.is_absolute():
            p = ROOT / "backups" / p.name
        else:
            p = ROOT / p
        return p
    except Exception:
        return ROOT / "backups"

def _list_backups(bdir):
    """Return sorted list of backup .tar.gz files, oldest first."""
    try:
        if not bdir.exists():
            return []
        return sorted(bdir.glob("cg-backup-*.tar.gz"), key=lambda x: x.stat().st_mtime)
    except Exception as e:
        print(f"[CG-BACKUP] ERROR list: {e}", flush=True)
        log_error("cg-backup", "", "ERROR", f"list backups failed: {e} | {traceback.format_exc()}", "OPEN")
        return []

def _prune(bdir, keep_days, keep_count, dry_run=False):
    """Delete backups older than keep_days, then keep only newest keep_count. Returns deleted list."""
    try:
        deleted = []
        files = _list_backups(bdir)
        now = time.time()
        # Age prune
        for f in list(files):
            age_days = (now - f.stat().st_mtime) / 86400
            if age_days > keep_days:
                if not dry_run:
                    f.unlink()
                deleted.append(str(f))
                files.remove(f)
        # Count prune
        if keep_count and keep_count > 0 and len(files) > keep_count:
            for f in files[:len(files) - keep_count]:
                if not dry_run:
                    f.unlink()
                deleted.append(str(f))
        return deleted
    except Exception as e:
        print(f"[CG-BACKUP] ERROR prune: {e}", flush=True)
        log_error("cg-backup", "", "ERROR", f"prune failed: {e} | {traceback.format_exc()}", "OPEN")
        return []

def run_backup(dry_run=False, keep_days=None, keep_count=None):
    """Make one backup. Returns (ok, info dict)."""
    try:
        bdir = _backup_dir()
        cfg = CG_CFG.get("backup", {}) or {}
        if keep_days is None:
            keep_days = int(cfg.get("keep_days", 14))
        if keep_count is None:
            keep_count = int(cfg.get("keep_count", 10))
        stamp = time.strftime("%Y%m%d-%H%M%S")
        # Stage in temp dir, then tar. DB via sqlite3 backup API (safe while in use).
        stage = ROOT / ".backup-stage"
        db = _db_path()
        if db is None:
            return False, {"error": "central.db not found or 0-byte"}
        if dry_run:
            items = ["central.db (sqlite backup)", "code/", "tools/", "config/cg-config.yaml"]
            deleted = _prune(bdir, keep_days, keep_count, dry_run=True)
            return True, {"dry_run": True, "would_backup": items,
                          "would_write_to": str(bdir / f"cg-backup-{stamp}.tar.gz"),
                          "would_prune": deleted, "keep_days": keep_days, "keep_count": keep_count}
        # Real run
        try:
            if stage.exists():
                shutil.rmtree(stage)
            stage.mkdir(parents=True)
            # DB snapshot
            src = sqlite3.connect(str(db), timeout=10)
            try:
                dst = sqlite3.connect(str(stage / "central.db"))
                try:
                    src.backup(dst)
                finally:
                    dst.close()
            finally:
                src.close()
            # Code + tools + YAML
            for name in ["code", "tools"]:
                src_dir = ROOT / name
                if src_dir.exists():
                    shutil.copytree(src_dir, stage / name,
                                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.bak*"))
            cfg_src = ROOT / "config" / "cg-config.yaml"
            if cfg_src.exists():
                (stage / "config").mkdir(exist_ok=True)
                shutil.copy2(cfg_src, stage / "config" / "cg-config.yaml")
            # Tar it
            bdir.mkdir(parents=True, exist_ok=True)
            out = bdir / f"cg-backup-{stamp}.tar.gz"
            with tarfile.open(out, "w:gz") as tf:
                tf.add(stage, arcname="cg-backup")
            size_mb = round(out.stat().st_size / (1024 * 1024), 2)
            deleted = _prune(bdir, keep_days, keep_count, dry_run=False)
            print(f"[CG-BACKUP] OK: {out} ({size_mb} MB), pruned {len(deleted)} old", flush=True)
            return True, {"file": str(out), "size_mb": size_mb, "pruned": deleted,
                          "keep_days": keep_days, "keep_count": keep_count}
        finally:
            try:
                if stage.exists():
                    shutil.rmtree(stage)
            except Exception:
                pass
    except Exception as e:
        print(f"[CG-BACKUP] ERROR backup: {e}", flush=True)
        log_error("cg-backup", "", "ERROR", f"backup failed: {e} | {traceback.format_exc()}", "OPEN")
        return False, {"error": str(e)[:200]}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="Show what would be backed up, write nothing")
    ap.add_argument("--list", action="store_true", help="List existing backups")
    ap.add_argument("--keep-days", type=int, default=None)
    ap.add_argument("--keep-count", type=int, default=None)
    a = ap.parse_args()
    try:
        if a.list:
            bdir = _backup_dir()
            files = _list_backups(bdir)
            print(f"[CG-BACKUP] dir={bdir} count={len(files)}", flush=True)
            for f in files:
                mb = round(f.stat().st_size / (1024 * 1024), 2)
                print(f"  {f.name} {mb} MB", flush=True)
            return 0
        ok, info = run_backup(dry_run=a.dry_run, keep_days=a.keep_days, keep_count=a.keep_count)
        if a.dry_run:
            print(f"[CG-BACKUP] DRY-RUN would backup: {info.get('would_backup')}", flush=True)
            print(f"[CG-BACKUP] DRY-RUN would write: {info.get('would_write_to')}", flush=True)
            print(f"[CG-BACKUP] DRY-RUN would prune: {info.get('would_prune')}", flush=True)
            return 0 if ok else 2
        if ok:
            print(f"[CG-BACKUP] file={info.get('file')} size={info.get('size_mb')} MB", flush=True)
            return 0
        print(f"[CG-BACKUP] FAIL: {info.get('error')}", flush=True)
        return 2
    except Exception as e:
        print(f"[CG-BACKUP] ERROR main: {e}", flush=True)
        log_error("cg-backup", "", "ERROR", f"cg-backup crash: {e} | {traceback.format_exc()}", "OPEN")
        return 2

if __name__ == "__main__":
    _t0 = now_ns()
    _rc = main()
    _st = {0: "OK", 1: "WARN", 2: "FAIL"}.get(_rc, "FAIL")
    log_timing("cg-backup", "backup", "", _t0, now_ns(), _st, 0, "")
    sys.exit(_rc)
