#!/usr/bin/env python3
"""cg-db-rebuild: rebuild central.db from pool filenames + .pieces sidecars.

Rule: pool is source of truth, DB is light index only.
Parse pool name: <original + context>.<checksum_type>.<checksum>
Split last 2 dots only. Handle double suffix .sha1.sha1 / .sha256.sha256 / .md5.md5.
Never delete pool files. Write to central.db.new, swap only after count + size match.

Option A columns on cg_files:
  status TEXT     - OK by default on rebuild, preserved if live DB already has it
  last_used INTEGER - unix seconds, preserved if live DB already has it,
                      else seeded once from pool mtime on first rebuild only.
                      After that, only janitor/housekeeping/fetch update it.
                      Housekeeping age rule is unchanged: age comes from
                      last_used only, never from mtime.
  age_days INTEGER  - whole days since last_used, 0 if last_used is 0/unknown
  folder TEXT       - pool folder name, e.g. pool
  path TEXT         - full pool path, e.g. /.../pool/<name>
"""
import hashlib
import sqlite3
import sys
from pathlib import Path
import time

def log_timing(tool, operation, fname, start_ns, end_ns, status, size=0, repo=""):
    # Delegate to shared cg_timing. INTEGER ns only, no REAL/float.
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).parent))
    from cg_timing import log_timing as _shared
    return _shared(tool, operation, fname, start_ns, end_ns, status, size, repo)

_p = Path(__file__).absolute().parent
while _p != _p.parent and not (_p / "config" / "cg-config.yaml").exists():
    _p = _p.parent
ROOT = _p

def _find_pool_dir():
    for cand in [ROOT.parent / "cg-cache" / "pool", ROOT / "cg-cache" / "pool", ROOT / "pool"]:
        if cand.exists():
            return cand
    return ROOT.parent / "cg-cache" / "pool"

POOL = _find_pool_dir()
DB_NEW = ROOT / "db" / "central.db.new"
DB_LIVE = ROOT / "db" / "central.db"
CHECKSUM_TYPES = {"sha1", "sha256", "md5"}
HEX_LEN = {"sha1": 40, "sha256": 64, "md5": 32}

def parse_pool_name(name):
    parts = name.split(".")
    if len(parts) < 3:
        return {"ok": False, "error": "no checksum suffix", "name": name}
    last = parts[-1]
    second = parts[-2]
    # Double suffix: sha1.sha1, sha256.sha256, md5.md5
    if last in CHECKSUM_TYPES and second in CHECKSUM_TYPES and last == second:
        original = ".".join(parts[:-2])
        return {"ok": True, "original": original, "checksum_type": second, "checksum": "", "double_suffix": True, "name": name}
    # Normal: <original>.<type>.<hex>
    if second in CHECKSUM_TYPES and len(last) == HEX_LEN.get(second, 0):
        original = ".".join(parts[:-2])
        return {"ok": True, "original": original, "checksum_type": second, "checksum": last, "double_suffix": False, "name": name}
    # Unknown: treat as original, checksum empty, caller must recompute
    return {"ok": True, "original": name, "checksum_type": "", "checksum": "", "double_suffix": False, "name": name}

def read_pieces(pool_file):
    pp = Path(str(pool_file) + ".pieces")
    if not pp.exists():
        return {"piece_size_mb": 0, "piece_count": 0, "source_url": ""}
    out = {"piece_size_mb": 0, "piece_count": 0, "source_url": ""}
    for line in pp.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("# piece_size_mb="):
            out["piece_size_mb"] = int(s.split("=", 1)[1])
        elif s.startswith("# piece_count="):
            out["piece_count"] = int(s.split("=", 1)[1])
        elif s.startswith("# source_url="):
            out["source_url"] = s.split("=", 1)[1]
    return out

def read_live_cg_files():
    """Read status/last_used from live DB if it already has Option A columns.

    Returns dict name -> {"status": str, "last_used": int}.
    Missing file, missing table, or missing columns -> empty dict, no crash.
    Pool stays truth; live DB values are only preserved, never invented.
    """
    out = {}
    try:
        if not DB_LIVE.exists() or DB_LIVE.stat().st_size == 0:
            return out
        con = sqlite3.connect(str(DB_LIVE), timeout=10)
        try:
            cols = [r[1] for r in con.execute("PRAGMA table_info(cg_files)").fetchall()]
            if "status" not in cols or "last_used" not in cols:
                return out
            for name, status, last_used in con.execute("SELECT name, status, last_used FROM cg_files").fetchall():
                try:
                    lu = int(last_used) if last_used is not None else 0
                except Exception:
                    lu = 0
                out[str(name)] = {"status": str(status) if status else "OK", "last_used": lu}
        finally:
            con.close()
    except Exception:
        return out
    return out

def main():
    t_start = time.time_ns()
    if DB_NEW.exists():
        DB_NEW.unlink()
    con = sqlite3.connect(str(DB_NEW))
    cur = con.cursor()
    cur.execute("CREATE TABLE cg_files (name TEXT PRIMARY KEY, original TEXT, size INTEGER, mtime REAL, checksum_type TEXT, checksum TEXT, source_url TEXT, piece_size_mb INTEGER, piece_count INTEGER, double_suffix INTEGER, status TEXT, last_used INTEGER, age_days INTEGER, folder TEXT, path TEXT)")
    cur.execute("CREATE TABLE cg_errors (id INTEGER PRIMARY KEY AUTOINCREMENT, time REAL, tool TEXT, std TEXT, level TEXT, message TEXT, status TEXT, error_code TEXT DEFAULT '', request_id TEXT DEFAULT '', stack TEXT DEFAULT '', time_ns INTEGER DEFAULT 0, endpoint TEXT DEFAULT '', method TEXT DEFAULT '', duration_ns INTEGER DEFAULT NULL)")
    cur.execute("CREATE TABLE cg_debug (id INTEGER PRIMARY KEY AUTOINCREMENT, time REAL, time_ns INTEGER, request_id TEXT, tool TEXT, endpoint TEXT, method TEXT, message TEXT, start_ns INTEGER, end_ns INTEGER, duration_ns INTEGER)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cg_errors_status ON cg_errors(status)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cg_errors_time ON cg_errors(time)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cg_errors_error_code ON cg_errors(error_code)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cg_errors_request ON cg_errors(request_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cg_errors_endpoint ON cg_errors(endpoint)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cg_errors_status_code ON cg_errors(status, error_code)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cg_files_folder ON cg_files(folder)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cg_files_status ON cg_files(status)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cg_files_checksum ON cg_files(checksum)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cg_files_path ON cg_files(path)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cg_debug_request ON cg_debug(request_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cg_debug_time ON cg_debug(time_ns)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cg_debug_endpoint ON cg_debug(endpoint)")
    live = read_live_cg_files()
    now_s = int(time.time())
    total = 0
    total_bytes = 0
    doubles = []
    for p in sorted(POOL.iterdir()):
        if not p.is_file():
            continue
        if p.name.endswith(".pieces") or p.name.endswith(".lock") or p.name.endswith(".pinned") or p.name.endswith(".tmp"):
            continue
        parsed = parse_pool_name(p.name)
        st = p.stat()
        pieces = read_pieces(p)
        # Option A: preserve live values when they exist, else seed once.
        kept = live.get(p.name)
        if kept is not None:
            status = kept["status"] or "OK"
            last_used = kept["last_used"] or 0
        else:
            status = "OK"
            last_used = int(st.st_mtime)
        if last_used and last_used > 0:
            age_days = (now_s - last_used) // 86400
            if age_days < 0:
                age_days = 0
        else:
            age_days = 0
        folder = POOL.name
        path = str(p)
        cur.execute("INSERT INTO cg_files VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (p.name, parsed.get("original", ""), st.st_size, st.st_mtime, parsed.get("checksum_type", ""), parsed.get("checksum", ""), pieces["source_url"], pieces["piece_size_mb"], pieces["piece_count"], 1 if parsed.get("double_suffix") else 0, status, last_used, age_days, folder, path))
        total += 1
        total_bytes += st.st_size
        if parsed.get("double_suffix"):
            doubles.append(p.name)
    con.commit()
    con.close()
    t_end = time.time_ns()
    dur = log_timing("cg-db-rebuild", "rebuild_all", "central.db.new", t_start, t_end, "OK", total_bytes, "")
    print({"ok": True, "db_new": str(DB_NEW), "total_files": total, "total_gb": round(total_bytes / (1024**3), 3), "double_suffix_files": doubles, "duration_s": dur, "duration_ns": int(t_end - t_start)})
    return 0

if __name__ == "__main__":
    sys.exit(main())
