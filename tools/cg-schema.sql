-- CG - DB SCHEMA - v2.0.1
-- Live DB: db/central.db - light index only, rebuildable from pool
-- Rebuild: python3 tools/cg-db-rebuild.py
-- Old paths DO NOT USE: data/central.db, logs/cg-errors.jsonl
-- Errors live in cg_errors table, NOT in a jsonl file.

CREATE TABLE IF NOT EXISTS files (
  path TEXT PRIMARY KEY,
  sha256 TEXT,
  size INTEGER,
  mtime INTEGER,
  folder TEXT,
  status TEXT,
  owner TEXT,
  shared INTEGER,
  last_used INTEGER,
  age_days INTEGER,
  updated_at INTEGER,
  filename TEXT,
  package_name TEXT,
  version TEXT
);

CREATE TABLE IF NOT EXISTS downloads (
  path TEXT,
  from_url TEXT,
  time INTEGER,
  status TEXT,
  job_id TEXT,
  package_name TEXT,
  version TEXT,
  spec TEXT,
  error_code TEXT,
  error_msg TEXT
);

CREATE TABLE IF NOT EXISTS cg_errors (
  time INTEGER,
  tool TEXT,
  std TEXT,
  level TEXT,
  message TEXT,
  status TEXT
);

CREATE TABLE IF NOT EXISTS cg_queue (
  id INTEGER PRIMARY KEY,
  spec TEXT,
  status TEXT,
  created_at INTEGER,
  updated_at INTEGER
);

CREATE TABLE IF NOT EXISTS fetch_jobs (
  id INTEGER PRIMARY KEY,
  spec TEXT,
  status TEXT,
  created_at INTEGER,
  updated_at INTEGER
);

CREATE TABLE IF NOT EXISTS scans (
  id INTEGER PRIMARY KEY,
  started_at INTEGER,
  ended_at INTEGER,
  total INTEGER,
  ok INTEGER,
  fail INTEGER,
  status TEXT
);

CREATE TABLE IF NOT EXISTS cg_fixes (
  id INTEGER PRIMARY KEY,
  file TEXT,
  fix TEXT,
  status TEXT,
  created_at INTEGER
);

CREATE INDEX IF NOT EXISTS idx_files_filename ON files(filename);
CREATE INDEX IF NOT EXISTS idx_files_package ON files(package_name, version);
CREATE INDEX IF NOT EXISTS idx_cg_errors_time ON cg_errors(time);
CREATE INDEX IF NOT EXISTS idx_downloads_time ON downloads(time);
