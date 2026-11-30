#!/usr/bin/env python3
"""cg-lookup V2: single entry point to ask Central Guardian.

One place to ask. Answer is chained (oil filter -> engine oil -> oil seal).
Lookup only, never downloads. Read-only.

V2 changes:
  Pool first, DB second. Pool is source of truth, DB is light index only.
  DB table is cg_files (name, original, size), NOT old files table.
  S3 fuzzy: typo reqests suggests requests via difflib.
  No hardcoded /central, /app, /mnt paths. No .resolve(), use .absolute().
  One config only: config/cg-config.yaml.

Usage:
  cg-lookup "nvidia-cudnn-cu12==9.19.0.56"
  cg-lookup "torch==2.11.0"
  cg-lookup "reqests==2.31.0"  -> NOT FOUND, Did you mean: requests ?
  cg-lookup --import torch
  cg-lookup --import cudnn
  cg-lookup --scan /opt/03-ai-heavy/dia2/std/
  cg-lookup "cudnn 9.19.0.56" --json
  cg-lookup --function printf  -> rejected, use --import / spec

Timing: cg_timing shared, INTEGER ns only. One row per CLI invocation, not per recursive chain step.
"""
import argparse
import difflib
import hashlib
import json
import os
import re
import sqlite3
import sys
import zipfile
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

_p = Path(__file__).absolute().parent
while _p != _p.parent and not (_p / "config" / "cg-config.yaml").exists():
    _p = _p.parent
ROOT = _p
CONFIG_FILE = ROOT / "config" / "cg-config.yaml"
try:
    import yaml as _yaml
    _CFG_PATH = CONFIG_FILE if CONFIG_FILE.exists() else None
    CG_CFG = _yaml.safe_load(_CFG_PATH.read_text()) or {} if _CFG_PATH else {}
except Exception:
    CG_CFG = {}

def _db_path():
    try:
        cfg_db = CG_CFG.get("storage", {}).get("db_path", "") or ""
        if cfg_db:
            p = Path(cfg_db)
            if p.is_absolute():
                p = ROOT / "db" / p.name
            else:
                p = ROOT / p
            if p.exists():
                return p
        cand = ROOT / "db" / "central.db"
        return cand
    except Exception:
        return ROOT / "db" / "central.db"

DB = _db_path()

def _find_pool_dir():
    for cand in [ROOT.parent / "cg-cache" / "pool", ROOT / "cg-cache" / "pool", ROOT / "pool"]:
        if cand.exists():
            return cand
    return ROOT.parent / "cg-cache" / "pool"

POOL_DIR = _find_pool_dir()
WHEEL_DIRS = [POOL_DIR, ROOT / "wheels"]
IMPORT_MAP = {"torch": "torch", "numpy": "numpy", "soundfile": "soundfile", "sf": "soundfile", "fastapi": "fastapi", "pydantic": "pydantic", "transformers": "transformers", "dia": "dia", "melotts": "melotts"}

def norm_name(s):
    return re.sub(r"[-_.]+", "_", s.strip().lower())

def parse_spec(raw):
    raw = raw.strip()
    m = re.match(r"^([A-Za-z0-9_.\-]+)\s+([0-9][A-Za-z0-9_.\+\-]*)?$", raw)
    if m and "==" not in raw and m.group(2):
        return m.group(1), m.group(2)
    if "==" in raw:
        n, v = raw.split("==", 1)
        return n.strip(), v.strip()
    if "-" in raw:
        for idx in range(len(raw) - 1, -1, -1):
            if raw[idx] == "-" and idx + 1 < len(raw) and raw[idx + 1].isdigit():
                suffix = raw[idx + 1:]
                if "." in suffix or suffix.isdigit():
                    return raw[:idx], suffix
    return raw, None

CHECKSUM_LEN = {"sha1": 40, "sha256": 64, "md5": 32}
HEX_RE = re.compile(r"^[0-9a-f]+$")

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

def _dist_from_original(original):
    base = original
    if "__" in base and not base.lower().endswith(".whl"):
        return base.split("__")[0]
    if base.lower().endswith(".whl"):
        stem = base[:-4]
        parts = stem.split("-")
        for i, p in enumerate(parts):
            if p and p[0].isdigit():
                return "-".join(parts[:i]) if i > 0 else stem
        return stem
    stem = base.split(".")[0]
    return stem

def _pool_search(name, version=None):
    if not POOL_DIR.exists():
        return []
    if norm_name(name) == "cudnn" and not version:
        return []
    wanted_norm = norm_name(name)
    wanted_ver_norm = norm_name(version) if version else None
    allowed = {wanted_norm}
    if wanted_norm == "cudnn":
        allowed.add("nvidia_cudnn_cu12")
    out = []
    seen = set()
    try:
        for p in POOL_DIR.iterdir():
            if not p.is_file():
                continue
            if p.name.endswith(".pieces") or p.name.endswith(".damaged"):
                continue
            parsed = _parse_pool_filename(p.name)
            original = parsed["original"] if parsed["is_pool_name"] else p.name
            dist = _dist_from_original(original)
            dist_norm = norm_name(dist)
            if dist_norm not in allowed:
                if wanted_norm == "cudnn" and dist_norm.startswith("nvidia_cudnn_cu"):
                    pass
                else:
                    continue
            if version:
                if original.lower().endswith(".whl"):
                    stem = original[:-4]
                    parts = stem.split("-")
                    ver_idx = None
                    for i, part in enumerate(parts):
                        if part and part[0].isdigit():
                            ver_idx = i
                            break
                    if ver_idx is None:
                        continue
                    file_ver = parts[ver_idx].split("+")[0]
                    if norm_name(file_ver) != wanted_ver_norm:
                        continue
                else:
                    if wanted_ver_norm not in norm_name(original):
                        continue
            if p.name in seen:
                continue
            seen.add(p.name)
            try:
                size_mb = round(p.stat().st_size / (1024 * 1024), 1)
            except Exception:
                size_mb = 0.0
            out.append({"path": str(p), "size_mb": size_mb, "status": "OK"})
            if len(out) >= 20:
                break
    except Exception:
        return []
    return out

def db_search(name, version=None):
    """DB fallback: query cg_files only. Never crash if table missing."""
    if not DB.exists():
        return []
    if norm_name(name) == "cudnn" and not version:
        return []
    try:
        con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    except Exception:
        return []
    try:
        try:
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "cg_files" not in tables:
                return []
            pat = f"%{norm_name(name)}%"
            if version:
                pat = f"%{norm_name(name)}%{norm_name(version)}%"
            rows = con.execute("SELECT name, original, size FROM cg_files WHERE lower(replace(original,'-','_')) LIKE ? OR lower(replace(name,'-','_')) LIKE ? LIMIT 50", (pat, pat)).fetchall()
        except Exception:
            return []
        wanted_norm = norm_name(name)
        wanted_ver_norm = norm_name(version) if version else None
        allowed_dists = {wanted_norm}
        if wanted_norm == "cudnn":
            allowed_dists.add("nvidia_cudnn_cu12")
        seen = set()
        out = []
        for (pool_name, original, size) in rows:
            b = original or pool_name
            if b.lower().endswith(".whl"):
                base = b[:-4]
                parts = base.split("-")
                ver_idx = None
                for i, p in enumerate(parts):
                    if p and p[0].isdigit():
                        ver_idx = i
                        break
                if ver_idx is None:
                    continue
                dist = "-".join(parts[:ver_idx])
                dist_norm = norm_name(dist)
                if dist_norm not in allowed_dists:
                    if wanted_norm == "cudnn" and dist_norm.startswith("nvidia_cudnn_cu"):
                        pass
                    else:
                        continue
                if version:
                    file_ver = parts[ver_idx].split("+")[0]
                    if norm_name(file_ver) != wanted_ver_norm:
                        continue
            else:
                nb = norm_name(b)
                if not (nb == wanted_norm or nb.startswith(wanted_norm + "_")):
                    if wanted_norm == "cudnn" and "nvidia_cudnn_cu" in nb:
                        pass
                    else:
                        continue
                if version:
                    if wanted_ver_norm not in nb:
                        continue
            if pool_name in seen:
                continue
            seen.add(pool_name)
            out.append({"path": pool_name, "size_mb": round((size or 0) / (1024 * 1024), 1), "status": "OK"})
            if len(out) >= 20:
                break
        return out
    finally:
        try:
            con.close()
        except Exception:
            pass

def _all_dist_names():
    norm_to_display = {}
    for k, v in IMPORT_MAP.items():
        norm_to_display[norm_name(v)] = v
        norm_to_display[norm_name(k)] = v
    try:
        if POOL_DIR.exists():
            for p in POOL_DIR.iterdir():
                if not p.is_file():
                    continue
                if p.name.endswith(".pieces") or p.name.endswith(".damaged"):
                    continue
                parsed = _parse_pool_filename(p.name)
                original = parsed["original"] if parsed["is_pool_name"] else p.name
                dist = _dist_from_original(original)
                if dist:
                    norm_to_display[norm_name(dist)] = dist
    except Exception:
        pass
    try:
        if DB.exists():
            con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
            try:
                tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                if "cg_files" in tables:
                    rows = con.execute("SELECT original FROM cg_files LIMIT 2000").fetchall()
                    for (orig,) in rows:
                        if not orig:
                            continue
                        dist = _dist_from_original(orig)
                        if dist:
                            norm_to_display[norm_name(dist)] = dist
            finally:
                con.close()
    except Exception:
        pass
    return norm_to_display

def suggest_names(query, limit=3):
    try:
        q_norm = norm_name(query)
        if not q_norm:
            return []
        candidates = _all_dist_names()
        if not candidates:
            return []
        names = list(candidates.keys())
        close = difflib.get_close_matches(q_norm, names, n=limit, cutoff=0.6)
        out = []
        for c in close:
            disp = candidates.get(c, c)
            if disp not in out:
                out.append(disp)
        return out
    except Exception:
        return []

def wheel_deps(wheel_path):
    try:
        with zipfile.ZipFile(wheel_path) as z:
            meta = [n for n in z.namelist() if n.endswith("METADATA")]
            if not meta:
                return []
            txt = z.read(meta[0]).decode(errors="ignore")
            deps = []
            for line in txt.splitlines():
                if line.startswith("Requires-Dist:"):
                    d = line.split(":", 1)[1].strip()
                    d = re.split(r"[;\s(]", d)[0]
                    d = re.split(r"\[", d)[0]
                    if d:
                        deps.append(d)
            return deps
    except Exception:
        return []

def find_wheel_file(path_str):
    p = Path(path_str)
    if p.exists():
        return p
    for wd in WHEEL_DIRS:
        cand = wd / p.name
        if cand.exists():
            return cand
    return None

def lookup_one(name, version=None, depth=0, seen=None):
    seen = seen or set()
    key = f"{norm_name(name)}=={version or ''}"
    if key in seen or depth > 2:
        return None
    seen.add(key)
    rows = _pool_search(name, version)
    if not rows:
        rows = db_search(name, version)
    found = bool(rows)
    out = {"spec": f"{name}=={version}" if version else name, "found": found, "files": rows[:3], "chain": [], "note": "", "suggestions": []}
    if found and rows:
        wf = find_wheel_file(rows[0]["path"])
        if wf and str(wf).lower().endswith(".whl"):
            for dep in wheel_deps(wf):
                dn, dv = parse_spec(dep) if "==" in dep else (dep, None)
                dn = re.split(r"[<>=!~]", dn)[0]
                child = lookup_one(dn, None, depth + 1, seen)
                if child:
                    out["chain"].append(child)
    if not found:
        sugg = suggest_names(name)
        out["suggestions"] = sugg
        if sugg:
            out["note"] = f"NOT FOUND in CG store. Did you mean: {', '.join(sugg)} ? Check if optional/test dep; core deps are listed without extras."
        else:
            out["note"] = "NOT FOUND in CG store. Check if optional/test dep; core deps are listed without extras."
    return out

def extract_imports(scan_dir):
    imports = set()
    for py in Path(scan_dir).rglob("*.py"):
        try:
            txt = py.read_text(errors="ignore")
        except Exception:
            continue
        STDLIB = {"os","sys","io","time","uuid","tempfile","pathlib","re","json","typing","collections","functools","itertools","math","random","datetime","subprocess","shutil","logging","argparse","dataclasses","enum","hashlib","base64"}
        for line in txt.splitlines():
            s = line.strip()
            if s.startswith("import "):
                rest = s[len("import "):].split("#")[0]
                for part in rest.split(","):
                    name = part.strip().split(".")[0].split(" as ")[0].strip()
                    if name and name not in STDLIB:
                        imports.add(name)
            elif s.startswith("from "):
                parts = s.split()
                if len(parts) >= 2 and parts[1] != ".":
                    name = parts[1].split(".")[0]
                    if name not in STDLIB:
                        imports.add(name)
    return sorted(imports)

def main():
    t_run = now_ns()
    ap = argparse.ArgumentParser(description="cg-lookup: one place to ask CG, chained answer.")
    ap.add_argument("spec", nargs="?", help='e.g. "nvidia-cudnn-cu12==9.19.0.56" or "torch==2.11.0" or "cudnn 9.19.0.56"')
    ap.add_argument("--import", dest="imp", help="import name, e.g. torch")
    ap.add_argument("--scan", help="scan a folder for import statements, lookup each")
    ap.add_argument("--function", help="function name - rejected, CG does not search functions")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.function:
        msg = {"error": "CG does not search functions. Function names are not library names (printf() is in libc, not in a wheel). Give import name or spec. Example: cg-lookup --import torch  OR  cg-lookup --scan /opt/03-ai-heavy/dia2/std/"}
        print(json.dumps(msg, indent=2) if a.json else f"REJECTED: {msg['error']}")
        log_timing("cg-lookup", "lookup", "--function", t_run, now_ns(), "REJECTED", 0, "")
        return 2
    if a.scan:
        imps = extract_imports(a.scan)
        results = []
        for im in imps:
            dist = IMPORT_MAP.get(im, im)
            r = lookup_one(dist, None)
            r["import"] = im
            r["distribution"] = dist
            results.append(r)
        if a.json:
            print(json.dumps({"scan": a.scan, "imports": results}, indent=2))
        else:
            print(f"SCAN {a.scan} — {len(imps)} imports found in code:")
            for r in results:
                st = "FOUND" if r["found"] else "NOT FOUND"
                print(f"  import {r['import']} -> {r['distribution']} : {st} ({len(r['files'])} files)")
                for c in r["chain"][:5]:
                    print(f"    + needs {c['spec']}: {'FOUND' if c['found'] else 'NOT FOUND'}")
                if not r["found"] and r.get("suggestions"):
                    print(f"    Did you mean: {', '.join(r['suggestions'])} ?")
        log_timing("cg-lookup", "lookup", f"scan:{a.scan}", t_run, now_ns(), "OK" if all(r["found"] for r in results) else "PARTIAL", 0, "")
        return 0 if all(r["found"] for r in results) else 1
    if a.imp:
        if a.imp == "cudnn":
            msg = {"import": "cudnn", "found": False, "note": "cudnn is NOT a Python import. It is a C library inside nvidia-cudnn-cu12. Try: cg-lookup \"nvidia-cudnn-cu12==9.19.0.56\""}
            print(json.dumps(msg, indent=2) if a.json else f"NOT FOUND as import — {msg['note']}")
            log_timing("cg-lookup", "lookup", "import:cudnn", t_run, now_ns(), "NOT_FOUND", 0, "")
            return 1
        dist = IMPORT_MAP.get(a.imp, a.imp)
        r = lookup_one(dist, None)
        r["import"] = a.imp
        r["distribution"] = dist
        if a.json:
            print(json.dumps(r, indent=2))
        else:
            print(f"import {a.imp} -> {dist} : {'FOUND' if r['found'] else 'NOT FOUND'}")
            for f in r["files"][:3]:
                print(f"  {f['path']} ({f['size_mb']} MB, {f['status']})")
            for c in r["chain"]:
                print(f"  + needs {c['spec']}: {'FOUND' if c['found'] else 'NOT FOUND'}")
            if not r["found"] and r.get("suggestions"):
                print(f"  Did you mean: {', '.join(r['suggestions'])} ?")
        log_timing("cg-lookup", "lookup", f"import:{a.imp}", t_run, now_ns(), "FOUND" if r["found"] else "NOT_FOUND", 0, "")
        return 0 if r["found"] else 1
    if not a.spec:
        ap.print_help()
        return 2
    name, ver = parse_spec(a.spec)
    r = lookup_one(name, ver)
    if a.json:
        print(json.dumps(r, indent=2))
    else:
        print(f"{r['spec']} : {'FOUND' if r['found'] else 'NOT FOUND'}")
        for f in r["files"][:3]:
            print(f"  {f['path']} ({f['size_mb']} MB, {f['status']})")
        if r["chain"]:
            print("  CHAINED — if you take this alone, you also need (oil filter -> oil -> seal):")
            for c in r["chain"]:
                print(f"    + {c['spec']}: {'FOUND' if c['found'] else 'NOT FOUND <-- missing, build will fail'}")
                for cc in c["chain"][:3]:
                    print(f"        + {cc['spec']}: {'FOUND' if cc['found'] else 'NOT FOUND'}")
        if not r["found"]:
            print("  NOTE: Not in CG. Do NOT take parent alone. Fetch full pack or change spec.")
            if r.get("suggestions"):
                print(f"  Did you mean: {', '.join(r['suggestions'])} ?")
    log_timing("cg-lookup", "lookup", a.spec, t_run, now_ns(), "FOUND" if r["found"] else "NOT_FOUND", 0, "")
    return 0 if r["found"] else 1

if __name__ == "__main__":
    sys.exit(main())
