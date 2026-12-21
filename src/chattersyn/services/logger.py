"""Per-channel chat logging: one file per channel per day under logs/.

Subscribes bridge.message; every line is best-effort — a full queue or a
broken file must never take the app down. Lines are buffered and flushed
every _FLUSH_INTERVAL seconds, so a crash loses at most that window.

File layout (Chatterino-style): <logs_root>/<channel_key>/<YYYY-MM-DD>.log
where channel_key is twitch-<channel> or youtube-<video_id> (the video id is
stable across streams; a live_chat_id is not).
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import logging
import re
import threading
from pathlib import Path
from typing import TextIO

from .. import edition
from ..config.paths import config_dir
from ..config.settings import Settings
from ..core.bus import bridge
from ..models.message import Message, Platform

log = logging.getLogger(__name__)

_FLUSH_INTERVAL = 2.0
_QUEUE_LIMIT = 4096

_SANITIZE_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _sanitize(key: str) -> str:
    return _SANITIZE_RE.sub("_", key).strip("_") or "unknown"


def log_channel_key(msg: Message) -> str:
    """Stable per-channel log key for a message."""
    if msg.platform is Platform.YOUTUBE:
        base = msg.extra.get("video_id") or msg.channel_id
        return f"youtube-{_sanitize(base)}"
    return f"twitch-{_sanitize(msg.channel_id)}"


def format_timestamp(ts: dt.datetime, fmt: str) -> str:
    """Substitute the delegate's timestamp tokens (HH, hh, mm, ss)."""
    out = fmt
    for token, value in (
        ("HH", f"{ts.hour:02d}"),
        ("hh", f"{ts.hour % 12 or 12:02d}"),
        ("mm", f"{ts.minute:02d}"),
        ("ss", f"{ts.second:02d}"),
    ):
        out = out.replace(token, value)
    return out


# YouTube API Services policy: YouTube data may not be kept for more than 30
# days, so YouTube chat logs are deleted at that age; Twitch logs are kept.
YOUTUBE_LOG_DAYS = 30


# Set once the App Store build has said that logging.path is ignored.
_path_notice_logged = False


def logs_root(settings: Settings) -> Path:
    """The chat log folder: Settings' logging.path, else config_dir()/logs.

    The App Store build always uses config_dir()/logs, inside its sandbox
    container, and says once per launch that a set logging.path is ignored."""
    global _path_notice_logged
    configured = str(settings.get("logging.path", "") or "").strip()
    if edition.is_app_store():
        root = config_dir() / "logs"
        if configured and not _path_notice_logged:
            _path_notice_logged = True
            log.info("logging.path is ignored in the App Store version; chat logs go to %s",
                     root)
        return root
    return Path(configured) if configured else config_dir() / "logs"


def prune_youtube_logs(root: Path, today: dt.date, keep_days: int = YOUTUBE_LOG_DAYS) -> int:
    """Delete YouTube chat log files more than ``keep_days`` old (by the date in
    their name). Returns how many were removed."""
    cutoff = today - dt.timedelta(days=keep_days)
    removed = 0
    for path in root.glob("youtube-*/*.log"):
        try:
            day = dt.date.fromisoformat(path.stem)
        except ValueError:
            continue  # not one of the logger's daily files
        if day < cutoff:
            with contextlib.suppress(OSError):
                path.unlink()
                removed += 1
                path.parent.rmdir()  # only succeeds once the folder is empty
    return removed


class ChatLogger:
    """Writes every bridge message to its channel's daily log file."""

    def __init__(self, settings: Settings):
        self._settings = settings
        self._queue: asyncio.Queue[Message | None] = asyncio.Queue(maxsize=_QUEUE_LIMIT)
        self._writer_task: asyncio.Task | None = None
        self._conn = None
        self._files: dict[Path, TextIO] = {}
        self._today = lambda: dt.datetime.now().strftime("%Y-%m-%d")
        # Writing and closing take this lock: the quit watchdog flushes from its own
        # thread while the writer task may still be running (flush_now).
        self._lock = threading.Lock()

    @property
    def logs_root(self) -> Path:
        return logs_root(self._settings)

    def start(self) -> None:
        removed = prune_youtube_logs(self.logs_root, dt.date.fromisoformat(self._today()))
        if removed:
            log.info("deleted %d YouTube chat log files older than %d days",
                     removed, YOUTUBE_LOG_DAYS)
        self._conn = bridge.message.connect(self._on_message)
        self._writer_task = asyncio.ensure_future(self._writer())

    async def stop(self) -> None:
        """Drain the queue (sentinel), then close all files."""
        if self._conn is not None:
            bridge.message.disconnect(self._conn)
            self._conn = None
        if self._writer_task is not None:
            with contextlib.suppress(asyncio.QueueFull):
                self._queue.put_nowait(None)
            await self._writer_task
            self._writer_task = None
        with self._lock:
            self._close_files()

    def flush_now(self) -> None:
        """Write every queued line and close the files, at once and from any thread:
        the quit watchdog calls it just before ending the process, while the event
        loop may be stuck (AVF-91). Each queued line is taken once, so nothing is
        written twice, and a second call finds nothing left to do."""
        with self._lock:
            while True:
                try:
                    msg = self._queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
                if msg is not None:
                    self._write(msg)
            self._close_files()

    # -- ingress ---------------------------------------------------------------------

    def log_row(self, msg: Message) -> None:
        """Log a row that never passed bridge.message (e.g. a quota row the window adds
        to a tab), with the same file rules and the logging.enabled switch."""
        self._on_message(msg)

    def _on_message(self, msg: Message) -> None:
        if not bool(self._settings.get("logging.enabled", True)):
            return
        try:
            self._queue.put_nowait(msg)
        except asyncio.QueueFull:
            log.warning("chat log queue full — dropping a line")

    # -- writer ----------------------------------------------------------------------

    async def _writer(self) -> None:
        while True:
            try:
                msg = await asyncio.wait_for(self._queue.get(), timeout=_FLUSH_INTERVAL)
            except TimeoutError:
                with self._lock:
                    self._flush()
                continue
            if msg is None:
                break
            with self._lock:
                self._write(msg)

    def _write(self, msg: Message) -> None:
        """One line into its channel's file. The caller holds self._lock."""
        line = self._format_line(msg)
        try:
            self._file_for(log_channel_key(msg)).write(line + "\n")
        except OSError as exc:
            log.warning("chat log write failed: %s", exc)

    def _file_for(self, key: str) -> TextIO:
        """Open handle for key+today, reusing it across messages."""
        path = self.logs_root / key / f"{self._today()}.log"
        fh = self._files.get(path)
        if fh is None:
            path.parent.mkdir(parents=True, exist_ok=True)
            fh = path.open("a", encoding="utf-8")
            self._files[path] = fh
        return fh

    def _flush(self) -> None:
        for fh in self._files.values():
            try:
                fh.flush()
            except OSError as exc:
                log.warning("chat log flush failed: %s", exc)

    def _close_files(self) -> None:
        for fh in self._files.values():
            with contextlib.suppress(OSError):
                fh.close()
        self._files.clear()

    # -- formatting ------------------------------------------------------------------

    def _format_line(self, msg: Message) -> str:
        fmt = str(self._settings.get("logging.format") or "[HH:mm:ss] {name}: {msg}")
        ts = msg.ts if isinstance(msg.ts, dt.datetime) else dt.datetime.fromtimestamp(msg.ts)
        body = f"*{msg.plain}*" if msg.is_system else msg.plain
        return (
            format_timestamp(ts, fmt)
            .replace("{name}", msg.author.name if msg.author else "")
            .replace("{msg}", body)
            .replace("{channel}", msg.channel_id)
            .replace("{platform}", msg.platform.value)
            .replace("{id}", msg.id)
        )
