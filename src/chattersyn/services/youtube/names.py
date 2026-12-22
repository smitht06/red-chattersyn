"""Display names for YouTube chat authors (gRPC carries only the channel id): a new
author's message waits FLUSH_DELAY so one channels.list call covers a burst; a failed
call shows the channel id instead of holding chat."""

from __future__ import annotations

import asyncio
import contextlib
import logging

from ...core.async_tools import bridge
from ...models import Message
from .api import YouTubeApi

log = logging.getLogger(__name__)

FLUSH_DELAY = 0.3  # seconds to batch pending ids into one channels.list call
BATCH = 50  # channels.list id limit
FETCH_TIMEOUT = 5.0


class YouTubeNames:
    def __init__(self, api: YouTubeApi) -> None:
        self._api = api
        self._cache: dict[str, str] = {}
        self._pending: dict[str, list[Message]] = {}
        self._task: asyncio.Task | None = None

    def cached(self, channel_id: str) -> str | None:
        return self._cache.get(channel_id)

    def hold(self, msg: Message) -> None:
        """Defer emitting `msg` until its author's name is resolved."""
        cid = msg.author.user_id
        self._pending.setdefault(cid, []).append(msg)
        if self._task is None:
            self._task = asyncio.ensure_future(self._flush())

    async def _flush(self) -> None:
        try:
            await asyncio.sleep(FLUSH_DELAY)
            batch, self._pending = self._pending, {}
            if batch:
                await self._resolve(batch)
        finally:
            self._task = None
            if self._pending:  # holds arrived mid-flush: run again for them
                self._task = asyncio.ensure_future(self._flush())

    async def _resolve(self, batch: dict[str, list[Message]]) -> None:
        names: dict[str, str] = {}
        pool = await self._api.read_pool()
        if pool is not None and not self._api.quota.exhausted(pool):
            uncached = [cid for cid in batch if cid not in self._cache]
            for start in range(0, len(uncached), BATCH):
                chunk = uncached[start:start + BATCH]
                try:
                    names.update(
                        await asyncio.wait_for(
                            self._api.channels_names(chunk), timeout=FETCH_TIMEOUT))
                except Exception as exc:
                    log.warning("YouTube display-name fetch failed: %s", exc)
        self._cache.update(names)
        for cid, messages in batch.items():
            name = self._cache.get(cid)
            for msg in messages:
                if name:
                    msg.author.name = name
                bridge.message.emit(msg)

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
