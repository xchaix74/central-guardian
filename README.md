# Central Guardian (CG) v2.0.0

> **Ringkasan BM:** CG ni "waiting breaker" untuk developer. Tanpa CG, build ambil 3000s sebab download ulang-ulang. Dengan CG, 3s sebab fail dah ada dalam pool. 1 pool, 1 penjaga. Pool tu 1 folder rata saja, nama fail bawa checksum sendiri.

Central Guardian is a local-first cache / guardian for builds. Local first as PRIMARY, internet as SECONDARY. Catch-and-release: builds borrow files via bind mount, never copy.

## Why

- Without CG: a build took **3000s** waiting for downloads.
- With CG: same build took **3s** because files were already in the pool.
- YKIYK: this is for developers who wait, not for everyone.

## Design v2.0.0

- **1 pool, 1 guardian.** Pool is one flat folder, no 8 buckets, no 5 tiers, no 2-digit folders.
- **Filename carries checksum:** `<original>.<type>.<hash>` e.g. `bert-base-uncased__config.json.sha1.25d41355...` Split last 2 dots to get original + type + hash. SHA is not in DB.
- **Sidecar only `.pieces`** for torrent-style resume. Only for files >=10MB. Pieces auto: target 256 pieces, min 1MB, max 16MB, power of 2.
- **Damage:** threshold 20% in YAML. `<=20%` patch pieces via HTTP Range, `>20%` delete and re-download. If external provides `.sha1/.sha256/.md5`, download it and reuse, do not recompute.
- **DB is only a light index** for web, rebuildable from pool filenames + sidecars. DB stores name, size, mtime, status. No SHA column needed.
- **git-cache stays as git.** Do not dump `.py/.hh/.ipynb` source files into pool. Pool is for artifacts only.
- **No quarantine.** Delete bad file and re-download.
- **Errors** go to `central.db` table `cg_errors`, never screen only.

## Layout


Show less
config/cg-config.yaml # ONE config, v2.0.0
tools/ # cg-fetch.py, cg-custodian.py, cg-pool-*.py, cg_pool_name.py
web/ # web api
scripts/dev.sh # build + install + verify, generic dev.sh
docs/ # NOTA-CG.md, STRUCTURE.md, all notes
db/central.db # light index only, inside central-guardian/db/
../cg-cache/pool/ # pool, NOT in repo, lives outside central-guardian/

Code

Pool lives outside the repo: `../cg-cache/pool/`. DB lives inside the repo: `central-guardian/db/central.db`.

## Quickstart

```bash
# 1. Config - one file only
cat config/cg-config.yaml

# 2. Build + install + verify via dev.sh - DO NOT docker build manually
./scripts/dev.sh install
./scripts/dev.sh status

# 3. Fetch a HuggingFace file to pool (dry-run first)
python3 tools/cg-fetch.py --url "https://huggingface.co/bert-base-uncased/resolve/main/config.json" --dry-run
python3 tools/cg-fetch.py --url "https://huggingface.co/bert-base-uncased/resolve/main/config.json"

# 4. Pool stats (pool only)
python3 tools/cg-pool-stats.py

# 5. Custodian - verify all files in one run, patch <=20%, delete >20%, evict LRU over cap
python3 tools/cg-custodian.py --dry-run
python3 tools/cg-custodian.py --apply

Show less
How dev.sh decides
scripts/dev.sh asks CG /api/health first:

CG up = CG_AVAILABLE=1. dev.sh sends the pyyaml wheel from the pool into the build.
CG not up = CG_AVAILABLE=0. dev.sh bypasses, builds from internet (bootstrap). First build is always bootstrap if CG is not running yet.
Dockerfile follows dev.sh. Dockerfile never builds manually, never reads /pool at build time. /pool is a runtime mount only.
Config
One file: config/cg-config.yaml v2.0.0

YAML
pool:
  pool_dir: "../cg-cache/pool"
  piece_target_count: 256
  piece_min_mb: 1
  piece_max_mb: 16
  min_file_size_for_piece_resume_mb: 10
  piece_damage_percent: 20
  max_total_gb: 200
fetch:
  workers: 2
  timeout_per_wheel: 300
  retry: 3
  backoff_seconds: [1, 2, 4]
  use_range: true
storage:
  db_path: "db/central.db"
  cap_gb: 200

Show less
Root cg-config.yaml is old v1.1, do not use.

Status - 2026-11-28
Pool: 510 files, 70.315 GB, audit OK 510, bad checksum 0.
DB: db/central.db, light index only, rebuilt from pool.
Dockerfile + scripts/dev.sh + central docker-compose.yml all use db/ and ../cg-cache/pool.
Questions
No email. Ask in GitHub Issues in this repo. See SECURITY.md for vulnerability reports.

License
GFGF @ 2GF - "I got free, I give free". See LICENSE.
