#!/usr/bin/env python3
"""CG API Handler - BaseHTTPRequestHandler routing only, no business logic.
Split from web/api.py v2.0.1, no logic stripped.
Logic lives in api_common / api_health / api_search / api_fetch / api_errors.
English only in code, comments, logs.
"""
from __future__ import annotations
import json
import subprocess
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from api_common import ROOT, WEB_DIR, _reload_config_if_changed, _check_token, log_error, validate_specs
from api_health import health_payload, config_payload, stats_payload
from api_search import lookup_result, search_result
from api_fetch import queue_rows, backup_rows, fetch_status_result, start_fetch_job, get_last_checkpoint
from api_errors import list_errors, get_error, mark_resolved, errors_to_text

class H(BaseHTTPRequestHandler):
    def _send(self, obj, code=200):
        b = json.dumps(obj, indent=2).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _send_text(self, text, code=200):
        b = text.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _send_file(self, path, ctype):
        try:
            b = Path(path).read_bytes()
        except FileNotFoundError as e:
            print(f"[CG-API] ERROR static not found: {e}", flush=True)
            log_error("cg-api", "", "ERROR", f"static not found: {e}", "OPEN")
            return self._send({"error": "not found"}, 404)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _handle_root(self, u):
        return self._send_file(WEB_DIR / "index.html", "text/html; charset=utf-8")

    def _handle_app_js(self, u):
        return self._send_file(WEB_DIR / "app.js", "application/javascript; charset=utf-8")

    def _handle_health(self, u):
        return self._send(health_payload())

    def _handle_config(self, u):
        if not _check_token(self):
            return self._send({"error": "unauthorized, missing or invalid X-CG-Token", "error_code": "UNAUTHORIZED"}, 401)
        return self._send(config_payload())

    def _handle_stats(self, u):
        return self._send(stats_payload())

    def _handle_lookup(self, u):
        payload, code = lookup_result(self, u)
        return self._send(payload, code)

    def _handle_search(self, u):
        payload, code = search_result(self, u)
        return self._send(payload, code)

    def _handle_queue(self, u):
        return self._send(queue_rows())

    def _handle_errors(self, u):
        q = parse_qs(u.query)
        return self._send(list_errors(limit=int(q.get("limit", ["50"])[0]), tool=q.get("tool", [""])[0], error_code=q.get("error_code", [""])[0], status=q.get("status", [""])[0], since=q.get("since", [""])[0]))

    def _handle_error_one(self, u):
        eid = u.path.rsplit("/", 1)[-1]
        r = get_error(eid)
        if not r:
            return self._send({"error": "not found"}, 404)
        return self._send(r)

    def _handle_errors_download(self, u):
        q = parse_qs(u.query)
        ids_raw = q.get("ids", [""])[0]
        ids = [x.strip() for x in ids_raw.split(",") if x.strip()]
        return self._send_text(errors_to_text(ids))

    def _handle_backups(self, u):
        out = backup_rows()
        if isinstance(out, dict) and "error" in out:
            return self._send(out, 500)
        return self._send(out)

    def _handle_checkpoint(self, u):
        q = parse_qs(u.query)
        job_id = q.get('job_id', [''])[0]
        r = get_last_checkpoint(job_id)
        if not r:
            return self._send({'error': 'not found'}, 404)
        return self._send(r)

    def _handle_fetch_status(self, u):
        job_id = parse_qs(u.query).get("job_id", [""])[0]
        payload, code = fetch_status_result(job_id)
        return self._send(payload, code)

    def do_GET(self):
        _reload_config_if_changed()
        u = urlparse(self.path)
        if u.path in ("/", "/index.html"):
            return self._handle_root(u)
        if u.path == "/app.js":
            return self._handle_app_js(u)
        if u.path in ("/favicon.ico", "/favicon.svg"):
            return self._send_file(WEB_DIR / "favicon.svg", "image/svg+xml")
        if u.path == "/api/health":
            return self._handle_health(u)
        if u.path == "/api/config":
            return self._handle_config(u)
        if u.path == "/api/stats":
            return self._handle_stats(u)
        if u.path == "/api/lookup":
            return self._handle_lookup(u)
        if u.path == "/api/search":
            return self._handle_search(u)
        if u.path == "/api/queue":
            return self._handle_queue(u)
        if u.path == "/api/errors/download":
            return self._handle_errors_download(u)
        if u.path == "/api/errors":
            return self._handle_errors(u)
        if u.path.startswith("/api/errors/") and u.path.count("/") == 3:
            return self._handle_error_one(u)
        if u.path == "/api/backups":
            return self._handle_backups(u)
        if u.path == "/api/checkpoint":
            return self._handle_checkpoint(u)
        if u.path == "/api/fetch-status":
            return self._handle_fetch_status(u)
        if self.path not in ("/favicon.ico", "/favicon.svg"):
            log_error("cg-api", "", "ERROR", f"404 GET not found: {self.path}", "OPEN")
        return self._send({"error": "not found"}, 404)

    def do_POST(self):
        _reload_config_if_changed()
        u = urlparse(self.path)
        if u.path.startswith("/api/errors/") and u.path.endswith("/resolve"):
            eid = u.path.split("/")[3]
            ok = mark_resolved(eid)
            if not ok:
                return self._send({"error": "not found"}, 404)
            return self._send({"ok": True, "id": int(eid), "status": "RESOLVED"})
        if self.path in ("/api/scan", "/api/repair", "/api/fetch"):
            if not _check_token(self):
                return self._send({"error": "unauthorized, missing or invalid X-CG-Token", "error_code": "UNAUTHORIZED"}, 401)
        if self.path in ("/api/scan", "/api/repair"):
            cust = ROOT / "tools" / "cg-custodian.py"
            verify = ROOT / "tools" / "cg-pool-verify.py"
            if cust.exists():
                cmd = ["python3", str(cust)]
                if self.path == "/api/scan":
                    cmd.append("--dry-run")
            elif verify.exists():
                cmd = ["python3", str(verify)]
            else:
                return self._send({"error": "custodian / pool-verify not found", "error_code": "CUSTODIAN_MISSING"}, 500)
            out = subprocess.run(cmd, capture_output=True, text=True)
            return self._send({"stdout": out.stdout, "stderr": out.stderr, "returncode": out.returncode})
        if self.path == "/api/fetch":
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b"[]"
                specs = json.loads(body.decode() or "[]")
            except Exception as e:
                return self._send({"error": f"bad json: {e}", "error_code": "BAD_JSON"}, 400)
            ok, code, msg, _parsed = validate_specs(specs)
            if not ok:
                log_error("cg-api", "", "ERROR", f"{code}: {msg} | specs={str(specs)[:300]}", "OPEN")
                return self._send({"error": msg, "error_code": code}, 400)
            payload, http_code = start_fetch_job(specs)
            return self._send(payload, http_code)
        log_error("cg-api", "", "ERROR", f"404 POST not found: {self.path}", "OPEN")
        return self._send({"error": "not found"}, 404)

    def log_message(self, *a):
        pass

if __name__ == "__main__":
    print("DO NOT run this file directly. Run web/api.py only.", flush=True)
    raise SystemExit(2)
