"""The diagnostic log (a rotating file every build writes, credentials redacted) and
unhandled errors: the first opens a dialog, later ones go to crash.log and the log."""

from __future__ import annotations

import logging
import logging.handlers
import re
import sys
import traceback
from collections.abc import Callable
from pathlib import Path

LOG_NAME = "chattersyn.log"
FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
MAX_BYTES = 1_000_000
BACKUPS = 4

_REDACTIONS = (
    # Twitch chat tokens (IRC PASS) and Authorization header values.
    (re.compile(r"oauth:[A-Za-z0-9]+"), "oauth:<redacted>"),
    (re.compile(r"(?i)\b(bearer|oauth)(\s+)[A-Za-z0-9._~+/=-]{16,}"), r"\1\2<redacted>"),
    # Google API keys and access tokens.
    (re.compile(r"AIza[0-9A-Za-z_-]{35}"), "<redacted-api-key>"),
    (re.compile(r"ya29\.[0-9A-Za-z._-]+"), "ya29.<redacted>"),
    # Token fields in JSON, dict reprs and query strings.
    (re.compile(r"(?i)\b(access_token|refresh_token|id_token|client_secret|code_verifier)"
                r"(['\"]?\s*[:=]\s*['\"]?)[^'\"&\s,}]+"), r"\1\2<redacted>"),
    # OAuth redirect authorization codes (?code=...), not "status code: 404".
    (re.compile(r"([?&]code=)[^&\s'\"]+"), r"\1<redacted>"),
)


def redact(text: str) -> str:
    """Return text with tokens, keys and OAuth codes replaced by placeholders."""
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


class RedactingFormatter(logging.Formatter):
    """Formats log records, then redacts credentials from the line."""

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def setup_logging(directory: Path, level: int = logging.INFO) -> Path | None:
    """Send the root logger to stderr (when there is one) and to a rotating
    file in ``directory``. Safe to call again: it replaces its own handlers.
    Returns the log file, or None when the file can't be opened."""
    root = logging.getLogger()
    root.setLevel(level)
    # httpx logs every request at INFO, one line per emote image; failures
    # still come through at WARNING.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    for handler in [h for h in root.handlers if getattr(h, "_chattersyn", False)]:
        root.removeHandler(handler)
        handler.close()

    formatter = RedactingFormatter(FORMAT)
    handlers: list[logging.Handler] = []
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    path: Path | None = directory / LOG_NAME
    try:
        directory.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.handlers.RotatingFileHandler(
            path, maxBytes=MAX_BYTES, backupCount=BACKUPS, encoding="utf-8"))
    except OSError:
        path = None
    for handler in handlers:
        handler.setFormatter(formatter)
        handler._chattersyn = True  # type: ignore[attr-defined]
        root.addHandler(handler)
    if path is None:
        logging.getLogger(__name__).warning("diagnostic log unavailable in %s", directory)
    return path


log = logging.getLogger("chattersyn")

MORE_ERRORS = "More errors — see the diagnostic log"


class ErrorReporter:
    """Reports unhandled errors. Only the first opens a dialog: an error in a paint or
    timer slot repeats, and each modal dialog's event loop repaints, stacking dialogs."""

    def __init__(self, crash_path: Path, show_dialog: Callable[[str], None]):
        self._crash_path = Path(crash_path)
        self._show_dialog = show_dialog
        self._dialog_shown = False
        self._dialog_open = False
        self.status_callback: Callable[[str], None] | None = None

    def report(self, exc_type, exc, tb) -> None:
        """Log the error, append it to crash.log and show the dialog or the status line."""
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
