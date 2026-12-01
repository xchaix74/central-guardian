# Central Guardian (CG) v2.1.0

> Version source is Dockerfile only: ARG CG_VERSION=2.1.0. scripts/dev.sh is a generic installer, it reads CG_VERSION from Dockerfile, it stores no version itself. To bump version, change 1 place in Dockerfile.
> Central Guardian is a "waiting breaker" for developers. Without CG, a build takes 3000s waiting for repeated downloads. With CG, 3s because files are already in the pool. 1 pool, 1 guardian. Pool is 1 flat folder, filename carries its own checksum.

Central Guardian is a local-first cache / guardian for builds. Local first as PRIMARY, internet as SECONDARY. Catch-and-release: builds borrow files via bind mount, never copy.

## Which version should I pull?

| Version | Web bind | Use when |
| :--- | :--- | :--- |
| `2.0.0` | `127.0.0.1:8440` - localhost only | Safest, single user on server only. Use SSH tunnel `ssh -L 8440:127.0.0.1:8440 chai@node1` to open from laptop. |
| `2.0.1` | `0.0.0.0:8440` - LAN | Work from dev laptop in same LAN. Open direct `http://192.168.100.20:8440/` without SSH tunnel. |
| `2.1.0` | `0.0.0.0:8440` - LAN | Same as 2.0.1, plus HA queue, 1000/1000 brutal pass, errors CRUD, checkpoint, monitor. Recommended for all. |
| `latest` | Same as `2.1.0` now | Want newest only. |

Warning: once opened to LAN, anyone in same network can open CG page. Do NOT open port 8440 to public internet without firewall / token.

## Guide 1 - Single developer

You are 1 person, 1 laptop, 1 server.

1. Pull `central-guardian:2.1.0` or `xchaix74/central-guardian:2.1.0`.
2. Run 1 container, 1 port only: `8440`.
3. Keep pool outside repo: `../cg-cache/pool/`. DB inside repo: `db/central.db`.
4. Build with `./scripts/dev.sh install` in your project. dev.sh asks CG first. CG up = use pool. CG down = build from internet (bootstrap).
5. Check health: `curl http://127.0.0.1:8440/api/health` must say `connection ok`, `version 2.1.0`.
6. Do NOT run sub files directly. Run `web/api.py` only. Dockerfile CMD is `python3 web/api.py` only.

## Guide 2 - Department / University

You run CG for a department, lab, or university. Many students, 1 shared pool.

1. Read `docs/DEPLOYMENT.md` first. It covers UFW, LAN only, pool, backup, student use, troubleshooting.
2. 1 CG = 1 port `8440` only. No staging port. No per-student quota ever.
3. Firewall: LAN only. Do NOT open port 8440 to public internet without firewall.
4. Pool: 1 flat folder, cap 200 GB default. Custodian verifies all, patches damage <=20%, deletes >20%, evicts LRU over cap.
5. Backup: backup `db/central.db` before any schema change. Pool is source of truth, DB is light index only, rebuildable from pool filenames.
6. Students use CG as cache only. They do NOT log into CG server. They build via `dev.sh` in their project, which fetches from CG.
7. Errors: all errors go to `central.db` table `cg_errors`. View in web: `/api/errors`, filter by tool / error_code / status / date, mark RESOLVED, download selected to text.

## Guide 3 - Enterprise

You run CG for a company, many teams, many projects, uptime matters.

1. HA first: CG is HA - Highly Available, Always Available. No timeout. Serve all until finish. Queue is FIFO, never drop. Slow is OK, timeout is NOT OK, fail / rejected is NOT OK.
2. v2.1.0 HA proof: brutal test 1000 concurrent, 1000 success, 0 fail, 0 timeout, 0 retry. v2.0.1 was 613 / 387 / 0. See `docs/BRUTAL-TEST.md`.
3. 1 pool, 1 guardian, 1 port `8440`. Do NOT run 2 CG on same pool. If you need 2 sites, use 2 separate pools, sync by copy, never share 1 pool folder.
4. Checkpoint: every 1000 records, CG writes `cg_checkpoints` to DB. If killed mid 10k / 100k, last checkpoint shows done count. Resume from there, do not start from 0.
5. Monitor: run `test/brutal/monitor.py --out monitor.csv --duration 120` during load test. It saves 1 row per second: time, time_ns INTEGER, cpu_pct, mem_mb, mem_pct, sockets. Charts / gauges are v3.0.0, v2.1.0 saves CSV only.
6. Audit: `cg-custodian.py --dry-run` then `--apply`. `cg-pool-verify.py` checks checksums. DB stores name, size, mtime, status only. No SHA in DB.
7. Token: `/api/config`, `/api/scan`, `/api/repair`, `/api/fetch` require `X-CG-Token`. Keep `.cg-token` file private, never commit.

## Why


34 lines hidden
config/cg-config.yaml # ONE config
tools/ # cg-fetch.py, cg-custodian.py, cg-pool-*.py, cg_pool_name.py
web/ # web api, 6 files, entrypoint web/api.py only
scripts/dev.sh # build + install + verify, generic dev.sh
docs/ # NOTA-CG.md, STRUCTURE.md, all notes
db/central.db # light index only, inside central-guardian/db/
../cg-cache/pool/ # pool, NOT in repo, lives outside central-guardian/

Code

Pool lives outside repo: `../cg-cache/pool/`. DB lives inside repo: `central-guardian/db/central.db`.

## Quickstart

```bash
# 1. Config - one file only
cat config/cg-config.yaml

# 2. Build + install + verify via dev.sh - DO NOT docker build manually for other projects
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
CG down = CG_AVAILABLE=0. dev.sh bypasses, builds from internet (bootstrap). First build is always bootstrap if CG is not running yet.
Dockerfile follows dev.sh. Dockerfile never builds manually, never reads /pool at build time. /pool is a runtime mount only.

dev.sh - Standard for all Python Docker projects
Official advice: for all Python + Docker projects, use ./scripts/dev.sh install as standard way.

dev.sh install does all: check Dockerfile, check CG, capture_old_image before build, build, prune old image + builder cache after successful build, selftest, status.
docker compose up -d alone can run after Dockerfile is updated with new CG template, but it does not do all above. It does not capture old image, does not prune, does not selftest.
Use docker compose up -d only to restart an existing container, not to rebuild after Dockerfile change.

cg-rewrite-ai.py - Needs Ollama local
tools/cg-rewrite-ai.py is AI-only intermediary, without regex rewrite. It rewrites Dockerfile / dev.sh per CG template.

Prerequisite: Ollama local at http://127.0.0.1:11434.
Default models tested: qwen2.5-coder:14b primary, qwen2.5-coder:7b fallback, deepseek-coder-v2:16b third.
With Ollama: --scan, --write, --remake all run auto.
Without Ollama: --scan only can run, because scan needs no LLM. --write / --remake cannot run auto, because no LLM to rewrite.
With other LLM: possible, but not direct. Change endpoint / model in tools/cg-rewrite-ai.py or its config, point to that LLM. Default is Ollama because that is what we tested.

Config
One file: config/cg-config.yaml

YAML
pool:
  pool_dir: "../cg-cache/pool"
  piece_target_count: 256
  piece_min_mb: 1
  piece_max_mb: 16

12 lines hidden
Root cg-config.yaml is old v1.1, do not use.

Status - 2026-12-01
Pool: 510 files, 70.315 GB, audit OK 510, bad checksum 0.
DB: db/central.db, light index only, rebuilt from pool.
Web: v2.1.0 LAN 0.0.0.0:8440, brutal 1000/1000, 0 fail, 0 timeout.
Dockerfile + scripts/dev.sh + central docker-compose.yml all use db/ and ../cg-cache/pool/.

Questions
No email. Ask in GitHub Issues in this repo. See SECURITY.md for vulnerability reports.

License
GFGF @ 2GF - "I got free, I give free". See LICENSE.

Principle - CG is HA
CG is HA - Highly Available, Always Available. No timeout. Serve all until finish.
