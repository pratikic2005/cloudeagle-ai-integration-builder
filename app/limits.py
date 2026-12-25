"""Server-wide cap on live model calls, shared by every visitor session.

Protects the Gemini quota on a hosted deployment. Sliding window, in memory.
"""
from __future__ import annotations

import threading
import time
from collections import deque


class LiveQuota:
    def __init__(self, per_hour: int, *, clock=time.monotonic):
        self.per_hour = per_hour          # 0 = unlimited
        self._clock = clock
        self._starts: deque[float] = deque()
        self._lock = threading.Lock()

    def _trim(self, now: float) -> None:
        while self._starts and now - self._starts[0] >= 3600:
            self._starts.popleft()

    def take(self) -> bool:
        """Reserve one live generation. False means the hourly cap is reached and nothing was reserved."""
        with self._lock:
            now = self._clock()
            self._trim(now)
            if self.per_hour and len(self._starts) >= self.per_hour:
                return False
            self._starts.append(now)
            return True

    def refund(self) -> None:
        """Give back the most recent reservation (the call was refused before the model produced anything)."""
        with self._lock:
            if self._starts:
                self._starts.pop()

    def retry_in_s(self) -> int:
        with self._lock:
            now = self._clock()
            self._trim(now)
            return int(3600 - (now - self._starts[0])) + 1 if self._starts else 0

    def snapshot(self) -> dict:
        with self._lock:
            self._trim(self._clock())
            used = len(self._starts)
        return {"limit": self.per_hour, "used": used, "remaining": None if not self.per_hour else max(0, self.per_hour - used)}
