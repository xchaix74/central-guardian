-- CG - DB SCHEMA - v300 fix, updated 03/12/2026 to match live DB
-- Live DB: db/central.db - light index only, rebuildable from pool
-- Rebuild: python3 tools/cg-db-rebuild.py
-- Old paths DO NOT USE: data/central.db, logs/cg-errors.jsonl
-- Errors live in cg_errors table, NOT in a jsonl file.
-- This file is the single source of truth for DB schema.
-- It matches the live DB as of v2.1.0 plus the missing downloads table for v300.
-- Safe to run: all statements are CREATE TABLE IF NOT EXISTS / CREATE INDEX IF NOT EXISTS.
-- Running it never deletes an existing table.

CREATE TABLE IF NOT EXISTS cg_files (
  name TEXT PRIMARY KEY,
  original TEXT,
  size INTEGER,
  mtime REAL,
  checksum_type TEXT,
  checksum TEXT,
  source_url TEXT,
  piece_size_mb INTEGER,
  piece_count INTEGER,
  double_suffix INTEGER,
  status TEXT,
  last_used INTEGER,
  age_days INTEGER,
  folder TEXT,
  path TEXT
);

CREATE TABLE IF NOT EXISTS downloads (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id TEXT DEFAULT '',
  package_name TEXT DEFAULT '',
  version TEXT DEFAULT '',
  spec TEXT DEFAULT '',
  status TEXT DEFAULT '',
  error_code TEXT DEFAULT '',
  error_msg TEXT DEFAULT '',
  time REAL DEFAULT 0,
  path TEXT DEFAULT '',
  from_url TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS cg_errors (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  time REAL DEFAULT 0,
  tool TEXT DEFAULT '',
  std TEXT DEFAULT '',
  level TEXT DEFAULT '',
  message TEXT DEFAULT '',
  status TEXT DEFAULT '',
  error_code TEXT DEFAULT '',
  request_id TEXT DEFAULT '',
  stack TEXT DEFAULT '',
  time_ns INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS cg_queue (
  job_id TEXT PRIMARY KEY,
  specs TEXT NOT NULL,
  status TEXT NOT NULL,
  created_at REAL,
  started_at REAL,
  finished_at REAL,
  owner TEXT,
  waiters INTEGER DEFAULT 1,
  result TEXT
);

CREATE TABLE IF NOT EXISTS cg_checkpoints (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id TEXT DEFAULT '',
  done INTEGER DEFAULT 0,
  total INTEGER DEFAULT 0,
  time REAL DEFAULT 0,
  time_ns INTEGER DEFAULT 0,
  status TEXT DEFAULT ''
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

CREATE INDEX IF NOT EXISTS idx_cg_files_status ON cg_files(status);
CREATE INDEX IF NOT EXISTS idx_cg_files_folder ON cg_files(folder);
CREATE INDEX IF NOT EXISTS idx_downloads_time ON downloads(time);
CREATE INDEX IF NOT EXISTS idx_downloads_job ON downloads(job_id);
CREATE INDEX IF NOT EXISTS idx_cg_errors_time ON cg_errors(time);
CREATE INDEX IF NOT EXISTS idx_cg_errors_status ON cg_errors(status);
CREATE INDEX IF NOT EXISTS idx_cg_queue_status ON cg_queue(status);
CREATE INDEX IF NOT EXISTS idx_cg_queue_created ON cg_queue(created_at);
CREATE INDEX IF NOT EXISTS idx_cg_checkpoints_job ON cg_checkpoints(job_id);
