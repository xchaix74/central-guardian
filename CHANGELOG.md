# CHANGELOG - Central Guardian

Ringkasan eksekutif (BM): CG ialah "waiting breaker" untuk developer. Dulu tunggu 3000s tanpa CG, sekarang 3s dengan CG guna Dockerfile, dev.sh, pip biasa. V2.0.0 kunci 1 pool, 1 guardian, pool flat, nama fail asal + checksum. DB cuma indeks ringan, boleh bina semula dari pool.

## [Unreleased] - 2026-11-28

### GitHub root files - fixed for GitHub only

- Root now has `README.md`, `LICENSE`, `SECURITY.md`, `CHANGELOG.md` for GitHub display. Detailed notes stay in `docs/`.
- `LICENSE` now states GFGF @ 2GF - "I got free, I give free" - as the intent, plus MIT text so GitHub can detect a standard license.
- `SECURITY.md` now uses GitHub only: general questions via 【entity-GitHub¦canonical_name=GitHub】 Issues, vulnerabilities via 【entity-GitHub¦canonical_name=GitHub】 private reporting. No email published.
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
