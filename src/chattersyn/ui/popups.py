"""Popups: the frameless BasePopup, Ctrl+F search, /mentions and the /mods and /vips
list, and PopupController, which opens search and mentions for the window."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QAbstractListModel, QEvent, QModelIndex, QObject, QPoint, Qt, Signal
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QVBoxLayout,
)

from ..config import Settings
from ..models import Message
from ..services.search import SearchEngine
from .message_delegate import MessageDelegate
from .message_model import MessageModel

if TYPE_CHECKING:
    from .main_window import MainWindow
    from .tab import Tab

_POPUP_STYLE = (
    "QFrame#popupRoot { background: #1e1e1e; border: 1px solid #3a3a3a;"
    " border-radius: 6px; }"
)


class BasePopup(QFrame):
    """A dark, frameless top-level popup. Qt.Popup closes it on a click outside;
    `closed` fires for that and for Escape, so owners can drop their reference."""

    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("popupRoot")
        self.setStyleSheet(_POPUP_STYLE)

    def closeEvent(self, event) -> None:
        self.closed.emit()
        super().closeEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            event.accept()
            return
        super().keyPressEvent(event)

    def show_near(self, anchor) -> None:
        """Show the popup centered over `anchor` (a QWidget)."""
        self.adjustSize()
        point = anchor.mapToGlobal(anchor.rect().center())
        point -= QPoint(self.width() // 2, self.height() // 2)
        self.move(point)
        self.show()
        self.raise_()


_SEARCH_LIMIT = 1000  # results capped at the scrollback limit (as in Chatterino)


class ResultsModel(QAbstractListModel):
    """Thin model exposing Messages through the chat model's roles, so the
    MessageDelegate renders search/mentions rows exactly like chat rows."""

    MessageRole = MessageModel.MessageRole
    PlatformRole = MessageModel.PlatformRole
    PlainRole = MessageModel.PlainRole
    IdRole = MessageModel.IdRole

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items: list[tuple[object, Message]] = []

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._items)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._items):
            return None
        msg = self._items[index.row()][1]
        if role == self.MessageRole:
            return msg
        if role == self.PlatformRole:
            return msg.platform
        if role == self.PlainRole:
            return msg.plain
        if role == self.IdRole:
            return msg.id
        return None

    def entry_at(self, row: int) -> tuple[object, Message] | None:
        """The (tab, message) pair on `row`, None outside the list."""
        if 0 <= row < len(self._items):
            return self._items[row]
        return None

    def set_results(self, entries: list[tuple[object, Message]]) -> None:
        """Show `entries` as the result rows."""
        self.beginResetModel()
        self._items = entries
        self.endResetModel()

    def insert_entry(self, row: int, entry: tuple[object, Message]) -> None:
        """Live append (the /mentions view grows while open)."""
        row = max(0, min(row, len(self._items)))
        self.beginInsertRows(QModelIndex(), row, row)
        self._items.insert(row, entry)
        self.endInsertRows()


class SearchPopup(BasePopup):
    """Ctrl+F search over a snapshot taken once when it opens: later messages are left
    out. Every keystroke searches again; results use the chat's own delegate, and
    "Go to message" scrolls the source tab. Results are never logged."""

    go_to_requested = Signal(object, object)  # owner tag, Message

    def __init__(self, settings: Settings, entries: list[tuple[object, Message]],
                 initial_text: str = "", parent=None):
        super().__init__(parent)
        self._engine = SearchEngine()
        self._entries = entries  # the immutable snapshot
        self.setFixedSize(420, 600)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self._input = QLineEdit(self)
        self._input.setPlaceholderText("Search messages…")
        self._input.setText(initial_text)
        self._input.setClearButtonEnabled(True)
        self._input.textChanged.connect(self._rerun)
        self._input.installEventFilter(self)
        layout.addWidget(self._input)

        self._results = QListView(self)
        self._results.setModel(ResultsModel(self._results))
        self._results.setItemDelegate(MessageDelegate(settings, self._results))
        self._results.setSelectionMode(QListView.SelectionMode.SingleSelection)
        self._results.setEditTriggers(QListView.EditTrigger.NoEditTriggers)
        self._results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._results.setMouseTracking(True)
        layout.addWidget(self._results, 1)

        self._rerun(initial_text)

    # -- API ----------------------------------------------------------------------

    def focus_input(self) -> None:
        """Put the cursor in the search field, text selected."""
        self._input.setFocus()
        self._input.selectAll()

    # -- internals ------------------------------------------------------------------

    def _rerun(self, text: str) -> None:
        if not text.strip():
            self._results.model().set_results([])
            return
        snapshot = [msg for _, msg in self._entries]
        matched_ids = {msg.id for msg in self._engine.search(snapshot, text)}
        entries = [entry for entry in self._entries if entry[1].id in matched_ids]
        self._results.model().set_results(entries[:_SEARCH_LIMIT])

    def _go_to(self, row: int) -> None:
        entry = self._results.model().entry_at(row)
        if entry is not None:
            self.go_to_requested.emit(entry[0], entry[1])
            self.close()

    def contextMenuEvent(self, event) -> None:
        index = self._results.indexAt(self._results.viewport().mapFrom(self, event.pos()))
        if not index.isValid():
            return
        menu = QMenu(self)
        menu.addAction("Go to message", lambda: self._go_to(index.row()))
        menu.exec(event.globalPos())

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self._input and event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Escape:
                self.close()
                return True
            if (event.key() == Qt.Key.Key_F
                    and event.modifiers() & Qt.KeyboardModifier.ControlModifier):
                self._input.selectAll()
                return True
            if event.key() in (Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
                page = 1 if event.key() == Qt.Key.Key_PageDown else -1
                bar = self._results.verticalScrollBar()
                bar.setValue(bar.value() + page * bar.pageStep())
                return True
        return False


class MentionsPopup(BasePopup):
    """The /mentions view: the highlighted messages, newest first. New hits append
    while it is open; Clear empties the highlight store."""

    go_to_requested = Signal(object, object)  # owner tag, Message
    clear_requested = Signal()

    def __init__(self, settings: Settings, entries: list[tuple[object, Message]], parent=None):
        super().__init__(parent)
        self.setFixedSize(420, 600)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        header = QHBoxLayout()
        self._label = QLabel("Mentions", self)
        self._label.setStyleSheet("color: #b0a8e8; font-weight: bold;")
        clear_button = QPushButton("Clear", self)
        clear_button.setToolTip("Clear all mentions")
        clear_button.clicked.connect(self.clear_requested)
        header.addWidget(self._label, 1)
        header.addWidget(clear_button)
        layout.addLayout(header)

        self._results = QListView(self)
        self._results.setModel(ResultsModel(self._results))
        self._results.setItemDelegate(MessageDelegate(settings, self._results))
        self._results.setSelectionMode(QListView.SelectionMode.SingleSelection)
        self._results.setEditTriggers(QListView.EditTrigger.NoEditTriggers)
        self._results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._results.doubleClicked.connect(self._on_double_clicked)
        layout.addWidget(self._results, 1)

        if entries:
            self._results.model().set_results(entries)
        self._update_label()

    # -- API ----------------------------------------------------------------------

    def append(self, tag: object, msg: Message) -> None:
        """Live append for hits arriving while the popup is open (newest first)."""
        self._results.model().insert_entry(0, (tag, msg))
        self._update_label()

    def clear(self) -> None:
        """Empty the list."""
        self._results.model().set_results([])
        self._update_label()

    # -- internals ------------------------------------------------------------------

    def _update_label(self) -> None:
        count = self._results.model().rowCount()
        self._label.setText(f"Mentions ({count})" if count else "Mentions — nothing yet")

    def _on_double_clicked(self, index: QModelIndex) -> None:
        if index.isValid():
            self._go_to(index.row())

    def _go_to(self, row: int) -> None:
        entry = self._results.model().entry_at(row)
        if entry is not None:
            self.go_to_requested.emit(entry[0], entry[1])
            self.close()

    def contextMenuEvent(self, event) -> None:
        index = self._results.indexAt(self._results.viewport().mapFrom(self, event.pos()))
        if not index.isValid():
            return
        menu = QMenu(self)
        menu.addAction("Go to message", lambda: self._go_to(index.row()))
        menu.exec(event.globalPos())


class UserListPopup(BasePopup):
    """The /mods and /vips names, sorted, with a filter box; a click on a name emits
    `user_clicked`."""

    user_clicked = Signal(str)

    def __init__(self, title: str, names: list[str], empty_text: str, parent=None):
        super().__init__(parent)
        self.setFixedSize(420, 600)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self._title = QLabel(title, self)
        self._title.setStyleSheet("color: #b0a8e8; font-weight: bold;")
        layout.addWidget(self._title)

        self.filter_box = QLineEdit(self)
        self.filter_box.setPlaceholderText("Filter")
        self.filter_box.setClearButtonEnabled(True)
        self.filter_box.textChanged.connect(self._apply_filter)
        layout.addWidget(self.filter_box)

        self.empty_label = QLabel(empty_text, self)
        self.empty_label.setHidden(bool(names))
        layout.addWidget(self.empty_label)

        self.list_widget = QListWidget(self)
        for name in sorted(names, key=str.casefold):
            self.list_widget.addItem(QListWidgetItem(name))
        self.list_widget.itemClicked.connect(lambda item: self.user_clicked.emit(item.text()))
        layout.addWidget(self.list_widget, 1)
        self.list_widget.setHidden(not names)

    def title_text(self) -> str:
        """The title, with the count of names."""
        return self._title.text()

    def visible_names(self) -> list[str]:
        """The names the filter keeps, in order."""
        return [item.text() for i in range(self.list_widget.count())
                if not (item := self.list_widget.item(i)).isHidden()]

    def _apply_filter(self, text: str) -> None:
        needle = text.strip().casefold()
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            item.setHidden(needle not in item.text().casefold())

    def show_at_cursor(self) -> None:
        """Open at the cursor, clamped to the screen it sits on."""
        point = QCursor.pos() + QPoint(8, 8)
        screen = QGuiApplication.screenAt(point) or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry()
        point.setX(max(geo.left(), min(point.x(), geo.right() - self.width() + 1)))
        point.setY(max(geo.top(), min(point.y(), geo.bottom() - self.height() + 1)))
        self.move(point)
        self.show()
        self.raise_()


class PopupController(QObject):
    """Opens the window's search and mentions popups, one of each at a time. A child
    of the window."""

    def __init__(self, win: MainWindow):
        super().__init__(win)
        self._win = win
        self.search: SearchPopup | None = None
        self.mentions: MentionsPopup | None = None

    def on_search_requested(self, tab: Tab, selection: str, all_tabs: bool) -> None:
        """Ctrl+F: search the messages `tab` (or every tab) shows now."""
        win = self._win
        tabs = win.notebook.tabs if all_tabs else [tab]
        entries = [(t, msg) for t in tabs for msg in t.view.message_model.all_messages()]
        if self.search is not None:
            self.search.close()
        self.search = SearchPopup(win.settings, entries, selection, parent=win)
        self.search.go_to_requested.connect(self._go_to)
        self.search.closed.connect(self._on_search_closed)
        self.search.show_near(win)
        self.search.focus_input()

    def open_mentions(self) -> None:
        """/mentions and View → Mentions: the highlight store, newest first."""
        win = self._win
        if win.highlights is None:
            return
        entries = [(tab, msg) for msg in win.highlights.messages()
                   for tab in win.notebook.tabs_for_message(msg)]
        if self.mentions is not None:
            self.mentions.close()
        self.mentions = MentionsPopup(win.settings, entries, parent=win)
        self.mentions.go_to_requested.connect(self._go_to)
        self.mentions.clear_requested.connect(self._on_mentions_clear)
        self.mentions.closed.connect(self._on_mentions_closed)
        self.mentions.show_near(win)

    def on_highlighted(self, msg: Message) -> None:
        """A new highlight: add it to the open mentions popup."""
        if self.mentions is None:
            return
        for tab in self._win.notebook.tabs_for_message(msg):
            self.mentions.append(tab, msg)

    def _go_to(self, tab: Tab, msg: Message) -> None:
        tab.scroll_to_message(msg.id)

    def _on_search_closed(self) -> None:
        self.search = None

    def _on_mentions_clear(self) -> None:
        if self._win.highlights is not None:
            self._win.highlights.clear()
        if self.mentions is not None:
            self.mentions.clear()

    def _on_mentions_closed(self) -> None:
        self.mentions = None
