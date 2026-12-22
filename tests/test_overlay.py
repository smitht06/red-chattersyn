"""services.overlay: the browser-source server, its chat events and its page."""

import asyncio
import contextlib
import datetime as dt
import json
import re
import socket
from pathlib import Path

import pytest

from chattersyn.models import Author, Badge, Emote, ImageRun, Message, MessageFlags, Platform, TextRun
from chattersyn.services.overlay import PAGE_PATH, OverlayServer, load_page, message_to_event

# -- OBS-2/6/7/10/11/13: the local overlay server — page, live events, replay. -----------


PAGE = b"<!doctype html><title>chat</title>"


def _event(i, text="hi", arrived=1000.0):
    return {"id": f"m{i}", "platform": "twitch", "name": "Bob", "color": None,
            "badges": [], "parts": [{"t": "text", "v": text}], "ts": "12:00",
            "arrived": arrived, "kind": "normal", "bar": None}


async def _server(**kw):
    kw.setdefault("now", lambda: 1000.0)
    server = OverlayServer(port=0, page=PAGE, **kw)
    assert await server.start()
    return server


async def _get(port, path, method="GET"):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    _OPEN.append(writer)
    writer.write(f"{method} {path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode())
    await writer.drain()
    data = await asyncio.wait_for(reader.read(), 5)
    writer.close()
    return data.decode("utf-8", "replace")


_OPEN: list = []


@pytest.fixture(autouse=True)
async def _close_streams():
    """Close every test connection, even when a test fails midway (an unclosed
    StreamWriter raises a ResourceWarning later, in some other test)."""
    yield
    while _OPEN:
        writer = _OPEN.pop()
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()


class _Stream:
    """A minimal EventSource: opens /events and parses events."""

    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer

    @classmethod
    async def open(cls, port, last_event_id=None):
        reader, writer = await asyncio.open_connection("127.0.0.1", port, limit=2 ** 20)
        extra = f"Last-Event-ID: {last_event_id}\r\n" if last_event_id else ""
        writer.write(f"GET /events HTTP/1.1\r\nHost: localhost\r\n{extra}\r\n".encode())
        await writer.drain()
        _OPEN.append(writer)
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
        stream = cls(reader, writer)
        stream.head = head.decode()
        return stream

    async def next(self):
        fields = {}
        while True:
            raw = await asyncio.wait_for(self.reader.readline(), 5)
            if raw == b"":
                raise ConnectionError("stream closed")
            line = raw.decode().rstrip("\n")
            if line == "":
                if fields:
                    return fields
                continue
            if line.startswith(":"):
                continue
            key, _, value = line.partition(":")
            fields[key] = value.lstrip(" ")

    async def next_of(self, kind):
        while True:
            event = await self.next()
            if event.get("event") == kind:
                return event

    def close(self):
        self.writer.close()


async def test_chat_page_served():
    """OBS-2."""
    server = await _server()
    try:
        reply = await _get(server.port, "/chat")
    finally:
        await server.stop()
    assert reply.startswith("HTTP/1.1 200")
    assert "text/html" in reply and reply.endswith(PAGE.decode())


async def test_unknown_path_and_method():
    server = await _server()
    try:
        assert (await _get(server.port, "/nope")).startswith("HTTP/1.1 404")
        assert (await _get(server.port, "/chat", "POST")).startswith("HTTP/1.1 405")
    finally:
        await server.stop()


async def test_events_start_with_config_then_replay():
    server = await _server()
    server.set_config({"font_size": 20})
    server.set_limits(max_messages=50, fade_seconds=30)
    server.publish_message(_event(1))
    server.publish_message(_event(2))
    try:
        stream = await _Stream.open(server.port)
        assert "text/event-stream" in stream.head
        first = await stream.next()
        assert first["event"] == "config" and json.loads(first["data"]) == {"font_size": 20}
        replay = [json.loads((await stream.next_of("message"))["data"])["id"] for _ in range(2)]
        assert replay == ["m1", "m2"]  # oldest first
        stream.close()
    finally:
        await server.stop()


async def test_replay_skips_faded_and_limits():
    clock = {"now": 1000.0}
    server = await _server(now=lambda: clock["now"])
    server.set_limits(max_messages=2, fade_seconds=30)
    server.publish_message(_event(1, arrived=900.0))  # older than 30 s: faded
    server.publish_message(_event(2, arrived=990.0))
    server.publish_message(_event(3, arrived=995.0))
    server.publish_message(_event(4, arrived=999.0))
    try:
        stream = await _Stream.open(server.port)
        await stream.next_of("config")
        ids = [json.loads((await stream.next_of("message"))["data"])["id"] for _ in range(2)]
        assert ids == ["m3", "m4"]
        stream.close()
    finally:
        await server.stop()


async def test_live_message_reaches_two_pages():
    """OBS-7, OBS-11."""
    server = await _server()
    try:
        a = await _Stream.open(server.port)
        b = await _Stream.open(server.port)
        await a.next_of("config")
        await b.next_of("config")
        server.publish_message(_event(7, "hello"))
        for stream in (a, b):
            data = json.loads((await stream.next_of("message"))["data"])
            assert data["parts"] == [{"t": "text", "v": "hello"}]
            stream.close()
    finally:
        await server.stop()


async def test_remove_event_and_buffer():
    """OBS-13: removed rows leave open pages and aren't replayed."""
    server = await _server()
    server.set_limits(max_messages=50, fade_seconds=0)
    server.publish_message(_event(1))
    try:
        live = await _Stream.open(server.port)
        await live.next_of("message")
        server.publish_remove(["m1"])
        removed = await live.next_of("remove")
        assert json.loads(removed["data"]) == ["m1"]
        live.close()
        again = await _Stream.open(server.port)
        await again.next_of("config")
        server.publish_message(_event(2))
        assert json.loads((await again.next_of("message"))["data"])["id"] == "m2"
        again.close()
    finally:
        await server.stop()


async def test_reconnect_with_last_event_id_has_no_duplicates():
    """OBS-10 / Review Focus 3."""
    server = await _server()
    server.set_limits(max_messages=50, fade_seconds=0)
    try:
        first = await _Stream.open(server.port)
        await first.next_of("config")
        server.publish_message(_event(1))
        seen = await first.next_of("message")
        first.close()
        server.publish_message(_event(2))
        back = await _Stream.open(server.port, last_event_id=seen["id"])
        await back.next_of("config")
        assert json.loads((await back.next_of("message"))["data"])["id"] == "m2"
        back.close()
    finally:
        await server.stop()


async def test_config_pushed_live():
    """OBS-16 (server side): a restyle reaches open pages."""
    server = await _server()
    try:
        stream = await _Stream.open(server.port)
        await stream.next_of("config")
        server.set_config({"font_size": 28})
        assert json.loads((await stream.next_of("config"))["data"]) == {"font_size": 28}
        stream.close()
    finally:
        await server.stop()


async def test_port_in_use():
    blocker = socket.socket()
    blocker.bind(("127.0.0.1", 0))
    blocker.listen()
    try:
        server = OverlayServer(port=blocker.getsockname()[1], page=PAGE)
        assert await server.start() is False
        assert not server.running
    finally:
        blocker.close()


async def test_binds_localhost_only():
    """OBS-6."""
    server = await _server()
    try:
        assert server.host == "127.0.0.1"
        assert all(sock.getsockname()[0] == "127.0.0.1" for sock in server.sockets)
    finally:
        await server.stop()


async def test_stuck_client_does_not_block_others():
    """Review Focus 1: a page that stops reading is dropped; others keep going."""
    server = await _server(queue_size=20)
    server.set_limits(max_messages=5, fade_seconds=0)
    try:
        stuck = await _Stream.open(server.port)  # never reads again
        live = await _Stream.open(server.port)
        await live.next_of("config")
        seen = []

        async def read_live():
            while True:
                event = await live.next_of("message")
                seen.append(json.loads(event["data"])["id"])
                if seen[-1] == "m299":
                    return
        reader = asyncio.ensure_future(read_live())
        big = "x" * 100_000
        for i in range(300):  # ~30 MB: far more than the stuck page's socket buffers
            server.publish_message(_event(i, big))
            await asyncio.sleep(0.002)
        await asyncio.wait_for(reader, 30)
        assert seen[-1] == "m299" and len(seen) == 300
        assert server.client_count == 1
        stuck.close()
        live.close()
    finally:
        await server.stop()


async def test_stop_closes_pages():
    server = await _server()
    stream = await _Stream.open(server.port)
    await stream.next_of("config")
    await server.stop()
    with pytest.raises((asyncio.IncompleteReadError, ConnectionError, TimeoutError)):
        while True:
            line = await asyncio.wait_for(stream.reader.readline(), 2)
            if line == b"":
                raise ConnectionError("closed")
    assert not server.running


# -- final-review hardening ----------------------------------------------------------------


async def _raw(port, request: bytes):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    _OPEN.append(writer)
    writer.write(request)
    await writer.drain()
    return (await asyncio.wait_for(reader.read(), 5)).decode("latin-1")


async def test_foreign_host_refused():
    """Final review #6 (DNS rebinding): only localhost names are served."""
    server = await _server()
    try:
        bad = await _raw(server.port, b"GET /chat HTTP/1.1\r\nHost: evil.example:17830\r\n\r\n")
        assert bad.startswith("HTTP/1.1 403")
        for host in (b"localhost:17830", b"127.0.0.1", b"[::1]:17830"):
            ok = await _raw(server.port, b"GET /chat HTTP/1.1\r\nHost: " + host + b"\r\n"
                            b"Connection: close\r\n\r\n")
            assert ok.startswith("HTTP/1.1 200"), host
    finally:
        await server.stop()


async def test_too_many_headers_refused():
    """Final review #5."""
    server = await _server()
    try:
        headers = b"".join(b"X-%d: y\r\n" % i for i in range(150))
        reply = await _raw(server.port, b"GET /chat HTTP/1.1\r\nHost: localhost\r\n" + headers + b"\r\n")
        assert reply.startswith("HTTP/1.1 431")
    finally:
        await server.stop()


async def test_event_ids_keep_growing_across_servers():
    """A page reconnecting with an old Last-Event-ID still gets a restarted server's rows."""
    first = await _server()
    first.publish_message(_event(1))
    last_seen = first._recent[-1][0]  # the id a page got for that row
    await first.stop()
    second = await _server()
    try:
        assert second._next_id > last_seen
    finally:
        await second.stop()


async def test_removes_are_replayed_after_reconnect():
    """Final review #10."""
    server = await _server()
    server.set_limits(max_messages=50, fade_seconds=0)
    try:
        page = await _Stream.open(server.port)
        await page.next_of("config")
        server.publish_message(_event(1))
        seen = await page.next_of("message")
        page.close()
        server.publish_remove(["m1"])  # while the page is away
        back = await _Stream.open(server.port, last_event_id=seen["id"])
        await back.next_of("config")
        assert json.loads((await back.next_of("remove"))["data"]) == ["m1"]
    finally:
        await server.stop()


# -- OBS-9, OBS-21: chat rows become overlay events; app notes and removed rows don't. ---


TS = dt.datetime(2026, 11, 11, 14, 5, 9)


def _row(text="hello", *, platform=Platform.TWITCH, author=None, **kw):
    author = author if author is not None else Author(name="Bob", login="bob", color="#ff0000")
    return Message.text(platform, "alice", author, text, ts=TS, id=kw.pop("id", "m1"), **kw)


def test_normal_row():
    event = message_to_event(_row(), now=100.0)
    assert event == {
        "id": "m1", "platform": "twitch", "name": "Bob", "color": "#ff0000",
        "badges": [], "parts": [{"t": "text", "v": "hello"}], "ts": "14:05",
        "arrived": 100.0, "kind": "normal", "bar": None, "amount": "",
    }


def test_action_row():
    event = message_to_event(_row(flags=MessageFlags.ACTION))
    assert event["kind"] == "action"


def test_emote_and_badge_urls():
    emote = Emote(id="1", name="Kappa", provider="twitch",
                  urls={"1x": "https://cdn.test/k1.png", "2x": "https://cdn.test/k2.png"})
    author = Author(name="Bob", login="bob", badges=[
        Badge(set_id="sub", version_id="1", title="Subscriber",
              urls={"1x": "https://cdn.test/b1.png", "2x": "https://cdn.test/b2.png"}),
        Badge(set_id="yt", version_id="owner", title="Owner"),  # no art: dropped
    ])
    msg = _row(author=author)
    msg.runs = [TextRun("hi "), ImageRun(emote=emote, alt="Kappa")]
    event = message_to_event(msg)
    assert event["parts"] == [{"t": "text", "v": "hi "},
                              {"t": "emote", "url": "https://cdn.test/k2.png", "name": "Kappa"}]
    assert event["badges"] == [{"url": "https://cdn.test/b2.png", "title": "Subscriber"}]


def test_non_http_urls_dropped():
    emote = Emote(id="1", name="Evil", provider="7tv", urls={"1x": "javascript:alert(1)"})
    author = Author(name="Bob", login="bob", badges=[
        Badge(set_id="x", version_id="1", title="X", urls={"1x": "data:image/png;base64,AA"})])
    msg = _row(author=author)
    msg.runs = [ImageRun(emote=emote, alt="Evil")]
    event = message_to_event(msg)
    assert event["parts"] == [{"t": "text", "v": "Evil"}]
    assert event["badges"] == []


def test_twitch_sub_row():
    msg = _row("Bob subscribed for 3 months!", flags=MessageFlags.SUBSCRIPTION,
               extra={"msg_id": "resub"})
    event = message_to_event(msg)
    assert event["kind"] == "sub" and event["bar"] == "#00b3ff"


def test_announcement_colour():
    msg = _row("Stream soon", flags=MessageFlags.ANNOUNCEMENT,
               extra={"msg_id": "announcement", "color": "blue"})
    assert message_to_event(msg)["bar"] == "#1e90ff"


def test_raid_without_author():
    msg = Message.system(Platform.TWITCH, "alice", "carol is raiding with 12 viewers!",
                         ts=TS, id="r1", extra={"msg_id": "raid", "viewers": 12,
                                                          "usernotice": True})
    event = message_to_event(msg)
    assert event["kind"] == "raid" and event["name"] == ""
    assert event["parts"] == [{"t": "text", "v": "carol is raiding with 12 viewers!"}]


def test_youtube_superchat():
    msg = _row("$5.00 great stream", platform=Platform.YOUTUBE,
               author=Author(name="Dan", login="dan"),
               flags=MessageFlags.SUPERCHAT, extra={"youtube_type": "superChatEvent"})
    event = message_to_event(msg)
    assert event["platform"] == "youtube" and event["kind"] == "superchat"
    assert event["bar"] == "#f6c344" and event["color"] is None


def test_app_note_is_not_shown():
    """OBS-9: the app's own notes never reach the overlay."""
    note = Message.system(Platform.TWITCH, "alice", "Twitch connected", ts=TS)
    assert message_to_event(note) is None
    assert message_to_event(Message.system(Platform.SYSTEM, "", "Saved", ts=TS)) is None


def test_removed_rows_are_not_shown():
    assert message_to_event(_row(flags=MessageFlags.DELETED)) is None
    assert message_to_event(_row(flags=MessageFlags.DISABLED)) is None


def test_markup_stays_text():
    """OBS-21."""
    text = "<img src=x onerror=alert(1)>"
    assert message_to_event(_row(text))["parts"] == [{"t": "text", "v": text}]


# -- final-review fixes -----------------------------------------------------------------


def test_twitch_notice_is_not_shown():
    """Twitch NOTICE rows never reach the page."""
    for msg_id in ("msg_duplicate", "msg_ratelimit", "ban_success", "slow_on"):
        notice = Message.system(Platform.TWITCH, "alice", "You are sending messages too fast.",
                                ts=TS, extra={"msg_id": msg_id})
        assert message_to_event(notice) is None, msg_id


def test_twitch_usernotice_raid_shown():
    raid = Message.system(Platform.TWITCH, "alice", "carol is raiding!", ts=TS, id="r2",
                          extra={"msg_id": "raid", "usernotice": True})
    assert message_to_event(raid)["kind"] == "raid"


def test_youtube_moderation_notes_not_shown():
    """Final review #2: tombstones, removals, chat ended aren't shown on stream."""
    for kind in ("messageDeletedEvent", "userBannedEvent", "chatEndedEvent"):
        note = Message.system(Platform.YOUTUBE, "lc", "Bob was removed from chat", ts=TS,
                              extra={"youtube_type": kind})
        assert message_to_event(note) is None, kind


def test_youtube_utc_time_shown_in_local_time(monkeypatch):
    """Final review #3: YouTube times are UTC-aware; the page shows local time."""
    import os
    import time as time_mod
    if not hasattr(time_mod, "tzset"):
        return
    old = os.environ.get("TZ")
    os.environ["TZ"] = "America/New_York"
    time_mod.tzset()
    try:
        msg = _row(platform=Platform.YOUTUBE, author=Author(name="Dan", login="dan"))
        msg.ts = dt.datetime(2026, 11, 11, 17, 5, tzinfo=dt.UTC)
        assert message_to_event(msg)["ts"] == "12:05"
    finally:
        if old is None:
            del os.environ["TZ"]
        else:
            os.environ["TZ"] = old
        time_mod.tzset()


def test_superchat_amount_included():
    """D12: the Super Chat amount is shown even when there's a comment."""
    msg = _row("great stream", platform=Platform.YOUTUBE, author=Author(name="Dan", login="dan"),
               flags=MessageFlags.SUPERCHAT,
               extra={"youtube_type": "superChatEvent",
                      "superchat": {"amountDisplayString": "$5.00", "userComment": "great stream"}})
    assert message_to_event(msg)["amount"] == "$5.00"


def test_eventsub_rows_stay_off_the_page():
    """TES-36: follow and redemption rows stay off the page; a redemption's chat message shows."""
    from chattersyn.models import Author, Message
    from chattersyn.services.twitch.eventsub import event_message

    ts = dt.datetime(2026, 12, 4, 12, 0, tzinfo=dt.UTC)
    base = {"user_login": "alice", "user_name": "Alice", "broadcaster_user_login": "me"}
    follow = event_message("channel.follow", base, "f1", ts)
    redemption = event_message("channel.channel_points_custom_reward_redemption.add", {
        **base, "user_input": "what's your setup?",
        "reward": {"title": "Ask a question", "cost": 100}}, "r1", ts)
    chat = Message.text(Platform.TWITCH, "me", Author(name="Alice", login="alice"),
                        "what's your setup?", id="c1")
    assert message_to_event(follow) is None
    assert message_to_event(redemption) is None
    assert message_to_event(chat) is not None


# -- OBS-15/16/17/18/19/20/21/23/24/26: the overlay page itself (static checks; ----------
# behaviour is exercised in a browser during the manual check).


ROOT = Path(__file__).resolve().parent.parent


def _page() -> str:
    return load_page().decode("utf-8")


def test_page_is_the_shipped_asset():
    assert PAGE_PATH.name == "chat.html" and PAGE_PATH.exists()
    assert "<title>" in _page()


def test_page_listens_to_events():
    """OBS-26: EventSource reconnects by itself and keeps the rows."""
    page = _page()
    assert "new EventSource(\"/events\")" in page
    for kind in ('"config"', '"message"', '"remove"'):
        assert f"addEventListener({kind}" in page


def test_page_inserts_text_with_textcontent_only():
    """Review Focus 4 / OBS-21: chat content can never become markup or code."""
    page = _page()
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write",
                   "eval(", "new Function"):
        assert banned not in page, banned
    assert ".textContent" in page


def test_platform_icons_inline():
    page = _page()
    assert "#9146ff" in page.lower() and "#ff0000" in page.lower()


def test_defaults_match_settings():
    """OBS-15: the page's own fallback look is the default look."""
    page = _page()
    assert "--size: 20px" in page
    assert "--text: #ffffff" in page
    assert "--bg: transparent" in page


def test_appearance_switches_present():
    """OBS-16..20, 23, 24: every setting the page reads."""
    page = _page()
    for key in ("font_family", "font_size", "text_color", "background",
                "background_fills_source", "outline",
                "show_platform_icons", "show_badges", "show_emotes", "show_timestamps",
                "fade_seconds", "max_messages"):
        assert re.search(rf"\b{key}\b", page), key


def test_pyinstaller_bundles_the_page():
    spec = (ROOT / "chattersyn.spec").read_text(encoding="utf-8")
    assert '"overlay" / "chat.html"' in spec


def test_background_fills_the_whole_source():
    """The background fills the window, on a layer OBS's default CSS can't override."""
    page = _page()
    assert '<div id="bg"></div>' in page
    assert re.search(r"#bg \{[^}]*inset: 0;[^}]*background: var\(--bg\)", page)
    row_rule = re.search(r"\.row \{[^}]*\}", page).group(0)
    assert "background" not in row_rule


def test_background_can_sit_behind_messages_only():
    """User request: a switch between the whole source and just the messages."""
    page = _page()
    assert re.search(r"body\.bg-rows #bg \{[^}]*display: none", page)
    assert re.search(r"body\.bg-rows \.row \{[^}]*background: var\(--bg\)", page)
    assert 'classList.toggle("bg-rows", config.background_fills_source === false)' in page


def test_fading_rule_comes_last():
    """Final review #11: .row.fading must win over .row.event's opacity."""
    page = _page()
    assert page.index(".row.fading") > page.index(".row.event")


def test_page_path_is_the_bundled_page():
    """The server serves the page from the package's assets folder."""
    assert PAGE_PATH == ROOT / "src" / "chattersyn" / "assets" / "overlay" / "chat.html"
    assert PAGE_PATH.is_file()
