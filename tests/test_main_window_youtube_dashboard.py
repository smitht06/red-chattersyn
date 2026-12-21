"""The dashboard with YouTube tabs (youtube-dashboard-section 4.x): which
sections a tab shows, the header name, the merged feed, the YouTube section."""

from __future__ import annotations

import types

import pytest
from PySide6.QtCore import QSettings, Qt

from chattersyn.config.settings import Settings
from chattersyn.models.message import Platform
from chattersyn.services.twitch import parse
from chattersyn.services.twitch.mapper import TwitchMapper
from chattersyn.services.youtube.mapper import map_item
from chattersyn.services.youtube.service import WatchState, YoutubeState
from chattersyn.ui import dashboard_controller as dc
from chattersyn.ui.main_window import MainWindow

TWITCH_ACCOUNT = types.SimpleNamespace(login="me", user_id="1", scopes=[])


def _make(tmp_path, tabs):
    w = MainWindow(Settings({"tabs": tabs}), demo=True,
                   qsettings=QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    for feed in list(w._feeds):
        feed.stop()
    w._feeds.clear()
    w._twitch = types.SimpleNamespace(helix=None, tokens=TWITCH_ACCOUNT, registry=None)
    return w


@pytest.fixture
async def ywin(qapp, tmp_path):
    """Tabs: 0 Twitch alice, 1 YouTube only, 2 alice + YouTube."""
    w = _make(tmp_path, [{"twitch_channel": "alice"}, {"youtube_target": "@alicelive"},
                         {"twitch_channel": "alice", "youtube_target": "@alicelive"}])
    for tab in w._tabs[1:]:
        tab.youtube_target = "@alicelive"  # demo mode starts no watch; the service sets it
    w._sync_dashboard_channel()
    w._dashboard_host.show_panel()
    yield w
    w.close()


def _go(w, index):
    w._notebook.setCurrentIndex(index)


def _panel(w):
    return w._dashboard_host.panel


def _visible(w):
    panel = _panel(w)
    return [s.title for s in panel.sections() if s.isVisibleTo(panel)]


def _connect_shown(w):
    panel = _panel(w)
    return panel.twitch_connect.isVisibleTo(panel)


def _live(w, index, *, channel_title="Alice Live", chat="chatA", channel_id="UCalice", **kw):
    tab = w._tabs[index]
    w._on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=kw.pop("state", WatchState.LIVE),
        video_id=kw.pop("video_id", "vid1"),
        live_chat_id=chat, channel_id=channel_id, title=kw.pop("title", "Cozy stream"),
        channel_title=channel_title, **kw))
    return tab


def _super_chat(msg_id, published, chat="chatA", name="Erin"):
    return map_item({
        "id": msg_id,
        "snippet": {"type": "superChatEvent", "liveChatId": chat, "displayMessage": "x",
                    "publishedAt": published,
                    "superChatDetails": {"amountDisplayString": "$5.00"}},
        "authorDetails": {"channelId": "UC" + name.lower(), "displayName": name},
    })


def _cheer(channel="alice", ts_ms=1764878410000):
    irc = parse.parse_irc_line(
        f"@badges=;bits=100;display-name=Dave;id=c1;login=dave;tmi-sent-ts={ts_ms};"
        f"user-id=7 :dave!dave@dave PRIVMSG #{channel} :Cheer100")
    return TwitchMapper().map(irc, channel)


# -- 4.1: layout per tab, header, merged feed ---------------------------------------------


def test_youtube_only_tab_shows_youtube_and_feed(ywin):
    """TDB-17."""
    _go(ywin, 1)
    assert _visible(ywin) == ["YouTube", "Activity feed"]


def test_twitch_only_tab_has_no_youtube_section(ywin):
    """YDB-4."""
    _go(ywin, 0)
    assert _visible(ywin) == ["Stream info", "Quick actions", "Activity feed"]


def test_dual_tab_all_sections(ywin):
    """YDB-5."""
    _go(ywin, 2)
    assert _visible(ywin) == ["Stream info", "Quick actions", "YouTube", "Activity feed"]


def test_no_account_youtube_only(ywin):
    """TDB-18."""
    ywin._twitch.tokens = None
    dc.on_account_changed(ywin)
    _go(ywin, 1)
    assert _visible(ywin) == ["YouTube", "Activity feed"]
    assert not _connect_shown(ywin)


def test_no_account_dual_tab_connect_line(ywin):
    """YDB-6."""
    ywin._twitch.tokens = None
    _go(ywin, 2)
    dc.on_account_changed(ywin)
    assert _connect_shown(ywin)
    assert _visible(ywin) == ["YouTube", "Activity feed"]


def test_connect_restores_twitch_sections(ywin):
    """TDB-19."""
    _go(ywin, 2)
    ywin._twitch.tokens = None
    dc.on_account_changed(ywin)
    assert _connect_shown(ywin)
    ywin._twitch.tokens = TWITCH_ACCOUNT
    dc.on_account_changed(ywin)
    assert not _connect_shown(ywin)
    assert _visible(ywin)[:2] == ["Stream info", "Quick actions"]


def test_header_dual_tab(ywin):
    """YDB-2."""
    _live(ywin, 2)
    _go(ywin, 2)
    assert _panel(ywin).header_title.text() == "Dashboard — alice"


def test_header_youtube_only(ywin):
    """YDB-3: the YouTube channel's name, once known."""
    _go(ywin, 1)
    assert _panel(ywin).header_title.text() == "Dashboard"
    _live(ywin, 1)
    assert _panel(ywin).header_title.text() == "Dashboard — Alice Live"
    assert ywin._dashboard_host.window.windowTitle() == "Dashboard — Alice Live"


def test_mixed_feed_order_and_logos(ywin):
    """YDB-8: Erin's newer Super Chat above dave's cheer, each with its logo."""
    _live(ywin, 2)
    _go(ywin, 2)
    dc.note_message(ywin, _cheer(ts_ms=1764878400000))  # 2025-12-04T20:00:00Z
    ywin._on_bridge_message(_super_chat("m1", "2025-12-04T20:00:05Z"))
    rows = _panel(ywin).feed.list
    assert rows.count() == 2
    assert "Erin sent a Super Chat: $5.00" in rows.item(0).text()
    assert "Dave cheered 100 bits" in rows.item(1).text()
    assert not rows.item(0).icon().isNull() and not rows.item(1).icon().isNull()


def test_feed_of_youtube_only_tab(ywin):
    _live(ywin, 1)
    _go(ywin, 1)
    ywin._on_bridge_message(_super_chat("m1", "2025-12-04T20:00:05Z"))
    assert _panel(ywin).feed.list.item(0).text().endswith("Erin sent a Super Chat: $5.00")


def test_youtube_entry_opens_youtube_card(ywin, monkeypatch):
    """YDB-41: the YouTube card, even for an entry with no row in the chat."""
    shown = []
    monkeypatch.setattr(ywin, "_show_usercard",
                        lambda msg, login, from_row=True: shown.append(msg))
    _live(ywin, 2)
    _go(ywin, 2)
    ywin._on_bridge_message(_super_chat("m1", "2025-12-04T20:00:05Z"))
    entry = dc._state(ywin).feed.merged(["yt:UCalice"])[0]
    _panel(ywin).feed.entry_clicked.emit(entry)
    assert shown[-1].platform is Platform.YOUTUBE
    assert shown[-1].author.user_id == "UCerin"
    tab = ywin._tabs[2]
    tab.view.message_model.clear() if hasattr(tab.view.message_model, "clear") else None
    ywin._open_usercard_by_login(tab, "ucnobody", platform=Platform.YOUTUBE,
                                 name="Nobody", user_id="UCnobody")
    assert shown[-1].platform is Platform.YOUTUBE
    assert shown[-1].author.user_id == "UCnobody"
    assert shown[-1].author.name == "Nobody"


def test_message_without_channel_id_ignored(ywin):
    """Review focus 1: a YouTube row before the tab knows its channel id."""
    tab = ywin._tabs[1]
    tab.youtube_live_chat_id = "chatA"  # chat known, channel id not yet
    _go(ywin, 1)
    ywin._on_bridge_message(_super_chat("m1", "2025-12-04T20:00:05Z"))
    assert dc._state(ywin).feed.merged(["yt:UCalice"]) == []


# -- 4.2: YouTube section state, subscriber count, Connect YouTube ------------------------

import asyncio  # noqa: E402
import datetime as dt  # noqa: E402

from chattersyn.core import tasks  # noqa: E402
from chattersyn.services.youtube.quota import Pool  # noqa: E402
from chattersyn.ui import youtube_dashboard_controller as yc  # noqa: E402

RESUME = dt.datetime(2026, 12, 5, 17, 5, tzinfo=dt.UTC)


class FakeYtApi:
    def __init__(self):
        self.calls: list[tuple] = []
        self.subs = {"UCalice": {"subscriberCount": "12300", "hiddenSubscriberCount": False},
                     "UCbob": {"subscriberCount": "5", "hiddenSubscriberCount": False}}
        self.fail = False
        self.gate: asyncio.Event | None = None

    async def channel_by_id(self, channel_id):
        self.calls.append(("channel", channel_id))
        if self.gate is not None:
            await self.gate.wait()
        if self.fail:
            raise RuntimeError("network down")
        return {"items": [{"id": channel_id, "statistics": self.subs.get(channel_id, {})}]}

    async def videos(self, video_id, *, signin=False):
        self.calls.append(("videos", video_id, signin))
        return {"items": []}


class FakeYouTube:
    def __init__(self):
        self.api = FakeYtApi()
        self.readable = True
        self.used_up: set[Pool] = set()
        self.shared_builtin = True  # a shared run-out is the built-in client's
        self.own = "UCme"
        self.tokens = object()

    def can_read(self):
        return self.readable

    async def load_identity(self):  # the window retries it while no identity is known
        return None

    def shared_limit_reached(self):
        return Pool.SHARED in self.used_up and self.shared_builtin

    def public_pool(self):
        return Pool.SHARED

    def pool_resume_at(self, pool):
        return RESUME if pool in self.used_up else None

    def self_channel_id(self):
        return self.own

    def owns_channel(self, channel_id):
        return bool(channel_id) and channel_id == self.own

    def set_on_screen(self, *_a):
        pass

    def watch(self, *_a):
        pass

    def unwatch(self, *_a):
        pass

    async def stop(self):
        pass


async def _settle():
    for _ in range(20):
        pending = tasks.running()
        if not pending:
            return
        await asyncio.gather(*pending, return_exceptions=True)
        await asyncio.sleep(0)


@pytest.fixture
async def yt(qapp, tmp_path):
    """Tabs: 0 Twitch alice, 1 YouTube @alicelive, 2 YouTube @bob; fake YouTube
    service; panel shown on tab 1."""
    w = _make(tmp_path, [{"twitch_channel": "alice"}, {"youtube_target": "@alicelive"},
                         {"youtube_target": "@bob"}])
    for tab, target in zip(w._tabs[1:], ("@alicelive", "@bob"), strict=True):
        tab.youtube_target = target
    w._youtube = FakeYouTube()
    w.fake_yt = w._youtube
    _go(w, 1)
    yield w
    w._youtube = None
    w.close()


def _section(w):
    return _panel(w).youtube


def test_format_time_is_locale_short_time():
    from PySide6.QtCore import QLocale as _L
    from PySide6.QtCore import QTime as _T
    local = RESUME.astimezone()
    assert yc._format_time(RESUME) == _L().toString(_T(local.hour, local.minute),
                                                    _L.FormatType.ShortFormat)


def _subs_reads(w):
    return [c for c in w.fake_yt.api.calls if c[0] == "channel"]


async def test_live_state_painted(yt):
    """YDB-10."""
    start = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=12, seconds=34)
    _live(yt, 1, viewers=2345, started_at=start, likes=87)
    yt._dashboard_host.show_panel()
    await _settle()
    s = _section(yt)
    assert s.channel_label.text() == "Alice Live"
    assert s.state_label.text() == "Live"
    assert s.viewers_label.text() == "2,345 viewers"
    assert s.uptime_label.text() in ("0:12:34", "0:12:35")
    assert s.likes_label.text() == "87 likes"
    assert s.title_label.text() == "Cozy stream"


async def test_no_likes_reported(yt):
    """YDB-12."""
    _live(yt, 1, viewers=5, started_at=dt.datetime.now(dt.UTC), likes=None)
    yt._dashboard_host.show_panel()
    assert not _section(yt).likes_label.isVisibleTo(_section(yt))


async def test_no_extra_video_reads(yt):
    """YDB-13: the section reads nothing about the video itself."""
    _live(yt, 1, viewers=5, started_at=dt.datetime.now(dt.UTC), likes=3)
    yt._dashboard_host.show_panel()
    for _ in range(3):
        yc._subscriber_tick(yt)
        _live(yt, 1, viewers=6, started_at=dt.datetime.now(dt.UTC), likes=4)
    await _settle()
    assert not [c for c in yt.fake_yt.api.calls if c[0] == "videos"]


async def test_subscribers_shown(yt):
    """YDB-14."""
    _live(yt, 1)
    yt._dashboard_host.show_panel()
    await _settle()
    assert _section(yt).subscribers_label.text() == "12,300 subscribers"


async def test_subscribers_hidden(yt):
    """YDB-15."""
    yt.fake_yt.api.subs["UCalice"] = {"hiddenSubscriberCount": True}
    _live(yt, 1)
    yt._dashboard_host.show_panel()
    await _settle()
    assert _section(yt).subscribers_label.text() == "Subscribers hidden"


async def test_three_reads_in_25_minutes(yt):
    """YDB-16: on show, then at 10 and 20 minutes."""
    _live(yt, 1)
    yt._dashboard_host.show_panel()
    await _settle()
    assert yc._state(yt).timer.interval() == yc.SUBSCRIBER_INTERVAL_MS == 600_000
    assert yc._state(yt).timer.isActive()
    yc._subscriber_tick(yt)
    yc._subscriber_tick(yt)
    await _settle()
    assert len(_subs_reads(yt)) == 3


async def test_folded_section_still_reads(yt):
    _live(yt, 1)
    yt._dashboard_host.show_panel()
    _section(yt).set_folded(True)
    await _settle()
    yc._subscriber_tick(yt)
    await _settle()
    assert len(_subs_reads(yt)) == 2


async def test_only_shown_tab_read(yt):
    """YDB-17."""
    _live(yt, 1)
    _live(yt, 2, channel_title="Bob", chat="chatB", channel_id="UCbob")
    yt._dashboard_host.show_panel()
    await _settle()
    assert _subs_reads(yt) == [("channel", "UCalice")]


async def test_hidden_panel_reads_nothing(yt):
    """YDB-18."""
    _live(yt, 1)
    _live(yt, 2, channel_title="Bob", chat="chatB", channel_id="UCbob")
    yc._subscriber_tick(yt)
    _go(yt, 2)
    await _settle()
    assert _subs_reads(yt) == []
    assert not yc._state(yt).timer.isActive()


async def test_scheduled_offline_quota_texts(yt):
    """YDB-19, YDB-20, YDB-21."""
    start = dt.datetime(2026, 12, 5, 20, 0, tzinfo=dt.UTC)
    yt._dashboard_host.show_panel()
    _live(yt, 1, state=WatchState.UPCOMING, scheduled_start=start)
    s = _section(yt)
    assert s.state_label.text() == f"Scheduled for {yc.format_when(start)}"
    assert s.title_label.text() == "Cozy stream"
    _live(yt, 1, state=WatchState.OFFLINE)
    assert s.state_label.text() == "Offline"
    for label in (s.viewers_label, s.uptime_label, s.likes_label):
        assert not label.isVisibleTo(s)
    _live(yt, 1, state=WatchState.QUOTA_EXHAUSTED, resume_at=RESUME, quota_pool=Pool.KEY)
    local = yc._format_time(RESUME)  # the locale's short time
    assert s.state_label.text() == f"Waiting for YouTube quota until {local}"


async def test_shared_quota_wait_text(yt):
    """GSI-17: the tab waits for the shared pool's run-out under the built-in client:
    the section says the quota it waits for is shared."""
    yt._dashboard_host.show_panel()
    _live(yt, 1, state=WatchState.QUOTA_EXHAUSTED, resume_at=RESUME,
          quota_pool=Pool.SHARED, shared_limit=True)
    local = yc._format_time(RESUME)  # the locale's short time
    assert _section(yt).state_label.text() == f"Waiting for shared YouTube quota until {local}"


async def test_connect_youtube_link(yt, monkeypatch):
    """YDB-22: nothing to read with -> the Connect YouTube link starts sign-in."""
    yt.fake_yt.readable = False
    yt._dashboard_host.show_panel()
    s = _section(yt)
    assert s.connect_button.isVisibleTo(s)
    started = []
    monkeypatch.setattr(yt, "_connect_youtube", lambda: started.append(True))
    s.connect_button.click()
    assert started == [True]


async def test_connect_then_stream_shown(yt):
    """YDB-23: after sign-in the section shows the stream without a restart."""
    yt.fake_yt.readable = False
    yt._dashboard_host.show_panel()
    _live(yt, 1, state=WatchState.AUTH_REQUIRED, channel_title="", chat="", channel_id="")
    assert _section(yt).connect_button.isVisibleTo(_section(yt))
    yt.fake_yt.readable = True
    yt._on_auth_state("youtube", True, "connected")
    _live(yt, 1)
    s = _section(yt)
    assert not s.connect_button.isVisibleTo(s)
    assert s.state_label.text() == "Live"


async def test_channel_and_title_after_end(yt):
    """YDB-46."""
    yt._dashboard_host.show_panel()
    _live(yt, 1)
    _live(yt, 1, state=WatchState.ENDED, channel_title="", title="")
    s = _section(yt)
    assert s.channel_label.text() == "Alice Live"
    assert s.title_label.text() == "Cozy stream"
    assert s.state_label.text() == "Stream ended"


async def test_checking_shows_no_channel(yt):
    """YDB-47."""
    yt._dashboard_host.show_panel()
    s = _section(yt)
    assert s.state_label.text() == "Checking…"
    assert not s.channel_label.isVisibleTo(s)
    assert not s.title_label.isVisibleTo(s)


async def test_failed_read_keeps_count(yt):
    """YDB-48."""
    _live(yt, 1)
    yt._dashboard_host.show_panel()
    await _settle()
    yt.fake_yt.api.fail = True
    yc._subscriber_tick(yt)
    await _settle()
    assert _section(yt).subscribers_label.text() == "12,300 subscribers"


async def test_read_waits_for_channel(yt):
    """YDB-49."""
    yt._dashboard_host.show_panel()
    await _settle()
    assert _subs_reads(yt) == []
    _live(yt, 1)
    await _settle()
    assert _subs_reads(yt) == [("channel", "UCalice")]


async def test_pool_used_up_skips_read(yt):
    """YDB-50."""
    _live(yt, 1)
    yt._dashboard_host.show_panel()
    await _settle()
    yt.fake_yt.used_up.add(Pool.SHARED)
    yc._subscriber_tick(yt)
    await _settle()
    assert len(_subs_reads(yt)) == 1
    assert _section(yt).subscribers_label.text() == "12,300 subscribers"


async def test_cached_count_on_return(yt):
    """YDB-57."""
    _live(yt, 1)
    _live(yt, 2, channel_title="Bob", chat="chatB", channel_id="UCbob")
    yt._dashboard_host.show_panel()
    await _settle()
    _go(yt, 2)
    await _settle()
    yt.fake_yt.api.gate = asyncio.Event()
    _go(yt, 1)
    assert _section(yt).subscribers_label.text() == "12,300 subscribers"  # at once
    yt.fake_yt.api.gate.set()
    await _settle()
    assert _subs_reads(yt)[-1] == ("channel", "UCalice")


async def test_late_subscriber_answer_not_painted(yt):
    """Review focus 2: an answer for tab 1 arriving after a switch to tab 2."""
    _live(yt, 1)
    _live(yt, 2, channel_title="Bob", chat="chatB", channel_id="UCbob")
    yt.fake_yt.api.gate = asyncio.Event()
    yt._dashboard_host.show_panel()
    await asyncio.sleep(0)
    _go(yt, 2)
    yt.fake_yt.api.gate.set()
    await _settle()
    assert _section(yt).subscribers_label.text() == "5 subscribers"


async def test_no_timer_after_close(yt):
    """Review focus 4."""
    _live(yt, 1, viewers=5, started_at=dt.datetime.now(dt.UTC), likes=1)
    yt._dashboard_host.show_panel()
    await _settle()
    from chattersyn.ui import dashboard_controller
    dashboard_controller.stop(yt)
    assert not yc._state(yt).timer.isActive()
    assert not _section(yt)._timer.isActive()


# -- 4.3: editing, category list, saving ---------------------------------------------------

import json  # noqa: E402

import httpx  # noqa: E402

from chattersyn.services.youtube.api import YouTubeApi  # noqa: E402
from chattersyn.services.youtube.quota import QuotaTracker  # noqa: E402

CATEGORY_ITEMS = [
    {"id": "20", "snippet": {"title": "Gaming", "assignable": True}},
    {"id": "24", "snippet": {"title": "Entertainment", "assignable": True}},
    {"id": "18", "snippet": {"title": "Short Movies", "assignable": False}},
]


class FakeYouTubeHttp:
    """A YouTube Data API behind httpx.MockTransport: the real YouTubeApi runs."""

    def __init__(self):
        self.snippet = {"title": "Cozy stream", "categoryId": "24", "description": "desc",
                        "tags": ["cozy"], "channelId": "UCme", "publishedAt": "x",
                        "liveBroadcastContent": "live"}
        self.puts: list[dict] = []
        self.refuse = ""
        self.category_calls = 0
        self.gate: asyncio.Event | None = None

    async def handler(self, request):
        path = request.url.path
        if path.endswith("/channels"):
            return httpx.Response(200, json={"items": [{"statistics": {
                "subscriberCount": "10"}}]})
        if path.endswith("/videoCategories"):
            self.category_calls += 1
            return httpx.Response(200, json={"items": CATEGORY_ITEMS})
        if path.endswith("/videos") and request.method == "GET":
            return httpx.Response(200, json={"items": [{"id": "vid1",
                                                        "snippet": dict(self.snippet)}]})
        if path.endswith("/videos") and request.method == "PUT":
            if self.gate is not None:
                await self.gate.wait()
            if self.refuse:
                return httpx.Response(400, json={"error": {
                    "message": self.refuse, "errors": [{"reason": "invalidTitle"}]}})
            body = json.loads(request.content)
            self.puts.append(body)
            self.snippet.update(body["snippet"])
            return httpx.Response(200, json=body)
        return httpx.Response(404, json={"error": {"message": "nope"}})


def _use_http(w) -> FakeYouTubeHttp:
    http = FakeYouTubeHttp()

    async def token():
        return "tok"

    client = httpx.AsyncClient(transport=httpx.MockTransport(http.handler),
                               base_url="https://www.googleapis.com/youtube/v3")
    w.fake_yt.api = YouTubeApi(token, QuotaTracker(), client=client)
    return http


def _own(w, index=1, **kw):
    kw.setdefault("viewers", 5)
    kw.setdefault("started_at", dt.datetime.now(dt.UTC))
    kw.setdefault("category_id", "24")
    return _live(w, index, channel_title="Me", channel_id="UCme", **kw)


async def _shown_own(w, **kw):
    http = _use_http(w)
    _own(w, **kw)
    w._dashboard_host.show_panel()
    await _settle()
    return http


async def test_enter_saves_title(yt, qtbot):
    """YDB-24."""
    http = await _shown_own(yt)
    s = _section(yt)
    s.title_edit.setText("")
    qtbot.keyClicks(s.title_edit, "Speedrun night")
    qtbot.keyClick(s.title_edit, Qt.Key.Key_Return)
    await _settle()
    assert http.puts[-1]["snippet"]["title"] == "Speedrun night"
    assert s.edited_fields() == set()
    assert s.status.text() == "Title set to Speedrun night."


async def test_category_pick_saved(yt):
    """YDB-25."""
    http = await _shown_own(yt)
    s = _section(yt)
    s.category_combo.setCurrentIndex(s.category_combo.findData("20"))
    s.category_combo.activated.emit(s.category_combo.currentIndex())
    s.save_button.click()
    await _settle()
    assert http.puts[-1]["snippet"]["categoryId"] == "20"
    assert s.status.text() == "Category set to Gaming."


async def test_title_only_keeps_category_description_tags(yt, qtbot):
    """YDB-26: the snippet goes back whole, with only the title changed."""
    http = await _shown_own(yt)
    s = _section(yt)
    qtbot.keyClicks(s.title_edit, "!")
    s.save_button.click()
    await _settle()
    sent = http.puts[-1]["snippet"]
    assert sent["title"] == "Cozy stream!"
    assert sent["categoryId"] == "24"
    assert sent["description"] == "desc" and sent["tags"] == ["cozy"]
    assert "publishedAt" not in sent and "channelId" not in sent  # read-only fields stay home


async def test_scheduled_editable(yt):
    """YDB-27."""
    await _shown_own(yt, state=WatchState.UPCOMING,
                     scheduled_start=dt.datetime(2026, 12, 5, 20, tzinfo=dt.UTC))
    s = _section(yt)
    assert s.title_edit.isVisibleTo(s) and s.category_combo.isVisibleTo(s)


async def test_other_channel_not_editable(yt):
    """YDB-28."""
    _live(yt, 1)
    yt._dashboard_host.show_panel()
    s = _section(yt)
    assert s.title_label.isVisibleTo(s)
    for widget in (s.title_edit, s.category_combo, s.save_button, s.revert_button):
        assert not widget.isVisibleTo(s)


async def test_ended_not_editable(yt):
    """YDB-29."""
    await _shown_own(yt)
    _own(yt, state=WatchState.ENDED)
    s = _section(yt)
    assert s.title_label.isVisibleTo(s) and not s.title_edit.isVisibleTo(s)


async def test_category_list_read_once(yt):
    """YDB-32: two own streams, one read."""
    http = await _shown_own(yt)
    _live(yt, 2, channel_title="Me", chat="chatB", channel_id="UCme", category_id="20")
    _go(yt, 2)
    await _settle()
    assert http.category_calls == 1
    assert _section(yt).category_combo.currentText() == "Gaming"


async def test_check_keeps_edits(yt, qtbot):
    """YDB-33."""
    await _shown_own(yt)
    s = _section(yt)
    qtbot.keyClicks(s.title_edit, " night")
    _own(yt, title="Changed on YouTube")
    assert s.title_edit.text() == "Cozy stream night"
    assert "title" in s.edited_fields()


async def test_edits_survive_tab_switch(yt, qtbot):
    """YDB-34: through another own stream's tab, whose fields are its own."""
    await _shown_own(yt)
    _live(yt, 2, channel_title="Me", chat="chatB", channel_id="UCme", title="Other show",
          category_id="20")
    s = _section(yt)
    qtbot.keyClicks(s.title_edit, " night")
    _go(yt, 2)
    assert s.title_edit.text() == "Other show" and s.edited_fields() == set()
    _go(yt, 1)
    assert s.title_edit.text() == "Cozy stream night"
    assert s.title_caption.text() == "Title (edited)"


async def test_refused_save_reason(yt, qtbot):
    """YDB-36."""
    http = await _shown_own(yt)
    http.refuse = "The title is too long."
    s = _section(yt)
    qtbot.keyClicks(s.title_edit, "!")
    s.save_button.click()
    await _settle()
    assert s.status.text() == "Save failed: The title is too long."
    qtbot.wait(5500)
    assert s.status.text() == "Save failed: The title is too long."  # errors stay


async def test_save_costs_51_units(yt, qtbot):
    """YDB-37."""
    await _shown_own(yt)
    api = yt.fake_yt.api
    before = api.quota.used_in(Pool.SHARED)
    s = _section(yt)
    qtbot.keyClicks(s.title_edit, "!")
    s.category_combo.setCurrentIndex(s.category_combo.findData("20"))
    s.category_combo.activated.emit(s.category_combo.currentIndex())
    s.save_button.click()
    await _settle()
    assert api.quota.used_in(Pool.SHARED) - before == 51


async def test_quota_used_up_blocks_save(yt, qtbot):
    """YDB-38: the built-in client's shared quota is used up: nothing is sent, and the
    error says the quota is shared."""
    http = await _shown_own(yt)
    yt.fake_yt.used_up.add(Pool.SHARED)
    s = _section(yt)
    qtbot.keyClicks(s.title_edit, "!")
    s.save_button.click()
    await _settle()
    assert http.puts == []
    local = yc._format_time(RESUME)  # the locale's short time
    assert s.status.text() == f"Shared YouTube quota used up until {local}."


async def test_own_client_quota_used_up_blocks_save(yt, qtbot):
    """GSI-18: the shared pool is used up under the user's own Google client: nothing
    is sent, and the error doesn't say "Shared"."""
    http = await _shown_own(yt)
    yt.fake_yt.used_up.add(Pool.SHARED)
    yt.fake_yt.shared_builtin = False
    s = _section(yt)
    qtbot.keyClicks(s.title_edit, "!")
    s.save_button.click()
    await _settle()
    assert http.puts == []
    local = yc._format_time(RESUME)  # the locale's short time
    assert s.status.text() == f"YouTube quota used up until {local}."


async def test_current_category_shown(yt):
    """YDB-51."""
    await _shown_own(yt, category_id="20")
    assert _section(yt).category_combo.currentText() == "Gaming"


async def test_failed_list_read_retried(yt):
    """YDB-52."""
    http = _use_http(yt)
    original = http.handler

    async def failing(request):
        if request.url.path.endswith("/videoCategories"):
            http.category_calls += 1
            return httpx.Response(500, json={"error": {"message": "boom"}})
        return await original(request)

    http.handler = failing
    yt.fake_yt.api._client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: http.handler(r)),
        base_url="https://www.googleapis.com/youtube/v3")
    _own(yt)
    yt._dashboard_host.show_panel()
    await _settle()
    assert http.category_calls == 1
    assert not _section(yt).category_combo.isEnabled()
    http.handler = original
    _go(yt, 0)
    _go(yt, 1)
    await _settle()
    assert http.category_calls == 2
    assert _section(yt).category_combo.currentText() == "Entertainment"


async def test_next_video_drops_edits(yt, qtbot):
    """YDB-53."""
    await _shown_own(yt)
    s = _section(yt)
    qtbot.keyClicks(s.title_edit, " night")
    _own(yt, state=WatchState.ENDED)
    tab = yt._tabs[1]
    yt._on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.UPCOMING, video_id="vid2",
        live_chat_id="", channel_id="UCme", title="Tomorrow", channel_title="Me",
        scheduled_start=dt.datetime(2026, 12, 6, 20, tzinfo=dt.UTC)))
    assert s.title_edit.text() == "Tomorrow"
    assert s.edited_fields() == set()


async def test_editable_during_quota_wait(yt, qtbot):
    """YDB-58."""
    await _shown_own(yt)
    s = _section(yt)
    qtbot.keyClicks(s.title_edit, "!")
    _own(yt, state=WatchState.QUOTA_EXHAUSTED, resume_at=RESUME)
    assert s.title_edit.isVisibleTo(s) and s.category_combo.isVisibleTo(s)
    assert s.title_edit.text() == "Cozy stream!"


async def test_both_saved_one_line(yt):
    """YDB-59."""
    await _shown_own(yt)
    s = _section(yt)
    s.title_edit.setText("Speedrun night")
    s.title_edit.textEdited.emit("Speedrun night")
    s.category_combo.setCurrentIndex(s.category_combo.findData("20"))
    s.category_combo.activated.emit(s.category_combo.currentIndex())
    s.save_button.click()
    await _settle()
    assert s.status.text() == "Title set to Speedrun night. Category set to Gaming."


async def test_title_saves_without_list(yt, qtbot):
    """YDB-60."""
    http = _use_http(yt)
    _own(yt)
    original = http.handler

    async def no_categories(request):
        if request.url.path.endswith("/videoCategories"):
            return httpx.Response(500, json={"error": {"message": "boom"}})
        return await original(request)

    yt.fake_yt.api._client = httpx.AsyncClient(
        transport=httpx.MockTransport(no_categories),
        base_url="https://www.googleapis.com/youtube/v3")
    yt._dashboard_host.show_panel()
    await _settle()
    s = _section(yt)
    assert not s.category_combo.isEnabled() and s.category_combo.currentText() == ""
    qtbot.keyClicks(s.title_edit, "!")
    s.save_button.click()
    await _settle()
    assert http.puts[-1]["snippet"] == {"title": "Cozy stream!", "categoryId": "24",
                                        "description": "desc", "tags": ["cozy"]}


async def test_save_result_after_switch_not_painted(yt, qtbot):
    """Review focus 2."""
    http = await _shown_own(yt)
    http.gate = asyncio.Event()
    _live(yt, 2, channel_title="Bob", chat="chatB", channel_id="UCbob", video_id="vidB")
    s = _section(yt)
    qtbot.keyClicks(s.title_edit, "!")
    s.save_button.click()
    await asyncio.sleep(0.05)
    _go(yt, 2)
    http.gate.set()
    await _settle()
    assert s.status.text() == ""
    assert s.title_label.text() == "Cozy stream"  # tab 2 shows its own title
    _go(yt, 1)
    assert s.title_edit.text() == "Cozy stream!" and s.edited_fields() == set()


async def test_video_changed_during_save(yt, qtbot):
    """Review focus 3: a save for vid1 finishing after the tab moved to vid2."""
    http = await _shown_own(yt)
    http.gate = asyncio.Event()
    s = _section(yt)
    qtbot.keyClicks(s.title_edit, "!")
    s.save_button.click()
    await asyncio.sleep(0.05)
    tab = yt._tabs[1]
    yt._on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.UPCOMING, video_id="vid2",
        live_chat_id="", channel_id="UCme", title="Tomorrow", channel_title="Me",
        category_id="20"))
    http.gate.set()
    await _settle()
    assert s.title_edit.text() == "Tomorrow"
    assert s.status.text() == ""


# -- final review fixes --------------------------------------------------------------------

from PySide6.QtCore import QLocale, QTime  # noqa: E402


async def test_tab_opened_later_shows_youtube_section(yt):
    """Final review I1: a YouTube tab whose target is set after the tab became
    current (add_tab's real order) shows the section once its stream reports."""
    yt._dashboard_host.show_panel()
    tab = yt.add_tab("", "@carol")  # demo: no watch, youtube_target still ""
    assert yt._notebook.currentWidget() is tab
    tab.youtube_target = "@carol"  # what the real add_tab does after add_chat_tab
    yt._on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.LIVE, video_id="v9", live_chat_id="chatC",
        channel_id="UCcarol", title="Carol live", channel_title="Carol"))
    assert "YouTube" in _visible(yt)


async def test_identity_known_later_makes_own_stream_editable(yt):
    """Final review I2: the LIVE event came before the identity was loaded."""
    yt.fake_yt.own = ""
    _use_http(yt)
    _own(yt)
    yt._dashboard_host.show_panel()
    await _settle()
    s = _section(yt)
    assert not s.title_edit.isVisibleTo(s)
    yt.fake_yt.own = "UCme"
    yt._refresh_youtube_ownership()
    await _settle()
    assert s.title_edit.isVisibleTo(s) and s.category_combo.isVisibleTo(s)


async def test_sign_out_ends_editing(yt):
    """Final review I2: signing out of YouTube hides Save."""
    await _shown_own(yt)
    s = _section(yt)
    assert s.save_button.isVisibleTo(s)
    yt.fake_yt.own = ""
    yt._on_auth_state("youtube", False, "signed out")
    assert not s.save_button.isVisibleTo(s)


async def test_second_save_while_saving_is_ignored(yt, qtbot):
    """Final review I3: Save twice during a slow save sends one save (51 units)."""
    http = await _shown_own(yt)
    http.gate = asyncio.Event()
    api = yt.fake_yt.api
    before = api.quota.used_in(Pool.SHARED)
    s = _section(yt)
    qtbot.keyClicks(s.title_edit, "!")
    s.save_button.click()
    await asyncio.sleep(0.05)
    s.save_button.click()
    qtbot.keyClick(s.title_edit, Qt.Key.Key_Return)
    await asyncio.sleep(0.05)
    http.gate.set()
    await _settle()
    assert len(http.puts) == 1
    assert api.quota.used_in(Pool.SHARED) - before == 51


async def test_quota_times_use_locale_short_format(yt, qtbot):
    """Final review (promoted): both quota lines use the locale's short time."""
    QLocale.setDefault(QLocale(QLocale.Language.English, QLocale.Country.UnitedStates))
    try:
        local = RESUME.astimezone()
        expected = QLocale().toString(QTime(local.hour, local.minute),
                                      QLocale.FormatType.ShortFormat)
        assert expected != local.strftime("%H:%M") or local.hour < 12
        http = await _shown_own(yt)
        s = _section(yt)
        yt.fake_yt.used_up.add(Pool.SHARED)
        qtbot.keyClicks(s.title_edit, "!")
        s.save_button.click()
        await _settle()
        assert http.puts == []
        assert s.status.text() == f"Shared YouTube quota used up until {expected}."
        _own(yt, state=WatchState.QUOTA_EXHAUSTED, resume_at=RESUME)
        assert s.state_label.text() == f"Waiting for YouTube quota until {expected}"
    finally:
        QLocale.setDefault(QLocale.system())


async def test_save_keeps_audio_language(yt, qtbot):
    """Final review (promoted): videos.update resets an omitted
    defaultAudioLanguage to en-US, so the save sends it back."""
    http = await _shown_own(yt)
    http.snippet["defaultAudioLanguage"] = "de"
    http.snippet["defaultLanguage"] = "de"
    s = _section(yt)
    qtbot.keyClicks(s.title_edit, "!")
    s.save_button.click()
    await _settle()
    sent = http.puts[-1]["snippet"]
    assert sent["defaultAudioLanguage"] == "de" and sent["defaultLanguage"] == "de"


async def test_dashboard_connect_opens_box_AVF_85(yt, app_store, monkeypatch):
    """AVF-85: the YouTube section's Connect YouTube in the App Store build with no own
    client opens the App Store YouTube box, and no browser opens."""
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QMessageBox

    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url))
    yt.fake_yt.readable = False
    yt.fake_yt.auth = types.SimpleNamespace(has_own_client=lambda: False,
                                            configured=lambda: True)
    yt._dashboard_host.show_panel()
    s = _section(yt)
    s.connect_button.click()
    boxes = [b for b in yt.findChildren(QMessageBox) if b.isVisible()]
    assert [b.text().startswith("The App Store version reads public YouTube chats")
            for b in boxes] == [True]
    assert opened == []
    for box in boxes:
        box.close()


async def test_dashboard_reads_with_key_AVF_123(yt, app_store, monkeypatch):
    """AVF-123: the App Store build with no sign-in and no own key reads a public
    channel's live stream with its built-in key: the section shows it, no Connect."""
    from chattersyn import edition
    from chattersyn.services.youtube.service import YouTubeService

    monkeypatch.setattr(edition, "APP_STORE_YOUTUBE_KEY", "BUILTIN")
    real = YouTubeService(Settings({}), types.SimpleNamespace(
        get=lambda k: None, set=lambda k, v: None, delete=lambda k: None))
    try:
        yt.fake_yt.tokens = None
        yt.fake_yt.can_read = real.can_read

        async def no_identity():
            return None

        yt.fake_yt.load_identity = no_identity  # no sign-in: the window retries it
        yt._dashboard_host.show_panel()
        _live(yt, 1)
        s = _section(yt)
        assert not s.connect_button.isVisibleTo(s)
        assert s.state_label.text() == "Live"
    finally:
        await real.stop()



# -- saves follow their tab and stream (AVF-76..79) ------------------------------------------


async def test_save_finishes_while_hidden_AVF_76(yt, qtbot):
    """AVF-76: Save, hide the panel before it finishes, show it after: the title field
    shows the saved title and isn't marked as edited."""
    http = await _shown_own(yt)
    http.gate = asyncio.Event()
    s = _section(yt)
    qtbot.keyClicks(s.title_edit, "!")
    s.save_button.click()
    await asyncio.sleep(0.05)
    yt._dashboard_host.hide_panel()
    http.gate.set()
    await _settle()
    yt._dashboard_host.show_panel()
    await _settle()
    assert s.title_edit.text() == "Cozy stream!"
    assert s.edited_fields() == set()


async def test_save_needs_signin_keeps_edits_AVF_77(yt, qtbot):
    """AVF-77: a save refused because YouTube wants a new sign-in keeps the title and
    category edits, still marked as edited (also once signed in again)."""
    http = await _shown_own(yt)
    s = _section(yt)
    qtbot.keyClicks(s.title_edit, "!")
    s.category_combo.setCurrentIndex(s.category_combo.findData("20"))
    s.category_combo.activated.emit(s.category_combo.currentIndex())

    async def no_token():
        return None

    yt.fake_yt.api._get_token = no_token  # the grant is gone: 401 before any call
    s.save_button.click()
    await _settle()
    assert s.status.text().startswith("Save failed")
    yt.fake_yt.own = ""
    yt._on_auth_state("youtube", False, "youtube re-authorization required")
    _own(yt, state=WatchState.AUTH_REQUIRED)
    assert s.edited_fields() == {"title", "category"}
    assert s.title_edit.text() == "Cozy stream!"
    yt.fake_yt.own = "UCme"
    yt._refresh_youtube_ownership()
    _own(yt)
    await _settle()
    assert s.save_button.isVisibleTo(s)
    assert s.edited_fields() == {"title", "category"}
    assert s.edits() == ("Cozy stream!", "20")
    assert not http.puts


async def test_error_stays_with_its_tab_AVF_78(yt, qtbot):
    """AVF-78: a failed save's error line shows on its tab only, again on return, until
    its ✕."""
    http = await _shown_own(yt)
    http.refuse = "The title is too long."
    _live(yt, 2, channel_title="Bob", chat="chatB", channel_id="UCbob", video_id="vidB")
    s = _section(yt)
    qtbot.keyClicks(s.title_edit, "!")
    s.save_button.click()
    await _settle()
    assert s.status.text() == "Save failed: The title is too long."
    _go(yt, 2)
    assert not s.status.isVisibleTo(s)
    _go(yt, 1)
    assert s.status.isVisibleTo(s)
    assert s.status.text() == "Save failed: The title is too long."
    s.status.dismiss_button.click()
    _go(yt, 2)
    _go(yt, 1)
    assert not s.status.isVisibleTo(s)


async def test_second_tab_gets_new_title_AVF_79(yt, qtbot):
    """AVF-79: after a save on one tab, a second tab on the same stream shows the new
    title at once."""
    await _shown_own(yt)
    _own(yt, 2)  # tab 2 follows the same stream (vid1)
    s = _section(yt)
    qtbot.keyClicks(s.title_edit, "!")
    s.save_button.click()
    await _settle()
    _go(yt, 2)
    assert s.title_edit.text() == "Cozy stream!"
    assert s.title_label.text() == "Cozy stream!"


async def test_new_broadcast_category_cleared_AVF_80(yt):
    """AVF-80 (panel): a new broadcast id without a category shows no old category."""
    await _shown_own(yt, category_id="20")
    s = _section(yt)
    assert s.category_combo.currentData() == "20"
    _own(yt, video_id="vid2", category_id="")
    assert s.category_combo.currentData() in (None, "")


async def test_likes_with_first_viewers_AVF_81(yt):
    """AVF-81: the first LIVE event's likes show with its first viewer count."""
    yt._dashboard_host.show_panel()
    _live(yt, 1, viewers=12, likes=87)
    s = _section(yt)
    assert s.likes_label.isVisibleTo(s) and s.likes_label.text() == "87 likes"
    assert s.viewers_label.text() == "12 viewers"


async def test_uptime_stops_after_close_AVF_83(yt):
    """AVF-83: closing the panel stops the uptime; no later repaint starts it again,
    and neither does one after the window closed."""
    from chattersyn.ui import youtube_dashboard_controller as ydc

    yt._dashboard_host.show_panel()
    _live(yt, 1, started_at=dt.datetime.now(dt.UTC) - dt.timedelta(minutes=5))
    s = _section(yt)
    assert s._timer.isActive()
    yt._dashboard_host.hide_panel()
    assert not s._timer.isActive()
    ydc.paint(yt)  # a late repaint (a read finishing)
    _live(yt, 1, started_at=dt.datetime.now(dt.UTC) - dt.timedelta(minutes=6))
    assert not s._timer.isActive()
    yt._dashboard_host.show_panel()
    assert s._timer.isActive()
    ydc.stop(yt)  # the window closes
    assert not s._timer.isActive()
    ydc.paint(yt)
    assert not s._timer.isActive()


async def test_closed_tab_leaves_no_record_AVF_84(yt, qtbot):
    """AVF-84: a closed YouTube tab the panel showed leaves no record behind."""
    from chattersyn.ui import youtube_dashboard_controller as ydc

    await _shown_own(yt)
    tab = yt._tabs[1]
    s = _section(yt)
    qtbot.keyClicks(s.title_edit, "!")
    _go(yt, 2)  # its edits are kept for its return
    state = ydc._state(yt)
    assert tab.tab_key in state.tabs and any(k[0] == tab.tab_key for k in state.edits)
    yt._close_tab(yt._notebook.indexOf(tab))
    assert tab.tab_key not in state.tabs
    assert not any(k[0] == tab.tab_key for k in state.edits)
    assert state.painted is None or state.painted[0] != tab.tab_key
