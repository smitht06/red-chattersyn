"""Unhandled errors (app-lifecycle) with redacted crash details (local-data).

sys.excepthook reports here. Only the session's first error opens a dialog: an
error in a paint or timer slot repeats, and every modal dialog runs its own event
loop that repaints — so one dialog per error used to stack dialogs endlessly.
Later errors go to crash.log and the diagnostic log, with one status-bar note.
"""

from __future__ import annotations

import logging
import traceback
from collections.abc import Callable
from pathlib import Path

from .applog import redact

log = logging.getLogger("chattersyn")

MORE_ERRORS = "More errors — see the diagnostic log"


class ErrorReporter:
    def __init__(self, crash_path: Path, show_dialog: Callable[[str], None]):
        self._crash_path = Path(crash_path)
        self._show_dialog = show_dialog
        self._dialog_shown = False
        self._dialog_open = False
        self.status_callback: Callable[[str], None] | None = None

    def report(self, exc_type, exc, tb) -> None:
        text = redact("".join(traceback.format_exception(exc_type, exc, tb)))
        log.error("Unhandled exception:\n%s", text)
        try:
            self._crash_path.parent.mkdir(parents=True, exist_ok=True)
            with self._crash_path.open("a", encoding="utf-8") as handle:
                handle.write(text + "\n")
        except OSError:
            pass
        if self._dialog_shown or self._dialog_open:
            if self.status_callback is not None:
                try:
                    self.status_callback(MORE_ERRORS)
                except Exception:  # the window may be closing
                    log.debug("error status note failed", exc_info=True)
            return
        self._dialog_shown = True
        self._dialog_open = True
        try:
            self._show_dialog(
                f"ChatterSyn ran into a problem and kept going:\n{redact(str(exc))}\n\n"
                "Details were saved to crash.log.")
        except Exception:  # pragma: no cover - dialog unavailable
            log.debug("error dialog failed", exc_info=True)
        finally:
            self._dialog_open = False
