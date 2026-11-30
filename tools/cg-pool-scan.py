#!/usr/bin/env python3
"""CG Pool Scan V3 - read only.
Scan pool + old buckets, count pool_name vs legacy vs zero vs need pieces.
No move, no delete, no DB write."""
from __future__ import annotations
import argparse
from pathlib import Path
from collections import defaultdict, Counter

try:
    from cg_pool_name import parse_pool_filename
except Exception:
    import sys
    sys.path.insert(0, str(Path(__file__).absolute().parent))
    from cg_pool_name import parse_pool_filename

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

def read_min_mb(root):
    # Read from config text, no yaml lib needed, no hardcode fallback 10
    try:
        txt = (root / "config" / "cg-config.yaml").read_text().splitlines()
        for line in txt:
            if "min_file_size_for_piece_resume_mb" in line:
                parts = line.split(":")
                return int(parts[1].strip())
    except Exception:
        pass
    return 10

def is_internal(p):
    s = str(p)
    if "/http-v2/" in s:
        return True
    if "/pip-cache/wheels/" in s:
        return True
    if p.name in ("origin.json", "origin.json.gz"):
        return True
    if p.suffix in (".body", ".tmp", ".lock", ".json"):
        return True
    if p.name.startswith("."):
        return True
    return False

def main():
    ap = argparse.ArgumentParser(description="CG Pool Scan V3")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--root", default="")
    ap.add_argument("--cache", default="")
    args = ap.parse_args()
    root = _abs(args.root) if args.root else find_root()
    cache = _abs(args.cache) if args.cache else find_cache(root)
    min_mb = read_min_mb(root)
    min_bytes = min_mb * 1024 * 1024
    print(f"SCAN V3 | root={root} | cache={cache} | min_pieces_mb={min_mb}")
    buckets = ["pool", "git-cache", "hf-cache", "models-cache", "wheels-cache", "pip-cache"]
    total = 0
    pool_name = 0
    legacy = 0
    zero = 0
    need_pieces = 0
    skipped = 0
    by_orig = defaultdict(list)
    dist = Counter()
    total_bytes = 0
    for b in buckets:
        d = cache / b
        if not d.exists():
            continue
        for p in d.rglob("*"):
            if not p.is_file():
                continue
            if is_internal(p):
                skipped += 1
                continue
            try:
                sz = p.stat().st_size
            except Exception:
                continue
            total += 1
            total_bytes += sz
            if sz == 0:
                zero += 1
            if sz < 1024 * 1024:
                dist["<1MB"] += 1
            elif sz < 10 * 1024 * 1024:
                dist["1-10MB"] += 1
            elif sz < 100 * 1024 * 1024:
                dist["10-100MB"] += 1
            elif sz < 1024 * 1024 * 1024:
                dist["100MB-1GB"] += 1
            else:
                dist["1-5GB"] += 1
            parsed = parse_pool_filename(p.name)
            if parsed["is_pool_name"]:
                pool_name += 1
            else:
                legacy += 1
            if sz >= min_bytes:
                need_pieces += 1
            by_orig[parsed["original"]].append(str(p))
    print(f"TOTAL: {total} | POOL_NAME: {pool_name} | LEGACY: {legacy} | ZERO: {zero} | NEED_PIECES>={min_mb}MB: {need_pieces} | SKIP_INTERNAL: {skipped}")
    print(f"TOTAL_SIZE: {total_bytes/1024/1024/1024:.2f} GB")
    print(f"TABURAN: <1MB={dist['<1MB']} 1-10MB={dist['1-10MB']} 10-100MB={dist['10-100MB']} 100MB-1GB={dist['100MB-1GB']} 1-5GB={dist['1-5GB']}")
    ulang = sum(1 for v in by_orig.values() if len(v) > 1)
    print(f"NAMA_ORIG_ULANG: {ulang} | NAMA_ORIG_UNIK: {len(by_orig)}")
    # Tunjuk 10 contoh ulang paling banyak, untuk semak clash konteks
    top = sorted(by_orig.items(), key=lambda kv: len(kv[1]), reverse=True)[:10]
    for name, lst in top:
        if len(lst) > 1:
            print(f"ULANG: {name} x{len(lst)} | {lst[0]}")
    print("SCAN V3 habis | tiada apa dipindah, ini selamat")
    return 0

if __name__ == "__main__":
    import sys
    sys.exit(main())
