"""InputWidget: the one input bar that posts to both chats, with a character counter
per platform (Twitch 500, YouTube 200), history, the send chips, and the autocomplete
popup for `@` and `:` words (Tab cycles candidates for any word)."""

from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtCore import (
    QAbstractListModel,
    QByteArray,
    QCoreApplication,
    QEvent,
    QModelIndex,
    QObject,
    QPoint,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QFont, QFontMetrics, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..config import Settings
from ..core.image_cache import image_cache
from ..core.text import TWITCH_MESSAGE_LIMIT, YOUTUBE_MESSAGE_LIMIT
from ..services.autocomplete import CompletionCandidate, CompletionResult
from .popups import BasePopup

ROW_HEIGHT = 22
MAX_VISIBLE_ROWS = 10
POPUP_WIDTH = 280


class _CompletionModel(QAbstractListModel):
    SubRole = Qt.ItemDataRole.UserRole + 1

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items: list[CompletionCandidate] = []

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._items)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._items):
            return None
        item = self._items[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return item.name
        if role == self.SubRole:
            return item.sub
        if role == Qt.ItemDataRole.DecorationRole:
            return item
        return None

    def set_items(self, items: list[CompletionCandidate]) -> None:
        """Replace the candidates."""
        self.beginResetModel()
        self._items = items
        self.endResetModel()

    def item_at(self, row: int) -> CompletionCandidate | None:
        """The candidate in `row`, or None."""
        if 0 <= row < len(self._items):
            return self._items[row]
        return None


class _CompletionDelegate(QStyledItemDelegate):
    """Pixmap (or emoji glyph) + name, provider label right-aligned."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._font = QFont()
        self._font.setPointSizeF(9.5)

    def sizeHint(self, option, index) -> QSize:
        return QSize(POPUP_WIDTH, ROW_HEIGHT)

    def paint(self, painter: QPainter, option, index) -> None:
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, option.palette.highlight())
        item = index.data(Qt.ItemDataRole.DecorationRole)
        if item is None:
            return
        rect = option.rect.adjusted(6, 1, -6, -1)
        painter.setFont(self._font)

        if item.glyph:
            painter.setPen(option.palette.color(option.palette.ColorRole.Text))
            painter.drawText(QRect(rect.x(), rect.y(), 22, rect.height()),
                             Qt.AlignmentFlag.AlignVCenter, item.glyph)
            rect.setLeft(rect.left() + 24)
        elif item.emote is not None and item.emote.url:
            pixmap = image_cache.request(item.emote.url, False)
            if isinstance(pixmap, QPixmap) and not pixmap.isNull():
                scaled = pixmap.scaled(
                    20, 20, Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation)
                painter.drawPixmap(rect.x(), rect.y() + (rect.height() - 20) // 2, scaled)
            rect.setLeft(rect.left() + 24)

        painter.setPen(option.palette.color(option.palette.ColorRole.Text))
        metrics = QFontMetrics(self._font)
        sub = item.sub
        if sub:
            sub_width = metrics.horizontalAdvance(sub)
            name_rect = QRect(rect.x(), rect.y(), rect.width() - sub_width - 8, rect.height())
            elided = metrics.elidedText(item.name, Qt.TextElideMode.ElideRight, name_rect.width())
            painter.drawText(name_rect, Qt.AlignmentFlag.AlignVCenter, elided)
            painter.setPen(option.palette.color(option.palette.ColorRole.PlaceholderText))
            painter.drawText(QRect(rect.right() - sub_width, rect.y(), sub_width, rect.height()),
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, sub)
        else:
            elided = metrics.elidedText(item.name, Qt.TextElideMode.ElideRight, rect.width())
            painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter, elided)


class AutoCompletePopup(BasePopup):
    """The completion list above the input; InputWidget drives it. While a Qt.Popup
    is open Qt sends it every key, so it hands each one on to its key target (the
    line edit), the way QCompleter's popup does."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowDoesNotAcceptFocus)
        self._model = _CompletionModel(self)
        self._view = QListView(self)
        self._view.setModel(self._model)
        self._view.setItemDelegate(_CompletionDelegate(self._view))
        self._view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._view.setSelectionMode(QListView.SelectionMode.SingleSelection)
        self._view.setEditTriggers(QListView.EditTrigger.NoEditTriggers)
        self._view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._view.setFrameShape(self._view.Shape.NoFrame)
        self._view.setFixedWidth(POPUP_WIDTH)
        self._start = 0
        self._end = 0
        self._key_target: QWidget | None = None
        image_cache.image_ready.connect(self._on_image_ready)

    # -- API ----------------------------------------------------------------------

    def set_key_target(self, widget: QWidget | None) -> None:
        """The widget that gets the keys typed while the popup is open."""
        self._key_target = widget

    def event(self, event: QEvent) -> bool:
        # Catches Tab too, before QWidget turns it into focus navigation.
        # (getattr: QFrame's constructor already sends events.)
        target = getattr(self, "_key_target", None)
        if target is not None and event.type() in (QEvent.Type.KeyPress,
                                                   QEvent.Type.KeyRelease):
            QCoreApplication.sendEvent(target, event)
            return True
        return super().event(event)

    def set_candidates(self, candidates: list[CompletionCandidate],
                       start: int, end: int) -> None:
        """New candidate list for the typed word [start, end); selection resets."""
        self._start, self._end = start, end
        self._model.set_items(candidates)
        self._view.setFixedHeight(min(len(candidates), MAX_VISIBLE_ROWS) * ROW_HEIGHT + 4)
        if candidates:
            self._view.setCurrentIndex(self._model.index(0, 0))
        self.adjustSize()

    def replace_range(self) -> tuple[int, int]:
        """The (start, end) of the word the selected candidate replaces."""
        return self._start, self._end

    def current(self) -> CompletionCandidate | None:
        """The selected candidate, None when there is none."""
        return self._model.item_at(self._view.currentIndex().row())

    def move_selection(self, delta: int) -> None:
        """Up/Down with wrap-around (as in Chatterino)."""
        count = self._model.rowCount()
        if not count:
            return
        row = (self._view.currentIndex().row() + delta) % count
        self._view.setCurrentIndex(self._model.index(row, 0))
        self._view.scrollTo(self._view.currentIndex())

    def show_above(self, anchor) -> None:
        """Floating just above the input, left-aligned to it."""
        self.adjustSize()
        pos = anchor.mapToGlobal(QPoint(0, 0))
        pos -= QPoint(0, self.height() + 2)
        self.move(pos)
        self.show()

    # -- internals -------------------------------------------------------------------

    def _on_image_ready(self, url: str) -> None:
        # Emote thumbnails arrive asynchronously; repaint whatever is visible.
        self._view.viewport().update()


log = logging.getLogger(__name__)

_CHIP_STYLE = "border-radius: 3px; padding: 1px 6px; font-size: 9pt;"
_CHIP_KIND_COLORS = {
    "ok": ("#1e3a1e", "#7fd47f"),
    "pending": ("#3a341e", "#d4c97f"),
    "error": ("#3a1e1e", "#d47f7f"),
    "info": ("#232323", "#9a9a9a"),
}


class _Chip(QWidget):
    """One platform's send-status chip: label + optional [cancel] button."""

    def __init__(self, text: str, kind: str, cancel: Callable[[], None] | None = None, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.kind = kind
        self._label = QLabel(text, self)
        self._set_kind(kind)
        layout.addWidget(self._label)
        if cancel is not None:
            button = QPushButton("cancel", self)
            button.setStyleSheet(
                "QPushButton { background: transparent; color: #d47f7f; border: none;"
                " font-size: 9pt; }")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(cancel)
            layout.addWidget(button)

    def _set_kind(self, kind: str) -> None:
        background, color = _CHIP_KIND_COLORS.get(kind, _CHIP_KIND_COLORS["info"])
        self._label.setStyleSheet(
            f"background: {background}; color: {color}; {_CHIP_STYLE}")


class InputWidget(QWidget):
    """The input bar: text field, a character counter per platform, history, send chips."""
    send_clicked = Signal(str)
    emote_picker_requested = Signal()

    def __init__(self, settings: Settings, parent=None):
        super().__init__(parent)
        self._settings = settings
        self._tw_limit = TWITCH_MESSAGE_LIMIT
        self._history: list[str] = []
        self._history_index = 0
        self._chips: dict[str, _Chip] = {}
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._hide_ok_chips)
        self._completion_source: Callable[[str, int], CompletionResult | None] | None = None
        self._completion: CompletionResult | None = None
        self._tab_cycle_index = 0
        self._applying_candidate = False
        self._completion_popup: AutoCompletePopup | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 4, 8, 6)
        outer.setSpacing(2)

        self._chips_row = QHBoxLayout()
        self._chips_row.setContentsMargins(0, 0, 0, 0)
        self._chips_row.setSpacing(6)
        self._chips_row.addStretch(0)
        outer.addLayout(self._chips_row)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)

        self._edit = QLineEdit(self)
        self._edit.setPlaceholderText("Send a message — it goes to BOTH chats")
        self._edit.setClearButtonEnabled(True)
        for clear in self._edit.findChildren(QToolButton):  # Qt's own clear button
            clear.setAccessibleName("Clear")
        self._edit.returnPressed.connect(self._submit)
        self._edit.textChanged.connect(self._update_counter)
        self._edit.textChanged.connect(self._on_text_changed)
        self._edit.cursorPositionChanged.connect(self._on_cursor_moved)
        self._edit.installEventFilter(self)

        self._emote_button = QPushButton(self)
        self._emote_button.setIcon(_smiley_icon())  # plain grey, not a colour emoji
        self._emote_button.setToolTip("Emote picker (Ctrl+E)")
        self._emote_button.setAccessibleName("Emote picker")
        self._emote_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._emote_button.clicked.connect(self.emote_picker_requested)

        self._counter = QLabel(self)
        self._counter.setTextFormat(Qt.TextFormat.RichText)
        self._counter.setStyleSheet("font-size: 9pt;")

        self._send_button = QPushButton("Send", self)
        self._send_button.setDefault(True)
        self._send_button.clicked.connect(self._submit)

        row.addWidget(self._edit, 1)
        row.addWidget(self._emote_button)
        row.addWidget(self._counter)
        row.addWidget(self._send_button)
        outer.addLayout(row)

        self._update_counter()

    # -- API ----------------------------------------------------------------------

    def text(self) -> str:
        """The typed text."""
        return self._edit.text()

    def set_text(self, text: str) -> None:
        """Replace the typed text."""
        self._edit.setText(text)
        self._edit.setFocus()

    def insert_mention(self, name: str) -> None:
        """Insert '@name ' at the cursor (YouTube-style plain mentions)."""
        self.insert_text(f"@{name} ")

    def insert_text(self, text: str) -> None:
        """Insert `text` at the cursor (emote picker / mention / reply)."""
        pos = self._edit.cursorPosition()
        current = self._edit.text()
        self._edit.setText(current[:pos] + text + current[pos:])
        self._edit.setCursorPosition(pos + len(text))
        self._edit.setFocus()

    def set_cursor_position(self, pos: int) -> None:
        """Move the cursor to `pos`."""
        self._edit.setCursorPosition(pos)

    def focus_input(self) -> None:
        """Put the cursor in the text field."""
        self._edit.setFocus()

    def set_completion_source(self, source: Callable[[str, int], CompletionResult | None]) -> None:
        """(text, cursor) -> CompletionResult for the word under the cursor."""
        self._completion_source = source

    def show_send_chip(self, platform: str, text: str, kind: str,
                       cancel: Callable[[], None] | None = None) -> None:
        """Add/replace a platform's send-status chip. kind: ok/pending/error/info."""
        old = self._chips.pop(platform, None)
        if old is not None:
            old.deleteLater()
        chip = _Chip(text, kind, cancel)
        self._chips[platform] = chip
        self._chips_row.insertWidget(self._chips_row.count() - 1, chip)
        if kind == "ok":
            # "✓ sent" chips linger a moment, then disappear on their own.
            self._hide_timer.start(4000)

    def hide_send_chip(self, platform: str) -> None:
        """Hide `platform`'s send chip."""
        chip = self._chips.pop(platform, None)
        if chip is not None:
            chip.deleteLater()

    def clear_send_chips(self) -> None:
        """Hide every send chip."""
        for platform in list(self._chips):
            self.hide_send_chip(platform)

    def set_twitch_limit(self, limit: int) -> None:
        """Dual sends cap both platforms at the stricter (YouTube) limit;
        single-Twitch sends restore Twitch's own 500."""
        self._tw_limit = limit
        self._update_counter()

    # -- completion -----------------------------------------------------------------

    def _on_text_changed(self, _text: str) -> None:
        if self._applying_candidate:
            return  # our own completion insert — keep the Tab-cycle position
        self._tab_cycle_index = 0
        self._update_completion()

    def _on_cursor_moved(self, _old: int, _new: int) -> None:
        self._update_completion()

    def _update_completion(self) -> None:
        if self._completion_source is None:
            return
        self._completion = self._completion_source(
            self._edit.text(), self._edit.cursorPosition())
        if (self._completion is not None and self._completion.popup
                and self._completion.candidates):
            popup = self._ensure_popup()
            popup.set_candidates(self._completion.candidates,
                                 self._completion.start, self._completion.end)
            popup.show_above(self._edit)
        else:
            self._close_popup()

    def _ensure_popup(self) -> AutoCompletePopup:
        if self._completion_popup is None:
            self._completion_popup = AutoCompletePopup()
            self._completion_popup.set_key_target(self._edit)  # keys typed while it's open
            self._completion_popup.closed.connect(self._on_popup_closed)
        return self._completion_popup

    def _close_popup(self) -> None:
        if self._completion_popup is not None:
            self._completion_popup.close()

    def _on_popup_closed(self) -> None:
        self._completion_popup = None

    def _popup_visible(self) -> bool:
        return self._completion_popup is not None and self._completion_popup.isVisible()

    def _typed_full_command(self) -> bool:
        """The highlighted dropdown entry is a command the user already typed
        in full (ignoring case) — Enter should send, not complete again."""
        popup = self._completion_popup
        candidate = popup.current() if popup is not None else None
        if candidate is None or candidate.sub != "command":
            return False
        start, end = popup.replace_range()
        return self._edit.text()[start:end].lower() == candidate.name.lower()

    def _accept_popup(self) -> bool:
        popup = self._completion_popup
        if popup is None or not popup.isVisible():
            return False
        candidate = popup.current()
        start, end = popup.replace_range()
        self._close_popup()
        if candidate is not None:
            self._apply_candidate(start, end, candidate)
        return True

    def _cycle_tab(self) -> bool:
        """Tab without the popup: complete the current word, cycling on repeat."""
        if self._completion_source is None:
            return False
        self._update_completion()
        if self._completion is None or not self._completion.candidates:
            return False
        if self._completion.end - self._completion.start < 2:
            return False  # Tab cycling needs word >= 2 chars (as in Chatterino)
        candidate = self._completion.candidates[
            self._tab_cycle_index % len(self._completion.candidates)]
        self._tab_cycle_index += 1
        self._apply_candidate(self._completion.start, self._completion.end, candidate)
        return True

    def _apply_candidate(self, start: int, end: int, candidate) -> None:
        text = self._edit.text()
        end = min(max(end, start), len(text))
        if candidate.insert.endswith(" ") and end < len(text) and text[end] == " ":
            end += 1  # collapse the space left behind by the replaced word
        self._applying_candidate = True
        try:
            self._edit.setText(text[:start] + candidate.insert + text[end:])
            self._edit.setCursorPosition(start + len(candidate.insert))
        finally:
            self._applying_candidate = False

    # -- internals ------------------------------------------------------------------

    def _hide_ok_chips(self) -> None:
        for platform, chip in list(self._chips.items()):
            if chip.kind == "ok":  # "sent" chips only — errors stay visible
                self.hide_send_chip(platform)

    def _update_counter(self) -> None:
        n = len(self._edit.text())
        tw_limit = self._tw_limit
        yt_limit = YOUTUBE_MESSAGE_LIMIT
        tw_color = "#ff5555" if n > tw_limit else ("#ffaa44" if n >= tw_limit - 20 else "#8a8a8a")
        yt_color = "#ff5555" if n > yt_limit else ("#ffaa44" if n >= yt_limit - 20 else "#8a8a8a")
        self._counter.setText(
            f'<span style="color:{tw_color}">Tw {n}/{tw_limit}</span> · '
            f'<span style="color:{yt_color}">Yt {n}/{yt_limit}</span>')

    def _submit(self) -> None:
        text = self._edit.text().strip()
        if not text:
            return
        if self._history and self._history[-1] != text or not self._history:
            self._history.append(text)
        self._history_index = len(self._history)
        self._edit.clear()
        self.send_clicked.emit(text)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self._edit and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if self._popup_visible():
                if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                    self._completion_popup.move_selection(
                        -1 if key == Qt.Key.Key_Up else 1)
                    return True
                if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self._typed_full_command():
                    self._close_popup()  # "/slowoff" typed in full: Enter sends it
                    return False
                if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab):
                    return self._accept_popup()  # accept, don't send
                if key == Qt.Key.Key_Escape:
                    self._close_popup()
                    return True
            elif key == Qt.Key.Key_Tab and self._cycle_tab():
                return True
            if key == Qt.Key.Key_Up and not self._history:
                return True
            if key == Qt.Key.Key_Up and self._history:
                self._history_index = max(0, self._history_index - 1)
                self._edit.setText(self._history[self._history_index])
                self._edit.setCursorPosition(len(self._edit.text()))
                return True
            if key == Qt.Key.Key_Down and self._history:
                self._history_index = min(len(self._history), self._history_index + 1)
                text = self._history[self._history_index] if self._history_index < len(self._history) else ""
                self._edit.setText(text)
                self._edit.setCursorPosition(len(text))
                return True
        return False


# A plain outline smiley in mid grey, readable on the dark and light themes.
_SMILEY_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
    'stroke="#9a9a9a" stroke-width="1.8" stroke-linecap="round">'
    '<circle cx="12" cy="12" r="9.5"/>'
    '<path d="M8 14.5c1 1.4 2.4 2.1 4 2.1s3-.7 4-2.1"/>'
    '<circle cx="9" cy="9.8" r="0.6" fill="#9a9a9a"/>'
    '<circle cx="15" cy="9.8" r="0.6" fill="#9a9a9a"/></svg>'
)


def _smiley_icon() -> QIcon:
    icon = QIcon()
    renderer = QSvgRenderer(QByteArray(_SMILEY_SVG.encode("ascii")))
    for side in (16, 20, 32, 48):
        pixmap = QPixmap(side, side)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter, QRectF(0, 0, side, side))
        painter.end()
        icon.addPixmap(pixmap)
    return icon
