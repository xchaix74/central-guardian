# CG - STRUCTURE - v2.0.1

Project: central-guardian
Principle: 1 pool, 1 guardian. Local first PRIMARY, internet SECONDARY.
Build standard: ./scripts/dev.sh install for all Python + Docker projects.
Code in English, chat in BM.

## Rules
1. Backup before change any file. Never overwrite directly.
2. All CG tools live in tools/, NOT in root.
3. One live config: config/cg-config.yaml
4. Do not use head / tail / sed for inspection or editing. Use cat / grep.
5. No absolute paths in code / scripts. Use ROOT-relative paths.
6. Errors go to DB cg_errors table, NOT to screen only. No errors on screen.

## Real structure - v2.0.1 clean release - 65 files
- scripts/dev.sh = standard install. Does capture_old_image, build, prune, selftest, status.
- docker-compose.yml = defines pool mount, web port 8440, container central-guardian
- Dockerfile = build image. Pool mount must be rw, NOT ro. CG must fetch, evict, verify.
- config/cg-config.yaml = live config. Pool path, cap max_total_gb 200, damage threshold 20%.
- code/ = engine
    - central-guardian.py, cg-transfer.py, cg_root.py
    - web/api.py, web/app.js, web/index.html, web/favicon.svg
- tools/ = all CG tools, including:
    - cg-fetch.py, cg-check.py, cg-log.py, cg-prebuild-gate.py
    - cg-backup.py, cg-build-wheel.py, cg-health.py
    - cg-housekeeping.py, cg-janitor.py, cg-lookup.py
    - cg-rewrite.py, cg-rewrite-ai.py
    - cg-pool-scan.py, cg-pool-verify.py, cg-pool-stats.py
    - cg-custodian.py, cg-db-rebuild.py, cg-schema.sql
- docs/ = public product docs only
    - README.md, CHANGELOG.md, WHAT-IS-CG.md, WHAT-IS-CG-BM.md
    - STRUCTURE.md, DB-SCHEMA.md, SECURITY.md, LICENSE
    - Personal notes, HANDOVER, NOTA-*, CG-*, STD-*, PLAN-*, RFC-* are NEVER uploaded.
- manifests/ = STD-01 to STD-21 yaml
- prompts/ = prompts for cg-rewrite-ai.py
- templates/ = templates for dev.sh and Dockerfile for other projects

## What is NOT in GitHub
- db/central.db = live DB. Never upload. Rebuildable from pool via tools/cg-db-rebuild.py
- pool/ = live pool. Never upload. Lives outside repo.
- backups/, backup/, logs/, test/, *.bak, *.db, .env, .git-credentials, ~/.git-credentials
- .docker/config.json - Docker credential. Never upload.

## Pool - v2.0.1
- Pool dir: ../cg-cache/pool/ - 1 flat folder, outside repo
- Pool mount in docker-compose.yml and dev.sh: rw, NOT ro
- Pool format: <original>.sha1.<hash>
- Pieces: files >=10MB only, target 256 pieces, min 1MB, max 16MB, power of 2, SHA256
- Damage threshold: 20% in config/cg-config.yaml
- Custodian workflow: SCAN -> VERIFY -> PATCH / DELETE -> EVICT -> REPORT
- Custodian: check full SHA1 first, if fail then check pieces. Damage <=20% write .damaged, >20% delete.

## DB - v2.0.1
- Live DB: db/central.db - light index only, rebuildable from pool
- Old paths that are WRONG now, do NOT use:
    - data/central.db - OLD, no longer used
    - logs/cg-errors.jsonl - OLD, no longer used
- Errors live in central.db table cg_errors. See docs/DB-SCHEMA.md and tools/cg-schema.sql
- DB is source for: files, downloads, cg_errors, cg_queue, fetch_jobs, scans, cg_fixes
- Rebuild DB: python3 tools/cg-db-rebuild.py - scans pool, rebuilds central.db from filenames + SHA

## Web - v2.0.1
- v2.0.0: web binds to 127.0.0.1:8440 only. Localhost only.
- v2.0.1: web binds to 0.0.0.0:8440. Open direct from LAN, e.g. http://192.168.100.20:8440/
- Warning: once open to LAN, anyone in same network can open CG page. Do not expose to public internet without firewall / token.
- Favicon: web/favicon.svg served as /favicon.ico and /favicon.svg. 404 favicon is NOT logged as ERROR.

## cg-rewrite-ai.py - v2.0.1
- AI-only, no regex rewrite. Lives in tools/cg-rewrite-ai.py
- Needs Ollama local at http://127.0.0.1:11434
- Tested models: qwen2.5-coder:14b primary, qwen2.5-coder:7b fallback, deepseek-coder-v2:16b third
- With Ollama: --scan, --write, --remake all work. Without Ollama: --scan only.
- With another LLM: change endpoint / model in the tool.

## Status - v2.0.1 complete
- GitHub main: v2.0.1 complete - LAN, favicon, Ollama + dev.sh notes, STRUCTURE rewrite, DB schema file, branch renamed to main
- DockerHub: xchaix74/central-guardian:2.0.1 and latest - same image as GitHub v2.0.1
