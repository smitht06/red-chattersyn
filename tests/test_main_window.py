"""ui.main_window: quitting, timers, tab visibility and the App Store window."""

import asyncio
import datetime as dt
import gc
import json
import sys
import threading
import types

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox, QPushButton

from chattersyn import app as chattersyn_app
from chattersyn.config import Settings
from chattersyn.core.async_tools import bridge
from chattersyn.models import Author, Message, Platform
from chattersyn.services.logger import ChatLogger
from chattersyn.services.twitch import auth as twitch_auth
from chattersyn.services.twitch.auth import TwitchAuth, TwitchAuthError
from chattersyn.services.twitch.mapper import ClearChat
from chattersyn.services.twitch.service import TwitchService
from chattersyn.services.youtube.auth import CLIENT_SECRETS_KEY, YouTubeAuth, YouTubeAuthError
from chattersyn.services.youtube.service import YouTubeService
from chattersyn.ui import main_window as mw
from chattersyn.ui.main_window import MainWindow

# -- Quitting through File → Quit, ⌘Q / Ctrl+Q or the Dock (app-lifecycle): MAS-74. ------


@pytest.fixture
async def win(make_window):
    """The first-run demo window: one Stream tab."""
    return make_window()


def _open_boxes(window: MainWindow) -> list[QMessageBox]:
    return [box for box in window.findChildren(QMessageBox) if box.isVisible()]


async def test_quit_request_waits_for_the_shutdown(qapp, tmp_path):
    """MAS-74: a quit closes the windows but keeps the loop running until the app stops it."""
    window = MainWindow(Settings({"tabs": [{"twitch_channel": "chan"}]}), demo=True,
                        qsettings=QSettings(str(tmp_path / "qt.ini"),
                                            QSettings.Format.IniFormat))
    for feed in list(window.feeds):  # silence the demo feed generator
        feed.stop()
    window.feeds.clear()
    closed = []

    def on_last_window_closed():
        closed.append(True)

    quit_on_close = qapp.quitOnLastWindowClosed()
    qapp.setQuitOnLastWindowClosed(False)  # as app._main does
    qapp.lastWindowClosed.connect(on_last_window_closed)
    try:
        window.show()
        QTimer.singleShot(0, lambda: QCoreApplication.sendEvent(qapp, QEvent(QEvent.Type.Quit)))
        QTimer.singleShot(500, lambda: qapp.exit(42))
        assert qapp.exec() == 42  # the app's own stop ended the loop, not the Quit
        assert closed == [True]
        assert not window.isVisible()
    finally:
        qapp.lastWindowClosed.disconnect(on_last_window_closed)
        qapp.setQuitOnLastWindowClosed(quit_on_close)
        window.close()


class _Twitch:
    """A Twitch service whose sign-in step ``fail_at`` raises ``exc``."""

    def __init__(self, fail_at: str, exc: Exception):
        self.auth = self
        self._fail_at, self._exc = fail_at, exc

    def _step(self, name: str) -> None:
        if name == self._fail_at:
            raise self._exc

    async def begin_flow(self, scopes=None):
        self._step("begin_flow")
        return "https://id.twitch.tv/oauth2/authorize"

    async def wait_for_code(self):
        self._step("wait_for_code")
        return object()

    async def reconnect(self):
        self._step("reconnect")
        return True


@pytest.mark.parametrize(("fail_at", "exc", "text"), [
    ("begin_flow", TwitchAuthError("port 3000 is in use"), "port 3000 is in use"),
    ("wait_for_code", TwitchAuthError("state mismatch"),
     "Twitch sign-in failed: state mismatch"),
    ("wait_for_code", RuntimeError("connection reset"),
     "Twitch sign-in failed after the browser callback: connection reset"),
    ("reconnect", RuntimeError("no route to host"),
     "Twitch connection failed after sign-in: no route to host"),
])
async def test_twitch_sign_in_error_box_does_not_block(win, monkeypatch, fail_at, exc, text):
    """MAS-74: the Twitch sign-in error box opens without a nested loop; the coroutine ends."""
    win.twitch = _Twitch(fail_at, exc)
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: True)
    modal = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: modal.append(args[-1]))
    await win.accounts.run_twitch_auth()
    assert modal == []
    assert [box.text() for box in _open_boxes(win)] == [text]


async def test_youtube_sign_in_error_box_does_not_block(win, monkeypatch):
    """MAS-74: the YouTube sign-in error box opens without a nested loop either."""
    class _Auth:
        async def begin_flow(self):
            raise YouTubeAuthError("no Google client configured")

    win.youtube = types.SimpleNamespace(auth=_Auth(), tokens=None)
    modal = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: modal.append(args[-1]))
    await win.accounts.run_youtube_auth(None)
    assert modal == []
    assert [box.text() for box in _open_boxes(win)] == [
        "Could not start Google sign-in:\nno Google client configured"]


async def test_error_box_opens_over_an_open_modal_dialog(win):
    """MAS-74: with Settings open, an error box belongs to Settings, in front, not behind it."""
    dialog = QDialog(win)
    dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
    dialog.show()
    win.settings_dialog = dialog  # what open_settings records while Settings is open
    try:
        win.warn("YouTube", "Could not start Google sign-in:\nflow already in progress")
        assert [box.text() for box in dialog.findChildren(QMessageBox) if box.isVisible()] == [
            "Could not start Google sign-in:\nflow already in progress"]
    finally:
        win.settings_dialog = None
        dialog.close()


CRASH_TEXT = ("ChatterSyn ran into a problem and kept going:\nbad row: hello\n\n"
              "Details were saved to crash.log.")


def _install_crash_box(monkeypatch, tmp_path) -> list[str]:
    """The app's own excepthook, writing crash.log under tmp_path. Returns the texts
    shown through the blocking QMessageBox.critical."""
    blocking: list[str] = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *args: blocking.append(args[-1]))
    monkeypatch.setattr(chattersyn_app, "config_dir", lambda: tmp_path)
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)  # put back after the test
    chattersyn_app._install_excepthook()
    return blocking


async def test_slot_error_inside_a_task_opens_the_crash_box_without_blocking(
        qapp, monkeypatch, tmp_path):
    """MAS-74, PRF-39: a slot error in a task opens the crash box with no loop of its own."""
    blocking = _install_crash_box(monkeypatch, tmp_path)

    class _Bridge(QObject):
        message = Signal(str)

    def show_row(text: str) -> None:
        raise ValueError(f"bad row: {text}")

    bridge = _Bridge()
    bridge.message.connect(show_row)

    async def chat_service() -> None:
        bridge.message.emit("hello")

    await asyncio.ensure_future(chat_service())
    gc.collect()  # the box has no parent window to keep it
    boxes = [w for w in qapp.topLevelWidgets()
             if isinstance(w, QMessageBox) and w.parent() is None and w.isVisible()]
    try:
        assert blocking == []
        assert [box.text() for box in boxes] == [CRASH_TEXT]
    finally:
        for box in boxes:
            box.close()


def test_error_after_the_event_loop_keeps_the_crash_box_waiting(monkeypatch, tmp_path):
    """PRF-39: an error with no event loop left runs the box's own loop until it is read."""
    blocking = _install_crash_box(monkeypatch, tmp_path)
    try:
        raise ValueError("bad row: hello")
    except ValueError:
        sys.excepthook(*sys.exc_info())
    assert blocking == [CRASH_TEXT]


def _patch_exit(monkeypatch) -> tuple[list, threading.Event]:
    """os._exit and logging.shutdown recorded instead of run; the event is set once
    the process would have ended."""
    calls: list = []
    exited = threading.Event()

    def fake_exit(code):
        calls.append(code)
        exited.set()

    monkeypatch.setattr(chattersyn_app.logging, "shutdown", lambda: calls.append("log"))
    monkeypatch.setattr(chattersyn_app.os, "_exit", fake_exit)
    return calls, exited


async def test_watchdog_writes_logs_then_ends_the_process(monkeypatch):
    """MAS-74: at the deadline the watchdog writes both logs, then exits 0, from its own thread."""
    calls, exited = _patch_exit(monkeypatch)
    watchdog = chattersyn_app._QuitWatchdog(0.05, lambda: calls.append("chat"))
    watchdog.start()
    assert await asyncio.to_thread(exited.wait, 5)
    assert calls == ["chat", "log", 0]


async def test_finished_quit_leaves_a_watchdog_to_cancel(win, monkeypatch):
    """MAS-74: a shutdown in time returns its watchdog still armed; cancelling it means no exit."""
    calls, exited = _patch_exit(monkeypatch)
    monkeypatch.setattr(chattersyn_app, "QUIT_DEADLINE_S", 0.05)
    watchdog = await chattersyn_app._quit(win)
    watchdog.cancel()
    assert not await asyncio.to_thread(exited.wait, 0.3)
    assert calls == []


async def test_hung_step_exits_with_log_tail_AVF_91(win, monkeypatch, tmp_path):
    """AVF-91: a hung shutdown step: the app exits at the deadline with the chat log's last line."""
    calls, exited = _patch_exit(monkeypatch)
    monkeypatch.setattr(chattersyn_app, "QUIT_DEADLINE_S", 0.5)
    logger = ChatLogger(Settings({"logging": {"path": str(tmp_path)}}))
    logger._today = lambda: "2026-12-21"
    logger.start()
    never = asyncio.Event()

    async def hung_stop():
        await never.wait()

    win.logger = logger
    win.twitch = types.SimpleNamespace(stop=hung_stop)
    bridge.message.emit(Message(id="m9", platform=Platform.TWITCH, channel_id="chan",
                                ts=dt.datetime(2026, 12, 21, 9, 5, 7),
                                author=Author(name="bob"), plain="last words"))
    quitting = asyncio.ensure_future(chattersyn_app._quit(win))
    try:
        assert await asyncio.to_thread(exited.wait, 5)
        assert calls == ["log", 0]
        log_file = tmp_path / "twitch-chan" / "2026-12-21.log"
        assert "bob: last words" in log_file.read_text(encoding="utf-8")
    finally:
        quitting.cancel()
        await asyncio.gather(quitting, return_exceptions=True)
        win.twitch = win.logger = None
        if logger._writer_task is not None:
            logger._writer_task.cancel()
        logger._close_files()


async def test_failing_step_runs_the_rest_AVF_92(win, monkeypatch):
    """AVF-92: a failing shutdown step: the others still run, no dialog, the shutdown finishes."""
    ran = []

    async def youtube_stop():
        raise RuntimeError("YouTube stop failed")

    async def twitch_stop():
        ran.append("twitch")

    class _Logger:
        async def stop(self):
            ran.append("logger")

    crash = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc: crash.append(exc))
    monkeypatch.setattr(QMessageBox, "critical", lambda *args: crash.append(args))
    win.youtube = types.SimpleNamespace(stop=youtube_stop)
    win.twitch = types.SimpleNamespace(stop=twitch_stop)
    win.logger = _Logger()
    try:
        await chattersyn_app._shut_down(win)
        assert ran == ["twitch", "logger"]
        assert crash == []
        assert _open_boxes(win) == []
    finally:
        win.youtube = win.twitch = win.logger = None


class _SlowTwitch:
    """Twitch's sign-in server on 127.0.0.1: /validate refuses the saved token, and
    /token answers a renewal `delay` seconds after the request. A real socket, so the
    renewal meets httpx's own behaviour when its client closes mid-request."""

    def __init__(self, delay: float):
        self.delay = delay
        self.renewal_asked = asyncio.Event()
        self._server: asyncio.Server | None = None

    async def start(self) -> str:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        return f"http://127.0.0.1:{self._server.sockets[0].getsockname()[1]}"

    async def stop(self) -> None:
        self._server.close()

    async def _handle(self, reader, writer):
        head = (await reader.readuntil(b"\r\n\r\n")).decode()
        if " /validate" in head.split("\r\n", 1)[0]:
            status, body = "401 Unauthorized", {"status": 401, "message": "invalid"}
        else:
            self.renewal_asked.set()
            await asyncio.sleep(self.delay)
            status, body = "200 OK", {"access_token": "acc-2", "refresh_token": "ref-2",
                                      "expires_in": 14000, "scope": ["chat:read"]}
        data = json.dumps(body).encode()
        try:
            writer.write(f"HTTP/1.1 {status}\r\nContent-Type: application/json\r\n"
                         f"Content-Length: {len(data)}\r\nConnection: close\r\n\r\n"
                         .encode() + data)
            await writer.drain()
        except ConnectionError:
            pass  # the client went away
        writer.close()


class _Store(dict):
    def get(self, key):  # noqa: D102 - the SecretsStore surface TwitchAuth uses
        return dict.get(self, key)

    def set(self, key, value):
        self[key] = value

    def delete(self, key):
        self.pop(key, None)


async def test_quit_during_twitch_renewal_saves_it_AVF_90(win, monkeypatch):
    """AVF-90: quitting during a Twitch renewal saves the renewed sign-in before exiting."""
    server = _SlowTwitch(delay=2.0)
    base = await server.start()
    monkeypatch.setattr(twitch_auth, "VALIDATE_URL", f"{base}/validate")
    monkeypatch.setattr(twitch_auth, "TOKEN_URL", f"{base}/token")
    store = _Store({twitch_auth.TOKEN_KEY: json.dumps({
        "access_token": "acc-1", "refresh_token": "ref-1", "user_id": "1",
        "login": "me", "scopes": ["chat:read"], "expires_at": 0.0})})
    service = TwitchService(Settings({}), store)
    win.twitch = service
    try:
        check = asyncio.ensure_future(service.auth.ensure_valid())  # finds it expired
        await asyncio.wait_for(server.renewal_asked.wait(), 5)
        await chattersyn_app._shut_down(win)
        saved = TwitchAuth("cid", store).load_tokens()  # what the next start finds
        assert (saved.access_token, saved.refresh_token) == ("acc-2", "ref-2")
        assert check.done()  # quitting stopped the check that started the renewal
    finally:
        win.twitch = None
        await server.stop()


async def test_deleted_window_gets_no_bridge_signals(qapp, tmp_path, monkeypatch):
    """A deleted window's bridge slots are gone: later signals reach no deleted widget."""
    async def no_services(self):
        pass

    monkeypatch.setattr(MainWindow, "_start_services", no_services)
    window = MainWindow(
        Settings({"tabs": [{"twitch_channel": "chan"}], "logging": {"enabled": False}}),
        demo=False,
        qsettings=QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    if window.updates.task is not None:
        window.updates.task.cancel()  # no update request from a test
    await window.shutdown()
    window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda kind, exc, tb: errors.append(exc))
    bridge.message.emit(Message(
        id="m1", platform=Platform.TWITCH, channel_id="chan", ts=dt.datetime.now(),
        author=Author(name="bob", login="bob"), plain="hello"))
    bridge.event.emit(ClearChat("chan", "bob", 10))
    bridge.auth_state.emit("twitch", True, "")
    bridge.connection_state.emit({"platform": "twitch", "state": "unreachable"})
    assert errors == []


# -- Delayed actions end with their window (app-lifecycle): AVF-86, AVF-87. --------------
#
# A one-shot timer the main window arms must die with the window: the suite deletes
# every window after each test, and a timer that outlived its window used to fire
# into the next test ("Internal C++ object already deleted").


def _window(tmp_path) -> MainWindow:
    w = MainWindow(Settings({"tabs": [{"twitch_channel": "chan"}]}), demo=True,
                   qsettings=QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    for feed in list(w.feeds):  # silence the demo feed generator
        feed.stop()
    w.feeds.clear()
    return w


def _delete(window: MainWindow) -> None:
    window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def errors(monkeypatch):
    """Exceptions raised in Qt callbacks reach sys.excepthook."""
    seen: list = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc: seen.append(exc))
    return seen


async def test_timeout_expiry_after_window_gone_AVF_86(tmp_path, errors):
    """AVF-86: a timeout that ends after the main window went away runs nothing."""
    win = _window(tmp_path)
    tab = win.notebook.tabs[0]
    tab.add_message(Message.text(Platform.TWITCH, "chan", Author(name="Bob", login="bob"), "hi"))
    tab._flush()
    win.router.on_bridge_event(ClearChat(channel="chan", user="bob", duration=1))
    _delete(win)
    QTest.qWait(1300)  # past the 1-second timeout
    assert errors == []


async def test_keyring_warning_after_window_gone_AVF_87(tmp_path, errors, monkeypatch):
    """AVF-87: the keyring warning doesn't open once the main window went away."""
    shown: list = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: shown.append(args))
    win = _window(tmp_path)
    win._warn_secrets_fallback(tmp_path / "secrets.json")
    _delete(win)
    QTest.qWait(50)
    assert shown == []
    assert errors == []


# -- YQB-15/17/18: MainWindow reports which tab is on screen to the YouTube service. -----


class _FakeYouTube:
    def __init__(self):
        self.calls: list[tuple[str, bool]] = []
        self.watched: list[tuple[str, str]] = []

    def set_on_screen(self, watch_key, on_screen):
        self.calls.append((watch_key, on_screen))

    def watch(self, target, key):
        self.watched.append((target, key))

    def unwatch(self, key):
        pass

    def last(self) -> dict[str, bool]:
        return dict(self.calls)


@pytest.fixture
async def bare_win(make_window):
    """A demo window with no tabs and a YouTube stand-in."""
    w = make_window([])
    w.youtube = _FakeYouTube()
    return w


def _yt_tab(bare_win, channel, target):
    tab = bare_win.add_tab(channel, target)
    tab.youtube_target = target  # demo mode skips the watch that normally sets it
    return tab


def _two_tabs(bare_win):
    a = _yt_tab(bare_win, "chan_a", "@handlea")
    b = _yt_tab(bare_win, "chan_b", "@handleb")
    bare_win.notebook.setCurrentWidget(a)
    bare_win.youtube.calls.clear()
    return a, b


def test_selecting_tab_b_reports_a_off_and_b_on(bare_win):  # YQB-17
    a, b = _two_tabs(bare_win)
    bare_win.notebook.setCurrentWidget(b)
    assert bare_win.youtube.last() == {a.tab_key: False, b.tab_key: True}


def test_minimize_reports_every_tab_off(bare_win, monkeypatch):  # YQB-15
    a, b = _two_tabs(bare_win)
    monkeypatch.setattr(bare_win, "isMinimized", lambda: True)
    bare_win.changeEvent(QEvent(QEvent.Type.WindowStateChange))
    assert bare_win.youtube.last() == {a.tab_key: False, b.tab_key: False}


def test_restore_reports_selected_tab_on(bare_win, monkeypatch):  # YQB-18
    a, b = _two_tabs(bare_win)
    monkeypatch.setattr(bare_win, "isMinimized", lambda: True)
    bare_win.changeEvent(QEvent(QEvent.Type.WindowStateChange))
    monkeypatch.setattr(bare_win, "isMinimized", lambda: False)
    bare_win.changeEvent(QEvent(QEvent.Type.WindowStateChange))
    assert bare_win.youtube.last() == {a.tab_key: True, b.tab_key: False}


def test_new_background_tab_reported_off_after_watch(bare_win):
    a, _ = _two_tabs(bare_win)
    bare_win.notebook.setCurrentWidget(a)
    bare_win.youtube.calls.clear()
    c = _yt_tab(bare_win, "chan_c", "@handlec")
    bare_win.notebook.setCurrentWidget(a)
    assert bare_win.youtube.last()[c.tab_key] is False
    assert bare_win.youtube.last()[a.tab_key] is True


def test_rewatch_streamer_tab_reported_again(bare_win):
    a, b = _two_tabs(bare_win)
    bare_win.notebook.streamer_tabs.append(b)
    bare_win.youtube.calls.clear()
    bare_win.notebook.rewatch_streamer_tabs()
    assert bare_win.youtube.last()[b.tab_key] is False


def test_tabs_without_youtube_target_ignored(bare_win):
    t = bare_win.add_tab("plain", None)
    bare_win.youtube.calls.clear()
    bare_win.notebook.report_visibility()
    assert t.tab_key not in bare_win.youtube.last()


def test_no_youtube_service_does_nothing(bare_win):
    bare_win.youtube = None
    _yt_tab(bare_win, "chan_a", "@handlea")
    bare_win.notebook.report_visibility()  # must not raise


# -- Connect YouTube in the App Store build: the App Store YouTube box (AVF-29..31, ------
# AVF-74, AVF-75).


BOX_TEXT = (
    "The App Store version reads public YouTube chats without signing in. To send "
    "messages, moderate or edit your stream on YouTube, sign in with your own Google "
    "Cloud client.")
OWN_CLIENT = {"installed": {"client_id": "own.apps.googleusercontent.com",
                            "client_secret": "test-secret",
                            "token_uri": "https://oauth2.googleapis.com/token",
                            "redirect_uris": ["http://localhost"]}}


class _Secrets:
    def __init__(self, data=None):
        self.data = dict(data or {})

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value):
        self.data[key] = value

    def delete(self, key):
        self.data.pop(key, None)


@pytest.fixture
async def store_win(qapp, qsettings, monkeypatch, app_store):
    """A real (non-demo) App Store window whose services never run; a YouTube
    stand-in carries a real YouTubeAuth with no own client."""
    async def started(self):
        self._mark_services_started()

    monkeypatch.setattr(mw.MainWindow, "_start_services", started)
    w = MainWindow(Settings({}), demo=False,
                   qsettings=qsettings)
    for service in (w.youtube, w.twitch):
        if service is not None:
            await service.stop()
    if w.updates.task is not None:
        w.updates.task.cancel()
    w.twitch = None
    w.youtube = types.SimpleNamespace(auth=YouTubeAuth(None, _Secrets()))
    w._mark_services_started()
    w.opened_urls = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: w.opened_urls.append(url))
    w.sign_ins = []

    async def fake_run(path):
        w.sign_ins.append(path)

    monkeypatch.setattr(w.accounts, "run_youtube_auth", fake_run)
    yield w
    w.youtube = None
    w.close()


def _boxes(w):
    return [b for b in w.findChildren(QMessageBox) if b.isVisible()]


def _buttons(box):
    return {b.text(): b for b in box.findChildren(QPushButton)}


async def test_connect_youtube_opens_box_AVF_29(store_win):
    """AVF-29: Connect YouTube with no own client opens the box, no browser, no "later version"."""
    assert store_win.accounts.connect_youtube() is False
    await asyncio.sleep(0)
    [box] = _boxes(store_win)
    assert box.text() == BOX_TEXT
    assert "later" not in box.text().lower()
    assert set(_buttons(box)) == {"Use Own Google Client…", "Close"}
    assert store_win.opened_urls == [] and store_win.sign_ins == []
    _buttons(box)["Close"].click()
    assert _boxes(store_win) == []


async def test_file_menu_connect_youtube_opens_box_AVF_29(store_win):
    """AVF-29 through the File menu action itself."""
    [action] = [a for a in store_win.menuBar().actions()[0].menu().actions()
                if a.text() == "Connect YouTube Account…"]
    action.trigger()
    assert [b.text() for b in _boxes(store_win)] == [BOX_TEXT]


async def test_box_own_client_signs_in_AVF_30(store_win, monkeypatch, tmp_path):
    """AVF-30: "Use Own Google Client…" picks a client_secrets.json and starts its sign-in."""
    path = tmp_path / "client_secrets.json"
    path.write_text(json.dumps(OWN_CLIENT))
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        lambda *a, **k: (str(path), "JSON files (*.json)"))
    store_win.accounts.connect_youtube()
    [box] = _boxes(store_win)
    _buttons(box)["Use Own Google Client…"].click()
    await asyncio.sleep(0)
    assert store_win.sign_ins == [str(path)]
    assert _boxes(store_win) == []


async def test_saved_own_client_signs_in_AVF_31(store_win):
    """AVF-31: with an own client saved, Connect YouTube starts its sign-in, no box."""
    store_win.youtube.auth = YouTubeAuth(None, _Secrets({CLIENT_SECRETS_KEY: json.dumps(OWN_CLIENT)}))
    assert store_win.accounts.connect_youtube() is True
    await asyncio.sleep(0)
    assert store_win.sign_ins == [None]
    assert _boxes(store_win) == []


async def test_welcome_connect_youtube_box_AVF_74(store_win):
    """AVF-74 / MAS-65: the welcome panel's Connect YouTube opens the box, no browser."""
    buttons = {b.text(): b for b in store_win.notebook.tabs[0].welcome.findChildren(QPushButton)}
    buttons["Connect YouTube"].click()
    await asyncio.sleep(0)
    assert [b.text() for b in _boxes(store_win)] == [BOX_TEXT]
    assert store_win.opened_urls == [] and store_win.sign_ins == []


async def test_no_connect_google_status_AVF_75(app_store):
    """AVF-75: the App Store build with no account or key never asks to connect Google."""
    hints = []
    conn = bridge.auth_state.connect(lambda p, ok, detail: hints.append(detail))
    svc = YouTubeService(Settings({}), _Secrets())
    svc.auth.configured = lambda: False
    try:
        await svc.start()
        assert "Connect your Google account to see YouTube chat here." not in hints
    finally:
        bridge.auth_state.disconnect(conn)
        await svc.stop()
