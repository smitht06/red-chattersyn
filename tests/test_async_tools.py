"""core.async_tools: background tasks and rate limits."""

import asyncio
import gc
import time

from chattersyn.core import async_tools as tasks
from chattersyn.core.async_tools import MinInterval, TokenBucket

# -- Background jobs finish or stop at quit (app-lifecycle): PRF-41, PRF-42. -------------


async def test_job_nothing_refers_to_finishes():
    """PRF-41: a spawned job survives garbage collection and finishes."""
    done = []
    gate = asyncio.Event()

    async def job():
        await gate.wait()
        done.append(True)

    tasks.spawn(job())  # nothing keeps the task
    await asyncio.sleep(0)
    gc.collect()
    gate.set()
    for _ in range(5):
        await asyncio.sleep(0)
    assert done == [True]
    assert not tasks.running()


async def test_cancel_all_stops_waiting_jobs():
    """PRF-42."""
    never = asyncio.Event()
    started = []

    async def job():
        started.append(True)
        await never.wait()

    task = tasks.spawn(job())
    await asyncio.sleep(0)
    await tasks.cancel_all()
    assert started and task.cancelled()
    assert not tasks.running()


# -- test_ratelimit ----------------------------------------------------------------------


def test_bucket_initial_and_exhaustion():
    bucket = TokenBucket(20, 20 / 30)
    assert bucket.try_acquire(20)
    assert not bucket.try_acquire(1)


def test_bucket_refills():
    bucket = TokenBucket(1, 1.0)
    bucket.try_acquire(1)
    bucket._last -= 1.5  # simulate 1.5s of refill
    assert bucket.try_acquire(1)


async def test_acquire_waits_for_refill():
    bucket = TokenBucket(1, 2.0)  # 1 token per 0.5s
    bucket.try_acquire(1)
    start = time.monotonic()
    await asyncio.wait_for(bucket.acquire(1), timeout=1.0)
    assert time.monotonic() - start >= 0.45


async def test_min_interval_spacing():
    interval = MinInterval(0.1)
    await interval.wait()
    start = time.monotonic()
    await interval.wait()
    assert time.monotonic() - start >= 0.09
