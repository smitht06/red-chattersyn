"""One watched YouTube target and its loops: resolve it, read its chat while live, and
otherwise wait for the next check (next_check_at), which depends on the target, the
stream's state, scheduled starts and whether the tab is on screen."""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import enum
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from ...core.async_tools import bridge
from ...models import Message, Platform
from .api import QUOTA, YoutubeApiError
from .mapper import map_item
from .quota import Pool, _PoolTimer, _QuotaWait
from .reader import GrpcReader, ReadQuotaExceeded, ReadRefused, RestReader, StreamEnded
from .resolver import (
    Resolution,
    ResolveState,
    _parse_dt,
    like_count,
    parse_target,
)
from .schedule import WatchKind, next_check_at

log = logging.getLogger(__name__)

BACKOFF_BASE = 1.0
BACKOFF_CAP = 30.0
RE_RESOLVE_INTERVAL = 60.0  # retry after a failed check (error, auth required)
UPCOMING_RE_RESOLVE = 30.0  # live but no chat id yet
STREAM_STATS_INTERVAL = 120.0  # videos.list refresh while live (1 quota unit)
SLEEP_CHUNK = 60.0  # longest single sleep before the wall clock is read again
ON_SCREEN_RECHECK_AGE = dt.timedelta(seconds=60)  # coming on screen checks at once past this
_KINDS = {"video": WatchKind.VIDEO, "handle": WatchKind.CHANNEL,
          "channel": WatchKind.CHANNEL, "mine": WatchKind.MINE}


def _utc_now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _is_mine_target(target: str) -> bool:
    """True for MINE_TARGET — the signed-in user's own broadcast."""
    parsed = parse_target(target)
    return parsed is not None and parsed[0] == "mine"


def _watch_kind(target: str) -> WatchKind:
    """Unrecognised targets act as videos: their NOT_FOUND ends the watch."""
    parsed = parse_target(target)
    return _KINDS[parsed[0]] if parsed is not None else WatchKind.VIDEO


class WatchState(enum.Enum):
    RESOLVING = "resolving"
    LIVE = "live"
    UPCOMING = "upcoming"
    OFFLINE = "offline"
    ENDED = "ended"
    NOT_FOUND = "not_found"
    UNAVAILABLE = "unavailable"  # ended/disabled/forbidden
    QUOTA_EXHAUSTED = "quota_exhausted"
    AUTH_REQUIRED = "auth_required"


@dataclass
class YoutubeState:
    """Emitted on bridge.event; tabs key on watch_key and live_chat_id."""

    watch_key: str
    state: WatchState
    video_id: str | None = None
    live_chat_id: str | None = None
    channel_id: str | None = None  # the stream's channel (moderation owner check)
    title: str = ""
    channel_title: str = ""
    viewers: int = 0
    started_at: dt.datetime | None = None
    detail: str = ""
    resume_at: dt.datetime | None = None  # with QUOTA_EXHAUSTED: when the wait ends
    quota_pool: Pool | None = None  # with QUOTA_EXHAUSTED: the pool the tab waits for
    # With QUOTA_EXHAUSTED: a shared-pool run-out under the built-in Google client.
    shared_limit: bool = False
    likes: int | None = None  # statistics.likeCount (None when not reported)
    category_id: str = ""  # snippet.categoryId ("" when unknown)
    scheduled_start: dt.datetime | None = None  # with UPCOMING


@dataclass
class Watch:
    target: str
    watch_key: str
    stopped: bool = False
    task: asyncio.Task | None = None
    video_id: str | None = None
    live_chat_id: str | None = None
    channel_id: str | None = None  # the stream's channel (moderation owner check)
    read_page_token: str | None = None
    chat_ended: bool = False
    backoff: float = BACKOFF_BASE
    first_item_at: float | None = None  # for stable-connection backoff reset
    grpc_failures: int = 0  # consecutive; >=3 switches this watch to REST
    detail: str = ""
    title: str = ""
    channel_title: str = ""
    viewers: int = 0
    started_at: dt.datetime | None = None
    likes: int | None = None
    category_id: str = ""
    use_signin: bool = False  # key refused for this live chat: read it with the sign-in
    kind: WatchKind = field(init=False)  # follows target (see watch())
    on_screen: bool = True
    last_check: dt.datetime | None = None
    offline_since: dt.datetime = field(default_factory=_utc_now)  # watch start / live last seen
    deep: bool = True  # next resolve scans the channel's uploads in full
    last_state: ResolveState | None = None  # of the last successful resolve
    check_now: bool = False  # came on screen with a stale last check
    credentials_wait: bool = False  # paused for credentials: a new key or sign-in ends it
    next_check: dt.datetime | None = None  # the due time being waited for
    wake: asyncio.Event = field(default_factory=asyncio.Event, repr=False)

    def __post_init__(self) -> None:
        self.kind = _watch_kind(self.target)


class WatchLoops:
    """The per-watch loops of YouTubeService, mixed into it (`self` is the service). Waits
    are cut into SLEEP_CHUNK pieces: asyncio's monotonic clock stops while the computer
    sleeps, so the wall clock is read again."""

    async def _watch_loop(self, watch_key: str, watch: Watch) -> None:
        while not watch.stopped:
            try:
                if not await self._watch_iteration(watch_key, watch):
                    return  # terminal state — this watch is done
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # never let a watch task die silently
                log.warning("watch %s crashed: %s", watch.target, exc)
                watch.detail = str(exc)
                self._emit(watch_key, WatchState.RESOLVING, detail=str(exc))
                self._checked(watch)  # a failed check still counts: no retry at once
                await self._wait_seconds(watch, RE_RESOLVE_INTERVAL)

    async def _watch_iteration(self, watch_key: str, watch: Watch) -> bool:
        """One resolve -> read cycle, then the wait for the next check.
        False = terminal, stop watching."""
        pool = await self._blocked_pool(watch)
        if pool is not None:
            # Used up elsewhere, or before this tab opened: wait without a call.
            await self._quota_wait(watch_key, watch, pool)
            return True
        try:
            resolution = await self.resolver.resolve(watch.target, deep=watch.deep)
        except YoutubeApiError as exc:
            self._checked(watch)
            if exc.is_quota:
                # The API marks the pool itself; marking again is a no-op
                # (and covers a quota error that did not come through it).
                pool = await self.api.read_pool(
                    signin=watch.kind is WatchKind.MINE) or Pool.SHARED
                self.quota.mark_exhausted(pool)
                await self._quota_wait(watch_key, watch, pool)
                return True
            if exc.is_unauthenticated:
                # OAuth-only paths (mine=true, REST chat) with no/bad token:
                # surface a visible state instead of looping "resolving…".
                log.warning("resolve %s unauthenticated: %s", watch.target, exc)
                self._emit(watch_key, WatchState.AUTH_REQUIRED, detail=self._auth_detail(
                    "connect a Google account to watch your stream"))
                await self._credentials_wait(watch)
                return True
            log.warning("resolve %s failed: %s", watch.target, exc)
            self._emit(watch_key, WatchState.RESOLVING, detail=str(exc))
            await self._wait_seconds(watch, RE_RESOLVE_INTERVAL)
            return True

        watch.deep = False
        # Found after NOT_FOUND = the watch starts afresh (offline window too).
        found_again = (watch.last_state is ResolveState.NOT_FOUND
                       and resolution.state is not ResolveState.NOT_FOUND)
        watch.last_state = resolution.state
        self._checked(watch, restart_offline=found_again
                      or resolution.state is ResolveState.LIVE)
        same_video = resolution.video_id == watch.video_id
        watch.video_id = resolution.video_id
        if resolution.live_chat_id != watch.live_chat_id:
            watch.use_signin = False  # the sign-in fallback was for that chat only
        watch.live_chat_id = resolution.live_chat_id
        watch.channel_id = resolution.channel_id
        watch.title = resolution.title
        watch.channel_title = resolution.channel_title
        watch.viewers = resolution.viewers
        watch.started_at = resolution.started_at
        watch.likes = resolution.likes
        # A new broadcast must not keep the previous one's category (the Stream tab's
        # liveBroadcasts read has none).
        watch.category_id = resolution.category_id or (watch.category_id if same_video else "")
        self._emit_resolution(watch_key, resolution)

        if resolution.state is ResolveState.LIVE and not resolution.resolved:
            # Live but activeLiveChatId missing — it can lag a moment behind
            # the broadcast state; re-resolve instead of stopping the watch.
            await self._wait_seconds(watch, UPCOMING_RE_RESOLVE)
            return True

        state = resolution.state
        if resolution.resolved:
            try:
                outcome = await self._read_until_end(watch_key, watch)
            except _QuotaWait as hit:
                self._checked(watch, restart_offline=True)
                await self._quota_wait(watch_key, watch, hit.pool)
                return True
            # The stream was live until now: the offline rhythm starts afresh.
            self._checked(watch, restart_offline=True)
            if outcome == "ended":
                # Always emit ENDED (the tab must drop its stale live_chat_id
                # and moderation state); channel targets then keep watching.
                self._emit(watch_key, WatchState.ENDED, detail=watch.detail)
                state = ResolveState.ENDED
            else:  # "unavailable"
                self._emit(watch_key, WatchState.UNAVAILABLE, detail=watch.detail)
                state = ResolveState.OFFLINE  # maybe a new stream later
            if watch.kind is WatchKind.VIDEO:
                return False  # a specific video whose chat is over: stop watching
            # The channel's chat is over: reset and watch for a new stream.
            self._reset_watch(watch)
        elif state in (ResolveState.ENDED, ResolveState.NOT_FOUND):
            if watch.kind is WatchKind.VIDEO:
                return False  # a specific video that ended: stop watching
            if state is ResolveState.NOT_FOUND:
                # Found again later = a fresh start: look it up and scan deep.
                self.resolver.forget(watch.target)
                watch.deep = True

        starts = resolution.scheduled_starts
        await self._wait_until(watch, lambda: next_check_at(
            watch.kind, state,
            last_check=watch.last_check,
            offline_since=watch.offline_since,
            scheduled_starts=starts,
            on_screen=watch.on_screen,
        ))
        return True

    async def _read_until_end(self, watch_key: str, watch: Watch) -> str:
        """Read until the chat ends, with reconnects and the REST fallback, while a stats
        task refreshes viewers and uptime (1 unit per ~2 minutes). Returns "ended" or
        "unavailable"; raises _QuotaWait when its pool is used up."""
        stop_event = asyncio.Event()
        stats_task = asyncio.ensure_future(self._stats_loop(watch_key, watch))
        try:
            return await self._read_loop(watch_key, watch, stop_event)
        finally:
            stats_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await stats_task

    async def _stats_loop(self, watch_key: str, watch: Watch) -> None:
        """Periodic videos.list refresh: pushes fresh LIVE emits so the tab's
        streamer bar tracks viewers/uptime while the chat is being read."""
        try:
            while not watch.stopped:
                await asyncio.sleep(STREAM_STATS_INTERVAL)
                if not watch.video_id:
                    continue
                try:
                    data = await self.api.videos(
                        watch.video_id,
                        signin=_is_mine_target(watch.target) or watch.use_signin)
                except YoutubeApiError as exc:
                    if exc.is_quota:
                        log.info("stats refresh stopped for %s: quota", watch.target)
                        return  # reading continues; stats are best-effort
                    log.warning("stats refresh failed for %s: %s", watch.target, exc)
                    continue
                if data is None or not data.get("items"):
                    continue
                details = data["items"][0].get("liveStreamingDetails", {}) or {}
                watch.viewers = int(details.get("concurrentViewers") or 0)
                watch.started_at = _parse_dt(details.get("actualStartTime"))
                item = data["items"][0]
                watch.likes = like_count(item)
                watch.category_id = ((item.get("snippet") or {}).get("categoryId")
                                     or watch.category_id)
                self._emit(watch_key, WatchState.LIVE,
                           video_id=watch.video_id,
                           live_chat_id=watch.live_chat_id,
                           channel_id=watch.channel_id,
                           title=watch.title,
                           channel_title=watch.channel_title,
                           viewers=watch.viewers,
                           started_at=watch.started_at,
                           likes=watch.likes,
                           category_id=watch.category_id)
        except asyncio.CancelledError:
            raise

    async def _read_loop(self, watch_key: str, watch: Watch,
                         stop_event: asyncio.Event) -> str:
        use_grpc = True  # gRPC primary; REST after repeated gRPC failures
        while not watch.stopped and not stop_event.is_set():
            if not self.can_read():
                self._emit(watch_key, WatchState.AUTH_REQUIRED, detail=self._auth_detail(
                    "connect a Google account or set an API key to read chat"))
                await self._credentials_wait(watch)
                continue
            self._emit(watch_key, WatchState.LIVE,
                       video_id=watch.video_id, live_chat_id=watch.live_chat_id,
                       channel_id=watch.channel_id,
                       title=watch.title, channel_title=watch.channel_title,
                       viewers=watch.viewers, started_at=watch.started_at,
                       likes=watch.likes, category_id=watch.category_id)
            try:
                if use_grpc:
                    # streamList bills 5 units per (re)connection.
                    metadata, pool = await self._grpc_metadata(watch)
                    if self.quota.exhausted(pool):
                        # Used up elsewhere: no (re)connection on this pool.
                        raise ReadQuotaExceeded("daily YouTube quota used up")
                    self.quota.charge(QUOTA["list"], pool)

                    async def get_metadata(metadata=metadata):
                        return metadata

                    reader = GrpcReader(self._grpc_channel, get_metadata)
                    token, offline = await reader.read(
                        watch.live_chat_id, watch.read_page_token,
                        self._on_item(watch, stop_event), stop_event=stop_event)
                    watch.read_page_token = token
                    watch.grpc_failures = 0
                    if offline:
                        self._system_row(watch, "Stream went offline")
                else:
                    reader = RestReader(self.api)
                    token = await reader.read(
                        watch.live_chat_id, watch.read_page_token,
                        self._on_item(watch, stop_event), stop_event=stop_event)
                    if token is not None:
                        watch.read_page_token = token  # resume mid-chat, not from the start
                    watch.grpc_failures = 0  # REST works — fresh gRPC chance next cycle
                if watch.chat_ended or watch.stopped:
                    return "ended"
                # Server EOF: reconnect from the saved token after a backoff.
                # A connection that stayed up 30s resets the backoff (stable).
                self._stable_reset(watch)
                await self._backoff_sleep(watch)
                continue
            except StreamEnded as exc:
                watch.detail = str(exc)
                return "unavailable"
            except ReadRefused as exc:
                if pool is Pool.APP_STORE and exc.key_invalid:
                    # The built-in key itself is bad: no more reads with it until
                    # a restart; the top of the loop pauses (or uses own credentials).
                    self.api.builtin_key_problem = exc.reason
                    continue
                if pool is not Pool.KEY:
                    # The sign-in itself was refused: retrying the same
                    # request would loop and burn shared quota.
                    watch.detail = str(exc)
                    return "unavailable"
                if exc.key_invalid:
                    self.api.key_problem = exc.reason
                    continue  # signed in: retry at once with Bearer; else the
                    # top of the loop reports AUTH_REQUIRED
                if self.tokens is not None:
                    watch.use_signin = True
                    continue
                watch.detail = str(exc)
                return "unavailable"
            except ReadQuotaExceeded:
                self.quota.mark_exhausted(pool)
                raise _QuotaWait(pool) from None
            except YoutubeApiError as exc:
                if exc.is_quota:
                    self.quota.mark_exhausted(Pool.SHARED)  # REST chat = sign-in only
                    raise _QuotaWait(Pool.SHARED) from None
                if exc.is_chat_unavailable:
                    watch.detail = str(exc)
                    return "unavailable"
                log.warning("youtube rest read error: %s", exc)
                use_grpc = True  # REST failed; try gRPC next cycle
                await self._backoff_sleep(watch)
                continue
            except Exception as exc:
                if isinstance(exc, asyncio.CancelledError):
                    raise
                log.warning("youtube read transient error: %s", exc)
                if use_grpc:
                    watch.grpc_failures += 1
                    # REST live chat is OAuth-only, so API-key users keep
                    # retrying gRPC; OAuth users fall back after 3 failures.
                    if watch.grpc_failures >= 3 and self.tokens is not None:
                        log.warning("gRPC read failing repeatedly — switching to REST")
                        use_grpc = False
                await self._backoff_sleep(watch)
                continue
        return "ended"

    def _reset_watch(self, watch: Watch) -> None:
        """Clear per-stream state so a channel target can re-resolve afresh."""
        watch.chat_ended = False
        watch.live_chat_id = None
        watch.use_signin = False  # the key may read the next chat
        watch.channel_id = None
        watch.read_page_token = None
        watch.backoff = BACKOFF_BASE
        watch.grpc_failures = 0
        watch.first_item_at = None
        watch.detail = ""

    def _stable_reset(self, watch: Watch) -> None:
        if watch.first_item_at is not None and time.monotonic() - watch.first_item_at >= 30:
            watch.backoff = BACKOFF_BASE
        watch.first_item_at = None

    async def _grpc_metadata(
        self, watch: Watch
    ) -> tuple[tuple[tuple[str, str], ...], Pool]:
        """Credential for one stream connection and the pool it is billed to."""
        # Refresh in case the token expired mid-watch; fall back to the key.
        if self.auth.configured():
            self.tokens = await self.auth.ensure_valid()
        has_token = self.tokens is not None and bool(self.tokens.token)
        signin = _is_mine_target(watch.target) or watch.use_signin
        if has_token and (signin or not self.api.has_usable_key()):
            return (("authorization", f"Bearer {self.tokens.token}"),), Pool.SHARED
        if self._api_key and self.api.has_usable_key():
            return (("x-goog-api-key", self._api_key),), Pool.KEY
        if not has_token and not signin:
            builtin = self.api.usable_builtin_key()
            if builtin:
                return (("x-goog-api-key", builtin),), Pool.APP_STORE
        return (), Pool.SHARED

    def _on_item(self, watch: Watch, stop_event: asyncio.Event):
        def on_item(item: dict) -> None:
            if watch.stopped or stop_event.is_set():
                return
            if watch.first_item_at is None:
                watch.first_item_at = time.monotonic()
            msg = map_item(item)
            if watch.video_id:
                # stable identity for logging/search — live_chat_id is per-stream
                msg.extra.setdefault("video_id", watch.video_id)
            author = msg.author
            if author is not None and author.user_id and author.name == author.user_id:
                # gRPC items have no authorDetails: the mapper named this author
                # after the channel id. Swap in the display name when known;
                # otherwise hold the message briefly for the names resolver.
                name = self.names.cached(author.user_id)
                if name:
                    author.name = name
                else:
                    self.names.hold(msg)
                    return
            if msg.extra.get("youtube_type") == "chatEndedEvent":
                watch.chat_ended = True
                stop_event.set()
            bridge.message.emit(msg)

        return on_item

    def _emit_resolution(self, watch_key: str, resolution: Resolution) -> None:
        state = {
            ResolveState.LIVE: WatchState.LIVE,
            ResolveState.UPCOMING: WatchState.UPCOMING,
            ResolveState.OFFLINE: WatchState.OFFLINE,
            ResolveState.ENDED: WatchState.ENDED,
            ResolveState.NOT_FOUND: WatchState.NOT_FOUND,
        }[resolution.state]
        self._emit(watch_key, state,
                   video_id=resolution.video_id,
                   live_chat_id=resolution.live_chat_id,
                   channel_id=resolution.channel_id,
                   title=resolution.title,
                   channel_title=resolution.channel_title,
                   viewers=resolution.viewers,
                   started_at=resolution.started_at,
                   likes=resolution.likes,
                   category_id=resolution.category_id or "",
                   scheduled_start=resolution.scheduled_start)

    def _emit(self, watch_key: str, state: WatchState, **kwargs) -> None:
        bridge.event.emit(YoutubeState(watch_key=watch_key, state=state, **kwargs))

    def _system_row(self, watch: Watch, text: str) -> None:
        bridge.message.emit(Message.system(
            Platform.YOUTUBE, watch.live_chat_id or watch.video_id or "",
            text, extra={"watch_key": watch.watch_key, "video_id": watch.video_id}))

    def _checked(self, watch: Watch, *, restart_offline: bool = False) -> None:
        """Record a check. restart_offline: the offline window counts from now
        (the stream was live until now, or the watch starts afresh)."""
        now = self._now()
        watch.last_check = now
        watch.check_now = False  # this check is the one asked for
        if restart_offline:
            watch.offline_since = now

    async def _wait_seconds(self, watch: Watch, seconds: float) -> None:
        due = self._now() + dt.timedelta(seconds=seconds)
        await self._wait_until(watch, lambda: due)

    async def _wait_until(
        self, watch: Watch | _PoolTimer, due: Callable[[], dt.datetime], *,
        quota_wait: bool = False, quota_pool: Pool | None = None,
    ) -> None:
        """Wait until `due()` by the wall clock; a wake recomputes it. A normal wait also
        ends when a check is asked for or a pool the watch needs runs out; a quota wait
        also ends after a wake once the watch stops needing `quota_pool`."""
        look = True  # a normal wait looks first and after each wake
        woken = False  # a quota wait looks after each wake only
        while not watch.stopped:
            watch.wake.clear()
            if not quota_wait:
                if watch.check_now:
                    return
                if look and await self._blocked_pool(watch) is not None:
                    return
            elif (quota_pool is not None and woken
                  and await self._blocked_pool(watch) is not quota_pool):
                return
            watch.next_check = due()
            left = (watch.next_check - self._now()).total_seconds()
            if left <= 0:
                return
            await self._nap(watch, min(left, SLEEP_CHUNK))
            look = woken = watch.wake.is_set()

    async def _nap(self, watch: Watch | _PoolTimer, seconds: float) -> None:
        """Sleep `seconds` or until the watch is woken."""
        try:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(watch.wake.wait(), seconds)
        except asyncio.CancelledError:
            watch.stopped = True
            raise

    async def _sleep(self, watch: Watch, seconds: float) -> None:
        try:
            await asyncio.sleep(seconds)
        except asyncio.CancelledError:
            watch.stopped = True
            raise

    async def _backoff_sleep(self, watch: Watch) -> None:
        await self._sleep(watch, watch.backoff)
        watch.backoff = min(watch.backoff * 2, BACKOFF_CAP)

    async def _credentials_wait(self, watch: Watch) -> None:
        """Wait before retrying without usable credentials; a saved API key or a
        completed sign-in ends the wait at once (_credentials_changed)."""
        watch.credentials_wait = True
        try:
            await self._wait_seconds(watch, RE_RESOLVE_INTERVAL)
        finally:
            watch.credentials_wait = False
            watch.check_now = False
