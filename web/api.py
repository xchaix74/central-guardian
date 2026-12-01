#!/usr/bin/env python3
"""
Central Guardian - Web API (CG 2.0.1)

Language: English only (code, comments, logs, API messages).
Chat with the owner is Malay, code is English - for 【entity-GitHub¦canonical_name=GitHub】 / DockerHub.

Endpoints:
  GET  /                  -> web panel
  GET  /app.js            -> web panel JS
  GET  /api/health        -> DB + pool dir + cap + total (pool is source of truth)
  GET  /api/config        -> CG config for clients, ROOT + pool, version 2.0.1
  GET  /api/stats         -> pool counts + DB folders
  GET  /api/search?q=     -> search pool filenames first, then DB
  GET  /api/lookup?q=     -> lookup_one from cg-lookup V2, includes suggestions
  GET  /api/fetch-status?job_id= -> QUEUED / DOWNLOADING / READY / FAILED + ETA
  POST /api/scan          -> run custodian dry-run / pool verify
  POST /api/repair        -> run custodian repair
  POST /api/fetch         -> body JSON list ["NAME==VERSION", ...] -> job_id

CG 2.0.0 rules:
    - One pool, one guardian. Pool is 1 flat folder, no 8 buckets, no 5 tiers, no 2-digit folders.
    - Pool filename carries sha1, .pieces for >=10MB only. DB is light index only, rebuildable.
    - One config file only: config/cg-config.yaml, auto-reloaded (hot: cap, workers, timeout).
    - DO NOT hardcode host storage mounts in PY. Use ROOT + relative paths. No /central.
    - No .resolve(), use .absolute(). Preserve symlink path as-is.
    - Validate spec BEFORE queue. Invalid spec -> HTTP 400 INVALID_* , no download.
    - Dedup: same spec already QUEUED/DOWNLOADING -> return same job_id, no second download.
    - Dedup: wheel already in pool -> SKIP download, copy from pool.
    - Fetch delegates to tools/cg-fetch.py so S2 PyPI JSON -> Simple + pool save apply.
    - Every fetch attempt is recorded in downloads table (job_id, package, version, spec, error).
    - Every error is recorded in cg_errors table. No second log file.

Split v2.1.0: thin wrapper only. Logic lives in api_common / api_health / api_search / api_fetch / api_handler.
No logic stripped: all functions moved 1-to-1, backup at backups/api.py.before-split-v2.1.0.bak.
"""
from __future__ import annotations
import os
from http.server import ThreadingHTTPServer
from api_common import CG_CFG
from api_handler import H

if __name__ == "__main__":
    port = int(os.environ.get("PORT", CG_CFG.get("http", {}).get("port", 8440)))
    host = os.environ.get("HOST", CG_CFG.get("http", {}).get("host", "127.0.0.1"))
    print(f"central-guardian web API on {host}:{port}", flush=True)
    ThreadingHTTPServer.request_queue_size = 1024
    ThreadingHTTPServer((host, port), H).serve_forever()
