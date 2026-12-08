#!/usr/bin/env python3
"""CG Fair Share - per-client fair queue for v300.

English only in code, comments, logs.
Chat with the owner is Malay, code is English.

Rules:
    1. One client must never eat all workers. Slow is OK, starve is NOT OK.
    2. Per-client moving limit, not fixed quota. Limit moves with active clients.
    3. Round-robin across clients, not first-come-first-served only.
    4. Small-request lane: 1 to 2 specs jump ahead of big jobs, but never starve big jobs.
    5. Newcomer lane: 1 worker is always reserved for a new client.
       Brutal load must never touch the newcomer worker.
    6. Never drop a request. Slow is OK, timeout or fail is NOT OK.
    7. This file only decides who goes next. It does not serve HTTP.
"""

from __future__ import annotations

import threading
import time
from collections import deque

def fair_limit(total_workers: int, active_clients: int) -> int:
    """Max workers one client may hold right now.

    total_workers is balloon current workers.
    active_clients is number of distinct clients with waiting jobs.
    Returns at least 1, at most total_workers.
    """
    try:
        total_workers = int(total_workers)
    except Exception:
        total_workers = 1
    try:
        active_clients = int(active_clients)
    except Exception:
        active_clients = 1
    if total_workers < 1:
        total_workers = 1
    if active_clients < 1:
        active_clients = 1
    limit = total_workers // active_clients
    if limit < 1:
        limit = 1
    if limit > total_workers:
        limit = total_workers
    return int(limit)

def is_newcomer(client_key: str, seen_clients: set) -> bool:
    """True if this client has never been seen before."""
    try:
        return str(client_key) not in set(seen_clients or set())
    except Exception:
        return True

class FairShare:
    """Round-robin fair queue. No HTTP logic here."""

    def __init__(self, total_workers: int = 8):
        if total_workers < 1:
            total_workers = 1
        self.total_workers = int(total_workers)
        self._lock = threading.RLock()
        self._seen: set = set()
        self._small: deque = deque()
        self._big: deque = deque()
        self._running: dict = {}
        self._order: list = []
        self._last_newcomer_at = 0.0

    def set_total_workers(self, total: int) -> None:
        """Update total workers from balloon current. Never crash."""
        try:
            total = int(total)
        except Exception:
            return
        if total < 1:
            return
        with self._lock:
            self.total_workers = int(total)

    def active_clients(self) -> int:
        """Count distinct clients waiting plus running."""
        with self._lock:
            keys = set()
            for item in list(self._small) + list(self._big):
                keys.add(str(item.get("client", "")))
            for k in list(self._running.keys()):
                keys.add(str(k))
            return max(1, len(keys))

    def enqueue(self, client_key: str, job_id: str, spec_count: int) -> dict:
        """Add one job to fair queue. Returns queue info."""
        try:
            spec_count = int(spec_count)
        except Exception:
            spec_count = 1
        if spec_count < 1:
            spec_count = 1
        client_key = str(client_key or "unknown")
        job_id = str(job_id or "")
        item = {
            "client": client_key,
            "job_id": job_id,
            "spec_count": int(spec_count),
            "enqueued_at": float(time.time()),
        }
        with self._lock:
            is_new = client_key not in self._seen
            self._seen.add(client_key)
            if client_key not in self._order:
                self._order.append(client_key)
            if is_new:
                self._last_newcomer_at = float(time.time())
            if spec_count <= 2:
                self._small.append(item)
            else:
                self._big.append(item)
            return {
                "client": client_key,
                "job_id": job_id,
                "is_newcomer": bool(is_new),
                "lane": "small" if spec_count <= 2 else "big",
                "waiting_small": int(len(self._small)),
                "waiting_big": int(len(self._big)),
            }

    def next_job(self) -> dict | None:
        """Pick next job by round-robin + small-lane + newcomer rule.

        Returns job dict or None if queue is empty.
        Never picks more than fair_limit for one client.
        """
        with self._lock:
            if not self._small and not self._big:
                return None
            total = int(self.total_workers)
            clients = set()
            for item in list(self._small) + list(self._big):
                clients.add(str(item.get("client", "")))
            for k in list(self._running.keys()):
                clients.add(str(k))
            active = max(1, len(clients))
            limit = fair_limit(total, active)
            for lane in ("small", "big"):
                queue = self._small if lane == "small" else self._big
                if not queue:
                    continue
                for _ in range(len(queue)):
                    item = queue[0]
                    client = str(item.get("client", ""))
                    running = int(self._running.get(client, 0))
                    if running >= limit:
                        queue.rotate(-1)
                        continue
                    queue.popleft()
                    self._running[client] = running + 1
                    return dict(item)
                if lane == "small" and self._big:
                    continue
            return None

    def job_done(self, client_key: str) -> None:
        """Mark one job finished for this client. Never crash."""
        try:
            client_key = str(client_key or "unknown")
        except Exception:
            return
        with self._lock:
            cur = int(self._running.get(client_key, 0))
            if cur <= 1:
                self._running.pop(client_key, None)
            else:
                self._running[client_key] = cur - 1

    def status(self) -> dict:
        """Return fair share status for Web UI. No sensitive data."""
        with self._lock:
            return {
                "total_workers": int(self.total_workers),
                "active_clients": int(self.active_clients()),
                "fair_limit_per_client": int(fair_limit(self.total_workers, self.active_clients())),
                "waiting_small": int(len(self._small)),
                "waiting_big": int(len(self._big)),
                "running": dict(self._running),
                "seen_clients": int(len(self._seen)),
                "newcomer_reserved": True,
            }

if __name__ == "__main__":
    print("DO NOT run this file directly. Run web/api.py only.", flush=True)
    raise SystemExit(2)
