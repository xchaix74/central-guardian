# Apa itu Central Guardian (CG)?

**Central Guardian (CG) ialah “waiting breaker” untuk developer.**

Tanpa CG, satu build ambil **3000s** sebab asyik download fail yang sama berulang-ulang.
Dengan CG, build yang sama ambil **3s** sebab fail sudah ada dalam pool.

CG bukan package manager baru. CG bukan registry baru. CG ialah penjaga cache tempatan yang buat Dockerfile, `dev.sh`, dan pip biasa jadi laju — tanpa ubah cara developer build.

> 1 pool, 1 guardian.

---

## Masalah sebenar

Developer bukan lambat tulis kod. Developer lambat sebab menunggu.

Setiap build:

1. Download wheel yang sama lagi
2. Download model yang sama lagi
3. Download fail HuggingFace yang sama lagi
4. Gagal separuh jalan, lepas tu download semula dari kosong
5. Esok ulang lagi, untuk projek lain

Internet jadi bottleneck. Cache tempatan pula bersepah, tiada checksum, tiada semakan rosak, tiada eviction yang betul.

CG selesaikan masalah itu di satu tempat.

---

## Prinsip CG v2.0.0

### 1. Local first sebagai PRIMARY, internet sebagai SECONDARY

CG tanya pool dulu.

Ada dalam pool = guna terus.
Tiada dalam pool = baru download, simpan dalam pool, kemudian guna.

Internet bukan diharamkan. Internet cuma bukan pilihan pertama.

### 2. Catch-and-release

Build pinjam fail melalui bind mount.

Build tidak copy pool.
Build tidak rosakkan pool.
Build tidak simpan salinan sendiri yang bersepah.

### 3. 1 pool, 1 guardian

Pool ialah **1 folder rata**.

Tiada 8 buckets.
Tiada 5 tiers.
Tiada folder 2-digit.
Tiada struktur yang ditentukan oleh pip, HuggingFace, atau git.

Satu pool. Satu penjaga. Satu kebenaran.

### 4. Nama fail bawa checksum sendiri

Format pool:

```text
<original + context>.<checksum type>.<checksum>

Show less
Contoh:

Text
bert-base-uncased__config.json.sha1.25d41355...
openai--whisper-medium__model.safetensors.sha1.<hash>
Pecahkan 2 titik terakhir untuk dapat:

nama asal
jenis checksum
nilai checksum
SHA tidak disimpan dalam DB. Nama fail itu sendiri sudah cukup untuk sahkan identiti fail.

Kalau sumber luar sudah beri .sha1, .sha256, atau .md5, CG download dan guna semula. CG tidak kira semula tanpa sebab.

5. DB cuma indeks ringan
DB CG simpan:

nama
saiz
mtime
status
DB bukan sumber kebenaran. Pool ialah sumber kebenaran.

DB boleh bina semula sepenuhnya dari nama fail pool + sidecar .pieces.

Sebab itu CG tidak takut DB hilang. Bina semula saja.

6. Torrent-style resume dengan .pieces
Fail besar mudah rosak separuh jalan.

Untuk fail >= 10MB, CG tulis sidecar .pieces:

sasaran 256 pieces
min 1MB
max 16MB
saiz power of 2
checksum jenis SHA256 untuk pieces
Kalau rosak:

rosak <= 20% = patch pieces yang rosak melalui HTTP Range
rosak > 20% = padam fail + .pieces, download semula penuh
Tiada quarantine. Fail rosak tidak disimpan untuk “nanti”. Sama ada baiki, atau buang dan download semula.

7. Git-cache kekal sebagai git
CG tidak buang fail sumber .py, .hh, .ipynb ke dalam pool.

Pool untuk artifacts sahaja:

wheel
model
fail HuggingFace
fail build yang boleh download semula
Kod sumber kekal dalam git, di tempatnya.

8. Error tidak hilang di screen
Semua error masuk:

central.db, jadual cg_errors
Bukan screen sahaja. Bukan log yang hilang lepas terminal tutup.

Bagaimana CG digunakan
1. Build biasa
Bash
./scripts/dev.sh install
./scripts/dev.sh status
dev.sh tanya CG /api/health dulu:

CG hidup = CG_AVAILABLE=1
CG mati = CG_AVAILABLE=0, build bypass dan guna internet sebagai bootstrap
Dockerfile ikut dev.sh. Dockerfile tidak build manual. Dockerfile tidak baca /pool masa build. /pool ialah runtime mount sahaja.

2. Fetch fail HuggingFace ke pool
Bash
python3 tools/cg-fetch.py --url "https://huggingface.co/bert-base-uncased/resolve/main/config.json" --dry-run
python3 tools/cg-fetch.py --url "https://huggingface.co/bert-base-uncased/resolve/main/config.json"
3. Semak pool
Bash
python3 tools/cg-pool-stats.py
4. Custodian
Custodian buat satu larian penuh:

Text
SCAN -> VERIFY -> PATCH/DELETE -> EVICT -> REPORT
Bash
python3 tools/cg-custodian.py --dry-run
python3 tools/cg-custodian.py --apply
Cap pool dalam YAML: 200GB. Eviction guna LRU. Fail lama yang tidak digunakan dibuang bila pool melebihi cap.

Sejarah ringkas: 1.0.0 ke 2.0.0
CG 1.0.0 / 1.1.0 — asas
CG bermula sebagai cache guardian untuk builds:

dev.sh minta fail melalui gate
CG ambil fail
Dedup: wheel sudah ada = SKIP, bukan download lagi
Satu lock, dua invoke: pip dalam dev.sh minta, pip dalam CG ambil
Config mula dipindah ke YAML supaya tiada hardcode cap, port, timeout, DB dalam kod
Auto-reload HOT untuk cap_gb, fetch.workers, timeout tanpa restart
Backup yang betul: backup DB + kod + tools + config sahaja, bukan stor 97GB
Masalah masa ini: struktur cache masih ikut cara lama. Pool belum satu. Index DB mula jadi stale sebab ikut era wheels-cache, bukan pool semasa.

CG 2.0.0 — kunci reka bentuk
v2.0.0 bukan tambah ciri semata-mata. v2.0.0 kunci reka bentuk:

Pool v2.0.0

1 pool, 1 guardian
Pool 1 folder rata
Nama asal dikekalkan
Dedup ikut kandungan
Pool filename <original + context>.<checksum type>.<checksum>
Pip / HF / git tidak ada hak tentukan struktur pool
Pieces v2.0.0

Sidecar .pieces sahaja
Fail >= 10MB sahaja
Auto piece size, sasaran 256 pieces, min 1MB, max 16MB, power of 2
Header ada piece_size_mb, piece_count, checksum_type=sha256, source_url
Isi dalam format index hash
Reader terima V1 “hash sahaja” + V2 “index hash” sebab pool sebenar ada kedua-duanya
Custodian v2.0.0

Satu larian: SCAN -> VERIFY -> PATCH/DELETE -> EVICT -> REPORT
Semak hash penuh dulu ikut checksum_type fail itu: sha1 / sha256 / md5
Kalau fail HF guna sha256, jangan semak dengan sha1 dan FAIL palsu
PATCH hanya kalau ada pieces rosak
DELETE kalau rosak melebihi threshold atau pieces rosak
Eviction LRU ikut mtime, dengan sentuhan mtime bila HIT supaya LRU betul, bukan FIFO semata-mata
Jangan evict .lock, pinned, fail baru bawah 60s, atau .pieces bersendirian
DB v2.0.0

DB jadi indeks ringan sahaja
Rebuild dari pool, bukan dari sejarah wheels-cache
Jadual cg_files dibina dari pool
Jadual sejarah lain dikekalkan, bukan dipadam dengan swap penuh DB
cg-fetch v2.0.0

S2: JSON miss -> Simple hit -> direct
Contoh sah: cowsay==6.1 jadi READY dalam 0.6s
HF parsing betul: model 1-segmen seperti bert-base-uncased tidak lagi MISS
HF fetch guna HF API sahaja, wget -4 -c sahaja, token dari env sahaja
Pool name HF guna sha256 yang HF beri bila ada
cg-lookup v2.0.0

Pool dulu, DB kemudian
Pool sumber kebenaran
Fuzzy suggestion: reqests==2.31.0 cadangkan requests
API v2.0.0

web/api.py v2.0.0
Fetch worker delegate kepada tools/cg-fetch.py, tiada direct pip download ke wheels/
Scan / repair guna tools/cg-custodian.py
Search cari pool dulu
Bukti v2.0.0

3000s tanpa CG -> 3s dengan CG, guna Dockerfile, dev.sh, pip biasa
Pool audit: 510 fail, 70.315 GB, OK 510, bad checksum 0
Custodian: TOTAL 542, OK 542, PATCH 0, DELETE 0, EVICT 0 dalam larian sah
Nightshift pertama atas pool sebenar: TOTAL 532, OK 532, PATCH 0, DELETE 0, EVICT 0
DB rebuild: 532 fail dari pool, double suffix sha1.sha1 / sha256.sha256 / md5.md5 = kosong
Apa yang CG bukan
CG bukan:

package manager
registry awam
Docker registry
HuggingFace mirror
tempat simpan kod sumber
tempat simpan backup projek
penyelesaian untuk semua orang
CG untuk developer yang menunggu. YKIYK.

Struktur
Text
config/cg-config.yaml   # ONE config, v2.0.0
tools/                  # cg-fetch.py, cg-custodian.py, cg-pool-*.py, cg_pool_name.py
web/                    # web api
scripts/dev.sh          # build + install + verify, generic dev.sh
docs/                   # NOTA-CG.md, STRUCTURE.md, semua nota
db/central.db           # light index only, dalam repo
../cg-cache/pool/       # pool, BUKAN dalam repo, luar central-guardian/

Show less
Pool hidup luar repo. DB hidup dalam repo.

Config
Satu fail hidup sahaja:

Text
config/cg-config.yaml
Fail root lama cg-config.yaml v1.1 jangan guna.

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
Nota penting untuk GitHub
Yang naik ke GitHub:

source code bersih
image
docs produk: README, CHANGELOG, LICENSE, SECURITY
Yang tidak naik:

backups
logs
DB
secrets
nota peribadi
HANDOVER
pool
Pool bukan sebahagian repo. Pool hidup di mesin developer, bukan dalam GitHub.

DB dalam repo tempatan ialah indeks ringan sahaja. Untuk pemasangan baru, DB dibina semula dari pool melalui tools/cg-db-rebuild.py, bukan dengan upload central.db.

Lesen
GFGF @ 2GF — “I got free, I give free”.

Lihat LICENSE.

Soalan
Tiada email. Tanya dalam GitHub Issues dalam repo ini. Lihat SECURITY.md untuk laporan vulnerability.

## V2.0.1 - LAN, Ollama, dev.sh

### LAN lawan localhost

- V2.0.0: web ikat pada `127.0.0.1:8440` saja. Boleh buka dari dalam node1 saja. Dari laptop dev, kena guna SSH tunnel `ssh -L 8440:127.0.0.1:8440 chai@node1`.
- V2.0.1: web ikat pada `8440:8440` (`0.0.0.0:8440`). Boleh buka direct dari mana-mana dalam LAN yang sama, contoh `http://192.168.100.20:8440/` dari laptop dev. Tiada SSH tunnel diperlukan lagi.
- Kekal pada `2.0.0` kalau nak localhost saja. Tarik `2.0.1` atau `latest` kalau nak LAN.
- Amaran: bila dah buka ke LAN, sesiapa dalam network yang sama boleh buka page CG. Jangan buka ke internet awam tanpa firewall / token.

### cg-rewrite-ai.py perlu Ollama local

- `tools/cg-rewrite-ai.py` ialah AI-only intermediary, tanpa regex rewrite. Dia tulis semula Dockerfile / dev.sh ikut template CG.
- Prerequisite: Ollama local di `http://127.0.0.1:11434`.
- Model default yang ditest: `qwen2.5-coder:14b` utama, `qwen2.5-coder:7b` fallback, `deepseek-coder-v2:16b` ketiga.
- Ada Ollama: `--scan`, `--write`, `--remake` semua jalan auto.
- Tak ada Ollama: `--scan` saja masih boleh jalan, sebab scan tak perlu LLM. `--write` / `--remake` tak boleh auto, sebab tiada LLM nak tulis semula.
- Ada LLM lain: boleh, tapi bukan terus jalan. Kena tukar endpoint / model dalam `tools/cg-rewrite-ai.py` atau config dia, tunjuk ke LLM lain tu. Default kita ialah Ollama sebab tu yang kita test.

### dev.sh ialah standard untuk semua projek Python Docker

- Nasihat rasmi: untuk semua projek Python + Docker, guna `./scripts/dev.sh install` sebagai cara standard.
- `dev.sh install` buat semua: semak Dockerfile, semak CG, `capture_old_image` sebelum build, build, `prune` old image + builder cache lepas build berjaya, `selftest`, `status`.
- `docker compose up -d` saja boleh jalan lepas Dockerfile dikemaskini dengan template baru CG, tapi dia tak buat semua benda atas tu. Dia tak capture old image, tak prune, tak selftest.
- Guna `docker compose up -d` hanya untuk start semula container yang dah sedia ada, bukan untuk rebuild lepas ubah Dockerfile.

### Favicon dan errors lama

- V2.0.1 tambah `favicon.ico`. `404 /favicon.ico` tidak lagi dilog sebagai `ERROR` dalam `cg_errors`.
- Error yang dah selesai boleh ditanda selesai, bukan kekal `OPEN` selamanya. Health semasa ialah sumber kebenaran, bukan senarai error lama.
