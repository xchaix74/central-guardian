#!/usr/bin/env python3
"""CG Fetch - thin CLI wrapper. Real logic lives in cg_fetch_common / cg_fetch_pool / cg_fetch_pypi / cg_fetch_core.
Backward compat: download_one, download_url, parse_lock, find_wheel are re-exported here.
English only in code, comments, logs.
"""
from __future__ import annotations
import argparse
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from cg_fetch_common import CG_CFG, FETCH_WORKERS
from cg_fetch_core import parse_lock, find_wheel, download_one, download_url

def main():
    ap = argparse.ArgumentParser(prog="cg-fetch.py")
    ap.add_argument("--lock", default="")
    ap.add_argument("--url", default="")
    ap.add_argument("--sha1", default="")
    ap.add_argument("--wheels", default="")
    ap.add_argument("--pip-cache", default="")
    ap.add_argument("--workers", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--std", default="")
    args = ap.parse_args()
    if args.url:
        r = download_url(args.url, args.sha1, args.dry_run)
        return 0 if (r is not None or args.dry_run) else 1
    if args.lock:
        ok, fail = download_one(args)
        return 0 if fail == 0 else 1
    ap.print_help()
    return 2

if __name__ == "__main__":
    raise SystemExit(main())
