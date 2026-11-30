#!/usr/bin/env python3
"""CG Fetch Common - config, paths, logging, DB helpers for cg-fetch modules.
No pool logic. No PyPI logic. No download logic.
Other cg_fetch_* modules import from here. No circular imports.
English only in code, comments, logs.
All paths are relative to ROOT. No hardcoded host path.
"""
from __future__ import annotations
import json
import sqlite3
import time
import traceback
from pathlib import Path

def find_root():
    here = Path(__file__).resolve().parent
    cur = here
    for _ in range(6):
        if (cur / "config" / "cg-config.yaml").exists():
            return cur
        if cur.parent == cur:
            break
        cur = cur.parent
    return here

ROOT = find_root()
DB_DIR = ROOT / "db"
CONFIG_FILE = ROOT / "config" / "cg-config.yaml"

def load_cfg():
    try:
        import yaml as _yaml
        if CONFIG_FILE.exists():
            return _yaml.safe_load(CONFIG_FILE.read_text()) or {}
    except Exception:
        pass
    return {}

CG_CFG = load_cfg()

DEFAULT_WHEELS = ROOT / "db" / "wheels"
DEFAULT_PIP_CACHE = ROOT / "db" / "pip-cache"
FETCH_TIMEOUT = int(CG_CFG.get("fetch", {}).get("timeout_per_wheel", 300))
FETCH_WORKERS = int(CG_CFG.get("fetch", {}).get("workers", 2))
POOL_CFG = CG_CFG.get("pool", {}) or {}
POOL_MAX_GB = int(POOL_CFG.get("max_total_gb", 200))
POOL_MIN_FILE_MB = int(POOL_CFG.get("min_file_size_for_piece_resume_mb", 10))
POOL_TARGET = int(POOL_CFG.get("piece_target_count", 256))
POOL_MIN_MB = int(POOL_CFG.get("piece_min_mb", 1))
POOL_MAX_MB = int(POOL_CFG.get("piece_max_mb", 16))
POOL_DAMAGE_PCT = int(POOL_CFG.get("piece_damage_percent", 20))
POOL_CHECKSUM_FOR_PIECES = str(POOL_CFG.get("checksum_type_for_pieces", "sha256"))

def _db_path_for():
    """Return live central.db path, relative to ROOT only."""
    try:
        cfg_db = CG_CFG.get("storage", {}).get("db_path", "") or ""
        if cfg_db:
            p = Path(cfg_db)
            if p.is_absolute():
                p = Path(p.name)
                p = DB_DIR / p
            else:
                p = ROOT / p
            if p.exists() and p.stat().st_size > 0:
                return p
        cand = DB_DIR / "central.db"
        if cand.exists() and cand.stat().st_size > 0:
            return cand
        return cand
    except Exception:
        return DB_DIR / "central.db"

def _log_to_jsonl(tool, std, level, message):
    try:
        log_rel = CG_CFG.get("guardian", {}).get("log_file", "") or CG_CFG.get("logging", {}).get("log_file", "") or "logs/cg-errors.jsonl"
        log_path = Path(log_rel)
        if log_path.is_absolute():
            log_path = Path("logs/cg-errors.jsonl")
        else:
            log_path = ROOT / log_path
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "a") as f:
            f.write(json.dumps({"time": time.time(), "tool": tool, "std": std, "level": level, "message": message, "status": "OPEN"}) + "\n")
    except Exception:
        pass

def log_error(tool, std="", level="ERROR", message="", status="OPEN"):
    """Print + carbon-copy to DB + jsonl."""
    _log_to_jsonl(tool, std, level, message)
    try:
        db = _db_path_for()
        if db is None or not db.exists() or db.stat().st_size == 0:
            print(f"[CG-FETCH] DB missing/0-byte, NOT creating new file: {message[:120]}", flush=True)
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
        print(f"[CG-FETCH] log_error failed: {e2} | original: {message[:120]}", flush=True)
    return None

def _record_download(job_id, package, version, spec, status, error_code="", error_msg=""):
    """Record one fetch attempt in downloads table. Best-effort, never crash fetch."""
    try:
        db = _db_path_for()
        if db is None or not db.exists():
            return
        con = sqlite3.connect(str(db), timeout=10)
        try:
            cols = [r[1] for r in con.execute("PRAGMA table_info(downloads)")]
            if "job_id" not in cols:
                return
            con.execute(
                "INSERT INTO downloads (job_id, package_name, version, spec, status, error_code, error_msg, time) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (job_id or "", package, version, spec, status, error_code, error_msg, time.time()),
            )
            con.commit()
        finally:
            con.close()
    except Exception:
        pass

def _register_file(wheel_path, package, version):
    """Insert / update files row for a downloaded wheel. last_used = now."""
    try:
        db = _db_path_for()
        if db is None or not db.exists():
            return
        con = sqlite3.connect(str(db), timeout=10)
        try:
            cols = [r[1] for r in con.execute("PRAGMA table_info(files)")]
            if "last_used" not in cols:
                return
            try:
                db_path_str = str(Path(wheel_path).relative_to(ROOT))
            except Exception:
                db_path_str = str(Path(wheel_path).name)
            now = time.time()
            con.execute(
                "INSERT OR REPLACE INTO cg_files "
                "(name, original, size, mtime, checksum_type, checksum, source_url, piece_size_mb, piece_count, double_suffix, status, last_used, age_days, folder, path) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (wheel_path.name, wheel_path.name, wheel_path.stat().st_size, wheel_path.stat().st_mtime,
                 "", "", "", 0, 0, 0, "OK", int(now), 0, "wheels", db_path_str),
            )
            con.commit()
        finally:
            con.close()
    except Exception:
        pass
