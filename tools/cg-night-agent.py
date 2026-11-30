#!/usr/bin/env python3
"""
Night Agent - RFC-0001. Retries FAIL list at night. (CG 1.1)

Language: English only (code, comments, logs).
Chat with the owner is Malay, code is English - for GitHub / DockerHub.

Rules:
    1. Keep print for user to see + carbon-copy to DB.
    2. Single place only: central.db, table cg_errors. No jsonl.
    3. Every function has try/except, in except call log_error().
    4. One config file only: config/cg-config.yaml. No hardcode.
    5. DO NOT hardcode absolute mounts in PY. Use ROOT + relative paths.
    6. FAIL -> READY only after real download + exact wheel match verify.
     An entry leaves the FAIL file only when its wheel exists after fetch.
    7. Validate every FAIL entry (pkg + ver) before writing it to a lock file.
    8. Lock file is temporary - always cleaned up.

FAIL file format (JSON list): [{"pkg": "sphn", "ver": "0.2.1"}, ...]
"""
import argparse
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

# [STRIPPED 75 bytes]
# Paths - resolve ROOT as folder containing config/cg-config.yaml
# [STRIPPED 75 bytes]
_p = Path(__file__).absolute().parent
while _p != _p.parent and not (_p / "config" / "cg-config.yaml").exists():
    _p = _p.parent
ROOT = _p
DB_DIR = ROOT / "db"
WHEELS = ROOT / "wheels"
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

PKG_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?$")
VER_RE = re.compile(r"^\d+(\.\d+)*([a-zA-Z0-9.+-]+)?$")
FAIL = DB_DIR / "cg-fail.json"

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
    """
    Print + carbon-copy to cg_errors. Local implementation on purpose:
    DO NOT import tools/cg-log.py - tools is not mounted in container.
    """
    try:
        db = _db_path_for()
        if db is None or not db.exists() or db.stat().st_size == 0:
            print(f"[NIGHT] DB missing/0-byte, NOT creating new file: {message[:120]}", flush=True)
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
        print(f"[NIGHT] log_error failed: {e2} | original: {message[:120]}", flush=True)
    return None

def load_fails(fail_path):
    """Load FAIL file. Return list of validated (pkg, ver) pairs. Skip invalid entries."""
    try:
        if not fail_path.exists():
            print("[NIGHT] No FAIL file - nothing to retry", flush=True)
            return []
        try:
            raw = json.loads(fail_path.read_text(encoding="utf-8"))
        except Exception as e_json:
            print(f"[NIGHT] ERROR FAIL file is not valid JSON: {e_json}", flush=True)
            log_error("cg-night-agent", "", "ERROR", f"FAIL file invalid JSON {fail_path}: {e_json}", "OPEN")
            return []
        if not isinstance(raw, list):
            print("[NIGHT] ERROR FAIL file must be a JSON list", flush=True)
            log_error("cg-night-agent", "", "ERROR", f"FAIL file must be a JSON list: {fail_path}", "OPEN")
            return []
        fails = []
        for entry in raw:
            try:
                if not isinstance(entry, dict):
                    print(f"[NIGHT] SKIP invalid FAIL entry (not an object): {entry}", flush=True)
                    continue
                pkg = str(entry.get("pkg", "")).strip()
                ver = str(entry.get("ver", "")).strip()
                if not PKG_RE.match(pkg) or not VER_RE.match(ver):
                    print(f"[NIGHT] SKIP invalid FAIL entry: {entry}", flush=True)
                    continue
                fails.append((pkg, ver))
            except Exception as e_entry:
                print(f"[NIGHT] SKIP FAIL entry error: {e_entry}", flush=True)
                continue
        print(f"[NIGHT] Retrying {len(fails)} FAIL items", flush=True)
        return fails
    except Exception as e:
        print(f"[NIGHT] ERROR load FAIL: {e}", flush=True)
        log_error("cg-night-agent", "", "ERROR", f"load_fails failed {fail_path}: {e} | {traceback.format_exc()}", "OPEN")
        raise

def _wheel_exists(name, ver):
    """Exact match only: name + '-' + version + '-' prefix."""
    try:
        norm = name.lower().replace("-", "_")
        prefix = f"{norm}-{ver}-"
        for f in WHEELS.glob("*.whl"):
            if f.name.lower().startswith(prefix):
                return True
        return False
    except Exception:
        return False

def write_lock(fails):
    """Write validated FAIL entries to a temp lock file. Caller must delete it."""
    try:
        fd, tmp_name = tempfile.mkstemp(prefix="cg-night-lock-", suffix=".txt")
        tmp = Path(tmp_name)
        with open(fd, "w", encoding="utf-8") as fh:
            for pkg, ver in fails:
                fh.write(f"{pkg}=={ver}\n")
        return tmp
    except Exception as e:
        print(f"[NIGHT] ERROR write lock: {e}", flush=True)
        log_error("cg-night-agent", "", "ERROR", f"write_lock failed: {e} | {traceback.format_exc()}", "OPEN")
        raise

def run_fetch(tmp):
    """Run cg-fetch.py on the lock file. Return its exit code."""
    try:
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "cg-fetch.py"), "--lock", str(tmp)])
        print(f"[NIGHT] Fetch done returncode={r.returncode} - verifying wheels now.", flush=True)
        if r.returncode != 0:
            log_error("cg-night-agent", "", "ERROR", f"cg-fetch failed in night-agent returncode={r.returncode} lock={tmp}", "OPEN")
        return r.returncode
    except Exception as e:
        print(f"[NIGHT] ERROR run_fetch: {e}", flush=True)
        log_error("cg-night-agent", "", "ERROR", f"run_fetch failed: {e} | {traceback.format_exc()}", "OPEN")
        raise

def prune_fail_file(fail_path, fails):
    """Keep only entries still missing after fetch. READY entries leave the FAIL file."""
    try:
        still = [(pkg, ver) for pkg, ver in fails if not _wheel_exists(pkg, ver)]
        recovered = len(fails) - len(still)
        if recovered:
            print(f"[NIGHT] Recovered {recovered}/{len(fails)} - removed from FAIL file", flush=True)
        if not still:
            try:
                fail_path.unlink()
            except FileNotFoundError:
                pass
            print("[NIGHT] FAIL file empty - all recovered, file removed", flush=True)
        else:
            fail_path.write_text(
                json.dumps([{"pkg": p, "ver": v} for p, v in still], indent=2) + "\n", encoding="utf-8"
            )
            print(f"[NIGHT] {len(still)} still FAIL - kept in FAIL file", flush=True)
        return still
    except Exception as e:
        print(f"[NIGHT] ERROR prune FAIL file: {e}", flush=True)
        log_error("cg-night-agent", "", "ERROR", f"prune_fail_file failed: {e} | {traceback.format_exc()}", "OPEN")
        return fails

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fail-file", default=str(FAIL))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--std", default="")
    args = ap.parse_args()
    fail_path = Path(args.fail_file)
    try:
        fails = load_fails(fail_path)
        if not fails:
            return 0
        if args.dry_run:
            for pkg, ver in fails:
                status = "READY" if _wheel_exists(pkg, ver) else "MISSING"
                print(f"[NIGHT] DRY-RUN: {pkg}=={ver} -> {status}, nothing fetched", flush=True)
            return 0
        tmp = write_lock(fails)
        try:
            rc = run_fetch(tmp)
        finally:
            try:
                tmp.unlink()
            except Exception:
                pass
        # Verify: FAIL -> READY only after real download + exact match.
        prune_fail_file(fail_path, fails)
        return rc
    except Exception as e:
        print(f"[NIGHT] ERROR main: {e}", flush=True)
        log_error("cg-night-agent", args.std, "ERROR", f"cg-night-agent crash: {e} | {traceback.format_exc()}", "OPEN")
        return 1

if __name__ == "__main__":
    sys.exit(main())
