"""twitch-eventsub-feed: EventSub wired into the main window (watched channels,
chat rows and switches, the Activity feed's Grant link and failure line)."""

from __future__ import annotations

import asyncio
import functools
import types
from datetime import UTC, datetime

import pytest
from PySide6.QtCore import QSettings

from chattersyn.config.settings import Settings
from chattersyn.services.twitch import auth as twitch_auth
from chattersyn.services.twitch.eventsub import EventSubClient, event_message
from chattersyn.services.twitch.mapper import UserState
from chattersyn.ui import eventsub_controller
from chattersyn.ui.main_window import MainWindow

ALL = frozenset({"follow", "redemption", "hype_train"})
FOLLOW_ONLY = frozenset({"follow"})
EARLIER_CHANNEL = [s for s in twitch_auth.LEVELS["channel"]
                   if s not in (twitch_auth.REDEMPTIONS_SCOPE, twitch_auth.HYPE_TRAIN_SCOPE)]


class FakeClient:
    instances: list[FakeClient] = []

    def __init__(self, helix, user_id, on_message, on_status, ws_url=None, *,
                 user_login="", sleep=None):
        self.helix, self.user_id, self.user_login = helix, user_id, user_login
        self.on_message, self.on_status = on_message, on_status
        self.wanted_calls: list[dict] = []
        self.started = self.stopped = False
        FakeClient.instances.append(self)

    def start(self):
        self.started = True

    async def stop(self):
        self.stopped = True

    def set_wanted(self, wanted):
        self.wanted_calls.append(dict(wanted))

    @property
    def wanted(self):
        return self.wanted_calls[-1] if self.wanted_calls else {}


@pytest.fixture(autouse=True)
def fake_client(monkeypatch):
    FakeClient.instances = []
    monkeypatch.setattr(eventsub_controller, "client_factory", FakeClient)
    return FakeClient


def _make(tmp_path, tabs, data=None):
    w = MainWindow(Settings({"tabs": tabs, **(data or {})}), demo=True,
                   qsettings=QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    for feed in list(w._feeds):
        feed.stop()
    w._feeds.clear()
    return w


def _sign_in(w, login="me", scopes=None):
    w._twitch = types.SimpleNamespace(
        helix=object(), unreachable=False, self_author=lambda: None,
        part=lambda channel: None,
        tokens=types.SimpleNamespace(login=login, user_id="1",
                                     scopes=list(twitch_auth.SCOPES if scopes is None
                                                 else scopes)))
    w._on_auth_state("twitch", True, "connected")


def _mod(w, channel, mod=True):
    w._on_user_state(UserState(channel=channel, mod=mod))


def _follow_row(channel, login="alice", message_id="m1"):
    return event_message("channel.follow", {
        "user_login": login, "user_name": login.title(), "user_id": "9",
        "broadcaster_user_login": channel}, message_id, datetime.now(UTC))


def _client():
    assert FakeClient.instances, "no EventSub client was created"
    return FakeClient.instances[-1]


@pytest.fixture
async def win(qapp, tmp_path):
    w = _make(tmp_path, [{"twitch_channel": "me"}, {"twitch_channel": "bob"},
                         {"twitch_channel": "carol"}])
    yield w
    w.close()


# -- 3.1 watched channels and lifecycle ----------------------------------------------

async def test_sign_in_starts_one_client_for_the_account(win):
    _sign_in(win)
    client = _client()
    assert client.started and client.user_id == "1" and client.user_login == "me"
    assert client.wanted == {"me": ALL}


async def test_moderators_channel_gets_follows_only(win):
    """TES-1."""
    _sign_in(win)
    _mod(win, "bob")
    assert _client().wanted == {"me": ALL, "bob": FOLLOW_ONLY}


async def test_viewer_channel_is_not_watched(win):
    """TES-2."""
    _sign_in(win)
    _mod(win, "bob")
    assert "carol" not in _client().wanted


async def test_last_tab_closed_stops_watching(win):
    """TES-4."""
    _sign_in(win)
    _mod(win, "bob")
    win.add_tab("bob", None)
    win._close_tab(1)  # one of two bob tabs
    assert "bob" in _client().wanted
    index = next(i for i, t in enumerate(win._tabs) if t.twitch_channel == "bob")
    win._close_tab(index)
    assert "bob" not in _client().wanted
    win.add_tab("bob", None)
    assert _client().wanted["bob"] == FOLLOW_ONLY  # watched again: lookup tried again


async def test_becoming_a_moderator_watches_without_restart(win):
    """TES-5."""
    _sign_in(win)
    assert "bob" not in _client().wanted
    _mod(win, "bob")
    assert _client().wanted["bob"] == FOLLOW_ONLY
    assert len(FakeClient.instances) == 1


async def test_no_longer_a_moderator_stops_follows(win):
    """TES-37."""
    _sign_in(win)
    _mod(win, "bob")
    _mod(win, "bob", mod=False)
    assert "bob" not in _client().wanted


async def test_disconnect_stops_the_client_and_its_rows(win):
    """TES-6."""
    _sign_in(win)
    client = _client()
    win._twitch.tokens = None
    win._on_auth_state("twitch", False, "signed out")
    await asyncio.sleep(0)
    assert client.stopped
    before = win._tabs[0].message_model.rowCount()
    client.on_message(_follow_row("me"))  # a row still in flight from the stopped client
    assert win._tabs[0].message_model.rowCount() == before


async def test_kind_without_its_permission_is_not_wanted(win):
    """TES-24 / TES-35: an earlier my-channel login gets follows only."""
    _sign_in(win, scopes=EARLIER_CHANNEL)
    assert _client().wanted == {"me": FOLLOW_ONLY}


async def test_grant_adds_kinds_on_the_same_client(win):
    """Review Focus 3 / TES-25: new scopes are wanted on the live client."""
    _sign_in(win, scopes=EARLIER_CHANNEL)
    win._twitch.tokens.scopes = list(twitch_auth.SCOPES)
    win._on_auth_state("twitch", True, "connected")
    assert _client().wanted == {"me": ALL} and len(FakeClient.instances) == 1


async def test_another_account_gets_a_new_client(win):
    _sign_in(win)
    first = _client()
    _sign_in(win, login="bob")
    await asyncio.sleep(0)
    assert first.stopped and _client() is not first and _client().user_login == "bob"


class _LateStartService:
    """Like TwitchService.start(): sets tokens, emits no auth_state."""

    unreachable = False

    def __init__(self):
        self.tokens = None
        self.helix = object()

    def self_author(self):
        return None

    async def start(self):
        self.tokens = types.SimpleNamespace(login="me", user_id="1",
                                            scopes=list(twitch_auth.SCOPES))


async def test_saved_login_at_launch_starts_the_client(qapp, tmp_path):
    """Startup loads tokens without an auth_state (memory: re-sync after _start_services)."""
    w = _make(tmp_path, [{"twitch_channel": "me"}])
    try:
        w._twitch = _LateStartService()
        await w._start_services()
        assert _client().wanted == {"me": ALL}
    finally:
        w.close()


async def test_stop_returns_quickly_while_retrying(qapp, tmp_path, monkeypatch):
    """Review Focus 4: Disconnect during retries ends within 1 s."""
    monkeypatch.setattr(eventsub_controller, "client_factory", functools.partial(
        EventSubClient, ws_url="ws://127.0.0.1:1/ws"))
    w = _make(tmp_path, [{"twitch_channel": "me"}])
    try:
        _sign_in(w)
        await asyncio.sleep(0.1)  # the first connect fails; the client waits 5 s
        async with asyncio.timeout(1):
            await eventsub_controller.stop(w)
        assert eventsub_controller.client(w) is None
    finally:
        w.close()


# -- 3.2 chat rows, switches, overlay -------------------------------------------------

def _rows(w, index):
    tab = w._tabs[index]
    tab._flush()
    model = tab.message_model
    return [model.message_at(i) for i in range(model.rowCount())]


def _eventsub_rows(w, index):
    return [m.plain for m in _rows(w, index) if m.extra.get("eventsub")]


def _power_up_row(channel):
    return event_message("channel.channel_points_automatic_reward_redemption.add", {
        "user_login": "alice", "user_name": "Alice", "user_id": "9",
        "broadcaster_user_login": channel,
        "reward": {"type": "gigantify_an_emote", "cost": 0}}, "p1", datetime.now(UTC))


def _feed(w, channel):
    from chattersyn.ui import dashboard_controller
    return [e.text for e in dashboard_controller._state(w).feed.entries(channel)]


async def test_follow_row_reaches_every_tab_of_the_channel(qapp, tmp_path):
    """TES-9."""
    w = _make(tmp_path, [{"twitch_channel": "me"}, {"twitch_channel": "me"},
                         {"twitch_channel": "bob"}])
    try:
        w._on_bridge_message(_follow_row("me"))
        assert _eventsub_rows(w, 0) == ["Alice followed"]
        assert _eventsub_rows(w, 1) == ["Alice followed"]
        assert _eventsub_rows(w, 2) == []
    finally:
        w.close()


async def test_feed_records_while_the_panel_is_hidden(win):
    """TES-3."""
    assert not win._dashboard_host.shown
    win._on_bridge_message(_follow_row("me"))
    assert _eventsub_rows(win, 0) == ["Alice followed"]
    assert _feed(win, "me") == ["followed"]
    win._notebook.setCurrentIndex(0)
    win._dashboard_host.show_panel()
    feed = win._dashboard_host.panel.feed.list
    assert feed.item(0).text().endswith("Alice followed")


def test_name_in_the_row_is_a_clickable_user(qapp):
    """TES-14: drawn through MessageDelegate, the name carries the user-card hit."""
    from PySide6.QtGui import QTextCursor

    from chattersyn.ui.chat_view import ChatView
    from chattersyn.ui.message_delegate import MENTION, _variant_value

    view = ChatView(Settings({}))
    try:
        doc = view._delegate._layout_for(_follow_row("me"), 600, 1.0).doc
        assert doc.toPlainText() == "Alice followed"
        cursor = QTextCursor(doc)
        cursor.setPosition(2)  # inside "Alice"
        assert _variant_value(cursor.charFormat(), MENTION) == "alice"
        cursor.setPosition(doc.toPlainText().index("followed") + 2)
        assert not _variant_value(cursor.charFormat(), MENTION)
    finally:
        view.deleteLater()


def test_three_switches_on_by_default(qapp, tmp_path):
    """TES-16."""
    from chattersyn.ui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(Settings({}, tmp_path / "settings.json"), tmp_path)
    try:
        boxes = [dialog._show_follows, dialog._show_redemptions, dialog._show_hype_trains]
        assert [b.text() for b in boxes] == [
            "Show follows in chat", "Show channel-point redemptions in chat",
            "Show hype trains in chat"]
        assert all(b.isChecked() for b in boxes)
    finally:
        dialog.deleteLater()


async def test_follows_switch_off_hides_the_row_but_keeps_the_feed(win):
    """TES-17."""
    win._settings.set("eventsub.show_follows", False)
    win._on_bridge_message(_follow_row("me"))
    assert _eventsub_rows(win, 0) == []
    assert _feed(win, "me") == ["followed"]


async def test_redemptions_switch_hides_power_ups(win):
    """TES-18."""
    win._settings.set("eventsub.show_redemptions", False)
    win._on_bridge_message(_power_up_row("me"))
    assert _eventsub_rows(win, 0) == []
    assert _feed(win, "me") == ["gigantified an emote (Power-up)"]


async def test_switch_applies_to_the_next_row_without_restart(win):
    win._on_bridge_message(_follow_row("me", message_id="a"))
    win._settings.set("eventsub.show_follows", False)
    win._on_bridge_message(_follow_row("me", login="carol", message_id="b"))
    assert _eventsub_rows(win, 0) == ["Alice followed"]


def test_switch_is_remembered(qapp, tmp_path):
    """TES-19."""
    import json

    from chattersyn.ui.settings_dialog import SettingsDialog

    path = tmp_path / "settings.json"
    dialog = SettingsDialog(Settings({}, path), tmp_path)
    dialog._show_hype_trains.setChecked(False)
    dialog.accept()
    dialog.deleteLater()
    again = SettingsDialog(Settings(json.loads(path.read_text(encoding="utf-8")), path),
                           tmp_path)
    try:
        assert not again._show_hype_trains.isChecked()
        assert again._show_follows.isChecked()
    finally:
        again.deleteLater()


# -- 3.3 Activity feed Grant link and failure line ---------------------------------------

from chattersyn.services.twitch.eventsub import Failure  # noqa: E402

NO_CONN = "no connection to Twitch"


def _section(w):
    return w._dashboard_host.panel.feed


def _show(w, channel):
    index = next(i for i, t in enumerate(w._tabs) if t.twitch_channel == channel)
    w._notebook.setCurrentIndex(index)
    w._dashboard_host.show_panel()


def _line(w):
    status = _section(w).status
    return "" if status.isHidden() else status.text()


def _record_grants(w):
    requested = []

    async def fake_auth(scopes=None, grant=None, from_dashboard=False):
        requested.append((scopes, from_dashboard))

    w._run_twitch_auth = fake_auth
    return requested


async def _settle():
    for _ in range(5):
        await asyncio.sleep(0)


async def test_earlier_my_channel_login_shows_grant_link(win):
    """TES-24."""
    _sign_in(win, scopes=EARLIER_CHANNEL)
    _show(win, "me")
    assert not _section(win).grant_button.isHidden()
    assert _line(win) == ""
    assert _client().wanted == {"me": FOLLOW_ONLY}


async def test_granting_starts_the_events_without_a_chat_row(win):
    """TES-25 / Review Focus 3."""
    _sign_in(win, scopes=EARLIER_CHANNEL)
    _show(win, "me")
    requested = _record_grants(win)
    before = len(_rows(win, 0))
    _section(win).grant_button.click()
    await _settle()
    assert requested == [(twitch_auth.LEVELS["channel"], True)]
    win._twitch.tokens.scopes = list(twitch_auth.LEVELS["channel"])
    win._on_auth_state("twitch", True, "connected")
    assert _client().wanted == {"me": ALL} and len(FakeClient.instances) == 1
    assert _section(win).grant_button.isHidden()
    assert len(_rows(win, 0)) == before


async def test_moderator_at_the_moderate_level_gets_no_link(win):
    """TES-26."""
    _sign_in(win, scopes=twitch_auth.LEVELS["moderate"])
    _mod(win, "bob")
    _show(win, "bob")
    assert _section(win).grant_button.isHidden()
    assert _client().wanted["bob"] == FOLLOW_ONLY


async def test_moderator_at_the_chat_level_grants_moderate(win):
    """TES-27."""
    _sign_in(win, scopes=twitch_auth.LEVELS["chat"])
    _mod(win, "bob")
    _show(win, "bob")
    requested = _record_grants(win)
    _section(win).grant_button.click()
    await _settle()
    assert requested == [(twitch_auth.LEVELS["moderate"], True)]


async def test_broadcaster_at_the_chat_level_grants_my_channel(win):
    """TES-28."""
    _sign_in(win, scopes=twitch_auth.LEVELS["chat"])
    _show(win, "me")
    requested = _record_grants(win)
    _section(win).grant_button.click()
    await _settle()
    assert requested == [(twitch_auth.LEVELS["channel"], True)]


async def test_lost_connection_line_then_recovery(win):
    """TES-29 / TES-30."""
    _sign_in(win)
    _show(win, "me")
    _client().on_status("me", Failure(ALL, NO_CONN))
    assert _line(win) == "Follows, redemptions and hype trains unavailable: no connection to Twitch."
    _client().on_status("me", None)
    assert _line(win) == ""


async def test_dismissed_line_stays_hidden_until_a_new_failure(win):
    """TES-31 / TES-42."""
    _sign_in(win)
    _show(win, "me")
    failure = Failure(ALL, NO_CONN)
    _client().on_status("me", failure)
    _section(win).status.dismiss_button.click()
    assert _line(win) == ""
    _client().on_status("me", failure)  # the same failure again (a retry)
    assert _line(win) == ""
    _client().on_status("me", None)
    _client().on_status("me", failure)  # failed again after recovering
    assert _line(win).endswith("no connection to Twitch.")
    _section(win).status.dismiss_button.click()
    _client().on_status("me", Failure(ALL, "the channel no longer exists"))  # new reason
    assert _line(win).endswith("the channel no longer exists.")


async def test_refused_follow_shows_on_that_channel_only(win):
    """TES-32 / TES-39."""
    _sign_in(win)
    _mod(win, "bob")
    _show(win, "bob")
    _client().on_status("bob", Failure(FOLLOW_ONLY, "websocket transports limit exceeded"))
    assert _line(win) == "Follows unavailable: websocket transports limit exceeded."
    _show(win, "me")
    assert _line(win) == ""


async def test_line_names_only_events_the_role_and_login_allow(win):
    _sign_in(win, scopes=EARLIER_CHANNEL)
    _mod(win, "bob")
    _show(win, "bob")
    _client().on_status("bob", Failure(ALL, NO_CONN))
    assert _line(win) == "Follows unavailable: no connection to Twitch."
    _show(win, "me")
    _client().on_status("me", Failure(frozenset({"redemption"}), "x"))
    assert _line(win) == ""  # redemptions aren't permitted for this login: no line


# -- final review fixes (controller) ----------------------------------------------------

async def test_client_reads_the_current_helix(win):
    """C1: Settings -> OK rebuilds Helix; the client must reach the new one."""
    _sign_in(win)
    getter = _client().helix
    assert callable(getter) and getter() is win._twitch.helix
    rebuilt = object()
    win._twitch.helix = rebuilt
    assert getter() is rebuilt


class _UnreachableStartService(_LateStartService):
    """Saved login, but Twitch unreachable at launch: no Helix yet, no auth_state."""

    def __init__(self):
        super().__init__()
        self.helix = None


async def test_unreachable_launch_still_starts_the_client(qapp, tmp_path):
    """I1: Helix appears later (catch-up) without an auth_state."""
    w = _make(tmp_path, [{"twitch_channel": "me"}])
    try:
        w._twitch = _UnreachableStartService()
        await w._start_services()
        client = _client()
        assert client.started and client.wanted == {"me": ALL}
        assert client.helix() is None
        w._twitch.helix = object()  # created later by the catch-up path
        assert client.helix() is w._twitch.helix
    finally:
        w.close()


# -- stacking and highlights (AVF-100, AVF-101) ----------------------------------------


async def test_follow_between_timeouts_stacks_AVF_100(win):
    """AVF-100: bob is timed out, a follow row (by bob) arrives, bob is timed out again:
    the second timeout stacks onto the first as "(2 times)"."""
    from chattersyn.services.twitch.mapper import ClearChat

    win._on_bridge_event(ClearChat(channel="me", user="Bob", duration=600))
    win._on_bridge_message(_follow_row("me", login="bob"))
    win._on_bridge_event(ClearChat(channel="me", user="Bob", duration=600))
    timeouts = [m.plain for m in _rows(win, 0) if "timed out" in m.plain]
    assert timeouts == ["Bob was timed out for 600s. (2 times)"]


async def test_switched_off_follow_no_highlight_AVF_101(win, monkeypatch):
    """AVF-101: "Show follows in chat" off: a follow by a highlighted name makes no
    highlight or sound."""
    from chattersyn.core.bus import bridge
    from chattersyn.services.highlights import HighlightController
    from chattersyn.ui import chat_safety_controller

    win._settings.set("eventsub.show_follows", False)
    win._settings.set("highlights", [{"text": "alice", "sound": True}])
    highlights = HighlightController(win._settings)
    highlights.set_skip(chat_safety_controller.skip_predicate(win))
    sounds = []
    monkeypatch.setattr(highlights, "_play_sound", lambda: sounds.append(1))
    highlights.start(None)
    try:
        bridge.message.emit(_follow_row("me", login="alice"))
        win._settings.set("eventsub.show_follows", True)
        shown = _follow_row("me", login="alice", message_id="m2")
        bridge.message.emit(shown)
    finally:
        highlights.stop()
    assert highlights.messages() == [shown]  # only the follow shown in chat highlights
    assert sounds == [1]
