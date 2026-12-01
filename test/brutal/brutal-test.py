# CG - BRUTAL TEST - v2.1.0 - HA - Highly Available, Always Available, NO timeout, serve all until finish
# Test CG with 1, 10, 100, 1000 concurrent users.
# Code in English, chat in BM.
# Timing: INTEGER ns only, NEVER float seconds.
# Task 3 v2.1.0 - client retry: if door full, wait 100ms, retry until success.
# HA rule: queue FIFO never drop. Slow OK, timeout / fail / rejected NOT OK.
# Safe: this test only calls /api/health, it does NOT download pool files,
# it does NOT delete pool, it does NOT write to production DB.
# Run v2.1.0 test: python3 test/brutal/brutal-test.py --users 1 --pattern same --url http://127.0.0.1:18440/api/health
# Run production: python3 test/brutal/brutal-test.py --users 1 --pattern same --url http://127.0.0.1:8440/api/health

import argparse
import json
import os
import pathlib
import threading
import time
import urllib.request
import urllib.error

CG_HEALTH_URL = os.environ.get("CG_HEALTH_URL", "http://127.0.0.1:8440/api/health")
RETRY_WAIT_NS = 100000000

def one_request(index, pattern, results, lock, url_base):
    start_ns = time.time_ns()
    status = "fail"
    code = 0
    error_reason = ""
    retry_count = 0
    url = url_base
    if pattern == "random":
        url = url_base + "?user=" + str(index)
    while True:
        try:
            req = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(req, timeout=None) as resp:
                code = resp.status
                body = resp.read()
                if code == 200 and len(body) > 0:
                    status = "success"
                    error_reason = ""
                    break
                status = "fail"
                error_reason = "HTTP code=" + str(code) + " body_len=" + str(len(body))
                break
        except urllib.error.HTTPError as e:
            code = e.code
            error_reason = "HTTPError code=" + str(e.code) + " reason=" + str(e.reason)
            if e.code == 503 or e.code == 429 or e.code == 502 or e.code == 504:
                retry_count = retry_count + 1
                time.sleep(RETRY_WAIT_NS / 1000000000)
                continue
            status = "fail"
            break
        except Exception as e:
            msg = str(e)
            error_reason = type(e).__name__ + ": " + msg
            if "timed out" in msg.lower():
                status = "timeout"
                break
            if "Connection refused" in msg or "Connection reset" in msg or "[Errno 104]" in msg or "[Errno 111]" in msg or "Remote end closed" in msg:
                retry_count = retry_count + 1
                time.sleep(RETRY_WAIT_NS / 1000000000)
                continue
            status = "fail"
            break
    end_ns = time.time_ns()
    duration_ns = end_ns - start_ns
    with lock:
        results.append({
            "index": index,
            "pattern": pattern,
            "start_ns": start_ns,
            "end_ns": end_ns,
            "duration_ns": duration_ns,
            "status": status,
            "code": code,
            "error_reason": error_reason,
            "retry_count": retry_count,
        })

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--users", type=int, default=1)
    parser.add_argument("--pattern", type=str, default="same", choices=["same", "random"])
    parser.add_argument("--url", type=str, default=CG_HEALTH_URL)
    parser.add_argument("--out", type=str, default="")
    args = parser.parse_args()
    users = args.users
    pattern = args.pattern
    url_base = args.url
    print("CG brutal test: users=" + str(users) + " pattern=" + pattern)
    print("CG url: " + url_base)
    print("Backup reminder: cp db/central.db db/central.db.bak-brutal before test")
    results = []
    lock = threading.Lock()
    threads = []
    test_start_ns = time.time_ns()
    for i in range(users):
        t = threading.Thread(target=one_request, args=(i, pattern, results, lock, url_base))
        threads.append(t)
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    test_end_ns = time.time_ns()
    test_duration_ns = test_end_ns - test_start_ns
    success = 0
    fail = 0
    timeout = 0
    total_retry = 0
    max_retry = 0
    total_duration_ns = 0
    min_duration_ns = 0
    max_duration_ns = 0
    for r in results:
        if r["status"] == "success":
            success = success + 1
        elif r["status"] == "timeout":
            timeout = timeout + 1
        else:
            fail = fail + 1
        total_retry = total_retry + r.get("retry_count", 0)
        if r.get("retry_count", 0) > max_retry:
            max_retry = r.get("retry_count", 0)
        total_duration_ns = total_duration_ns + r["duration_ns"]
        if min_duration_ns == 0 or r["duration_ns"] < min_duration_ns:
            min_duration_ns = r["duration_ns"]
        if r["duration_ns"] > max_duration_ns:
            max_duration_ns = r["duration_ns"]
    avg_duration_ns = 0
    if len(results) > 0:
        avg_duration_ns = total_duration_ns // len(results)
    report = {
        "users": users,
        "pattern": pattern,
        "url": url_base,
        "test_start_ns": test_start_ns,
        "test_end_ns": test_end_ns,
        "test_duration_ns": test_duration_ns,
        "success": success,
        "fail": fail,
        "timeout": timeout,
        "total_retry": total_retry,
        "max_retry": max_retry,
        "avg_duration_ns": avg_duration_ns,
        "min_duration_ns": min_duration_ns,
        "max_duration_ns": max_duration_ns,
        "results": results,
    }
    if args.out:
        out_path = pathlib.Path(args.out)
    else:
        out_path = pathlib.Path("test/brutal/report-" + str(users) + "-" + pattern + ".json")
    out_path.write_text(json.dumps(report, indent=2))
    print("Done: success=" + str(success) + " fail=" + str(fail) + " timeout=" + str(timeout))
    print("Total retry=" + str(total_retry) + " Max retry=" + str(max_retry))
    print("Avg duration_ns=" + str(avg_duration_ns))
    print("Min duration_ns=" + str(min_duration_ns))
    print("Max duration_ns=" + str(max_duration_ns))
    print("Test duration_ns=" + str(test_duration_ns))
    print("Report: " + str(out_path))
    print("Next: write note in docs/BRUTAL-TEST.md - if no note, test is NOT done.")

if __name__ == "__main__":
    main()
