"""Quitting through File → Quit, ⌘Q / Ctrl+Q or the Dock (app-lifecycle): MAS-74."""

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
from PySide6.QtWidgets import QDialog, QMessageBox

from chattersyn import app as chattersyn_app
from chattersyn.config.settings import Settings
from chattersyn.core.bus import bridge
from chattersyn.models.message import Author, Message, Platform
from chattersyn.services.logger import ChatLogger
from chattersyn.services.twitch import auth as twitch_auth
from chattersyn.services.twitch.auth import TwitchAuth, TwitchAuthError
from chattersyn.services.twitch.service import TwitchService
from chattersyn.services.youtube.auth import YouTubeAuthError
from chattersyn.ui.main_window import MainWindow


@pytest.fixture
async def win(qapp, tmp_path):
    w = MainWindow(Settings({}), demo=True,
                   qsettings=QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    for feed in list(w._feeds):  # silence the demo feed generator
        feed.stop()
    w._feeds.clear()
    yield w
    w.close()


def _open_boxes(window: MainWindow) -> list[QMessageBox]:
    return [box for box in window.findChildren(QMessageBox) if box.isVisible()]


async def test_quit_request_waits_for_the_shutdown(qapp, tmp_path):
    """MAS-74: every quit request reaches the application as QEvent.Quit. Qt's own
    handling closes every window and then stops the event loop at once, before
    app._main's async shutdown has run ("Event loop stopped before Future
    completed", then the "ran into a problem" box). The windows close, and the loop
    runs on until the app stops it. Async like every MainWindow test: the window
    starts asyncio tasks, which need the test's running loop."""
    window = MainWindow(Settings({"tabs": [{"twitch_channel": "chan"}]}), demo=True,
                        qsettings=QSettings(str(tmp_path / "qt.ini"),
                                            QSettings.Format.IniFormat))
    for feed in list(window._feeds):  # silence the demo feed generator
        feed.stop()
    window._feeds.clear()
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
    """MAS-74 (live check 6.1): QMessageBox.warning runs a nested event loop. Inside
    the sign-in coroutine, that loop resumed other asyncio tasks while this one was
    still running; asyncio refused them ("Cannot enter into task"), they never ran
    again, and quitting later waited for them forever (force quit). The error box
    opens without a nested loop, and the sign-in coroutine ends at once."""
    win._twitch = _Twitch(fail_at, exc)
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: True)
    modal = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: modal.append(args[-1]))
    await win._run_twitch_auth()
    assert modal == []
    assert [box.text() for box in _open_boxes(win)] == [text]


async def test_youtube_sign_in_error_box_does_not_block(win, monkeypatch):
    """MAS-74 (live check 6.1): the YouTube sign-in's error box, as above. It was
    the one the developer saw before ⌘Q hung: the picked client_secrets.json could
    not be read."""
    class _Auth:
        async def begin_flow(self):
            raise YouTubeAuthError("no Google client configured")

    win._youtube = types.SimpleNamespace(auth=_Auth(), tokens=None)
    modal = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: modal.append(args[-1]))
    await win._run_youtube_auth(None)
    assert modal == []
    assert [box.text() for box in _open_boxes(win)] == [
        "Could not start Google sign-in:\nno Google client configured"]


async def test_error_box_opens_over_an_open_modal_dialog(win):
    """MAS-74 (live check 6.1): with Settings open (an application-modal dialog that
    belongs to the main window), an error box owned by the main window opened
    behind Settings and still blocked it: Settings stopped responding and nothing
    would close. The box belongs to the modal dialog in front instead."""
    dialog = QDialog(win)
    dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
    dialog.show()
    win._settings_dialog = dialog  # what _open_settings records while Settings is open
    try:
        win._warn("YouTube", "Could not start Google sign-in:\nflow already in progress")
        assert [box.text() for box in dialog.findChildren(QMessageBox) if box.isVisible()] == [
            "Could not start Google sign-in:\nflow already in progress"]
    finally:
        win._settings_dialog = None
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
    """MAS-74, PRF-39 (final review I1): a slot that raises while a task emits its
    signal (a chat service handing a message to the window) reaches sys.excepthook
    inside that task. The crash box's own event loop (QMessageBox.critical) resumed
    other tasks there; asyncio refused them ("Cannot enter into task"), they never ran
    again, chat stopped and quitting hung. The box opens without an event loop of its
    own, and stays open after the task has ended."""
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
    """PRF-39: an error that escapes once the event loop has ended (or before it
    starts) has no loop left to show a box in. The box runs its own until it is
    read; otherwise the process would end before it appeared."""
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
    """MAS-74: at the quit deadline the watchdog writes the chat logs' tail, then the
    diagnostics log, then ends the process at once with status 0 (the user asked to
    quit). On its own thread: it fires even while the event loop is stuck."""
    calls, exited = _patch_exit(monkeypatch)
    watchdog = chattersyn_app._QuitWatchdog(0.05, lambda: calls.append("chat"))
    watchdog.start()
    assert await asyncio.to_thread(exited.wait, 5)
    assert calls == ["chat", "log", 0]


async def test_finished_quit_leaves_a_watchdog_to_cancel(win, monkeypatch):
    """MAS-74: a shutdown that finishes in time returns its watchdog still armed (the
    executor join after the loop is still to come); cancelling it means no exit."""
    calls, exited = _patch_exit(monkeypatch)
    monkeypatch.setattr(chattersyn_app, "QUIT_DEADLINE_S", 0.05)
    watchdog = await chattersyn_app._quit(win)
    watchdog.cancel()
    assert not await asyncio.to_thread(exited.wait, 0.3)
    assert calls == []


async def test_hung_step_exits_with_log_tail_AVF_91(win, monkeypatch, tmp_path):
    """AVF-91: one shutdown step never finishes after the user quits. ChatterSyn exits
    at the deadline (15 s; 0.5 s here), and the chat log has the last message received
    before quitting: it was still in the logger's buffer when the process ended."""
    calls, exited = _patch_exit(monkeypatch)
    monkeypatch.setattr(chattersyn_app, "QUIT_DEADLINE_S", 0.5)
    logger = ChatLogger(Settings({"logging": {"path": str(tmp_path)}}))
    logger._today = lambda: "2026-12-21"
    logger.start()
    never = asyncio.Event()

    async def hung_stop():
        await never.wait()

    win._logger = logger
    win._twitch = types.SimpleNamespace(stop=hung_stop)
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
        win._twitch = win._logger = None
        if logger._writer_task is not None:
            logger._writer_task.cancel()
        logger._close_files()


async def test_failing_step_runs_the_rest_AVF_92(win, monkeypatch):
    """AVF-92: one shutdown step fails with an error. The other steps still run, no
    error dialog shows, and the shutdown finishes."""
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
    win._youtube = types.SimpleNamespace(stop=youtube_stop)
    win._twitch = types.SimpleNamespace(stop=twitch_stop)
    win._logger = _Logger()
    try:
        await chattersyn_app._shut_down(win)
        assert ran == ["twitch", "logger"]
        assert crash == []
        assert _open_boxes(win) == []
    finally:
        win._youtube = win._twitch = win._logger = None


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
    """AVF-90: the user quits while a Twitch sign-in renewal waits for Twitch's
    answer, which comes 2 seconds later. Twitch accepts each renewal only once, so
    the new sign-in is saved before ChatterSyn exits and the next start is still
    signed in. Quitting stopped the Twitch service, whose client closed under the
    waiting request: the answer was lost and the spent sign-in stayed saved."""
    server = _SlowTwitch(delay=2.0)
    base = await server.start()
    monkeypatch.setattr(twitch_auth, "VALIDATE_URL", f"{base}/validate")
    monkeypatch.setattr(twitch_auth, "TOKEN_URL", f"{base}/token")
    store = _Store({twitch_auth.TOKEN_KEY: json.dumps({
        "access_token": "acc-1", "refresh_token": "ref-1", "user_id": "1",
        "login": "me", "scopes": ["chat:read"], "expires_at": 0.0})})
    service = TwitchService(Settings({}), store)
    win._twitch = service
    try:
        check = asyncio.ensure_future(service.auth.ensure_valid())  # finds it expired
        await asyncio.wait_for(server.renewal_asked.wait(), 5)
        await chattersyn_app._shut_down(win)
        saved = TwitchAuth("cid", store).load_tokens()  # what the next start finds
        assert (saved.access_token, saved.refresh_token) == ("acc-2", "ref-2")
        assert check.done()  # quitting stopped the check that started the renewal
    finally:
        win._twitch = None
        await server.stop()
