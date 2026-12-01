#!/usr/bin/env python3
"""CG Pool Verify - read only, no move, no delete.
Check full checksum in filename + check pieces SHA256.
Checksum type follows filename: sha1 / sha256 / md5, not hardcoded sha1.
Supports both .pieces formats:
  V2 (new): header # piece_size_mb=, # piece_count=, # checksum_type=sha256, # source_url=, lines "index hash"
  V1 (old): header # pool_file=, # piece_size_mb=, # piece_count=, lines "hash" only, index by order.
Errors go to central.db cg_errors only. No jsonl.
Timing: cg_timing shared, INTEGER ns only. Verify must NOT touch mtime."""
from __future__ import annotations
import argparse
import hashlib
import json
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
try:
    from cg_timing import log_timing, now_ns
except Exception:
    def now_ns():
        return time.time_ns()
    def log_timing(tool, operation, fname, start_ns, end_ns, status, size=0, repo=""):
        return (end_ns - start_ns) // 1_000_000_000

try:
    from cg_pool_name import parse_pool_filename
except Exception:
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

def find_pool(root):
    for cand in [root.parent / "cg-cache" / "pool", root / "cg-cache" / "pool", root / "pool"]:
        if cand.exists():
            return cand
    return root.parent / "cg-cache" / "pool"

def log_error(root, msg: str):
    try:
        db = root / "db" / "central.db"
        if not db.exists() or db.stat().st_size == 0:
            return
        con = sqlite3.connect(str(db), timeout=10)
        try:
            con.execute(
                "INSERT INTO cg_errors (time, tool, std, level, message, status) VALUES (?,?,?,?,?,?)",
                (time.time(), "cg-pool-verify", "", "ERROR", msg, "OPEN"),
            )
            con.commit()
        finally:
            con.close()
    except Exception:
        pass

def hash_of(path, algo):
    h = hashlib.new(algo)
    with open(path, "rb") as f:
        while True:
            b = f.read(1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest()

def sha1_of(path):
    return hash_of(path, "sha1")

def verify_pieces(path, pieces_path):
    # Read header, then verify each piece SHA256. Supports V2 "index hash" and V1 "hash" only.
    try:
        lines = pieces_path.read_text().splitlines()
    except Exception as exc:
        return False, f"cannot read pieces: {exc}"
    piece_size_mb = 0
    want_count = 0
    checksum_type = ""
    source_url = ""
    hashes = {}
    auto_idx = 0
    for line in lines:
        s = line.strip()
        if not s:
            continue
        if s.startswith("# piece_size_mb="):
            try:
                piece_size_mb = int(s.split("=", 1)[1].strip())
            except Exception:
                pass
        elif s.startswith("# piece_count="):
            try:
                want_count = int(s.split("=", 1)[1].strip())
            except Exception:
                pass
        elif s.startswith("# checksum_type="):
            checksum_type = s.split("=", 1)[1].strip().lower()
        elif s.startswith("# source_url="):
            source_url = s.split("=", 1)[1].strip()
        elif s.startswith("#"):
            continue
        else:
            parts = s.split()
            if len(parts) == 2:
                try:
                    idx = int(parts[0])
                    hashes[idx] = parts[1].strip()
                except Exception:
                    hashes[auto_idx] = parts[1].strip()
                    auto_idx += 1
            elif len(parts) == 1:
                hashes[auto_idx] = parts[0].strip()
                auto_idx += 1
    if piece_size_mb <= 0:
        return False, "no piece_size in header"
    if want_count and want_count != len(hashes):
        return False, f"piece_count mismatch header={want_count} actual={len(hashes)}"
    if checksum_type and checksum_type != "sha256":
        return False, f"unsupported checksum_type={checksum_type}"
    piece_size = piece_size_mb * 1024 * 1024
    idx = 0
    with open(path, "rb") as f:
        while True:
            h = hashlib.sha256()
            left = piece_size
            got = 0
            while left > 0:
                b = f.read(min(1024 * 1024, left))
                if not b:
                    break
                h.update(b)
                got += len(b)
                left -= len(b)
            if got == 0:
                break
            if idx not in hashes:
                return False, f"missing piece {idx} in .pieces"
            if h.hexdigest() != hashes[idx].lower():
                return False, f"piece {idx} mismatch"
            idx += 1
            if got < piece_size:
                break
    if idx != len(hashes):
        return False, f"piece total mismatch got={idx} want={len(hashes)}"
    return True, f"pieces={idx} size={piece_size_mb}MB"

def main():
    ap = argparse.ArgumentParser(description="CG Pool Verify")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--file", default="", help="Verify one pool file only")
    args = ap.parse_args()
    root = find_root()
    pool = find_pool(root)
    print(f"VERIFY | pool={pool}")
    if args.file:
        p = Path(args.file)
        if not p.exists():
            p = pool / args.file
        if not p.exists():
            print(f"FILE NOT FOUND: {args.file}")
            return 1
        pieces_path = Path(str(p) + ".pieces")
        if not pieces_path.exists():
            print(f"NO PIECES: {p.name}")
            return 1
        t_one = now_ns()
        ok, msg = verify_pieces(p, pieces_path)
        log_timing("cg-pool-verify", "pool_verify", p.name, t_one, now_ns(), "OK" if ok else "FAIL", p.stat().st_size, "")
        print(f"{'OK_PIECES' if ok else 'FAIL_PIECES'}: {p.name}: {msg}")
        return 0 if ok else 1
    files = [p for p in pool.glob("*") if p.is_file() and not p.name.endswith(".pieces") and not p.name.startswith(".tmp-")]
    print(f"TOTAL POOL FILES: {len(files)}")
    ok_full = 0
    fail_full = 0
    ok_pieces = 0
    fail_pieces = 0
    no_pieces = 0
    t_all = now_ns()
    for idx, p in enumerate(sorted(files), 1):
        parsed = parse_pool_filename(p.name)
        if not parsed["is_pool_name"]:
            print(f"[{idx}/{len(files)}] FAIL NAME: {p.name}")
            fail_full += 1
            log_error(root, f"bad pool name: {p.name}")
            continue
        ctype = (parsed.get("checksum_type") or "sha1").lower()
        if ctype not in ("sha1", "sha256", "md5"):
            ctype = "sha1"
        try:
            got = hash_of(p, ctype)
        except Exception as exc:
            print(f"[{idx}/{len(files)}] FAIL READ: {p.name}: {exc}")
            fail_full += 1
            log_error(root, f"read fail {p.name}: {exc}")
            continue
        if got.lower() != parsed["checksum"].lower():
            print(f"[{idx}/{len(files)}] FAIL {ctype.upper()}: {p.name} got={got} want={parsed['checksum']}")
            fail_full += 1
            log_error(root, f"{ctype} mismatch {p.name}")
            continue
        ok_full += 1
        pieces_path = Path(str(p) + ".pieces")
        if pieces_path.exists():
            ok, msg = verify_pieces(p, pieces_path)
            if ok:
                ok_pieces += 1
            else:
                print(f"[{idx}/{len(files)}] FAIL PIECES: {p.name}: {msg}")
                fail_pieces += 1
                log_error(root, f"pieces fail {p.name}: {msg}")
        else:
            no_pieces += 1
        if idx % 50 == 0 or idx == len(files):
            print(f"[{idx}/{len(files)}] progress OK_FULL={ok_full} FAIL_FULL={fail_full} OK_PIECES={ok_pieces} FAIL_PIECES={fail_pieces}", flush=True)
    dur = log_timing("cg-pool-verify", "pool_verify_all", "pool", t_all, now_ns(), "OK" if (fail_full == 0 and fail_pieces == 0) else "FAIL", 0, "")
    print(f"VERIFY HABIS | OK_FULL={ok_full} FAIL_FULL={fail_full} OK_PIECES={ok_pieces} FAIL_PIECES={fail_pieces} NO_PIECES={no_pieces} duration_s={dur}")
    if fail_full == 0 and fail_pieces == 0:
        print("POOL SAH, boleh percaya. Source lama masih ada, jangan buang dulu.")
    else:
        print("ADA FAIL, jangan buang source lama.")
    return 0 if (fail_full == 0 and fail_pieces == 0) else 1

if __name__ == "__main__":
    sys.exit(main())
