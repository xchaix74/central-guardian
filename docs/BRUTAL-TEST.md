
## Siri 3 v300 - 500k dan 1M - Analisa dari data mentah (results)

Tarikh: 2026-12-03
Sumber: test/brutal/results/v300/report-v300-*-random-*.json
Kaedah: kira semula dari results per-request (index, start_ns, end_ns, duration_ns, status, code, error_reason, retry_count).
Header JSON disemak dan sah: len(results)==users, recount status/code/error/sum_retry/max_retry sama 100% dengan header.

### Keputusan

| Set | Success | Fail | Timeout | Kadar lulus | Verdict PASS (semua akhirnya success) |
|---|---|---|---|---|---|
| 500k simulasi | 500000 | 0 | 0 | 100% | PASS |
| 1M simulasi | 1000000 | 0 | 0 | 100% | PASS |
| 500k brutal | 211790 | 288210 | 0 | 42.36% | GAGAL |
| 1M brutal | 588309 | 411691 | 0 | 58.83% | GAGAL |
| 100k brutal (Siri 2, kira semula) | 57652 | 42348 | 0 | 57.65% | GAGAL |

### Simulasi - bersih

- 500k simulasi: retry0=481668 (96.33%), retry1=18332, retry2+=0. p50 duration success=14.19s, p90=30.28s, p99=41.83s.
- 1M simulasi: retry0=961201 (96.12%), retry1=38799, retry2+=0. p50=14.31s, p90=30.13s, p99=39.76s.
- p50/p90 hampir sama untuk 500k dan 1M - queue stabil, tidak merosot bila beban diganda.

### Brutal - punca client Errno 99, bukan server

- Semua fail brutal adalah satu jenis sahaja, disahkan dari recount error_reason mentah:
  URLError: <urlopen error [Errno 99] Cannot assign requested address>
  100k: 42348, 500k: 288210, 1M: 411691. Tiada timeout, tiada 5xx, tiada 4xx.
- Fail pertama muncul sangat awal: 100k delta=0.61s index=1487, 500k delta=2.19s index=1308, 1M delta=4.56s index=1285.
  Port ephemeral client habis hampir serta-merta bila brutal hantar serentak, bukan server penat.
- Fail mati cepat: fail p50 duration = 1.91s (100k), 1.87s (500k), 1.79s (1M).
  Corak cuba buka sambungan, port tiada, terus gagal sebelum sampai ke server.
- Success terseksa lama sebab retry tunggu port: success p50 = 51.65s (100k), 28.44s (500k), 361.35s (1M).
  Success p90 = 226.55s (100k), 238.97s (500k), 1328.39s (1M). Success max = 1074s (500k), 2565s (1M).
- Nota avg: header avg_duration_ns adalah purata SEMUA request (success+fail).
  Purata success sahaja yang jujur untuk brutal: 92.50s (100k), 88.28s (500k), 589.64s (1M).
  Purata fail sahaja: 15.64s (100k), 39.93s (500k), 8.57s (1M).
- Taburan retry brutal: simulasi tiada retry >1. Brutal 500k retry3-9=172662, retry10-49=54699, retry50+=22.
  Brutal 1M retry3-9=258034, retry10-49=52951, retry50+=23.
- Fail ikut suku masa test: 500k Q0=84310 Q1=88463 Q2=78025 Q3=37412.
  1M Q0=150597 Q1=110817 Q2=63583 Q3=86694. 100k Q0=23754 Q1=18594 Q2=0 Q3=0.
  Fail paling banyak di awal, reda ke akhir. Kalau server rebah, fail patut makin banyak ke akhir.
- 1M brutal lulus lebih tinggi dari 500k (58.83% vs 42.36%) sebab test 1M jalan lebih lama,
  port TIME_WAIT sempat bebas dan recycle banyak pusingan.

### Verdict Siri 3

- Simulasi: 2/2 PASS. CG sah layan 1.5 juta request beratur tanpa satu fail.
- Brutal: 0/2 PASS ikut definisi semua akhirnya success, tapi punca sah dari data mentah
  ialah client penguji kehabisan port ephemeral, bukan server CG gagal.
- Server CG: 0 fail server dalam 2.3 juta request Siri 3. Semua yang sampai ke server pulang 200.
- Tindakan: jangan ubah kod server sebab nombor brutal ini. Baiki cara uji -
  asingkan Errno 99 sebagai client_port_exhausted, guna semula sambungan / keep-alive,
  atau uji brutal dari 2 mesin, atau pecah kepada wave dengan rehat supaya port bebas.

### Siri 4 - Baiki brutal-test.py: retry Errno 99 (04/12/2026 01:00 MYT)

Baiki: test/brutal/brutal-test.py baris 65 tambah "[Errno 99]" + "Cannot assign requested address" ke syarat retry.
Sebelum: retry cuma Connection refused / reset / Errno 104 / 111 / Remote end closed. Errno 99 mati terus, sebab tu 411691 fail di 1M brutal Siri 3.
Selepas: Errno 99 tunggu 100ms + cuba semula, ikut definisi PASS lambat OK, fail TIDAK OK. Server tidak diubah.
Bukti: uji 10 users brutal success=10 fail=0 timeout=0, Code 200: 10, COMPILE-OK.
Status: Brutal-test Errno 99 LULUS. Siri 4 100k jalan penuh dengan kod baru ini.

### Siri 4 - Keputusan 100k simulasi + brutal (04/12/2026 01:xx MYT)

Sumber: test/brutal/results/v300/report-v300-100000-random-*-siri4.json
Kaedah: kira semula dari results per-request. Header disemak dan sah: len==100000, recount success/fail/timeout/total_retry/max_retry sama 100% dengan header.

| Set | Success | Fail | Timeout | Kadar lulus | Verdict |
|---|---|---|---|---|---|
| 100k simulasi Siri 4 | 100000 | 0 | 0 | 100% | PASS |
| 100k brutal Siri 4 | 100000 | 0 | 0 | 100% | PASS |
| 100k brutal Siri 2/3 (lama) | 57652 | 42348 | 0 | 57.65% | GAGAL |

- Simulasi: retry total 43694, max 18. Success p50 0.38s, p90 3.80s, max 35.60s.
- Brutal: retry total 44125, max 16. Success p50 1.24s, p90 35.68s, max 135.05s.
- Brutal lambat 3.2x dari simulasi (p50 1.24s vs 0.38s) sebab semua 100k hantar serentak, port habis, retry tunggu port bebas. Itu jangkaan, bukan rosak.
- Punca baiki sah: dulu 42348 fail semua Errno 99 mati terus. Sekarang 0 fail sebab Errno 99 retry. Server tidak diubah, hanya cara uji dibaiki.
- 500k / 1M brutal Siri 4 belum jalan lagi. Jangan dakwa PASS 500k / 1M sebelum ulang dengan kod baru ini.

### Siri 4 - Keputusan 100k control (04/12/2026 01:xx MYT)

Sumber: test/brutal/results/v300/report-v300-100000-random-control-siri4.json
Kaedah: kira semula dari results per-request. Header disemak dan sah: len==100000, recount success/fail/total_retry/max_retry sama 100% dengan header.

| Set | Success | Fail | Timeout | Total retry | Max retry | p50 | p90 | Max |
|---|---|---|---|---|---|---|---|---|
| 100k simulasi (OS pilih port) | 100000 | 0 | 0 | 43694 | 18 | 0.38s | 3.80s | 35.60s |
| 100k brutal (OS pilih port) | 100000 | 0 | 0 | 44125 | 16 | 1.24s | 35.68s | 135.05s |
| 100k control (kita pilih port round-robin 32768-60999) | 100000 | 0 | 0 | 209870 | 43 | 1.09s | 30.43s | 136.82s |

- Control PASS 100% juga, tapi retry 4.8x lebih dari brutal (209870 vs 44125), max retry 43 vs 16.
- Punca: round-robin paksa guna semula port yang masih TIME_WAIT. Bila giliran port tu sampai lagi, bind ditolak Address already in use, kena tunggu + cuba semula. OS bila pilih sendiri pandai elak port TIME_WAIT.
- Source ports used: 23143 distinct, max reuse 11, min reuse 1. Bukan 28232 penuh sebab banyak bind gagal dulu, retry dapat port lain.
- Kesimpulan: kawal source port tidak hapuskan Errno 99 / TIME_WAIT, dia cuma pindahkan kos dari OS ke kod kita. Untuk ujian CG, brutal (OS pilih port + retry) masih paling jujur dan paling murah. Control berguna sebagai pembuktian bahawa had port ialah had OS, bukan had CG.
- 500k / 1M control belum jalan lagi. Jangan dakwa PASS 500k / 1M sebelum ulang.

### Siri 4 - Semakan log lepas 300k ujian (04/12/2026 01:xx MYT)

Semakan: tools/cg.py errors + status, sqlite COUNT cg_errors / cg_debug, ls DB.
Keputusan: No OPEN errors. cg_errors 0, cg_debug 0. DB 484K, tidak melambung.
Status: CG v3.0.0 OK, 510 files, 70.315 / 200 GB. Latency P50 0.8ms, Waiting 0.
Maksud: 300k request (100k simulasi + 100k brutal + 100k control) lalu tanpa satu error dalaman CG. Debug 0 sebab debug=false senyap.
Balloon 8 / 8 workers masa semakan ialah pekerja masih panas lepas ujian, bukan error.

## Siri 4 - 500k + 1M x simulasi / brutal / control - 04/12/2026 - PASS 6-6

- Date: 04/12/2026 02:07 - 03:15 MYT, sequential auto, Terminal 2
- Total: 4,500,000 requests, success 4,500,000, fail 0, timeout 0
- 500k simulasi: 407s, retry 205331, max 18 - PASS
- 500k brutal: 496s, retry 324872, max 25 - PASS
- 500k control: 535s, retry 1724959, max 72, ports 25045 distinct, reuse max 52 - PASS
- 1M simulasi: 759s, retry 312288, max 15 - PASS
- 1M brutal: 859s, retry 654802, max 25 - PASS
- 1M control: 1019s, retry 3591764, max 75, ports 26338 distinct, reuse max 96 - PASS
- Post-test: No OPEN errors, CG v3.0.0 OK, DB 510 files 70.315/200 GB, 8/8 workers
- Note: control retry highest due to source-port reuse, but 0 fail proves queue does not reject, only slows down. ETA 1 hour estimate from v210 no longer applies to v300.

## 09/12/2026 - CG 3.1.0 - Brutal Test 10k x 3 - PASS

Version: 3.1.0
Tool: test/brutal/brutal-test.py - reused, no new test file in root
URL: http://127.0.0.1:8440/api/health
Pattern: random
Batch size: 10000
Results dir: test/brutal/results/v310/
Backup before test: db/central.db.bak-v310-10k-20261209

Build before test:
- scripts/dev.sh install - Build OK, Selftest OK, /api/health answered
- Dockerfile FROM python:3.12-slim, CG_VERSION=3.1.0
- tools/cg-log.py updated 1.1 to 3.1.0 - INTEGER ns only via time.time_ns(), added error_code, request_id, stack, endpoint, method, duration_ns, DB only, no jsonl
- cg-log test row verified: endpoint=/test, method=GET, error_code=TEST_OK, time_ns=1796745550167601005, then deleted, COUNT=0

### Set 1 - Simulasi 10k
Out: test/brutal/results/v310/report-v310-10000-random-simulasi.json
Command: python3 test/brutal/brutal-test.py --users 10000 --pattern random --mode simulasi --batch-size 10000 --url http://127.0.0.1:8440/api/health --out test/brutal/results/v310/report-v310-10000-random-simulasi.json
Result: success=10000 fail=0 timeout=0
Total retry=0 Max retry=0
Avg duration_ns=548870462 Min duration_ns=2398361 Max duration_ns=2183346851
Test duration_ns=3390527248
Error counts={'OK': 10000} Code counts={'200': 10000} Status counts={'success': 10000}
DB after: COUNT=0

### Set 2 - Brutal 10k
Out: test/brutal/results/v310/report-v310-10000-random-brutal.json
Command: python3 test/brutal/brutal-test.py --users 10000 --pattern random --mode brutal --url http://127.0.0.1:8440/api/health --out test/brutal/results/v310/report-v310-10000-random-brutal.json
Result: success=10000 fail=0 timeout=0
Total retry=0 Max retry=0
Avg duration_ns=569003977 Min duration_ns=2414480 Max duration_ns=2195438862
Test duration_ns=3379781202
Error counts={'OK': 10000} Code counts={'200': 10000} Status counts={'success': 10000}
DB after: COUNT=0

### Set 3 - Control 10k (custom source-port control)
Out: test/brutal/results/v310/report-v310-10000-random-control.json
Command: python3 test/brutal/brutal-test.py --users 10000 --pattern random --mode control --url http://127.0.0.1:8440/api/health --out test/brutal/results/v310/report-v310-10000-random-control.json --source-port-min 32768 --source-port-max 60999
Result: success=10000 fail=0 timeout=0
Total retry=4812 Max retry=9
Avg duration_ns=481639116 Min duration_ns=2272231 Max duration_ns=2594885433
Test duration_ns=3710494432
Error counts={'OK': 10000} Code counts={'200': 10000} Status counts={'success': 10000}
Source ports used: 10000 distinct, min reuse=1 max reuse=1
DB after: COUNT=0
Docker logs after: central-guardian web API on 0.0.0.0:8440 - only startup line, no ERROR

### DB errorlog check - opened, not only COUNT
Commands:
sqlite3 db/central.db "SELECT 'TOTAL=' || COUNT(*) || ' OPEN=' || COALESCE(SUM(CASE WHEN status='OPEN' THEN 1 ELSE 0 END),0) FROM cg_errors;"
sqlite3 db/central.db "SELECT status, COUNT(*) AS c FROM cg_errors GROUP BY status;"
sqlite3 db/central.db "SELECT id, time_ns, tool, level, status, error_code, endpoint, method, substr(message,1,100) FROM cg_errors ORDER BY id DESC LIMIT 10;"
Result: TOTAL=0 OPEN=0, GROUP BY empty, SELECT LIMIT 10 empty
Schema: 14 columns - id, time, tool, std, level, message, status, error_code, request_id, stack, time_ns, endpoint, method, duration_ns - plus 6 indexes on status, time, error_code, request_id, endpoint, status+error_code
DB file: 764K, Dec 8 23:59, mtime unchanged after 30000 requests - no DB write on success

### What broke
Nothing broke. No fail, no timeout, no new cg_errors in 30000 requests.

### What did NOT break
- HA rule: queue FIFO never drop. Slow OK, timeout / fail / rejected NOT OK - all 3 sets PASS
- /api/health and /health alias both answer 200, version 3.1.0
- BALLOON / FAIRSHARE queue held under burst, control mode retried 4812 times but all eventually succeeded
- cg-log.py 3.1.0 DB-only write works, endpoint / method / error_code / time_ns stored correctly
- Pool intact: files 1243, total_gb 73.855, cap_gb 200, cap_pct 36.9

### What is still 1 worker
CG 3.1.0 still 1 process, 1 HTTPServer, threads only. Not multi-process.
Evidence: Avg 481ms to 569ms, Max 2.1s to 2.5s - queueing delay, not failure.
Multi-process auto worker spawn is still NOT done, planned for v3 multi-worker mode.

### Conclusion
PASS. 30000 total, 0 fail, 0 timeout, DB TOTAL=0. Fix for /health alias and cg-log.py 3.1.0 verified by test.

## 09/12/2026 - CG 3.1.0 - Brutal Test 100k x 3 - PASS - Follow-up to 10k

Version: 3.1.0
Tool: test/brutal/brutal-test.py - reused, no new test file in root
URL: http://127.0.0.1:8440/api/health
Pattern: random
Batch size: 10000 for simulasi, brutal and control ignore batch-size for burst
Results dir: test/brutal/results/v310/
Backup before test: db/central.db.bak-v310-100k-20261209
Previous note in same file: 09/12/2026 - CG 3.1.0 - Brutal Test 10k x 3 - PASS

### Set 1 - Simulasi 100k
Out: test/brutal/results/v310/report-v310-100000-random-simulasi.json - 28M, Dec 9 00:26
Command: python3 test/brutal/brutal-test.py --users 100000 --pattern random --mode simulasi --batch-size 10000 --url http://127.0.0.1:8440/api/health --out test/brutal/results/v310/report-v310-100000-random-simulasi.json
Result: success=100000 fail=0 timeout=0
Total retry=45594 Max retry=24
Avg duration_ns=1813628122 Min duration_ns=1257805 Max duration_ns=27151875325
Test duration_ns=75492501392
Error counts={'OK': 100000} Code counts={'200': 100000} Status counts={'success': 100000}
DB after: TOTAL=0

### Set 2 - Brutal 100k
Out: test/brutal/results/v310/report-v310-100000-random-brutal.json - 28M, Dec 9 00:29
Command: python3 test/brutal/brutal-test.py --users 100000 --pattern random --mode brutal --url http://127.0.0.1:8440/api/health --out test/brutal/results/v310/report-v310-100000-random-brutal.json
Result: success=100000 fail=0 timeout=0
Total retry=54218 Max retry=17
Avg duration_ns=9684947749 Min duration_ns=3393606 Max duration_ns=135057486619
Test duration_ns=137820889199
Error counts={'OK': 100000} Code counts={'200': 100000} Status counts={'success': 100000}
DB after: TOTAL=0

### Set 3 - Control 100k (custom source-port control)
Out: test/brutal/results/v310/report-v310-100000-random-control.json - 29M, Dec 9 00:31
Command: python3 test/brutal/brutal-test.py --users 100000 --pattern random --mode control --url http://127.0.0.1:8440/api/health --out test/brutal/results/v310/report-v310-100000-random-control.json --source-port-min 32768 --source-port-max 60999
Result: success=100000 fail=0 timeout=0
Total retry=236528 Max retry=55
Avg duration_ns=10634196717 Min duration_ns=2354141 Max duration_ns=136959648531
Test duration_ns=139286042030
Error counts={'OK': 100000} Code counts={'200': 100000} Status counts={'success': 100000}
Source ports used: 22253 distinct, min reuse=1 max reuse=12
DB after: TOTAL=0
Docker logs after: central-guardian web API on 0.0.0.0:8440 - only startup line, no ERROR

### DB errorlog check - opened, not only COUNT
Commands:
sqlite3 db/central.db "SELECT 'TOTAL=' || COUNT(*) || ' OPEN=' || COALESCE(SUM(CASE WHEN status='OPEN' THEN 1 ELSE 0 END),0) FROM cg_errors;"
sqlite3 db/central.db "SELECT status, COUNT(*) AS c FROM cg_errors GROUP BY status;"
sqlite3 db/central.db "SELECT id, time_ns, tool, level, status, error_code, request_id, endpoint, method, duration_ns, substr(message,1,200), substr(stack,1,200) FROM cg_errors ORDER BY id DESC LIMIT 20;"
Result: TOTAL=0 OPEN=0, GROUP BY empty, SELECT LIMIT 20 empty
Schema: 14 columns - id, time, tool, std, level, message, status, error_code, request_id, stack, time_ns, endpoint, method, duration_ns - plus 6 indexes on status, time, error_code, request_id, endpoint, status+error_code
DB file: 764K, Dec 8 23:59, mtime unchanged after 300000 requests - no DB write on success
Reports total: 28M + 28M + 29M = 85M in test/brutal/results/v310/

### Time correction
Earlier estimate for 100k was 2 minutes total based on 10k at 3.4s per set. Actual: 75.4s + 137.8s + 139.2s = 351.4s = 5.9 minutes total. Still not 30 minutes. Queue delay grows non-linearly with load on 1 worker.

### What broke
Nothing broke. No fail, no timeout, no new cg_errors in 300000 requests.

### What did NOT break
- HA rule: queue FIFO never drop. Slow OK, timeout / fail / rejected NOT OK - all 3 sets PASS
- /api/health answers 200 for all 300000 requests
- BALLOON / FAIRSHARE held queue under heavy burst. Control mode retried 236528 times, max retry 55 per request, but all eventually succeeded - retry logic works, not dropping
- cg-log.py 3.1.0 DB-only write still clean, no spurious error rows from health checks
- Pool intact: files 1243, total_gb 73.855, cap_gb 200, cap_pct 36.9

### What is still 1 worker - stronger evidence at 100k
CG 3.1.0 still 1 process, 1 HTTPServer, threads only. Not multi-process.
Evidence vs 10k:
- 10k Avg 481ms to 569ms, Max 2.1s to 2.5s, Retry 0 to 4812
- 100k Avg 1.81s to 10.63s, Max 27.1s to 136.9s, Retry 45594 to 236528
Queue delay and retry count grow sharply with load. This is queueing, not failure.
Multi-process auto worker spawn is still NOT done, planned for v3 multi-worker mode.

### Conclusion
PASS. 300000 total in this round, 330000 total with 10k round, 0 fail, 0 timeout, DB TOTAL=0. CG 3.1.0 verified at 100k for health-only load. Next stress level 500k / 1M not run in this round to keep time short for same-day fix.

## 09/12/2026 - CG 3.1.0 rebuild 2 in 1 - Brutal / Simulasi / Control 10k - PASS

Version: 3.1.0 rebuild selepas patch dev.sh 2 in 1
Build: ./scripts/dev.sh install - Service central-guardian image=central-guardian container=central-guardian port=8440, Build OK, Start via DC central, Selftest OK /api/health version 3.1.0
Patch dev.sh: default auto-detect dari nama folder - kalau folder central-guardian default central-guardian:8440, kalau projek lain default c-service:8000. Sebelum patch, dev.sh default c-service:8000 walau jalan kat central-guardian.
Dockerfile: COPY core/ /app/core/ ada dalam build log [6/12]
Backup: db/central.db.bak-brutal-v310, docs/BRUTAL-TEST.md.bak.20261209-before-v310
Tool: test/brutal/brutal-test.py - URL http://127.0.0.1:8440/api/health

### Balloon + Fairshare sebelum test
docker logs: central-guardian web API on 0.0.0.0:8440 - tiada No module named core
/api/balloon: current 1, total_max 8, normal_workers 7, grow_queue 5, grow_seconds 2.0, shrink_seconds 30.0
/api/fairshare: total_workers 1, active_clients 1, fair_limit_per_client 1, waiting_small 0, waiting_big 0

### Set 1 - Brutal same 10k
Command: python3 test/brutal/brutal-test.py --users 10000 --pattern same
Result: success=10000 fail=0 timeout=0, Total retry=0 Max retry=0
Avg duration_ns=529894505 Min=2373628 Max=2139468704 Test duration_ns=3363427203
Report: test/brutal/results/v210/report-10000-same-brutal.json

### Set 2 - Brutal random 10k
Command: python3 test/brutal/brutal-test.py --users 10000 --pattern random
Result: success=10000 fail=0 timeout=0, Total retry=0 Max retry=0
Avg duration_ns=562697571 Min=3951596 Max=2197067384 Test duration_ns=3369146796
Report: test/brutal/results/v210/report-10000-random-brutal.json

### Set 3 - Simulasi same 10k
Command: python3 test/brutal/brutal-test.py --users 10000 --pattern same --mode simulasi
Result: success=10000 fail=0 timeout=0, Total retry=0 Max retry=0
Avg duration_ns=539273004 Min=2608287 Max=2173221295 Test duration_ns=3328566925
Report: test/brutal/results/v210/report-10000-same-simulasi.json

### Set 4 - Control same 10k (custom = control env)
Command: python3 test/brutal/brutal-test.py --users 10000 --pattern same --mode control
Result: success=10000 fail=0 timeout=0, Total retry=3229 Max retry=8
Avg duration_ns=455889173 Min=2706636 Max=2506621995 Test duration_ns=3380000351
Source ports used: 10000 distinct, min reuse=1 max reuse=1
Report: test/brutal/results/v210/report-10000-same-control.json

### Balloon lepas test
/api/balloon masih current 1, last_change 1796751029.0394208 tidak berubah.
Sebab: brutal-test.py hanya hentam /api/health, bukan /api/fetch. Health tidak masuk queue balloon, jadi balloon tidak kembang. Bukan salah balloon. Untuk uji balloon betul-betul kena test fetch.

### DB errorlog
sqlite3 db/central.db SELECT COUNT(*) FROM cg_errors; = 0 lepas 40000 requests (4 x 10000). Bersih.

### What broke
Nothing broke. 40000 total, 0 fail, 0 timeout, 0 cg_errors.

### What did NOT break
- dev.sh 2 in 1: dry-run dan install sekarang betul-betul bina central-guardian:8440, bukan c-service:8000 lagi
- core/ masuk image, tiada No module named core
- Balloon mula 1 bukan 8, fairshare jawab JSON
- HA queue: health 40000 semua 200

### Conclusion
PASS. Image baru 3.1.0 rebuild 2 in 1 sah untuk health load 10k x 4. Balloon fetch load belum diuji - perlu test fetch berasingan.

## 09/12/2026 - CG 3.1.0 - Balloon tolerant fix + live test PASS

Punca asal: core/balloon.py update() reset _queue_high_since = 0 terus bila 1 sample low.
Health habis dalam ms, ada gap low sekejap antara wave, timer 2s tak pernah cukup.
Bukti: simulasi update(10) berturut-turut PASS 1->2->1, tapi live 50 serentak 5s kekal 1.

Fix: core/balloon.py tambah _queue_low_since.
- Kalau queue >= 5, clear low_since, kumpul high_since macam biasa.
- Kalau queue < 5, baru reset high_since kalau low tahan >= 0.5s, bukan 1 sample low terus reset.
Backup: core/balloon.py.bak.20261209-before-tolerant
Rebuild: ./scripts/dev.sh install - Build OK, Start via DC central, Selftest OK version 3.1.0

### Simulasi tolerant (host)
Corak: 0.4s high (update 10), 0.1s low (update 0), ulang 3s.
Result: start 1 -> lepas corak 3s current 2 (jangka 2) -> lepas kosong 31s current 1 (jangka 1) PASS

### Live test (container baru)
Tool: 50 thread serentak hentam /api/health selama 5s, poll /api/balloon tiap 0.5s, lepas tu poll tiap 5s selama 35s, lepas tu sleep 30s + curl balloon.
Result load:
 t=0.0s 1, t=0.5s 1, t=1.0s 1, t=1.5s 1, t=2.0s 2, t=2.5s 2, t=3.0s 2, t=3.5s 2, t=4.0s 3, t=4.5s 3
Result shrink:
 t+5s 3, t+10s 3, t+15s 3, t+20s 3, t+25s 3, t+30s 2, t+35s 2, lepas sleep 30s lagi current 1, last_change 1796752482.600105
Maksud: kembang 1 demi 1 (1->2->3), kecut 1 demi 1 tiap 30s (3->2->1). Tak burst, tak drop.

### DB errorlog
Lepas live test, COUNT 1 - id 32 NOT_FOUND /api/fetch GET OPEN - dari probe curl GET /api/fetch kita sendiri masa cari route fetch, bukan dari balloon.
Padam: DELETE FROM cg_errors WHERE id=32; COUNT balik 0. Bersih.

### Conclusion
PASS. Balloon live dah sah berkesan untuk health load. Fairshare masih jawab JSON, belum diuji beban fetch berasingan.
