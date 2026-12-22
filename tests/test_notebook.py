"""ui.notebook: tab titles, new tabs, restore, and live status."""

import asyncio
import datetime as dt
from types import SimpleNamespace

import httpx
import pytest
import respx
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QInputDialog

from chattersyn.config import Settings
from chattersyn.models import Platform
from chattersyn.services.twitch.helix import BASE, Helix
from chattersyn.services.youtube.resolver import MINE_TARGET
from chattersyn.services.youtube.watch import WatchState, YoutubeState
from chattersyn.ui.main_window import MainWindow
from chattersyn.ui.notebook import tab_title
from chattersyn.ui.tab import format_stream_status
from chattersyn.ui.tab_header import GRAY_DOT, TWITCH_DOT

# -- Tab titles, per-type new-tab creation (stream/twitch/youtube), the empty ------------
# notebook link page, streamer binding, and tab restore.


@pytest.fixture
async def win(make_window):
    """The first-run demo window: one Stream tab."""
    return make_window()


# -- title composition -----------------------------------------------------------------


@pytest.mark.parametrize("twitch, youtube, title", [
    pytest.param("forsen", "", "forsen", id="twitch-only"),
    pytest.param("forsen", "watch?v=abc123def", "forsen + watch?v=abc…", id="combo-joins-both"),
    pytest.param("", "", "", id="nothing-configured"),
    pytest.param("", "dQw4w9WgXcQ", "dQw4w9WgXcQ", id="youtube-short-no-ellipsis"),
    pytest.param("", "watch?v=abc123def", "watch?v=abc…", id="youtube-long"),
    pytest.param("", MINE_TARGET, "Your Stream", id="mine-unbound"),
    pytest.param("mylogin", MINE_TARGET, "mylogin", id="mine-bound"),
])
def test_tab_title(twitch, youtube, title):
    assert tab_title(twitch, youtube) == title


# -- notebook labels -------------------------------------------------------------------


async def test_add_tab_labels_show_only_configured_chats(win):
    twitch_only = win.add_tab("forsen", None)
    youtube_only = win.add_tab("", "dQw4w9WgXcQ")
    combo = win.add_tab("xqc", "watch?v=abc123def")
    assert win.notebook.tabText(win.notebook.indexOf(twitch_only)) == "forsen"
    assert win.notebook.tabText(win.notebook.indexOf(youtube_only)) == "dQw4w9WgXcQ"
    assert win.notebook.tabText(win.notebook.indexOf(combo)) == "xqc + watch?v=abc…"


# -- new-tab dialogs --------------------------------------------------------------------


async def test_new_twitch_tab_dialog_creates_twitch_only(win, monkeypatch):
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("xqc", True))
    win.notebook.new_twitch_tab()
    tab = win.notebook.tabs[-1]
    assert tab.twitch_channel == "xqc"
    assert tab.youtube_title == ""
    assert win.notebook.tabText(win.notebook.indexOf(tab)) == "xqc"


async def test_new_twitch_tab_dialog_empty_opens_nothing(win, monkeypatch):
    """PRF-65: an empty name opens no tab (it used to open redcyberdragon29)."""
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("", True))
    before = len(win.notebook.tabs)
    win.notebook.new_twitch_tab()
    assert len(win.notebook.tabs) == before


async def test_new_youtube_tab_dialog_creates_youtube_only(win, monkeypatch):
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("dQw4w9WgXcQ", True))
    win.notebook.new_youtube_tab()
    tab = win.notebook.tabs[-1]
    assert tab.twitch_channel == ""
    assert tab.youtube_title == "dQw4w9WgXcQ"
    assert win.notebook.tabText(win.notebook.indexOf(tab)) == "dQw4w9WgXcQ"


async def test_new_youtube_tab_dialog_empty_creates_nothing(win, monkeypatch):
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("", True))
    before = len(win.notebook.tabs)
    win.notebook.new_youtube_tab()
    assert len(win.notebook.tabs) == before


# -- streamer tabs -----------------------------------------------------------------------


async def test_new_streamer_tab_creates_streamer_tab(win):
    tab = win.notebook.new_streamer_tab()
    assert tab in win.notebook.streamer_tabs
    assert tab.twitch_channel == ""  # unbound until Twitch connects
    assert tab.youtube_title == "Your Stream"  # the "mine:" sentinel never leaks
    assert win.notebook.tabText(win.notebook.indexOf(tab)) == "Your Stream"


async def test_new_streamer_tab_demo_target_unset(win):
    # Demo mode never starts a watch, so the target attribute stays empty
    # (non-demo add_tab sets it in the watch branch).
    tab = win.notebook.new_streamer_tab()
    assert tab.youtube_target == ""


async def test_notebook_plus_button_creates_streamer_tab(win):
    win.notebook.new_tab_requested.emit()
    assert win.notebook.tabs[-1] in win.notebook.streamer_tabs


async def test_hotkey_new_tab_routes_to_streamer(win):
    win.menus.hotkey_handlers()["new_tab"]()
    assert win.notebook.tabs[-1] in win.notebook.streamer_tabs


async def test_streamer_tab_binds_on_twitch_login(win):
    win.twitch = SimpleNamespace(tokens=SimpleNamespace(login="mylogin"))
    joined: list = []

    async def recorder(tab):
        joined.append(tab)

    win.notebook.join_twitch = recorder
    win.notebook.close_tab(0)  # drop the first-run default Stream tab
    win.notebook.new_streamer_tab()
    tab = win.notebook.tabs[-1]
    assert tab.twitch_channel == "mylogin"
    assert win.notebook.tabText(win.notebook.indexOf(tab)) == "mylogin"
    await asyncio.sleep(0)  # let the scheduled join run
    assert joined == [tab]


async def test_streamer_tab_binding_is_idempotent_and_sticky(win):
    win.twitch = SimpleNamespace(tokens=SimpleNamespace(login="mylogin"))
    joined: list = []

    async def recorder(tab):
        joined.append(tab)

    win.notebook.join_twitch = recorder
    win.notebook.close_tab(0)  # drop the first-run default Stream tab
    tab = win.notebook.new_streamer_tab()
    win.notebook.bind_streamer_tabs()  # re-bind pass: already bound, must be a no-op
    await asyncio.sleep(0)  # let any scheduled join run (there must be none)
    assert tab.twitch_channel == "mylogin"
    assert joined == [tab]


async def test_streamer_tab_binding_requires_tokens(win):
    win.twitch = SimpleNamespace(tokens=None)  # signed out
    tab = win.notebook.new_streamer_tab()
    assert tab.twitch_channel == ""
    win.twitch = None  # no service at all (demo)
    win.notebook.bind_streamer_tabs()  # must not crash


async def test_close_streamer_tab_removes_from_registry(win):
    tab = win.notebook.new_streamer_tab()
    win.notebook.close_tab(win.notebook.indexOf(tab))
    assert tab not in win.notebook.streamer_tabs


# -- menu --------------------------------------------------------------------------------


async def test_file_menu_offers_all_three_new_tab_types(win):
    file_menu = win.menuBar().actions()[0].menu()
    texts = [a.text() for a in file_menu.actions() if not a.isSeparator()]
    assert texts[:4] == [
        "New Stream Tab", "New Twitch Tab", "New YouTube Tab", "Close Tab"]


async def test_zoom_bindings_are_registered_hotkeys(win):
    # Zoom is in the user-editable hotkey registry (not hardcoded menu keys).
    keys = {name: s.key().toString() for name, s in win.menus.shortcuts.items()
            if name.startswith("zoom_")}
    assert keys == {"zoom_in": "Ctrl+=", "zoom_out": "Ctrl+-", "zoom_reset": "Ctrl+0"}


async def test_zoom_action_scales_ui(win):
    win.settings.set("ui_scale", 1.0)
    win.menus.zoom(1.1)
    assert win.settings.get("ui_scale", 1.0) == pytest.approx(1.1)
    win.menus.zoom(1.0, reset=True)
    assert win.settings.get("ui_scale", 1.0) == 1.0


def _wheel(angle: int, ctrl: bool) -> QWheelEvent:
    mods = Qt.KeyboardModifier.ControlModifier if ctrl else Qt.KeyboardModifier.NoModifier
    return QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, angle),
                       Qt.MouseButton.NoButton, mods, Qt.ScrollPhase.NoScrollPhase, False)


async def test_ctrl_wheel_zooms_in_and_out(win):
    win.settings.set("ui_scale", 1.0)
    assert win.eventFilter(win, _wheel(120, ctrl=True)) is True  # up -> zoom in
    assert win.settings.get("ui_scale", 1.0) == pytest.approx(1.1)
    assert win.eventFilter(win, _wheel(-120, ctrl=True)) is True  # down -> zoom out
    assert win.settings.get("ui_scale", 1.0) == pytest.approx(1.0, abs=1e-6)


async def test_plain_wheel_is_not_consumed(win):
    win.settings.set("ui_scale", 1.0)
    assert win.eventFilter(win, _wheel(120, ctrl=False)) is False
    assert win.settings.get("ui_scale", 1.0) == 1.0


# -- empty state -------------------------------------------------------------------------


async def test_empty_page_replaces_notebook_when_last_tab_closes(win):
    assert win.notebook.stack.currentWidget() is win.notebook
    win.notebook.close_tab(0)
    assert win.notebook.stack.currentWidget() is win.notebook.empty_page
    win.add_tab("xqc", None)
    assert win.notebook.stack.currentWidget() is win.notebook


async def test_empty_page_links_create_tabs(win, monkeypatch):
    win.notebook.close_tab(0)
    assert win.notebook.stack.currentWidget() is win.notebook.empty_page

    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("xqc", True))
    win.notebook.empty_page.new_twitch.emit()
    assert win.notebook.tabs[-1].twitch_channel == "xqc"
    assert win.notebook.stack.currentWidget() is win.notebook

    win.notebook.close_tab(win.notebook.count() - 1)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("dQw4w9WgXcQ", True))
    win.notebook.empty_page.new_youtube.emit()
    tab = win.notebook.tabs[-1]
    assert tab.twitch_channel == ""
    assert tab.youtube_title == "dQw4w9WgXcQ"


async def test_empty_page_stream_link_creates_streamer_tab(win):
    win.notebook.close_tab(0)
    assert win.notebook.stack.currentWidget() is win.notebook.empty_page
    win.notebook.empty_page.new_stream.emit()
    assert win.notebook.tabs[-1] in win.notebook.streamer_tabs
    assert win.notebook.stack.currentWidget() is win.notebook


# -- restore -----------------------------------------------------------------------------


async def test_restore_youtube_only_tab(qapp, qsettings):
    w = MainWindow(Settings({"tabs": [{"twitch_channel": "",
                                       "youtube": {"video_id": "abc123"}}]}),
                   demo=True, qsettings=qsettings)
    try:
        assert [tab.twitch_channel for tab in w.notebook.tabs] == [""]
        assert [tab.youtube_title for tab in w.notebook.tabs] == ["abc123"]
        assert w.notebook.tabText(0) == "abc123"
    finally:
        w.close()


async def test_first_run_default_tab_is_the_stream_tab(qapp, qsettings):
    w = MainWindow(Settings({}), demo=True, qsettings=qsettings)
    try:
        assert len(w.notebook.tabs) == 1
        assert w.notebook.tabs[0] in w.notebook.streamer_tabs
        assert w.notebook.tabs[0].youtube_title == "Your Stream"
        assert w.notebook.tabText(0) == "Your Stream"
    finally:
        w.close()


async def test_save_tabs_writes_restore_format(win):
    win.demo = False  # demo never writes tabs; exercise the real save path
    win.notebook.close_tab(0)  # drop the auto-created default tab (saves [])
    win.add_tab("xqc", None)
    combo = win.add_tab("", "dQw4w9WgXcQ")
    combo.youtube_target = "dQw4w9WgXcQ"  # real mode sets this when watching
    win.notebook.new_streamer_tab()
    assert win.settings.get("tabs") == [
        {"twitch_channel": "xqc"},
        {"twitch_channel": "", "youtube": {"video_id": "dQw4w9WgXcQ"}},
        {"type": "streamer"},
    ]


async def test_close_tab_updates_saved_tabs(win):
    win.demo = False
    win.add_tab("xqc", None)
    assert len(win.settings.get("tabs")) == 2  # default Stream tab + xqc
    win.notebook.close_tab(win.notebook.count() - 1)
    assert win.settings.get("tabs") == [{"type": "streamer"}]


async def test_demo_never_writes_saved_tabs(win):
    win.notebook.close_tab(0)
    win.add_tab("xqc", None)
    assert win.settings.get("tabs") is None or win.settings.get("tabs") == []


async def test_restore_round_trip_reopens_saved_tabs(qapp, qsettings):
    settings = Settings({})
    w1 = MainWindow(settings, demo=True, qsettings=qsettings)
    try:
        for feed in list(w1.feeds):
            feed.stop()
        w1.feeds.clear()
        w1.demo = False
        w1.notebook.close_tab(0)
        w1.add_tab("xqc", None)
        combo = w1.add_tab("", "dQw4w9WgXcQ")
        combo.youtube_target = "dQw4w9WgXcQ"
        w1.notebook.new_streamer_tab()
    finally:
        w1.close()
    w2 = MainWindow(settings, demo=True, qsettings=qsettings)
    try:
        for feed in list(w2.feeds):
            feed.stop()
        w2.feeds.clear()
        assert [tab.twitch_channel for tab in w2.notebook.tabs] == ["xqc", "", ""]
        assert [tab.youtube_title for tab in w2.notebook.tabs] == ["", "dQw4w9WgXcQ", "Your Stream"]
        assert w2.notebook.tabs[2] in w2.notebook.streamer_tabs
        assert w2.notebook.tabText(2) == "Your Stream"
    finally:
        w2.close()


async def test_restore_streamer_type_creates_streamer_tab(qapp, qsettings):
    w = MainWindow(Settings({"tabs": [{"type": "streamer",
                                       "twitch_channel": "stale_channel"}]}),
                   demo=True, qsettings=qsettings)
    try:
        assert len(w.notebook.tabs) == 1
        assert w.notebook.tabs[0] in w.notebook.streamer_tabs
        # The saved channel is stale: binding re-derives it from live tokens.
        assert w.notebook.tabs[0].twitch_channel == ""
        assert w.notebook.tabText(0) == "Your Stream"
    finally:
        w.close()


async def test_restore_legacy_combo_is_plain_tab(qapp, qsettings):
    w = MainWindow(Settings({"tabs": [{"twitch_channel": "xqc",
                                       "youtube": {"video_id": "abc123"}}]}),
                   demo=True, qsettings=qsettings)
    try:
        assert w.notebook.tabs[0] not in w.notebook.streamer_tabs
        assert w.notebook.tabs[0].twitch_channel == "xqc"
        assert w.notebook.tabText(0) == "xqc + abc123"
    finally:
        w.close()


# -- M5 live-status wiring: Helix streams endpoint, Twitch poller status -----------------
# composition, YouTube watch-state offlineAt.


async def _static_token() -> str | None:
    return "tok-1"


@pytest.fixture
async def twitch_win(make_window):
    """One Twitch tab, redcyberdragon29."""
    return make_window([{"twitch_channel": "redcyberdragon29"}])


# -- Helix streams ---------------------------------------------------------------------


@respx.mock
async def test_helix_streams_live():
    route = respx.get(f"{BASE}/streams").mock(return_value=httpx.Response(200, json={
        "data": [{"title": "Big Stream", "viewer_count": 1234,
                  "started_at": "2026-10-16T10:00:00Z"}],
    }))
    helix = Helix("cid", _static_token)
    try:
        result = await helix.streams("redcyberdragon29")
    finally:
        await helix.close()
    assert route.calls[0].request.url.params["user_login"] == "redcyberdragon29"
    assert result == {"title": "Big Stream", "viewer_count": 1234,
                      "started_at": "2026-10-16T10:00:00Z"}


@respx.mock
async def test_helix_streams_offline_is_none():
    respx.get(f"{BASE}/streams").mock(return_value=httpx.Response(200, json={"data": []}))
    helix = Helix("cid", _static_token)
    try:
        assert await helix.streams("redcyberdragon29") is None
    finally:
        await helix.close()


# -- status formatting -------------------------------------------------------------------


def test_format_stream_status_full():
    text = format_stream_status("Big Stream", 1234,
                                            "2026-10-16T10:00:00Z")
    assert text.startswith("Big Stream · 1,234 viewers · up ")


def test_format_stream_status_parts_missing():
    assert format_stream_status("", 0, "") == "live"
    assert format_stream_status("Only Title", 0, "") == "Only Title"
    assert format_stream_status("", 42, "") == "42 viewers"
    assert format_stream_status("", 0, "2026-10-16T10:00:00Z").startswith("up ")


def test_format_stream_status_malformed_started_at():
    assert format_stream_status("T", 1, "not-a-date") == "T · 1 viewers"


# -- poller application --------------------------------------------------------------------


async def test_apply_twitch_stream_live_sets_dot_and_status(twitch_win):
    tab = twitch_win.notebook.tabs[0]
    twitch_win.notebook.apply_twitch_stream("redcyberdragon29", {
        "title": "Big Stream", "viewer_count": 1234, "started_at": "2026-10-16T10:00:00Z"})
    assert TWITCH_DOT in tab.header._twitch_label.text()
    assert tab.header._status_label.text().startswith("Big Stream · 1,234 viewers · up ")


async def test_apply_twitch_stream_offline_without_prior_live(twitch_win):
    tab = twitch_win.notebook.tabs[0]
    twitch_win.notebook.apply_twitch_stream("redcyberdragon29", None)
    assert GRAY_DOT in tab.header._twitch_label.text()
    assert tab.header._status_label.text() == ""


async def test_apply_twitch_stream_offline_after_live_records_offline_at(twitch_win):
    tab = twitch_win.notebook.tabs[0]
    twitch_win.notebook.apply_twitch_stream("redcyberdragon29", {"title": "T", "viewer_count": 1, "started_at": ""})
    twitch_win.notebook.apply_twitch_stream("redcyberdragon29", None)
    assert GRAY_DOT in tab.header._twitch_label.text()
    assert tab.header._status_label.text().startswith("offline since ")
    first = tab.header._status_label.text()
    twitch_win.notebook.apply_twitch_stream("redcyberdragon29", None)  # stays frozen at the first time
    assert tab.header._status_label.text() == first


async def test_apply_twitch_stream_back_live_clears_offline(twitch_win):
    tab = twitch_win.notebook.tabs[0]
    twitch_win.notebook.apply_twitch_stream("redcyberdragon29", {"title": "T", "viewer_count": 1, "started_at": ""})
    twitch_win.notebook.apply_twitch_stream("redcyberdragon29", None)
    assert "offline since" in tab.header._status_label.text()
    twitch_win.notebook.apply_twitch_stream("redcyberdragon29", {"title": "T", "viewer_count": 2, "started_at": ""})
    assert "offline since" not in tab.header._status_label.text()
    assert "2 viewers" in tab.header._status_label.text()


async def test_apply_twitch_stream_updates_only_matching_tabs(twitch_win):
    twitch_win.add_tab("other", None)
    for feed in twitch_win.feeds:
        feed.stop()
    twitch_win.notebook.apply_twitch_stream("redcyberdragon29", {"title": "T", "viewer_count": 9, "started_at": ""})
    assert "9 viewers" in twitch_win.notebook.tabs[0].header._status_label.text()
    assert twitch_win.notebook.tabs[1].header._status_label.text() == ""
    assert TWITCH_DOT in twitch_win.notebook.tabs[0].header._twitch_label.text()
    assert GRAY_DOT in twitch_win.notebook.tabs[1].header._twitch_label.text()


# -- YouTube watch-state offlineAt + composition -------------------------------------------


async def test_youtube_ended_status_carries_offline_at(twitch_win):
    tab = twitch_win.notebook.tabs[0]
    twitch_win.router.on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.LIVE, video_id="v1",
        live_chat_id="lc1", title="Stream", channel_title="Chan", channel_id="UC1"))
    twitch_win.router.on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.ENDED, video_id="v1",
        live_chat_id="lc1", title="Stream", channel_title="Chan", channel_id="UC1"))
    assert tab.header._status_label.text().startswith("stream ended · offline since ")


async def test_status_composition_joins_both_platforms(twitch_win):
    tab = twitch_win.notebook.tabs[0]
    twitch_win.notebook.apply_twitch_stream("redcyberdragon29", {"title": "T", "viewer_count": 5, "started_at": ""})
    twitch_win.router.on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.LIVE, video_id="v1",
        live_chat_id="lc1", title="Stream", channel_title="Chan", channel_id="UC1"))
    assert tab.header._status_label.text() == "T · 5 viewers · Chan"


async def test_youtube_live_status_composes_stats(twitch_win):
    tab = twitch_win.notebook.tabs[0]
    twitch_win.router.on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.LIVE, video_id="v1",
        live_chat_id="lc1", title="Stream", channel_title="Chan", channel_id="UC1",
        viewers=1234, started_at=dt.datetime(2026, 10, 16, 10, 0, tzinfo=dt.UTC)))
    assert tab.header._status_label.text().startswith("Chan · 1,234 viewers · up ")


# -- YouTube send-toggle blocking (quota / auth) -----------------------------------------


async def test_quota_exhausted_sets_status_without_blocking_send(twitch_win):
    """A read-pool wait changes only the status; the shared pool's state drives the toggle."""
    tab = twitch_win.notebook.tabs[0]
    twitch_win.router.on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.QUOTA_EXHAUSTED,
        video_id="v1", live_chat_id="lc1", channel_id="UC1",
        resume_at=dt.datetime(2026, 11, 10, 8, 5, tzinfo=dt.UTC)))
    assert tab.header.youtube_enabled()
    assert tab.header._youtube_chip.isEnabled()
    assert tab.header._status_label.text().startswith("YouTube quota used up · resumes at ")


async def test_live_unblocks_youtube_send_toggle(twitch_win):
    tab = twitch_win.notebook.tabs[0]
    tab.header.set_youtube_send_enabled(False, "x")
    twitch_win.router.on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.LIVE, video_id="v1",
        live_chat_id="lc1", title="Stream", channel_title="Chan", channel_id="UC1"))
    assert tab.header.youtube_enabled()
    assert tab.header._youtube_chip.isEnabled()
    assert tab.header._youtube_chip.toolTip() == "Send to YouTube (toggle)"


async def test_auth_required_blocks_youtube_send_toggle(twitch_win):
    tab = twitch_win.notebook.tabs[0]
    twitch_win.router.on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.AUTH_REQUIRED, video_id="v1"))
    assert not tab.header.youtube_enabled()
    assert not tab.header._youtube_chip.isEnabled()
    assert tab.header._status_label.text() == "YouTube auth required"


async def test_unblock_restores_user_toggle_off_preference(twitch_win):
    """A YouTube send the user had off stays off after the block lifts."""
    tab = twitch_win.notebook.tabs[0]
    tab.header._youtube_chip.setChecked(False)  # user choice
    tab.header.set_youtube_send_enabled(False, "x")
    twitch_win.router.on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.LIVE, video_id="v1",
        live_chat_id="lc1", title="Stream", channel_title="Chan", channel_id="UC1"))
    assert tab.header._youtube_chip.isEnabled()
    assert not tab.header.youtube_enabled()  # stays off per the user's choice


async def test_youtube_auth_state_blocks_and_unblocks(twitch_win):
    tab = twitch_win.notebook.tabs[0]
    twitch_win.router.on_auth_state("youtube", False, "token expired")
    assert not tab.header.youtube_enabled()
    assert not tab.header._youtube_chip.isEnabled()
    assert tab.header._youtube_chip.toolTip() == "token expired"
    twitch_win.router.on_auth_state("youtube", True, "connected")
    assert tab.header.youtube_enabled()
    assert tab.header._youtube_chip.isEnabled()


# -- streamer tab (Stream tab) -----------------------------------------------------------


async def test_streamer_tab_offline_then_live_placeholder_and_header(twitch_win):
    tab = twitch_win.notebook.new_streamer_tab()
    for feed in twitch_win.feeds:
        feed.stop()
    # The waiting placeholder is set at creation, before any watch events.
    assert tab.youtube_title == "Your Stream"
    twitch_win.router.on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.OFFLINE))
    assert tab.header._status_label.text().startswith("offline — connecting")
    twitch_win.router.on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.LIVE, video_id="v1",
        live_chat_id="lc1", title="My Stream", channel_title="Me", channel_id="UC1",
        viewers=7))
    assert tab.youtube_title == "My Stream"
    assert tab.header._status_label.text().startswith("Me · 7 viewers")
    assert tab.header.youtube_enabled()


async def test_streamer_tab_auth_required_blocks_youtube_send(twitch_win):
    tab = twitch_win.notebook.new_streamer_tab()
    for feed in twitch_win.feeds:
        feed.stop()
    twitch_win.router.on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.AUTH_REQUIRED))
    assert not tab.header.youtube_enabled()
    assert not tab.header._youtube_chip.isEnabled()
    assert tab.header._status_label.text() == "YouTube auth required"


# -- always-visible viewer counts (Stream tabs) --------------------------------------------


def test_format_viewers_is_compact():
    from chattersyn.ui.tab_header import format_viewers

    assert [format_viewers(n) for n in (0, 987, 1234, 9999, 12345, 123456, 1234567)] == [
        "0", "987", "1,234", "9,999", "12.3K", "123K", "1.2M"]


async def test_viewer_counts_only_on_stream_tabs(twitch_win):
    assert not twitch_win.notebook.tabs[0].header.viewer_counts_visible()  # plain channel tab
    stream_tab = twitch_win.notebook.new_streamer_tab()
    assert stream_tab.header.viewer_counts_visible()
    # Before any data: a dash per platform, never blank.
    assert stream_tab.header.viewer_count_text(Platform.TWITCH) == "—"
    assert stream_tab.header.viewer_count_text(Platform.YOUTUBE) == "—"


async def test_twitch_poll_updates_and_clears_viewer_count(twitch_win):
    tab = twitch_win.notebook.new_streamer_tab()
    tab.set_twitch("me")
    twitch_win.notebook.apply_twitch_stream("me", {"title": "T", "viewer_count": 1234, "started_at": ""})
    assert tab.header.viewer_count_text(Platform.TWITCH) == "1,234"
    twitch_win.notebook.apply_twitch_stream("me", None)  # went offline
    assert tab.header.viewer_count_text(Platform.TWITCH) == "—"


async def test_youtube_state_updates_and_clears_viewer_count(twitch_win):
    tab = twitch_win.notebook.new_streamer_tab()
    live = dict(watch_key=tab.tab_key, video_id="v1", live_chat_id="lc1",
                title="Stream", channel_title="Chan", channel_id="UC1")
    twitch_win.router.on_youtube_state(YoutubeState(state=WatchState.LIVE, viewers=15678, **live))
    assert tab.header.viewer_count_text(Platform.YOUTUBE) == "15.7K"
    twitch_win.router.on_youtube_state(YoutubeState(state=WatchState.ENDED, **live))
    assert tab.header.viewer_count_text(Platform.YOUTUBE) == "—"


async def test_twitch_live_poller_polls_before_first_sleep(twitch_win, monkeypatch):
    """A restored tab shouldn't wait a full poll interval for its count."""
    import asyncio
    import types

    polled = []

    async def streams(channel):
        polled.append(channel)
        return None

    twitch_win.twitch = types.SimpleNamespace(helix=types.SimpleNamespace(streams=streams))
    task = asyncio.ensure_future(twitch_win.notebook.poll_twitch_live())
    await asyncio.sleep(0.05)
    task.cancel()
    assert polled == ["redcyberdragon29"]


# -- emotes on incoming YouTube rows ----------------------------------------------------


def _yt_row(text, lcid="lc1", msg_id="y1"):
    from chattersyn.models import Author, Message, TextRun

    return Message(id=msg_id, platform=Platform.YOUTUBE, channel_id=lcid,
                   ts=dt.datetime.now(), author=Author("viewer", login="uc_viewer"),
                   runs=[TextRun(text)], plain=text)


def _registry_with(names: dict[str, str], channel: str):
    from chattersyn.services.emotes.emote_registry import EmoteRegistry

    registry = EmoteRegistry(Settings())
    registry.set_twitch_emotes(channel, names)
    return registry


async def test_incoming_youtube_row_renders_emotes_scoped_to_tab(twitch_win):
    import types

    from chattersyn.models import ImageRun

    tab = twitch_win.notebook.tabs[0]
    tab.youtube_live_chat_id = "lc1"
    twitch_win.twitch = types.SimpleNamespace(
        registry=_registry_with({"9": "forsenE"}, "redcyberdragon29"))
    msg = _yt_row("gg forsenE")
    twitch_win.router.on_bridge_message(msg)
    assert [run.emote.name for run in msg.runs if isinstance(run, ImageRun)] == ["forsenE"]

    # Another channel's scoped emote isn't rendered for this tab.
    twitch_win.twitch = types.SimpleNamespace(registry=_registry_with({"9": "forsenE"}, "elsewhere"))
    other = _yt_row("gg forsenE", msg_id="y2")
    twitch_win.router.on_bridge_message(other)
    assert not any(isinstance(run, ImageRun) for run in other.runs)


async def test_youtube_emote_rendering_skips_system_rows(twitch_win):
    import types

    from chattersyn.models import Message, TextRun

    tab = twitch_win.notebook.tabs[0]
    tab.youtube_live_chat_id = "lc1"
    twitch_win.twitch = types.SimpleNamespace(
        registry=_registry_with({"9": "forsenE"}, "redcyberdragon29"))
    system = Message.system(Platform.YOUTUBE, "lc1", "forsenE joined")
    twitch_win.router.on_bridge_message(system)
    assert system.runs == [TextRun("forsenE joined")]


async def test_youtube_rows_plain_without_twitch_service(twitch_win):
    from chattersyn.models import TextRun

    twitch_win.notebook.tabs[0].youtube_live_chat_id = "lc1"
    twitch_win.twitch = None  # demo mode
    msg = _yt_row("gg Kappa")
    twitch_win.router.on_bridge_message(msg)
    assert msg.runs == [TextRun("gg Kappa")]


# -- partial ROOMSTATE ------------------------------------------------------------------


async def test_partial_roomstate_keeps_other_modes(twitch_win):
    from chattersyn.services.twitch.mapper import RoomState
    twitch_win.router.on_bridge_event(RoomState(channel="redcyberdragon29", state={
        "slow": 30, "subs_only": False, "emote_only": False, "followers_only": -1,
        "r9k": False, "room_id": "1"}))
    twitch_win.router.on_bridge_event(RoomState(channel="redcyberdragon29",
                                   state={"emote_only": True, "room_id": "1"}))
    text = twitch_win.notebook.tabs[0].header._modes_label.text()
    assert "slow 30s" in text and "emote-only" in text
    assert twitch_win.router.roomstate["redcyberdragon29"]["slow"] == 30
