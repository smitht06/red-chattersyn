"""First launch (first-run capability): PRF-18..22."""

import asyncio

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QLabel, QPushButton

from chattersyn.config.settings import Settings
from chattersyn.core.bus import bridge
from chattersyn.models.message import Author, Message, Platform
from chattersyn.services.twitch.auth import TwitchTokens
from chattersyn.services.youtube.service import NO_ACCOUNT_HINT
from chattersyn.ui import main_window as mw
from chattersyn.ui.main_window import MainWindow

HINT = "Connect your Google account to see YouTube chat here."


@pytest.fixture
async def fresh(qapp, tmp_path, monkeypatch):
    """A real (non-demo) first launch: no settings, no account; services don't run."""
    async def started(self):
        self._mark_services_started()

    monkeypatch.setattr(mw.MainWindow, "_start_services", started)
    w = MainWindow(Settings({}), demo=False,
                   qsettings=QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    # The real services never started; stop the Stream tab's YouTube watch they
    # began so no test reaches the network.
    for service in (w._youtube, w._twitch):
        if service is not None:
            await service.stop()
    if w._update_task is not None:
        w._update_task.cancel()  # no update request from a test
    w._twitch = None
    w._youtube = None
    w._mark_services_started()
    yield w
    w.close()


def _welcome_shown(tab):
    return tab.welcome_visible()


def test_hint_text():
    """PRF-22: the YouTube status without an account names no API key."""
    assert NO_ACCOUNT_HINT == HINT
    assert "API key" not in NO_ACCOUNT_HINT


async def test_first_launch_shows_the_panel(fresh):
    """PRF-18."""
    tab = fresh._tabs[0]
    assert _welcome_shown(tab)
    texts = [label.text() for label in tab.welcome.findChildren(QLabel)]
    assert "Welcome to ChatterSyn" in texts
    assert "Twitch chat works without an account." in texts
    buttons = [b.text() for b in tab.welcome.findChildren(QPushButton)]
    assert buttons == ["Connect Twitch", "Connect YouTube", "Open a channel…"]


async def test_connecting_hides_it_everywhere(fresh):
    """PRF-19."""
    fresh.add_tab("somechannel", None)

    class _Signed:
        tokens = TwitchTokens(access_token="a", login="")

        async def join_channel(self, channel):
            pass

        def self_author(self):
            return None

    fresh._twitch = _Signed()
    fresh._on_auth_state("twitch", True, "connected")
    assert not any(_welcome_shown(tab) for tab in fresh._tabs)


async def test_first_chat_message_shows_that_tabs_chat(fresh):
    """PRF-20: system rows don't count; a chat message does, in its own tab only."""
    stream_tab = fresh._tabs[0]
    tab = fresh.add_tab("somechannel", None)
    assert _welcome_shown(tab)
    tab.add_message(Message.system(Platform.TWITCH, "somechannel", "joined"))
    assert _welcome_shown(tab)
    tab.add_message(Message.text(Platform.TWITCH, "somechannel",
                                 Author("Bob", login="bob"), "hi"))
    assert not _welcome_shown(tab)
    assert _welcome_shown(stream_tab)
    tab.message_model.flush()
    assert [m.plain for m in tab.message_model.all_messages()] == ["joined", "hi"]


async def test_panel_buttons(fresh, monkeypatch):
    """PRF-21: Connect Twitch opens the chooser; the others start their flows."""
    calls = []
    monkeypatch.setattr(fresh, "_connect_twitch", lambda: calls.append("twitch") or True)
    monkeypatch.setattr(fresh, "_connect_youtube", lambda: calls.append("youtube"))
    monkeypatch.setattr(fresh, "_new_twitch_tab", lambda: calls.append("channel"))
    buttons = {b.text(): b for b in fresh._tabs[0].welcome.findChildren(QPushButton)}
    buttons["Connect Twitch"].click()
    buttons["Connect YouTube"].click()
    buttons["Open a channel…"].click()
    assert calls == ["twitch", "youtube", "channel"]


async def test_app_store_welcome_connect_youtube_signs_in(fresh, monkeypatch, app_store):
    """MAS-65: no own Google client saved → Google sign-in starts with the built-in
    client (its page opens in the browser), and no message box."""
    import types

    from PySide6.QtWidgets import QMessageBox

    from chattersyn.services.youtube.auth import YouTubeAuth

    class _NoSecrets:
        def get(self, key):
            return None

    calls, boxes = [], []
    fresh._youtube = types.SimpleNamespace(auth=YouTubeAuth(None, _NoSecrets()))
    monkeypatch.setattr(QMessageBox, "exec", lambda box: boxes.append(box.text()) or 0)
    monkeypatch.setattr(fresh, "_use_own_youtube_client", lambda: calls.append("file dialog"))

    async def fake_run(path):
        calls.append(("sign in", path))

    monkeypatch.setattr(fresh, "_run_youtube_auth", fake_run)
    try:
        buttons = {b.text(): b for b in fresh._tabs[0].welcome.findChildren(QPushButton)}
        buttons["Connect YouTube"].click()
        await asyncio.sleep(0)
        assert calls == [("sign in", None)]
        assert boxes == []
    finally:
        fresh._youtube = None


async def test_hint_shows_without_prefix(fresh):
    """PRF-22 in the window: the status bar and the tab read the hint itself."""
    bridge.auth_state.emit("youtube", False, NO_ACCOUNT_HINT)
    assert fresh.statusBar().currentMessage() == HINT
    tab = fresh._tabs[0]
    tab.message_model.flush()
    assert HINT in [m.plain for m in tab.message_model.all_messages() if m.is_system]


async def test_demo_shows_no_panel(qapp, tmp_path):
    w = MainWindow(Settings({}), demo=True,
                   qsettings=QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    try:
        assert not any(_welcome_shown(tab) for tab in w._tabs)
    finally:
        w.close()


async def test_panel_returns_after_youtube_disconnect(fresh):
    """Final review: disconnecting the only account brings the panel back at once."""
    import types

    fresh._youtube = types.SimpleNamespace(
        tokens="tok",
        auth=types.SimpleNamespace(revocable_token=lambda: None, clear_token=lambda: None))
    fresh._update_welcome()
    assert not _welcome_shown(fresh._tabs[0])
    fresh._disconnect_youtube_account()
    assert _welcome_shown(fresh._tabs[0])
