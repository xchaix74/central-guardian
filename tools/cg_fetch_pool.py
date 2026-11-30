#!/usr/bin/env python3
"""CG Fetch Pool - pool filename, pieces, copy to pool, patch.
No PyPI logic. No download_one / download_url orchestration.
Imports config + logging from cg_fetch_common only.
Pieces writer is single source: cg-pool-pieces.create_pieces (V2). Fallback to local writer only if import fails.
Timing: cg_timing shared, INTEGER ns only.
English only in code, comments, logs.
"""
from __future__ import annotations
import hashlib
import math
import re
import sys
import traceback
import urllib.request
from pathlib import Path
from cg_fetch_common import CG_CFG, ROOT, POOL_MIN_FILE_MB, POOL_TARGET, POOL_MIN_MB, POOL_MAX_MB, POOL_DAMAGE_PCT, log_error

sys.path.insert(0, str(Path(__file__).parent))
try:
    from cg_timing import log_timing, now_ns
except Exception:
    import time
    def now_ns():
        return time.time_ns()
    def log_timing(tool, operation, fname, start_ns, end_ns, status, size=0, repo=""):
        return (end_ns - start_ns) // 1_000_000_000

HEX_RE = re.compile(r"^[0-9a-f]+$")
CHECKSUM_LEN = {"sha1": 40, "sha256": 64, "md5": 32}

def _is_hex(v, length):
    return len(v) == length and bool(HEX_RE.match(v.lower()))

def _parse_pool_filename(name):
    base = name.strip()
    is_pieces = False
    if base.endswith(".pieces"):
        is_pieces = True
        base = base[: -len(".pieces")]
    parts = base.split(".")
    if len(parts) < 3:
        return {"is_pool_name": False, "original": base, "checksum_type": "", "checksum": "", "is_pieces": is_pieces}
    ctype = parts[-2].lower()
    chash = parts[-1].lower()
    if ctype not in CHECKSUM_LEN or not _is_hex(chash, CHECKSUM_LEN[ctype]):
        return {"is_pool_name": False, "original": base, "checksum_type": "", "checksum": "", "is_pieces": is_pieces}
    original = ".".join(parts[:-2])
    if not original:
        return {"is_pool_name": False, "original": base, "checksum_type": "", "checksum": "", "is_pieces": is_pieces}
    return {"is_pool_name": True, "original": original, "checksum_type": ctype, "checksum": chash, "is_pieces": is_pieces}

def _build_pool_name(original, checksum_type, checksum):
    ctype = checksum_type.lower()
    chash = checksum.lower()
    if ctype not in CHECKSUM_LEN or not _is_hex(chash, CHECKSUM_LEN[ctype]):
        raise ValueError(f"invalid checksum {ctype} {chash}")
    out = f"{original}.{ctype}.{chash}"
    if len(out) > 255:
        raise ValueError(f"pool name too long {len(out)}")
    return out

def _sha1_of(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        while True:
            b = f.read(1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest()

def _hash_of(path, algo):
    h = hashlib.new(algo)
    with open(path, "rb") as f:
        while True:
            b = f.read(1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest()

def _find_pool_dir():
    for cand in [ROOT.parent / "cg-cache" / "pool", ROOT / "cg-cache" / "pool", ROOT / "pool"]:
        if cand.exists():
            return cand
    cand = ROOT.parent / "cg-cache" / "pool"
    cand.mkdir(parents=True, exist_ok=True)
    return cand

def _next_pow2_mb(x):
    if x <= 1:
        return 1
    p = 1
    while p < x:
        p *= 2
    return p

def _piece_size_for(size):
    """V2 formula: approx = size / 256, ceil to next pow2, clamp 1MB-16MB. 0 if <10MB."""
    if size < POOL_MIN_FILE_MB * 1024 * 1024:
        return 0
    approx_mb = (size / (1024 * 1024)) / POOL_TARGET
    size_mb = _next_pow2_mb(math.ceil(approx_mb))
    if size_mb < POOL_MIN_MB:
        size_mb = POOL_MIN_MB
    if size_mb > POOL_MAX_MB:
        size_mb = POOL_MAX_MB
    return size_mb * 1024 * 1024

def _make_pieces(path, piece_size, source_url=""):
    """Write .pieces sidecar in V2 format. Single writer: cg-pool-pieces.create_pieces."""
    t_start = now_ns()
    try:
        from cg_pool_pieces import create_pieces as _cp
        r = _cp(path, source_url)
        if r.get("ok"):
            log_timing("cg-fetch", "pieces_write", Path(path).name, t_start, now_ns(), "OK", Path(path).stat().st_size, "")
            return r.get("piece_count", 0)
        log_timing("cg-fetch", "pieces_write", Path(path).name, t_start, now_ns(), "SKIPPED" if r.get("skipped") else "FAIL", Path(path).stat().st_size, "")
        return 0
    except Exception:
        pass
    pieces_path = Path(str(path) + ".pieces")
    hashes = []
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
            hashes.append(h.hexdigest())
            if got < piece_size:
                break
    with open(pieces_path, "w") as out:
        out.write(f"# piece_size_mb={piece_size // (1024*1024)}\n")
        out.write(f"# piece_count={len(hashes)}\n")
        out.write("# checksum_type=sha256\n")
        out.write(f"# source_url={source_url}\n")
        for idx, hh in enumerate(hashes):
            out.write(f"{idx} {hh}\n")
    log_timing("cg-fetch", "pieces_write", Path(path).name, t_start, now_ns(), "OK", Path(path).stat().st_size, "")
    return len(hashes)

def _copy_to_pool(src_path, package="", version="", source_url=""):
    """Copy a downloaded wheel to pool with pool name + pieces. Return pool path or None."""
    t_start = now_ns()
    try:
        pool = _find_pool_dir()
        sha1 = _sha1_of(src_path)
        pool_name = _build_pool_name(src_path.name, "sha1", sha1)
        dest = pool / pool_name
        if dest.exists():
            try:
                if _sha1_of(dest).lower() == sha1.lower():
                    log_timing("cg-fetch", "pool_copy", dest.name, t_start, now_ns(), "POOL_HIT", dest.stat().st_size, "")
                    return dest
            except Exception:
                pass
        import shutil
        shutil.copy2(str(src_path), str(dest))
        size = dest.stat().st_size
        ps = _piece_size_for(size)
        if ps > 0:
            _make_pieces(dest, ps, source_url)
        print(f"[CG-FETCH] POOL SAVED {dest.name} {size/1024/1024:.2f} MB", flush=True)
        log_timing("cg-fetch", "pool_copy", dest.name, t_start, now_ns(), "POOL_SAVED", size, "")
        return dest
    except Exception as e:
        print(f"[CG-FETCH] POOL COPY FAIL {src_path.name}: {e}", flush=True)
        log_error("cg-fetch", "", "ERROR", f"copy_to_pool failed {src_path}: {e} | {traceback.format_exc()}", "OPEN")
        log_timing("cg-fetch", "pool_copy", Path(src_path).name, t_start, now_ns(), "FAIL", 0, "")
        return None

def _find_pool_wheel(name, ver):
    """Find wheel in pool by exact norm-ver- prefix + valid sha1 in filename."""
    t_start = now_ns()
    try:
        pool = _find_pool_dir()
        norm = name.lower().replace("-", "_")
        prefix = f"{norm}-{ver}-"
        for p in pool.glob("*.whl.sha1.*"):
            parsed = _parse_pool_filename(p.name)
            if not parsed["is_pool_name"]:
                continue
            if not parsed["original"].lower().startswith(prefix):
                continue
            try:
                if _sha1_of(p).lower() == parsed["checksum"].lower():
                    log_timing("cg-fetch", "pool_lookup", p.name, t_start, now_ns(), "POOL_HIT", p.stat().st_size, "")
                    return p
            except Exception:
                continue
        log_timing("cg-fetch", "pool_lookup", f"{name}=={ver}", t_start, now_ns(), "MISS", 0, "")
        return None
    except Exception as e:
        print(f"[CG-FETCH] ERROR find pool wheel {name}=={ver}: {e}", flush=True)
        log_timing("cg-fetch", "pool_lookup", f"{name}=={ver}", t_start, now_ns(), "FAIL", 0, "")
        return None

def _patch_pool_file(pool_file, url):
    """Patch .damaged pieces via HTTP Range. Return True if patched and full sha1 OK. Understands V2 and V1 .pieces."""
    t_start = now_ns()
    try:
        dmg_path = Path(str(pool_file) + ".damaged")
        pieces_path = Path(str(pool_file) + ".pieces")
        if not dmg_path.exists() or not pieces_path.exists():
            return False
        dmg_lines = dmg_path.read_text().splitlines()
        damaged = [int(x.strip()) for x in dmg_lines if x.strip() and not x.startswith("#")]
        if not damaged:
            return False
        lines = pieces_path.read_text().splitlines()
        ps_mb = 0
        hashes = []
        for line in lines:
            if line.startswith("# piece_size_mb="):
                try:
                    ps_mb = int(line.split("=")[1].strip())
                except Exception:
                    pass
            elif line.startswith("#"):
                continue
            elif line.strip():
                parts = line.strip().split()
                if len(parts) == 2:
                    hashes.append(parts[1].strip())
                else:
                    hashes.append(parts[0].strip())
        if ps_mb <= 0 or not hashes:
            return False
        piece_size = ps_mb * 1024 * 1024
        file_size = pool_file.stat().st_size
        for idx in damaged:
            if idx >= len(hashes):
                continue
            start = idx * piece_size
            end = min(start + piece_size - 1, file_size - 1)
            req = urllib.request.Request(url, headers={"Range": f"bytes={start}-{end}", "User-Agent": "CG/2.0.0"})
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
            if hashlib.sha256(data).hexdigest().lower() != hashes[idx].lower():
                log_timing("cg-fetch", "pool_patch", Path(pool_file).name, t_start, now_ns(), "FAIL", 0, "")
                return False
            with open(pool_file, "r+b") as f:
                f.seek(start)
                f.write(data)
            print(f"[CG-FETCH] PATCHED piece {idx} bytes {start}-{end}", flush=True)
        parsed = _parse_pool_filename(pool_file.name)
        if parsed["is_pool_name"]:
            if _sha1_of(pool_file).lower() != parsed["checksum"].lower():
                log_timing("cg-fetch", "pool_patch", Path(pool_file).name, t_start, now_ns(), "FAIL", 0, "")
                return False
        try:
            dmg_path.unlink()
        except Exception:
            pass
        log_timing("cg-fetch", "pool_patch", Path(pool_file).name, t_start, now_ns(), "OK", file_size, "")
        return True
    except Exception as e:
        print(f"[CG-FETCH] PATCH FAIL {pool_file.name}: {e}", flush=True)
        log_error("cg-fetch", "", "ERROR", f"patch failed {pool_file}: {e}", "OPEN")
        log_timing("cg-fetch", "pool_patch", Path(pool_file).name, t_start, now_ns(), "FAIL", 0, "")
        return False
