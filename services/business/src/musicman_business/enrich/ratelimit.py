"""Process-wide rate limiting for external APIs (MusicBrainz 1/s, AcoustID 3/s)."""
import asyncio
import time


class RateLimiter:
    def __init__(self, rate_per_sec: float, clock=time.monotonic, sleep=asyncio.sleep):
        self.interval = 1.0 / rate_per_sec
        self.clock = clock
        self.sleep = sleep
        self._next = 0.0
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            now = self.clock()
            if now < self._next:
                await self.sleep(self._next - now)
                now = self.clock()
            self._next = max(now, self._next) + self.interval


MB_RATE = 1.0
ACOUSTID_RATE = 3.0
