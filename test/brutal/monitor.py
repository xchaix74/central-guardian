#!/usr/bin/env python3
"""CG Brutal Monitor Task 6: 1 row per second, CSV for later graph in v3.
Columns: time, time_ns INTEGER, cpu_pct, mem_mb, mem_pct, sockets, container.
Usage: python3 test/brutal/monitor.py --out test/brutal/monitor-1000.csv --duration 120
English only in code, comments, logs. Timing INTEGER ns.
"""
import argparse, csv, pathlib, re, subprocess, time

def parse_mem(s):
    # "12.34MiB / 1GiB" -> (12.34, 1.2)
    try:
        used, total = s.split("/")
        def to_mb(x):
            x = x.strip()
            m = re.match(r"([0-9.]+)\s*(KiB|MiB|GiB|B)", x)
            if not m:
                return 0.0
            v = float(m.group(1))
            u = m.group(2)
            if u == "GiB":
                return v * 1024.0
            if u == "KiB":
                return v / 1024.0
            if u == "B":
                return v / 1024.0 / 1024.0
            return v
        um = to_mb(used)
        tm = to_mb(total)
        pct = (um / tm * 100.0) if tm else 0.0
        return um, pct
    except Exception:
        return 0.0, 0.0

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="test/brutal/monitor.csv")
    ap.add_argument("--container", default="central-guardian")
    ap.add_argument("--interval", type=float, default=1.0)
    ap.add_argument("--duration", type=float, default=0.0, help="0 = run until Ctrl-C")
    a = ap.parse_args()
    out = pathlib.Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    print(f"monitor start, writing to {out}", flush=True)
    start_ns = time.time_ns()
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["time", "time_ns", "cpu_pct", "mem_mb", "mem_pct", "sockets", "container"])
        while True:
            now_ns = time.time_ns()
            elapsed = (now_ns - start_ns) / 1_000_000_000.0
            if a.duration > 0 and elapsed >= a.duration:
                break
            cpu = 0.0
            mem_mb = 0.0
            mem_pct = 0.0
            try:
                r = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{.CPUPerc}} {{.MemUsage}}", a.container], capture_output=True, text=True, timeout=5)
                line = r.stdout.strip()
                m = re.match(r"([0-9.]+)%\s+(.+)", line)
                if m:
                    cpu = float(m.group(1))
                    mem_mb, mem_pct = parse_mem(m.group(2))
            except Exception as e:
                print(f"monitor docker stats error: {e}", flush=True)
            sockets = 0
            try:
                r2 = subprocess.run(["ss", "-tn", "state", "established", "dport", "=", "8440"], capture_output=True, text=True, timeout=5)
                sockets = max(0, len(r2.stdout.strip().splitlines()) - 1)
            except Exception:
                sockets = 0
            w.writerow([time.strftime("%d/%m/%Y %H:%M:%S MYT", time.localtime()), now_ns, cpu, round(mem_mb, 2), round(mem_pct, 2), sockets, a.container])
            f.flush()
            time.sleep(a.interval)
    print(f"monitor done, wrote {out}", flush=True)

if __name__ == "__main__":
    main()
