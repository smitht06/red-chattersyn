"""services.twitch.eventsub: the EventSub client and its events as chat rows."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from fakes import FakeEventSubServer, FakeHelix

from chattersyn.models import MessageFlags, Platform, TextRun
from chattersyn.services.twitch import auth
from chattersyn.services.twitch.eventsub import (
    AUTOMATIC_REDEMPTION,
    CUSTOM_REDEMPTION,
    FOLLOW,
    HYPE_TRAIN_BEGIN,
    HYPE_TRAIN_END,
    KIND_SCOPE,
    KINDS,
    EventSubClient,
    Failure,
    event_message,
    kind_of,
)

# -- EventSubClient against the in-process fake EventSub server. -------------------------


OWN = "streamer"
OWN_ID = "1337"
ALL = frozenset({"follow", "redemption", "hype_train"})


async def until(predicate, timeout: float = 3.0) -> None:
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.01)


def _follow(login="alice", channel=OWN):
    return {"user_id": "1234", "user_login": login, "user_name": login.title(),
            "broadcaster_user_id": OWN_ID, "broadcaster_user_login": channel,
            "followed_at": "2026-12-04T12:00:00Z"}


@pytest.fixture
async def server():
    srv = FakeEventSubServer()
    await srv.start()
    yield srv
    await srv.stop()


class Harness:
    def __init__(self, server, helix, **kwargs):
        self.messages = []
        self.status: list[tuple[str, Failure | None]] = []
        self.helix = helix
        kwargs.setdefault("ws_url", server.url)
        self.client = EventSubClient(
            lambda: self.helix, OWN_ID, self.messages.append,
            lambda channel, failure: self.status.append((channel, failure)),
            user_login=OWN, **kwargs)


@pytest.fixture
async def make(server):
    made = []

    def _make(helix=None, wanted=None, **kwargs):
        h = Harness(server, helix or FakeHelix(ids={"bob": "42"}), **kwargs)
        if wanted is not None:
            h.client.set_wanted(wanted)
        h.client.start()
        made.append(h)
        return h

    yield _make
    for h in made:
        await h.client.stop()


async def test_welcome_subscribes_every_wanted_kind(server, make):
    h = make(wanted={OWN: ALL, "bob": frozenset({"follow"})})
    await server.wait_connections(1)
    await server.welcome("s1")
    await until(lambda: len(h.helix.creates()) == 6)
    own = {"broadcaster_user_id": OWN_ID}
    assert sorted(h.helix.creates(), key=repr) == sorted([
        ("create", FOLLOW, "2", {**own, "moderator_user_id": OWN_ID}, "s1"),
        ("create", CUSTOM_REDEMPTION, "1", own, "s1"),
        ("create", AUTOMATIC_REDEMPTION, "1", own, "s1"),
        ("create", HYPE_TRAIN_BEGIN, "2", own, "s1"),
        ("create", HYPE_TRAIN_END, "2", own, "s1"),
        ("create", FOLLOW, "2", {"broadcaster_user_id": "42", "moderator_user_id": OWN_ID},
         "s1"),
    ], key=repr)


async def test_own_channel_subscribes_first_without_a_lookup(server, make):
    """Review Focus 1: creation starts as soon as the welcome arrives."""
    h = make(wanted={"bob": frozenset({"follow"}), OWN: ALL})
    await server.wait_connections(1)
    await server.welcome("s1")
    await until(lambda: len(h.helix.creates()) == 6)
    assert h.helix.calls[0][0] == "create"
    assert h.helix.calls[0][3]["broadcaster_user_id"] == OWN_ID
    assert ("user", OWN) not in h.helix.calls


async def test_same_message_twice_is_delivered_once(server, make):
    """TES-7."""
    h = make(wanted={OWN: frozenset({"follow"})})
    await server.wait_connections(1)
    await server.welcome("s1")
    await until(lambda: len(h.helix.creates()) == 1)
    await server.notify(FOLLOW, _follow(), "m-1")
    await server.notify(FOLLOW, _follow(), "m-1")
    await server.notify(FOLLOW, _follow("carol"), "m-2")
    await until(lambda: len(h.messages) >= 2)
    await asyncio.sleep(0.05)
    assert [m.author.login for m in h.messages] == ["alice", "carol"]
    assert h.messages[0].extra["eventsub"] == "follow"


async def test_following_again_is_a_new_event(server, make):
    """TES-38."""
    h = make(wanted={OWN: frozenset({"follow"})})
    await server.wait_connections(1)
    await server.welcome("s1")
    await server.notify(FOLLOW, _follow(), "m-1")
    await server.notify(FOLLOW, _follow(), "m-2")
    await until(lambda: len(h.messages) == 2)


async def test_removed_channel_deletes_its_subscriptions(server, make):
    h = make(wanted={OWN: frozenset({"follow"}), "bob": frozenset({"follow"})})
    await server.wait_connections(1)
    await server.welcome("s1")
    await until(lambda: len(h.helix.creates()) == 2)
    bob_index = next(i for i, c in enumerate(h.helix.creates())
                     if c[3]["broadcaster_user_id"] == "42")
    h.client.set_wanted({OWN: frozenset({"follow"})})
    await until(lambda: ("delete", f"sub-{bob_index + 1}") in h.helix.calls)
    assert sum(1 for c in h.helix.calls if c[0] == "delete") == 1


async def test_added_channel_subscribes_on_the_live_session(server, make):
    h = make(FakeHelix(ids={"carol": "7"}), wanted={OWN: frozenset({"follow"})})
    await server.wait_connections(1)
    await server.welcome("s1")
    await until(lambda: len(h.helix.creates()) == 1)
    h.client.set_wanted({OWN: frozenset({"follow"}), "carol": frozenset({"follow"})})
    await until(lambda: len(h.helix.creates()) == 2)
    assert h.helix.creates()[1][3]["broadcaster_user_id"] == "7"
    assert h.helix.creates()[1][4] == "s1" and len(server.paths) == 1


async def test_unknown_channel_is_reported_and_looked_up_again(server, make):
    """Review Focus 5: a failed lookup is not cached."""
    helix = FakeHelix()
    h = make(helix, wanted={"ghost": frozenset({"follow"})})
    await server.wait_connections(1)
    await server.welcome("s1")
    await until(lambda: ("ghost", Failure(frozenset({"follow"}), "channel not found"))
                in h.status)
    assert helix.creates() == []
    h.client.set_wanted({})
    helix.ids["ghost"] = "99"
    h.client.set_wanted({"ghost": frozenset({"follow"})})
    await until(lambda: len(helix.creates()) == 1)
    assert helix.calls.count(("user", "ghost")) == 2


# -- server moves, failures and retries (task 2.2) -------------------------------------

from chattersyn.services.twitch import eventsub  # noqa: E402

NO_CONN = "no connection to Twitch"


class FastSleep:
    """Records each retry delay and waits only briefly."""

    def __init__(self, limit: int | None = None):
        self.delays: list[float] = []
        self.limit = limit

    async def __call__(self, delay: float) -> None:
        self.delays.append(delay)
        if self.limit is not None and len(self.delays) >= self.limit:
            await asyncio.Event().wait()  # park here: no more tries
        await asyncio.sleep(0.02)


async def test_server_move_keeps_events_and_subscriptions(server, make):
    """TES-8: during a server move each follow arrives once; nothing is subscribed again."""
    h = make(wanted={OWN: frozenset({"follow"})})
    await server.wait_connections(1)
    await server.welcome("s1")
    await until(lambda: len(h.helix.creates()) == 1)
    await server.reconnect(server.url + "?moved=1", index=0)
    await server.wait_connections(2)
    await server.notify(FOLLOW, _follow("alice"), "m-old", index=0)
    await until(lambda: len(h.messages) == 1)
    await server.welcome("s2", index=1)
    await until(lambda: len(server.connections) == 1)  # the client closed the old socket
    await server.notify(FOLLOW, _follow("carol"), "m-new")
    await server.notify(FOLLOW, _follow("carol"), "m-new")
    await until(lambda: len(h.messages) == 2)
    await asyncio.sleep(0.05)
    assert [m.author.login for m in h.messages] == ["alice", "carol"]
    assert server.paths[1] == "/ws?moved=1"
    assert len(h.helix.creates()) == 1 and h.status == []


async def test_lost_connection_is_reported_then_recovers(server, make):
    """TES-29 / TES-30 (client side)."""
    sleep = FastSleep()
    h = make(wanted={OWN: frozenset({"follow"}), "bob": frozenset({"follow"})}, sleep=sleep)
    await server.wait_connections(1)
    await server.welcome("s1")
    await until(lambda: len(h.helix.creates()) == 2)
    await server.close_all()
    await until(lambda: {(OWN, Failure(frozenset({"follow"}), NO_CONN)),
                         ("bob", Failure(frozenset({"follow"}), NO_CONN))} <= set(h.status))
    await server.wait_connections(1)
    await server.welcome("s2")
    await until(lambda: (OWN, None) in h.status and ("bob", None) in h.status)
    assert [c[4] for c in h.helix.creates()] == ["s1", "s1", "s2", "s2"]
    assert sleep.delays[0] == 5


async def test_retries_double_up_to_five_minutes(make):
    """TES-41: connection attempts that keep failing are spaced 5, 10, 20, 40 s."""
    sleep = FastSleep(limit=4)
    h = make(wanted={OWN: frozenset({"follow"})}, sleep=sleep, ws_url="ws://127.0.0.1:1/ws")
    await until(lambda: len(sleep.delays) == 4)
    assert sleep.delays == [5, 10, 20, 40]
    assert (OWN, Failure(frozenset({"follow"}), NO_CONN)) in h.status


async def test_refused_kind_is_reported_for_its_channel_and_retried(server, make):
    """TES-32 / TES-39: Twitch's message, only for that channel and kind; tried again."""
    helix = FakeHelix(ids={"bob": "42"},
                      refuse={CUSTOM_REDEMPTION: ("websocket transports limit exceeded", 429)})
    h = make(helix, wanted={OWN: frozenset({"follow", "redemption"}),
                            "bob": frozenset({"follow"})}, sleep=FastSleep())
    await server.wait_connections(1)
    await server.welcome("s1")
    refused = (OWN, Failure(frozenset({"redemption"}), "websocket transports limit exceeded"))
    await until(lambda: refused in h.status)
    assert not any(channel == "bob" for channel, _ in h.status)
    helix.refuse.clear()
    await until(lambda: (OWN, None) in h.status)
    assert sum(1 for c in helix.creates() if c[1] == AUTOMATIC_REDEMPTION) == 1


async def test_revoked_subscription_reports_the_reason(server, make):
    """TES-40."""
    h = make(wanted={"bob": frozenset({"follow"})}, sleep=FastSleep(limit=1))
    await server.wait_connections(1)
    await server.welcome("s1")
    await until(lambda: len(h.helix.creates()) == 1)
    await server.revoke(FOLLOW, "user_removed", "sub-1",
                        {"broadcaster_user_id": "42", "moderator_user_id": OWN_ID})
    await until(lambda: ("bob", Failure(frozenset({"follow"}), "the channel no longer exists"))
                in h.status)


async def test_silent_socket_is_dropped_and_retried(server, make, monkeypatch):
    """Review Focus 2: no frame for keepalive + margin closes the socket."""
    monkeypatch.setattr(eventsub, "KEEPALIVE_MARGIN", 0.2)
    h = make(wanted={OWN: frozenset({"follow"})}, sleep=FastSleep())
    await server.wait_connections(1)
    await server.welcome("s1", keepalive=1)
    await until(lambda: (OWN, Failure(frozenset({"follow"}), NO_CONN)) in h.status, timeout=5)
    await until(lambda: len(server.paths) == 2, timeout=5)


# -- final review fixes ---------------------------------------------------------------

import httpx  # noqa: E402

from chattersyn.services.twitch.helix import HelixError  # noqa: E402

REFUSED = "subscription refused"


def _statuses(h, channel):
    return [f for c, f in h.status if c == channel]


async def test_rebuilt_helix_is_used_after_a_drop(server, make):
    """C1: Settings -> OK closes and rebuilds Helix; the client must use the new one."""
    h = make(wanted={OWN: frozenset({"follow"})}, sleep=FastSleep())
    await server.wait_connections(1)
    await server.welcome("s1")
    await until(lambda: len(h.helix.creates()) == 1)
    old, h.helix = h.helix, FakeHelix()
    old.closed = True
    await server.close_all()
    await server.wait_connections(1)
    await server.welcome("s2")
    await until(lambda: len(h.helix.creates()) == 1)
    await until(lambda: h.status[-1:] == [(OWN, None)])


async def test_no_connection_while_nothing_is_wanted(server, make):
    """C2: Twitch closes a session with no subscription; don't open one."""
    h = make(wanted={}, sleep=FastSleep())
    await asyncio.sleep(0.2)
    assert server.paths == []
    h.client.set_wanted({OWN: frozenset({"follow"})})
    await server.wait_connections(1)


async def test_becoming_unwanted_closes_the_socket_quietly(server, make):
    """C2: nothing wanted any more -> close, no failure line, no reconnect."""
    h = make(wanted={OWN: frozenset({"follow"})}, sleep=FastSleep())
    await server.wait_connections(1)
    await server.welcome("s1")
    await until(lambda: len(h.helix.creates()) == 1)
    h.client.set_wanted({})
    await until(lambda: server.connections == [])
    await asyncio.sleep(0.2)
    assert len(server.paths) == 1
    assert not any(f is not None and f.reason == NO_CONN for _, f in h.status)


async def test_unused_session_keeps_the_refusal_and_backs_off(server, make):
    """TES-39: every subscription refused (4003): the line keeps Twitch's reason, retries double."""
    sleep = FastSleep()
    helix = FakeHelix(ids={"bob": "42"}, refuse={FOLLOW: (REFUSED, 429)})
    h = make(helix, wanted={"bob": frozenset({"follow"})}, sleep=sleep)
    for session in ("s1", "s2", "s3"):
        await server.wait_connections(1)
        await server.welcome(session)
        await until(lambda s=session: any(c[4] == s for c in helix.creates()))
        await server.close_all(4003, "connection unused")
    # Connection and subscription retries share the sleep, so their delays
    # interleave; the bug was the connection delay falling back to 5 s after
    # every unused session. Each new session's subscription retry starts at 5 s
    # (AVF-99), so only the longer waits are the connection's: they double.
    await until(lambda: 20 in sleep.delays)
    assert [d for d in sleep.delays if d != 5][:2] == [10, 20]
    assert all(f == Failure(frozenset({"follow"}), REFUSED) for f in _statuses(h, "bob"))


async def test_network_error_while_subscribing_is_reported_and_retried(server, make):
    """I2: a non-Helix error doesn't kill the sync; it shows and is tried again."""
    helix = FakeHelix()
    helix.error = httpx.ConnectError("network down")
    h = make(helix, wanted={OWN: frozenset({"follow"})}, sleep=FastSleep())
    await server.wait_connections(1)
    await server.welcome("s1")
    await until(lambda: (OWN, Failure(frozenset({"follow"}), NO_CONN)) in h.status)
    helix.error = None
    await until(lambda: (OWN, None) in h.status)


async def test_lookup_error_is_reported(server, make):
    """I2: a failed channel lookup shows a line too."""
    helix = FakeHelix()
    helix.error = httpx.ConnectError("network down")
    h = make(helix, wanted={"bob": frozenset({"follow"})}, sleep=FastSleep(limit=1))
    await server.wait_connections(1)
    await server.welcome("s1")
    await until(lambda: ("bob", Failure(frozenset({"follow"}), NO_CONN)) in h.status)


async def test_one_failure_per_channel_per_pass(server, make):
    """I3: all three kinds refused -> one line naming all three."""
    helix = FakeHelix(refuse={FOLLOW: (REFUSED, 403), CUSTOM_REDEMPTION: (REFUSED, 403),
                              HYPE_TRAIN_BEGIN: (REFUSED, 403)})
    h = make(helix, wanted={OWN: ALL}, sleep=FastSleep(limit=1))
    await server.wait_connections(1)
    await server.welcome("s1")
    await until(lambda: _statuses(h, OWN))
    await asyncio.sleep(0.05)
    assert _statuses(h, OWN) == [Failure(ALL, REFUSED)]


async def test_failed_channel_dropped_then_back_reports_recovery(server, make):
    """I4: a failed channel that leaves the watched set clears its failure."""
    helix = FakeHelix(ids={"bob": "42"}, refuse={FOLLOW: (REFUSED, 403)})
    h = make(helix, wanted={OWN: frozenset({"hype_train"}), "bob": frozenset({"follow"})},
             sleep=FastSleep(limit=1))
    await server.wait_connections(1)
    await server.welcome("s1")
    await until(lambda: _statuses(h, "bob"))
    h.client.set_wanted({OWN: frozenset({"hype_train"})})
    assert h.status[-1] == ("bob", None)


async def test_revoking_one_type_drops_its_sibling_without_retrying(server, make):
    """Revoking the automatic-reward type drops the custom one too, shows why, never resubscribes."""
    h = make(wanted={OWN: frozenset({"redemption"})}, sleep=FastSleep())
    await server.wait_connections(1)
    await server.welcome("s1")
    await until(lambda: len(h.helix.creates()) == 2)
    custom = next(c for c in h.helix._active if h.helix._active[c][0] == CUSTOM_REDEMPTION)
    automatic = next(c for c in h.helix._active if h.helix._active[c][0] == AUTOMATIC_REDEMPTION)
    await server.revoke(AUTOMATIC_REDEMPTION, "version_removed", automatic,
                        {"broadcaster_user_id": OWN_ID})
    await until(lambda: ("delete", custom) in h.helix.calls)
    await asyncio.sleep(0.2)
    assert len(h.helix.creates()) == 2
    assert _statuses(h, OWN)[-1] == Failure(frozenset({"redemption"}),
                                            "Twitch no longer offers this event")


async def test_notification_for_an_unwanted_channel_is_dropped(server, make):
    """TES-37: a channel no longer watched shows nothing, even if its unsubscribe failed."""
    h = make(wanted={OWN: frozenset({"follow"}), "bob": frozenset({"follow"})})
    await server.wait_connections(1)
    await server.welcome("s1")
    await until(lambda: len(h.helix.creates()) == 2)
    h.helix.error = HelixError("delete failed", status=500)
    h.client.set_wanted({OWN: frozenset({"follow"})})
    await server.notify(FOLLOW, _follow("alice", channel="bob"), "m-bob")
    await server.notify(FOLLOW, _follow("carol"), "m-own")
    await until(lambda: len(h.messages) == 1)
    await asyncio.sleep(0.05)
    assert [m.channel_id for m in h.messages] == [OWN]


async def test_unchanged_wanted_set_does_not_resubscribe(server, make):
    """TES-41: a USERSTATE after every message doesn't bypass the retry spacing."""
    helix = FakeHelix(ids={"bob": "42"}, refuse={FOLLOW: (REFUSED, 429)})
    wanted = {"bob": frozenset({"follow"})}
    h = make(helix, wanted=wanted, sleep=FastSleep(limit=1))
    await server.wait_connections(1)
    await server.welcome("s1")
    await until(lambda: _statuses(h, "bob"))
    creates = len(helix.creates())
    for _ in range(3):
        h.client.set_wanted(dict(wanted))
    await asyncio.sleep(0.1)
    assert len(helix.creates()) == creates


async def test_client_sends_no_pings(server, make, monkeypatch):
    """M6 (re-graded Important): Twitch allows no inbound traffic but pongs."""
    seen = []
    real = eventsub.connect

    def recording_connect(url, **kwargs):
        seen.append(kwargs)
        return real(url, **kwargs)

    monkeypatch.setattr(eventsub, "connect", recording_connect)
    h = make(wanted={OWN: frozenset({"follow"})})
    await server.wait_connections(1)
    await server.welcome("s1")
    await server.reconnect(server.url + "?moved=1")
    await server.wait_connections(2)
    await server.welcome("s2", index=1)
    await until(lambda: len(seen) == 2)
    assert all(kw.get("ping_interval", "default") is None for kw in seen)
    assert h.status == []


# -- moved and silent sockets; retries per session (AVF-97..99) ------------------------

import base64  # noqa: E402
import hashlib  # noqa: E402
import time  # noqa: E402


async def test_server_move_closes_old_socket_AVF_97(server, make, monkeypatch):
    """AVF-97: after a move one socket stays open; a move with no welcome closes both and restarts."""
    h = make(wanted={OWN: frozenset({"follow"})}, sleep=FastSleep())
    await server.wait_connections(1)
    await server.welcome("s1")
    await until(lambda: len(h.helix.creates()) == 1)
    await server.reconnect(server.url + "?moved=1", index=0)
    await server.wait_connections(2)
    await server.welcome("s2", index=1)
    await until(lambda: len(server.connections) == 1)
    await asyncio.sleep(0.1)
    assert len(server.connections) == 1

    monkeypatch.setattr(eventsub, "KEEPALIVE_MARGIN", 0.2)
    await server.welcome("s2", keepalive=1)  # a short keepalive for the failing move
    await server.reconnect(server.url + "?moved=2")
    await server.wait_connections(2)
    moved = server.connections[-1]
    await until(lambda: moved not in server.connections, timeout=5)  # no welcome: closed


async def _silent_server():
    """A WebSocket server that completes the handshake and then never answers
    anything, not even a close frame (a connection Twitch no longer answers)."""
    held = []

    async def handle(reader, writer):
        held.append(writer)
        request = b""
        while b"\r\n\r\n" not in request:
            request += await reader.read(1024)
        key = next(line.split(b":", 1)[1].strip() for line in request.split(b"\r\n")
                   if line.lower().startswith(b"sec-websocket-key"))
        accept = base64.b64encode(hashlib.sha1(
            key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
        writer.write(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                     b"Connection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
        await writer.drain()
        await asyncio.Event().wait()  # silent forever

    srv = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]
    return srv, f"ws://127.0.0.1:{port}/ws", held


async def test_stop_silent_socket_at_once_AVF_98(server):
    """AVF-98: stopping a silent connection drops it at once, not after a 10-s close wait."""
    srv, url, held = await _silent_server()
    client = EventSubClient(lambda: FakeHelix(), OWN_ID, lambda m: None, lambda c, f: None,
                            ws_url=url, user_login=OWN)
    client.set_wanted({OWN: frozenset({"follow"})})
    client.start()
    try:
        await until(lambda: held)
        await asyncio.sleep(0.1)
        started = time.monotonic()
        await client.stop()
        assert time.monotonic() - started < 1.0
    finally:
        for writer in held:
            writer.close()
        srv.close()


async def test_new_session_retries_after_5s_AVF_99(server, make):
    """AVF-99: a new session's first refusal retries after 5 s, not the old session's long wait."""
    helix = FakeHelix(refuse={FOLLOW: ("refused", 403)})
    sleep = FastSleep()
    h = make(helix, wanted={OWN: frozenset({"follow"})}, sleep=sleep)
    await server.wait_connections(1)
    await server.welcome("s1")
    await until(lambda: len(sleep.delays) >= 4)
    assert sleep.delays[:4] == [5, 10, 20, 40]
    await server.close_all()
    await server.wait_connections(1)
    seen = len(sleep.delays)
    await server.welcome("s2")
    await until(lambda: any(c[4] == "s2" for c in helix.creates()))
    await until(lambda: len(sleep.delays) > seen)
    session_delays = sleep.delays[seen:]
    assert session_delays[0] == 5
    assert h.client._sync_attempt <= 1


# -- EventSub notifications mapped to chat rows (twitch-eventsub capability). ------------


TS = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def _user(**extra):
    return {"user_id": "1234", "user_login": "alice", "user_name": "Alice",
            "broadcaster_user_id": "1337", "broadcaster_user_login": "streamer",
            "broadcaster_user_name": "Streamer", **extra}


def _custom(title, cost, user_input=""):
    return _user(id="r1", user_input=user_input, status="unfulfilled",
                 reward={"id": "w1", "title": title, "cost": cost, "prompt": ""},
                 redeemed_at="2026-12-04T12:00:00Z")


def _automatic(reward_type, cost, emote=None, text=None):
    return _user(id="a1", reward={"type": reward_type, "cost": cost, "unlocked_emote": emote},
                 message={"text": text or "", "emotes": []} if text is not None else None,
                 user_input=text, redeemed_at="2026-12-04T12:00:00Z")


def _hype(**extra):
    return {"id": "h1", "broadcaster_user_id": "1337", "broadcaster_user_login": "streamer",
            "broadcaster_user_name": "Streamer", **extra}


def row_text(msg):
    return "".join(run.text for run in msg.runs if isinstance(run, TextRun))


def test_kinds_and_scopes():
    assert KINDS == {
        "follow": [(FOLLOW, "2")],
        "redemption": [(CUSTOM_REDEMPTION, "1"), (AUTOMATIC_REDEMPTION, "1")],
        "hype_train": [(HYPE_TRAIN_BEGIN, "2"), (HYPE_TRAIN_END, "2")],
    }
    assert KIND_SCOPE == {"follow": auth.FOLLOWERS_SCOPE, "redemption": auth.REDEMPTIONS_SCOPE,
                          "hype_train": auth.HYPE_TRAIN_SCOPE}
    assert kind_of(AUTOMATIC_REDEMPTION) == "redemption" and kind_of("channel.raid") is None


def test_follow_row():
    """TES-9 text: 'alice followed' as a system row, the name a clickable mention."""
    msg = event_message(FOLLOW, _user(followed_at="x"), "m1", TS)
    assert row_text(msg) == "Alice followed" and msg.plain == "Alice followed"
    assert msg.runs[0] == TextRun("Alice", mention="alice")
    assert msg.platform is Platform.TWITCH and msg.channel_id == "streamer"
    assert msg.flags & MessageFlags.SYSTEM and msg.is_system
    assert msg.author.login == "alice" and msg.author.name == "Alice"
    assert msg.id == "eventsub-m1" and msg.ts == TS
    assert msg.extra["eventsub"] == "follow" and msg.extra["feed_text"] == "followed"
    assert "usernotice" not in msg.extra


def test_custom_redemption_cost():
    """TES-10."""
    msg = event_message(CUSTOM_REDEMPTION, _custom("Hydrate", 500), "m2", TS)
    assert row_text(msg) == "Alice redeemed Hydrate (500 points)"
    assert msg.extra["eventsub"] == "redemption"
    assert msg.extra["feed_text"] == "redeemed Hydrate (500 points)"


def test_custom_redemption_one_point():
    """TES-11."""
    msg = event_message(CUSTOM_REDEMPTION, _custom("Wave", 1), "m3", TS)
    assert row_text(msg) == "Alice redeemed Wave (1 point)"


def test_redemption_text_stays_out_of_the_row():
    """TES-15: the typed text is not in the row; the feed text quotes it."""
    msg = event_message(CUSTOM_REDEMPTION, _custom("Ask a question", 100, "what's your setup?"), "m4", TS)
    assert row_text(msg) == "Alice redeemed Ask a question (100 points)"
    assert "setup" not in msg.plain
    assert msg.extra["feed_text"] == 'redeemed Ask a question (100 points): "what\'s your setup?"'


@pytest.mark.parametrize("reward_type,cost,emote,expected", [
    ("send_highlighted_message", 100, None, "highlighted their message (100 points)"),
    ("single_message_bypass_sub_mode", 50, None, "sent a message in sub-only mode (50 points)"),
    ("random_sub_emote_unlock", 200, {"id": "e1", "name": "Kappa"},
     "unlocked a random sub emote Kappa (200 points)"),
    ("chosen_sub_emote_unlock", 300, {"id": "e1", "name": "Kappa"},
     "unlocked the emote Kappa (300 points)"),
    ("chosen_modified_sub_emote_unlock", 400, {"id": "e2", "name": "KappaHD"},
     "unlocked a modified emote KappaHD (400 points)"),
    ("message_effect", 0, None, "sent a message effect (Power-up)"),
    ("gigantify_an_emote", 0, None, "gigantified an emote (Power-up)"),
    ("celebration", 0, None, "sent a celebration (Power-up)"),
])
def test_automatic_rewards(reward_type, cost, emote, expected):
    """TES-12 (gigantify) and the other automatic reward texts."""
    msg = event_message(AUTOMATIC_REDEMPTION, _automatic(reward_type, cost, emote), "m5", TS)
    assert row_text(msg) == f"Alice {expected}"
    assert msg.extra["eventsub"] == "redemption"


def test_highlighted_message_text_only_in_the_feed():
    """TES-15 for an automatic reward with text."""
    msg = event_message(AUTOMATIC_REDEMPTION, _automatic("send_highlighted_message", 100, text="hi all"),
                        "m6", TS)
    assert row_text(msg) == "Alice highlighted their message (100 points)"
    assert msg.extra["feed_text"] == 'highlighted their message (100 points): "hi all"'


@pytest.mark.parametrize("train_type,expected", [
    ("regular", "Hype train started"),
    ("golden_kappa", "Golden Kappa Train started"),
    ("treasure", "Treasure Train started"),
])
def test_hype_train_start(train_type, expected):
    """TES-13: start texts by the kind of train; no user."""
    msg = event_message(HYPE_TRAIN_BEGIN, _hype(type=train_type, level=1), "m7", TS)
    assert row_text(msg) == expected and msg.author is None
    assert msg.extra["eventsub"] == "hype_train" and msg.extra["feed_text"] == expected
    assert msg.channel_id == "streamer"


def test_hype_train_end():
    """TES-13."""
    msg = event_message(HYPE_TRAIN_END, _hype(type="regular", level=4), "m8", TS)
    assert row_text(msg) == "Hype train ended at level 4" and msg.author is None


def test_unknown_type_or_reward_is_skipped():
    assert event_message("channel.raid", _user(), "m9", TS) is None
    assert event_message(AUTOMATIC_REDEMPTION, _automatic("brand_new_reward", 10), "m10", TS) is None


# -- failure texts and retries (twitch-dashboard: failure line / reasons / retries) ----

from chattersyn.services.twitch.eventsub import (  # noqa: E402
    failure_text,
    retry_delay,
    revocation_reason,
)


def test_failure_text_names_events_in_order():
    """TES-29 and the <What> rule."""
    assert failure_text({"hype_train", "follow", "redemption"}, "no connection to Twitch") == (
        "Follows, redemptions and hype trains unavailable: no connection to Twitch.")
    assert failure_text({"follow"}, "channel not found") == (
        "Follows unavailable: channel not found.")
    assert failure_text({"redemption", "follow"}, "x") == "Follows and redemptions unavailable: x."
    assert failure_text({"hype_train"}, "x") == "Hype trains unavailable: x."


def test_failure_text_keeps_one_full_stop():
    assert failure_text({"follow"}, "Subscription already exists.") == (
        "Follows unavailable: Subscription already exists.")


def test_revocation_reasons():
    """TES-40 and the other two Twitch reasons."""
    assert revocation_reason("user_removed") == "the channel no longer exists"
    assert revocation_reason("authorization_revoked") == "access was withdrawn"
    assert revocation_reason("version_removed") == "Twitch no longer offers this event"


def test_retry_delay_doubles_to_five_minutes():
    """TES-41."""
    assert [retry_delay(n) for n in range(1, 9)] == [5, 10, 20, 40, 80, 160, 300, 300]
