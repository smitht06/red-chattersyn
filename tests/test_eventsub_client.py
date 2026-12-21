"""EventSubClient against the in-process fake EventSub server."""

from __future__ import annotations

import asyncio

import pytest
from fakeeventsub import FakeEventSubServer, FakeHelix

from chattersyn.services.twitch.eventsub import (
    AUTOMATIC_REDEMPTION,
    CUSTOM_REDEMPTION,
    FOLLOW,
    HYPE_TRAIN_BEGIN,
    HYPE_TRAIN_END,
    EventSubClient,
    Failure,
)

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
    """TES-8: a follow on the old socket before the new welcome and one on the new
    socket each arrive once; nothing is subscribed again."""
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
    """C2 / TES-39: every subscription refused -> Twitch closes with 4003; the line
    keeps Twitch's reason and retries keep doubling."""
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
    """I5: revoke the automatic-reward subscription -> the custom one is removed too,
    the reason shows, and nothing is subscribed again on this session."""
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
    """M2 (re-graded Important) / TES-37: a channel no longer watched shows nothing,
    even if its unsubscribe failed."""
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
    """M3 (re-graded Important) / TES-41: a USERSTATE after every message must not
    bypass the retry spacing."""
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
    """AVF-97: after a server move's welcome one connection stays open; a move whose
    welcome never comes closes the new socket and the old one (a fresh start follows)
    instead of leaving the new one open."""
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
    """AVF-98: stopping a connection that doesn't answer drops it at once, not after
    websockets' 10-s close wait."""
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
    """AVF-99: a session's refusals backed off to long waits; the next session's first
    refusal is tried again after 5 s, not after the old session's long wait."""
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
