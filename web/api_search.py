#!/usr/bin/env python3
"""CG API Search - cg-lookup engine + lookup + search handlers logic.
Split from web/api.py v2.0.1, no logic stripped, no logic changed.
English only in code, comments, logs.
"""
from __future__ import annotations
import re
import sqlite3
from pathlib import Path
from urllib.parse import parse_qs
import importlib.util as _ilu
from api_common import _check_rate_limit, _check_token, _pool_dir, _db_path

_CG_LOOKUP = None
_CG_LOOKUP_TRIED = False

def _get_cg_lookup():
    global _CG_LOOKUP, _CG_LOOKUP_TRIED
    if _CG_LOOKUP is not None:
        return _CG_LOOKUP
    if _CG_LOOKUP_TRIED:
        return None
    _CG_LOOKUP_TRIED = True
    try:
        here = Path(__file__).absolute()
        cands = [here.parents[2] / "tools" / "cg-lookup.py", here.parents[1] / "tools" / "cg-lookup.py"]
        for cand in cands:
            if cand.exists():
                spec = _ilu.spec_from_file_location("cg_lookup", str(cand))
                mod = _ilu.module_from_spec(spec)
                spec.loader.exec_module(mod)
                _CG_LOOKUP = mod
                print(f"[CG-API] cg-lookup loaded from {cand}", flush=True)
                return mod
        print("[CG-API] cg-lookup not found, search falls back to LIKE", flush=True)
    except Exception as _e:
        print(f"[CG-API] cg-lookup load failed: {_e}", flush=True)
    return None

def _parse_single_word(q, lk):
    try:
        n, v = lk.parse_spec(q)
        if v is not None:
            return n, v
    except Exception:
        pass
    m = re.match(r"^(.+)-(\d+(?:\.\d+)*)$", q.strip())
    if m:
        return m.group(1), m.group(2)
    try:
        n, v = lk.parse_spec(q)
        return n, v
    except Exception:
        return q, None

def lookup_result(handler, u):
    """Returns (payload_dict, http_code). Handler only sends it."""
    if not _check_rate_limit(handler, "lookup", 30, 60):
        return {"error": "rate limit, too many requests", "error_code": "RATE_LIMIT"}, 429
    qq = parse_qs(u.query)
    q = qq.get("q", [""])[0]
    imp = qq.get("import", [""])[0]
    scan = qq.get("scan", [""])[0]
    lk = _get_cg_lookup()
    if lk is None:
        return {"error": "cg-lookup engine not found", "error_code": "LOOKUP_MISSING"}, 500
    if imp:
        if imp == "cudnn":
            return {"import": "cudnn", "found": False, "note": "cudnn is NOT a Python import. It is a C library inside nvidia-cudnn-cu12. Try: /api/lookup?q=nvidia-cudnn-cu12==9.19.0.56"}, 200
        dist = lk.IMPORT_MAP.get(imp, imp)
        r = lk.lookup_one(dist, None)
        r["import"] = imp
        r["distribution"] = dist
        return r, 200
    if scan:
        imps = lk.extract_imports(scan)
        results = []
        for im in imps:
            dist = lk.IMPORT_MAP.get(im, im)
            rr = lk.lookup_one(dist, None)
            rr["import"] = im
            rr["distribution"] = dist
            results.append(rr)
        return {"scan": scan, "imports": results}, 200
    if not q:
        return {"error": "missing q, e.g. /api/lookup?q=torch==2.11.0 or ?import=torch", "error_code": "BAD_SPEC"}, 400
    if " " in q.strip() or "\t" in q:
        return {"error": "q must be 1 word, no space. Use cudnn-9.19.0.56, not cudnn 9.19.0.56", "error_code": "BAD_SPEC"}, 400
    name, ver = _parse_single_word(q, lk)
    r = lk.lookup_one(name, ver)
    return r, 200

def search_result(handler, u):
    """Returns (payload, http_code). Handler only sends it."""
    if not _check_rate_limit(handler, "search", 30, 60):
        return {"error": "rate limit, too many requests", "error_code": "RATE_LIMIT"}, 429
    q = parse_qs(u.query).get("q", [""])[0]
    exact_s = parse_qs(u.query).get("exact", ["true"])[0].lower()
    if not q.strip():
        return {"error": "missing q, e.g. /api/search?q=torch", "error_code": "BAD_SPEC"}, 400
    if " " in q.strip() or "\t" in q:
        return {"error": "q must be 1 word, no space. Use cudnn-9.19.0.56, not cudnn 9.19.0.56", "error_code": "BAD_SPEC"}, 400
    if exact_s not in ("true", "false"):
        return {"error": "exact must be true or false", "error_code": "BAD_SPEC"}, 400
    if exact_s == "false" and not _check_token(handler):
        return {"error": "unauthorized, exact=false needs X-CG-Token", "error_code": "UNAUTHORIZED"}, 401
    pool_p = _pool_dir()
    pool_rows = []
    if pool_p.exists():
        try:
            ql = q.lower()
            for f in pool_p.iterdir():
                if not f.is_file():
                    continue
                if f.name.endswith(".pieces") or f.name.endswith(".damaged"):
                    continue
                if ql in f.name.lower():
                    try:
                        sz = f.stat().st_size
                    except Exception:
                        sz = 0
                    pool_rows.append((str(f), "", sz, "OK"))
                    if len(pool_rows) >= 100:
                        break
        except Exception:
            pool_rows = []
    if exact_s == "false":
        return pool_rows[:100], 200
    lk = _get_cg_lookup()
    if lk is not None and q.strip():
        try:
            name, ver = _parse_single_word(q, lk)
            if ver is None:
                if pool_rows:
                    return pool_rows, 200
                r0 = lk.lookup_one(name, None)
                if r0.get("suggestions"):
                    return {"rows": [], "suggestions": r0.get("suggestions")}, 200
                return [], 200
            r = lk.lookup_one(name, ver)
            if r.get("found"):
                rows = [(f["path"], "", int(f["size_mb"] * 1024 * 1024), f["status"]) for f in r.get("files", [])]
                return rows, 200
            if pool_rows:
                return pool_rows, 200
            if r.get("suggestions"):
                return {"rows": [], "suggestions": r.get("suggestions")}, 200
            return [], 200
        except Exception:
            pass
    if pool_rows:
        return pool_rows, 200
    db = _db_path()
    if db is None:
        return [], 200
    con = sqlite3.connect(str(db))
    try:
        rows = con.execute(
            "SELECT path, checksum AS sha256, size, status FROM cg_files WHERE path LIKE ? OR name LIKE ? OR original LIKE ? LIMIT 100",
            (f"%{q}%", f"%{q}%", f"%{q}%"),
        ).fetchall()
    finally:
        con.close()
    return rows, 200

if __name__ == "__main__":
    print("DO NOT run this file directly. Run web/api.py only.", flush=True)
    raise SystemExit(2)
