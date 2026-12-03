#!/usr/bin/env python3
"""CG API Errors - CRUD for cg_errors: list, view one, filter, mark resolved, download to text.
Centralized DB: this file MUST NOT call sqlite3.connect.
It reads/writes through db_open / db_read from api_common.
Rule: when an error is read and resolved, DELETE it. Do not keep RESOLVED history.
English only in code, comments, logs.
"""
from __future__ import annotations
from api_common import db_open, db_read

def list_errors(limit=50, tool="", error_code="", status="", since=""):
    q = "SELECT id, time, tool, std, level, message, status, error_code, request_id, stack, time_ns, endpoint, method, duration_ns FROM cg_errors WHERE 1=1"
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
    try:
        rows = db_read(q, tuple(args))
    except Exception:
        return []
    return [{"id": r[0], "time": r[1], "tool": r[2], "std": r[3], "level": r[4], "message": r[5], "status": r[6], "error_code": r[7], "request_id": r[8], "stack": r[9], "time_ns": r[10], "endpoint": r[11], "method": r[12], "duration_ns": r[13]} for r in rows]

def get_error(error_id):
    try:
        rows = db_read("SELECT id, time, tool, std, level, message, status, error_code, request_id, stack, time_ns, endpoint, method, duration_ns FROM cg_errors WHERE id = ?", (int(error_id),))
    except Exception:
        return None
    if not rows:
        return None
    r = rows[0]
    return {"id": r[0], "time": r[1], "tool": r[2], "std": r[3], "level": r[4], "message": r[5], "status": r[6], "error_code": r[7], "request_id": r[8], "stack": r[9], "time_ns": r[10], "endpoint": r[11], "method": r[12], "duration_ns": r[13]}

def mark_resolved(error_id):
    """Resolve = DELETE. No RESOLVED history kept."""
    try:
        with db_open("rw") as con:
            cur = con.execute("DELETE FROM cg_errors WHERE id = ?", (int(error_id),))
            return cur.rowcount > 0
    except Exception:
        return False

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
        lines.append(f"endpoint {r['endpoint']} | method {r['method']} | duration_ns {r['duration_ns']}")
        lines.append(f"message {r['message']}")
        lines.append(f"stack {r['stack']}")
        lines.append("---")
    return "\n".join(lines)

if __name__ == "__main__":
    print("DO NOT run this file directly. Run web/api.py only.", flush=True)
    raise SystemExit(2)
