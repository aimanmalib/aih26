"""Per-visitor and per-day run limits, kept in memory (one service instance; a restart resets them)."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable

HOUR = 3600.0
DAY = 86400.0


class RateLimiter:
    def __init__(self, per_ip_per_hour: int, per_day: int, clock: Callable[[], float] = time.time) -> None:
        self.per_ip_per_hour = per_ip_per_hour
        self.per_day = per_day
        self.clock = clock
        self._by_ip: dict[str, deque[float]] = defaultdict(deque)
        self._all: deque[float] = deque()
        self._lock = threading.Lock()

    def take(self, ip: str) -> tuple[bool, str, int]:
        """Count one run for `ip`. Returns (allowed, reason, retry_after_seconds)."""
        now = self.clock()
        with self._lock:
            mine = self._by_ip[ip]
            while mine and now - mine[0] >= HOUR:
                mine.popleft()
            while self._all and now - self._all[0] >= DAY:
                self._all.popleft()
            if len(self._all) >= self.per_day:
                return False, "daily", int(DAY - (now - self._all[0])) + 1
            if len(mine) >= self.per_ip_per_hour:
                return False, "visitor", int(HOUR - (now - mine[0])) + 1
            mine.append(now)
            self._all.append(now)
            return True, "", 0


class SpendMeter:
    """Model spend over the last 24 hours; public runs stop once it reaches the configured amount."""

    def __init__(self, per_day_usd: float, clock: Callable[[], float] = time.time) -> None:
        self.per_day_usd = per_day_usd
        self.clock = clock
        self._spent: deque[tuple[float, float]] = deque()
        self._lock = threading.Lock()

    def _drop_old(self, now: float) -> None:
        while self._spent and now - self._spent[0][0] >= DAY:
            self._spent.popleft()

    def add(self, cost_usd: float) -> None:
        with self._lock:
            self._spent.append((self.clock(), cost_usd))

    def spent(self) -> float:
        with self._lock:
            self._drop_old(self.clock())
            return sum(c for _, c in self._spent)

    def check(self) -> tuple[bool, int]:
        """(allowed, retry_after_seconds): refused while the last 24 hours reach the cap."""
        now = self.clock()
        with self._lock:
            self._drop_old(now)
            total = sum(c for _, c in self._spent)
            if total < self.per_day_usd:
                return True, 0
            # wait until enough of the oldest spend leaves the window
            for at, cost in self._spent:
                total -= cost
                if total < self.per_day_usd:
                    return False, int(DAY - (now - at)) + 1
            return False, int(DAY)
