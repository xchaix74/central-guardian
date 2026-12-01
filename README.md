# Central Guardian (CG) v2.0.1

> **Ringkasan BM:** CG ni "waiting breaker" untuk developer. Tanpa CG, build ambil 3000s sebab download ulang-ulang. Dengan CG, 3s sebab fail dah ada dalam pool. 1 pool, 1 penjaga. Pool tu 1 folder rata saja, nama fail bawa checksum sendiri.

> **V2.0.1 - baca dulu sebelum tarik:** V2.0.0 ikat web pada `127.0.0.1` saja (localhost). V2.0.1 buka web ke LAN (`0.0.0.0:8440`) supaya boleh buka dari laptop dev. Siapa nak kekal localhost, kekal pada `2.0.0`. Siapa nak LAN, tarik `2.0.1` atau `latest`.

Central Guardian is a local-first cache / guardian for builds. Local first as PRIMARY, internet as SECONDARY. Catch-and-release: builds borrow files via bind mount, never copy.

## Which version should I pull?

| Version | Web bind | Guna bila |
| :--- | :--- | :--- |
| `2.0.0` | `127.0.0.1:8440` - localhost saja | Nak selamat, guna sorang-sorang dalam server saja. Kena guna SSH tunnel `ssh -L 8440:127.0.0.1:8440 chai@node1` untuk buka dari laptop. |
| `2.0.1` | `0.0.0.0:8440` - LAN | Kerja dari laptop dev dalam LAN yang sama. Boleh buka direct `http://192.168.100.20:8440/` tanpa SSH tunnel. |
| `latest` | Sama macam `2.0.1` sekarang | Nak versi terbaru saja. |

Amaran: bila dah buka ke LAN, sesiapa dalam network yang sama boleh buka page CG. Jangan buka ke internet awam tanpa firewall / token.

## For Department / University Admin - Read This First

If you install CG for a department / university, read docs/DEPLOYMENT.md first. It covers UFW, LAN only, pool, backup, student use, troubleshooting. Do NOT open port 8440 to public internet without firewall.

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

## Design v2.0.1 - What changed

- **LAN:** web bind changed from `127.0.0.1:8440` to `8440:8440` (`0.0.0.0:8440`). Web boleh buka dari laptop dev dalam LAN, bukan localhost saja.
- **Favicon:** tambah `favicon.ico`. `404 /favicon.ico` tidak lagi dilog sebagai `ERROR` dalam `cg_errors`.
- **Errors lama:** error yang dah selesai boleh ditanda selesai, bukan kekal `OPEN` selamanya. Health semasa ialah sumber kebenaran, bukan senarai error lama.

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

dev.sh - Standard for all Python Docker projects
Nasihat rasmi: untuk semua projek Python + Docker, guna ./scripts/dev.sh install sebagai cara standard.

dev.sh install buat semua: semak Dockerfile, semak CG, capture_old_image sebelum build, build, prune old image + builder cache lepas build berjaya, selftest, status.
docker compose up -d saja boleh jalan lepas Dockerfile dikemaskini dengan template baru CG, tapi dia tak buat semua benda atas tu. Dia tak capture old image, tak prune, tak selftest.
Guna docker compose up -d hanya untuk start semula container yang dah sedia ada, bukan untuk rebuild lepas ubah Dockerfile.
cg-rewrite-ai.py - Needs Ollama local
tools/cg-rewrite-ai.py ialah AI-only intermediary, tanpa regex rewrite. Dia tulis semula Dockerfile / dev.sh ikut template CG.

Prerequisite: Ollama local di http://127.0.0.1:11434.
Model default yang ditest: qwen2.5-coder:14b utama, qwen2.5-coder:7b fallback, deepseek-coder-v2:16b ketiga.
Ada Ollama: --scan, --write, --remake semua jalan auto.
Tak ada Ollama: --scan saja masih boleh jalan, sebab scan tak perlu LLM. --write / --remake tak boleh auto, sebab tiada LLM nak tulis semula.
Ada LLM lain: boleh, tapi bukan terus jalan. Kena tukar endpoint / model dalam tools/cg-rewrite-ai.py atau config dia, tunjuk ke LLM lain tu. Default kita ialah Ollama sebab tu yang kita test.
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

Status - 2026-12-01
Pool: 510 files, 70.315 GB, audit OK 510, bad checksum 0.
DB: db/central.db, light index only, rebuilt from pool.
Web: v2.0.1 buka ke LAN 0.0.0.0:8440, v2.0.0 kekal localhost 127.0.0.1:8440.
Dockerfile + scripts/dev.sh + central docker-compose.yml all use db/ and ../cg-cache/pool.

Questions
No email. Ask in GitHub Issues in this repo. See SECURITY.md for vulnerability reports.

License
GFGF @ 2GF - "I got free, I give free". See LICENSE.


## Limitation - v2.0.1
- 1 worker only. Single HTTPServer, NOT ThreadingHTTPServer. 1 request at a time. See docs/BRUTAL-TEST.md for 1, 10, 100 user results. Fix planned in v3.0.0.


## Principle - CG is HA
- CG is HA - Highly Available, Always Available. No timeout. Serve all until finish.
