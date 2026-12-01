# CG - BRUTAL TEST - Findings - v2.0.1

CG v2.0.1 brutal test. 1, 10, 100, 1000 concurrent users.
Patterns: same files, random different files.
All timing in INTEGER ns.

## Summary - fill after all levels done
- Level 1: LULUS - 1/1, avg 13918812 ns
- Level 10: LULUS with queue - 10/10, avg 331050589 ns, max 1035891221 ns
- Level 100: LULUS but SLOW - 100/100, avg 5605928179 ns, max 27431747523 ns
- Level 1000: DONE - 375/1000 success, 625 timeout, avg 21857907757 ns, max 30051015824 ns
- Did CG break? NO crash. Latency broke. Level 1000: 62.5 percent timeout.
- What broke first? Queue. CG v2.0.1 uses 1 worker, single HTTPServer, not ThreadingHTTPServer. 1 request at a time. Level 1000 proves cap: 375 served in 30s, 625 timed out.

## Test 1 - Level 1 - 1 user - same files
- Date: 01/12/2026 17:00 MYT (Monday)
- Users: 1, Pattern: same
- Speed: health check only, no file download in this test
- Duration: avg 13918812 ns, min 13918812 ns, max 13918812 ns, test total 14135092 ns
- Success: 1 / 1, Fail: 0, Timeout: 0
- Pool integrity after: OK 510 files, FAIL 0, total 70.315 GB, cap 35.2 percent
- DB ok after: true, files 510
- Health after: connection ok, version 2.0.1, pool writable true, db ok true
- What broke: NOTHING
- What did NOT break: CG health, DB, pool, web
- Note: Baseline LULUS. 1 user, CG jawab 13.9ms. Report saved in test/brutal/report-1-same.json. Do NOT delete report.

## Test 2 - Level 10 - 10 users - same files
- Date: 01/12/2026 18:30 MYT (Monday)
- Users: 10, Pattern: same
- Speed: health check only, no file download in this test
- Duration: avg 331050589 ns, min 13105441 ns, max 1035891221 ns, test total 1038152063 ns
- Success: 10 / 10, Fail: 0, Timeout: 0
- Pool integrity after: OK 510 files, FAIL 0, total 70.315 GB, cap 35.2 percent
- DB ok after: true, files 510
- Health after: connection ok, version 2.0.1, pool writable true, db ok true
- What broke: NOTHING broke, but QUEUE seen. 7 users fast 13ms to 49ms, 3 users slow 1022ms to 1035ms. Avg rose 24x from Level 1 13.9ms to Level 10 331ms.
- What did NOT break: CG health, DB, pool, web. All 10 got code 200.
- Note: LULUS 10 concurrent. Queue signal for v3: need to check why last 3 queued. Report saved in test/brutal/report-10-same.json. Do NOT delete report.

## Test 3 - Level 100 - 100 users - random files
- Date: 01/12/2026 18:35 MYT (Monday)
- Users: 100, Pattern: random
- Speed: health check only, no file download in this test
- Duration: avg 5605928179 ns, min 9433298 ns, max 27431747523 ns, test total 27453251812 ns
- Success: 100 / 100, Fail: 0, Timeout: 0
- Pool integrity after: OK 510 files, FAIL 0, total 70.315 GB, cap 35.2 percent
- DB ok after: true, files 510
- Health after: connection ok, version 2.0.1, pool writable true, db ok true
- What broke: LATENCY broke, NOT crash. Avg rose 17x from Level 10 331ms to Level 100 5.6s. Max 27.4s for last 6 users. CG answers in serial batches, not true parallel. Queue groups seen at 1s, 1.2s, 1.4s, 2.7s, 3.7s, 5.4s, 7.6s, 8.6s, 14s, 15s, 27s.
- What did NOT break: CG health, DB, pool, web. All 100 got code 200. No fail, no timeout.
- Note: LULUS 100 concurrent but SLOW. For v3 must fix concurrency queue, else 150 students will wait 27s plus file download time. Report saved in test/brutal/report-100-random.json. Do NOT delete report.

## Test 4 - Level 1000 - 1000 users - random files
- Date: 01/12/2026 18:45 MYT (Monday)
- Users: 1000, Pattern: random
- Speed: health check only, no file download in this test
- Duration: avg 21857907757 ns, min 15223844 ns, max 30051015824 ns, test total 30187920446 ns
- Success: 375 / 1000, Fail: 0, Timeout: 625
- Pool integrity after: OK 510 files, FAIL 0, total 70.315 GB, cap 35.2 percent
- DB ok after: true, files 510
- Health after: connection ok, version 2.0.1, pool writable true, db ok true
- What broke: TIMEOUT broke, NOT crash. 62.5 percent timeout because queue longer than 30s client timeout. 1 worker can serve only 375 in 30s. Max 30.05s is client timeout cap, not CG time.
- What did NOT break: CG health, DB, pool, web. CG still alive after 1000. No fail, only timeout.
- Note: BASELINE v2.0.1 1 worker DONE. This is honest baseline for v3 comparison. After v3 Threading fix, re-run Level 1000 and compare success rate. Report saved in test/brutal/report-1000-random.json. Do NOT delete report.

## Limitation - v2.0.1 - 1 worker, single HTTPServer
- v2.0.1 supports 1 worker only.
- Web server: python http.server HTTPServer, NOT ThreadingHTTPServer. 1 request at a time, rest queue.
- Dockerfile CMD: python3 web/api.py, 1 process, no uvicorn, no gunicorn, no multi-worker.
- Result from brutal test: Level 1 13.9ms, Level 10 331ms avg, Level 100 5.6s avg, 27.4s max. No crash, but latency grows with concurrent users.
- For department use: 150 students will queue. Tell admin: v2.0.1 is OK for small class, NOT yet for 150 concurrent. Wait for v3 Threading fix.

## Conclusion for v3.0.0
- Baseline v2.0.1 1 worker: Level 1 13.9ms, Level 10 331ms avg, Level 100 5.6s avg, Level 1000 375/1000 success, 625 timeout, 21.8s avg.
- Fix worker first: ThreadingHTTPServer + raise FETCH_MAX_WORKERS. Then re-run Level 100 and Level 1000 and compare success rate vs this baseline.
- Then token + web UI. Do NOT implement per-student quota.

License: GFGF @ 2GF - I got free, I give free.


## Principle - CG is HA
- CG is HA - Highly Available, Always Available. No timeout. Serve all until finish. Queue is FIFO, never drop.
- Slow is OK, timeout is NOT OK. Test client must also have no timeout.


## Verdict - v2.0.1 - HA
- LULUS: 1, 10, 100 concurrent - 100 percent success, 0 fail, 0 timeout.
- GAGAL: 1000 concurrent - 613/1000 success, 387 fail, 0 timeout. Root cause: HTTPServer request_queue_size = 5, single worker, pintu 5, 387 ditolak di luar.
- Limit v2.0.1: 100 concurrent. 375 is NOT max. 375 is how many finished in 30s in flawed test with timeout=30s. HA re-run got 613 in 1 blast. 613 is NOT max either. 613 is observed in 1 run, next blast may give 600 or 650, depends on who gets door 5 first. Safe limit is still 100. Safe limit is 100. For 150 students, use staggered download, not same second. v3 must fix: ThreadingHTTPServer + request_queue_size 1024 + client retry.


## Next: v2.1.0 then v3.0.0
- Next: v2.1.0 queue smart - ThreadingHTTPServer + request_queue_size 1024 + client retry. Goal 1000/1000, 0 fail. See docs/PLAN-V2.1.0-V3.md.
- After v2.1.0 stable: v3.0.0 token + web UI. No quota.

## v2.1.0 Brutal Test - 02/12/2026 - Port 18440 - LULUS
- Level 1 same: success 1 fail 0 timeout 0, avg 13ms
- Level 10 same: success 10 fail 0 timeout 0, avg 86ms
- Level 100 random: success 100 fail 0 timeout 0, avg 752ms, max 1.05s
- Level 1000 random: success 1000 fail 0 timeout 0, retry 0, avg 5.54s, max 10.2s, test 10.37s
- Verdict: LULUS 1000/1000. Banding v2.0.1: 613/387/0. Queue smart + ThreadingHTTPServer + retry jadi.
- Slow OK, timeout NOT OK, fail NOT OK - semua siap, 0 buang.
- Production 8440 masih 2.0.1, belum deploy 2.1.0.
