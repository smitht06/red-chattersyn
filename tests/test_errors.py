"""Unhandled errors (app-lifecycle) and redacted crash details (local-data):
PRF-17, PRF-39, PRF-40."""

import sys

from chattersyn.core.errors import MORE_ERRORS, ErrorReporter


def _exc_info(message):
    try:
        raise RuntimeError(message)
    except RuntimeError:
        return sys.exc_info()


def _reporter(tmp_path):
    shown = []
    reporter = ErrorReporter(tmp_path / "crash.log", show_dialog=shown.append)
    return reporter, shown


def test_crash_log_and_dialog_are_redacted(tmp_path):
    """PRF-17."""
    reporter, shown = _reporter(tmp_path)
    reporter.report(*_exc_info("POST /token?refresh_token=abc123def456 failed"))
    crash = (tmp_path / "crash.log").read_text(encoding="utf-8")
    assert "refresh_token=<redacted>" in crash and "abc123def456" not in crash
    assert len(shown) == 1 and "abc123def456" not in shown[0]
    assert "refresh_token=<redacted>" in shown[0]


def test_first_error_shows_one_dialog(tmp_path):
    """PRF-39."""
    reporter, shown = _reporter(tmp_path)
    reporter.report(*_exc_info("boom"))
    assert len(shown) == 1
    assert "crash.log" in shown[0]


def test_repeating_error_shows_one_dialog(tmp_path):
    """PRF-40: 50 errors → one dialog, 50 crash.log entries, the status note."""
    reporter, shown = _reporter(tmp_path)
    notes = []
    reporter.status_callback = notes.append
    for _ in range(50):
        reporter.report(*_exc_info("paint failed"))
    assert len(shown) == 1
    assert (tmp_path / "crash.log").read_text(encoding="utf-8").count("RuntimeError: paint failed") == 50
    assert notes and set(notes) == {MORE_ERRORS}
    assert MORE_ERRORS == "More errors — see the diagnostic log"


def test_no_dialog_while_one_is_open(tmp_path):
    """PRF-40: an error raised while the dialog is open (its own event loop
    repaints) opens no second dialog."""
    shown = []
    reporter = None

    def dialog(text):
        shown.append(text)
        reporter.report(*_exc_info("raised during the dialog"))

    reporter = ErrorReporter(tmp_path / "crash.log", show_dialog=dialog)
    reporter.report(*_exc_info("first"))
    assert len(shown) == 1
    assert "raised during the dialog" in (tmp_path / "crash.log").read_text(encoding="utf-8")
