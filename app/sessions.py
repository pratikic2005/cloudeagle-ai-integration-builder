"""Per-visitor sessions, keyed by an unguessable cookie, so one visitor's reset or approval never touches another's.

In memory and single-process by design (the prototype keeps no database). Idle sessions expire; the oldest are
evicted when the cap is reached.
"""
from __future__ import annotations

import secrets
import threading
import time

from .state import Session

COOKIE = "ib_sid"


class SessionStore:
    def __init__(self, *, ttl_s: int, max_sessions: int, quota=None, clock=time.monotonic):
        self._ttl_s, self._max, self._quota, self._clock = ttl_s, max_sessions, quota, clock
        self._items: dict[str, tuple[Session, float]] = {}
        self._lock = threading.Lock()

    def get(self, sid: str | None) -> tuple[str, Session, bool]:
        """Return (sid, session, created). An unknown, expired or missing sid starts a fresh session."""
        with self._lock:
            now = self._clock()
            self._items = {k: v for k, v in self._items.items() if now - v[1] < self._ttl_s}
            if sid and sid in self._items:
                session = self._items[sid][0]
                self._items[sid] = (session, now)
                return sid, session, False
            while len(self._items) >= self._max:
                self._items.pop(min(self._items, key=lambda k: self._items[k][1]))
            sid = secrets.token_urlsafe(24)
            session = Session(quota=self._quota)
            self._items[sid] = (session, now)
            return sid, session, True

    def __len__(self) -> int:
        return len(self._items)
