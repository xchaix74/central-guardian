#!/usr/bin/env python3
"""CG Fetch Core - orchestration: parse_lock, find_wheel, download_one, download_url.
Uses cg_fetch_common + cg_fetch_pool + cg_fetch_pypi. No CLI argparse here.
Timing: cg_timing shared, INTEGER ns only. Log per stage: local_hit, pool_hit, pypi_direct, pip_download, fetch_one.
English only in code, comments, logs.
"""
from __future__ import annotations
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from cg_fetch_common import CG_CFG, ROOT, DEFAULT_WHEELS, DEFAULT_PIP_CACHE, FETCH_TIMEOUT, FETCH_WORKERS, _db_path_for, _record_download, _register_file, log_error
from cg_fetch_pool import _copy_to_pool, _find_pool_wheel, _patch_pool_file, _sha1_of
from cg_fetch_pypi import _fetch_via_pypi_direct

sys.path.insert(0, str(Path(__file__).parent))
try:
    from cg_timing import log_timing, now_ns
except Exception:
    def now_ns():
        return time.time_ns()
    def log_timing(tool, operation, fname, start_ns, end_ns, status, size=0, repo=""):
        return (end_ns - start_ns) // 1_000_000_000

def parse_lock(lock_path):
    try:
        import yaml as _yaml
        data = _yaml.safe_load(Path(lock_path).read_text()) or {}
        if isinstance(data, dict):
            pkgs = data.get("packages") or data.get("wheels") or data.get("dependencies") or []
        elif isinstance(data, list):
            pkgs = data
        else:
            pkgs = []
        out = []
        for e in pkgs:
            if isinstance(e, str):
                m = re.match(r"^([A-Za-z0-9_.\-]+)==(.+)$", e.strip())
                if m:
                    out.append({"name": m.group(1), "version": m.group(2).strip()})
            elif isinstance(e, dict):
                n = e.get("name") or e.get("package") or ""
                v = e.get("version") or e.get("ver") or ""
                if n and v:
                    out.append({"name": str(n), "version": str(v)})
        return out
    except Exception as e:
        print(f"[CG-FETCH] parse_lock fail {lock_path}: {e}", flush=True)
        return []

def find_wheel(wheels_dir, name, ver):
    try:
        norm = name.lower().replace("-", "_")
        prefix = f"{norm}-{ver}-"
        d = Path(wheels_dir)
        if not d.exists():
            return None
        for p in d.glob("*.whl"):
            if p.name.lower().startswith(prefix):
                return p
        return None
    except Exception:
        return None

def download_url(url, sha1_want="", dry_run=False):
    """Download one URL to wheels dir, verify sha1 if given, copy to pool. Return Path or None."""
    t_start = now_ns()
    try:
        import urllib.request
        fname = url.split("/")[-1].split("?")[0].split("#")[0] or "download.bin"
        if dry_run:
            print(f"[CG-FETCH] DRY-RUN download_url {url} -> {fname}", flush=True)
            return None
        wheels_dir = Path(CG_CFG.get("fetch", {}).get("wheels_dir", str(DEFAULT_WHEELS)))
        wheels_dir.mkdir(parents=True, exist_ok=True)
        dest = wheels_dir / fname
        if dest.exists() and not sha1_want:
            print(f"[CG-FETCH] EXISTS {dest.name}", flush=True)
            log_timing("cg-fetch", "fetch_one", fname, t_start, now_ns(), "EXISTS", dest.stat().st_size, url)
            return dest
        tmpdir = tempfile.mkdtemp(prefix="cg-fetch-url-")
        tmp_path = Path(tmpdir) / fname
        t_wget = now_ns()
        req = urllib.request.Request(url, headers={"User-Agent": "CG/2.0.0"})
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT) as r:
            with open(tmp_path, "wb") as f:
                while True:
                    b = r.read(1024 * 1024)
                    if not b:
                        break
                    f.write(b)
        log_timing("cg-fetch", "wget", fname, t_wget, now_ns(), "OK", tmp_path.stat().st_size, url)
        if sha1_want:
            t_sha = now_ns()
            got = _sha1_of(tmp_path).lower()
            log_timing("cg-fetch", "sha1", fname, t_sha, now_ns(), "OK", tmp_path.stat().st_size, url)
            if got != sha1_want.lower():
                print(f"[CG-FETCH] SHA1 mismatch url {fname} got={got} want={sha1_want}", flush=True)
                log_timing("cg-fetch", "fetch_one", fname, t_start, now_ns(), "FAIL", 0, url)
                return None
        shutil.copy2(str(tmp_path), str(dest))
        _copy_to_pool(dest, "", "", url)
        log_timing("cg-fetch", "fetch_one", fname, t_start, now_ns(), "OK", dest.stat().st_size, url)
        return dest
    except Exception as e:
        print(f"[CG-FETCH] download_url fail {url}: {e}", flush=True)
        log_error("cg-fetch", "", "ERROR", f"download_url failed {url}: {e}", "OPEN")
        log_timing("cg-fetch", "fetch_one", url, t_start, now_ns(), "FAIL", 0, url)
        return None

def download_one(args):
    """Fetch all packages in lock file. Returns (ok_count, fail_count)."""
    t_all = now_ns()
    try:
        lock_path = getattr(args, "lock", "") or ""
        wheels_dir = Path(getattr(args, "wheels", "") or CG_CFG.get("fetch", {}).get("wheels_dir", str(DEFAULT_WHEELS)))
        pip_cache = Path(getattr(args, "pip_cache", "") or CG_CFG.get("fetch", {}).get("pip_cache", str(DEFAULT_PIP_CACHE)))
        dry_run = bool(getattr(args, "dry_run", False))
        std = getattr(args, "std", "") or ""
        workers = int(getattr(args, "workers", 0) or FETCH_WORKERS)
        pkgs = parse_lock(lock_path)
        if not pkgs:
            print(f"[CG-FETCH] No packages in lock {lock_path}", flush=True)
            return (0, 0)
        wheels_dir.mkdir(parents=True, exist_ok=True)
        pip_cache.mkdir(parents=True, exist_ok=True)
        ok = 0
        fail = 0
        for e in pkgs:
            name = e["name"]
            ver = e["version"]
            spec = f"{name}=={ver}"
            job_id = f"{name}-{ver}-{int(time.time())}"
            t_one = now_ns()
            try:
                if dry_run:
                    print(f"[CG-FETCH] DRY-RUN {spec}", flush=True)
                    ok += 1
                    continue
                local = find_wheel(wheels_dir, name, ver)
                if local:
                    print(f"[CG-FETCH] LOCAL HIT {spec} {local.name}", flush=True)
                    _copy_to_pool(local, name, ver, "")
                    _record_download(job_id, name, ver, spec, "OK")
                    log_timing("cg-fetch", "fetch_one", spec, t_one, now_ns(), "LOCAL_HIT", local.stat().st_size, "")
                    ok += 1
                    continue
                pooled = _find_pool_wheel(name, ver)
                if pooled:
                    print(f"[CG-FETCH] POOL HIT {spec} {pooled.name}", flush=True)
                    _record_download(job_id, name, ver, spec, "OK")
                    log_timing("cg-fetch", "fetch_one", spec, t_one, now_ns(), "POOL_HIT", pooled.stat().st_size, "")
                    ok += 1
                    continue
                tmpdir = tempfile.mkdtemp(prefix="cg-fetch-s2-")
                got = _fetch_via_pypi_direct(name, ver, wheels_dir, tmpdir)
                if got:
                    print(f"[CG-FETCH] S2 OK {spec} {got.name}", flush=True)
                    _copy_to_pool(got, name, ver, "")
                    _register_file(got, name, ver)
                    _record_download(job_id, name, ver, spec, "OK")
                    log_timing("cg-fetch", "fetch_one", spec, t_one, now_ns(), "S2_OK", got.stat().st_size, "")
                    ok += 1
                    continue
                print(f"[CG-FETCH] S2 miss, pip download {spec}", flush=True)
                env = dict(os.environ)
                env["PIP_CACHE_DIR"] = str(pip_cache)
                t_pip = now_ns()
                cmd = [sys.executable, "-m", "pip", "download", "--no-deps", "-d", str(wheels_dir), spec]
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=FETCH_TIMEOUT, env=env)
                log_timing("cg-fetch", "pip_download", spec, t_pip, now_ns(), "OK" if r.returncode == 0 else "FAIL", 0, "")
                local2 = find_wheel(wheels_dir, name, ver)
                if r.returncode == 0 and local2:
                    print(f"[CG-FETCH] PIP OK {spec} {local2.name}", flush=True)
                    _copy_to_pool(local2, name, ver, "")
                    _register_file(local2, name, ver)
                    _record_download(job_id, name, ver, spec, "OK")
                    log_timing("cg-fetch", "fetch_one", spec, t_one, now_ns(), "PIP_OK", local2.stat().st_size, "")
                    ok += 1
                    continue
                print(f"[CG-FETCH] FAIL {spec} pip rc={r.returncode} {r.stderr[-500:]}", flush=True)
                _record_download(job_id, name, ver, spec, "FAIL", "PIP_FAIL", r.stderr[-500:])
                log_timing("cg-fetch", "fetch_one", spec, t_one, now_ns(), "FAIL", 0, "")
                fail += 1
            except Exception as e2:
                print(f"[CG-FETCH] FAIL {spec}: {e2}", flush=True)
                log_error("cg-fetch", std, "ERROR", f"download_one failed {spec}: {e2} | {traceback.format_exc()}", "OPEN")
                _record_download(job_id, name, ver, spec, "FAIL", "EXCEPTION", str(e2)[:500])
                log_timing("cg-fetch", "fetch_one", spec, t_one, now_ns(), "FAIL", 0, "")
                fail += 1
        print(f"[CG-FETCH] DONE ok={ok} fail={fail} total={len(pkgs)}", flush=True)
        log_timing("cg-fetch", "fetch_all", Path(lock_path).name, t_all, now_ns(), "OK" if fail == 0 else "PARTIAL", 0, "")
        return (ok, fail)
    except Exception as e:
        print(f"[CG-FETCH] download_one fatal: {e}", flush=True)
        log_error("cg-fetch", "", "ERROR", f"download_one fatal: {e} | {traceback.format_exc()}", "OPEN")
        log_timing("cg-fetch", "fetch_all", "lock", t_all, now_ns(), "FAIL", 0, "")
        return (0, 1)
