"""Background jobs finish or stop at quit (app-lifecycle): PRF-41, PRF-42."""

import asyncio
import gc

from chattersyn.core import tasks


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
