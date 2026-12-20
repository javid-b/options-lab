"""Token-bucket rate limiter with an optional daily cap (per provider)."""
from __future__ import annotations

import threading
import time
from datetime import date

from .base import RateLimited


class RateLimiter:
    def __init__(self, per_minute: float, per_day: int | None = None, max_wait: float = 3.0,
                 clock=time.monotonic, sleep=time.sleep):
        self.capacity = max(per_minute, 1.0)
        self.rate = per_minute / 60.0
        self.tokens = self.capacity
        self.per_day = per_day
        self.day = date.today()
        self.day_count = 0
        self.max_wait = max_wait
        self.clock = clock
        self.sleep = sleep
        self.last = clock()
        self.lock = threading.Lock()

    def _refill(self):
        now = self.clock()
        self.tokens = min(self.capacity, self.tokens + (now - self.last) * self.rate)
        self.last = now

    def acquire(self):
        with self.lock:
            if date.today() != self.day:
                self.day, self.day_count = date.today(), 0
            if self.per_day is not None and self.day_count >= self.per_day:
                raise RateLimited(f"daily request cap of {self.per_day} reached")
            self._refill()
            if self.tokens < 1:
                wait = (1 - self.tokens) / self.rate
                if wait > self.max_wait:
                    raise RateLimited(f"rate limit: next request allowed in {wait:.1f}s")
                self.sleep(wait)
                self._refill()
            self.tokens -= 1
            self.day_count += 1

    def status(self):
        with self.lock:
            self._refill()
            return {"tokens": round(self.tokens, 2), "per_minute": self.capacity,
                    "per_day": self.per_day, "used_today": self.day_count}
