#!/usr/bin/env python3
"""CG CLI - one main file for Central Guardian v300.

English only in code, comments, logs, and CLI output.
Malay is for chat between owner and assistant only.

Usage:
    python3 tools/cg.py status
    python3 tools/cg.py restart
    python3 tools/cg.py config
    python3 tools/cg.py logs
    python3 tools/cg.py queue
    python3 tools/cg.py errors
    python3 tools/cg.py errors resolve <id>
    python3 tools/cg.py help

Rules:
    1. One main file only. End users run this file, not sub-files.
    2. Never print token. Config output hides client_token.
    3. Never crash on missing container or missing server.
    4. CG must not stay down after restart. Wait for health.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request

BASE = os.environ.get("CG_URL", "http://127.0.0.1:8440")
CONTAINER = "central-guardian"

def _get(path: str) -> dict | list | None:
    """GET JSON from CG. Return None on any failure, never crash."""
    try:
        req = urllib.request.Request(BASE + path, method="GET")
        tok = os.environ.get("CG_TOKEN", "")
        if tok:
            req.add_header("X-CG-Token", tok)
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read().decode() or "{}")
    except Exception:
        return None

def _post(path: str) -> dict | None:
    """POST empty JSON to CG. Return None on any failure, never crash."""
    try:
        req = urllib.request.Request(BASE + path, method="POST", data=b"{}")
        req.add_header("Content-Type", "application/json")
        tok = os.environ.get("CG_TOKEN", "")
        if tok:
            req.add_header("X-CG-Token", tok)
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read().decode() or "{}")
    except Exception:
        return None

def _run(cmd: list) -> str:
    """Run shell command, return stdout + stderr. Never crash."""
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        return (out.stdout or "") + (out.stderr or "")
    except Exception as e:
        return f"Failed to run {' '.join(cmd)}: {e}"

def cmd_status() -> int:
    """Show health + balloon + fair share + latency. English output."""
    h = _get("/api/health")
    if not isinstance(h, dict) or not h.get("version"):
        print("CG did not answer at " + BASE)
        print("Check: docker ps | grep central-guardian")
        return 1
    print(f"CG v{h.get('version')} - OK")
    db = h.get("db") or {}
    print(f"DB files: {db.get('files', '-')} - Total: {h.get('total_gb', '-')} / {h.get('cap_gb', '-')} GB ({h.get('cap_pct', '-')}%)")
    print(f"Blocked: {'YES' if h.get('blocked') else 'NO'}")
    b = _get("/api/balloon")
    if isinstance(b, dict) and "current" in b:
        print(f"Balloon: {b.get('current')} / {b.get('total_max')} workers - Newcomer reserved: {'YES' if b.get('newcomer_reserved') else 'NO'}")
    f = _get("/api/fairshare")
    if isinstance(f, dict) and "active_clients" in f:
        print(f"Fair Share: {f.get('active_clients')} active clients - Limit per client: {f.get('fair_limit_per_client')} / {f.get('total_workers')} workers")
        print(f"Waiting small: {f.get('waiting_small')} - Waiting big: {f.get('waiting_big')}")
    m = _get("/api/metrics")
    if isinstance(m, dict) and m.get("samples"):
        print(f"Latency: P50 {m.get('p50_ms')} ms - P90 {m.get('p90_ms')} ms - P99 {m.get('p99_ms')} ms - Average {m.get('avg_ms')} ms - Samples {m.get('samples')}")
    a = _get("/api/auth-status")
    if isinstance(a, dict) and "auth_enabled" in a:
        print(f"Auth: {'ON - token required' if a.get('auth_enabled') else 'OFF - LAN open'}")
    return 0

def cmd_restart() -> int:
    """Restart container, wait for health. Never leave CG down."""
    print("Restart CG...")
    print(_run(["docker", "restart", CONTAINER]))
    for i in range(1, 31):
        h = _get("/api/health")
        if isinstance(h, dict) and h.get("version"):
            print(f"CG back up after {i} attempts - v{h.get('version')}")
            return 0
        print(f"Waiting... attempt {i}/30")
        time.sleep(2)
    print("CG did not answer after 60 seconds. Check: docker logs central-guardian --tail 50")
    return 1

def cmd_config() -> int:
    """Show config without token. English output."""
    c = _get("/api/config")
    if not isinstance(c, dict) or not c.get("version"):
        print("Cannot read config. If auth is ON, set CG_TOKEN first.")
        print("Example: CG_TOKEN=YOUR-TOKEN python3 tools/cg.py config")
        return 1
    print(f"Version: {c.get('version')}")
    print(f"Pool: {c.get('pool', '-')}")
    print(f"Cap: {c.get('cap_gb', '-')} GB")
    print(f"DB: {c.get('db_path', '-')}")
    print("Token: hidden - never shown in CLI")
    return 0

def cmd_logs() -> int:
    """Show last 50 log lines."""
    n = "50"
    if len(sys.argv) > 2 and sys.argv[2].isdigit():
        n = sys.argv[2]
    print(f"Last {n} log lines:")
    print(_run(["docker", "logs", "--tail", n, CONTAINER]))
    return 0

def cmd_queue() -> int:
    """Show fetch queue. English output."""
    rows = _get("/api/queue")
    if not isinstance(rows, list):
        print("Cannot read queue.")
        return 1
    if not rows:
        print("Queue empty - no fetch jobs.")
        return 0
    print(f"Queue: {len(rows)} jobs")
    for r in rows[:20]:
        specs = ", ".join(r.get("specs") or [])
        print(f"- {r.get('job_id')} | {r.get('status')} | {specs} | Owner: {r.get('owner', '-')} | Waiting: {r.get('waiters', 0)}")
    return 0

def cmd_errors() -> int:
    """Show OPEN errors, or resolve one. English output."""
    if len(sys.argv) > 2 and str(sys.argv[2]).lower() == "resolve":
        if len(sys.argv) < 4 or not str(sys.argv[3]).isdigit():
            print("Usage: python3 tools/cg.py errors resolve <id>")
            print("Example: python3 tools/cg.py errors resolve 8425")
            return 1
        eid = str(sys.argv[3])
        r = _post(f"/api/errors/{eid}/resolve")
        if isinstance(r, dict) and r.get("ok"):
            print(f"Error {eid} deleted - resolved and removed.")
            return 0
        print(f"Cannot close error {eid}. Check the id or if CG answers.")
        return 1
    rows = _get("/api/errors?status=OPEN&limit=20")
    if rows is None:
        print("Cannot read errors.")
        return 1
    if isinstance(rows, dict):
        rows = rows.get("errors") or rows.get("rows") or []
    if not isinstance(rows, list) or not rows:
        print("No OPEN errors - all are RESOLVED.")
        return 0
    print(f"OPEN errors: {len(rows)} shown (latest 20)")
    for r in rows[:20]:
        msg = str(r.get("message", "") or "")[:120].replace("\n", " ")
        print(f"- id={r.get('id')} code={r.get('error_code') or '-'} req={r.get('request_id') or '-'} | {msg}")
    print("Close one: python3 tools/cg.py errors resolve <id>")
    return 0

def cmd_help() -> int:
    """Show help in English, one example each."""
    print("CG CLI - Central Guardian v300")
    print("")
    print("Commands:")
    print("  status   - Show health, balloon, fair share, P50/P90/P99")
    print("             Example: python3 tools/cg.py status")
    print("")
    print("  restart  - Restart container, wait for health to answer")
    print("             Example: python3 tools/cg.py restart")
    print("")
    print("  config   - Show config without leaking token")
    print("             Example: python3 tools/cg.py config")
    print("             If auth is ON: CG_TOKEN=YOUR-TOKEN python3 tools/cg.py config")
    print("")
    print("  logs     - Show last 50 log lines")
    print("             Example: python3 tools/cg.py logs")
    print("             Example 100 lines: python3 tools/cg.py logs 100")
    print("")
    print("  queue    - Show fetch queue")
    print("             Example: python3 tools/cg.py queue")
    print("")
    print("  errors   - Show latest 20 OPEN errors")
    print("             Example: python3 tools/cg.py errors")
    print("             Close one: python3 tools/cg.py errors resolve 8425")
    print("")
    print("  help     - Show this list")
    print("             Example: python3 tools/cg.py help")
    print("")
    print("Server: CG_URL (default http://127.0.0.1:8440)")
    print("Token:  CG_TOKEN (needed only if auth is ON)")
    return 0

def main() -> int:
    """Route one command. No args = help."""
    if len(sys.argv) < 2:
        return cmd_help()
    cmd = str(sys.argv[1]).lower()
    if cmd == "status":
        return cmd_status()
    if cmd == "restart":
        return cmd_restart()
    if cmd == "config":
        return cmd_config()
    if cmd == "logs":
        return cmd_logs()
    if cmd == "queue":
        return cmd_queue()
    if cmd == "errors":
        return cmd_errors()
    if cmd in ("help", "-h", "--help"):
        return cmd_help()
    print(f"Unknown command: {cmd}")
    print("")
    return cmd_help()

if __name__ == "__main__":
    raise SystemExit(main())
