"""ChatLogger: formatting, per-channel files, flush, rollover, shutdown drain."""

import asyncio
import datetime as dt
import logging
import threading

import pytest

from chattersyn.config.settings import Settings
from chattersyn.core.bus import bridge
from chattersyn.models.message import Author, Message, Platform
from chattersyn.services.logger import ChatLogger, log_channel_key, prune_youtube_logs


def test_youtube_logs_older_than_30_days_are_deleted_twitch_logs_kept(tmp_path):
    for rel in ("youtube-vid1/2026-09-28.log",   # 31 days old: deleted
                "youtube-vid1/2026-09-29.log",   # exactly 30 days: kept
                "youtube-vid2/2026-08-01.log",   # deleted, then its empty folder
                "twitch-forsen/2026-01-01.log",  # Twitch: never pruned
                "youtube-vid1/notes.txt"):        # not a daily log: left alone
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
    assert prune_youtube_logs(tmp_path, dt.date(2026, 10, 29)) == 2
    assert not (tmp_path / "youtube-vid1/2026-09-28.log").exists()
    assert (tmp_path / "youtube-vid1/2026-09-29.log").exists()
    assert not (tmp_path / "youtube-vid2").exists()
    assert (tmp_path / "twitch-forsen/2026-01-01.log").exists()
    assert (tmp_path / "youtube-vid1/notes.txt").exists()


def _msg(**kwargs):
    kw = dict(
        id="m1",
        platform=Platform.TWITCH,
        channel_id="forsen",
        ts=dt.datetime(2026, 10, 16, 9, 5, 7),
        author=Author(name="Alice"),
        plain="hello world",
    )
    kw.update(kwargs)
    return Message(**kw)


def _settings(tmp_path, **logging):
    return Settings({"logging": {"path": str(tmp_path), **logging}})


async def wait_until(predicate, timeout=2.0, step=0.005):
    deadline = asyncio.get_event_loop().time() + timeout
    while asyncio.get_event_loop().time() < deadline:
        if predicate():
            return True
        await asyncio.sleep(step)
    return predicate()


@pytest.fixture
def logger(tmp_path):
    made = []

    def make(**logging):
        inst = ChatLogger(_settings(tmp_path, **logging))
        made.append(inst)
        return inst

    yield make
    for inst in made:  # safety net for tests that fail mid-run
        task = inst._writer_task
        if task is not None and not task.done():
            task.cancel()
        inst._close_files()


# -- log_channel_key -------------------------------------------------------------------


def test_log_channel_key():
    assert log_channel_key(_msg()) == "twitch-forsen"
    assert log_channel_key(_msg(channel_id="a/b c")) == "twitch-a_b_c"
    assert log_channel_key(_msg(channel_id="")) == "twitch-unknown"
    yt = _msg(platform=Platform.YOUTUBE, channel_id="Cg0K", extra={"video_id": "vid1"})
    assert log_channel_key(yt) == "youtube-vid1"
    yt_no_video = _msg(platform=Platform.YOUTUBE, channel_id="Cg0K")
    assert log_channel_key(yt_no_video) == "youtube-Cg0K"
    sys_msg = _msg(platform=Platform.SYSTEM, channel_id="forsen")
    assert log_channel_key(sys_msg) == "twitch-forsen"


# -- formatting --------------------------------------------------------------------------


def test_format_default(tmp_path):
    logger_inst = ChatLogger(_settings(tmp_path))
    assert logger_inst._format_line(_msg()) == "[09:05:07] Alice: hello world"


def test_format_custom_tokens(tmp_path):
    logger_inst = ChatLogger(
        _settings(tmp_path, format="{platform}/{channel} {name}: {msg} ({id})"))
    assert logger_inst._format_line(_msg()) == "twitch/forsen Alice: hello world (m1)"


def test_format_system_row(tmp_path):
    logger_inst = ChatLogger(_settings(tmp_path))
    sys_msg = Message.system(Platform.TWITCH, "forsen", "x was banned",
                             ts=dt.datetime(2026, 10, 16, 9, 5, 7))
    # the {name}: prefix from the format template stays; only {msg} is starred
    assert logger_inst._format_line(sys_msg) == "[09:05:07] : *x was banned*"


def test_format_12h_token(tmp_path):
    logger_inst = ChatLogger(_settings(tmp_path, format="[hh:mm] {msg}"))
    assert logger_inst._format_line(_msg()) == "[09:05] hello world"


def test_format_missing_author(tmp_path):
    logger_inst = ChatLogger(_settings(tmp_path))
    # an empty author name is NOT a system row — no stars, just an empty name
    assert logger_inst._format_line(_msg(author=Author(name=""))) == "[09:05:07] : hello world"


def test_logs_root_default_is_config_dir(tmp_path, monkeypatch):
    from chattersyn.services import logger as logger_mod

    monkeypatch.setattr(logger_mod, "config_dir", lambda: tmp_path / "conf")
    logger_inst = ChatLogger(Settings({}))
    assert logger_inst.logs_root == tmp_path / "conf" / "logs"


def test_app_store_ignores_logging_path(tmp_path, monkeypatch, caplog, app_store):
    """MAS-10."""
    from chattersyn.services import logger as logger_mod

    monkeypatch.setattr(logger_mod, "config_dir", lambda: tmp_path / "conf")
    monkeypatch.setattr(logger_mod, "_path_notice_logged", False, raising=False)
    settings = Settings({"logging": {"path": str(tmp_path / "Documents")}})
    with caplog.at_level(logging.INFO, logger=logger_mod.__name__):
        assert logger_mod.logs_root(settings) == tmp_path / "conf" / "logs"
        assert ChatLogger(settings).logs_root == tmp_path / "conf" / "logs"
    notes = [r for r in caplog.records if "logging.path" in r.getMessage()]
    assert len(notes) == 1


def test_other_builds_use_logging_path(tmp_path, monkeypatch):
    """MAS-11."""
    from chattersyn.services import logger as logger_mod

    monkeypatch.setattr(logger_mod, "config_dir", lambda: tmp_path / "conf")
    settings = Settings({"logging": {"path": str(tmp_path / "Documents")}})
    assert logger_mod.logs_root(settings) == tmp_path / "Documents"


# -- file writing ------------------------------------------------------------------------


async def test_writes_per_channel_file(tmp_path, logger):
    log_inst = logger()
    log_inst._today = lambda: "2026-10-16"
    log_inst.start()
    bridge.message.emit(_msg())
    bridge.message.emit(_msg(platform=Platform.YOUTUBE, channel_id="Cg0K",
                             extra={"video_id": "vid1"}))
    await log_inst.stop()
    assert (tmp_path / "twitch-forsen" / "2026-10-16.log").read_text(
        encoding="utf-8") == "[09:05:07] Alice: hello world\n"
    assert (tmp_path / "youtube-vid1" / "2026-10-16.log").read_text(
        encoding="utf-8") == "[09:05:07] Alice: hello world\n"


async def test_disabled_writes_nothing(tmp_path, logger):
    log_inst = logger(enabled=False)
    log_inst._today = lambda: "2026-10-16"
    log_inst.start()
    bridge.message.emit(_msg())
    await log_inst.stop()
    assert not list(tmp_path.iterdir())


async def test_flush_without_stop(tmp_path, logger, monkeypatch):
    from chattersyn.services import logger as logger_mod

    monkeypatch.setattr(logger_mod, "_FLUSH_INTERVAL", 0.05)
    log_inst = logger()
    log_inst._today = lambda: "2026-10-16"
    log_inst.start()
    bridge.message.emit(_msg())
    path = tmp_path / "twitch-forsen" / "2026-10-16.log"
    assert await wait_until(path.exists)
    # the writer is still running; the flush interval must push the line to disk
    assert await wait_until(
        lambda: path.read_text(encoding="utf-8") == "[09:05:07] Alice: hello world\n")
    await log_inst.stop()


async def test_date_rollover(tmp_path, logger):
    log_inst = logger()
    log_inst._today = lambda: "2026-10-16"
    log_inst.start()
    bridge.message.emit(_msg())
    first = tmp_path / "twitch-forsen" / "2026-10-16.log"
    assert await wait_until(first.exists)
    log_inst._today = lambda: "2026-10-17"
    bridge.message.emit(_msg(plain="next day"))
    await log_inst.stop()
    assert (tmp_path / "twitch-forsen" / "2026-10-17.log").read_text(
        encoding="utf-8") == "[09:05:07] Alice: next day\n"


async def test_stop_flushes_tail(tmp_path, logger):
    log_inst = logger()
    log_inst._today = lambda: "2026-10-16"
    log_inst.start()
    bridge.message.emit(_msg())
    await log_inst.stop()  # immediate stop must still drain the line
    assert (tmp_path / "twitch-forsen" / "2026-10-16.log").read_text(
        encoding="utf-8") == "[09:05:07] Alice: hello world\n"


async def test_queue_overflow_drops_lines(tmp_path, logger, monkeypatch):
    from chattersyn.services import logger as logger_mod

    monkeypatch.setattr(logger_mod, "_QUEUE_LIMIT", 4)
    log_inst = logger()
    log_inst._today = lambda: "2026-10-16"
    log_inst.start()
    log_inst._writer_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await log_inst._writer_task
    log_inst._writer_task = None
    for i in range(8):  # > queue limit with the writer dead: lines are dropped
        log_inst._on_message(_msg(id=str(i), plain=f"msg {i}"))
    await log_inst.stop()
    assert not list(tmp_path.iterdir())


async def test_flush_now_twice_writes_once(logger, tmp_path):
    """MAS-74/AVF-91: the quit watchdog writes the queued lines from its own thread
    just before the process ends. A second call writes nothing again, and lines the
    writer already handled aren't written twice."""
    log_inst = logger()
    log_inst._today = lambda: "2026-10-16"
    log_inst.start()
    bridge.message.emit(_msg(id="a", plain="first"))
    await wait_until(lambda: log_inst._queue.empty())  # the writer has it, unflushed
    bridge.message.emit(_msg(id="b", plain="second"))  # still queued
    other = threading.Thread(target=log_inst.flush_now)
    other.start()
    other.join()  # the event loop waits: the writer can't run meanwhile
    log_inst.flush_now()
    text = (tmp_path / "twitch-forsen" / "2026-10-16.log").read_text(encoding="utf-8")
    assert text.splitlines() == ["[09:05:07] Alice: first", "[09:05:07] Alice: second"]
    await log_inst.stop()
    assert (tmp_path / "twitch-forsen" / "2026-10-16.log").read_text(
        encoding="utf-8") == text


async def test_log_row_writes_a_row_that_never_passed_the_bridge(tmp_path, logger):
    """AVF-64: log_row queues a row like a bridge message; off when logging is off."""
    log_inst = logger()
    log_inst._today = lambda: "2026-10-16"
    log_inst.start()
    log_inst.log_row(_msg(platform=Platform.YOUTUBE, channel_id="Cg0K",
                          extra={"video_id": "vid1"}))
    await log_inst.stop()
    assert (tmp_path / "youtube-vid1" / "2026-10-16.log").read_text(
        encoding="utf-8") == "[09:05:07] Alice: hello world\n"
    off = logger(enabled=False)
    off._today = lambda: "2026-10-17"
    off.start()
    off.log_row(_msg(platform=Platform.YOUTUBE, channel_id="Cg0K", extra={"video_id": "v2"}))
    await off.stop()
    assert not (tmp_path / "youtube-v2").exists()


async def test_own_message_logged_once_AVF_106(qapp, tmp_path, logger):
    """AVF-106: an own message sent to Twitch is in its chat log once; a YouTube
    send reaches the log through its echo, so it isn't logged twice."""
    from PySide6.QtCore import QSettings

    from chattersyn.ui.main_window import MainWindow
    win = MainWindow(Settings({"tabs": [{"twitch_channel": "forsen"}]}), demo=True,
                     qsettings=QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    for feed in list(win._feeds):
        feed.stop()
    win._feeds.clear()
    log_inst = logger()
    log_inst._today = lambda: "2026-10-16"
    log_inst.start()
    win._logger = log_inst
    twitch_row = _msg(id="optimistic-1", author=Author(name="Me"), plain="hello")
    youtube_row = _msg(id="optimistic-2", platform=Platform.YOUTUBE, channel_id="Cg0K",
                       author=Author(name="Me"), plain="hello", extra={"video_id": "vid1"})

    class FakeSend:
        def discard_request(self, key):
            pass

        def send(self, tab_key, text, targets, reply_parent_id=None, reply_parent_login=None):
            return {Platform.TWITCH: twitch_row, Platform.YOUTUBE: youtube_row}

        def note_echo(self, msg):
            return True

    tab = win._tabs[0]
    tab.youtube_live_chat_id = "Cg0K"
    win._send = FakeSend()
    win._send_text(tab, "hello")
    echo = _msg(id="yt-1", platform=Platform.YOUTUBE, channel_id="Cg0K",
                author=Author(name="Me"), plain="hello", extra={"video_id": "vid1"})
    bridge.message.emit(echo)  # the reader delivers the YouTube echo
    await log_inst.stop()
    win._logger = None
    win.close()
    assert (tmp_path / "twitch-forsen" / "2026-10-16.log").read_text(
        encoding="utf-8") == "[09:05:07] Me: hello\n"
    assert (tmp_path / "youtube-vid1" / "2026-10-16.log").read_text(
        encoding="utf-8") == "[09:05:07] Me: hello\n"
