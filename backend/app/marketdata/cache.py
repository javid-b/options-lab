"""SQLite-backed response cache with per-entry TTL.

Expired entries are kept (not deleted) so they can be served as an explicitly
flagged *stale* fallback when every provider is unavailable.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path


class Cache:
    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.execute("CREATE TABLE IF NOT EXISTS md_cache (key TEXT PRIMARY KEY, payload TEXT,"
                           " created REAL, ttl REAL)")
        self._conn.commit()

    def get(self, key: str, allow_stale: bool = False):
        with self._lock:
            row = self._conn.execute("SELECT payload, created, ttl FROM md_cache WHERE key=?", (key,)).fetchone()
        if not row:
            return None
        payload, created, ttl = row
        fresh = (time.time() - created) <= ttl
        if not fresh and not allow_stale:
            return None
        return {"value": json.loads(payload), "created": created, "fresh": fresh}

    def set(self, key: str, value, ttl: float):
        with self._lock:
            self._conn.execute("INSERT OR REPLACE INTO md_cache VALUES (?,?,?,?)",
                               (key, json.dumps(value), time.time(), ttl))
            self._conn.commit()

    def clear(self):
        with self._lock:
            self._conn.execute("DELETE FROM md_cache")
            self._conn.commit()

    def stats(self):
        with self._lock:
            n = self._conn.execute("SELECT COUNT(*) FROM md_cache").fetchone()[0]
        return {"entries": n, "path": self.path}
