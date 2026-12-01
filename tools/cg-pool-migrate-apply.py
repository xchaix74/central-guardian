#!/usr/bin/env python3
"""CG Pool Migrate Apply - copy to pool, no move, no delete source.
Default is dry-run. Use --apply to actually copy.
Accepts --dry-run and --apply.
One read per file: hash + copy + pieces in same pass.
Errors go to central.db cg_errors only. No jsonl, not to screen."""
from __future__ import annotations
import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
import time
from pathlib import Path

CODE_SUFFIX = {".py", ".pyc", ".ipynb", ".cc", ".hh", ".c", ".h", ".sh", ".in", ".am", ".md", ".rst"}

def _abs(p):
    return Path(p).absolute()

def find_root():
    here = _abs(__file__).parent
    cur = here
    for _ in range(6):
        if (cur / "config" / "cg-config.yaml").exists():
            return cur
        if cur.parent == cur:
            break
        cur = cur.parent
    return here

def find_cache(root):
    for cand in [root.parent / "cg-cache", root / "cg-cache", root / "cg-cache"]:
        if cand.exists():
            return cand
    return root.parent / "cg-cache"

def is_internal(p):
    s = str(p)
    if "/http-v2/" in s:
        return True
    if "/pip-cache/wheels/" in s:
        return True
    if p.name in ("origin.json", "origin.json.gz", "token", "stored_tokens", "CACHEDIR.TAG"):
        return True
    if "/refs/" in s:
        return True
    if "/blobs/" in s:
        return True
    if "/.no_exist/" in s:
        return True
    if "/.git/" in s:
        return True
    if p.suffix in (".body", ".tmp", ".lock"):
        return True
    if p.suffix == ".json" and "pip-cache" in s:
        return True
    if p.name in ("version.txt", "version_diffusers_cache.txt") and "hub" in s:
        return True
    if p.name.startswith("."):
        return True
    return False

def context_for(path, cache):
    try:
        rel = path.relative_to(cache)
    except Exception:
        return ""
    parts = rel.parts
    if len(parts) < 2:
        return ""
    bucket = parts[0]
    if bucket == "hf-cache":
        if "datasets" in parts:
            idx = parts.index("datasets")
            if idx + 1 < len(parts):
                return parts[idx + 1].replace("___", "--").replace("__", "--")
        for part in parts:
            if part.startswith("datasets--"):
                return part[len("datasets--"):]
        for part in parts:
            if part.startswith("models--"):
                return part[len("models--"):]
        if "transformers_modules" in parts:
            idx = parts.index("transformers_modules")
            if idx + 1 < len(parts):
                return parts[idx + 1]
        return "hf"
    if bucket == "models-cache":
        return path.parent.name
    if bucket in ("wheels-cache", "pip-cache"):
        return ""
    return path.parent.name

def piece_size_for(file_size: int):
    if file_size < 10 * 1024 * 1024:
        return None
    raw_mb = (file_size + 256 * 1024 * 1024 - 1) // (256 * 1024 * 1024)
    if raw_mb < 1:
        raw_mb = 1
    for cand in [1, 2, 4, 8, 16]:
        if raw_mb <= cand:
            return cand * 1024 * 1024
    return 16 * 1024 * 1024

def log_error(root, msg: str):
    try:
        db = root / "db" / "central.db"
        if not db.exists() or db.stat().st_size == 0:
            return
        con = sqlite3.connect(str(db), timeout=10)
        try:
            con.execute(
                "INSERT INTO cg_errors (time, tool, std, level, message, status) VALUES (?,?,?,?,?,?)",
                (time.time(), "cg-pool-migrate-apply", "", "ERROR", msg, "OPEN"),
            )
            con.commit()
        finally:
            con.close()
    except Exception:
        pass

def copy_and_hash(src: Path, tmp: Path, piece_size):
    full = hashlib.sha1()
    piece_hashes = []
    piece_hasher = None
    piece_left = 0
    if piece_size:
        piece_hasher = hashlib.sha256()
        piece_left = piece_size
    with open(src, "rb") as fin, open(tmp, "wb") as fout:
        while True:
            chunk = fin.read(1024 * 1024)
            if not chunk:
                break
            full.update(chunk)
            fout.write(chunk)
            if piece_hasher is not None:
                off = 0
                while off < len(chunk):
                    take = min(piece_left, len(chunk) - off)
                    piece_hasher.update(chunk[off:off + take])
                    off += take
                    piece_left -= take
                    if piece_left == 0:
                        piece_hashes.append(piece_hasher.hexdigest())
                        piece_hasher = hashlib.sha256()
                        piece_left = piece_size
    if piece_hasher is not None:
        if piece_left != piece_size:
            piece_hashes.append(piece_hasher.hexdigest())
    return full.hexdigest(), piece_hashes

def main():
    ap = argparse.ArgumentParser(description="CG Pool Migrate Apply")
    ap.add_argument("--apply", action="store_true", help="actually copy, default dry-run")
    ap.add_argument("--dry-run", action="store_true", help="dry-run only, same as default")
    args = ap.parse_args()
    root = find_root()
    cache = find_cache(root)
    pool = cache / "pool"
    do_apply = args.apply and not args.dry_run
    print(f"MIGRATE APPLY | cache={cache} | pool={pool} | apply={do_apply}")
    if not do_apply:
        print("DRY-RUN only, use --apply to actually copy")
        return 0
    pool.mkdir(parents=True, exist_ok=True)
    cands = []
    for b in ["hf-cache", "models-cache", "wheels-cache", "pip-cache"]:
        d = cache / b
        if not d.exists():
            continue
        for p in d.rglob("*"):
            if not p.is_file():
                continue
            if is_internal(p):
                continue
            try:
                sz = p.stat().st_size
            except Exception:
                continue
            if sz == 0:
                continue
            if p.suffix.lower() in CODE_SUFFIX:
                continue
            ctx = context_for(p, cache)
            new_orig = f"{ctx}__{p.name}" if ctx and not p.name.startswith(ctx) else p.name
            cands.append((p, new_orig, sz))
    seen = set()
    uniq = []
    for p, new_orig, sz in cands:
        key = (new_orig, sz)
        if key in seen:
            continue
        seen.add(key)
        uniq.append((p, new_orig, sz))
    total_bytes = sum(sz for _, _, sz in uniq)
    print(f"CANDIDATE: {len(cands)} -> UNIK: {len(uniq)} | TOTAL_BYTES: {total_bytes/1024/1024/1024:.2f} GB")
    try:
        free = shutil.disk_usage(str(pool)).free
        print(f"FREE_DISK: {free/1024/1024/1024:.2f} GB")
        if free < total_bytes * 1.05:
            print("WARNING: disk free less than total. Stop, do not continue.")
            return 2
    except Exception as exc:
        print(f"WARNING disk check failed: {exc}")
    ok = 0
    skipped = 0
    failed = 0
    t0 = time.time()
    for idx, (src, new_orig, sz) in enumerate(uniq, 1):
        try:
            piece_size = piece_size_for(sz)
            tmp = pool / f".tmp-{new_orig}.tmp"
            full_hash, piece_hashes = copy_and_hash(src, tmp, piece_size)
            final_name = f"{new_orig}.sha1.{full_hash}"
            final_path = pool / final_name
            if final_path.exists():
                tmp.unlink(missing_ok=True)
                skipped += 1
                print(f"[{idx}/{len(uniq)}] SKIP DUP: {final_name} | {sz/1024/1024:.1f} MB")
                continue
            tmp.rename(final_path)
            if piece_size and piece_hashes:
                pieces_path = pool / (final_name + ".pieces")
                if not pieces_path.exists():
                    with open(pieces_path, "w") as pf:
                        pf.write(f"# piece_size_mb={piece_size//1024//1024}\n")
                        pf.write(f"# piece_count={len(piece_hashes)}\n")
                        pf.write("# checksum_type=sha256\n")
                        for h in piece_hashes:
                            pf.write(h + "\n")
            ok += 1
            if idx % 20 == 0 or idx == len(uniq):
                elapsed = time.time() - t0
                print(f"[{idx}/{len(uniq)}] OK: {final_name} | {sz/1024/1024:.1f} MB | pieces={len(piece_hashes)} | elapsed={elapsed:.0f}s", flush=True)
        except Exception as exc:
            failed += 1
            log_error(root, f"{src}: {exc}")
            try:
                tmp = pool / f".tmp-{new_orig}.tmp"
                if tmp.exists():
                    tmp.unlink()
            except Exception:
                pass
            continue
    print(f"APPLY DONE | OK={ok} SKIP={skipped} FAIL={failed} | elapsed={time.time()-t0:.0f}s")
    print("Old source still exists, do not delete yet. Check pool first with cg-pool-scan.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
