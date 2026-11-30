#!/usr/bin/env python3
"""cg-pool-pieces V2: torrent-style resume for CG pool.

What: sidecar .pieces for files >=10MB only.
How:
    1. choose_piece_size: target 256 pieces, pow2, min 1MB, max 16MB.
    2. create: sha256 each piece, write sidecar next to pool file.
    3. verify: recompute each piece, list damaged indices, damage_pct.
    4. patch: damage <=20% -> HTTP Range patch damaged pieces only.
             damage >20% -> delete file + sidecar, caller re-downloads full.
    5. No quarantine folder. No change to pool file name.

Sidecar format V2 (new, written by create_pieces):
  # piece_size_mb=4
  # piece_count=256
  # checksum_type=sha256
  # source_url=https://...
  0 <sha256>
  1 <sha256>

Sidecar format V1 (old, still in pool, must still read):
  # piece_size_mb=16
  # piece_count=257
  # checksum_type=sha256
  <sha256>
  <sha256>
  ... index = line order, 0-based.

Usage:
  cg-pool-pieces --create --file /path/to/pool/file --source-url https://...
  cg-pool-pieces --verify --file /path/to/pool/file
  cg-pool-pieces --patch --file /path/to/pool/file --source-url https://...

Timing: cg_timing shared, INTEGER ns only.
"""
import argparse
import hashlib
import math
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
try:
    from cg_timing import log_timing, now_ns
except Exception:
    import time
    def now_ns():
        return time.time_ns()
    def log_timing(tool, operation, fname, start_ns, end_ns, status, size=0, repo=""):
        return (end_ns - start_ns) // 1_000_000_000

MIN_FILE_MB = 10
MIN_PIECE_MB = 1
MAX_PIECE_MB = 16
TARGET_PIECES = 256
DAMAGE_THRESHOLD_PCT = 20

def _next_pow2_mb(x):
    if x <= 1:
        return 1
    p = 1
    while p < x:
        p *= 2
    return p

def choose_piece_size(file_size):
    """Return piece_size_bytes. Target 256 pieces, pow2, clamp 1MB-16MB."""
    if file_size <= 0:
        return MIN_PIECE_MB * 1024 * 1024
    approx_mb = (file_size / (1024 * 1024)) / TARGET_PIECES
    size_mb = _next_pow2_mb(math.ceil(approx_mb))
    if size_mb < MIN_PIECE_MB:
        size_mb = MIN_PIECE_MB
    if size_mb > MAX_PIECE_MB:
        size_mb = MAX_PIECE_MB
    return size_mb * 1024 * 1024

def _pieces_path(pool_file):
    return Path(str(pool_file) + ".pieces")

def create_pieces(pool_file, source_url=""):
    """Create .pieces sidecar. Return dict with piece_size, piece_count, path."""
    t_start = now_ns()
    p = Path(pool_file)
    if not p.exists():
        log_timing("cg-pool-pieces", "pieces_write", p.name, t_start, now_ns(), "FAIL", 0, "")
        return {"ok": False, "error": "pool file not found"}
    size = p.stat().st_size
    if size < MIN_FILE_MB * 1024 * 1024:
        log_timing("cg-pool-pieces", "pieces_write", p.name, t_start, now_ns(), "SKIPPED", size, "")
        return {"ok": False, "skipped": True, "reason": "file <10MB, no pieces needed", "size": size}
    piece_size = choose_piece_size(size)
    piece_count = math.ceil(size / piece_size)
    pieces_path = _pieces_path(p)
    hashes = []
    with open(p, "rb") as f:
        for _ in range(piece_count):
            chunk = f.read(piece_size)
            if not chunk:
                break
            hashes.append(hashlib.sha256(chunk).hexdigest())
    lines = []
    lines.append(f"# piece_size_mb={piece_size // (1024 * 1024)}")
    lines.append(f"# piece_count={len(hashes)}")
    lines.append("# checksum_type=sha256")
    lines.append(f"# source_url={source_url}")
    for i, h in enumerate(hashes):
        lines.append(f"{i} {h}")
    pieces_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    log_timing("cg-pool-pieces", "pieces_write", p.name, t_start, now_ns(), "OK", size, "")
    return {"ok": True, "pieces": str(pieces_path), "piece_size_mb": piece_size // (1024 * 1024), "piece_count": len(hashes), "size": size}

def read_pieces(pool_file):
    """Parse .pieces sidecar. Return dict or error. Accepts V1 (hash only) and V2 (index hash)."""
    pp = _pieces_path(pool_file)
    if not pp.exists():
        return {"ok": False, "error": "no .pieces sidecar"}
    piece_size_mb = 0
    piece_count = 0
    source_url = ""
    hashes = {}
    for line in pp.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("# piece_size_mb="):
            piece_size_mb = int(s.split("=", 1)[1])
        elif s.startswith("# piece_count="):
            piece_count = int(s.split("=", 1)[1])
        elif s.startswith("# source_url="):
            source_url = s.split("=", 1)[1]
        elif s.startswith("#"):
            continue
        else:
            parts = s.split()
            if len(parts) == 2 and parts[0].isdigit():
                hashes[int(parts[0])] = parts[1]
            elif len(parts) == 1:
                hashes[len(hashes)] = parts[0]
    return {"ok": True, "piece_size_mb": piece_size_mb, "piece_count": piece_count, "source_url": source_url, "hashes": hashes, "pieces_path": str(pp)}

def verify_pieces(pool_file):
    """Recompute each piece. Return damaged list + damage_pct."""
    t_start = now_ns()
    p = Path(pool_file)
    if not p.exists():
        log_timing("cg-pool-pieces", "pieces_verify", p.name, t_start, now_ns(), "FAIL", 0, "")
        return {"ok": False, "error": "pool file not found"}
    meta = read_pieces(p)
    if not meta["ok"]:
        log_timing("cg-pool-pieces", "pieces_verify", p.name, t_start, now_ns(), "FAIL", 0, "")
        return meta
    piece_size = meta["piece_size_mb"] * 1024 * 1024
    hashes = meta["hashes"]
    damaged = []
    with open(p, "rb") as f:
        for idx in sorted(hashes.keys()):
            f.seek(idx * piece_size)
            chunk = f.read(piece_size)
            h = hashlib.sha256(chunk).hexdigest()
            if h != hashes[idx]:
                damaged.append(idx)
    total = len(hashes)
    pct = (len(damaged) / total * 100) if total else 0
    log_timing("cg-pool-pieces", "pieces_verify", p.name, t_start, now_ns(), "OK" if not damaged else "DAMAGED", p.stat().st_size, "")
    return {"ok": True, "total": total, "damaged": damaged, "damage_pct": round(pct, 2), "piece_size_mb": meta["piece_size_mb"], "source_url": meta["source_url"]}

def patch_pieces(pool_file, source_url=""):
    """Patch <=20% via HTTP Range, else delete + ask re-download."""
    t_start = now_ns()
    v = verify_pieces(pool_file)
    if not v["ok"]:
        log_timing("cg-pool-pieces", "pieces_patch", Path(pool_file).name, t_start, now_ns(), "FAIL", 0, "")
        return v
    if not v["damaged"]:
        log_timing("cg-pool-pieces", "pieces_patch", Path(pool_file).name, t_start, now_ns(), "OK", 0, "")
        return {"ok": True, "status": "OK", "damaged": [], "damage_pct": 0}
    if v["damage_pct"] > DAMAGE_THRESHOLD_PCT:
        p = Path(pool_file)
        pp = _pieces_path(p)
        try:
            p.unlink()
        except Exception:
            pass
        try:
            pp.unlink()
        except Exception:
            pass
        log_timing("cg-pool-pieces", "pieces_patch", p.name, t_start, now_ns(), "RE_DOWNLOAD", 0, "")
        return {"ok": True, "status": "RE_DOWNLOAD", "damaged": v["damaged"], "damage_pct": v["damage_pct"], "reason": "damage >20%, deleted, caller must re-download full"}
    url = source_url or v.get("source_url", "")
    if not url:
        log_timing("cg-pool-pieces", "pieces_patch", Path(pool_file).name, t_start, now_ns(), "NEED_SOURCE", 0, "")
        return {"ok": False, "status": "NEED_SOURCE", "damaged": v["damaged"], "damage_pct": v["damage_pct"], "error": "no source_url in sidecar or --source-url"}
    piece_size = v["piece_size_mb"] * 1024 * 1024
    p = Path(pool_file)
    fixed = []
    with open(p, "r+b") as f:
        for idx in v["damaged"]:
            start = idx * piece_size
            end = start + piece_size - 1
            req = urllib.request.Request(url, headers={"Range": f"bytes={start}-{end}"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = resp.read()
            f.seek(start)
            f.write(data)
            fixed.append(idx)
    v2 = verify_pieces(pool_file)
    log_timing("cg-pool-pieces", "pieces_patch", p.name, t_start, now_ns(), "PATCHED" if not v2["damaged"] else "STILL_DAMAGED", p.stat().st_size, "")
    return {"ok": True, "status": "PATCHED" if not v2["damaged"] else "STILL_DAMAGED", "fixed": fixed, "damaged_after": v2["damaged"], "damage_pct": v2["damage_pct"]}

def main():
    ap = argparse.ArgumentParser(description="cg-pool-pieces: create / verify / patch .pieces sidecar")
    ap.add_argument("--create", action="store_true")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--patch", action="store_true")
    ap.add_argument("--file", required=True, help="pool file path")
    ap.add_argument("--source-url", default="", help="original download URL for patch")
    a = ap.parse_args()
    if a.create:
        print(create_pieces(a.file, a.source_url))
    elif a.verify:
        print(verify_pieces(a.file))
    elif a.patch:
        print(patch_pieces(a.file, a.source_url))
    else:
        ap.print_help()
        return 2
    return 0

if __name__ == "__main__":
    sys.exit(main())
