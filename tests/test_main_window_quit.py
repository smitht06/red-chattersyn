"""Quitting through File → Quit, ⌘Q / Ctrl+Q or the Dock (app-lifecycle): MAS-74."""

import asyncio
import gc
import sys
import types

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QMessageBox

from chattersyn import app as chattersyn_app
from chattersyn.config.settings import Settings
from chattersyn.services.twitch.auth import TwitchAuthError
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
    try:
        win._warn("YouTube", "Could not start Google sign-in:\nflow already in progress")
        assert [box.text() for box in dialog.findChildren(QMessageBox) if box.isVisible()] == [
            "Could not start Google sign-in:\nflow already in progress"]
    finally:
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


async def test_stuck_shutdown_ends_the_process(monkeypatch):
    """MAS-74: a shutdown that is still running at the quit deadline (a task that
    never wakes again) ends the process, so quitting always finishes instead of
    leaving a ChatterSyn with no windows that only Force Quit can end."""
    exits = []
    monkeypatch.setattr(chattersyn_app, "QUIT_DEADLINE_S", 0.05)
    monkeypatch.setattr(chattersyn_app, "_exit_now", lambda: exits.append(True))
    never = asyncio.Event()
    shutdown = asyncio.ensure_future(chattersyn_app._shutdown_with_deadline(never.wait()))
    await asyncio.sleep(0.3)
    try:
        assert exits == [True]
    finally:
        shutdown.cancel()
        await asyncio.gather(shutdown, return_exceptions=True)


async def test_finished_shutdown_disarms_the_deadline(monkeypatch):
    """MAS-74: a shutdown that finishes in time never triggers the forced exit."""
    exits = []
    monkeypatch.setattr(chattersyn_app, "QUIT_DEADLINE_S", 0.05)
    monkeypatch.setattr(chattersyn_app, "_exit_now", lambda: exits.append(True))
    await chattersyn_app._shutdown_with_deadline(asyncio.sleep(0))
    await asyncio.sleep(0.2)
    assert exits == []


def test_forced_exit_flushes_the_log_first(monkeypatch):
    """MAS-74: the forced exit writes the diagnostics log out, then ends the
    process at once with status 0 (the user asked to quit)."""
    calls = []
    monkeypatch.setattr(chattersyn_app.logging, "shutdown", lambda: calls.append("flush"))
    monkeypatch.setattr(chattersyn_app.os, "_exit", lambda code: calls.append(code))
    chattersyn_app._exit_now()
    assert calls == ["flush", 0]
