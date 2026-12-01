"""Application bootstrap: QApplication + qasync event loop, clean shutdown."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import os
import platform
import shutil
import sys
from pathlib import Path

import qasync
from PySide6.QtCore import QCoreApplication, QStandardPaths, qVersion
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from . import version
from .config.paths import cache_dir, config_dir, diagnostics_dir
from .config.settings import Settings
from .core import tasks as background_jobs
from .core.applog import setup_logging
from .core.disk_cache import DiskCache
from .core.errors import ErrorReporter
from .core.image_cache import image_cache
from .core.single_instance import SingleInstance, raise_window
from .ui import theme
from .ui.main_window import MainWindow

log = logging.getLogger("chattersyn")

# v0.1.x used org "ChatterSync"; the rename moves the config dir, so carry
# the user's files over once. Keyring entries are unaffected (service name
# "red-chattersyn" did not change).
_LEGACY_ORG = "ChatterSync"

# Rendered from packaging/icon.svg by scripts/replace_logo.py (/replace-logo).
ICON_PATH = Path(__file__).resolve().parent / "assets" / "icon.png"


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


def _install_excepthook() -> ErrorReporter:
    """Unhandled errors: one dialog per session, everything in crash.log (redacted)."""
    def dialog(text: str) -> None:
        with contextlib.suppress(Exception):  # pragma: no cover - dialog unavailable
            QMessageBox.critical(None, "ChatterSyn", text)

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


async def _main(app: QApplication, settings: Settings, demo: bool,
                guard: SingleInstance | None = None,
                reporter: ErrorReporter | None = None) -> None:
    loop = asyncio.get_running_loop()
    loop.set_exception_handler(_loop_exception_handler)
    image_cache.setParent(app)  # keep it owned by the application
    # Downloaded emote/badge/avatar bytes persist between runs; trim the
    # cache off the GUI thread once per start.
    image_cache.disk = DiskCache(cache_dir() / "images")
    loop.run_in_executor(None, _prune_disk_cache, image_cache.disk)

    window = MainWindow(settings, demo=demo)
    window.show()
    if guard is not None:  # a second launch brings this window forward
        guard.activation_requested.connect(lambda: raise_window(window))
    if reporter is not None:  # errors after the first: a status-bar note
        reporter.status_callback = lambda text: window.statusBar().showMessage(text)

    # The default quitOnLastWindowClosed stops the Qt event loop the moment
    # the last window closes, before the async shutdown below can run — qasync's
    # run_until_complete then aborts with "Event loop stopped before Future
    # completed". Take over quitting instead: wait on lastWindowClosed (which
    # fires WITHOUT stopping the loop), stop the services while it still runs,
    # then return — the future's completion callback stops the loop for real.
    app.setQuitOnLastWindowClosed(False)
    quit_event = asyncio.Event()
    app.lastWindowClosed.connect(quit_event.set)
    await quit_event.wait()

    # Stop network services before the loop closes (they need a running loop).
    await window.shutdown()
    await background_jobs.cancel_all()  # background jobs still waiting (revokes, checks …)

    tasks = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="chattersyn", description="ChatterSyn dual chat client")
    parser.add_argument("--demo", action="store_true",
                        help="start with the built-in fake feed (no credentials needed)")
    args = parser.parse_args(argv)

    QCoreApplication.setOrganizationName("ChatterSyn")
    QCoreApplication.setApplicationName("chattersyn")

    app = QApplication.instance() or QApplication(sys.argv[:1] if argv else sys.argv)
    QApplication.setDesktopFileName(_desktop_file_name())
    # v0.1.x settings move over while the new config folder doesn't exist yet:
    # before the lock below, which creates that folder. Copying is idempotent.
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

    try:
        asyncio.run(_main(app, settings, demo=args.demo, guard=guard, reporter=reporter),
                    loop_factory=qasync.QEventLoop)
    finally:
        guard.release()
    return 0
