#!/usr/bin/env python3
"""CG Custodian V2 - steward for 1 pool only. One run = SCAN -> VERIFY -> PATCH/DELETE -> EVICT -> REPORT.
Plan: docs/PLAN-CUSTODIAN-AUTO-EVICT.md. No quarantine. No buckets. No tiers.
Verify must NOT touch mtime. Evict uses mtime LRU. cg-fetch HIT touches mtime.
Errors go to central.db cg_errors only. Actions go to central.db cg_actions only. No jsonl.
Timing: cg_timing shared, INTEGER ns only. Log per phase, not per file, to avoid DB flood.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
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

def find_root():
    here = Path(__file__).resolve().parent
    cur = here
    for _ in range(6):
        if (cur / "config" / "cg-config.yaml").exists():
            return cur
        if cur.parent == cur:
            break
        cur = cur.parent
    return here

def find_pool(root):
    for cand in [root.parent / "cg-cache" / "pool", root / "pool"]:
        if cand.exists():
            return cand
    return root.parent / "cg-cache" / "pool"

def parse_pool_filename(name):
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from cg_pool_name import parse_pool_filename as _p
        return _p(name)
    except Exception:
        pass
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from cg_fetch_pool import _parse_pool_filename as _q
        return _q(name)
    except Exception:
        return {"is_pool_name": False, "original": name, "checksum_type": "", "checksum": ""}

def read_config(root):
    dmg = 20
    cap_gb = 200
    pinned = []
    try:
        import yaml as _yaml
        cfg = _yaml.safe_load((root / "config" / "cg-config.yaml").read_text()) or {}
        pool_cfg = cfg.get("pool", {}) or {}
        dmg = int(pool_cfg.get("piece_damage_percent", 20))
        cap_gb = int(pool_cfg.get("max_total_gb", 200))
        cust = cfg.get("custodian", {}) or {}
        pinned = list(cust.get("pinned", []) or [])
    except Exception:
        try:
            txt = (root / "config" / "cg-config.yaml").read_text().splitlines()
            for line in txt:
                if "piece_damage_percent" in line:
                    dmg = int(line.split(":")[1].strip())
                if "max_total_gb" in line:
                    cap_gb = int(float(line.split(":")[1].strip()))
        except Exception:
            pass
    return dmg, cap_gb, pinned

def log_error(root, msg):
    try:
        db = root / "db" / "central.db"
        if not db.exists() or db.stat().st_size == 0:
            return
        con = sqlite3.connect(str(db), timeout=10)
        try:
            con.execute(
                "INSERT INTO cg_errors (time, tool, std, level, message, status) VALUES (?,?,?,?,?,?)",
                (time.time(), "cg-custodian", "", "ERROR", msg, "OPEN"),
            )
            con.commit()
        finally:
            con.close()
    except Exception:
        pass

def log_action(root, action, path, size, extra=None):
    try:
        db = root / "db" / "central.db"
        if not db.exists() or db.stat().st_size == 0:
            return
        con = sqlite3.connect(str(db), timeout=10)
        try:
            con.execute(
                "CREATE TABLE IF NOT EXISTS cg_actions (id INTEGER PRIMARY KEY AUTOINCREMENT, time REAL, tool TEXT, action TEXT, file TEXT, size INTEGER, mtime REAL, extra TEXT)"
            )
            mtime = 0.0
            try:
                mtime = float(Path(path).stat().st_mtime)
            except Exception:
                pass
            con.execute(
                "INSERT INTO cg_actions (time, tool, action, file, size, mtime, extra) VALUES (?,?,?,?,?,?,?)",
                (time.time(), "cg-custodian", action, Path(path).name, int(size), mtime, json.dumps(extra or {})),
            )
            con.commit()
        finally:
            con.close()
    except Exception:
        pass

def sha1_of(path):
    return hash_of(path, "sha1")

def hash_of(path, algo):
    h = hashlib.new(algo)
    with open(path, "rb") as f:
        while True:
            b = f.read(1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest()

def verify_pieces(path, pieces_path):
    """Return (damaged_list, total_pieces, piece_size_mb, err). Understands V2 'index hash' and V1 'hash'. Does NOT touch mtime."""
    try:
        lines = pieces_path.read_text().splitlines()
    except Exception as exc:
        return [], 0, 0, f"cannot read pieces: {exc}"
    piece_size_mb = 0
    hashes = {}
    for line in lines:
        if line.startswith("# piece_size_mb="):
            try:
                piece_size_mb = int(line.split("=")[1].strip())
            except Exception:
                pass
        elif line.startswith("#"):
            continue
        elif line.strip():
            parts = line.strip().split()
            if len(parts) == 2 and parts[0].isdigit():
                hashes[int(parts[0])] = parts[1].strip().lower()
            elif len(parts) == 1:
                hashes[len(hashes)] = parts[0].strip().lower()
    if piece_size_mb <= 0 or not hashes:
        return [], 0, 0, "bad pieces header"
    piece_size = piece_size_mb * 1024 * 1024
    damaged = []
    idx = 0
    total = len(hashes)
    try:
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
                want = hashes.get(idx, "")
                if not want or h.hexdigest().lower() != want:
                    damaged.append(idx)
                idx += 1
                if got < piece_size:
                    break
    except Exception as exc:
        return [], 0, 0, f"read fail: {exc}"
    return damaged, total, piece_size_mb, ""

def make_pieces(path, piece_size, source_url=""):
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from cg_fetch_pool import _make_pieces as _mp
        return _mp(path, piece_size, source_url)
    except Exception:
        return 0

def piece_size_for(size, root):
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from cg_fetch_pool import _piece_size_for as _ps
        return _ps(size)
    except Exception:
        return 0

def main():
    ap = argparse.ArgumentParser(description="CG Custodian V2 - 5 phases")
    ap.add_argument("--dry-run", action="store_true", help="dry-run, default")
    ap.add_argument("--apply", action="store_true", help="actually patch/delete/evict")
    ap.add_argument("--cap", type=float, default=0, help="test cap GB only, real cap from YAML")
    ap.add_argument("--pool", default="", help="test pool dir only, default real pool")
    ap.add_argument("--pinned-file", default="", help="test pinned list file, one filename per line")
    args = ap.parse_args()
    do_apply = bool(args.apply and not args.dry_run)
    root = find_root()
    dmg_threshold, cap_gb_cfg, pinned_cfg = read_config(root)
    cap_gb = float(args.cap) if args.cap and args.cap > 0 else float(cap_gb_cfg)
    cap_bytes = int(cap_gb * 1024 * 1024 * 1024)
    target_bytes = int(cap_bytes * 0.95)
    pool = Path(args.pool) if args.pool else find_pool(root)
    pinned = set(pinned_cfg or [])
    if args.pinned_file:
        try:
            for line in Path(args.pinned_file).read_text().splitlines():
                if line.strip():
                    pinned.add(line.strip())
        except Exception:
            pass
    print(f"CUSTODIAN | pool={pool} | apply={do_apply} | damage_threshold={dmg_threshold}% | cap={cap_gb}GB target={target_bytes/1024/1024/1024:.2f}GB", flush=True)
    lock_path = pool.parent / "custodian.lock" if pool.exists() else root / "custodian.lock"
    if lock_path.exists():
        print(f"CUSTODIAN LOCKED, another run active: {lock_path}", flush=True)
        return 2
    try:
        lock_path.parent.mkdir(exist_ok=True)
        lock_path.write_text(json.dumps({"time": time.time(), "pid": os.getpid()}))
    except Exception as exc:
        print(f"CUSTODIAN LOCK FAIL: {exc}", flush=True)
        return 2
    try:
        return run(root, pool, dmg_threshold, cap_bytes, target_bytes, do_apply, pinned)
    finally:
        try:
            lock_path.unlink()
        except Exception:
            pass

def run(root, pool, dmg_threshold, cap_bytes, target_bytes, do_apply, pinned):
    t_run = now_ns()
    now = time.time()
    t_scan = now_ns()
    all_files = [p for p in pool.glob("*") if p.is_file()] if pool.exists() else []
    data_files = []
    pieces_map = {}
    for p in all_files:
        if p.name.endswith(".pieces"):
            pieces_map[p.name[: -len(".pieces")]] = p
        elif p.name.endswith(".damaged"):
            continue
        elif p.name.endswith(".lock") or p.name.endswith(".pinned") or p.name.endswith(".tmp") or p.name.startswith(".tmp-"):
            continue
        else:
            data_files.append(p)
    total_bytes = 0
    for p in data_files:
        try:
            total_bytes += p.stat().st_size
        except Exception:
            pass
    for pp in pieces_map.values():
        try:
            total_bytes += pp.stat().st_size
        except Exception:
            pass
    log_timing("cg-custodian", "scan", "pool", t_scan, now_ns(), "OK", total_bytes, "")
    print(f"SCAN TOTAL={len(data_files)} files, TOTAL_SIZE={total_bytes/1024/1024/1024:.2f} GB", flush=True)
    ok = 0
    need_patch = 0
    need_delete = 0
    infos = []
    t_verify = now_ns()
    for idx, p in enumerate(sorted(data_files), 1):
        try:
            sz = p.stat().st_size
            mtime = p.stat().st_mtime
        except Exception:
            continue
        pieces_path = pieces_map.get(p.name, Path(str(p) + ".pieces"))
        has_pieces = pieces_path.exists()
        if sz >= 10 * 1024 * 1024 and not has_pieces:
            ps = piece_size_for(sz, root)
            if ps > 0:
                print(f"[{idx}/{len(data_files)}] MAKE_PIECES no .pieces: {p.name}", flush=True)
                if do_apply:
                    try:
                        make_pieces(p, ps, "")
                        pieces_path = Path(str(p) + ".pieces")
                        has_pieces = pieces_path.exists()
                    except Exception as exc:
                        log_error(root, f"make pieces {p.name}: {exc}")
                infos.append((p, sz, "ok"))
                ok += 1
                continue
        parsed = parse_pool_filename(p.name)
        if not parsed["is_pool_name"]:
            print(f"[{idx}/{len(data_files)}] SKIP NAME: {p.name}", flush=True)
            infos.append((p, sz, "skip"))
            continue
        try:
            ctype = (parsed.get("checksum_type") or "sha1").lower()
            if ctype not in ("sha1", "sha256", "md5"):
                ctype = "sha1"
            got = hash_of(p, ctype)
        except Exception as exc:
            print(f"[{idx}/{len(data_files)}] FAIL READ: {p.name}: {exc}", flush=True)
            log_error(root, f"read fail {p.name}: {exc}")
            need_delete += 1
            infos.append((p, sz, "delete-read-fail"))
            if do_apply:
                try:
                    p.unlink()
                    if has_pieces:
                        pieces_path.unlink()
                    log_action(root, "DELETE", p, sz, {"reason": "read-fail"})
                except Exception as e2:
                    log_error(root, f"delete {p.name}: {e2}")
            continue
        if got.lower() == parsed["checksum"].lower():
            ok += 1
            infos.append((p, sz, "ok"))
            continue
        if not has_pieces:
            print(f"[{idx}/{len(data_files)}] DELETE no-pieces full-mismatch: {p.name}", flush=True)
            need_delete += 1
            infos.append((p, sz, "delete-no-pieces"))
            if do_apply:
                try:
                    p.unlink()
                    log_action(root, "DELETE", p, sz, {"reason": "no-pieces-full-mismatch"})
                except Exception as e2:
                    log_error(root, f"delete {p.name}: {e2}")
            continue
        damaged, total_pieces, ps_mb, err = verify_pieces(p, pieces_path)
        if err or total_pieces == 0:
            print(f"[{idx}/{len(data_files)}] DELETE pieces-bad: {p.name}: {err}", flush=True)
            need_delete += 1
            infos.append((p, sz, "delete-pieces-bad"))
            if do_apply:
                try:
                    p.unlink()
                    pieces_path.unlink()
                    log_action(root, "DELETE", p, sz, {"reason": "pieces-bad"})
                except Exception as e2:
                    log_error(root, f"delete {p.name}: {e2}")
            continue
        pct = len(damaged) * 100 // total_pieces
        if len(damaged) == 0:
            ok += 1
            infos.append((p, sz, "ok"))
            continue
        if pct <= dmg_threshold:
            print(f"[{idx}/{len(damaged)}] PATCH {pct}% damaged {len(damaged)}/{total_pieces}: {p.name} pieces={damaged[:5]}", flush=True)
            need_patch += 1
            infos.append((p, sz, "patch"))
            if do_apply:
                try:
                    dmg_path = Path(str(p) + ".damaged")
                    with open(dmg_path, "w") as df:
                        df.write(f"# damaged_count={len(damaged)}\n")
                        df.write(f"# total_pieces={total_pieces}\n")
                        for d in damaged:
                            df.write(f"{d}\n")
                    log_action(root, "PATCH", p, sz, {"damage_pct": pct, "damaged": damaged[:10]})
                except Exception as exc:
                    log_error(root, f"write damaged {p.name}: {exc}")
            else:
                log_action(root, "PATCH-DRY", p, sz, {"damage_pct": pct, "damaged": damaged[:10]})
        else:
            print(f"[{idx}/{len(data_files)}] DELETE {pct}% damaged {len(damaged)}/{total_pieces}: {p.name}", flush=True)
            need_delete += 1
            infos.append((p, sz, "delete-bad"))
            if do_apply:
                try:
                    p.unlink()
                    if pieces_path.exists():
                        pieces_path.unlink()
                    dmg_path = Path(str(p) + ".damaged")
                    if dmg_path.exists():
                        dmg_path.unlink()
                    log_action(root, "DELETE", p, sz, {"damage_pct": pct, "reason": "damage-over-threshold"})
                except Exception as e2:
                    log_error(root, f"delete {p.name}: {e2}")
        if idx % 100 == 0 or idx == len(data_files):
            print(f"[{idx}/{len(data_files)}] progress OK={ok} PATCH={need_patch} DELETE={need_delete}", flush=True)
    log_timing("cg-custodian", "verify_all", "pool", t_verify, now_ns(), "OK", total_bytes, "")
    if do_apply:
        total_bytes = 0
        for p in pool.glob("*"):
            if not p.is_file():
                continue
            if p.name.endswith(".damaged"):
                continue
            if p.name.endswith(".lock") or p.name.endswith(".pinned") or p.name.endswith(".tmp") or p.name.startswith(".tmp-"):
                continue
            try:
                total_bytes += p.stat().st_size
            except Exception:
                pass
    print(f"AFTER PATCH/DELETE TOTAL_SIZE: {total_bytes/1024/1024/1024:.2f} GB | CAP: {cap_bytes/1024/1024/1024:.2f} GB TARGET: {target_bytes/1024/1024/1024:.2f} GB", flush=True)
    t_evict = now_ns()
    evict = []
    freed = 0
    if total_bytes > cap_bytes:
        cands = []
        for p, sz, st in infos:
            if st != "ok":
                continue
            if p.name in pinned:
                continue
            if Path(str(p) + ".pinned").exists():
                continue
            if Path(str(p) + ".lock").exists():
                continue
            try:
                mt = p.stat().st_mtime
            except Exception:
                continue
            if now - mt < 60:
                continue
            cands.append((p, sz, mt))
        cands.sort(key=lambda x: (x[2], -x[1]))
        need_free = total_bytes - target_bytes
        for p, sz, mt in cands:
            if freed >= need_free:
                break
            pp = Path(str(p) + ".pieces")
            pp_sz = 0
            if pp.exists():
                try:
                    pp_sz = pp.stat().st_size
                except Exception:
                    pp_sz = 0
            evict.append((p, sz + pp_sz))
            freed += sz + pp_sz
        print(f"OVER CAP, WOULD_EVICT: {len(evict)} files, free {freed/1024/1024/1024:.2f} GB", flush=True)
        for p, sz in evict[:10]:
            print(f"  EVICT: {p.name} {sz/1024/1024:.1f} MB", flush=True)
        if do_apply:
            for p, sz in evict:
                try:
                    p.unlink()
                    pp = Path(str(p) + ".pieces")
                    if pp.exists():
                        pp.unlink()
                    log_action(root, "EVICT", p, sz, {"freed": sz})
                except Exception as exc:
                    log_error(root, f"evict {p.name}: {exc}")
        else:
            for p, sz in evict:
                log_action(root, "EVICT-DRY", p, sz, {"freed": sz})
    else:
        print("UNDER CAP, no eviction", flush=True)
    log_timing("cg-custodian", "evict", "pool", t_evict, now_ns(), "OK", freed, "")
    dur = log_timing("cg-custodian", "custodian_run", "pool", t_run, now_ns(), "OK", total_bytes, "")
    print(f"CUSTODIAN HABIS | TOTAL={len(data_files)} OK={ok} PATCH={need_patch} DELETE={need_delete} EVICT={len(evict)} apply={do_apply} duration_s={dur}", flush=True)
    return 0

if __name__ == "__main__":
    sys.exit(main())
