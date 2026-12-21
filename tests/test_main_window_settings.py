"""MainWindow settings wiring: hotkey registry, geometry persistence,
restore-tabs gate, apply-on-accept plumbing, account disconnect helpers."""

import asyncio
import json
import types

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QSettings, Qt
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox, QWidget

from chattersyn.config.settings import Settings
from chattersyn.core.bus import bridge
from chattersyn.services.twitch.service import REJECTED_MESSAGE
from chattersyn.ui import account_controller, main_window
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

    def deleteLater(self):  # noqa: N802 - Qt's name
        pass

    def removed_people(self):
        return []

    def hidden_words(self):
        return []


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


def _prepare(win, monkeypatch, configured: bool) -> list:
    """Fake YouTube account state; records the file dialog and each sign-in."""
    calls: list = []
    win._youtube = types.SimpleNamespace(auth=_FakeYouTubeAuth(configured))
    monkeypatch.setattr(win, "_use_own_youtube_client", lambda: calls.append("file dialog"))

    async def fake_run(path):
        calls.append(("sign in", path))

    monkeypatch.setattr(win, "_run_youtube_auth", fake_run)
    return calls


def _route(win, monkeypatch, configured: bool) -> list:
    calls = _prepare(win, monkeypatch, configured)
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


# -- App Store build: the built-in Google sign-in ------------------------------------------


async def test_app_store_every_entry_point_opens_the_box_AVF_29(win, monkeypatch, tmp_path,
                                                               app_store):
    """AVF-29 (was GSI-1, removed): in the App Store build, with no own Google client
    saved, File → "Connect YouTube Account…", the Dashboard's Connect YouTube and
    Settings → Accounts → YouTube "Connect Account…" each open the App Store YouTube
    box, and no sign-in starts."""
    from chattersyn.services.youtube.auth import YouTubeAuth
    from chattersyn.ui import app_store_youtube_box
    from chattersyn.ui import dashboard_controller as dc

    calls: list = []
    boxes: list = []
    win._youtube = types.SimpleNamespace(auth=YouTubeAuth(None, _FakeSecrets()))

    async def fake_run(path):
        calls.append(("sign in", path))

    monkeypatch.setattr(win, "_run_youtube_auth", fake_run)
    monkeypatch.setattr(app_store_youtube_box, "open_box",
                        lambda parent, use_own: boxes.append(parent))
    action = next(a for a in win.findChildren(QAction) if a.text() == "Connect YouTube Account…")
    action.trigger()
    dc._state(win)  # wires the Dashboard's signals
    win._dashboard_host.panel.youtube.connect_clicked.emit()
    dialog = SettingsDialog(Settings({}), tmp_path, connect_youtube=win._connect_youtube)
    try:
        dialog._on_connect_youtube()  # Settings → Accounts → YouTube "Connect Account…"
        await asyncio.sleep(0)
        assert calls == []
        assert len(boxes) == 3
    finally:
        dialog.deleteLater()
        win._youtube = None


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

    monkeypatch.setattr(account_controller, "open", sandboxed_open, raising=False)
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


@pytest.mark.parametrize("completed", [True, False])
async def test_completed_sign_in_tells_the_youtube_service(win, monkeypatch, completed):
    """GSI-28: a completed Google sign-in tells the YouTube service, right after the
    "connected" auth state, so a shared-quota wait that belongs to another Google
    client ends at once. A sign-in that fails or times out doesn't."""
    calls = []

    class _Auth:
        async def begin_flow(self):
            return "https://accounts.google.com/o/oauth2/auth?client_id=1-abc"

        async def wait_for_code(self):
            return completed

        async def ensure_valid(self):
            return types.SimpleNamespace(token="tok") if completed else None

    async def load_identity():
        calls.append("identity")

    win._youtube = types.SimpleNamespace(
        auth=_Auth(), tokens=None, load_identity=load_identity,
        self_channel_id=lambda: "",
        sign_in_completed=lambda: calls.append("sign_in_completed"))
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: True)

    def on_auth_state(platform, ok, detail):
        calls.append((platform, ok, detail))

    bridge.auth_state.connect(on_auth_state)
    try:
        await win._run_youtube_auth(None)
    finally:
        bridge.auth_state.disconnect(on_auth_state)
    if completed:
        assert calls == [("youtube", True, "connected"), "sign_in_completed", "identity"]
    else:
        assert calls == [("youtube", False, "sign-in failed or timed out")]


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


async def test_settings_opened_five_times_leaves_none_AVF_89(win, monkeypatch):
    """AVF-89: opening and closing Settings five times leaves no closed Settings
    window in memory (each one belonged to the main window until it quit)."""
    monkeypatch.setattr(SettingsDialog, "exec", lambda dialog: QDialog.DialogCode.Rejected)
    for _ in range(5):
        win._open_settings()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert win.findChildren(SettingsDialog) == []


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


# -- warnings ------------------------------------------------------------------------


def _shown_boxes(text: str) -> list[QMessageBox]:
    return [w for w in QApplication.topLevelWidgets()
            if isinstance(w, QMessageBox) and w.isVisible() and w.text() == text]


async def test_warning_survives_file_picker_AVF_88(win):
    """AVF-88: a sign-in error box that opens while a file picker is open stays on
    screen after the picker closes. The picker was the box's owner, and Qt's file
    pickers are deleted when they close, taking the box with them."""
    picker = QFileDialog(win)
    picker.setOption(QFileDialog.Option.DontUseNativeDialog)
    picker.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)  # like the static pickers
    picker.open()
    win._warn("YouTube", "AVF-88 sign-in error")
    picker.close()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    boxes = _shown_boxes("AVF-88 sign-in error")
    try:
        assert len(boxes) == 1
    finally:
        for box in boxes:
            box.close()


# -- stop using an own Google client; a bad client file (AVF-67, 68, 70) --------------

OWN = {"installed": {"client_id": "own.apps.googleusercontent.com",
                     "client_secret": "test-secret",
                     "token_uri": "https://oauth2.googleapis.com/token",
                     "redirect_uris": ["http://localhost"]}}


def _own_grant():
    return json.dumps({"token": "acc", "refresh_token": "ref",
                       "token_uri": "https://oauth2.googleapis.com/token",
                       "client_id": OWN["installed"]["client_id"], "client_secret": "s",
                       "expiry": "2099-01-01T00:00:00Z"})


async def test_stop_using_own_client_AVF_67(win, monkeypatch):
    """AVF-67: Stop Using Own Client deletes the client and its sign-in, sends nothing
    to Google, YouTube reads "Not connected", and Connect YouTube then starts the
    built-in sign-in."""
    from chattersyn.services.youtube.auth import CLIENT_SECRETS_KEY, TOKEN_KEY, YouTubeAuth

    revoked, calls = [], []

    async def fake_revoke(self, token):
        revoked.append(token)
        return True

    monkeypatch.setattr(YouTubeAuth, "revoke", fake_revoke)
    secrets = _FakeSecrets()
    secrets.set(CLIENT_SECRETS_KEY, json.dumps(OWN))
    secrets.set(TOKEN_KEY, _own_grant())
    win._youtube = types.SimpleNamespace(
        auth=YouTubeAuth(None, secrets),
        tokens=types.SimpleNamespace(token="acc", client_id=OWN["installed"]["client_id"]))

    async def fake_run(path):
        calls.append(("sign in", path))

    monkeypatch.setattr(win, "_run_youtube_auth", fake_run)
    try:
        win._stop_using_own_client()
        await asyncio.sleep(0)
        assert secrets.get(CLIENT_SECRETS_KEY) is None
        assert secrets.get(TOKEN_KEY) is None
        assert win._youtube.tokens is None
        assert revoked == []
        assert win._youtube_account_status() == "Not connected"
        assert win._connect_youtube() is True
        await asyncio.sleep(0)
        assert calls == [("sign in", None)]
    finally:
        win._youtube = None


async def test_stop_own_client_keeps_builtin_sign_in(win, bridge_slot):
    """Final review I2: signed in with the built-in client, an own client saved but its
    sign-in never finished: Stop Using Own Client keeps the built-in sign-in in use and
    says nothing about signing out."""
    from chattersyn.services.youtube.auth import CLIENT_SECRETS_KEY, TOKEN_KEY, YouTubeAuth

    builtin_grant = json.dumps({"token": "acc", "refresh_token": "r",
                                "token_uri": "https://oauth2.googleapis.com/token",
                                "client_id": "builtin.apps.googleusercontent.com",
                                "client_secret": "s", "expiry": "2099-01-01T00:00:00Z"})
    secrets = _FakeSecrets()
    secrets.set(CLIENT_SECRETS_KEY, json.dumps(OWN))
    secrets.set(TOKEN_KEY, builtin_grant)
    tokens = types.SimpleNamespace(token="acc", client_id="builtin.apps.googleusercontent.com")
    win._youtube = types.SimpleNamespace(auth=YouTubeAuth(None, secrets), tokens=tokens)
    states = []
    bridge_slot(bridge.auth_state, lambda platform, ok, detail: states.append(detail))
    try:
        win._stop_using_own_client()
        assert secrets.get(CLIENT_SECRETS_KEY) is None
        assert secrets.get(TOKEN_KEY) == builtin_grant
        assert win._youtube.tokens is tokens
        assert "signed out" not in states
    finally:
        win._youtube = None


async def test_stop_in_app_store_reads_with_key_AVF_68(win, monkeypatch, app_store):
    """AVF-68: in the App Store build, stopping the own client reads public YouTube
    with the built-in key again."""
    from chattersyn import edition
    from chattersyn.services.youtube.auth import CLIENT_SECRETS_KEY, TOKEN_KEY
    from chattersyn.services.youtube.quota import Pool
    from chattersyn.services.youtube.service import YouTubeService

    monkeypatch.setattr(edition, "APP_STORE_YOUTUBE_KEY", "BUILTIN")
    secrets = _FakeSecrets()
    secrets.set(CLIENT_SECRETS_KEY, json.dumps(OWN))
    secrets.set(TOKEN_KEY, _own_grant())
    svc = YouTubeService(Settings({}), secrets)
    svc.tokens = types.SimpleNamespace(token="acc", client_id=OWN["installed"]["client_id"])
    win._youtube = svc
    try:
        assert svc.public_pool() is Pool.SHARED
        win._stop_using_own_client()
        assert svc.tokens is None
        assert svc.can_read() and svc.public_pool() is Pool.APP_STORE
        assert await svc.api.read_pool() is Pool.APP_STORE
    finally:
        win._youtube = None
        await svc.stop()


async def test_bad_client_file_box_AVF_70(win, monkeypatch, tmp_path):
    """AVF-70: a picked JSON file that isn't a client_secrets.json: a box says so, and
    the saved client is unchanged; no sign-in starts."""
    from chattersyn.services.youtube.auth import CLIENT_SECRETS_KEY, YouTubeAuth

    secrets = _FakeSecrets()
    secrets.set(CLIENT_SECRETS_KEY, json.dumps(OWN))
    win._youtube = types.SimpleNamespace(auth=YouTubeAuth(None, secrets), tokens=None)
    picked = tmp_path / "other.json"
    picked.write_text(json.dumps({"type": "service_account"}), encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        lambda *a, **k: (str(picked), "JSON files (*.json)"))
    warned, opened = [], []
    monkeypatch.setattr(win, "_warn", lambda title, text: warned.append(text))
    monkeypatch.setattr(main_window.QDesktopServices, "openUrl", lambda url: opened.append(url))
    try:
        win._use_own_youtube_client()
        for _ in range(5):
            await asyncio.sleep(0)
        assert warned == ["This file isn't a Google client_secrets.json file."]
        assert json.loads(secrets.get(CLIENT_SECRETS_KEY)) == OWN
        assert opened == []
    finally:
        win._youtube = None
