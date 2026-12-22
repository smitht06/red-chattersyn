"""Startup and shutdown: the QApplication, the qasync event loop, one running copy per
user, the terms window, the main window and a quit that always finishes."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import os
import platform
import shutil
import sys
import threading
from collections.abc import Callable
from pathlib import Path

import qasync
from PySide6.QtCore import (
    QCoreApplication,
    QFileSystemWatcher,
    QLockFile,
    QObject,
    QStandardPaths,
    Qt,
    Signal,
    qVersion,
)
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from . import version
from .config import Settings, cache_dir, config_dir, diagnostics_dir
from .core import async_tools as background_jobs
from .core.applog import ErrorReporter, setup_logging
from .core.image_cache import DiskCache, image_cache
from .ui import notices, theme
from .ui.main_window import MainWindow

log = logging.getLogger("chattersyn")

# The config folder of the old organization name; its files are copied over once.
# Keyring entries keep the service name "red-chattersyn".
_LEGACY_ORG = "ChatterSync"

# Rendered from packaging/icon.svg by scripts/replace_logo.py (/replace-logo).
ICON_PATH = Path(__file__).resolve().parent / "assets" / "icon.png"

# Quitting: the shutdown (closing chat connections, draining the chat log) gets this
# long after the last window closes; still running then, the process ends anyway.
QUIT_DEADLINE_S = 15.0


def _desktop_file_name() -> str:
    """Wayland shells match windows to their .desktop file by app id. The
    Flatpak sets FLATPAK_ID to its app ID; the .deb installs chattersyn.desktop."""
    return os.environ.get("FLATPAK_ID") or "chattersyn"


def _apply_window_icon(app: QApplication) -> None:
    # A frozen macOS .app already shows its bundle icon (icon.icns, every size
    # up to 1024 px) in the Dock, and setting one here would replace it.
    if sys.platform == "darwin" and getattr(sys, "frozen", False):
        return
    app.setWindowIcon(QIcon(str(ICON_PATH)))


def _migrate_legacy_config(old_dir: Path, new_dir: Path) -> None:
    if not old_dir.is_dir() or new_dir.exists():
        return
    new_dir.mkdir(parents=True, exist_ok=True)
    for name in ("settings.json", "secrets.json"):
        src = old_dir / name
        if src.is_file():
            shutil.copy2(src, new_dir / name)
            log.info("migrated %s from %s", name, old_dir)


# The open crash box. It has no parent window, so this keeps it alive until closed.
_crash_boxes: set[QMessageBox] = set()


def _event_loop_running() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


def _show_crash_box(text: str) -> None:
    """The session's first unhandled error. While the event loop runs, the box opens
    without its own event loop: one inside a task would wedge every other task, so
    chat would stop and quitting would hang."""
    if not _event_loop_running():
        QMessageBox.critical(None, "ChatterSyn", text)
        return
    box = QMessageBox(QMessageBox.Icon.Critical, "ChatterSyn", text,
                      QMessageBox.StandardButton.Ok)
    box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    _crash_boxes.add(box)
    box.finished.connect(lambda _result: _crash_boxes.discard(box))
    box.show()


def _install_excepthook() -> ErrorReporter:
    """Unhandled errors: one dialog per session, everything in crash.log (redacted)."""
    def dialog(text: str) -> None:
        with contextlib.suppress(Exception):  # pragma: no cover - dialog unavailable
            _show_crash_box(text)

    reporter = ErrorReporter(config_dir() / "crash.log", show_dialog=dialog)
    sys.excepthook = reporter.report
    return reporter


def _loop_exception_handler(loop: asyncio.AbstractEventLoop, context: dict) -> None:
    exc = context.get("exception")
    message = context.get("message", "asyncio task error")
    # The traceback goes into the diagnostic log; a bare repr says little.
    log.error("Event loop error: %s", message,
              exc_info=exc if isinstance(exc, BaseException) else None)


def _prune_disk_cache(disk: DiskCache) -> None:
    try:
        disk.prune()
    except OSError as exc:
        logging.getLogger(__name__).debug("image disk cache prune failed: %s", exc)


class _QuitWatchdog:
    """The quit deadline, on its own thread so it fires even when the event loop is
    stuck: `deadline_s` after quitting began it runs `before_exit` (the chat logs'
    tail), flushes the diagnostic log and ends the process with status 0."""

    def __init__(self, deadline_s: float, before_exit: Callable[[], None]) -> None:
        self._deadline_s = deadline_s
        self._before_exit = before_exit
        self._timer = threading.Timer(deadline_s, self._fire)
        self._timer.daemon = True  # never what keeps the process alive

    def start(self) -> None:
        self._timer.start()

    def cancel(self) -> None:
        self._timer.cancel()

    def _fire(self) -> None:
        log.warning("Shutdown still running after %g s; exiting now", self._deadline_s)
        try:
            self._before_exit()
        except Exception:
            log.exception("Writing the chat logs at the quit deadline failed")
        logging.shutdown()
        os._exit(0)


async def _quit(window: MainWindow) -> _QuitWatchdog:
    """Shut down with the quit deadline running. Returns the watchdog still armed:
    asyncio.run still joins the executor after this, and run() cancels it then."""
    watchdog = _QuitWatchdog(QUIT_DEADLINE_S, window.flush_logs_now)
    watchdog.start()
    try:
        await _shut_down(window)
    except BaseException:
        watchdog.cancel()  # an error: the crash handling takes over
        raise
    return watchdog


async def _shut_down(window: MainWindow) -> None:
    """Stop network services while the loop still runs (they need it), then cancel
    whatever is left."""
    await window.shutdown()
    await background_jobs.cancel_all()  # background jobs still waiting (revokes, checks …)

    tasks = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def _main(app: QApplication, settings: Settings, demo: bool,
                guard: SingleInstance | None = None,
                reporter: ErrorReporter | None = None) -> _QuitWatchdog | None:
    loop = asyncio.get_running_loop()
    loop.set_exception_handler(_loop_exception_handler)
    image_cache.setParent(app)  # keep it owned by the application
    # Downloaded emote/badge/avatar bytes persist between runs; trim the
    # cache off the GUI thread once per start.
    image_cache.disk = DiskCache(cache_dir() / "images")
    loop.run_in_executor(None, _prune_disk_cache, image_cache.disk)

    # Qt's default would stop the event loop when the last window closes, before the
    # async shutdown can run. Instead wait for lastWindowClosed, stop the services
    # while the loop runs, then return: the finished future stops the loop.
    app.setQuitOnLastWindowClosed(False)

    # The App Store build asks for the terms first (App Review 1.2); Quit ends here.
    if notices.needs_agreement(settings) and not await notices.ask_terms(settings):
        log.info("terms not agreed: quitting without the main window")
        return None

    window = MainWindow(settings, demo=demo)
    window.show()
    if guard is not None:  # a second launch brings this window forward
        guard.activation_requested.connect(lambda: raise_window(window))
    if reporter is not None:  # errors after the first: a status-bar note
        reporter.status_callback = lambda text: window.statusBar().showMessage(text)

    quit_event = asyncio.Event()
    app.lastWindowClosed.connect(quit_event.set)
    await quit_event.wait()
    return await _quit(window)


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="chattersyn", description="ChatterSyn dual chat client")
    parser.add_argument("--demo", action="store_true",
                        help="start with the built-in fake feed (no credentials needed)")
    args = parser.parse_args(argv)

    QCoreApplication.setOrganizationName("ChatterSyn")
    QCoreApplication.setApplicationName("chattersyn")

    app = QApplication.instance() or QApplication(sys.argv[:1] if argv else sys.argv)
    QApplication.setDesktopFileName(_desktop_file_name())
    # Old-name settings move over while the new folder doesn't exist yet: before the
    # lock below, which creates it.
    new_dir = Path(QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.AppConfigLocation))
    QCoreApplication.setOrganizationName(_LEGACY_ORG)  # resolve the old dir…
    _migrate_legacy_config(
        Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppConfigLocation)),
        new_dir,
    )
    QCoreApplication.setOrganizationName("ChatterSyn")  # …then switch back
    # One running copy: before logging, settings or the window touch anything.
    guard = SingleInstance(config_dir() / "chattersyn.lock")
    if not guard.acquire():
        guard.notify_running()
        return 0
    # After QApplication: the log directory comes from QStandardPaths.
    log_file = setup_logging(diagnostics_dir())
    log.info("ChatterSyn %s on %s (Python %s, Qt %s); diagnostic log: %s", version(),
             platform.platform(), platform.python_version(), qVersion(), log_file)
    _apply_window_icon(app)
    settings = Settings.load(config_dir())
    theme.apply(app, settings.get("theme", "dark"), settings.get("ui_scale", 1.0))
    reporter = _install_excepthook()

    watchdog: _QuitWatchdog | None = None
    try:
        watchdog = asyncio.run(
            _main(app, settings, demo=args.demo, guard=guard, reporter=reporter),
            loop_factory=qasync.QEventLoop)
    finally:
        if watchdog is not None:
            watchdog.cancel()  # asyncio.run has joined the executor: the quit is done
        guard.release()
    return 0


# Its own name, so the diagnostic log tells these lines apart from startup.
instance_log = logging.getLogger("chattersyn.core.single_instance")


def raise_window(window: QWidget) -> None:
    """Bring `window` to the front, restoring it when minimized."""
    if window.windowState() & Qt.WindowState.WindowMinimized:
        window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized)
        window.showNormal()
    window.show()
    window.raise_()
    window.activateWindow()


class SingleInstance(QObject):
    """One running copy per user: a lock file, plus a request file that a second launch
    writes so this copy raises its window (a file watcher: QtNetwork fails to load in
    some environments)."""

    activation_requested = Signal()

    def __init__(self, lock_path: Path, parent: QObject | None = None):
        super().__init__(parent)
        self._lock_path = Path(lock_path)
        self._request = self._lock_path.with_suffix(".raise")
        self._lock = QLockFile(str(self._lock_path))
        self._lock.setStaleLockTime(0)
        self._watcher: QFileSystemWatcher | None = None
        self._unlocked = False  # True when running without a usable lock

    def acquire(self) -> bool:
        """True when this is the only running copy (the lock is ours)."""
        try:
            self._lock_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            instance_log.warning("single-instance lock folder unavailable: %s", exc)
            return True  # never stop the app over the lock itself
        if not self._lock.tryLock(0):
            if self._lock.error() != QLockFile.LockError.LockFailedError:
                # Can't write the lock (permissions, full disk): that is not
                # "another copy runs" — start without it rather than silently quit.
                instance_log.warning("single-instance lock unavailable (%s); starting without it",
                            self._lock.error())
                self._unlocked = True
                return True
            # Held, or left by a crash whose PID looks alive: every Flatpak
            # sandbox runs the app as the same PID, so Qt's PID check can't tell.
            # removeStaleLockFile refuses a lock a live process still holds.
            if not (self._lock.removeStaleLockFile() and self._lock.tryLock(0)):
                return False
        with contextlib.suppress(OSError):
            self._request.unlink()  # a request nobody answered before
        self._watcher = QFileSystemWatcher([str(self._lock_path.parent)], self)
        self._watcher.directoryChanged.connect(self._check_request)
        return True

    def notify_running(self) -> bool:
        """Ask the running copy to come to the front. True when the request was written."""
        if sys.platform == "win32":
            # Windows lets only the process the user just launched take the
            # foreground; hand that right to the running copy (ASFW_ANY).
            with contextlib.suppress(Exception):
                import ctypes

                ctypes.windll.user32.AllowSetForegroundWindow(-1)
        try:
            self._request.write_text("raise", encoding="utf-8")
        except OSError as exc:
            instance_log.warning("could not reach the running copy: %s", exc)
            return False
        return True

    def release(self) -> None:
        if self._watcher is not None:
            self._watcher.deleteLater()
            self._watcher = None
        if not self._unlocked:
            self._lock.unlock()

    def _check_request(self, _path: str = "") -> None:
        if not self._request.exists():
            return  # another file in the folder changed (settings, logs …)
        with contextlib.suppress(OSError):
            self._request.unlink()
        self.activation_requested.emit()
