"""Twitch EventSub: follows, channel-point redemptions (custom and automatic,
Power-ups included) and hype trains, the events Twitch chat never reports.

This module maps EventSub notifications to chat rows (Qt-free); the WebSocket
client lives further down."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from chattersyn.core.tasks import spawn
from chattersyn.models.message import Author, Message, MessageFlags, Platform, TextRun
from chattersyn.services.twitch import auth
from chattersyn.services.twitch.helix import HelixError

log = logging.getLogger(__name__)

EVENTSUB_URL = "wss://eventsub.wss.twitch.tv/ws"

FOLLOW = "channel.follow"
CUSTOM_REDEMPTION = "channel.channel_points_custom_reward_redemption.add"
AUTOMATIC_REDEMPTION = "channel.channel_points_automatic_reward_redemption.add"
HYPE_TRAIN_BEGIN = "channel.hype_train.begin"
HYPE_TRAIN_END = "channel.hype_train.end"

# kind -> the (subscription type, version) pairs it needs. Automatic rewards use
# v1: v2 drops the Power-ups (message effects, gigantify, celebrations).
KINDS: dict[str, list[tuple[str, str]]] = {
    "follow": [(FOLLOW, "2")],
    "redemption": [(CUSTOM_REDEMPTION, "1"), (AUTOMATIC_REDEMPTION, "1")],
    "hype_train": [(HYPE_TRAIN_BEGIN, "2"), (HYPE_TRAIN_END, "2")],
}
KIND_SCOPE: dict[str, str] = {
    "follow": auth.FOLLOWERS_SCOPE,
    "redemption": auth.REDEMPTIONS_SCOPE,
    "hype_train": auth.HYPE_TRAIN_SCOPE,
}
_KIND_OF = {sub_type: kind for kind, pairs in KINDS.items() for sub_type, _ in pairs}

_POWER_UPS = {
    "message_effect": "sent a message effect",
    "gigantify_an_emote": "gigantified an emote",
    "celebration": "sent a celebration",
}
_TRAIN_START = {"golden_kappa": "Golden Kappa Train started", "treasure": "Treasure Train started"}


_KIND_ORDER = ("follow", "redemption", "hype_train")
_KIND_WORDS = {"follow": "follows", "redemption": "redemptions", "hype_train": "hype trains"}
_REVOCATION_REASONS = {
    "user_removed": "the channel no longer exists",
    "authorization_revoked": "access was withdrawn",
    "version_removed": "Twitch no longer offers this event",
}
RETRY_FIRST = 5.0
RETRY_CAP = 300.0
NO_CONNECTION = "no connection to Twitch"
CHANNEL_NOT_FOUND = "channel not found"


def failure_text(kinds, reason: str) -> str:
    """The Activity feed's failure line: "<What> unavailable: <reason>." with the
    kinds named in the order follows, redemptions, hype trains."""
    words = [_KIND_WORDS[k] for k in _KIND_ORDER if k in kinds]
    head, last = words[:-1], words[-1:]
    what = " and ".join([", ".join(head), *last]) if head else "".join(last)
    what = what[:1].upper() + what[1:]
    return f"{what} unavailable: {reason.rstrip('.')}."


def revocation_reason(status: str) -> str:
    """The failure reason for a subscription Twitch ended (revocation status)."""
    return _REVOCATION_REASONS.get(status, status)


def retry_delay(attempt: int) -> float:
    """Seconds before retry `attempt` (1-based): 5, doubling, at most 300."""
    return min(RETRY_CAP, RETRY_FIRST * 2 ** max(0, attempt - 1))


def kind_of(sub_type: str) -> str | None:
    """The kind ("follow", "redemption", "hype_train") of a subscription type."""
    return _KIND_OF.get(sub_type)


def _points(cost) -> str:
    try:
        n = int(cost)
    except (TypeError, ValueError):
        n = 0
    return "(1 point)" if n == 1 else f"({n} points)"


def _automatic_text(reward: dict) -> str | None:
    reward_type = reward.get("type", "")
    if reward_type in _POWER_UPS:
        return f"{_POWER_UPS[reward_type]} (Power-up)"
    emote = (reward.get("unlocked_emote") or {}).get("name", "")
    texts = {
        "send_highlighted_message": "highlighted their message",
        "single_message_bypass_sub_mode": "sent a message in sub-only mode",
        "random_sub_emote_unlock": f"unlocked a random sub emote {emote}",
        "chosen_sub_emote_unlock": f"unlocked the emote {emote}",
        "chosen_modified_sub_emote_unlock": f"unlocked a modified emote {emote}",
    }
    if reward_type not in texts:
        return None
    return f"{texts[reward_type]} {_points(reward.get('cost'))}"


def _typed_text(sub_type: str, event: dict) -> str:
    if sub_type == AUTOMATIC_REDEMPTION:
        message = event.get("message") or {}
        return (message.get("text") or event.get("user_input") or "").strip()
    if sub_type == CUSTOM_REDEMPTION:
        return (event.get("user_input") or "").strip()
    return ""


def _event_text(sub_type: str, event: dict) -> str | None:
    if sub_type == FOLLOW:
        return "followed"
    if sub_type == CUSTOM_REDEMPTION:
        reward = event.get("reward") or {}
        return f"redeemed {reward.get('title', '')} {_points(reward.get('cost'))}"
    if sub_type == AUTOMATIC_REDEMPTION:
        return _automatic_text(event.get("reward") or {})
    if sub_type == HYPE_TRAIN_BEGIN:
        return _TRAIN_START.get(event.get("type", ""), "Hype train started")
    if sub_type == HYPE_TRAIN_END:
        return f"Hype train ended at level {event.get('level', 0)}"
    return None


def event_message(sub_type: str, event: dict, message_id: str, ts: datetime) -> Message | None:
    """The chat row for one EventSub notification, or None for a type or reward
    ChatterSyn doesn't show. The typed text of a redemption stays out of the row
    (chat already shows it as the user's message); `extra["feed_text"]` quotes it."""
    kind = kind_of(sub_type)
    text = _event_text(sub_type, event) if kind else None
    if text is None:
        if kind:
            log.info("EventSub %s: unknown reward type, skipped", sub_type)
        return None
    typed = _typed_text(sub_type, event)
    feed_text = f'{text}: "{typed}"' if typed else text
    login = event.get("user_login", "")
    if kind == "hype_train" or not login:
        author = None
        runs = [TextRun(text)]
        plain = text
    else:
        name = event.get("user_name") or login
        author = Author(name=name, login=login, user_id=event.get("user_id", ""))
        runs = [TextRun(name, mention=login), TextRun(f" {text}")]
        plain = f"{name} {text}"
    return Message(
        id=f"eventsub-{message_id}",
        platform=Platform.TWITCH,
        channel_id=event.get("broadcaster_user_login", ""),
        ts=ts,
        author=author,
        runs=runs,
        plain=plain,
        flags=MessageFlags.SYSTEM,
        extra={"eventsub": kind, "feed_text": feed_text, "sub_type": sub_type},
    )


# -- the WebSocket client ----------------------------------------------------------------

DEDUP_WINDOW = 1000  # message ids remembered (Twitch may deliver an event twice)
KEEPALIVE_MARGIN = 10.0  # silence beyond keepalive_timeout_seconds + this = dead socket
DEFAULT_KEEPALIVE = 10.0  # until the welcome says otherwise


@dataclass(frozen=True)
class Failure:
    """Why some of a channel's EventSub kinds can't be received right now."""
    kinds: frozenset[str]
    reason: str


class EventSubClient:
    """One EventSub WebSocket session for every wanted channel.

    `set_wanted({login: kinds})` says what to receive; the client keeps Twitch's
    subscriptions in line with it on the live session, connects only while
    something is wanted (Twitch closes a session without subscriptions after
    10 s), follows Twitch's server moves (session_reconnect), and after a lost
    connection or a refused subscription tries again 5 s later, doubling up to
    5 minutes. Rows go to `on_message`; `on_status(channel, Failure | None)`
    reports what can't be received, once per channel per pass (None: that
    channel's events arrive again, or it is no longer watched).

    `helix` is a getter: the app rebuilds its Helix client (Settings → OK) and
    may only have one after a late start."""

    def __init__(self, helix: Callable[[], Any], user_id: str,
                 on_message: Callable[[Message], None],
                 on_status: Callable[[str, Failure | None], None],
                 ws_url: str = EVENTSUB_URL, *, user_login: str = "",
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self._get_helix = helix
        self._user_id = user_id
        self._user_login = user_login.lower()
        self._on_message = on_message
        self._on_status = on_status
        self._ws_url = ws_url
        self._sleep = sleep
        self._wanted: dict[str, frozenset[str]] = {}
        self._has_wanted = asyncio.Event()
        # The own channel's broadcaster id is the signed-in user's: no lookup, so
        # its subscriptions start the moment the welcome arrives (10-s rule).
        self._ids: dict[str, str] = {self._user_login: user_id} if self._user_login else {}
        self._subs: dict[tuple[str, str], list[str]] = {}  # (channel, kind) -> sub ids
        self._failed: set[str] = set()  # channels with a reported failure
        self._session_id: str | None = None
        self._session_ok = False  # this session holds at least one subscription
        self._unused_close = False  # Twitch closed it for having no subscription (4003)
        self._keepalive = DEFAULT_KEEPALIVE
        self._seen: deque[str] = deque()
        self._seen_set: set[str] = set()
        self._ws = None  # the socket being read
        self._adopt = None  # the new socket of a server move, once welcomed
        self._task: asyncio.Task | None = None
        self._sync_task: asyncio.Task | None = None
        self._retry_task: asyncio.Task | None = None
        self._move_task: asyncio.Task | None = None
        self._resync = False
        self._sync_attempt = 0
        self._revoked_kinds: set[tuple[str, str]] = set()  # not retried this session

    # -- public --------------------------------------------------------------------------

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.ensure_future(self._run())

    async def stop(self) -> None:
        tasks = [t for t in (self._move_task, self._retry_task, self._sync_task, self._task)
                 if t is not None]
        self._task = self._sync_task = self._retry_task = self._move_task = None
        self._session_id = None
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        adopt, self._adopt = self._adopt, None
        if adopt is not None:
            with contextlib.suppress(Exception):
                await adopt.close()

    def set_wanted(self, wanted: dict[str, frozenset[str]]) -> None:
        new = {c.lower(): frozenset(k) for c, k in wanted.items() if k}
        if new == self._wanted:
            return  # USERSTATE after every message: nothing to do, keep the retry spacing
        self._wanted = new
        for channel in sorted(self._failed - set(new)):
            self._failed.discard(channel)  # no longer watched: its failure is gone too
            self._on_status(channel, None)
        if new:
            self._has_wanted.set()
            self._kick()
        else:
            self._has_wanted.clear()
            ws = self._ws
            if ws is not None:  # nothing to receive: Twitch would close it anyway
                spawn(ws.close())

    # -- connection ----------------------------------------------------------------------

    async def _run(self) -> None:
        attempt = 0
        while True:
            await self._has_wanted.wait()
            healthy = False
            self._unused_close = False
            try:
                # Twitch allows pongs only; close_timeout=0: stopping a socket Twitch
                # no longer answers drops it at once (AVF-98).
                ws = await connect(self._ws_url, ping_interval=None, close_timeout=0)
                healthy = await self._serve(ws)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.info("EventSub connection failed", exc_info=True)
            if not self._wanted:  # closed because nothing is wanted: not a failure
                self._reset_session()
                attempt = 0
                continue
            self._lost(report=not self._unused_close)
            # A session that never held a subscription counts as a failed try.
            attempt = 1 if healthy else attempt + 1
            await self._sleep(retry_delay(attempt))

    async def _serve(self, ws) -> bool:
        """Read `ws`, then each socket a server move hands over, until the chain
        ends. True when a session held at least one subscription."""
        healthy = False
        while ws is not None:
            self._ws = ws
            try:
                await self._read(ws)
            finally:
                self._ws = None
                with contextlib.suppress(Exception):
                    await ws.close()
            healthy |= self._session_ok
            ws, self._adopt = self._adopt, None
        return healthy

    async def _read(self, ws) -> None:
        while True:
            try:
                raw = await asyncio.wait_for(ws.recv(), self._keepalive + KEEPALIVE_MARGIN)
            except TimeoutError:
                log.info("EventSub: no keepalive; dropping the connection")
                return
            except ConnectionClosed as exc:  # by Twitch, the network or a server move
                if exc.rcvd is not None and exc.rcvd.code == 4003:
                    self._unused_close = True
                return
            except Exception:
                return
            self._handle(raw, ws)

    def _handle(self, raw, ws) -> None:
        try:
            frame = json.loads(raw)
        except (TypeError, ValueError):
            log.debug("EventSub: unreadable frame")
            return
        meta = frame.get("metadata") or {}
        payload = frame.get("payload") or {}
        kind = meta.get("message_type")
        if kind == "session_welcome":
            self._welcome(payload.get("session") or {}, keep_subscriptions=False)
        elif kind == "notification":
            self._notification(meta, payload)
        elif kind == "session_reconnect":
            url = (payload.get("session") or {}).get("reconnect_url")
            if url and (self._move_task is None or self._move_task.done()):
                self._move_task = asyncio.ensure_future(self._move(url, ws))
        elif kind == "revocation":
            self._revoked(payload.get("subscription") or {})

    def _welcome(self, session: dict, *, keep_subscriptions: bool) -> None:
        self._session_id = session.get("id")
        keepalive = session.get("keepalive_timeout_seconds")
        self._keepalive = float(keepalive) if keepalive else DEFAULT_KEEPALIVE
        if not keep_subscriptions:
            self._subs.clear()  # a new session starts with no subscriptions
            self._session_ok = False
            self._kick()

    async def _move(self, url: str, old) -> None:
        """Twitch's server move: connect to `url`, keep reading `old` until the new
        socket's welcome, then close `old`; subscriptions carry over. A move that
        fails closes both sockets (no leak; the retry path starts afresh)."""
        ws = None
        try:
            ws = await connect(url, ping_interval=None, close_timeout=0)
            async with asyncio.timeout(self._keepalive + KEEPALIVE_MARGIN):
                while True:
                    frame = json.loads(await ws.recv())
                    if (frame.get("metadata") or {}).get("message_type") == "session_welcome":
                        self._welcome((frame.get("payload") or {}).get("session") or {},
                                      keep_subscriptions=True)
                        break
            self._adopt = ws
            await old.close()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.info("EventSub server move failed", exc_info=True)
            for sock in (ws, old):
                if sock is not None:
                    with contextlib.suppress(Exception):
                        await sock.close()

    def _reset_session(self) -> None:
        self._session_id = None
        self._sync_attempt = 0  # a new session's retries start at 5 s again (AVF-99)
        self._session_ok = False
        self._subs.clear()
        for task in (self._sync_task, self._retry_task):
            if task is not None:
                task.cancel()
        self._sync_task = self._retry_task = None

    def _lost(self, *, report: bool) -> None:
        """The connection is gone: every wanted channel can't receive anything. After
        Twitch's 4003 (no subscription held) the refusals already shown stay."""
        self._reset_session()
        if report:
            for channel, kinds in self._wanted.items():
                self._fail(channel, kinds, NO_CONNECTION)

    def _fail(self, channel: str, kinds, reason: str) -> None:
        self._failed.add(channel)
        self._on_status(channel, Failure(frozenset(kinds), reason))

    def _notification(self, meta: dict, payload: dict) -> None:
        message_id = meta.get("message_id", "")
        if not message_id or message_id in self._seen_set:
            return
        self._seen.append(message_id)
        self._seen_set.add(message_id)
        if len(self._seen) > DEDUP_WINDOW:
            self._seen_set.discard(self._seen.popleft())
        sub_type = (payload.get("subscription") or {}).get("type", "")
        event = payload.get("event") or {}
        channel = (event.get("broadcaster_user_login") or "").lower()
        if kind_of(sub_type) not in self._wanted.get(channel, ()):
            return  # no longer watched (its unsubscribe may still be on its way, or failed)
        msg = event_message(sub_type, event, message_id, datetime.now(UTC))
        if msg is not None:
            self._on_message(msg)

    def _revoked(self, subscription: dict) -> None:
        """Twitch ended a subscription: drop its whole kind (the sibling type too,
        or a later try would be refused as a duplicate) and show the reason. Not
        retried on this session: user_removed, authorization_revoked and
        version_removed don't change by trying again."""
        sub_id = subscription.get("id", "")
        for (channel, kind), ids in list(self._subs.items()):
            if sub_id in ids:
                del self._subs[(channel, kind)]
                siblings = [i for i in ids if i != sub_id]
                if siblings:
                    spawn(self._delete(siblings))
                self._revoked_kinds.add((channel, kind))
                self._fail(channel, {kind}, revocation_reason(subscription.get("status", "")))
                return

    # -- subscriptions -------------------------------------------------------------------

    def _kick(self) -> None:
        if self._session_id is None:
            return
        if self._sync_task is None or self._sync_task.done():
            self._sync_task = asyncio.ensure_future(self._sync())
        else:
            self._resync = True

    async def _sync(self) -> None:
        while True:
            self._resync = False
            failed = await self._sync_once()
            if failed:
                self._schedule_retry()
            elif self._session_id is not None:
                self._sync_attempt = 0
            if not self._resync:
                return

    def _schedule_retry(self) -> None:
        if self._retry_task is not None and not self._retry_task.done():
            return
        self._sync_attempt += 1
        self._retry_task = asyncio.ensure_future(self._retry_later(retry_delay(self._sync_attempt)))

    async def _retry_later(self, delay: float) -> None:
        await self._sleep(delay)
        self._retry_task = None
        self._kick()

    async def _sync_once(self) -> bool:
        """Subscribe what is wanted, unsubscribe what isn't, then report one merged
        failure per channel. True when something failed (it is tried again later)."""
        session = self._session_id
        for (channel, kind), ids in list(self._subs.items()):
            if kind not in self._wanted.get(channel, ()):
                del self._subs[(channel, kind)]
                await self._delete(ids)
        self._revoked_kinds &= {(c, k) for c, kinds in self._wanted.items() for k in kinds}
        pending: dict[str, tuple[set[str], str]] = {}  # channel -> (kinds, first reason)

        def note(channel: str, kinds, reason: str) -> None:
            known = pending.setdefault(channel, (set(), reason))
            known[0].update(kinds)

        retry = False
        order = sorted(self._wanted.items(), key=lambda item: item[0] != self._user_login)
        for channel, kinds in order:
            missing = [k for k in _KIND_ORDER if k in kinds and (channel, k) not in self._subs
                       and (channel, k) not in self._revoked_kinds]
            if not missing:
                continue
            try:
                broadcaster = await self._broadcaster_id(channel)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # Helix unreachable: show it, try again later
                log.info("EventSub: looking up %s failed: %s", channel, exc)
                note(channel, missing, _reason(exc))
                retry = True
                continue
            if session != self._session_id:
                return False
            if broadcaster is None:
                note(channel, missing, CHANNEL_NOT_FOUND)  # not retried: tried again when re-wanted
                continue
            for kind in missing:
                if kind in self._wanted.get(channel, ()):
                    reason = await self._subscribe(channel, kind, broadcaster, session)
                    if reason is not None:
                        note(channel, {kind}, reason)
                        retry = True
                if session != self._session_id:
                    return False
        for channel, (kinds, reason) in pending.items():
            if channel in self._wanted:
                self._fail(channel, kinds, reason)
        for channel in list(self._failed):
            if channel not in pending and all(
                    (channel, k) in self._subs for k in self._wanted.get(channel, ())):
                self._failed.discard(channel)
                self._on_status(channel, None)
        return retry

    async def _subscribe(self, channel: str, kind: str, broadcaster: str,
                         session: str) -> str | None:
        """Subscribe every type of `kind`; None on success, else the failure reason."""
        condition = {"broadcaster_user_id": broadcaster}
        if kind == "follow":
            condition["moderator_user_id"] = self._user_id
        ids: list[str] = []
        try:
            helix = self._helix()
            for sub_type, version in KINDS[kind]:
                row = await helix.create_eventsub_subscription(
                    sub_type, version, condition, session)
                ids.append(row.get("id", ""))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.info("EventSub %s for %s failed: %s", kind, channel, exc)
            await self._delete(ids)  # all of a kind or nothing; tried again later
            return _reason(exc)
        self._subs[(channel, kind)] = ids
        self._session_ok = True
        return None

    def _helix(self):
        helix = self._get_helix()
        if helix is None:
            raise ConnectionError("no Helix client")
        return helix

    async def _delete(self, ids: list[str]) -> None:
        for sub_id in ids:
            try:
                await self._helix().delete_eventsub_subscription(sub_id)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.debug("EventSub: unsubscribe failed", exc_info=True)

    async def _broadcaster_id(self, channel: str) -> str | None:
        if channel in self._ids:
            return self._ids[channel]
        user = await self._helix().user_by_login(channel)
        uid = (user or {}).get("id") or None
        if uid:
            self._ids[channel] = uid  # a miss is not cached: try again next time
        return uid


def _reason(exc: BaseException) -> str:
    """Twitch's own message for a refusal; anything else means Twitch can't be reached."""
    return str(exc) if isinstance(exc, HelixError) and str(exc) else NO_CONNECTION
