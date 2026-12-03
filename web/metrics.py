#!/usr/bin/env python3
"""CG Live Metrics - P50 / P90 / P99 for v300 Web UI.

English only in code, comments, logs.
Chat with the owner is Malay, code is English.

Rules:
    1. In-memory only. No new file, no DB write, no log write.
    2. Keep last 1000 request durations only. Old samples drop.
    3. Percentile is real, not average. P50 is median, P90 is 90th,
       P99 is 99th. Average alone hides brutal bimodal delay.
    4. Never store token, path, IP, or spec. Duration + endpoint only.
    5. Never crash. Bad input is ignored.
"""

from __future__ import annotations

import threading
import time
from collections import deque

MAX_SAMPLES = 1000

_lock = threading.Lock()
_samples: deque = deque(maxlen=MAX_SAMPLES)
_started_at = float(time.time())

def record(duration_ms: float, endpoint: str = "") -> None:
    """Record one request duration in ms. Never crash."""
    try:
        d = float(duration_ms)
    except Exception:
        return
    if d < 0:
        return
    if d > 3600000:
        return
    try:
        ep = str(endpoint or "")[:64]
    except Exception:
        ep = ""
    with _lock:
        _samples.append({"ms": float(d), "endpoint": ep, "at": float(time.time())})

def _percentile(sorted_vals: list, pct: float) -> float:
    """Return percentile from already sorted list. Never crash."""
    if not sorted_vals:
        return 0.0
    try:
        pct = float(pct)
    except Exception:
        pct = 50.0
    if pct < 0:
        pct = 0.0
    if pct > 100:
        pct = 100.0
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = (pct / 100.0) * (len(sorted_vals) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return float(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac)

def status() -> dict:
    """Return live metrics for Web UI charts. No sensitive data."""
    with _lock:
        vals = sorted([float(s["ms"]) for s in list(_samples)])
        count = len(vals)
        by_endpoint: dict = {}
        for s in list(_samples):
            ep = str(s.get("endpoint") or "other")
            by_endpoint.setdefault(ep, []).append(float(s["ms"]))
    if count == 0:
        return {
            "samples": 0,
            "avg_ms": 0.0,
            "p50_ms": 0.0,
            "p90_ms": 0.0,
            "p99_ms": 0.0,
            "min_ms": 0.0,
            "max_ms": 0.0,
            "uptime_sec": float(time.time() - _started_at),
            "by_endpoint": {},
        }
    total = sum(vals)
    ep_out: dict = {}
    for ep, arr in by_endpoint.items():
        arr_sorted = sorted(arr)
        ep_out[ep] = {
            "samples": int(len(arr_sorted)),
            "p50_ms": round(_percentile(arr_sorted, 50), 1),
            "p90_ms": round(_percentile(arr_sorted, 90), 1),
            "p99_ms": round(_percentile(arr_sorted, 99), 1),
        }
    return {
        "samples": int(count),
        "avg_ms": round(total / count, 1),
        "p50_ms": round(_percentile(vals, 50), 1),
        "p90_ms": round(_percentile(vals, 90), 1),
        "p99_ms": round(_percentile(vals, 99), 1),
        "min_ms": round(float(vals[0]), 1),
        "max_ms": round(float(vals[-1]), 1),
        "uptime_sec": round(float(time.time() - _started_at), 1),
        "by_endpoint": ep_out,
    }

if __name__ == "__main__":
    print("DO NOT run this file directly. Run web/api.py only.", flush=True)
    raise SystemExit(2)
