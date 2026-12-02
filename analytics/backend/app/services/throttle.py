"""Small in-memory rate limits (security review S8/S9): sign-in starts per client IP, the SQL console and exports per
person. Kept in the server process's memory, which is enough for one server: with WEB_CONCURRENCY processes each
counts on its own, so the real ceiling is the limit times the number of processes. (The assistants' question limits
are separate and counted from the audit log: services/rate_limit.py.)"""
from __future__ import annotations

import threading
import time
from collections import deque


class Limiter:
    """At most `limit` hits per key in a sliding window of `window` seconds."""

    def __init__(self, window: float = 60.0, max_keys: int = 10_000):
        self.window = window
        self.max_keys = max_keys
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int) -> float:
        """Record a hit. Returns 0 when allowed, else the seconds to wait. A limit of 0 or less means no limit."""
        if limit <= 0:
            return 0.0
        now = time.monotonic()
        with self._lock:
            q = self._hits.get(key)
            if q is None:
                if len(self._hits) >= self.max_keys:
                    self._prune(now)
                q = self._hits[key] = deque()
            while q and q[0] <= now - self.window:
                q.popleft()
            if len(q) >= limit:
                return max(1.0, q[0] + self.window - now)
            q.append(now)
            return 0.0

    def _prune(self, now: float) -> None:
        for k in [k for k, q in self._hits.items() if not q or q[-1] <= now - self.window]:
            del self._hits[k]
        if len(self._hits) >= self.max_keys:   # still full: forget the oldest half rather than grow without bound
            for k in list(self._hits)[: self.max_keys // 2]:
                del self._hits[k]

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


login = Limiter()
sql = Limiter()
export = Limiter()


def reset_all() -> None:
    for lim in (login, sql, export):
        lim.reset()
