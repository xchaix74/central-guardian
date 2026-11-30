#!/usr/bin/env python3
"""
CG Check - Check lock vs CG. (CG 1.1)

Language: English only (code, comments, logs).
Chat with the owner is Malay, code is English - for 【entity-GitHub¦canonical_name=GitHub】 / DockerHub.

Rules:
    1. Keep print for user to see + carbon-copy to DB.
    2. Single place only: central.db, table cg_errors. No jsonl.
    3. Every function has try/except, in except call log_error().
    4. One config file only: config/cg-config.yaml. No hardcode.
    5. DO NOT hardcode absolute mounts in PY. Use ROOT + relative paths.
    6. Exact wheel match only: name + "-" + version + "-" prefix. No substring match.
    7. MISSING is a check result, not an error - print only, do NOT spam cg_errors.
    8. Exit 0 = ALL READY, 2 = some MISSING, 3 = crash.

Used by Dia2 dev.sh gate: if check exits 2, dev.sh must POST /api/fetch,
wait for READY, then check again. Never build on MISSING.
"""
import argparse
import re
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

DEFAULT_WHEELS = ROOT / "db" / "wheels"
PKG_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?$")
VER_RE = re.compile(r"^\d+(\.\d+)*([a-zA-Z0-9.+-]+)?$")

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
            print(f"[CG-CHECK] DB missing/0-byte, NOT creating new file: {message[:120]}", flush=True)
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
        print(f"[CG-CHECK] log_error failed: {e2} | original: {message[:120]}", flush=True)
    return None

def parse_lock(p):
    """Parse lock file: lines NAME==VERSION. Skip blank / comment / invalid lines."""
    try:
        out = []
        for line in Path(p).read_text().splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            if "==" not in s:
                print(f"[CG-CHECK] SKIP invalid lock line (no ==): {s}", flush=True)
                continue
            n, v = s.split("==", 1)
            n = n.strip()
            v = v.strip()
            if not PKG_RE.match(n) or not VER_RE.match(v):
                print(f"[CG-CHECK] SKIP invalid lock line: {s}", flush=True)
                continue
            out.append((n, v))
        return out
    except Exception as e:
        print(f"[CG-CHECK] ERROR reading lock {p}: {e}", flush=True)
        log_error("cg-check", "", "ERROR", f"parse_lock failed {p}: {e} | {traceback.format_exc()}", "OPEN")
        raise

def find(wheels, n, v):
    """
    Exact match only: normalized_name + "-" + version + "-" prefix.
    "9.19" must NOT match "9.19.0.56".
    """
    try:
        norm = n.lower().replace("-", "_")
        prefix = f"{norm}-{v}-"
        for f in Path(wheels).glob("*.whl"):
            if f.name.lower().startswith(prefix):
                return f
        return None
    except Exception as e:
        print(f"[CG-CHECK] ERROR find {n}=={v}: {e}", flush=True)
        log_error("cg-check", "", "ERROR", f"find failed {n}=={v}: {e} | {traceback.format_exc()}", "OPEN")
        raise

def main():
    t_start = now_ns()
    ap = argparse.ArgumentParser()
    ap.add_argument("--lock", required=True)
    ap.add_argument("--wheels", default=str(DEFAULT_WHEELS))
    ap.add_argument("--std", default="")
    a = ap.parse_args()
    try:
        pkgs = parse_lock(a.lock)
        missing = []
        for n, v in pkgs:
            f = find(a.wheels, n, v)
            if not f:
                missing.append((n, v))
                # MISSING is a check result, not an error - print only.
                print(f"[CG-CHECK] MISSING {n}=={v}")
        if missing:
            print(f"[CG-CHECK] MISSING {len(missing)}/{len(pkgs)} - POST /api/fetch, wait READY, check again", flush=True)
            log_timing("cg-check", "check", a.lock, t_start, now_ns(), "MISSING", 0, "")
            sys.exit(2)
        print(f"[CG-CHECK] ALL READY {len(pkgs)} - can build.", flush=True)
        log_timing("cg-check", "check", a.lock, t_start, now_ns(), "OK", 0, "")
    except SystemExit:
        raise
    except Exception as e:
        print(f"[CG-CHECK] ERROR: {e}", flush=True)
        log_error("cg-check", a.std, "ERROR", f"cg-check crash: {e} | {traceback.format_exc()}", "OPEN")
        log_timing("cg-check", "check", a.lock, t_start, now_ns(), "ERROR", 0, "")
        sys.exit(3)

if __name__ == "__main__":
    main()
