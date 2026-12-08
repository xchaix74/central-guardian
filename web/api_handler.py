#!/usr/bin/env python3
"""CG API Handler - BaseHTTPRequestHandler routing only, no business logic.
Split from web/api.py v2.0.1, no logic removed.
Logic lives in api_common / api_health / api_search / api_fetch / api_errors.
English only in code, comments, logs.
"""
from __future__ import annotations
import json
import subprocess
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from api_common import ROOT, WEB_DIR, _reload_config_if_changed, _check_token, _auth_enabled, log_error, log_debug, new_request_id, validate_specs, BALLOON, BALLOON_LIMITS, FAIRSHARE
import threading as _threading
from api_health import health_payload, config_payload, stats_payload
from api_search import lookup_result, search_result
from api_fetch import queue_rows, backup_rows, fetch_status_result, start_fetch_job, get_last_checkpoint
from api_errors import list_errors, get_error, mark_resolved, errors_to_text

try:
    from masking import mask_text as _mask_text
except Exception:
    def _mask_text(x):
        return str(x or '')

try:
    import metrics as _metrics
except Exception:
    _metrics = None

class H(BaseHTTPRequestHandler):
    def _client_label(self):
        try:
            ip = self.client_address[0] if hasattr(self, "client_address") else ""
        except Exception:
            ip = ""
        try:
            return _mask_text(ip)
        except Exception:
            return "***"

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

    def _send_file(self, path, ctype, request_id="", start_ns=None, endpoint=""):
        try:
            b = Path(path).read_bytes()
        except FileNotFoundError as e:
            print(f"[CG-API] ERROR static not found: {_mask_text(e)}", flush=True)
            log_error("cg-api", "", "ERROR", f"static not found: {e}", "OPEN", error_code="STATIC_NOT_FOUND", request_id=request_id, exc=e, endpoint=endpoint or str(path), method="GET", client=self._client_label(), start_ns=start_ns)
            return self._send({"error": "not found"}, 404)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _handle_root(self, u, request_id="", start_ns=None):
        return self._send_file(WEB_DIR / "index.html", "text/html; charset=utf-8", request_id=request_id, start_ns=start_ns, endpoint="/")

    def _handle_app_js(self, u, request_id="", start_ns=None):
        return self._send_file(WEB_DIR / "app.js", "application/javascript; charset=utf-8", request_id=request_id, start_ns=start_ns, endpoint="/app.js")

    def _handle_onboarding(self, u, request_id="", start_ns=None):
        return self._send_file(WEB_DIR / "onboarding.html", "text/html; charset=utf-8", request_id=request_id, start_ns=start_ns, endpoint="/onboarding")

    def _handle_download(self, u, name, request_id="", start_ns=None):
        if name == "dev.sh":
            src = ROOT / "scripts" / "dev.sh"
        elif name == "Dockerfile":
            src = ROOT / "Dockerfile"
        else:
            log_error("cg-api", "", "ERROR", f"download unknown template: {name}", "OPEN", error_code="DOWNLOAD_NOT_FOUND", request_id=request_id, endpoint=f"/download/{name}", method="GET", client=self._client_label(), start_ns=start_ns)
            return self._send({"error": "not found"}, 404)
        try:
            b = src.read_bytes()
        except Exception as e:
            log_error("cg-api", "", "ERROR", f"template not found: {e}", "OPEN", error_code="TEMPLATE_NOT_FOUND", request_id=request_id, exc=e, endpoint=f"/download/{name}", method="GET", client=self._client_label(), start_ns=start_ns)
            return self._send({"error": f"template not found: {_mask_text(e)}"}, 404)
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Disposition", f"attachment; filename=\"{name}\"")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)
        return None

    def _handle_balloon(self, u):
        if BALLOON is None:
            return self._send({"error": "balloon not ready", "limits": BALLOON_LIMITS}, 500)
        st = BALLOON.status()
        st["limits"] = BALLOON_LIMITS
        return self._send(st)

    def _handle_fairshare(self, u):
        if FAIRSHARE is None:
            return self._send({"error": "fairshare not ready"}, 500)
        try:
            if BALLOON is not None:
                FAIRSHARE.set_total_workers(BALLOON.current_workers())
        except Exception:
            pass
        return self._send(FAIRSHARE.status())

    def _handle_metrics(self, u):
        if _metrics is None:
            return self._send({"error": "metrics not ready"}, 500)
        return self._send(_metrics.status())

    def _handle_auth_status(self, u):
        try:
            enabled = bool(_auth_enabled())
        except Exception:
            enabled = False
        return self._send({"auth_enabled": enabled})

    def _handle_health(self, u):
        return self._send(health_payload())

    def _handle_config(self, u, request_id="", start_ns=None):
        if not _check_token(self):
            log_error("cg-api", "", "ERROR", "unauthorized, missing or invalid X-CG-Token", "OPEN", error_code="UNAUTHORIZED", request_id=request_id, endpoint="/api/config", method="GET", client=self._client_label(), start_ns=start_ns)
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
        _t0 = time.time()
        _start_ns = time.time_ns()
        _req = new_request_id()
        _reload_config_if_changed()
        try:
            if BALLOON is not None:
                BALLOON.update(max(0, _threading.active_count() - 2))  # -2: main + current, rest is queue
        except Exception:
            pass
        u = urlparse(self.path)
        try:
            if u.path in ("/", "/index.html"):
                return self._handle_root(u, request_id=_req, start_ns=_start_ns)
            if u.path == "/app.js":
                return self._handle_app_js(u, request_id=_req, start_ns=_start_ns)
            if u.path == "/onboarding":
                return self._handle_onboarding(u, request_id=_req, start_ns=_start_ns)
            if u.path == "/download/dev.sh":
                return self._handle_download(u, "dev.sh", request_id=_req, start_ns=_start_ns)
            if u.path == "/download/Dockerfile":
                return self._handle_download(u, "Dockerfile", request_id=_req, start_ns=_start_ns)
            if u.path in ("/favicon.ico", "/favicon.svg"):
                return self._send_file(WEB_DIR / "favicon.svg", "image/svg+xml", request_id=_req, start_ns=_start_ns, endpoint=u.path)
            if u.path == "/api/fairshare":
                return self._handle_fairshare(u)
            if u.path == "/api/balloon":
                return self._handle_balloon(u)
            if u.path == "/api/metrics":
                return self._handle_metrics(u)
            if u.path == "/api/auth-status":
                return self._handle_auth_status(u)
            if u.path in ("/api/health", "/health"):
                return self._handle_health(u)
            if u.path == "/api/config":
                return self._handle_config(u, request_id=_req, start_ns=_start_ns)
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
                log_error("cg-api", "", "ERROR", f"404 GET not found: {self.path}", "OPEN", error_code="NOT_FOUND", request_id=_req, endpoint=u.path, method="GET", client=self._client_label(), start_ns=_start_ns)
            return self._send({"error": "not found"}, 404)
        finally:
            try:
                if _metrics is not None:
                    _metrics.record((time.time() - _t0) * 1000.0, u.path)
            except Exception:
                pass
            log_debug("cg-api", "", f"GET end {u.path}", endpoint=u.path, method="GET", client=self._client_label(), request_id=_req, start_ns=_start_ns)

    def do_POST(self):
        _t0 = time.time()
        _start_ns = time.time_ns()
        _req = new_request_id()
        _reload_config_if_changed()
        try:
            if BALLOON is not None:
                BALLOON.update(max(0, _threading.active_count() - 2))  # -2: main + current, rest is queue
        except Exception:
            pass
        u = urlparse(self.path)
        try:
            if u.path.startswith("/api/errors/") and u.path.endswith("/resolve"):
                eid = u.path.split("/")[3]
                ok = mark_resolved(eid)
                if not ok:
                    log_error("cg-api", "", "ERROR", f"resolve not found: {eid}", "OPEN", error_code="NOT_FOUND", request_id=_req, endpoint=u.path, method="POST", client=self._client_label(), start_ns=_start_ns)
                    return self._send({"error": "not found"}, 404)
                return self._send({"ok": True, "id": int(eid), "status": "RESOLVED"})
            if self.path in ("/api/scan", "/api/repair", "/api/fetch"):
                if not _check_token(self):
                    log_error("cg-api", "", "ERROR", "unauthorized, missing or invalid X-CG-Token", "OPEN", error_code="UNAUTHORIZED", request_id=_req, endpoint=u.path, method="POST", client=self._client_label(), start_ns=_start_ns)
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
                    log_error("cg-api", "", "ERROR", "custodian / pool-verify not found", "OPEN", error_code="CUSTODIAN_MISSING", request_id=_req, endpoint=u.path, method="POST", client=self._client_label(), start_ns=_start_ns)
                    return self._send({"error": "custodian / pool-verify not found", "error_code": "CUSTODIAN_MISSING"}, 500)
                out = subprocess.run(cmd, capture_output=True, text=True)
                return self._send({"stdout": out.stdout, "stderr": out.stderr, "returncode": out.returncode})
            if self.path == "/api/fetch":
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    body = self.rfile.read(length) if length else b"[]"
                    specs = json.loads(body.decode() or "[]")
                except Exception as e:
                    log_error("cg-api", "", "ERROR", f"bad json: {e}", "OPEN", error_code="BAD_JSON", request_id=_req, exc=e, endpoint=u.path, method="POST", client=self._client_label(), start_ns=_start_ns)
                    return self._send({"error": f"bad json: {e}", "error_code": "BAD_JSON"}, 400)
                ok, code, msg, _parsed = validate_specs(specs)
                if not ok:
                    log_error("cg-api", "", "ERROR", f"{code}: {msg} | specs={str(specs)[:300]}", "OPEN", error_code=code, request_id=_req, endpoint=u.path, method="POST", client=self._client_label(), start_ns=_start_ns)
                    return self._send({"error": msg, "error_code": code}, 400)
                payload, http_code = start_fetch_job(specs)
                return self._send(payload, http_code)
            log_error("cg-api", "", "ERROR", f"404 POST not found: {self.path}", "OPEN", error_code="NOT_FOUND", request_id=_req, endpoint=u.path, method="POST", client=self._client_label(), start_ns=_start_ns)
            return self._send({"error": "not found"}, 404)
        finally:
            try:
                if _metrics is not None:
                    _metrics.record((time.time() - _t0) * 1000.0, u.path)
            except Exception:
                pass
            log_debug("cg-api", "", f"POST end {u.path}", endpoint=u.path, method="POST", client=self._client_label(), request_id=_req, start_ns=_start_ns)

    def log_message(self, *a):
        pass

if __name__ == "__main__":
    print("DO NOT run this file directly. Run web/api.py only.", flush=True)
    raise SystemExit(2)
