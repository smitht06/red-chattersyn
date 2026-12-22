"""ui.notices: the welcome panel, update notice, terms window and quota texts."""

import asyncio

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QPushButton

from chattersyn import app as app_module
from chattersyn.config import Settings
from chattersyn.core.async_tools import bridge
from chattersyn.models import Author, Message, Platform, TextRun
from chattersyn.services import updates
from chattersyn.services.twitch.auth import TwitchTokens
from chattersyn.services.youtube.service import NO_ACCOUNT_HINT
from chattersyn.ui import main_window as mw
from chattersyn.ui import notices
from chattersyn.ui.main_window import MainWindow
from chattersyn.ui.notices import (
    SETTINGS_ACCOUNTS_LINK,
    TermsWindow,
    ask_terms,
    block_reason,
    needs_agreement,
    quota_row,
    status_text,
)
from chattersyn.ui.settings_dialog import SettingsDialog

# -- First launch (first-run capability): PRF-18..22. ------------------------------------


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
    for service in (w.youtube, w.twitch):
        if service is not None:
            await service.stop()
    if w.updates.task is not None:
        w.updates.task.cancel()  # no update request from a test
    w.twitch = None
    w.youtube = None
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
    tab = fresh.notebook.tabs[0]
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

    fresh.twitch = _Signed()
    fresh.router.on_auth_state("twitch", True, "connected")
    assert not any(_welcome_shown(tab) for tab in fresh.notebook.tabs)


async def test_first_chat_message_shows_that_tabs_chat(fresh):
    """PRF-20: system rows don't count; a chat message does, in its own tab only."""
    stream_tab = fresh.notebook.tabs[0]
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
    monkeypatch.setattr(fresh.accounts, "connect_twitch", lambda: calls.append("twitch") or True)
    monkeypatch.setattr(fresh.accounts, "connect_youtube", lambda: calls.append("youtube"))
    monkeypatch.setattr(fresh.notebook, "new_twitch_tab", lambda: calls.append("channel"))
    buttons = {b.text(): b for b in fresh.notebook.tabs[0].welcome.findChildren(QPushButton)}
    buttons["Connect Twitch"].click()
    buttons["Connect YouTube"].click()
    buttons["Open a channel…"].click()
    assert calls == ["twitch", "youtube", "channel"]


async def test_hint_shows_without_prefix(fresh):
    """PRF-22 in the window: the status bar and the tab read the hint itself."""
    bridge.auth_state.emit("youtube", False, NO_ACCOUNT_HINT)
    assert fresh.statusBar().currentMessage() == HINT
    tab = fresh.notebook.tabs[0]
    tab.message_model.flush()
    assert HINT in [m.plain for m in tab.message_model.all_messages() if m.is_system]


async def test_demo_shows_no_panel(qapp, tmp_path):
    w = MainWindow(Settings({}), demo=True,
                   qsettings=QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    try:
        assert not any(_welcome_shown(tab) for tab in w.notebook.tabs)
    finally:
        w.close()


async def test_panel_returns_after_youtube_disconnect(fresh):
    """Final review: disconnecting the only account brings the panel back at once."""
    import types

    fresh.youtube = types.SimpleNamespace(
        tokens="tok",
        auth=types.SimpleNamespace(revocable_token=lambda: None, clear_token=lambda: None))
    fresh.update_welcome()
    assert not _welcome_shown(fresh.notebook.tabs[0])
    fresh.accounts.disconnect_youtube_account()
    assert _welcome_shown(fresh.notebook.tabs[0])


# -- Daily update check and the status-bar notice (update-notice capability): ------------
# PRF-23..27, PRF-34, PRF-64.


NOW = 2_000_000_000.0
NEWER = "v99.0.0"


def _release(tag):
    return {"tag_name": tag, "draft": False, "prerelease": False,
            "html_url": f"https://github.com/smitht06/red-chattersyn/releases/tag/{tag}"}


@pytest.fixture(autouse=True)
def _no_installed_cask(monkeypatch, tmp_path):
    """The notice text never depends on this computer: on a Mac with ChatterSyn's
    Homebrew cask installed, the real check adds "brew upgrade". Look for the cask in
    an empty folder instead."""
    real = updates.install_method
    monkeypatch.setattr(updates, "install_method",
                        lambda **kwargs: real(**kwargs, caskroom=tmp_path / "Caskroom" / "chattersyn"))


@pytest.fixture
async def win(make_window):
    """The first-run demo window: one Stream tab."""
    return make_window()


class _Net:
    """Injected clock and fetch; counts requests."""

    def __init__(self, win, answers=None, now=NOW):
        self.now = now
        self.calls = 0
        self.answers = list(answers or [])
        win.updates.clock = lambda: self.now
        win.updates.fetch = self.fetch

    async def fetch(self):
        self.calls += 1
        answer = self.answers.pop(0) if self.answers else []
        if isinstance(answer, Exception):
            raise answer
        return answer


def _stop_after(delays, count):
    async def sleep(seconds):
        delays.append(seconds)
        if len(delays) >= count:
            raise asyncio.CancelledError
    return sleep


def _notice(win):
    return win.updates.notice


async def test_demo_never_checks(win):
    """PRF-27."""
    assert win.updates.task is None


async def test_first_start_checks_once_after_the_delay(win):
    """PRF-23."""
    net = _Net(win, [[]])
    delays = []
    win.updates.sleep = _stop_after(delays, 2)
    with pytest.raises(asyncio.CancelledError):
        await win.updates.loop()
    assert delays[0] == updates.START_DELAY
    assert net.calls == 1
    assert win.settings.get("updates.last_check") == NOW


async def test_restart_the_same_day_waits(win):
    """PRF-24: checked 2 h ago → no request until 24 h after that check."""
    win.settings.set("updates.last_check", NOW - 2 * 3600)
    net = _Net(win)
    delays = []
    win.updates.sleep = _stop_after(delays, 2)
    with pytest.raises(asyncio.CancelledError):
        await win.updates.loop()
    assert net.calls == 0
    assert delays[1] <= updates.WAKE_CHECK_SECONDS  # wakes often, still no request


async def test_check_after_sleep_AVF_105(win):
    """AVF-105: after a long sleep the update check runs within one wake interval of waking."""
    win.settings.set("updates.last_check", NOW - 20 * 3600)
    net = _Net(win, [[]])
    delays = []

    async def sleep(seconds):
        delays.append(seconds)
        if len(delays) == 2:
            net.now += 30 * 3600  # the wall clock jumps; monotonic time didn't
        if len(delays) >= 3:
            raise asyncio.CancelledError
    win.updates.sleep = sleep
    with pytest.raises(asyncio.CancelledError):
        await win.updates.loop()
    assert delays[1] <= updates.WAKE_CHECK_SECONDS == 900
    assert net.calls == 1


async def test_setting_off_sends_nothing(win):
    """PRF-25."""
    win.settings.set("updates.check", False)
    net = _Net(win, [[_release(NEWER)]])
    await win.updates.check()
    assert net.calls == 0
    assert not _notice(win).isVisibleTo(win)


@pytest.mark.parametrize("answer", [RuntimeError("offline"), {"message": "rate limited"}, None])
async def test_failed_check_shows_nothing(win, answer):
    """PRF-26."""
    _Net(win, [answer])
    await win.updates.check()
    assert not _notice(win).isVisibleTo(win)
    for tab in win.notebook.tabs:
        tab.message_model.flush()
        assert not [m for m in tab.message_model.all_messages() if m.is_system]


async def test_newer_release_shows_and_dismiss_remembers(win, tmp_path):
    """PRF-34: ✕ hides it for that version, across restarts; a newer one shows again."""
    _Net(win, [[_release(NEWER)]])
    await win.updates.check()
    notice = _notice(win)
    assert notice.isVisibleTo(win)
    assert notice.text() == "ChatterSyn 99.0.0 is available"
    assert notice.url() == "https://github.com/smitht06/red-chattersyn/releases/tag/v99.0.0"
    notice.dismiss_button.click()
    assert not notice.isVisibleTo(win)
    assert win.settings.get("updates.dismissed") == "99.0.0"

    restarted = MainWindow(win.settings, demo=True,
                           qsettings=QSettings(str(tmp_path / "qt2.ini"), QSettings.Format.IniFormat))
    try:
        net = _Net(restarted, [[_release(NEWER)], [_release("v99.0.1"), _release(NEWER)]],
                   now=NOW + 25 * 3600)
        await restarted.updates.check()
        assert not _notice(restarted).isVisibleTo(restarted)
        net.now += 25 * 3600
        await restarted.updates.check()
        assert _notice(restarted).text() == "ChatterSyn 99.0.1 is available"
    finally:
        restarted.close()


async def test_turning_the_setting_off_hides_the_notice(win):
    """PRF-64."""
    _Net(win, [[_release(NEWER)]])
    await win.updates.check()
    assert _notice(win).isVisibleTo(win)
    win.settings.set("updates.check", False)
    win._apply_settings()
    assert not _notice(win).isVisibleTo(win)


async def test_app_store_never_checks(qapp, tmp_path, monkeypatch, app_store):
    """MAS-63: a real (non-demo) start of the App Store build sends no update request."""
    from chattersyn.ui import main_window as mw

    async def started(self):
        self._mark_services_started()

    monkeypatch.setattr(mw.MainWindow, "_start_services", started)
    w = MainWindow(Settings({"updates": {"check": True, "last_check": 0.0}}), demo=False,
                   qsettings=QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    try:
        for service in (w.youtube, w.twitch):
            if service is not None:
                await service.stop()
        w.twitch = None
        w.youtube = None
        started_loop = w.updates.task
        if started_loop is not None:
            started_loop.cancel()  # no update request from a test, even in RED
        assert started_loop is None
        net = _Net(w, [[_release(NEWER)]], now=NOW + 25 * 3600)
        await w.updates.check()
        assert net.calls == 0
        assert not _notice(w).isVisibleTo(w)
    finally:
        w.close()


def test_app_store_hides_the_switch(qapp, tmp_path, app_store):
    """MAS-64."""
    dialog = SettingsDialog(Settings({}), tmp_path)
    try:
        boxes = [b for b in dialog.findChildren(QCheckBox) if b.text() == "Check for new versions"]
        assert boxes == []
    finally:
        dialog.deleteLater()


@pytest.mark.parametrize("stored", [True, False])
def test_app_store_save_keeps_updates_check(qapp, tmp_path, app_store, stored):
    """MAS-64: with the switch hidden, OK leaves the stored value as it was."""
    settings = Settings({"updates": {"check": stored}})
    dialog = SettingsDialog(settings, tmp_path)
    dialog.accept()
    assert settings.get("updates.check") is stored
    dialog.deleteLater()


def test_general_page_has_the_switch(qapp, tmp_path):
    settings = Settings({})
    dialog = SettingsDialog(settings, tmp_path)
    box = next(b for b in dialog.findChildren(QCheckBox) if b.text() == "Check for new versions")
    assert box.isChecked()
    box.setChecked(False)
    dialog.accept()
    assert settings.get("updates.check") is False
    dialog.deleteLater()


def test_due():
    assert updates.due(0.0, NOW)
    assert not updates.due(NOW - 3600, NOW)
    assert updates.due(NOW - updates.CHECK_INTERVAL, NOW)
    assert updates.due(NOW + 3600, NOW)  # a clock set back: check rather than wait forever


# -- The terms agreement window in the App Store build (AVF-34..38, AVF-111). ------------


TEXT = (
    "ChatterSyn shows live Twitch and YouTube chats. There's no tolerance for "
    "objectionable content or abusive users: Twitch's Community Guidelines and YouTube's "
    "Community Guidelines apply to everything you send and read here. You can ignore, "
    "block and report people from their user card, and hide words in Settings → Safety.")


def _shown_terms():
    return [w for w in QApplication.topLevelWidgets()
            if isinstance(w, TermsWindow) and w.isVisible()]


def _press(window, text):
    [button] = [b for b in window.findChildren(QPushButton) if b.text() == text]
    button.click()


def test_window_text_AVF_111(qapp):
    """AVF-111: title, text, both guideline links, Agree and Quit."""
    window = TermsWindow()
    try:
        assert window.windowTitle() == "Before you start"
        [label] = [lb for lb in window.findChildren(QLabel) if "Community" in lb.text()]
        assert label.openExternalLinks()
        doc = label.text()
        assert "There's no tolerance for objectionable content or abusive users" in doc
        assert 'href="https://safety.twitch.tv/s/article/Community-Guidelines"' in doc
        assert ('href="https://www.youtube.com/howyoutubeworks/policies/'
                'community-guidelines/"') in doc
        from PySide6.QtGui import QTextDocument
        plain = QTextDocument()
        plain.setHtml(doc)
        assert plain.toPlainText() == TEXT
        assert sorted(b.text() for b in window.findChildren(QPushButton)) == ["Agree", "Quit"]
    finally:
        window.deleteLater()


def test_needs_agreement(app_store):
    """AVF-35/37: an App Store user who hasn't agreed is asked; once agreed, never again."""
    assert needs_agreement(Settings({}))
    assert needs_agreement(Settings({"tabs": [{"twitch_channel": "chan"}]}))
    assert not needs_agreement(Settings({"terms": {"agreed": True}}))


def test_other_builds_never_AVF_38():
    """AVF-38: the other builds never show it."""
    assert not needs_agreement(Settings({}))


async def test_agree_is_remembered_AVF_37(qapp, app_store, tmp_path):
    settings = Settings({}, path=tmp_path / "settings.json")
    task = asyncio.ensure_future(ask_terms(settings))
    await asyncio.sleep(0)
    [window] = _shown_terms()
    _press(window, "Agree")
    assert await task is True
    assert Settings.load(tmp_path).get("terms.agreed") is True
    assert not needs_agreement(Settings.load(tmp_path))


async def test_close_is_quit(qapp, app_store, tmp_path):
    settings = Settings({}, path=tmp_path / "settings.json")
    task = asyncio.ensure_future(ask_terms(settings))
    await asyncio.sleep(0)
    [window] = _shown_terms()
    window.close()
    assert await task is False
    assert needs_agreement(settings)


class _Built(Exception):
    pass


@pytest.fixture
def main_parts(monkeypatch, tmp_path):
    """_main without the disk cache or a real MainWindow: a fake window records when
    it is built (and whether the terms window was still showing then)."""
    built = []

    class FakeWindow:
        def __init__(self, settings, demo=False):
            built.append(bool(_shown_terms()))

        def show(self):
            pass

    async def fake_quit(window):
        return None

    monkeypatch.setattr(app_module, "MainWindow", FakeWindow)
    monkeypatch.setattr(app_module, "_quit", fake_quit)
    monkeypatch.setattr(app_module, "cache_dir", lambda: tmp_path / "cache")
    monkeypatch.setattr(app_module, "_prune_disk_cache", lambda disk: None)
    yield built


async def test_first_start_shows_before_main_window_AVF_34(qapp, app_store, main_parts,
                                                          tmp_path):
    """AVF-34/35: the agreement window shows first; Agree opens the main window."""
    settings = Settings({"tabs": [{"twitch_channel": "chan"}]}, path=tmp_path / "s.json")
    task = asyncio.ensure_future(app_module._main(qapp, settings, demo=True))
    await asyncio.sleep(0)
    [window] = _shown_terms()
    assert main_parts == []
    _press(window, "Agree")
    for _ in range(5):
        await asyncio.sleep(0)
    assert main_parts == [False]
    qapp.lastWindowClosed.emit()
    assert await task is None
    qapp.setQuitOnLastWindowClosed(True)


async def test_quit_exits_without_window_AVF_36(qapp, app_store, main_parts, tmp_path):
    """AVF-36: Quit ends without a main window, and the window shows again next time."""
    settings = Settings({}, path=tmp_path / "s.json")
    task = asyncio.ensure_future(app_module._main(qapp, settings, demo=True))
    await asyncio.sleep(0)
    [window] = _shown_terms()
    assert not qapp.quitOnLastWindowClosed()  # closing it must not stop the loop
    _press(window, "Quit")
    assert await task is None
    assert main_parts == []
    assert needs_agreement(Settings.load(tmp_path))
    qapp.setQuitOnLastWindowClosed(True)


async def test_other_builds_open_the_window_at_once(qapp, main_parts, tmp_path):
    """AVF-38 through _main: no agreement window, the main window opens."""
    task = asyncio.ensure_future(app_module._main(qapp, Settings({}), demo=True))
    for _ in range(3):
        await asyncio.sleep(0)
    assert main_parts == [False]
    qapp.lastWindowClosed.emit()
    assert await task is None
    qapp.setQuitOnLastWindowClosed(True)


def test_module_exports():
    assert notices.TERMS_TITLE == "Before you start"


# -- GSI-10, GSI-11, GSI-16: the YouTube quota texts and chat rows. ----------------------


SHARED_ROW_TEXT = (
    "ChatterSyn's daily YouTube quota, shared by everyone who uses its built-in Google "
    "sign-in, is used up until 09:05. Your own YouTube API key (for public chats) or "
    "your own Google client (for everything) avoids it: ")


def test_texts():
    """GSI-11, GSI-10, GSI-16: the status, tooltip, refusal and both quota rows, word for word."""
    assert SETTINGS_ACCOUNTS_LINK == "chattersyn:settings-accounts"
    assert status_text("09:05", shared=True) == \
        "Shared YouTube quota used up · resumes at 09:05"
    assert status_text("09:05", shared=False) == "YouTube quota used up · resumes at 09:05"
    assert block_reason("09:05", shared=True) == \
        "Shared YouTube quota used up — resumes at 09:05"
    assert block_reason("09:05", shared=False) == "YouTube quota used up — resumes at 09:05"

    row = quota_row("lc1", "09:05", shared_limit=True, watch_key="k1")
    assert row.is_system
    assert row.platform is Platform.YOUTUBE
    assert row.channel_id == "lc1"
    assert row.extra == {"watch_key": "k1"}
    assert row.plain == SHARED_ROW_TEXT + "Settings → Accounts"
    assert row.runs == [
        TextRun(SHARED_ROW_TEXT),
        TextRun("Settings → Accounts", link="chattersyn:settings-accounts"),
    ]

    plain = quota_row("lc1", "09:05", shared_limit=False, watch_key="k1")
    assert plain.is_system
    assert plain.platform is Platform.YOUTUBE
    assert plain.extra == {"watch_key": "k1"}
    assert plain.plain == "YouTube quota used up · resumes at 09:05"
    assert plain.runs == [TextRun("YouTube quota used up · resumes at 09:05")]


APP_STORE_ROW_TEXT = (
    "The App Store version's daily YouTube quota, shared by everyone who uses it, is "
    "used up until 09:05. Your own YouTube API key avoids it: ")


def test_app_store_pool_row_text_AVF_59():
    """AVF-59: the App Store pool's row, word for word, with its Settings link."""
    from chattersyn.ui.notices import app_store_row

    row = quota_row("lc1", "09:05", shared_limit=True, watch_key="k1", app_store=True)
    assert row.plain == APP_STORE_ROW_TEXT + "Settings → Accounts"
    assert row.runs == [
        TextRun(APP_STORE_ROW_TEXT),
        TextRun("Settings → Accounts", link="chattersyn:settings-accounts"),
    ]
    assert row.extra == {"watch_key": "k1"}
    import datetime as dt
    local = dt.datetime(2026, 11, 10, 9, 5).astimezone()
    assert app_store_row(local) == APP_STORE_ROW_TEXT + "Settings → Accounts"
