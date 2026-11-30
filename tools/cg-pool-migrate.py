#!/usr/bin/env python3
"""CG Pool Migrate - dry-run only.
Fix: skip HF internal, skip blobs, skip refs, keep config.json.
Git-cache skipped, git stays as git.
No move, no delete, no DB write.
Language: English only (code, comments, logs, prints)."""
from __future__ import annotations
import argparse
from collections import defaultdict
from pathlib import Path

CODE_SUFFIX = {".py", ".pyc", ".ipynb", ".cc", ".hh", ".c", ".h", ".sh", ".in", ".am", ".md", ".rst"}

def find_root():
    here = Path(__file__).absolute().parent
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

def main():
    ap = argparse.ArgumentParser(description="CG Pool Migrate dry-run")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    root = find_root()
    cache = find_cache(root)
    print(f"MIGRATE DRY-RUN | cache={cache} | pool={cache / 'pool'}")
    total = 0
    skip_git = 0
    skip_internal = 0
    skip_code = 0
    skip_zero = 0
    need_pieces = 0
    by_old = defaultdict(list)
    by_new = defaultdict(list)
    samples = []
    for b in ["git-cache", "hf-cache", "models-cache", "wheels-cache", "pip-cache", "pool"]:
        d = cache / b
        if not d.exists():
            continue
        for p in d.rglob("*"):
            if not p.is_file():
                continue
            if b == "git-cache":
                skip_git += 1
                continue
            if is_internal(p):
                skip_internal += 1
                continue
            try:
                sz = p.stat().st_size
            except Exception:
                continue
            if sz == 0:
                skip_zero += 1
                continue
            if p.suffix.lower() in CODE_SUFFIX:
                skip_code += 1
                continue
            total += 1
            if sz >= 10 * 1024 * 1024:
                need_pieces += 1
            by_old[p.name].append((str(p), sz))
            ctx = context_for(p, cache)
            if ctx and not p.name.startswith(ctx):
                new_orig = f"{ctx}__{p.name}"
            else:
                new_orig = p.name
            by_new[new_orig].append((str(p), sz))
            if len(samples) < 12:
                samples.append((str(p), new_orig))
    repeated_before = sum(1 for v in by_old.values() if len(v) > 1)
    clash = 0
    dup = 0
    for name, lst in by_new.items():
        if len(lst) > 1:
            sizes = set(sz for _, sz in lst)
            if len(sizes) == 1:
                dup += 1
            else:
                clash += 1
    print(f"POOL_CANDIDATE: {total} | SKIP_GIT: {skip_git} | SKIP_INTERNAL: {skip_internal} | SKIP_CODE: {skip_code} | SKIP_ZERO: {skip_zero} | NEED_PIECES>=10MB: {need_pieces}")
    print(f"REPEATED_BEFORE: {repeated_before} | REAL_CLASH_AFTER: {clash} | DUP_SAME_SIZE: {dup} | UNIQUE_NEW: {len(by_new)}")
    print("--- SAMPLE ---")
    for old, new in samples:
        print(f"OLD: {old}")
        print(f"NEW: pool/{new}.sha1.<HASH>")
    print("--- CLASH / DUP AFTER ---")
    shown = 0
    for name, lst in by_new.items():
        if len(lst) > 1 and shown < 10:
            sizes = set(sz for _, sz in lst)
            tag = "DUP" if len(sizes) == 1 else "CLASH"
            print(f"{tag}: {name} x{len(lst)} sizes={sizes} | {lst[0][0]}")
            shown += 1
    if shown == 0:
        print("NO CLASH, NO DUP")
    print("MIGRATE DONE | dry-run only")
    return 0

if __name__ == "__main__":
    import sys
    sys.exit(main())
