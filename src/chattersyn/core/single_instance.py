"""One running copy per user (app-lifecycle capability).

A QLockFile in the config folder says a copy runs. A second launch can't take the
lock, so it writes a small request file next to it and quits; the running copy
watches the folder (QFileSystemWatcher) and brings its window forward. Only
QtCore is used: QtNetwork's local sockets would add a system Kerberos library to
every Linux install.

The lock's stale time is 0, so a long-running copy is never treated as stale by
age; a copy that crashed or was killed is still detected by Qt (the PID in the
lock file no longer runs) and its lock is taken over.
"""

from __future__ import annotations

import contextlib
import logging
import sys
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QLockFile, QObject, Qt, Signal
from PySide6.QtWidgets import QWidget

log = logging.getLogger(__name__)


def raise_window(window: QWidget) -> None:
    """Bring `window` to the front, restoring it when minimized."""
    if window.windowState() & Qt.WindowState.WindowMinimized:
        window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized)
        window.showNormal()
    window.show()
    window.raise_()
    window.activateWindow()


class SingleInstance(QObject):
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
            log.warning("single-instance lock folder unavailable: %s", exc)
            return True  # never stop the app over the lock itself
        if not self._lock.tryLock(0):
            if self._lock.error() != QLockFile.LockError.LockFailedError:
                # Can't write the lock (permissions, full disk): that is not
                # "another copy runs" — start without it rather than silently quit.
                log.warning("single-instance lock unavailable (%s); starting without it",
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
            log.warning("could not reach the running copy: %s", exc)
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
