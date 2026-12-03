# CG - BRUTAL TEST - GENERIC - HA - Highly Available, Always Available, NO timeout, serve all until finish
# Generic test for any CG version: v210, v300, vN. Version comes from CG itself, not from this test.
# Code in English, chat in BM.
# Timing: INTEGER ns only, NEVER float seconds.
# HA rule: queue FIFO never drop. Slow OK, timeout / fail / rejected NOT OK.
# Safe: this test only calls /api/health, it does NOT download pool files,
# it does NOT delete pool, it does NOT write to production DB.
# Modes:
#   brutal   - send all users at once, burst. Tests sudden pressure. Client may hit Errno 99 if one machine.
#   simulasi - send in waves of --batch-size, wait each wave. Tests total throughput. Tickets never run out.
#   control  - send all users at once, burst, but source port is controlled round-robin in --source-port-min..--source-port-max.
#              Uses raw socket + http.client with bind() to pick source port. Tests same burst with controlled source.
# Run v300 control: python3 test/brutal/brutal-test.py --users 100000 --pattern random --mode control --url http://127.0.0.1:8440/api/health --out test/brutal/results/v300/report-v300-100000-random-control.json --source-port-min 32768 --source-port-max 60999

import argparse
import http.client
import json
import os
import pathlib
import socket
import threading
import time
import urllib.parse
import urllib.request
import urllib.error

CG_HEALTH_URL = os.environ.get("CG_HEALTH_URL", "http://127.0.0.1:8440/api/health")
RETRY_WAIT_NS = 100000000
LOCK_PATH = pathlib.Path("test/brutal/.brutal.lock")
PROGRESS_EVERY = 5000

# Control mode source port allocator: round-robin, thread-safe.
# One shared counter, every request takes the next port in range, wraps around.
# This is the ONLY place that picks a source port in control mode.
class SourcePortAllocator:
    def __init__(self, min_port, max_port):
        self.min_port = min_port
        self.max_port = max_port
        self.next_port = min_port
        self.lock = threading.Lock()
    def next(self):
        with self.lock:
            port = self.next_port
            self.next_port = self.next_port + 1
            if self.next_port > self.max_port:
                self.next_port = self.min_port
            return port

def is_retryable_msg(msg):
    return ("Connection refused" in msg or "Connection reset" in msg or "[Errno 104]" in msg or "[Errno 111]" in msg or "[Errno 99]" in msg or "Cannot assign requested address" in msg or "Address already in use" in msg or "[Errno 98]" in msg or "Remote end closed" in msg)

def one_request(index, pattern, results, lock, url_base, counter):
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
            if is_retryable_msg(msg):
                retry_count = retry_count + 1
                time.sleep(RETRY_WAIT_NS / 1000000000)
                continue
            status = "fail"
            break
    end_ns = time.time_ns()
    duration_ns = end_ns - start_ns
    with lock:
        if results is not None:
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
                "source_port": 0,
            })
        counter["done"] = counter["done"] + 1
        if counter["done"] % PROGRESS_EVERY == 0:
            print("Progress: " + str(counter["done"]) + " done")
    return

def one_request_control(index, pattern, results, lock, url_base, counter, allocator, source_host):
    start_ns = time.time_ns()
    status = "fail"
    code = 0
    error_reason = ""
    retry_count = 0
    source_port = 0
    parsed = urllib.parse.urlparse(url_base)
    dest_host = parsed.hostname or "127.0.0.1"
    dest_port = parsed.port or 80
    path = parsed.path or "/"
    if pattern == "random":
        path = path + "?user=" + str(index)
    while True:
        sock = None
        conn = None
        try:
            source_port = allocator.next()
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((source_host, source_port))
            sock.settimeout(None)
            conn = http.client.HTTPConnection(dest_host, dest_port, timeout=None)
            conn.sock = sock
            conn.connect()
            conn.request("GET", path)
            resp = conn.getresponse()
            code = resp.status
            body = resp.read()
            if code == 200 and len(body) > 0:
                status = "success"
                error_reason = ""
                break
            status = "fail"
            error_reason = "HTTP code=" + str(code) + " body_len=" + str(len(body))
            break
        except http.client.HTTPException as e:
            msg = str(e)
            error_reason = type(e).__name__ + ": " + msg
            if is_retryable_msg(msg):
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
            if is_retryable_msg(msg):
                retry_count = retry_count + 1
                time.sleep(RETRY_WAIT_NS / 1000000000)
                continue
            status = "fail"
            break
        finally:
            try:
                if conn is not None:
                    conn.close()
            except Exception:
                pass
            try:
                if sock is not None:
                    sock.close()
            except Exception:
                pass
    end_ns = time.time_ns()
    duration_ns = end_ns - start_ns
    with lock:
        if results is not None:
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
                "source_port": source_port,
            })
        counter["done"] = counter["done"] + 1
        if counter["done"] % PROGRESS_EVERY == 0:
            print("Progress: " + str(counter["done"]) + " done")
    return

def run_wave(start_index, count, pattern, url_base, results, lock, counter):
    threads = []
    for i in range(start_index, start_index + count):
        t = threading.Thread(target=one_request, args=(i, pattern, results, lock, url_base, counter))
        threads.append(t)
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return

def run_wave_control(start_index, count, pattern, url_base, results, lock, counter, allocator, source_host):
    threads = []
    for i in range(start_index, start_index + count):
        t = threading.Thread(target=one_request_control, args=(i, pattern, results, lock, url_base, counter, allocator, source_host))
        threads.append(t)
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--users", type=int, default=1)
    parser.add_argument("--pattern", type=str, default="random", choices=["same", "random"])
    parser.add_argument("--mode", type=str, default="brutal", choices=["brutal", "simulasi", "control"])
    parser.add_argument("--batch-size", type=int, default=10000)
    parser.add_argument("--url", type=str, default=CG_HEALTH_URL)
    parser.add_argument("--out", type=str, default="")
    parser.add_argument("--summary-only", action="store_true")
    parser.add_argument("--source-port-min", type=int, default=32768)
    parser.add_argument("--source-port-max", type=int, default=60999)
    parser.add_argument("--source-host", type=str, default="127.0.0.1")
    args = parser.parse_args()
    if LOCK_PATH.exists():
        print("LOCKED: another brutal test is running. Lock: " + str(LOCK_PATH))
        print("Do NOT run 2 tests in parallel. Wait for the first to finish, then run again.")
        return
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOCK_PATH.write_text(str(time.time_ns()))
    try:
        users = args.users
        pattern = args.pattern
        mode = args.mode
        url_base = args.url
        print("CG brutal test: users=" + str(users) + " pattern=" + pattern + " mode=" + mode + " batch-size=" + str(args.batch_size))
        print("CG url: " + url_base)
        if mode == "control":
            print("Control source ports: " + args.source_host + ":" + str(args.source_port_min) + "-" + str(args.source_port_max) + " round-robin")
        print("Backup reminder: cp db/central.db db/central.db.bak-brutal before test")
        results = None
        if not args.summary_only:
            results = []
        lock = threading.Lock()
        counter = {"done": 0}
        test_start_ns = time.time_ns()
        if mode == "brutal":
            run_wave(0, users, pattern, url_base, results, lock, counter)
        elif mode == "control":
            allocator = SourcePortAllocator(args.source_port_min, args.source_port_max)
            run_wave_control(0, users, pattern, url_base, results, lock, counter, allocator, args.source_host)
        else:
            done_users = 0
            wave_no = 1
            while done_users < users:
                take = args.batch_size
                if done_users + take > users:
                    take = users - done_users
                print("Simulasi wave " + str(wave_no) + ": users " + str(done_users) + " to " + str(done_users + take - 1))
                run_wave(done_users, take, pattern, url_base, results, lock, counter)
                done_users = done_users + take
                wave_no = wave_no + 1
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
        error_counts = {}
        code_counts = {}
        status_counts = {}
        port_counts = {}
        if results is not None:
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
                st = str(r.get("status", "unknown"))
                status_counts[st] = status_counts.get(st, 0) + 1
                cd = str(r.get("code", 0))
                code_counts[cd] = code_counts.get(cd, 0) + 1
                er = str(r.get("error_reason", "") or "")
                if er == "":
                    er = "OK"
                error_counts[er] = error_counts.get(er, 0) + 1
                sp = r.get("source_port", 0)
                if sp:
                    port_counts[str(sp)] = port_counts.get(str(sp), 0) + 1
        else:
            success = counter["done"]
            fail = 0
            timeout = 0
        avg_duration_ns = 0
        if results is not None and len(results) > 0:
            avg_duration_ns = total_duration_ns // len(results)
        report = {
            "users": users,
            "pattern": pattern,
            "mode": mode,
            "batch_size": args.batch_size,
            "url": url_base,
            "source_port_min": args.source_port_min if mode == "control" else 0,
            "source_port_max": args.source_port_max if mode == "control" else 0,
            "source_host": args.source_host if mode == "control" else "",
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
            "error_counts": error_counts,
            "code_counts": code_counts,
            "status_counts": status_counts,
            "source_port_counts": port_counts,
        }
        if results is not None:
            report["results"] = results
        if args.out:
            out_path = pathlib.Path(args.out)
        else:
            out_path = pathlib.Path("test/brutal/results/v210/report-" + str(users) + "-" + pattern + "-" + mode + ".json")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2))
        print("Done: success=" + str(success) + " fail=" + str(fail) + " timeout=" + str(timeout))
        print("Total retry=" + str(total_retry) + " Max retry=" + str(max_retry))
        print("Avg duration_ns=" + str(avg_duration_ns))
        print("Min duration_ns=" + str(min_duration_ns))
        print("Max duration_ns=" + str(max_duration_ns))
        print("Error counts=" + str(error_counts))
        print("Code counts=" + str(code_counts))
        print("Status counts=" + str(status_counts))
        if mode == "control":
            print("Source ports used: " + str(len(port_counts)) + " distinct, min reuse=" + str(min(port_counts.values()) if port_counts else 0) + " max reuse=" + str(max(port_counts.values()) if port_counts else 0))
        print("Test duration_ns=" + str(test_duration_ns))
        print("Report: " + str(out_path))
        print("Next: write note in docs/BRUTAL-TEST.md - if no note, test is NOT done.")
    finally:
        if LOCK_PATH.exists():
            LOCK_PATH.unlink()

if __name__ == "__main__":
    main()
