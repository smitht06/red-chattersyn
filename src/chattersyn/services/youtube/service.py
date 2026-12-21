"""YouTubeService: the app-facing bundle of YouTube auth, resolution, reading
and sending. One watch task per target (video URL/id or channel handle).

State machine per watch:
    resolving -> live (read loop) -> ended/unavailable
              -> upcoming/offline (re-check on the schedule) -> live | stays offline
              -> not_found (channel targets keep re-checking, deep scan when found)
              -> auth_required (no OAuth token; keeps re-checking)

While a watch is not live, schedule.next_check_at decides when it checks next
(it depends on the kind of target, the stream's state, scheduled starts and
whether the tab is on screen — set_on_screen). The wait wakes early on a
visibility change, and re-reads the wall clock at least every 60 s because
asyncio.sleep runs on the monotonic clock, which stops during system suspend.

The gRPC streamList reader is primary when an API key or OAuth token exists
(API key = read-only public chats, OAuth = everything); the REST reader is
the fallback (OAuth only).

Quota runs out per pool (quota.Pool: SHARED = the sign-in, KEY = the user's
own API key), app-wide. When a call reports a pool used up, every watch whose
calls use that pool waits for the reset at once (QUOTA_EXHAUSTED with
resume_at) and a watch started meanwhile waits without a call; watches on the
other pool go on. At the resume time a waiting watch starts afresh (a deep
first check). QuotaPoolState reports a pool running out and becoming usable.

gRPC items carry only the author's channel id; YouTubeNames resolves ids to
display names via batched channels.list calls (1 unit per 50 ids, cached for
the session) before the first message from each chatter is emitted.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import enum
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import grpc

from ...config.settings import Settings
from ...core.bus import bridge
from ...core.tasks import spawn
from ...edition import app_store_youtube_key, is_app_store
from ...models.message import Author, Message, Platform
from .api import QUOTA, QuotaTracker, YouTubeApi, YoutubeApiError
from .auth import YouTubeAuth, is_builtin_client_id
from .mapper import map_item
from .names import YouTubeNames
from .quota import Pool
from .reader import GrpcReader, ReadQuotaExceeded, ReadRefused, RestReader, StreamEnded
from .resolver import (
    LiveChatResolver,
    Resolution,
    ResolveState,
    _parse_dt,
    like_count,
    parse_target,
)
from .schedule import WatchKind, next_check_at
from .sender import YoutubeSender, YoutubeSendError

log = logging.getLogger(__name__)

# The YouTube status with neither a Google account nor an API key (first-run spec).
NO_ACCOUNT_HINT = "Connect your Google account to see YouTube chat here."
# The App Store build's built-in key was rejected: the tab text and the Settings note.
BUILTIN_KEY_PAUSED = "YouTube reading paused · add your own API key in Settings → Accounts"
BUILTIN_KEY_NOTE = ("ChatterSyn's YouTube key isn't working — add your own API key to "
                    "read YouTube chats")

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
class QuotaPoolState:
    """Emitted on bridge.event when a quota pool runs out (resume_at = when it
    is usable again) and once more with resume_at=None when it is. shared_limit:
    the run-out is the shared pool's under ChatterSyn's built-in Google client."""

    pool: Pool
    resume_at: dt.datetime | None
    shared_limit: bool = False


class _QuotaWait(Exception):
    """Chat reading stopped because `pool` is used up until its reset."""

    def __init__(self, pool: Pool):
        super().__init__(pool.value)
        self.pool = pool


@dataclass
class _PoolTimer:
    """Waits for one pool's reset (like a watch, chunked against the wall
    clock), so the reset is announced even when no watch waits for it."""

    watch_key: str  # "quota:<pool>" (log/test label)
    stopped: bool = False
    next_check: dt.datetime | None = None
    wake: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    task: asyncio.Task | None = field(default=None, repr=False)


@dataclass
class _Watch:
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


class YouTubeService:
    def __init__(
        self,
        settings: Settings,
        secrets,
        *,
        now: Callable[[], dt.datetime] = _utc_now,
    ) -> None:
        self._settings = settings
        self._now = now  # aware UTC; injected by tests
        # The API key lives in the keyring; migrate a legacy plain-text
        # settings.json value on first sight so it never sits on disk again.
        self._api_key = secrets.get("youtube_api_key") or ""
        if not self._api_key:
            legacy = settings.get("youtube.api_key", "") or ""
            if legacy:
                secrets.set("youtube_api_key", legacy)
                settings.set("youtube.api_key", "")
                settings.save()
                self._api_key = legacy
        self.auth = YouTubeAuth(settings, secrets)
        self.quota = QuotaTracker(now=self._now)
        self.quota.on_exhausted = self._on_pool_exhausted
        self._pool_resume: dict[Pool, dt.datetime] = {}  # reset not yet announced
        self._pool_timers: dict[Pool, _PoolTimer] = {}
        # The Google client the shared pool's latest run-out belongs to (None:
        # unknown); a sign-in with another client ends that run-out's wait.
        self._shared_run_out_client: str | None = None
        self._closed = False
        self.api = YouTubeApi(self.auth.access_token, self.quota,
                              get_key=lambda: self._api_key or None,
                              get_builtin_key=lambda: app_store_youtube_key() or None)
        self.resolver = LiveChatResolver(self.api)
        self.names = YouTubeNames(self.api)
        self.sender = YoutubeSender(
            self.api,
            block_urls=bool(settings.get("send.block_urls_for_youtube", True)),
        )
        self._grpc_channel = grpc.aio.secure_channel(
            "youtube.googleapis.com:443", grpc.ssl_channel_credentials())
        self._watches: dict[str, _Watch] = {}
        self.tokens = None  # Credentials once validated
        self._self_author: Author | None = None
        self._auth_connection = None

    # -- lifecycle ------------------------------------------------------------------

    async def start(self) -> None:
        # Keep self.tokens in sync with the auth layer: a cleared/expired
        # grant (auth_state) must not leave stale Credentials behind.
        self._auth_connection = bridge.auth_state.connect(self._on_auth_state)
        if is_app_store():
            # Its sign-in is own-client only for now: a built-in one is forgotten.
            self.auth.forget_builtin_grant()
        if self.auth.configured():
            self.tokens = await self.auth.ensure_valid()
            if self.tokens is not None:
                bridge.auth_state.emit("youtube", True, "connected")
                # Awaited: by the time start() returns the connected identity
                # (and therefore YouTube moderation ownership) is known, so
                # MainWindow can run its owner check deterministically instead
                # of racing the first LIVE event.
                await self.load_identity()
        # The App Store build reads public YouTube with its built-in key: no hint.
        if self.tokens is None and not self._api_key and not is_app_store():
            bridge.auth_state.emit("youtube", False, NO_ACCOUNT_HINT)

    def _on_auth_state(self, platform: str, ok: bool, detail: str) -> None:
        if platform != "youtube":
            return
        if not ok:
            self.tokens = None
            self._self_author = None
            return
        spawn(self._resync_tokens())

    async def _resync_tokens(self) -> None:
        tokens = await self.auth.ensure_valid()
        if tokens is not None and tokens is not self.tokens:
            self.tokens = tokens
            await self.load_identity()

    def self_author(self) -> Author | None:
        """The connected account's identity (for optimistic messages)."""
        return self._self_author

    def self_channel_id(self) -> str:
        """The connected account's own channel id ("" when unknown)."""
        return self._self_author.user_id if self._self_author else ""

    def owns_channel(self, channel_id: str) -> bool:
        """True when the connected account owns `channel_id` — YouTube's
        moderation precondition (docs/m4.md: server ban + local delete)."""
        own = self.self_channel_id()
        return bool(channel_id and own and own.lower() == channel_id.lower())

    async def load_identity(self) -> None:
        """One channels.list mine=true (1 unit) for the own display name/avatar."""
        try:
            data = await self.api.channels_mine()
            item = (data.get("items") or [None])[0]
            if item is None:
                return
            snippet = item.get("snippet", {})
            thumb = ((snippet.get("thumbnails") or {}).get("default") or {})
            self._self_author = Author(
                name=snippet.get("title", ""),
                login=(item.get("id") or "").lower(),
                user_id=item.get("id", ""),
                avatar_url=thumb.get("url", ""),
            )
        except Exception as exc:
            log.warning("YouTube identity fetch failed: %s", exc)

    async def stop(self) -> None:
        self._closed = True
        if self._auth_connection is not None:
            bridge.auth_state.disconnect(self._auth_connection)
            self._auth_connection = None
        timers = list(self._pool_timers.values())
        self._pool_timers.clear()
        for timer in timers:
            timer.stopped = True
            if timer.task is not None:
                timer.task.cancel()
        for timer in timers:
            if timer.task is not None:
                with contextlib.suppress(asyncio.CancelledError):
                    await timer.task
        for watch in self._watches.values():
            watch.stopped = True
            if watch.task is not None:
                watch.task.cancel()
        for watch in self._watches.values():
            if watch.task is not None:
                with contextlib.suppress(asyncio.CancelledError):
                    await watch.task
        self._watches.clear()
        await self.names.close()
        await self.api.close()
        await self.auth.close()
        await self._grpc_channel.close()

    # -- watching ---------------------------------------------------------------------

    def watch(self, target: str, watch_key: str) -> None:
        """Start resolving/reading `target` (video URL/id or channel handle)."""
        existing = self._watches.get(watch_key)
        if existing is not None:
            if target != existing.target:
                existing.target = target
                existing.kind = _watch_kind(target)
                existing.deep = True
            return
        watch = _Watch(target=target, watch_key=watch_key, offline_since=self._now())
        self._watches[watch_key] = watch
        watch.task = asyncio.ensure_future(self._watch_loop(watch_key, watch))

    def set_on_screen(self, watch_key: str, on_screen: bool) -> None:
        """Tell a watch whether its tab is on screen (selected, window not
        minimized). The next check moves to the last check plus the new
        interval; coming on screen checks at once when the last check is
        older than 60 s — for channel and video tabs only, and not while not
        found (the Stream tab and a not-found channel keep their rhythm on
        screen or not). Live chat reading is not affected."""
        watch = self._watches.get(watch_key)
        if watch is None:
            return
        coming_on = on_screen and not watch.on_screen
        watch.on_screen = on_screen
        if not on_screen:
            watch.check_now = False
        elif (coming_on and watch.kind is not WatchKind.MINE
              and watch.last_state is not ResolveState.NOT_FOUND
              and watch.last_check is not None
              and self._now() - watch.last_check > ON_SCREEN_RECHECK_AGE):
            watch.check_now = True
        watch.wake.set()

    def unwatch(self, watch_key: str) -> None:
        watch = self._watches.pop(watch_key, None)
        if watch is not None:
            watch.stopped = True
            if watch.task is not None:
                watch.task.cancel()
            # Drop the channel's cached scan unless another tab still watches it.
            parsed = parse_target(watch.target)
            if not any(parse_target(other.target) == parsed
                       for other in self._watches.values()):
                self.resolver.forget(watch.target)

    # -- sending -----------------------------------------------------------------------

    async def send(self, live_chat_id: str, text: str) -> dict:
        """Forward to the sender; raises YoutubeSendError."""
        if not self.tokens:
            raise YoutubeSendError("auth_required", "no Google account connected")
        return await self.sender.send(live_chat_id, text)

    def public_pool(self) -> Pool:
        """The pool a public read is charged to: the user's key pool when the
        key works, else the shared pool (or, in the App Store build without a
        sign-in, the App Store pool of its built-in key)."""
        if self.api.has_usable_key():
            return Pool.KEY
        if not self.tokens and self.api.has_usable_builtin_key():
            return Pool.APP_STORE
        return Pool.SHARED

    def pool_resume_at(self, pool: Pool) -> dt.datetime | None:
        """When a used-up `pool` is usable again; None while it is usable."""
        return self.quota.resume_at(pool) if self.quota.exhausted(pool) else None

    def shared_limit_reached(self) -> bool:
        """The shared pool is used up, and its run-out belongs to the built-in
        Google client (ChatterSyn's daily quota, shared by all its users)."""
        return (self.quota.exhausted(Pool.SHARED)
                and is_builtin_client_id(self._shared_run_out_client))

    def _sign_in_client(self) -> str | None:
        """The Google client the sign-in in use was granted to (its stored grant's
        client, which a saved but unfinished own client doesn't change); None without a
        sign-in. Never raises: a run-out records it inside mark_exhausted."""
        try:
            return getattr(self.tokens, "client_id", None) or None
        except Exception:
            log.exception("YouTube sign-in: reading its Google client failed")
            return None

    def sign_in_completed(self) -> None:
        """A Google sign-in completed. Reads paused by a rejected built-in key or
        waiting for the App Store pool go on with the sign-in at once. A shared-pool
        run-out under another Google client belongs to that client's project: its
        wait ends at once, and the shared pool's estimate starts again from 0."""
        self._credentials_changed()
        if not self.quota.exhausted(Pool.SHARED):
            return
        client = self._sign_in_client()
        if client is None or client == self._shared_run_out_client:
            return  # unknown, or the same client: keep the wait
        log.info("YouTube shared quota: signed in with another Google client, "
                 "the wait ends")
        self.quota.clear(Pool.SHARED)
        self._stop_pool_timer(Pool.SHARED)
        self._pool_resume.pop(Pool.SHARED, None)
        self._shared_run_out_client = None
        for watch in self._watches.values():
            watch.wake.set()
        bridge.event.emit(QuotaPoolState(Pool.SHARED, None))

    async def _credentials_wait(self, watch: _Watch) -> None:
        """Wait before retrying without usable credentials; a saved API key or a
        completed sign-in ends the wait at once (_credentials_changed)."""
        watch.credentials_wait = True
        try:
            await self._wait_seconds(watch, RE_RESOLVE_INTERVAL)
        finally:
            watch.credentials_wait = False
            watch.check_now = False

    def _credentials_changed(self) -> None:
        """A key was saved or a sign-in completed: watches paused for credentials
        retry at once, and every other watch re-looks at the pool it waits for."""
        for watch in self._watches.values():
            if watch.credentials_wait:
                watch.check_now = True
            watch.wake.set()

    def _auth_detail(self, default: str) -> str:
        """AUTH_REQUIRED's detail: the paused text once a rejected built-in key left
        nothing to read with, else `default`."""
        if self.api.builtin_key_problem and not self.can_read():
            return BUILTIN_KEY_PAUSED
        return default

    def can_read(self) -> bool:
        return bool(self.api.has_usable_key() or self.tokens
                    or self.api.has_usable_builtin_key())

    def set_api_key(self, value: str) -> None:
        """Live refresh after Settings accept (the key lives in the keyring).
        Wakes every watch: one waiting for a used-up pool its calls no longer
        need (e.g. a key added during a sign-in quota wait) goes on at once."""
        self._api_key = value.strip()
        self.api.reset_key_problem()
        self._credentials_changed()

    def api_key_problem(self) -> str:
        """User-facing note when the API key is rejected, else ''."""
        if not self.api.key_problem:
            if self.api.builtin_key_problem and not self._api_key and not self.tokens:
                return BUILTIN_KEY_NOTE
            return ""
        if self.tokens:
            return "API key not working — using your Google sign-in"
        return "API key not working — YouTube reading paused"

    # -- watch loop ----------------------------------------------------------------------

    async def _watch_loop(self, watch_key: str, watch: _Watch) -> None:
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

    async def _watch_iteration(self, watch_key: str, watch: _Watch) -> bool:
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
        # A new broadcast (the Stream tab's liveBroadcasts read has no category)
        # must not inherit the previous one's category (AVF-80).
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

    async def _read_until_end(self, watch_key: str, watch: _Watch) -> str:
        """Run the reader with reconnect/REST-fallback logic; a parallel
        stats task refreshes viewers/uptime every ~2 minutes (1 quota unit
        per call — gRPC chat reading itself is quota-free and unaffected).
        Returns "ended" | "unavailable"; raises _QuotaWait when the quota
        of the pool it reads with is used up."""
        stop_event = asyncio.Event()
        stats_task = asyncio.ensure_future(self._stats_loop(watch_key, watch))
        try:
            return await self._read_loop(watch_key, watch, stop_event)
        finally:
            stats_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await stats_task

    async def _stats_loop(self, watch_key: str, watch: _Watch) -> None:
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

    async def _read_loop(self, watch_key: str, watch: _Watch,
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

    # -- quota pools -------------------------------------------------------------------

    def _on_pool_exhausted(self, pool: Pool, resume_at: dt.datetime) -> None:
        """QuotaTracker.on_exhausted (first mark per reset). Runs inside
        mark_exhausted, often inside YouTubeApi._parse — it must not raise."""
        self._pool_resume[pool] = resume_at
        shared_limit = False
        if pool is Pool.SHARED:
            # The run-out belongs to the Google client of the sign-in in use.
            self._shared_run_out_client = self._sign_in_client()
            shared_limit = is_builtin_client_id(self._shared_run_out_client)
        for watch in self._watches.values():
            watch.wake.set()  # watches on this pool wait at once, not at their next check
        try:
            self._arm_pool_timer(pool, resume_at)
        except Exception:
            log.exception("YouTube %s quota: reset timer failed", pool.value)
        try:
            bridge.event.emit(QuotaPoolState(pool, resume_at, shared_limit))
        except Exception:
            log.exception("YouTube %s quota: announcing it failed", pool.value)

    def _stop_pool_timer(self, pool: Pool) -> None:
        old = self._pool_timers.pop(pool, None)
        if old is not None:  # an earlier reset's timer that has not run yet
            old.stopped = True
            if old.task is not None:
                old.task.cancel()

    def _arm_pool_timer(self, pool: Pool, resume_at: dt.datetime) -> None:
        self._stop_pool_timer(pool)
        if self._closed:
            return
        loop = asyncio.get_running_loop()
        timer = _PoolTimer(watch_key=f"quota:{pool.value}")
        timer.task = loop.create_task(self._pool_timer(pool, resume_at, timer))
        self._pool_timers[pool] = timer

    async def _pool_timer(self, pool: Pool, resume_at: dt.datetime, timer: _PoolTimer) -> None:
        await self._wait_until(timer, lambda: resume_at, quota_wait=True)
        if self._pool_timers.get(pool) is timer:
            del self._pool_timers[pool]
        if not timer.stopped:
            self._pool_resumed(pool, resume_at)

    def _pool_resumed(self, pool: Pool, resume_at: dt.datetime) -> None:
        """`pool`'s reset passed: announce it once (by whoever sees it first)
        and wake every watch so the ones waiting for it start at once."""
        if self._pool_resume.get(pool) != resume_at:
            return  # already announced (or superseded by a later reset)
        del self._pool_resume[pool]
        for watch in self._watches.values():
            watch.wake.set()
        try:
            bridge.event.emit(QuotaPoolState(pool, None))
        except Exception:
            log.exception("YouTube %s quota: announcing the reset failed", pool.value)

    async def _blocked_pool(self, watch: _Watch) -> Pool | None:
        """A used-up pool this watch's calls need (its checks or its chat
        reading), else None. Looks credentials up only while a pool is used
        up. The Stream tab's calls all use the sign-in (SHARED)."""
        if not any(self.quota.exhausted(pool) for pool in Pool):
            return None
        mine = watch.kind is WatchKind.MINE
        for signin in dict.fromkeys((mine, mine or watch.use_signin)):
            pool = await self.api.read_pool(signin=signin)
            if pool is not None and self.quota.exhausted(pool):
                return pool
        return None

    async def _quota_wait(self, watch_key: str, watch: _Watch, pool: Pool) -> None:
        """Wait for `pool`'s reset, keeping the watch; then start afresh as if
        the tab had just been opened (a deep first check). The wait ends
        early when, after a wake, the watch's calls no longer need `pool`
        (e.g. an API key was added during a sign-in quota wait, or a sign-in
        with another Google client ended the shared pool's run-out). The main
        window adds the tab's quota row."""
        resume = self.quota.resume_at(pool)
        if resume is None:
            return  # usable again already
        log.info("YouTube %s quota used up: %s waits until %s",
                 pool.value, watch.target, resume.isoformat())
        self._emit(watch_key, WatchState.QUOTA_EXHAUSTED, resume_at=resume,
                   detail="YouTube quota used up", quota_pool=pool,
                   shared_limit=pool is Pool.SHARED and self.shared_limit_reached())
        await self._wait_until(
            watch, lambda: self.quota.resume_at(pool) or self._now(),
            quota_wait=True, quota_pool=pool)
        if watch.stopped:
            return
        if not self.quota.exhausted(pool):
            self._pool_resumed(pool, resume)
        self._reset_watch(watch)
        watch.deep = True
        watch.offline_since = self._now()

    def _reset_watch(self, watch: _Watch) -> None:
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

    def _stable_reset(self, watch: _Watch) -> None:
        if watch.first_item_at is not None and time.monotonic() - watch.first_item_at >= 30:
            watch.backoff = BACKOFF_BASE
        watch.first_item_at = None

    async def _grpc_metadata(
        self, watch: _Watch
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

    def _on_item(self, watch: _Watch, stop_event: asyncio.Event):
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

    # -- helpers ------------------------------------------------------------------------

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

    def _system_row(self, watch: _Watch, text: str) -> None:
        bridge.message.emit(Message.system(
            Platform.YOUTUBE, watch.live_chat_id or watch.video_id or "",
            text, extra={"watch_key": watch.watch_key, "video_id": watch.video_id}))

    def _checked(self, watch: _Watch, *, restart_offline: bool = False) -> None:
        """Record a check. restart_offline: the offline window counts from now
        (the stream was live until now, or the watch starts afresh)."""
        now = self._now()
        watch.last_check = now
        watch.check_now = False  # this check is the one asked for
        if restart_offline:
            watch.offline_since = now

    async def _wait_seconds(self, watch: _Watch, seconds: float) -> None:
        due = self._now() + dt.timedelta(seconds=seconds)
        await self._wait_until(watch, lambda: due)

    async def _wait_until(
        self, watch: _Watch | _PoolTimer, due: Callable[[], dt.datetime], *,
        quota_wait: bool = False, quota_pool: Pool | None = None,
    ) -> None:
        """Wait until `due()` against the wall clock. A wake (e.g. a
        visibility change) recomputes `due()`. A normal wait also ends when a
        check is asked for or a pool the watch needs is used up (looked at
        first and after each wake); a quota wait ends at `due()`, or - given
        `quota_pool` - after a wake once the watch no longer needs that pool."""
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

    async def _nap(self, watch: _Watch | _PoolTimer, seconds: float) -> None:
        """Sleep `seconds` or until the watch is woken."""
        try:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(watch.wake.wait(), seconds)
        except asyncio.CancelledError:
            watch.stopped = True
            raise

    async def _sleep(self, watch: _Watch, seconds: float) -> None:
        try:
            await asyncio.sleep(seconds)
        except asyncio.CancelledError:
            watch.stopped = True
            raise

    async def _backoff_sleep(self, watch: _Watch) -> None:
        await self._sleep(watch, watch.backoff)
        watch.backoff = min(watch.backoff * 2, BACKOFF_CAP)
