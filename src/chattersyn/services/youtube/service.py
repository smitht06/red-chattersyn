"""YouTubeService, what the app uses for YouTube: sign-in, one watch per target that
finds and reads its live chat (watch.py), sending, the quota pools, and the rules of
the Dashboard's YouTube section."""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import logging
from collections.abc import Callable

import grpc

from ...config import Settings
from ...core.async_tools import bridge, spawn
from ...edition import app_store_youtube_key, is_app_store
from ...models import Author
from .api import QuotaTracker, YouTubeApi, YoutubeSender, YoutubeSendError
from .auth import YouTubeAuth, is_builtin_client_id
from .mapper import count_text as _count
from .names import YouTubeNames
from .quota import Pool, QuotaPoolState, _PoolTimer
from .resolver import LiveChatResolver, ResolveState, parse_target
from .schedule import WatchKind
from .watch import ON_SCREEN_RECHECK_AGE, Watch, WatchLoops, WatchState, _utc_now, _watch_kind

log = logging.getLogger(__name__)

# The YouTube status with neither a Google account nor an API key (first-run spec).
NO_ACCOUNT_HINT = "Connect your Google account to see YouTube chat here."
# The App Store build's built-in key was rejected: the tab text and the Settings note.
BUILTIN_KEY_PAUSED = "YouTube reading paused · add your own API key in Settings → Accounts"
BUILTIN_KEY_NOTE = ("ChatterSyn's YouTube key isn't working — add your own API key to "
                    "read YouTube chats")


class YouTubeService(WatchLoops):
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
        self._watches: dict[str, Watch] = {}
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
                # Awaited, so moderation ownership is known when start() returns
                # instead of racing the first LIVE event.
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
        """True when the connected account owns `channel_id`: only then may the user
        moderate its chat (server ban, local delete)."""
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
        watch = Watch(target=target, watch_key=watch_key, offline_since=self._now())
        self._watches[watch_key] = watch
        watch.task = asyncio.ensure_future(self._watch_loop(watch_key, watch))

    def set_on_screen(self, watch_key: str, on_screen: bool) -> None:
        """Whether a watch's tab is on screen; the next check moves accordingly. A channel
        or video tab coming on screen checks at once when its last check is over 60 s
        old (not while not found). Reading live chat is not affected."""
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
        """A Google sign-in completed: reads paused for the built-in key or the App Store
        pool go on with it. A shared-pool run-out under another Google client ends at
        once, and the shared pool's estimate restarts from 0."""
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
        """Use a new API key (Settings OK). Wakes every watch, so one waiting for a pool
        its calls no longer need goes on at once."""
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


    # -- quota pools -------------------------------------------------------------------
    # A used-up pool makes every watch whose calls use it wait for its reset at once;
    # watches on another pool go on.


    # -- helpers ------------------------------------------------------------------------

    # -- quota pools ----------------------------------------------------------------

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

    async def _blocked_pool(self, watch: Watch) -> Pool | None:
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

    async def _quota_wait(self, watch_key: str, watch: Watch, pool: Pool) -> None:
        """Wait for `pool`'s reset, then start afresh with a deep first check. The wait
        ends early when the watch's calls stop needing `pool` (a key was added, or a
        sign-in with another Google client ended the run-out)."""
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


DEFAULT_REGION = "US"
DEFAULT_LANGUAGE = "en"

# States that keep the last answer to "may the user edit this stream?": the
# stream is being checked again, waits for quota, or its chat went away, but
# nothing says it stopped being live or scheduled.
_KEEPS_EDITABLE = {WatchState.RESOLVING, WatchState.QUOTA_EXHAUSTED, WatchState.UNAVAILABLE}


def likes_text(n: int | None) -> str:
    return "" if n is None else _count(n, "like")


def subscribers_text(count: int | None, hidden: bool) -> str:
    if hidden:
        return "Subscribers hidden"
    return "" if count is None else _count(count, "subscriber")


def state_text(state: WatchState, *, scheduled: str = "", resume: str = "",
               shared: bool = False) -> str:
    """The section's line for a not-live state ("" for LIVE and for sign-in
    needed, which shows the Connect YouTube link instead). `shared`: the wait is
    for the built-in Google client's shared quota."""
    quota = "shared YouTube quota" if shared else "YouTube quota"
    return {
        WatchState.RESOLVING: "Checking…",
        WatchState.UPCOMING: f"Scheduled for {scheduled}" if scheduled else "Scheduled",
        WatchState.OFFLINE: "Offline",
        WatchState.ENDED: "Stream ended",
        WatchState.NOT_FOUND: "Channel not found",
        WatchState.UNAVAILABLE: "Chat unavailable",
        WatchState.QUOTA_EXHAUSTED: f"Waiting for {quota} until {resume}",
    }.get(state, "")


def region_and_language(locale_name: str) -> tuple[str, str]:
    """("DE", "de") for "de_DE"; the United States and English stand in for a
    missing country or language ("C", "en")."""
    base = locale_name.split(".")[0].split("@")[0]
    language, _, country = base.partition("_")
    if not language.isalpha() or language == "C" or language == "POSIX":
        language = DEFAULT_LANGUAGE
    country = country.upper() if len(country) == 2 and country.isalpha() else DEFAULT_REGION
    return country, language.lower()


def next_editable(own: bool, state: WatchState, was_editable: bool) -> bool:
    """May the user edit the stream after `state`? Live or scheduled own
    streams yes; a re-check, quota wait or vanished chat keeps the last answer."""
    if not own:
        return False
    if state in (WatchState.LIVE, WatchState.UPCOMING):
        return True
    if state in _KEEPS_EDITABLE:
        return was_editable
    return False
