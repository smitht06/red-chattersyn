"""Background jobs (app-lifecycle): work started without waiting for it.

asyncio keeps only a weak reference to a task, so a job nothing else refers to
can be garbage-collected mid-flight. spawn() holds a strong reference until the
job is done; cancel_all() stops whatever still runs when ChatterSyn quits.
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any

_running: set[asyncio.Future] = set()


def spawn(coro: Coroutine[Any, Any, Any] | asyncio.Future) -> asyncio.Future:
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
