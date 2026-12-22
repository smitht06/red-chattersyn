"""PinBanner: the pins above a tab's chat, the channel's Twitch pin first, then the
user's local pin. The Twitch row counts down and goes at 0:00; its × only asks to
unpin, and the pin controller removes the row once Twitch accepts.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Callable

from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QMovie,
    QPainter,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextImageFormat,
)
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QToolButton, QVBoxLayout, QWidget

from ..core.image_cache import image_cache
from ..models import ImageRun, Message, Platform, TextRun
from ..services.twitch.helix import ChatPin
from ..services.twitch.mapper import build_runs, twitch_emote_urls
from .message_delegate import _EmoteDocument
from .theme import platform_logo

MAX_LINES = 2
# The banner is always dark, whatever the theme: names without a colour of
# their own use this light default.
DEFAULT_NAME_COLOR = "#e0d090"
EMOTE_SIZE = 20
_ELLIPSIS = "…"

_STYLE = (
    "PinBanner { background: #3a3420; border-top: 1px solid #5a5030; }"
    "QLabel#pinMeta { color: #a89c70; font-size: 8pt; }"
    "QToolButton { background: transparent; color: #e0d090; border: none; font-size: 9pt; }"
)


def _units(runs: list) -> int:
    return sum(len(r.text) if isinstance(r, TextRun) else 1 for r in runs)


def _cut(runs: list, budget: int) -> list:
    """The first `budget` units of the runs (an image counts as one)."""
    out: list = []
    for run in runs:
        if budget <= 0:
            break
        if isinstance(run, TextRun):
            out.append(TextRun(run.text[:budget]))
            budget -= len(run.text)
        else:
            out.append(run)
            budget -= 1
    return out


class _Body(QWidget):
    """Paints the name + message document."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.doc = _EmoteDocument()
        self.doc.setDocumentMargin(0)

    def sizeHint(self) -> QSize:
        return QSize(200, math.ceil(self.doc.size().height()))

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        self.doc.drawContents(painter)


class PinRow(QFrame):
    """One pin. `kind` is "twitch" or "local"."""

    def __init__(self, kind: str, platform: Platform, name: str, color: QColor,
                 runs: list, parent=None):
        super().__init__(parent)
        self.kind = kind
        self._name = name
        self._color = color
        self._runs = runs
        self._prefix = len(name) + 2  # "Name: "
        self._width = 300

        icon = QLabel(self)
        pixmap = platform_logo(platform, 16)
        if pixmap is not None:
            icon.setPixmap(pixmap)
        icon.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._body = _Body(self)
        self._meta = QLabel("", self)
        self._meta.setObjectName("pinMeta")
        self.close_button = QToolButton(self)
        self.close_button.setText("✕")
        self.close_button.setToolTip("Unpin" if kind == "twitch" else "Close")
        self.close_button.setAccessibleName("Unpin" if kind == "twitch" else "Close")

        text_column = QVBoxLayout()
        text_column.setContentsMargins(0, 0, 0, 0)
        text_column.setSpacing(1)
        text_column.addWidget(self._body)
        text_column.addWidget(self._meta)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 6, 4)
        layout.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(text_column, 1)
        layout.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignTop)
        self.relayout(self._width)

    # -- content -------------------------------------------------------------------

    def _build(self, runs: list, ellipsis: bool) -> None:
        doc = self._body.doc
        doc.clear()
        doc.emotes.clear()
        cursor = QTextCursor(doc)
        name_fmt = QTextCharFormat()
        name_fmt.setFontWeight(QFont.Weight.Bold)
        name_fmt.setForeground(self._color)
        cursor.insertText(self._name, name_fmt)
        plain = QTextCharFormat()
        plain.setForeground(QColor("#e0d090"))
        cursor.insertText(": ", plain)
        for run in runs:
            if isinstance(run, TextRun):
                cursor.insertText(run.text, plain)
            elif isinstance(run, ImageRun):
                fmt = QTextImageFormat()
                fmt.setName(f"emote://e/{len(doc.emotes)}")
                fmt.setWidth(EMOTE_SIZE)
                fmt.setHeight(EMOTE_SIZE)
                alt = run.alt or run.emote.name
                fmt.setToolTip(alt)
                doc.emotes.append((run.emote.url_for_scale("1x") or "",
                                   bool(run.emote.animated) or run.emote.provider == "twitch",
                                   alt))
                cursor.insertImage(fmt)
        if ellipsis:
            cursor.insertText(_ELLIPSIS, plain)
        doc.setTextWidth(self._width)

    def relayout(self, width: int) -> None:
        """Lay the message out at `width`, cut to two lines with "…"."""
        self._width = max(60, width)
        self._build(self._runs, False)
        if self.line_count() > MAX_LINES:
            low, high = 0, _units(self._runs)
            while low < high:  # the most units that still fit with "…"
                mid = (low + high + 1) // 2
                self._build(_cut(self._runs, mid), True)
                if self.line_count() <= MAX_LINES:
                    low = mid
                else:
                    high = mid - 1
            self._build(_cut(self._runs, low), True)
        self._body.setFixedHeight(math.ceil(self._body.doc.size().height()))
        self._body.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        width = self._body.width()
        if width > 0 and abs(width - self._width) > 1:
            self.relayout(width)

    def show_frame(self, url: str) -> None:
        """An animated emote advanced: hand the document its current frame (it
        caches what loadResource returned)."""
        obj = image_cache.request(url, True)
        frame = obj.currentPixmap() if isinstance(obj, QMovie) else None
        if frame is None or frame.isNull():
            return
        doc = self._body.doc
        for index, entry in enumerate(doc.emotes):
            if entry[0] == url:
                doc.addResource(QTextDocument.ResourceType.ImageResource,
                                QUrl(f"emote://e/{index}"), frame)
        doc.markContentsDirty(0, doc.characterCount())
        self._body.update()

    def uses_image(self, url: str) -> bool:
        """Whether the row shows the image at `url`."""
        return any(entry[0] == url for entry in self._body.doc.emotes)

    def set_meta(self, text: str) -> None:
        """Set the grey "pinned by …" line."""
        self._meta.setText(text)

    # -- read back (tests, accessibility) ------------------------------------------

    def name_text(self) -> str:
        """The author's name as shown."""
        return self._name

    def name_color(self) -> QColor:
        """The author's name colour."""
        return QColor(self._color)

    def meta_text(self) -> str:
        """The grey line's text."""
        return self._meta.text()

    def body_plain(self) -> str:
        """The message text without the name."""
        return self._body.doc.toPlainText()[self._prefix:]

    def image_count(self) -> int:
        """How many emote images the message shows."""
        return len(self._body.doc.emotes)

    def line_count(self) -> int:
        """How many lines the message takes."""
        doc = self._body.doc
        doc.size()  # forces the layout
        count, block = 0, doc.begin()
        while block.isValid():
            count += block.layout().lineCount()
            block = block.next()
        return count


class PinBanner(QFrame):
    """The pins above a tab's chat: the channel's Twitch pin, then the user's local pin."""
    twitch_unpin_requested = Signal(str)  # message id
    local_closed = Signal()

    def __init__(self, parent=None, now: Callable[[], dt.datetime] | None = None):
        super().__init__(parent)
        self.setStyleSheet(_STYLE)
        self._now = now or (lambda: dt.datetime.now(dt.UTC))
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)
        self._twitch: PinRow | None = None
        self._twitch_pin: ChatPin | None = None
        self._local: PinRow | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self.tick)
        # Emote images load asynchronously: rebuild the rows that use one.
        image_cache.image_ready.connect(self._on_image_ready)
        image_cache.frame_changed.connect(self._on_frame_changed)
        self.hide()

    # -- API -----------------------------------------------------------------------

    def rows(self) -> list[PinRow]:
        """The rows shown, Twitch pin first."""
        return [row for row in (self._twitch, self._local) if row is not None]

    def twitch_pin(self) -> ChatPin | None:
        """The Twitch pin shown, or None."""
        return self._twitch_pin

    def timer_active(self) -> bool:
        """Whether the Twitch pin's countdown runs."""
        return self._timer.isActive()

    def stop(self) -> None:
        """Stop the countdown (the tab is closing)."""
        self._timer.stop()

    def set_twitch_pin(self, pin: ChatPin | None, chat_msg: Message | None) -> None:
        """The channel's Twitch pin; `chat_msg` is the same message when it is in
        the tab's chat (its colour and emotes are used)."""
        self._drop_twitch()
        self._twitch_pin = pin
        if pin is not None:
            if chat_msg is not None and chat_msg.author is not None:
                color = self._color_of(chat_msg)
                runs = list(chat_msg.runs)
            else:
                color = QColor(DEFAULT_NAME_COLOR)
                runs = build_runs(pin.text, pin.emote_ranges, emote_urls=twitch_emote_urls)
            row = PinRow("twitch", Platform.TWITCH, pin.sender_name or pin.sender_login,
                         color, runs, self)
            row.close_button.clicked.connect(
                lambda: self.twitch_unpin_requested.emit(pin.message_id))
            self._twitch = row
            self._layout.insertWidget(0, row)
            self._update_meta()
            if pin.ends_at is not None:
                self._timer.start()
        self._refresh()

    def set_local_pin(self, msg: Message | None) -> None:
        """Show the user's local pin (None removes it)."""
        if self._local is not None:
            self._local.deleteLater()
            self._layout.removeWidget(self._local)
            self._local = None
        if msg is not None:
            name = msg.author.name if msg.author is not None else "?"
            row = PinRow("local", msg.platform, name, self._color_of(msg), list(msg.runs), self)
            row.set_meta("only you see this pin")
            row.close_button.clicked.connect(self._on_local_close)
            self._local = row
            self._layout.addWidget(row)
        self._refresh()

    def tick(self) -> None:
        """Count the Twitch pin down; at 0:00 it is gone."""
        pin = self._twitch_pin
        if pin is None or pin.ends_at is None:
            self._timer.stop()
            return
        if self._seconds_left(pin) <= 0:
            self.set_twitch_pin(None, None)
            return
        self._update_meta()

    # -- internals -----------------------------------------------------------------

    def _color_of(self, msg: Message) -> QColor:
        author = msg.author
        if author is not None and author.color:
            return QColor(author.color)
        return QColor(DEFAULT_NAME_COLOR)

    def _on_image_ready(self, url: str) -> None:
        for row in self.rows():
            if row.uses_image(url):
                row.relayout(row._width)

    def _on_frame_changed(self, url: str) -> None:
        for row in self.rows():
            if row.uses_image(url):
                row.show_frame(url)

    def _seconds_left(self, pin: ChatPin) -> int:
        return math.ceil((pin.ends_at - self._now()).total_seconds())

    def _update_meta(self) -> None:
        pin = self._twitch_pin
        if pin is None or self._twitch is None:
            return
        by = f"pinned by {pin.pinned_by_name}" if pin.pinned_by_name else "pinned"
        if pin.ends_at is None:
            self._twitch.set_meta(f"{by} · until the stream ends")
        else:
            left = max(0, self._seconds_left(pin))
            self._twitch.set_meta(f"{by} · {left // 60}:{left % 60:02d} left")

    def _drop_twitch(self) -> None:
        self._timer.stop()
        if self._twitch is not None:
            self._layout.removeWidget(self._twitch)
            self._twitch.deleteLater()
            self._twitch = None
        self._twitch_pin = None

    def _on_local_close(self) -> None:
        self.set_local_pin(None)
        self.local_closed.emit()

    def _refresh(self) -> None:
        self.setVisible(bool(self.rows()))
