#!/usr/bin/env python3
"""cg-fetch-hf: fetch HF model file into CG pool, flat name.
Pool name: <flat_original>.hf-<org>--<model>--<revision>.sha256.<checksum>
HF API only. Download wget -4 -c only. HF_TOKEN from env only.
Pool is truth, DB is index only. Never overwrite pool file if HIT.
Timing: cg_timing shared, INTEGER ns only. Pieces: cg-pool-pieces create_pieces.
"""
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from cg_timing import log_timing, now_ns

_p = Path(__file__).absolute().parent
while _p != _p.parent and not (_p / "config" / "cg-config.yaml").exists():
    _p = _p.parent
ROOT = _p

def _find_pool_dir():
    for cand in [ROOT.parent / "cg-cache" / "pool", ROOT / "cg-cache" / "pool", ROOT / "pool"]:
        if cand.exists():
            return cand
    return ROOT.parent / "cg-cache" / "pool"

POOL = _find_pool_dir()
HF_API = "https://huggingface.co/api/models"

def log_error(msg):
    try:
        db = ROOT / "db" / "central.db"
        if not db.exists() or db.stat().st_size == 0:
            return
        con = sqlite3.connect(str(db), timeout=10)
        try:
            con.execute(
                "INSERT INTO cg_errors (time, tool, std, level, message, status) VALUES (?,?,?,?,?,?)",
                (time.time(), "cg-fetch-hf", "", "ERROR", msg, "OPEN"),
            )
            con.commit()
        finally:
            con.close()
    except Exception:
        pass

def hf_headers():
    h = {"User-Agent": "central-guardian/2.0.0"}
    tok = os.environ.get("HF_TOKEN", "")
    if tok:
        h["Authorization"] = f"Bearer {tok}"
    return h

def hf_file_list(repo, revision):
    url = f"{HF_API}/{repo}/tree/{revision}?recursive=True"
    req = urllib.request.Request(url, headers=hf_headers())
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode())
    except Exception as e:
        return {"ok": False, "error": f"HF API fail {repo}@{revision}: {e}"}
    out = []
    for item in data:
        if item.get("type") != "file":
            continue
        out.append({"path": item.get("path", ""), "sha256": item.get("lfs", {}).get("sha256", "") or "", "size": item.get("size", 0)})
    return {"ok": True, "files": out}

def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def fetch_one(repo, rfilename, revision):
    t_start = now_ns()
    org, _, model = repo.partition("/")
    if not org or not model:
        return {"ok": False, "error": f"bad repo {repo}, use org/model"}
    listing = hf_file_list(repo, revision)
    if not listing["ok"]:
        return listing
    target = None
    for f in listing["files"]:
        if f["path"] == rfilename:
            target = f
            break
    if not target:
        return {"ok": False, "error": f"file not in repo {repo}@{revision}: {rfilename}"}
    hf_sha = target.get("sha256", "")
    flat_original = f"{org}--{model}--{revision}--{rfilename.replace('/', '--')}"
    POOL.mkdir(parents=True, exist_ok=True)
    for p in sorted(POOL.glob(flat_original + ".hf-*")):
        if p.is_file() and not p.name.endswith(".pieces"):
            dur = log_timing("cg-fetch-hf", "pool_hit_check", p.name, t_start, now_ns(), "POOL_HIT", 0, repo)
            return {"ok": True, "status": "POOL_HIT", "pool_file": p.name, "rfilename": rfilename, "repo": repo, "revision": revision, "duration_s": dur}
    url = f"https://huggingface.co/{repo}/resolve/{revision}/{rfilename}"
    tmp = POOL / f".tmp-hf-{flat_original}"
    env = dict(os.environ)
    if os.environ.get("HF_TOKEN"):
        cmd = ["wget", "-4", "-c", "--header", f"Authorization: Bearer {os.environ['HF_TOKEN']}", "-O", str(tmp), url]
    else:
        cmd = ["wget", "-4", "-c", "-O", str(tmp), url]
    t_wget = now_ns()
    r = subprocess.run(cmd, capture_output=True, text=True, env=env)
    log_timing("cg-fetch-hf", "wget", flat_original, t_wget, now_ns(), "OK" if r.returncode == 0 else "FAIL", 0, repo)
    if r.returncode != 0 or not tmp.exists():
        log_error(f"wget fail {url}: {r.stderr[-500:]}")
        return {"ok": False, "error": f"wget fail {url}: {r.stderr[-500:]}"}
    t_sha = now_ns()
    checksum = hf_sha if hf_sha else sha256_file(tmp)
    log_timing("cg-fetch-hf", "sha256", flat_original, t_sha, now_ns(), "OK", 0, repo)
    pool_name = f"{flat_original}.hf-{org}--{model}--{revision}.sha256.{checksum}"
    dest = POOL / pool_name
    if dest.exists():
        tmp.unlink(missing_ok=True)
        dur = log_timing("cg-fetch-hf", "pool_hit_check", pool_name, t_start, now_ns(), "POOL_HIT", 0, repo)
        return {"ok": True, "status": "POOL_HIT", "pool_file": pool_name, "rfilename": rfilename, "repo": repo, "revision": revision, "duration_s": dur}
    tmp.rename(dest)
    size = dest.stat().st_size
    t_pieces = now_ns()
    try:
        from cg_pool_pieces import create_pieces
        create_pieces(dest, source_url=url)
    except Exception as exc:
        log_error(f"create_pieces fail {pool_name}: {exc}")
    log_timing("cg-fetch-hf", "pieces_write", pool_name, t_pieces, now_ns(), "OK", size, repo)
    dur = log_timing("cg-fetch-hf", "wget_plus_sha256", pool_name, t_start, now_ns(), "POOL_SAVED", size, repo)
    return {"ok": True, "status": "POOL_SAVED", "pool_file": pool_name, "rfilename": rfilename, "repo": repo, "revision": revision, "size": size, "duration_s": dur}

def main():
    args = sys.argv[1:]
    repo = ""
    rfilename = ""
    revision = "main"
    do_all = False
    i = 0
    while i < len(args):
        if args[i] == "--hf" and i + 1 < len(args):
            repo = args[i + 1]; i += 2
        elif args[i] == "--file" and i + 1 < len(args):
            rfilename = args[i + 1]; i += 2
        elif args[i] == "--revision" and i + 1 < len(args):
            revision = args[i + 1]; i += 2
        elif args[i] == "--all":
            do_all = True; i += 1
        else:
            i += 1
    if not repo:
        print({"ok": False, "error": "use --hf org/model --file <rfilename> [--revision main] or --hf org/model --all"})
        return 2
    if do_all:
        listing = hf_file_list(repo, revision)
        if not listing["ok"]:
            print(listing); return 2
        for f in listing["files"]:
            print(fetch_one(repo, f["path"], revision))
        return 0
    if not rfilename:
        print({"ok": False, "error": "need --file <rfilename> or --all"})
        return 2
    print(fetch_one(repo, rfilename, revision))
    return 0

if __name__ == "__main__":
    sys.exit(main())
