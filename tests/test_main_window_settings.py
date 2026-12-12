"""MainWindow settings wiring: hotkey registry, geometry persistence,
restore-tabs gate, apply-on-accept plumbing, account disconnect helpers."""

import asyncio
import json
import types

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox, QWidget

from chattersyn.config.settings import Settings
from chattersyn.services.twitch.service import REJECTED_MESSAGE
from chattersyn.ui import main_window
from chattersyn.ui.main_window import MainWindow
from chattersyn.ui.settings_dialog import SettingsDialog


@pytest.fixture
def qsettings(tmp_path):
    return QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat)


@pytest.fixture
async def win(qapp, qsettings):
    w = MainWindow(Settings({}), demo=True, qsettings=qsettings)
    for feed in list(w._feeds):  # silence the demo feed generator
        feed.stop()
    w._feeds.clear()
    yield w
    w.close()


# -- hotkey registry -----------------------------------------------------------------


async def test_hotkeys_registered_from_defaults(win):
    assert "new_tab" in win._hotkey_shortcuts
    assert "close_tab" in win._hotkey_shortcuts
    assert win._hotkey_shortcuts["new_tab"].key().toString() == "Ctrl+T"
    assert "toggle_theme" not in win._hotkey_shortcuts  # default binding is empty


async def test_hotkeys_respect_custom_bindings_and_empty(qapp, qsettings, tmp_path):
    # Overrides deep-merge with the defaults (Settings semantics): custom
    # bindings win for the edited keys, the rest stay default.
    w = MainWindow(Settings({"hotkeys": {"new_tab": "Ctrl+N", "toggle_theme": "F8"}}),
                   demo=True, qsettings=qsettings)
    try:
        assert w._hotkey_shortcuts["new_tab"].key().toString() == "Ctrl+N"
        assert w._hotkey_shortcuts["toggle_theme"].key().toString() == "F8"
        assert w._hotkey_shortcuts["open_settings"].key().toString() == "Ctrl+,"
    finally:
        w.close()


async def test_rebind_hotkeys_after_settings_change(win):
    win._settings.set("hotkeys.new_tab", "Ctrl+Shift+N")
    win._rebind_hotkeys()
    assert win._hotkey_shortcuts["new_tab"].key().toString() == "Ctrl+Shift+N"
    win._settings.set("hotkeys.new_tab", "")
    win._rebind_hotkeys()
    assert "new_tab" not in win._hotkey_shortcuts


async def test_hotkey_handlers_cover_all_actions(win):
    assert set(win._hotkey_handlers()) == {
        "open_settings", "new_tab", "close_tab", "next_tab", "prev_tab",
        "focus_input", "toggle_search", "toggle_theme", "emote_picker",
        "zoom_in", "zoom_out", "zoom_reset", "toggle_dashboard"}


# -- tab cycling / focus / search ------------------------------------------------------


async def test_notebook_next_prev_wrap(win):
    win._notebook.addTab(QWidget(), "extra")
    assert win._notebook.currentIndex() == 0
    win._notebook_next()
    assert win._notebook.currentIndex() == 1
    win._notebook_next()
    assert win._notebook.currentIndex() == 0
    win._notebook_prev()
    assert win._notebook.currentIndex() == 1


async def test_toggle_search_opens_popup_for_current_tab(win):
    win._toggle_search()
    assert win._search_popup is not None
    win._search_popup.close()


async def test_focus_input_no_crash(win):
    win._focus_input()  # window never shown — just must not raise


# -- geometry persistence ---------------------------------------------------------------


async def test_close_saves_geometry_and_second_window_restores(qapp, qsettings):
    w1 = MainWindow(Settings({}), demo=True, qsettings=qsettings)
    # Smaller than Qt's offscreen screen (800x600 on Linux): restoreGeometry
    # shrinks a window that doesn't fit, which made CI see 798 wide.
    w1.resize(712, 508)
    assert w1._qsettings.value("main_window/geometry") is None  # not saved yet
    w1.close()
    assert w1._qsettings.value("main_window/geometry") is not None

    w2 = MainWindow(Settings({}), demo=True, qsettings=qsettings)
    try:
        assert (w2.width(), w2.height()) == (712, 508)
    finally:
        w2.close()


# -- restore-tabs gate -------------------------------------------------------------------


async def test_saved_tabs_restored_by_default(qapp, qsettings):
    w = MainWindow(Settings({"tabs": [{"twitch_channel": "xqc"}]}),
                   demo=True, qsettings=qsettings)
    try:
        assert [tab.twitch_channel for tab in w._tabs] == ["xqc"]
    finally:
        w.close()


async def test_saved_tabs_skipped_when_restore_disabled(qapp, qsettings):
    w = MainWindow(Settings({"tabs": [{"twitch_channel": "xqc"}],
                            "general": {"restore_tabs": False}}),
                   demo=True, qsettings=qsettings)
    try:
        assert len(w._tabs) == 1
        assert w._tabs[0] in w._streamer_tabs  # first-run default: the Stream tab
    finally:
        w.close()


# -- apply settings -----------------------------------------------------------------------


async def test_apply_settings_propagates_scrollback_and_scale(win):
    win._settings.set("scrollback", 500)
    win._settings.set("ui_scale", 1.2)
    win._apply_settings()
    assert win._tabs[0].view.message_model.max_messages == 500


# -- open settings dialog plumbing ---------------------------------------------------------


class _FakeSettingsDialog:
    captured: list[dict] = []

    def __init__(self, *args, **kwargs):
        _FakeSettingsDialog.captured.append(kwargs)

    def exec(self):
        return QDialog.DialogCode.Accepted


async def test_open_settings_builds_dialog_and_applies(win, monkeypatch):
    applied = []
    monkeypatch.setattr(win, "_apply_settings", lambda: applied.append(1))
    monkeypatch.setattr("chattersyn.ui.main_window.SettingsDialog", _FakeSettingsDialog)
    _FakeSettingsDialog.captured.clear()

    win._open_settings()

    assert applied == [1]
    kwargs = _FakeSettingsDialog.captured[0]
    assert kwargs["twitch_status"] == "Not connected"
    assert kwargs["youtube_status"] == "Not connected"
    assert "on_twitch_secret" not in kwargs  # Twitch has no secret anymore
    assert "twitch_client_secret" not in kwargs
    assert kwargs["on_youtube_api_key"] is None
    assert kwargs["connect_twitch"] is None


class _FakeSecrets:
    def __init__(self):
        self.data = {}

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value):
        self.data[key] = value

    def delete(self, key):
        self.data.pop(key, None)


async def test_save_youtube_api_key_routes_to_secrets_store(win):
    win._secrets = _FakeSecrets()
    win._save_youtube_api_key("AIza-key")
    assert win._secrets.data == {"youtube_api_key": "AIza-key"}
    win._save_youtube_api_key("")
    assert win._secrets.data == {}


async def test_disconnect_helpers_noop_in_demo(win):
    win._disconnect_twitch_account()  # no services: must not raise
    win._disconnect_youtube_account()


# -- YouTube connect routing ---------------------------------------------------------------


class _FakeYouTubeAuth:
    def __init__(self, configured: bool):
        self._configured = configured

    def configured(self):
        return self._configured


def _prepare(win, monkeypatch, configured: bool, answer: bool | None = None) -> list:
    """Fake YouTube account state; `answer` fakes the App Store YouTube message
    (True = "Use Own Google Client…", False = "Close") and records it."""
    calls: list = []
    win._youtube = types.SimpleNamespace(auth=_FakeYouTubeAuth(configured))
    monkeypatch.setattr(win, "_use_own_youtube_client", lambda: calls.append("file dialog"))

    async def fake_run(path):
        calls.append(("sign in", path))

    monkeypatch.setattr(win, "_run_youtube_auth", fake_run)
    if answer is not None:
        from chattersyn.ui import app_store_youtube

        monkeypatch.setattr(app_store_youtube, "ask_use_own_client",
                            lambda parent: calls.append("message") or answer)
    return calls


def _route(win, monkeypatch, configured: bool, answer: bool | None = None) -> list:
    calls = _prepare(win, monkeypatch, configured, answer)
    win._connect_youtube()
    return calls


async def test_connect_youtube_signs_in_straight_away_with_a_client(win, monkeypatch):
    calls = _route(win, monkeypatch, configured=True)
    await asyncio.sleep(0)
    assert calls == [("sign in", None)]  # no client_secrets.json picker


async def test_connect_youtube_without_any_client_asks_for_client_secrets(win, monkeypatch):
    calls = _route(win, monkeypatch, configured=False)
    await asyncio.sleep(0)
    assert calls == ["file dialog"]


# -- App Store build: the App Store YouTube message --------------------------------------

APP_STORE_MESSAGE = (
    "YouTube sign-in isn't in the App Store version yet — it's coming in an update. "
    "Until then, you can read public YouTube chats with your own Data API key, or sign "
    "in through your own Google Cloud project."
)


async def test_app_store_without_client_shows_message(win, monkeypatch, app_store):
    """MAS-15: File → Connect YouTube Account… shows the message, and nothing starts."""
    calls = _prepare(win, monkeypatch, configured=False, answer=False)
    action = next(a for a in win.findChildren(QAction) if a.text() == "Connect YouTube Account…")
    action.trigger()
    await asyncio.sleep(0)
    assert calls == ["message"]


async def test_app_store_every_entry_point_shows_message(win, monkeypatch, tmp_path, app_store):
    """MAS-15: the Dashboard's and Settings → Accounts' Connect buttons show it too."""
    from chattersyn.ui import dashboard_controller as dc
    from chattersyn.ui.settings_dialog import SettingsDialog

    calls = _prepare(win, monkeypatch, configured=False, answer=False)
    dc._state(win)  # wires the Dashboard's signals
    win._dashboard_host.panel.youtube.connect_clicked.emit()
    dialog = SettingsDialog(Settings({}), tmp_path, connect_youtube=win._connect_youtube)
    try:
        dialog._on_connect_youtube()  # Settings → Accounts → YouTube "Connect Account…"
        await asyncio.sleep(0)
        assert calls == ["message", "message"]
    finally:
        dialog.deleteLater()


async def test_app_store_closed_message_keeps_settings_status(win, monkeypatch, tmp_path,
                                                              app_store):
    """MAS-15: closing the message starts no sign-in, so the status doesn't claim one."""
    from chattersyn.ui.settings_dialog import SettingsDialog

    _prepare(win, monkeypatch, configured=False, answer=False)
    dialog = SettingsDialog(Settings({}), tmp_path, connect_youtube=win._connect_youtube)
    try:
        dialog._on_connect_youtube()
        assert dialog._youtube_status_label.text() == "Not connected"
    finally:
        dialog.deleteLater()


async def test_app_store_message_button_opens_picker(win, monkeypatch, app_store):
    """MAS-16."""
    calls = _route(win, monkeypatch, configured=False, answer=True)
    await asyncio.sleep(0)
    assert calls == ["message", "file dialog"]


async def test_app_store_with_saved_client_signs_in(win, monkeypatch, app_store):
    """MAS-17: an own client is saved: Google sign-in starts, no message."""
    calls = _route(win, monkeypatch, configured=True, answer=False)
    await asyncio.sleep(0)
    assert calls == [("sign in", None)]


def test_app_store_message_box(qapp):
    """MAS-15: the message's text and its two buttons."""
    from chattersyn.ui import app_store_youtube

    box = app_store_youtube.message_box(None)
    try:
        assert box.text() == APP_STORE_MESSAGE
        roles = {b.text(): box.buttonRole(b) for b in box.buttons()}
        assert roles == {"Use Own Google Client…": QMessageBox.ButtonRole.AcceptRole,
                         "Close": QMessageBox.ButtonRole.RejectRole}
    finally:
        box.deleteLater()


@pytest.mark.parametrize(("pressed", "expected"),
                         [("Use Own Google Client…", True), ("Close", False)])
def test_app_store_message_answer(qapp, monkeypatch, pressed, expected):
    """MAS-16: only "Use Own Google Client…" goes on to the picker."""
    from chattersyn.ui import app_store_youtube

    def press(box):
        next(b for b in box.buttons() if b.text() == pressed).click()
        return 0

    monkeypatch.setattr(QMessageBox, "exec", press)
    assert app_store_youtube.ask_use_own_client(None) is expected


async def test_app_store_own_client_button_signs_in_with_picked_file(win, monkeypatch,
                                                                     app_store):
    """MAS-12: Use Own Google Client… → the picked client_secrets.json → Google sign-in."""
    calls = []
    win._youtube = types.SimpleNamespace(auth=_FakeYouTubeAuth(False))
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        lambda *args, **kwargs: ("/x/client_secrets.json", "JSON files (*.json)"))

    async def fake_run(path):
        calls.append(("sign in", path))

    monkeypatch.setattr(win, "_run_youtube_auth", fake_run)
    win._use_own_youtube_client()
    await asyncio.sleep(0)
    assert calls == [("sign in", "/x/client_secrets.json")]


async def test_app_store_reads_picked_client_file_through_qt(win, monkeypatch, tmp_path,
                                                             app_store):
    """MAS-12 (live check 6.1): in the App Store sandbox, Qt 6.12 hands the file
    panel's access to the picked file over to its own security-scoped file engine,
    so a plain Python read of that path is refused (EPERM). The picked
    client_secrets.json is read through Qt, and Google's sign-in page opens."""
    client = {"installed": {"client_id": "1-abc.apps.googleusercontent.com",
                            "client_secret": "test-secret",
                            "token_uri": "https://oauth2.googleapis.com/token",
                            "redirect_uris": ["http://localhost"]}}
    picked = tmp_path / "client_secret_1-abc.apps.googleusercontent.com.json"
    picked.write_text(json.dumps(client), encoding="utf-8")

    def sandboxed_open(file, *args, **kwargs):
        raise PermissionError(1, "Operation not permitted", str(file))

    monkeypatch.setattr(main_window, "open", sandboxed_open, raising=False)
    loaded, opened = [], []

    class _Auth:
        def set_client_secrets(self, data):
            loaded.append(data)

        async def begin_flow(self):
            return "https://accounts.google.com/o/oauth2/auth?client_id=1-abc"

        async def wait_for_code(self):
            return False

        async def ensure_valid(self):
            return None

    win._youtube = types.SimpleNamespace(auth=_Auth(), tokens=None)
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    await win._run_youtube_auth(str(picked))
    assert [box for box in win.findChildren(QMessageBox) if box.isVisible()] == []
    assert loaded == [client]
    assert opened == ["https://accounts.google.com/o/oauth2/auth?client_id=1-abc"]


async def test_open_settings_shows_youtube_connected_after_sign_in(win, monkeypatch):
    """MAS-12 (live check 6.1): a sign-in started from Settings → Accounts ("Use Own
    Google Client…" or "Connect Account…") finishes while Settings is still open.
    Its account row was filled only when Settings opened, so it kept saying "Not
    connected" after Google approved the sign-in, and the developer signed out and
    in again. The open Settings follows the sign-in."""
    win._youtube = types.SimpleNamespace(
        tokens=None,
        auth=types.SimpleNamespace(configured=lambda: True, uses_builtin_client=lambda: False),
        watch=lambda target, tab_key: None, unwatch=lambda tab_key: None,  # the Stream tab
        owns_channel=lambda channel_id: False)
    rows = []

    def sign_in_while_open(dialog):
        rows.append(dialog._youtube_status_label.text())
        win._youtube.tokens = object()  # Google approved the sign-in
        win._on_auth_state("youtube", True, "connected")
        rows.append(dialog._youtube_status_label.text())
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(SettingsDialog, "exec", sign_in_while_open)
    win._open_settings()
    assert rows == ["Not connected", "Connected"]


async def test_open_settings_shows_twitch_sign_in_problem(win, monkeypatch):
    """MAS-12 (live check 6.1): the Twitch row of an open Settings follows sign-in
    results the same way, here a refused sign-in."""
    rows = []

    def refused_while_open(dialog):
        win._on_auth_state("twitch", False, REJECTED_MESSAGE)
        rows.append(dialog._twitch_status_label.text())
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(SettingsDialog, "exec", refused_while_open)
    win._open_settings()
    assert rows == [f"Not connected — {REJECTED_MESSAGE}"]


async def test_load_problem_shown_at_start(qapp, qsettings):
    """LD-2: a recovered settings file is announced once at start."""
    from chattersyn.config.settings import RESTORED_MESSAGE
    settings = Settings({"tabs": [{"twitch_channel": "chan"}]})
    settings.load_problem = RESTORED_MESSAGE
    w = MainWindow(settings, demo=True, qsettings=qsettings)
    try:
        for feed in list(w._feeds):
            feed.stop()
        assert w.statusBar().currentMessage() == RESTORED_MESSAGE
        tab = w._tabs[0]
        tab._flush()
        rows = [m.plain for m in tab.view.message_model.all_messages() if m.is_system]
        assert rows.count(RESTORED_MESSAGE) == 1
    finally:
        w.close()


async def test_no_load_problem_no_row(qapp, qsettings):
    w = MainWindow(Settings({"tabs": [{"twitch_channel": "chan"}]}), demo=True,
                   qsettings=qsettings)
    try:
        for feed in list(w._feeds):
            feed.stop()
        tab = w._tabs[0]
        tab._flush()
        assert not [m for m in tab.view.message_model.all_messages()
                    if m.is_system and "settings file" in m.plain]
    finally:
        w.close()


async def test_version_in_the_title_bar_not_the_status_bar(win):
    """User request: the app version sits at the top, next to "ChatterSyn"."""
    from PySide6.QtWidgets import QLabel

    from chattersyn import version

    assert win.windowTitle() == f"ChatterSyn {version()}"
    labels = [w.text() for w in win.statusBar().findChildren(QLabel)]
    assert f"v{version()}" not in labels
