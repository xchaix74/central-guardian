# CHANGELOG - Central Guardian

Ringkasan eksekutif (BM): CG ialah "waiting breaker" untuk developer. Dulu tunggu 3000s tanpa CG, sekarang 3s dengan CG guna Dockerfile, dev.sh, pip biasa. V2.0.0 kunci 1 pool, 1 guardian, pool flat, nama fail asal + checksum. DB cuma indeks ringan, boleh bina semula dari pool. V2.0.1 buka web ke LAN, tambah nota Ollama + dev.sh, betulkan favicon dan errors lama.


## [3.0.0] - 2026-12-04

Ringkasan eksekutif (BM): v3.0.0 betulkan janitor supaya tidak lagi padam error yang belum dibaca, samakan api_fetch jadi 14 lajur, dan buktikan HA dengan ujian brutal Siri 4 sebanyak 4,500,000 request semuanya berjaya.

### Brutal Siri 4 - 4,500,000 PASS

- 500k simulasi: 500,000 success, 0 fail, 0 timeout, retry 205,331
- 500k brutal: 500,000 success, 0 fail, 0 timeout, retry 324,872
- 500k control: 500,000 success, 0 fail, 0 timeout, retry 1,724,959
- 1M simulasi: 1,000,000 success, 0 fail, 0 timeout, retry 312,288
- 1M brutal: 1,000,000 success, 0 fail, 0 timeout, retry 654,802
- 1M control: 1,000,000 success, 0 fail, 0 timeout, retry 3,591,764
- Total 500k + 1M: 4,500,000 success, 0 fail, 0 timeout. With early 100k Siri 4, total 4,800,000.
- Control mode has highest retry by design: controlled source ports, round-robin within available ports. Retry is not fail. All requests eventually succeed. PASS means all succeed, slow is OK.
- Verified by re-reading raw JSON reports: `report-v300-*-siri4.json`, counts match notes 100%.

### Janitor - RESOLVED only, 90 days in config

- Before: `DELETE FROM cg_errors WHERE time < now - 90 * 86400`. Hardcoded 90, deleted by age only. OPEN unread errors older than 90 days were deleted before owner could read them.
- After: `DELETE FROM cg_errors WHERE status = 'RESOLVED' AND time < now - errors_delete_days * 86400`.
- `errors_delete_days` lives in `config/cg-config.yaml` under new `janitor:` section: `dry_run_first: true, small_delete_days: 30, large_delete_days: 90, errors_delete_days: 90`.
- OPEN rows are never deleted by janitor, any age. Unread / unresolved errors survive until owner reads and resolves them.
- Resolved rows are normally deleted immediately by `mark_resolved` in `api_errors.py`, so janitor prune is a safety net only.
- Verified with temp DB: OPEN 100 days survives, RESOLVED 100 days deleted, RESOLVED 10 days survives.

### api_fetch - 14 columns consistent

- Before: `error_rows()` in `web/api_fetch.py` SELECT 6 columns only.
- After: SELECT 14 columns, same as `api_errors.py`: id, time, tool, std, level, message, status, error_code, request_id, stack, time_ns, endpoint, method, duration_ns.

### Centralized DB + errors 14 columns (v300 base)

- Single DB access via `db_open` / `db_read` in `api_common.py`. No direct `sqlite3.connect` in web files.
- `cg_errors` 14 columns + indexes. `log_debug` standard name, no alias. `api_handler` 1 debug row at end only.
- `tools/cg.py` English output. DB prune 3.0G to 484K with indexes. `cg_debug` table created.
- `brutal-test.py` Errno 99 retry. Control mode: controlled source ports, round-robin within available ports.

### Install - 2026-12-04

- `./scripts/dev.sh install` OK. Selftest OK. Version 3.0.0. Pool 510 files, 70.315 / 200 GB (35.2%). Errors 0, OPEN 0.
- DockerHub: `xchaix74/central-guardian:300` + `latest` from image `db17208e5580`. 【entity-GitHub¦canonical_name=GitHub】 tag `300`.

### Files changed for v3.0.0

- `config/cg-config.yaml` - new `janitor:` section.
- `tools/cg-janitor.py` - RESOLVED-only prune, config age.
- `web/api_fetch.py` - error_rows 14 columns.
- `README.md` - BM executive summary on top, rest English, Findings 2026-12-04.
- `CHANGELOG.md` - this section.
- `web/api_common.py`, `web/api_handler.py`, `web/api_errors.py`, `Dockerfile`, `tools/cg.py`, `tools/cg-db-rebuild.py`, `tools/cg-log.py`, `test/brutal/brutal-test.py` - v300 base fixes.

## [2.0.1] - 2026-12-01

### LAN - Web Boleh Buka Dari Laptop Dev

- V2.0.0: web ikat pada `127.0.0.1:8440` saja. Boleh buka dari dalam node1 saja. Kena guna SSH tunnel `ssh -L 8440:127.0.0.1:8440 chai@node1` baru boleh buka dari laptop.
- V2.0.1: web ikat pada `8440:8440` iaitu `0.0.0.0:8440`. Boleh buka direct dari mana-mana dalam LAN, contoh `http://192.168.100.20:8440/` dari laptop dev. Tiada SSH tunnel diperlukan lagi.
- Siapa nak kekal localhost saja, kekal pada `2.0.0`. Siapa nak LAN, tarik `2.0.1` atau `latest`. Dua-dua ada, pilih sendiri.
- Amaran: bila dah buka ke LAN, sesiapa dalam network yang sama boleh buka page CG. Jangan buka ke internet awam tanpa firewall / token.

### cg-rewrite-ai.py - Perlu Ollama Local

- `tools/cg-rewrite-ai.py` ialah AI-only intermediary, tanpa regex rewrite. Dia tulis semula Dockerfile / dev.sh ikut template CG.
- Prerequisite: Ollama local di `http://127.0.0.1:11434`.
- Model default yang ditest: `qwen2.5-coder:14b` utama, `qwen2.5-coder:7b` fallback, `deepseek-coder-v2:16b` ketiga.
- Ada Ollama: `--scan`, `--write`, `--remake` semua jalan auto.
- Tak ada Ollama: `--scan` saja masih boleh jalan, sebab scan tak perlu LLM. `--write` / `--remake` tak boleh auto, sebab tiada LLM nak tulis semula.
- Ada LLM lain: boleh, tapi bukan terus jalan. Kena tukar endpoint / model dalam `tools/cg-rewrite-ai.py` atau config dia, tunjuk ke LLM lain tu. Default kita ialah Ollama sebab tu yang kita test.

### dev.sh - Cara Standard Untuk Semua Projek Python Docker

- Nasihat rasmi: untuk semua projek Python + Docker, guna `./scripts/dev.sh install` sebagai cara standard.
- `dev.sh install` buat semua: semak Dockerfile, semak CG, `capture_old_image` sebelum build, build, `prune` old image + builder cache lepas build berjaya, `selftest`, `status`.
- `docker compose up -d` saja boleh jalan lepas Dockerfile dikemaskini dengan template baru CG, tapi dia tak buat semua benda atas tu. Dia tak capture old image, tak prune, tak selftest.
- Guna `docker compose up -d` hanya untuk start semula container yang dah sedia ada, bukan untuk rebuild lepas ubah Dockerfile.

### Favicon - Jangan Log Sebagai ERROR

- Sebelum ini: browser minta `/favicon.ico`, CG tiada fail tu, dia log sebagai `ERROR` dalam `cg_errors`. Page Errors penuh dengan benda tak penting.
- V2.0.1: tambah `favicon.ico` kosong, dan `404 /favicon.ico` tidak lagi dilog sebagai `ERROR`.

### Errors Lama - Boleh Tanda Selesai

- Sebelum ini: error pool `Read-only file system` dari 30/11/2026 kekal `OPEN` selamanya, walaupun pool dah dibetulkan ke `:rw` dan Health dah kata `writable: yes`. Orang luar yang buka page Errors akan ingat pool masih read-only.
- V2.0.1: error yang dah selesai boleh ditanda selesai, bukan kekal `OPEN`. Health semasa ialah sumber kebenaran, bukan senarai error lama.

### Fail Yang Berubah Untuk V2.0.1

- `CHANGELOG.md` - bahagian ini.
- `README.md` - nota LAN, Ollama, dev.sh, favicon, errors.
- `docs/WHAT-IS-CG.md` + `docs/WHAT-IS-CG-BM.md` - nota yang sama, dua bahasa.
- `templates/` + `scripts/dev.sh` - komen port LAN.
- DockerHub - Short Description + Full Description dikemaskini, tulis beza `2.0.0` vs `2.0.1`.

## [Unreleased] - 2026-11-28

### 【entity-GitHub¦canonical_name=GitHub】 root files - fixed for 【entity-GitHub¦canonical_name=GitHub】 only

- Root now has `README.md`, `LICENSE`, `SECURITY.md`, `CHANGELOG.md` for 【entity-GitHub¦canonical_name=GitHub】 display. Detailed notes stay in `docs/`.
- `LICENSE` now states GFGF @ 2GF - "I got free, I give free" - as the intent, plus MIT text so 【entity-GitHub¦canonical_name=GitHub】 can detect a standard license.
- `SECURITY.md` now uses 【entity-GitHub¦canonical_name=GitHub】 only: general questions via 【entity-GitHub¦canonical_name=GitHub】 Issues, vulnerabilities via 【entity-GitHub¦canonical_name=GitHub】 private reporting. No email published.
- `README.md` paths fixed to current reality: `web/`, `db/central.db`, `scripts/dev.sh install`, pool `../cg-cache/pool/`.
- Errors now go to one place only: `central.db` table `cg_errors`.

### Dockerfile / dev.sh / docker-compose - fixed 2026-11-28

- Dockerfile: removed hardcoded `CG_POOL=/pool`, pip/HF cache moved to `/tmp`, VOLUME changed to `/app/db`, no `requirements.txt`.
- `scripts/dev.sh`: ROOT-relative pool and docker-compose paths, `/app/db`, no `head` / `tail` / `sed`, `.cg-build-wheels` auto-deleted after build.
- Central `docker-compose.yml`: CG service builds from `./central-guardian`, mounts pool `./cg-cache/pool:/pool:ro` and DB `./central-guardian/db:/app/db`. Other services untouched.

### Pool / DB - 2026-11-28

- Pool audit after fix: OK 510, fix_pieces 0, fix_name 0, bad_checksum 0, hash_only 0.
- Pool: 510 files, 70.315 GB.
- DB: `db/central.db`, light index only, rebuilt from pool.

## [2.0.0] - 2026-11-26

### Waiting Breaker

- Proved: 3000s without CG to 3s with CG using normal Dockerfile, dev.sh, pip.
- Target users: developers, not everyone. YKIYK.
- No more cg200 / CG200 naming. Use CG only. Version / tag holds 2.0.0.

### Pool v2.0.0 - Locked

- 1 pool, 1 guardian. Pool is 1 flat folder.
- Original filename kept. No 8 buckets, no 5 tiers, no 2-digit folders.
- pip / HF / git have no right to dictate pool structure.
- Pool dedups by content. DB is light index only, rebuildable from pool.
- Pool filename: `<original + context>.<checksum type>.<checksum>`, split last 2 dots.
- Example: `openai--whisper-medium__model.safetensors.sha1.<hash>`.
- SHA not in DB. If external provides .sha1 / .sha256 / .md5, download it and reuse, do not recompute.
- Git-cache stays as git. Do not dump .py / .hh / .ipynb source files into pool. Pool is artifacts only.

### Pieces - Torrent-style Resume

- Sidecar only `.pieces` for torrent-style resume.
- Only files >= 10MB.
- Auto piece size, target 256 pieces, min 1MB, max 16MB, power of 2.
- Header: `# piece_size_mb=`, `# piece_count=`, `# checksum_type=sha256`.
- Damage threshold 20% in YAML: <= 20% patch pieces via HTTP Range, > 20% delete and re-download.
- No quarantine folder. Nightshift checks all files in one run.

### DB - Light Index Only

- DB stores name, size, mtime, status for web, no SHA.
- Rebuildable from pool filenames + sidecars.

### S1-1 - ROOT Fix

- No absolute paths in code. Code reads symlink path as-is.
- Use `.absolute()`, never `.resolve()`.
- `cg_root.py` v3 uses only `code/` marker.
- README installation encourages symlink to move folder to big storage anytime.

### S1-2 - Python Cache

- `dev.sh` deletes all Python cache before build.
- `dev.sh` got `CG_CLEAN_PYCACHE` + `PYTHONDONTWRITEBYTECODE=1`.
- `Dockerfile` got `PYTHONDONTWRITEBYTECODE=1` and `PYTHONPYCACHEPREFIX`.

### S1-3 - Custodian

- Old janitor replaced by 1-pool Custodian.
- Dry-run verified.
- Eviction dry-run cap 70GB: OVER CAP, WOULD_EVICT 4 files, free 0.79 GB. Cap restored to 200GB.

### Pool Migrate - Done

- 530 candidates -> 529 unique, 70.29 GB, OK 529, FAIL 0, 100s.
- Verify OK_FULL 529, OK_PIECES 149, FAIL 0, 89s.

### S2 - cg-fetch V4

- Tests A / B / C passed.
- S2 fallback JSON miss -> Simple hit passed for `cowsay==6.1`.
- Live: `S2 JSON miss, try SIMPLE` -> `S2 DIRECT pypi-simple cowsay-6.1-py3-none-any.whl` -> `POOL SAVED cowsay-...whl.sha1... 0.02 MB` -> `READY cowsay==6.1 via S2 direct in 0.6s`.

### S3 - cg-lookup V2

- Pool first, DB second. Pool is source of truth.
- Fuzzy: `reqests==2.31.0` -> `NOT FOUND`, `suggestions: [requests, requires, requirements]`, `Did you mean: requests ?`.
- `cowsay==6.1` -> `FOUND` from pool `/mnt/ai-disk2/my-apps/cg-cache/pool/cowsay-...whl.sha1...`.

### API v2.0.0

- `web/api.py` v2.0.0, syntax OK.
- `config_payload` version 2.0.0, pool `/mnt/ai-disk2/my-apps/cg-cache/pool`, cap 200.
- `health_payload()['pool']` files 532, total_gb 70.289.
- Fetch worker delegates to `tools/cg-fetch.py`, no direct pip download to wheels/.
- Scan / repair use `tools/cg-custodian.py`, not `central-guardian.py`.
- Search searches pool first, no `/central/` prefix stripping.

### Paths / Tools / Notes

- All CG tools live in `tools/`, not root.
- Notes live in `docs/`, not root.
- One live config: `config/cg-config.yaml` v2.0.0. Root `cg-config.yaml` is old v1.1, do not use.
- Code in English, chat in Malay.
- Errors go to `central.db cg_errors`, never screen only.
- Backup before changing any file, then write.
- No `head` / `tail` / `sed` in commands for inspection / editing. Use `cat` / `grep` only.
- Notes updated: `docs/NOTA-CG.md` and `docs/NOTA-CG-STD-COMPLIANCE.md` after test results. `STRUCTURE.md` moved to `docs/STRUCTURE.md`.

### Release Prep - Kept Aside

- Release files created and kept aside, not continued until CG core finished: README, LICENSE, SECURITY, .env.example, docker-compose.yml, Dockerfile v2, ci.yml.
- `.dockerignore`, `.gitignore`, `CHANGELOG.md` finished in this release.
- Old 8-bucket sources still kept, do not delete until release tagged.
- Git repo gone. Fresh git init needed for v2.0.0, local only, no push yet.

### Not Yet

- Pool source deletion: after release tagged, decide whether to delete old 8-bucket sources.

## [1.1.0] - Old

- Root `cg-config.yaml` v1.1. Do not use. Superseded by `config/cg-config.yaml` v2.0.0.

## 2.1.0 - 2026-12-01
- HA queue: ThreadingHTTPServer + request_queue_size 1024, FIFO never drop.
- Brutal: 1000/1000, 0 fail, 0 timeout, 0 retry. v2.0.1 was 613/387/0.
- Client retry: 503/429/502/504 or connection refused/reset/closed, wait 100ms.
- Errors CRUD: cg_errors 11 columns, HTTP list/filter/view/resolve/download.
- Checkpoint: cg_checkpoints every 1000, HTTP GET /api/checkpoint?job_id=.
- Monitor: monitor.py CSV 1 row per second, cpu/mem/sockets.
- Split: web/api.py to 6 files, no logic stripped, entrypoint web/api.py only.
- Health probe race fix: unique write_probe-PID-UUID8.
- Guides: README Single / Departmental / Enterprise, all English.

## 2.1.0 - 2026-12-02 - health probe fix
- Health probe read-only tolerant: probe failure reports writable False + error only, never log_error, never spam DB.
- Fixed 7636 OPEN pool errors (7634 Errno 30 + 2 Errno 2) + favicon 3 + cg-test 3 + janitor INFO 1 - all RESOLVED, OPEN now 0.
- cg-cache cleaned: central.db 0-byte + guardian-data removed, cg-cache only pool. DB lives in db/central.db.

## 2.1.0 - 2026-12-02 - errors UI + version source
- Errors UI: Recent Errors shows OPEN only. RESOLVED hidden, still queryable via ?status=RESOLVED. OPEN 0.
- Version source is Dockerfile only: ARG CG_VERSION=2.1.0. dev.sh is generic installer, reads CG_VERSION from Dockerfile, no hardcoded version.
- Config version 2.1.0, Dockerfile 2.1.0, code 2.1.0, tag 2.1.0 - single source, no mismatch.
- cg-cache cleaned: only pool remains. DB in db/central.db.

## [3.1.0] - 2026-12-09

Ringkasan eksekutif (BM): v3.1.0 betulkan dev.sh jadi 2-in-1, betulkan tapis wheel ikut arch/libc, pindah balloon/fairshare ke core/, betulkan bug kecut balloon, tambah tolerant grow, dan buktikan dengan 4 test 10k + live test balloon 1->2->3->2->1. DB cg_errors bersih 0.

### dev.sh - 2-in-1, auto-detect folder

- Sebelum: dev.sh tulis c-service:8000 walau jalan kat folder central-guardian, kena betulkan manual.
- Selepas: dev.sh baca nama folder. Kalau folder central-guardian, guna central-guardian:8440. Kalau folder lain, guna c-service:8000.
- Dry-run tunjuk central-guardian:8440. Backup sebelum ubah ikut SOP.
- Repo 2-in-1 kekal: central-guardian sendiri + template untuk projek lain.

### Wheel filter - arch / libc

- Fail: tools/cg_fetch_pypi.py
- Sebelum: tapis wheel ikut nama saja, wheel aarch64 / musl boleh lepas.
- Selepas: tapis ikut arch + libc. Verified: x86_64 True, aarch64 False, musl False.

### /health alias + dev.sh selftest

- Fail: web/api_handler.py, scripts/dev.sh
- Sebelum: /health tak jawab, dev.sh selftest panggil /health lama.
- Selepas: /health alias ke /api/health. dev.sh selftest guna /api/health. Selftest OK.

### cg-log.py - 3.1.0, INTEGER ns, DB-only

- Fail: tools/cg-log.py 1.1 -> 3.1.0
- Tambah: endpoint, method, error_code, request_id, stack, duration_ns. Timing INTEGER ns saja, tak ada float seconds.
- Log masuk DB saja, tiada fail jsonl kedua. Test row verified lepas tu padam.

### Balloon / fairshare - pindah ke core/

- Sebelum: balloon + fairshare duduk dalam web/.
- Selepas: pindah ke core/balloon.py + core/fairshare.py. Fail web/ jadi shim saja.
- Sebab: balloon + fairshare ialah core operation, bukan web.
- Dockerfile: tambah COPY core/ /app/core/.

### Balloon - betulkan bug kecut + tolerant grow

- Bug kecut: core/balloon.py anggap queue <= 1 sebagai kosong, api_handler guna active_count-2.
- Fix kecut: kiraan betul, tak kecut awal.
- Bug grow live: update() reset _queue_high_since = 0 terus bila 1 sample low. Health habis dalam ms, gap low sekejap antara wave reset timer 2s. Simulasi berturut-turut PASS, live 50 serentak kekal 1.
- Fix tolerant: tambah _queue_low_since. Kalau queue >= 5, clear low_since. Kalau queue < 5, baru reset high_since kalau low tahan >= 0.5s, bukan 1 sample low terus reset.
- Backup: core/balloon.py.bak.20261209-before-tolerant

### Rebuild - 2026-12-09

- ./scripts/dev.sh install OK. Build OK. Start via DC central. Selftest OK. Version 3.1.0.
- Container lama c-service yang salah dah padam. central-guardian kekal sihat di 8440.
- Pool 73.855 / 200 GB (36.9%), files 1243, DB files 766 masa rebuild terakhir.

### Test - 4x 10k health PASS

- Tool: test/brutal/brutal-test.py, reuse, tak ada fail test berselerak di root.
- 10k brutal same: 10000 success, 0 fail, 0 timeout.
- 10k brutal random: 10000 success, 0 fail, 0 timeout.
- 10k simulasi same: 10000 success, 0 fail, 0 timeout.
- 10k control same: 10000 success, 0 fail, 0 timeout.
- Nota penuh dalam docs/BRUTAL-TEST.md.

### Balloon live test - PASS

- Tool: 50 thread serentak hentam /api/health 5s, poll /api/balloon tiap 0.5s, lepas tu poll tiap 5s 35s, lepas tu sleep 30s + curl balloon.
- Load: t=0.0s 1, t=0.5s 1, t=1.0s 1, t=1.5s 1, t=2.0s 2, t=2.5s 2, t=3.0s 2, t=3.5s 2, t=4.0s 3, t=4.5s 3
- Shrink: t+5s 3, t+10s 3, t+15s 3, t+20s 3, t+25s 3, t+30s 2, t+35s 2, lepas sleep 30s lagi current 1, last_change 1796752482.600105
- Maksud: kembang 1 demi 1 (1->2->3), kecut 1 demi 1 tiap 30s (3->2->1). Tak burst, tak drop.
- Simulasi tolerant host: corak 0.4s high + 0.1s low ulang 3s -> 1->2, lepas kosong 31s -> 1, PASS.

### DB errorlog

- Sebelum: 30 old OPEN rows. Padam ikut izin owner, COUNT balik 0.
- Lepas live test: COUNT 1 - id 32 NOT_FOUND /api/fetch GET OPEN - dari probe curl GET /api/fetch kita sendiri, bukan dari balloon.
- Padam: DELETE FROM cg_errors WHERE id=32; COUNT balik 0. Bersih.

### Belum dalam 3.1.0

- Fairshare beban fetch: baru jawab JSON saja, belum tekan beban fetch berasingan.
- 100k untuk image baru ni: baru 10k saja, 100k pagi tadi tu image lama sebelum fix balloon tolerant.
- Multi-process worker v3: KIV, bukan dalam 3.1.0.
