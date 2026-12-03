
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
