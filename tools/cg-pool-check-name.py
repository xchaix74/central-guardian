#!/usr/bin/env python3
"""CG Pool Check Original Name - dry-run.
Group pool files by basename, not by SHA.
SHA is only used to check same content vs different content, not for naming.
Filters out pip internal files: http-v2, pip-cache/wheels, origin.json, .body, .lock.
No move, no delete, no DB write.
Language: English only (code, comments, logs, prints)."""
from __future__ import annotations
import argparse
import hashlib
from collections import defaultdict
from pathlib import Path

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

def sha_of(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while True:
            b = f.read(1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest()

def is_pool_file(p):
    s = str(p)
    if "/http-v2/" in s:
        return False
    if "/pip-cache/wheels/" in s:
        return False
    if p.name in ("origin.json", "origin.json.gz"):
        return False
    if p.suffix in (".body", ".tmp", ".lock", ".json"):
        return False
    if p.name.startswith("."):
        return False
    return True

def main():
    ap = argparse.ArgumentParser(description="CG Pool Check Original Name")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--root", default="")
    ap.add_argument("--cache", default="")
    args = ap.parse_args()
    root = Path(args.root).absolute() if args.root else find_root()
    if args.cache:
        cache = Path(args.cache).absolute()
    else:
        cache = root.parent / "cg-cache"
        if not cache.exists():
            cache = root / "cg-cache"
    print(f"CHECK ORIGINAL NAME | cache={cache} | pool={cache / 'pool'}")
    buckets = ["git-cache", "hf-cache", "models-cache", "wheels-cache", "pip-cache"]
    by_name = defaultdict(list)
    total = 0
    skipped = 0
    for b in buckets:
        d = cache / b
        if not d.exists():
            continue
        for p in d.rglob("*"):
            if not p.is_file():
                continue
            if not is_pool_file(p):
                skipped += 1
                continue
            by_name[p.name].append({"path": p, "bucket": b, "size": p.stat().st_size})
            total += 1
    print(f"TOTAL POOL FILES: {total} | UNIQUE NAMES: {len(by_name)} | SKIPPED PIP INTERNAL: {skipped}")
    clash_same_content = 0
    clash_diff_content = 0
    clash_bytes_saved = 0
    for name, lst in by_name.items():
        if len(lst) < 2:
            continue
        shas = {}
        for x in lst:
            try:
                s = sha_of(x["path"])
            except Exception as exc:
                print(f"SHA FAILED: {x['path']} : {exc}")
                continue
            shas.setdefault(s, []).append(x)
        if len(shas) == 1:
            clash_same_content += 1
            clash_bytes_saved += lst[0]["size"] * (len(lst) - 1)
        else:
            clash_diff_content += 1
            print(f"CLASH DIFFERENT CONTENT: {name} | {len(lst)} files | buckets={[x['bucket'] for x in lst]}")
            for s, xs in shas.items():
                print(f"  SHA {s[:12]} | {len(xs)} files | {[str(x['path']) for x in xs][:2]}")
    print(f"SUMMARY NAME: repeated_names={clash_same_content + clash_diff_content} | same_content_hardlinkable={clash_same_content} | diff_content_real_clash={clash_diff_content} | hardlink_saving={clash_bytes_saved / 1024 / 1024:.1f}MB")
    print("CHECK DONE | nothing moved, safe")
    return 0

if __name__ == "__main__":
    import sys
    sys.exit(main())
