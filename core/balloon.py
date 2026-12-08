#!/usr/bin/env python3
"""CG Balloon Worker - dynamic worker pool for v300.

English only in code, comments, logs.
Chat with the owner is Malay, code is English.

Rules:
    1. Start with 1 worker only.
    2. Grow 1 by 1, slowly, only when web queue is long.
    3. Shrink 1 by 1, slowly, only after web queue is empty for 30 seconds.
    4. Never close a worker while web queue has 1 request or more.
    5. Never burst - never open all workers at once.
    6. Never drop a request. Slow is OK, timeout or fail is NOT OK.
    7. One reserved newcomer worker is never touched by brutal load.
    8. Total balloon = N + 1, where N is normal workers, +1 is newcomer worker.
    9. Auto formula: Total max = threads - reserve, N = Total max - 1.
    10. Example: 12 threads, reserve 4, Total max 8, N 7, balloon 7 + 1 = 8.
    11. Reserve default is 4: 1 OS + 1 Docker + 1 DB pool + 1 emergency.
    12. Reserve value is configurable in config. Manual override is supported.
    13. This file only decides how many workers are allowed. It does not
        serve HTTP. Wiring to web/api.py is a separate step.
"""

from __future__ import annotations

import os
import threading
import time

def balloon_limits(total_threads: int, reserve: int = 4) -> dict:
    """Compute balloon limits from total threads and reserve.

    Returns dict with total_max, normal_workers N, and balloon_total.
    Total max is never below 2, so balloon always has at least 1 + 1.
    """
    try:
        total_threads = int(total_threads)
    except Exception:
        total_threads = 1
    try:
        reserve = int(reserve)
    except Exception:
        reserve = 4
    if total_threads < 1:
        total_threads = 1
    if reserve < 0:
        reserve = 0
    total_max = total_threads - reserve
    if total_max < 2:
        total_max = 2
    normal_workers = total_max - 1
    if normal_workers < 1:
        normal_workers = 1
    balloon_total = normal_workers + 1
    return {
        "total_threads": total_threads,
        "reserve": reserve,
        "total_max": total_max,
        "normal_workers": normal_workers,
        "balloon_total": balloon_total,
    }

def balloon_limits_from_config(cfg: dict) -> dict:
    """Read balloon settings from CG config dict. Never crash on bad config."""
    try:
        cfg = cfg or {}
        balloon_cfg = cfg.get("balloon", {}) or {}
        mode = str(balloon_cfg.get("max_mode", "auto")).lower()
        reserve = int(balloon_cfg.get("reserve_threads", 4))
        if mode == "manual":
            manual_max = int(balloon_cfg.get("max_manual", 8))
            if manual_max < 2:
                manual_max = 2
            normal_workers = manual_max - 1
            return {
                "mode": "manual",
                "total_threads": 0,
                "reserve": reserve,
                "total_max": manual_max,
                "normal_workers": normal_workers,
                "balloon_total": manual_max,
            }
        total_threads = int(os.cpu_count() or 1)
        limits = balloon_limits(total_threads, reserve)
        limits["mode"] = "auto"
        return limits
    except Exception:
        limits = balloon_limits(1, 4)
        limits["mode"] = "auto"
        return limits

class BalloonPool:
    """Decide how many workers are allowed right now. No HTTP logic here."""

    def __init__(self, total_max: int, grow_queue: int = 5, grow_seconds: float = 2.0, shrink_seconds: float = 30.0):
        if total_max < 2:
            total_max = 2
        self.total_max = int(total_max)
        self.grow_queue = int(grow_queue)
        self.grow_seconds = float(grow_seconds)
        self.shrink_seconds = float(shrink_seconds)
        self.current = 1
        self._lock = threading.Lock()
        self._queue_high_since = 0.0
        self._queue_low_since = 0.0
        self._queue_empty_since = time.time()
        self._last_change = time.time()

    def current_workers(self) -> int:
        """Return current allowed workers. Minimum 1, maximum total_max."""
        with self._lock:
            return int(self.current)

    def newcomer_reserved(self) -> bool:
        """Newcomer worker is always reserved. Never return False."""
        return True

    def update(self, queue_len: int) -> int:
        """Call this on every tick. Grow or shrink by at most 1 per call.

        queue_len is the number of web requests waiting right now.
        Returns the new current worker count.
        """
        now = time.time()
        try:
            queue_len = int(queue_len)
        except Exception:
            queue_len = 0
        if queue_len < 0:
            queue_len = 0
        with self._lock:
            # queue_len from api_handler is active_count - 1.
            # 1 means only current request thread, so treat <= 1 as empty.
            # Otherwise shrink never triggers because queue_len is never 0.
            if queue_len > 1:
                self._queue_empty_since = now
            if queue_len >= self.grow_queue:
                # Tolerant: brief low gap < 0.5s does not reset high timer.
                # Health requests are ms-fast, gap between waves resets 2s timer if strict.
                self._queue_low_since = 0.0
                if self._queue_high_since == 0.0:
                    self._queue_high_since = now
                if now - self._queue_high_since >= self.grow_seconds:
                    if self.current < self.total_max:
                        self.current += 1
                        self._last_change = now
                    self._queue_high_since = now
            else:
                # Only reset high timer if low persists >= 0.5s, not on 1 low sample.
                if self._queue_low_since == 0.0:
                    self._queue_low_since = now
                if now - self._queue_low_since >= 0.5:
                    self._queue_high_since = 0.0
            if queue_len <= 1:
                if now - self._queue_empty_since >= self.shrink_seconds:
                    if self.current > 1:
                        self.current -= 1
                        self._last_change = now
                        self._queue_empty_since = now
            return int(self.current)

    def status(self) -> dict:
        """Return balloon status for Web UI charts. No sensitive data."""
        with self._lock:
            return {
                "current": int(self.current),
                "total_max": int(self.total_max),
                "normal_workers": int(self.total_max - 1),
                "newcomer_reserved": True,
                "grow_queue": int(self.grow_queue),
                "grow_seconds": float(self.grow_seconds),
                "shrink_seconds": float(self.shrink_seconds),
                "last_change": float(self._last_change),
            }

if __name__ == "__main__":
    print("DO NOT run this file directly. Run web/api.py only.", flush=True)
    raise SystemExit(2)
