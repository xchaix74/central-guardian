# CG - DB SCHEMA - v2.0.1

Live DB: db/central.db
Schema source: tools/cg-schema.sql
Rebuild: python3 tools/cg-db-rebuild.py - scans pool, rebuilds central.db from filenames + SHA

## Principle
DB is light index only. Pool is truth. DB is rebuildable from pool.
Never upload db/central.db. Never upload *.db.

## Old paths - DO NOT USE
- data/central.db - OLD, no longer used
- logs/cg-errors.jsonl - OLD, no longer used

## Tables
- files(path, sha256, size, mtime, folder, status, owner, shared, last_used, age_days, updated_at, filename, package_name, version) - 1 row per file in pool. Primary key path.
- downloads(path, from_url, time, status, job_id, package_name, version, spec, error_code, error_msg) - history of fetches.
- cg_errors(time, tool, std, level, message, status) - all errors go here. status = open / resolved. Old fixed errors can be marked resolved, NOT deleted.
- cg_queue(id, spec, status, created_at, updated_at) - queue of fetch jobs.
- fetch_jobs(id, spec, status, created_at, updated_at) - fetch job records.
- scans(id, started_at, ended_at, total, ok, fail, status) - pool scan records.
- cg_fixes(id, file, fix, status, created_at) - fixes applied by custodian / rewrite.

## Indexes
- idx_files_filename on files(filename)
- idx_files_package on files(package_name, version)
- idx_cg_errors_time on cg_errors(time)
- idx_downloads_time on downloads(time)

## How to create a fresh DB
```bash
sqlite3 db/central.db < tools/cg-schema.sql
python3 tools/cg-db-rebuild.py
```
