#!/usr/bin/env python3
"""CG Pool Name - parse and build pool filenames.

Pool filename format:
  <original + context>.<checksum_type>.<checksum>
Example:
  numpy-2.5.5-cp312-cp312-manylinux.whl.sha1.1qaz2wsx...
  openai--whisper-medium__model.safetensors.sha256.ab12cd34...

Rule: split last 2 dots only. Rest is original name.
No absolute path, no symlink resolve in this file.
"""
from __future__ import annotations
import argparse
import re
import sys

CHECKSUM_HEX_LEN = {"sha1": 40, "sha256": 64, "md5": 32}
HEX_RE = re.compile(r"^[0-9a-f]+$")

def is_hex(value: str, length: int) -> bool:
    if len(value) != length:
        return False
    return bool(HEX_RE.match(value.lower()))

def parse_pool_filename(name: str) -> dict:
    """Parse pool filename. Return dict with original, type, hash."""
    base = name.strip()
    is_pieces = False
    if base.endswith(".pieces"):
        is_pieces = True
        base = base[: -len(".pieces")]
    parts = base.split(".")
    if len(parts) < 3:
        return {
            "input": name,
            "is_pool_name": False,
            "is_legacy": True,
            "is_pieces": is_pieces,
            "original": base,
            "checksum_type": "",
            "checksum": "",
        }
    ctype = parts[-2].lower()
    chash = parts[-1].lower()
    if ctype not in CHECKSUM_HEX_LEN:
        return {
            "input": name,
            "is_pool_name": False,
            "is_legacy": True,
            "is_pieces": is_pieces,
            "original": base,
            "checksum_type": "",
            "checksum": "",
        }
    if not is_hex(chash, CHECKSUM_HEX_LEN[ctype]):
        return {
            "input": name,
            "is_pool_name": False,
            "is_legacy": True,
            "is_pieces": is_pieces,
            "original": base,
            "checksum_type": "",
            "checksum": "",
        }
    original = ".".join(parts[:-2])
    if not original:
        return {
            "input": name,
            "is_pool_name": False,
            "is_legacy": True,
            "is_pieces": is_pieces,
            "original": base,
            "checksum_type": "",
            "checksum": "",
        }
    return {
        "input": name,
        "is_pool_name": True,
        "is_legacy": False,
        "is_pieces": is_pieces,
        "original": original,
        "checksum_type": ctype,
        "checksum": chash,
    }

def build_pool_name(original: str, checksum_type: str, checksum: str) -> str:
    """Build pool filename from original + checksum."""
    ctype = checksum_type.lower()
    chash = checksum.lower()
    if not original or "." not in original and len(original) < 1:
        raise ValueError("original name is empty")
    if ctype not in CHECKSUM_HEX_LEN:
        raise ValueError(f"unsupported checksum type: {ctype}")
    if not is_hex(chash, CHECKSUM_HEX_LEN[ctype]):
        raise ValueError(f"invalid checksum for {ctype}: {chash}")
    out = f"{original}.{ctype}.{chash}"
    if len(out) > 255:
        raise ValueError(f"pool name too long: {len(out)} chars")
    return out

def run_selftest() -> int:
    cases = [
        ("numpy-2.5.5-cp312-cp312-manylinux.whl.sha1." + "a" * 40, True, "numpy-2.5.5-cp312-cp312-manylinux.whl", "sha1"),
        ("openai--whisper-medium__model.safetensors.sha256." + "b" * 64, True, "openai--whisper-medium__model.safetensors", "sha256"),
        ("model.tar.gz.sha1." + "c" * 40, True, "model.tar.gz", "sha1"),
        ("model.safetensors", False, "model.safetensors", ""),
        ("vocab.txt", False, "vocab.txt", ""),
        ("numpy-1.0.whl.sha1." + "z" * 40, False, "numpy-1.0.whl.sha1." + "z" * 40, ""),
        ("openai--whisper-medium__model.safetensors.sha1." + "d" * 40 + ".pieces", True, "openai--whisper-medium__model.safetensors", "sha1"),
    ]
    failed = 0
    for name, want_pool, want_orig, want_type in cases:
        got = parse_pool_filename(name)
        ok = (got["is_pool_name"] == want_pool and got["original"] == want_orig and got["checksum_type"] == want_type)
        if got["is_pieces"] and ".pieces" in name:
            ok = ok and got["is_pieces"] is True
        print(f"{'PASS' if ok else 'FAIL'}: {name[:70]} -> pool={got['is_pool_name']} orig={got['original']} type={got['checksum_type']} pieces={got['is_pieces']}")
        if not ok:
            failed += 1
    # build test
    try:
        built = build_pool_name("numpy-2.5.5-cp312-cp312-manylinux.whl", "sha1", "a" * 40)
        print(f"PASS: build -> {built}")
    except Exception as exc:
        print(f"FAIL: build -> {exc}")
        failed += 1
    print(f"SELFTEST: failed={failed} total={len(cases)+1}")
    return 1 if failed else 0

def main() -> int:
    ap = argparse.ArgumentParser(description="CG Pool Name helper")
    ap.add_argument("--selftest", action="store_true", help="run selftest")
    ap.add_argument("--parse", default="", help="parse one filename")
    args = ap.parse_args()
    if args.selftest:
        return run_selftest()
    if args.parse:
        print(parse_pool_filename(args.parse))
        return 0
    ap.print_help()
    return 0

if __name__ == "__main__":
    sys.exit(main())
