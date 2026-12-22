"""Async plumbing: the `bridge` signal bus from services to the UI, background jobs
kept alive until they end (spawn), and the rate limiters for chat sending."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Coroutine
from typing import Any

from PySide6.QtCore import QObject, Signal


class Bridge(QObject):
    message = Signal(object)  # Message from any platform
    event = Signal(object)  # ClearChat | ClearMsg | RoomState | Names
    connection_state = Signal(object)  # dict(platform, channel_id, state, detail)
    send_result = Signal(object)  # SendResult
    image_ready = Signal(str)  # image url now available
    auth_state = Signal(str, bool, str)  # platform, ok, detail


bridge = Bridge()


_running: set[asyncio.Future] = set()


def spawn(coro: Coroutine[Any, Any, Any] | asyncio.Future) -> asyncio.Future:
    """Run `coro` in the background, holding a strong reference until it ends
    (asyncio keeps only a weak one, so an unreferenced task can vanish mid-flight)."""
    task = asyncio.ensure_future(coro)
    _running.add(task)
    task.add_done_callback(_running.discard)
    return task


def running() -> list[asyncio.Future]:
    return [task for task in _running if not task.done()]


async def cancel_all() -> None:
    pending = running()
    for task in pending:
        task.cancel()
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)


class TokenBucket:
    """Classic token bucket; `acquire` awaits until tokens are available."""

    def __init__(self, capacity: float, refill_per_sec: float):
        self.capacity = float(capacity)
        self.refill_per_sec = float(refill_per_sec)
        self.tokens = float(capacity)
        self._last = time.monotonic()
        self._waiters: list[asyncio.Future] = []

    def _refill(self) -> None:
        now = time.monotonic()
        self.tokens = min(self.capacity, self.tokens + (now - self._last) * self.refill_per_sec)
        self._last = now

    def try_acquire(self, n: float = 1.0) -> bool:
        self._refill()
        if self.tokens >= n:
            self.tokens -= n
            return True
        return False

    def available(self) -> float:
        self._refill()
        return self.tokens

    def seconds_until(self, n: float = 1.0) -> float:
        self._refill()
        if self.tokens >= n:
            return 0.0
        return (n - self.tokens) / self.refill_per_sec

    async def acquire(self, n: float = 1.0) -> None:
        while True:
            if self.try_acquire(n):
                return
            await asyncio.sleep(min(0.25, self.seconds_until(n)))


class MinInterval:
    """Enforces a minimum spacing between operations (e.g. 1.1 s per send)."""

    def __init__(self, interval: float):
        self.interval = float(interval)
        self._last = 0.0

    async def wait(self) -> None:
        now = time.monotonic()
        remaining = self._last + self.interval - now
        if remaining > 0:
            await asyncio.sleep(remaining)
        self._last = time.monotonic()
