# What is Central Guardian (CG)?

**Central Guardian (CG) is a “waiting breaker” for developers.**

Without CG, one build took **3000s** because it kept downloading the same files again and again.
With CG, the same build took **3s** because the files were already in the pool.

CG is not a new package manager. CG is not a new registry. CG is a local cache guardian that makes a normal Dockerfile, `dev.sh`, and pip fast — without changing how a developer builds.

> 1 pool, 1 guardian.

---

## The real problem

Developers are not slow at writing code. Developers are slow because they wait.

Every build:

1. Downloads the same wheel again
2. Downloads the same model again
3. Downloads the same HuggingFace file again
4. Fails halfway, then downloads again from zero
5. Repeats tomorrow, for another project

The internet becomes the bottleneck. Local cache becomes messy, with no checksum, no damage check, and no correct eviction.

CG fixes that problem in one place.

---

## CG v2.0.0 principles

### 1. Local first as PRIMARY, internet as SECONDARY

CG asks the pool first.

In pool = use it directly.
Not in pool = download it, save it into the pool, then use it.

Internet is not forbidden. Internet is just not the first choice.

### 2. Catch-and-release

A build borrows files through a bind mount.

A build does not copy the pool.
A build does not damage the pool.
A build does not keep its own scattered copy.

### 3. 1 pool, 1 guardian

The pool is **1 flat folder**.

No 8 buckets.
No 5 tiers.
No 2-digit folders.
No structure dictated by pip, HuggingFace, or git.

One pool. One guardian. One truth.

### 4. Filename carries its own checksum

Pool format:

```text
<original + context>.<checksum type>.<checksum>

Show less
Examples:

Text
bert-base-uncased__config.json.sha1.25d41355...
openai--whisper-medium__model.safetensors.sha1.<hash>
Split the last 2 dots to get:

original name
checksum type
checksum value
SHA is not stored in the DB. The filename itself is enough to identify the file.

If an external source already provides .sha1, .sha256, or .md5, CG downloads it and reuses it. It does not recompute without reason.

5. DB is only a light index
CG DB stores:

name
size
mtime
status
The DB is not the source of truth. The pool is the source of truth.

The DB can be rebuilt completely from pool filenames plus .pieces sidecars.

That is why CG is not afraid of losing the DB. Rebuild it.

6. Torrent-style resume with .pieces
Big files often break halfway.

For files >= 10MB, CG writes a .pieces sidecar:

target 256 pieces
min 1MB
max 16MB
power of 2 size
SHA256 checksum for pieces
If damaged:

damage <= 20% = patch the damaged pieces through HTTP Range
damage > 20% = delete file + .pieces, download again fully
No quarantine. A damaged file is not kept for “later”. Either repair it, or delete it and download again.

7. Git-cache stays as git
CG does not dump source files .py, .hh, .ipynb into the pool.

Pool is for artifacts only:

wheel
model
HuggingFace file
build file that can be downloaded again
Source code stays in git, in its own place.

8. Errors do not disappear on screen
All errors go to:

central.db, table cg_errors
Not screen only. Not a log that disappears after the terminal closes.

How CG is used
1. Normal build
Bash
./scripts/dev.sh install
./scripts/dev.sh status
dev.sh asks CG /api/health first:

CG up = CG_AVAILABLE=1
CG down = CG_AVAILABLE=0, build bypasses and uses internet as bootstrap
Dockerfile follows dev.sh. Dockerfile does not build manually. Dockerfile does not read /pool at build time. /pool is a runtime mount only.

2. Fetch a HuggingFace file into the pool
Bash
python3 tools/cg-fetch.py --url "https://huggingface.co/bert-base-uncased/resolve/main/config.json" --dry-run
python3 tools/cg-fetch.py --url "https://huggingface.co/bert-base-uncased/resolve/main/config.json"
3. Check the pool
Bash
python3 tools/cg-pool-stats.py
4. Custodian
Custodian runs one full pass:

Text
SCAN -> VERIFY -> PATCH/DELETE -> EVICT -> REPORT
Bash
python3 tools/cg-custodian.py --dry-run
python3 tools/cg-custodian.py --apply
Pool cap in YAML: 200GB. Eviction uses LRU. Old unused files are removed when the pool exceeds the cap.

Short history: 1.0.0 to 2.0.0
CG 1.0.0 / 1.1.0 — foundation
CG started as a cache guardian for builds:

dev.sh asks for a file through a gate
CG fetches the file
Dedup: wheel already exists = SKIP, not download again
One lock, two invokes: pip in dev.sh asks, pip in CG fetches
Config moved to YAML so cap, port, timeout, DB are not hardcoded in code
HOT auto-reload for cap_gb, fetch.workers, timeout without restart
Correct backup: backup DB + code + tools + config only, not a 97GB store
Problem at that time: cache structure still followed the old way. Pool was not yet one. DB index started to become stale because it followed the wheels-cache era, not the current pool.

CG 2.0.0 — locked design
v2.0.0 is not only new features. v2.0.0 locks the design:

Pool v2.0.0

1 pool, 1 guardian
Pool is 1 flat folder
Original filename kept
Dedup by content
Pool filename <original + context>.<checksum type>.<checksum>
Pip / HF / git have no right to dictate pool structure
Pieces v2.0.0

.pieces sidecar only
Files >= 10MB only
Auto piece size, target 256 pieces, min 1MB, max 16MB, power of 2
Header has piece_size_mb, piece_count, checksum_type=sha256, source_url
Body format is index hash
Reader accepts V1 “hash only” + V2 “index hash” because the real pool has both
Custodian v2.0.0

One run: SCAN -> VERIFY -> PATCH/DELETE -> EVICT -> REPORT
Check full hash first using the file checksum type: sha1 / sha256 / md5
If an HF file uses sha256, do not check it with sha1 and produce a false FAIL
PATCH only if there are damaged pieces
DELETE if damage is over threshold or pieces are bad
LRU eviction by mtime, with mtime touch on HIT so LRU is correct, not FIFO only
Never evict .lock, pinned, file newer than 60s, or .pieces alone
DB v2.0.0

DB becomes light index only
Rebuild from pool, not from wheels-cache history
cg_files table is built from pool
Other history tables are kept, not deleted by a full DB swap
cg-fetch v2.0.0

S2: JSON miss -> Simple hit -> direct
Proven example: cowsay==6.1 became READY in 0.6s
Correct HF parsing: 1-segment model such as bert-base-uncased no longer MISSES
HF fetch uses HF API only, wget -4 -c only, token from env only
HF pool name uses HF sha256 when HF provides it
cg-lookup v2.0.0

Pool first, DB second
Pool is source of truth
Fuzzy suggestion: reqests==2.31.0 suggests requests
API v2.0.0

web/api.py v2.0.0
Fetch worker delegates to tools/cg-fetch.py, no direct pip download to wheels/
Scan / repair uses tools/cg-custodian.py
Search searches pool first
Proven v2.0.0

3000s without CG -> 3s with CG, using normal Dockerfile, dev.sh, pip
Pool audit: 510 files, 70.315 GB, OK 510, bad checksum 0
Custodian: TOTAL 542, OK 542, PATCH 0, DELETE 0, EVICT 0 in a verified run
First Nightshift on real pool: TOTAL 532, OK 532, PATCH 0, DELETE 0, EVICT 0
DB rebuild: 532 files from pool, double suffix sha1.sha1 / sha256.sha256 / md5.md5 = empty
What CG is not
CG is not:

a package manager
a public registry
a Docker registry
a HuggingFace mirror
a place to store source code
a place to store project backups
a solution for everyone
CG is for developers who wait. YKIYK.

Layout
Text
config/cg-config.yaml   # ONE config, v2.0.0
tools/                  # cg-fetch.py, cg-custodian.py, cg-pool-*.py, cg_pool_name.py
web/                    # web api
scripts/dev.sh          # build + install + verify, generic dev.sh
docs/                   # NOTA-CG.md, STRUCTURE.md, all notes

2 lines hidden
Pool lives outside the repo. DB lives inside the repo.

Config
One live file only:

Text
config/cg-config.yaml
Old root file cg-config.yaml v1.1, do not use.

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
Note for GitHub
What goes to GitHub:

clean source code
image files
product docs: README, CHANGELOG, LICENSE, SECURITY
What does not go to GitHub:

backups
logs
DB
secrets
personal notes
HANDOVER
pool
Pool is not part of the repo. Pool lives on the developer machine, not in GitHub.

DB in the local repo is only a light index. For a fresh install, DB is rebuilt from the pool through tools/cg-db-rebuild.py, not by uploading central.db.

License
GFGF @ 2GF — “I got free, I give free”.

See LICENSE.

Questions
No email. Ask in GitHub Issues in this repo. See SECURITY.md for vulnerability reports.

## V2.0.1 - LAN, Ollama, dev.sh

### LAN vs localhost

- V2.0.0: web binds to `127.0.0.1:8440` only. Open from inside node1 only. From a dev laptop, you must use SSH tunnel `ssh -L 8440:127.0.0.1:8440 chai@node1`.
- V2.0.1: web binds to `8440:8440` (`0.0.0.0:8440`). Open direct from anywhere in the same LAN, e.g. `http://192.168.100.20:8440/` from a dev laptop. No SSH tunnel needed.
- Stay on `2.0.0` if you want localhost only. Pull `2.0.1` or `latest` if you want LAN.
- Warning: once open to LAN, anyone in the same network can open the CG page. Do not expose to public internet without firewall / token.

### cg-rewrite-ai.py needs Ollama local

- `tools/cg-rewrite-ai.py` is an AI-only intermediary, no regex rewrite. It rewrites Dockerfile / dev.sh to follow CG templates.
- Prerequisite: Ollama local at `http://127.0.0.1:11434`.
- Tested default models: `qwen2.5-coder:14b` primary, `qwen2.5-coder:7b` fallback, `deepseek-coder-v2:16b` third.
- With Ollama: `--scan`, `--write`, `--remake` all work automatically.
- Without Ollama: `--scan` still works, because scan needs no LLM. `--write` / `--remake` cannot work automatically, because there is no LLM to rewrite.
- With another LLM: possible, but not direct. You must change endpoint / model in `tools/cg-rewrite-ai.py` or its config to point to that LLM. Default is Ollama because that is what we tested.

### dev.sh is the standard for all Python Docker projects

- Official advice: for all Python + Docker projects, use `./scripts/dev.sh install` as the standard way.
- `dev.sh install` does everything: checks Dockerfile, checks CG, `capture_old_image` before build, builds, `prune` old image + builder cache after successful build, `selftest`, `status`.
- `docker compose up -d` alone can work after Dockerfile is updated with the new CG template, but it does not do all of the above. It does not capture old image, does not prune, does not selftest.
- Use `docker compose up -d` only to restart an existing container, not to rebuild after changing Dockerfile.

### Favicon and old errors

- V2.0.1 adds `favicon.ico`. `404 /favicon.ico` is no longer logged as `ERROR` in `cg_errors`.
- Errors that are already fixed can be marked as resolved, not left `OPEN` forever. Current Health is the source of truth, not the old error list.
