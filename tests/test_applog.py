"""core.applog: the diagnostic log, unhandled errors and redacted crash details."""

import logging
import sys

import pytest

from chattersyn.core.applog import LOG_NAME, MORE_ERRORS, ErrorReporter, redact, setup_logging

# -- Diagnostic log: credential redaction, the rotating file, windowed builds. -----------


@pytest.fixture
def root_logger():
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    yield root
    for handler in list(root.handlers):
        if handler not in handlers:
            root.removeHandler(handler)
            handler.close()
    root.setLevel(level)


@pytest.mark.parametrize(("text", "expected"), [
    ("PASS oauth:abcdef0123456789abcdef01234567", "PASS oauth:<redacted>"),
    ("Authorization: Bearer abcdefghij0123456789klmnop", "Authorization: Bearer <redacted>"),
    ("Authorization: OAuth abcdefghij0123456789klmnop", "Authorization: OAuth <redacted>"),
    ("{'access_token': 'tok123', 'refresh_token': 'ref456'}",
     "{'access_token': '<redacted>', 'refresh_token': '<redacted>'}"),
    ('{"client_secret":"GOCSPX-abc"}', '{"client_secret":"<redacted>"}'),
    ("GET http://localhost:17821/?code=abc123&state=xyz",
     "GET http://localhost:17821/?code=<redacted>&state=xyz"),
    ("key=AIzaSyA-1234567890abcdefghijklmnopqrstu", "key=<redacted-api-key>"),
    ("token ya29.a0AfH6SMBx-y_z", "token ya29.<redacted>"),
])
def test_redact_hides_credentials(text, expected):
    assert redact(text) == expected


@pytest.mark.parametrize("text", [
    "HTTP status code: 404",
    "OAuth sign-in started",
    "joined #forsen as justinfan12345",
])
def test_redact_keeps_ordinary_text(text):
    assert redact(text) == text


def test_log_file_gets_records_with_credentials_redacted(tmp_path, root_logger):
    path = setup_logging(tmp_path / "diagnostics")
    assert path == tmp_path / "diagnostics" / LOG_NAME
    logging.getLogger("chattersyn.test").warning("sending PASS oauth:secret123abc")
    for handler in root_logger.handlers:
        handler.flush()
    text = path.read_text(encoding="utf-8")
    assert "PASS oauth:<redacted>" in text
    assert "secret123abc" not in text


def test_per_request_httpx_lines_stay_out_of_the_log(tmp_path, root_logger, monkeypatch):
    monkeypatch.setattr(logging.getLogger("httpx"), "level", logging.NOTSET)
    setup_logging(tmp_path)
    assert not logging.getLogger("httpx").isEnabledFor(logging.INFO)
    assert logging.getLogger("httpx").isEnabledFor(logging.WARNING)


def test_setting_up_twice_keeps_one_set_of_handlers(tmp_path, root_logger):
    setup_logging(tmp_path)
    count = len(root_logger.handlers)
    setup_logging(tmp_path)
    assert len(root_logger.handlers) == count


def test_windowed_build_without_stderr_logs_to_the_file_only(tmp_path, root_logger, monkeypatch):
    monkeypatch.setattr(sys, "stderr", None)  # PyInstaller windowed mode on Windows
    setup_logging(tmp_path)
    ours = [h for h in root_logger.handlers if getattr(h, "_chattersyn", False)]
    assert [type(h).__name__ for h in ours] == ["RotatingFileHandler"]


# -- Unhandled errors (app-lifecycle) and redacted crash details (local-data): -----------
# PRF-17, PRF-39, PRF-40.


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
    """PRF-40: an error raised while the dialog is open opens no second dialog."""
    shown = []
    reporter = None

    def dialog(text):
        shown.append(text)
        reporter.report(*_exc_info("raised during the dialog"))

    reporter = ErrorReporter(tmp_path / "crash.log", show_dialog=dialog)
    reporter.report(*_exc_info("first"))
    assert len(shown) == 1
    assert "raised during the dialog" in (tmp_path / "crash.log").read_text(encoding="utf-8")
