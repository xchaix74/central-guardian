#!/usr/bin/env python3
"""CG Pool Stats - read-only, count pool only, not old buckets."""
from __future__ import annotations
import statistics
from pathlib import Path
from collections import Counter

def _abs(p):
    return Path(p).absolute()

def _find_pool():
    # Same logic as custodian: ROOT.parent / cg-cache / pool
    here = Path(__file__).absolute().parent
    root = here
    while root != root.parent and not (root / "config" / "cg-config.yaml").exists():
        root = root.parent
    for cand in [root.parent / "cg-cache" / "pool", root / "cg-cache" / "pool", root / "pool"]:
        if cand.exists():
            return cand
    return root.parent / "cg-cache" / "pool"

def main():
    pool = _find_pool()
    sizes = []
    if pool.exists():
        for p in pool.glob("*"):
            if not p.is_file():
                continue
            if p.name.endswith(".pieces") or p.name.endswith(".damaged"):
                continue
            if p.name.startswith(".tmp-"):
                continue
            try:
                sizes.append(p.stat().st_size)
            except Exception:
                continue
    if not sizes:
        print("TIADA FAIL")
        return 0
    sizes.sort()
    total = sum(sizes)
    print(f"POOL: {pool}")
    print(f"COUNT: {len(sizes)}")
    print(f"TOTAL: {total / 1024 / 1024 / 1024:.2f} GB")
    print(f"MIN: {sizes[0]} bytes ({sizes[0]/1024:.2f} KB)")
    print(f"MAX: {sizes[-1]} bytes ({sizes[-1]/1024/1024/1024:.2f} GB)")
    print(f"PURATA: {total/len(sizes)/1024/1024:.2f} MB")
    print(f"MEDIAN: {statistics.median(sizes)/1024/1024:.2f} MB")
    print(f"P90: {sizes[int(len(sizes)*0.90)]/1024/1024:.2f} MB")
    print(f"P99: {sizes[int(len(sizes)*0.99)]/1024/1024:.2f} MB")
    c = Counter()
    for s in sizes:
        if s < 1024*1024:
            c["<1MB"] += 1
        elif s < 10*1024*1024:
            c["1-10MB"] += 1
        elif s < 100*1024*1024:
            c["10-100MB"] += 1
        elif s < 1024*1024*1024:
            c["100MB-1GB"] += 1
        elif s < 5*1024*1024*1024:
            c["1-5GB"] += 1
        else:
            c[">5GB"] += 1
    print("TABURAN:")
    for k in ["<1MB", "1-10MB", "10-100MB", "100MB-1GB", "1-5GB", ">5GB"]:
        print(f"  {k}: {c.get(k,0)}")
    return 0

if __name__ == "__main__":
    import sys
    sys.exit(main())
