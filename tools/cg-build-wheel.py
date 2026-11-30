#!/usr/bin/env python3
"""
CG Build Wheel - Build wheel cp312 from sdist in builder container, save in CG. (CG 1.1)

Language: English only (code, comments, logs).
Chat with the owner is Malay, code is English - for GitHub / DockerHub.

Rules:
    1. Keep print for user to see + carbon-copy to DB.
    2. Single place only: central.db, table cg_errors. No jsonl.
    3. Every function has try/except, in except call log_error().
    4. One config file only: config/cg-config.yaml. No hardcode.
    5. DO NOT hardcode absolute mounts in PY. Use ROOT + relative paths.
    6. Exact wheel match only: name + "-" + version + "-" prefix. No substring match.
    7. Validate package + version before passing to docker. Never build shell strings
     from user input - use argument lists only.
    8. Successful build registers the wheel in files table, last_used = now.
    9. Always clean up /tmp/cg-build-* working directory.
"""
import argparse
import re
import shutil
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
PY_RE = re.compile(r"^3(1[0-2]|[0-9])$")  # 30..312, e.g. 312 = Python 3.12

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
            print(f"[CG-BUILD-WHEEL] DB missing/0-byte, NOT creating new file: {message[:120]}", flush=True)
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
        print(f"[CG-BUILD-WHEEL] log_error failed: {e2} | original: {message[:120]}", flush=True)
    return None

def _register_file(wheel_path, package, version):
    """Insert / update files row for a built wheel. last_used = now."""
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
                rel = Path(wheel_path).relative_to(ROOT)
                db_path_str = str(rel)
            except Exception:
                db_path_str = str(wheel_path)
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

def _find_existing(name, ver, py):
    """Exact match only: name + '-' + version + '-' prefix AND '-cp<py}-' tag."""
    try:
        norm = name.lower().replace("-", "_")
        prefix = f"{norm}-{ver}-"
        tag = f"-cp{py}-"
        for f in WHEELS.glob("*.whl"):
            lower = f.name.lower()
            if lower.startswith(prefix) and tag in lower:
                return f
        return None
    except Exception:
        return None

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--package", required=True, help='Example: "sphn==0.2.1"')
    ap.add_argument("--python", default="312", help="312 for cp312")
    ap.add_argument("--std", default="")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    try:
        m = re.match(r"^([A-Za-z0-9_.\-]+)==(.+)$", a.package)
        if not m:
            print("ERROR: Format must be NAME==VERSION, example sphn==0.2.1", flush=True)
            log_error("cg-build-wheel", a.std, "ERROR", f"Invalid format, must be NAME==VERSION: {a.package}", "OPEN")
            return 1
        name, ver = m.group(1).strip(), m.group(2).strip()
        if not PKG_RE.match(name) or not VER_RE.match(ver):
            print(f"ERROR: Invalid package or version: {a.package}", flush=True)
            log_error("cg-build-wheel", a.std, "ERROR", f"Invalid package or version: {a.package}", "OPEN")
            return 1
        py = a.python.strip()
        if not PY_RE.match(py):
            print(f"ERROR: Invalid --python, must be like 312 for cp312: {a.python}", flush=True)
            log_error("cg-build-wheel", a.std, "ERROR", f"Invalid --python: {a.python}", "OPEN")
            return 1
        WHEELS.mkdir(parents=True, exist_ok=True)
        existing = _find_existing(name, ver, py)
        if existing:
            print(f"READY: {existing.name} already exists in CG, no need to build", flush=True)
            return 0
        if a.dry_run:
            print(f"DRY-RUN: Would build {name}=={ver} cp{py} in builder container, nothing built", flush=True)
            return 0
        print(f"CG: {name}=={ver} cp{py} wheel missing in CG, building in builder container...", flush=True)
        # Python 3.12 -> image python:3.12-slim. 312 -> major 3, minor 12.
        minor = py[1:] if len(py) == 3 else py[1]
        img = f"python:3.{minor}-slim"
        # Timeout from YAML fetch.timeout_per_wheel, default 300. Build can take longer,
        # so allow 2x fetch timeout.
        build_timeout = int(CG_CFG.get("fetch", {}).get("timeout_per_wheel", 300)) * 2
        outdir = Path(tempfile.mkdtemp(prefix=f"cg-build-{name}-cp{py}-"))
        try:
            # Argument list only - never build a shell string from user input.
            # The inner bash -c script is fixed; only the spec is interpolated,
            # and spec was validated by PKG_RE / VER_RE above (no shell metachars).
            inner = (
                "apt-get update -qq && apt-get install -y --no-install-recommends "
                "build-essential cmake git > /tmp/apt.log 2>&1 && "
                f"pip wheel '{name}=={ver}' --no-deps -w /out && ls -lh /out/"
            )
            cmd = ["docker", "run", "--rm", "-v", f"{outdir}:/out", img, "bash", "-c", inner]
            print(f"RUN: docker run --rm -v {outdir}:/out {img} bash -c <build-script>", flush=True)
            try:
                r = subprocess.run(cmd, timeout=build_timeout)
            except subprocess.TimeoutExpired:
                print(f"FAILED: Builder container timed out after {build_timeout}s.", flush=True)
                log_error("cg-build-wheel", a.std, "ERROR", f"Builder container timeout {a.package} after {build_timeout}s", "OPEN")
                return 1
            if r.returncode != 0:
                print(f"FAILED: Builder container failed, exit {r.returncode}. Check docker log above.", flush=True)
                log_error("cg-build-wheel", a.std, "ERROR", f"Builder container failed {a.package} exit {r.returncode}", "OPEN")
                return 1
            wheels = list(outdir.glob("*.whl"))
            if not wheels:
                print(f"FAILED: No .whl in {outdir}", flush=True)
                log_error("cg-build-wheel", a.std, "ERROR", f"No .whl produced in {outdir} for {a.package}", "OPEN")
                return 1
            for w in wheels:
                dest = WHEELS / w.name
                shutil.copy(str(w), str(dest))
                _register_file(dest, name, ver)
                print(f"READY: {w.name} -> {dest}", flush=True)
            return 0
        finally:
            try:
                shutil.rmtree(outdir, ignore_errors=True)
            except Exception:
                pass
    except Exception as e:
        print(f"[CG-BUILD-WHEEL] ERROR: {e}", flush=True)
        log_error("cg-build-wheel", a.std, "ERROR", f"cg-build-wheel crash {a.package}: {e} | {traceback.format_exc()}", "OPEN")
        return 1

if __name__ == "__main__":
    sys.exit(main())
