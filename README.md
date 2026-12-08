# Central Guardian (CG) v3.1.0

## Ringkasan Eksekutif (Bahasa Melayu)

Central Guardian ialah "waiting breaker" untuk developer. Dulu tunggu 3000s tanpa CG, sekarang 3s dengan CG sebab fail sudah ada dalam pool.

Prinsip CG: 1 pool, 1 guardian, pool 1 folder flat, nama fail asal + checksum. DB cuma indeks ringan, boleh bina semula dari pool.

v3.1.0 ialah versi HA yang sudah dibuktikan dengan ujian brutal Siri 4: 4,500,000 request, 4,500,000 berjaya, 0 gagal, 0 timeout.

Janitor tidak lagi padam error ikut masa semata-mata. Error yang belum dibaca / belum selesai dikekalkan, walau berapa lama pun. Hanya yang sudah dibaca dan selesai saja dipadam. Had umur 90 hari untuk error yang sudah selesai kini duduk dalam config, bukan hardcode dalam kod.

v3.1.0 betulkan dev.sh jadi 2-in-1 (folder central-guardian guna central-guardian:8440, folder lain guna c-service:8000), betulkan tapis wheel ikut arch/libc, pindah balloon/fairshare ke core/, betulkan bug kecut balloon, tambah tolerant grow supaya 1 sample low tak reset timer 2s. Bukti: 4 test 10k health semua 10000 success 0 fail, live balloon 1->2->3 masa load, 3->2->1 lepas kosong.

---

## What is Central Guardian?

Central Guardian is a local-first cache for builds.

- **Local first as PRIMARY, internet as SECONDARY.**
- **Catch-and-release:** builds borrow files via bind mount, never copy.
- **1 pool, 1 guardian, 1 port 8440.** Pool is 1 flat folder, filename carries its own checksum.
- **DB is light index only.** It stores name, size, mtime, status. Pool is source of truth, DB is rebuildable from pool.

## Principle - HA

CG is HA - Highly Available, Always Available. No timeout. Serve all until finish. Queue is FIFO, never drop. Slow is OK, timeout is NOT OK, fail / rejected is NOT OK.

**Proof - Brutal Siri 4, 2026-12-04:** 4,500,000 / 4,500,000 success, 0 fail, 0 timeout. See `docs/BRUTAL-TEST.md`.

## Quickstart

### 1. Pull

```bash
docker pull xchaix74/central-guardian:3.1.0

Show less
2. Run
Bash
docker run -d --name central-guardian -p 8440:8440 \
  -v ./cg-cache/pool:/pool:rw \
  -v ./central-guardian-db:/app/db \
  xchaix74/central-guardian:3.1.0
3. Check
Bash
curl http://127.0.0.1:8440/api/health
Must say connection ok, version 3.1.0.

Docker Compose
Use dev.sh install for building. Use DC for running. Do NOT use docker compose up -d to rebuild after Dockerfile change. Use it only to restart an existing container.

Option A - CG alone
Create a folder, put this as docker-compose.yml, then run docker compose up -d.

YAML
services:
  central-guardian:
    image: xchaix74/central-guardian:3.1.0
    container_name: central-guardian
    restart: unless-stopped
    ports:
      - 8440:8440
    volumes:
      - ./cg-cache/pool:/pool:rw
      - ./central-guardian-db:/app/db
    environment:
      - PORT=8440
      - HOST=0.0.0.0
      - PYTHONUNBUFFERED=1
    healthcheck:
      test: ["CMD", "python3", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8440/api/health', timeout=5)"]
      interval: 30s
      timeout: 5s
      retries: 3
      start_period: 10s

Show less
Option B - CG inside a central DC
Copy only the central-guardian: service below into your existing docker-compose.yml.

YAML
central-guardian:
  image: xchaix74/central-guardian:3.1.0
  container_name: central-guardian
  restart: unless-stopped
  ports:
    - 8440:8440
  volumes:
    - ./cg-cache/pool:/pool:rw
    - ./central-guardian/db:/app/db
  environment:
    - PORT=8440
    - HOST=0.0.0.0
    - PYTHONUNBUFFERED=1
    - CG_API_TOKEN=${CG_API_TOKEN}
  networks:
    - ai-network

Show less
Then run only CG: docker compose up -d central-guardian

DC rules
1 CG = 1 pool, 1 port 8440. Do NOT run 2 CG on the same pool folder.
Pool volume must be :rw. If :ro, health says writable: false and fetch fails.
LAN only. Do NOT open port 8440 to public internet without firewall / token.
CG_API_TOKEN is optional. Keep .env private, never commit.
Who is this for?
Guide 1 - Single developer
1 person, 1 laptop, 1 server. Pull 3.1.0, run 1 container, 1 port only. Build with ./scripts/dev.sh install in your project. dev.sh asks CG first. CG up = use pool. CG down = build from internet (bootstrap).

Guide 2 - Department / University
Many students, 1 shared pool. Read docs/DEPLOYMENT.md first. 1 CG = 1 port 8440 only. No staging port. No per-student quota ever. Students use CG as cache only. They do NOT log into CG server.

Guide 3 - Enterprise
Many teams, uptime matters. HA first, see Principle above. If you need 2 sites, use 2 separate pools, sync by copy, never share 1 pool folder. Checkpoint every 1000 records. Monitor with test/brutal/monitor.py.

Structure
Code
config/cg-config.yaml  # ONE config
tools/                 # cg-fetch.py, cg-custodian.py, cg-pool-*.py
web/                   # web api, 6 files, entrypoint web/api.py only
scripts/dev.sh         # build + install + verify, generic dev.sh
docs/                  # NOTA-CG.md, STRUCTURE.md, all notes
db/central.db          # light index only, inside central-guardian/db/
../cg-cache/pool/      # pool, NOT in repo, lives outside central-guardian/

Show less
Pool lives outside repo: ../cg-cache/pool/. DB lives inside repo: central-guardian/db/central.db.

dev.sh - Standard for all Python Docker projects
Use ./scripts/dev.sh install as standard way.

dev.sh install does all: check Dockerfile, check CG, capture_old_image before build, build, prune old image + builder cache after successful build, selftest, status.

docker compose up -d alone does NOT do all above. Use it only to restart an existing container, not to rebuild after Dockerfile change.

How dev.sh decides
scripts/dev.sh asks CG /api/health first:

CG up = CG_AVAILABLE=1. dev.sh sends the wheel from the pool into the build.
CG down = CG_AVAILABLE=0. dev.sh bypasses, builds from internet (bootstrap).
Dockerfile follows dev.sh. Dockerfile never builds manually, never reads /pool at build time. /pool is a runtime mount only.

Config
One file: config/cg-config.yaml

YAML
pool:
  pool_dir: "../cg-cache/pool"
  piece_target_count: 256
  piece_min_mb: 1
  piece_max_mb: 16
Root cg-config.yaml is old v1.1, do not use.

Errors - v3.1.0 rule
All errors go to central.db table cg_errors. View in web: /api/errors.
When an error is read and resolved, it is DELETED. No RESOLVED history kept.
Janitor: DELETE only read + resolved errors older than errors_delete_days: 90 in config. OPEN / unread / unresolved errors are NEVER deleted, any age.
api_fetch returns 14 columns, same as api_errors.
Version
Version source is Dockerfile only: ARG CG_VERSION=3.1.0. scripts/dev.sh is a generic installer, it reads CG_VERSION from Dockerfile, it stores no version itself. To bump version, change 1 place in Dockerfile.

Old versions 2.0.0, 2.0.1, 2.1.0, 3.0.0 are in CHANGELOG.md. Do NOT use them for new installs. Use 3.1.0.

Status - 2026-12-09
Pool: 1243 files, 73.855 GB, cap 200 GB (36.9%).
DB: db/central.db, light index only, cg_errors 0.
Web: v3.1.0 LAN 0.0.0.0:8440, brutal Siri 4 4,500,000 / 4,500,000, 0 fail, 0 timeout, plus 4x 10k 3.1.0 semua 10000 success 0 fail, balloon live 1->2->3->2->1 PASS.
Questions
No email. Ask in GitHub Issues in this repo. See SECURITY.md for vulnerability reports.

License
GFGF @ 2GF - "I got free, I give free". See LICENSE.
