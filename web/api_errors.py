#!/usr/bin/env python3
"""CG API Errors - CRUD for cg_errors: list, view one, filter, mark resolved, download to text.
Split v2.1.0 Task 4. No logic stripped.
English only in code, comments, logs.
"""
from __future__ import annotations
import sqlite3
from api_common import _db_path

def list_errors(limit=50, tool="", error_code="", status="", since=""):
    db = _db_path()
    if db is None:
        return []
    con = sqlite3.connect(str(db))
    try:
        q = "SELECT id, time, tool, std, level, message, status, error_code, request_id, stack, time_ns FROM cg_errors WHERE 1=1"
        args = []
        if tool:
            q += " AND tool = ?"
            args.append(tool)
        if error_code:
            q += " AND error_code = ?"
            args.append(error_code)
        if status:
            q += " AND status = ?"
            args.append(status)
        if since:
            q += " AND time >= ?"
            args.append(float(since))
        q += " ORDER BY time DESC LIMIT ?"
        args.append(int(limit))
        rows = con.execute(q, args).fetchall()
        return [{"id": r[0], "time": r[1], "tool": r[2], "std": r[3], "level": r[4], "message": r[5], "status": r[6], "error_code": r[7], "request_id": r[8], "stack": r[9], "time_ns": r[10]} for r in rows]
    finally:
        con.close()

def get_error(error_id):
    db = _db_path()
    if db is None:
        return None
    con = sqlite3.connect(str(db))
    try:
        r = con.execute("SELECT id, time, tool, std, level, message, status, error_code, request_id, stack, time_ns FROM cg_errors WHERE id = ?", (int(error_id),)).fetchone()
        if not r:
            return None
        return {"id": r[0], "time": r[1], "tool": r[2], "std": r[3], "level": r[4], "message": r[5], "status": r[6], "error_code": r[7], "request_id": r[8], "stack": r[9], "time_ns": r[10]}
    finally:
        con.close()

def mark_resolved(error_id):
    db = _db_path()
    if db is None:
        return False
    con = sqlite3.connect(str(db))
    try:
        cur = con.execute("UPDATE cg_errors SET status = 'RESOLVED' WHERE id = ?", (int(error_id),))
        con.commit()
        return cur.rowcount > 0
    finally:
        con.close()

def errors_to_text(error_ids):
    """Download selected errors to plain text for assistant. Returns text."""
    lines = []
    for eid in error_ids:
        r = get_error(eid)
        if not r:
            lines.append(f"ID {eid}: NOT FOUND")
            continue
        lines.append(f"ID {r['id']} | time {r['time']} | time_ns {r['time_ns']} | tool {r['tool']} | level {r['level']} | status {r['status']}")
        lines.append(f"error_code {r['error_code']} | request_id {r['request_id']} | std {r['std']}")
        lines.append(f"message {r['message']}")
        lines.append(f"stack {r['stack']}")
        lines.append("---")
    return "\n".join(lines)

if __name__ == "__main__":
    print("DO NOT run this file directly. Run web/api.py only.", flush=True)
    raise SystemExit(2)
