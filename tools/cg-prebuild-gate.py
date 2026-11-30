#!/usr/bin/env python3
"""
CG Prebuild Gate - Pre-build dependency gate. (CG 1.1)

Language: English only (code, comments, logs).
Chat with the owner is Malay, code is English - for 【entity-GitHub¦canonical_name=GitHub】 / DockerHub.

Rules:
    1. Keep print for user to see + carbon-copy to DB.
    2. Single place only: central.db, table cg_errors. No jsonl.
    3. Every function has try/except, in except call log_error().
    4. One config file only: config/cg-config.yaml. No hardcode.
    5. DO NOT hardcode absolute mounts in PY. Use ROOT + relative paths.
    6. Exact wheel match only: name + "-" + version + "-" prefix. No substring match.
    7. MISSING is a gate result, not an error - print only, do NOT spam cg_errors.
    8. Exit 0 = ALL READY, 2 = some MISSING (no auto-fetch / dry-run),
     3 = auto-fetch failed / crash.

Used by Dia2 dev.sh gate: check -> if MISSING, auto-fetch via API or cg-fetch,
wait for READY, check again. Never build on MISSING.
"""
import argparse
import pathlib
import re
import sqlite3
import subprocess
import sys
import time
import traceback
import sys as _sys2
try:
    _sys2.path.insert(0, str(pathlib.Path(__file__).parent))
    from cg_timing import log_timing, now_ns
except Exception:
    import time as _time
    def now_ns():
        return _time.time_ns()
    def log_timing(tool, operation, fname, start_ns, end_ns, status, size=0, repo=""):
        return (end_ns - start_ns) // 1_000_000_000

# [STRIPPED 75 bytes]
# Paths - resolve ROOT as folder containing config/cg-config.yaml
# [STRIPPED 75 bytes]
_p = pathlib.Path(__file__).absolute().parent
while _p != _p.parent and not (_p / "config" / "cg-config.yaml").exists():
    _p = _p.parent
ROOT = _p
DB_DIR = ROOT / "db"
CONFIG_FILE = ROOT / "config" / "cg-config.yaml"

# [STRIPPED 75 bytes]
# Config - single YAML
# [STRIPPED 75 bytes]
try:
    import yaml as _yaml
    _CFG_PATH = ROOT / "config" / "cg-config.yaml"
    CG_CFG = _yaml.safe_load(_CFG_PATH.read_text()) or {} if _CFG_PATH.exists() else {}
except Exception:
    CG_CFG = {}
    _CFG_PATH = None

WHEELS = ROOT / "wheels"
PKG_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?$")
VER_RE = re.compile(r"^\d+(\.\d+)*([a-zA-Z0-9.+-]+)?$")

def _db_path_for():
    """Return live central.db path."""
    candidates = []
    cfg_db = CG_CFG.get("storage", {}).get("db_path", "")
    if cfg_db:
        _cp = pathlib.Path(cfg_db)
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
    """
    Print + carbon-copy to cg_errors. Local implementation on purpose:
    DO NOT import tools/cg-log.py - tools is not mounted in container.
    """
    try:
        db = _db_path_for()
        if db is None or not db.exists() or db.stat().st_size == 0:
            print(f"[GATE] DB missing/0-byte, NOT creating new file: {message[:120]}", flush=True)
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
        print(f"[GATE] log_error failed: {e2} | original: {message[:120]}", flush=True)
    return None

def parse_lock(lock_path):
    """Parse lock file: lines NAME==VERSION. Skip blank / comment / invalid lines."""
    try:
        lp = pathlib.Path(lock_path)
        if not lp.is_file():
            print(f"[GATE] ERROR Lock file not found: {lock_path}", flush=True)
            log_error("cg-prebuild-gate", "", "ERROR", f"Lock file not found: {lock_path}", "OPEN")
            raise SystemExit(2)
        reqs = []
        for line in lp.read_text().splitlines():
            s = line.strip()
            if not s or s.startswith("#") or s.startswith("-"):
                continue
            m = re.match(r"^([A-Za-z0-9_.\-]+)==([^\s;]+)", s)
            if not m:
                print(f"[GATE] SKIP invalid lock line (no ==): {s}", flush=True)
                continue
            name, ver = m.group(1).strip(), m.group(2).strip()
            if not PKG_RE.match(name) or not VER_RE.match(ver):
                print(f"[GATE] SKIP invalid lock line: {s}", flush=True)
                continue
            reqs.append((name, ver))
        return reqs
    except SystemExit:
        raise
    except Exception as e:
        print(f"[GATE] ERROR parse_lock {lock_path}: {e}", flush=True)
        log_error("cg-prebuild-gate", "", "ERROR", f"parse_lock failed {lock_path}: {e} | {traceback.format_exc()}", "OPEN")
        raise

def find_artifact(name, version):
    """
    Exact match only: normalized_name + "-" + version + "-" prefix.
    "9.19" must NOT match "9.19.0.56". Checks .whl, .tar.gz, .zip.
    """
    try:
        norm = name.lower().replace("-", "_")
        prefix = f"{norm}-{version}-"
        for ext in ("*.whl", "*.tar.gz", "*.zip"):
            for f in WHEELS.glob(ext):
                if f.name.lower().startswith(prefix):
                    return f
        return None
    except Exception as e:
        print(f"[GATE] ERROR find_artifact {name}=={version}: {e}", flush=True)
        log_error("cg-prebuild-gate", "", "ERROR", f"find_artifact failed {name}=={version}: {e} | {traceback.format_exc()}", "OPEN")
        raise

def main():
    t_start = now_ns()
    ap = argparse.ArgumentParser()
    ap.add_argument("--lock", required=True)
    ap.add_argument("--auto-fetch", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--max-retries", type=int, default=3)
    ap.add_argument("--wheels-dir", default=None)
    ap.add_argument("--std", default="")
    args = ap.parse_args()
    global WHEELS
    if args.wheels_dir:
        WHEELS = pathlib.Path(args.wheels_dir)
    try:
        reqs = parse_lock(args.lock)
        missing = []
        for name, ver in reqs:
            f = find_artifact(name, ver)
            if not f:
                missing.append((name, ver))
                # MISSING is a gate result, not an error - print only.
                print(f"[GATE] MISSING {name}=={ver}")
        if not missing:
            print(f"[GATE] ALL READY {len(reqs)} - can build.", flush=True)
            log_timing("cg-prebuild-gate", "gate", args.lock, t_start, now_ns(), "OK", 0, "")
            return 0
        print(f"[GATE] MISSING {len(missing)}/{len(reqs)} - fetch first, then check again", flush=True)
        if args.dry_run or not args.auto_fetch:
            log_timing("cg-prebuild-gate", "gate", args.lock, t_start, now_ns(), "MISSING", 0, "")
            return 2
        for attempt in range(1, args.max_retries + 1):
            print(f"[GATE] Auto-fetch attempt {attempt}/{args.max_retries} - {len(missing)} missing", flush=True)
            r = subprocess.run(
                [sys.executable, str(ROOT / "tools" / "cg-fetch.py"), "--lock", args.lock, "--std", args.std],
                capture_output=False,
            )
            if r.returncode != 0:
                print(f"[GATE] cg-fetch exited {r.returncode} on attempt {attempt}", flush=True)
            still = [(n, v) for n, v in missing if not find_artifact(n, v)]
            if not still:
                print(f"[GATE] ALL READY {len(reqs)} - can build.", flush=True)
                log_timing("cg-prebuild-gate", "gate", args.lock, t_start, now_ns(), "OK", 0, "")
                return 0
            missing = still
        print(f"[GATE] NEED ADMIN - auto-fetch failed {args.max_retries}x: {missing}", flush=True)
        log_error("cg-prebuild-gate", args.std, "ERROR", f"NEED ADMIN - auto-fetch failed {args.max_retries}x: {missing}", "OPEN")
        log_timing("cg-prebuild-gate", "gate", args.lock, t_start, now_ns(), "NEED_ADMIN", 0, "")
        return 3
    except SystemExit:
        raise
    except Exception as e:
        print(f"[GATE] ERROR: {e}", flush=True)
        log_error("cg-prebuild-gate", args.std, "ERROR", f"gate crash: {e} | {traceback.format_exc()}", "OPEN")
        log_timing("cg-prebuild-gate", "gate", args.lock, t_start, now_ns(), "ERROR", 0, "")
        return 3

if __name__ == "__main__":
    raise SystemExit(main())
