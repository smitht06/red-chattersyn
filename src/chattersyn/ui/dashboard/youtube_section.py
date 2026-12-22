"""The Dashboard's YouTube section: the tab's stream facts and, on the user's own stream,
the title and category to edit. Widgets only: the YouTube dashboard controller makes the
calls and decides what is editable."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from chattersyn.services.twitch.dashboard import format_uptime
from chattersyn.services.youtube.service import likes_text

from .section import FoldSection, StatusLine

TITLE_LABEL = "Title"
CATEGORY_LABEL = "Category"
_LINK_STYLE = "QPushButton { color: #4a9eff; text-decoration: underline; }"


def _now() -> datetime:
    return datetime.now(UTC)


def _count(n: int, word: str) -> str:
    return f"{n:,} {word}" if n == 1 else f"{n:,} {word}s"


class YouTubeSection(FoldSection):
    """The Dashboard's YouTube section: the tab's stream facts and, on the own stream, title and category editing."""
    save_requested = Signal()
    connect_clicked = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__("YouTube", parent)
        self.clock: Callable[[], datetime] = _now
        self._started_at = ""
        self._values = {"title": "", "category": ""}  # category = YouTube category id
        self._edited: set[str] = set()
        self._editable = False
        self._categories: list[tuple[str, str]] | None = None

        self.channel_label = QLabel(self.body)
        self.channel_label.setTextFormat(Qt.TextFormat.PlainText)
        font = self.channel_label.font()
        font.setBold(True)
        self.channel_label.setFont(font)
        self.state_label = QLabel(self.body)
        self.viewers_label = QLabel(self.body)
        self.uptime_label = QLabel(self.body)
        self.likes_label = QLabel(self.body)
        facts = QHBoxLayout()
        for label in (self.state_label, self.viewers_label, self.uptime_label,
                      self.likes_label):
            facts.addWidget(label)
        facts.addStretch(1)
        self.subscribers_label = QLabel(self.body)
        self.connect_button = QPushButton("Connect YouTube", self.body)
        self.connect_button.setFlat(True)
        self.connect_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.connect_button.setStyleSheet(_LINK_STYLE)

        self.title_caption = QLabel(TITLE_LABEL, self.body)
        self.title_label = QLabel(self.body)  # the title when it cannot be edited
        self.title_label.setTextFormat(Qt.TextFormat.PlainText)
        self.title_label.setWordWrap(True)
        self.title_edit = QLineEdit(self.body)
        self.category_caption = QLabel(CATEGORY_LABEL, self.body)
        self.category_combo = QComboBox(self.body)
        self.save_button = QPushButton("Save", self.body)
        self.revert_button = QPushButton("Revert", self.body)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.revert_button)
        buttons.addWidget(self.save_button)
        self.status = StatusLine(self.body)

        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.channel_label)
        layout.addLayout(facts)
        layout.addWidget(self.subscribers_label)
        layout.addWidget(self.connect_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.title_caption)
        layout.addWidget(self.title_label)
        layout.addWidget(self.title_edit)
        layout.addWidget(self.category_caption)
        layout.addWidget(self.category_combo)
        layout.addLayout(buttons)
        layout.addWidget(self.status)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

        self.title_edit.textEdited.connect(lambda _t: self._mark("title"))
        self.category_combo.activated.connect(lambda _i: self._mark("category"))
        self.title_edit.returnPressed.connect(self.save_requested)
        self.save_button.clicked.connect(self.save_requested)
        self.revert_button.clicked.connect(self.clear_edits)
        self.connect_button.clicked.connect(self.connect_clicked)

        self.set_channel("")
        self.set_live(False, None, None, None)
        self.set_state_text("")
        self.set_subscribers("")
        self.set_connect(False)
        self._refresh()

    # -- stream facts ----------------------------------------------------------------

    def set_channel(self, name: str) -> None:
        """Show the channel name ("" hides it)."""
        self.channel_label.setText(name)
        self.channel_label.setVisible(bool(name))

    def set_live(self, live: bool, started_at: datetime | None, viewers: int | None,
                 likes: int | None) -> None:
        """Live: "Live", viewers, uptime (ticking) and likes when known."""
        self._started_at = started_at.isoformat() if (live and started_at) else ""
        if live:
            self.state_label.setText("Live")
            self.state_label.show()
        self.viewers_label.setVisible(live and viewers is not None)
        if viewers is not None:
            self.viewers_label.setText(_count(viewers, "viewer"))
        self.likes_label.setVisible(live and likes is not None)
        self.likes_label.setText(likes_text(likes))
        self.uptime_label.setVisible(bool(self._started_at))
        if self._started_at:
            self._tick()
            self._timer.start()
        else:
            self._timer.stop()

    def set_state_text(self, text: str) -> None:
        """A not-live state ("Offline", "Checking…"); "" hides the line."""
        self.state_label.setText(text)
        self.state_label.setVisible(bool(text))

    def set_subscribers(self, text: str) -> None:
        """Show the subscriber count text ("" hides it)."""
        self.subscribers_label.setText(text)
        self.subscribers_label.setVisible(bool(text))

    def set_connect(self, shown: bool) -> None:
        """Show or hide the Connect YouTube button."""
        self.connect_button.setVisible(shown)

    def stop(self) -> None:
        """Stop the uptime timer."""
        self._timer.stop()

    def _tick(self) -> None:
        self.uptime_label.setText(format_uptime(self._started_at, self.clock()))

    # -- title and category ------------------------------------------------------------

    def set_values(self, title: str, category_id: str) -> None:
        """The stream's current values; edited fields keep the user's text."""
        self._values = {"title": title, "category": category_id}
        if "title" not in self._edited:
            self.title_edit.setText(title)
        if "category" not in self._edited:
            self._select_category(category_id)
        self._refresh()

    def values(self) -> tuple[str, str]:
        """The stream's last known (title, category id), not the edit boxes."""
        return self._values["title"], self._values["category"]

    def set_editable(self, editable: bool) -> None:
        """Allow title and category edits (the user's own stream only)."""
        self._editable = editable
        self._refresh()

    def set_categories(self, items: list[tuple[str, str]] | None) -> None:
        """(id, name) pairs YouTube lets videos use; None = not read yet. The same
        list again changes nothing: an open list stays open."""
        new = list(items) if items is not None else None
        if new == self._categories:
            return
        self._categories = new
        chosen = self.category_combo.currentData() if "category" in self._edited else None
        self.category_combo.clear()
        for category_id, name in self._categories or []:
            self.category_combo.addItem(name, category_id)
        self._select_category(chosen or self._values["category"])
        self._refresh()

    def edits(self) -> tuple[str | None, str | None]:
        """(title, category id) of the edited fields, None for unedited ones."""
        title = self.title_edit.text() if "title" in self._edited else None
        category = self.category_combo.currentData() if "category" in self._edited else None
        return title, category

    def set_edits(self, title: str | None, category_id: str | None) -> None:
        """Put back unsaved edits (None leaves that field as it is)."""
        if title is not None:
            self.title_edit.setText(title)
            self._edited.add("title")
        if category_id is not None and self._select_category(category_id):
            self._edited.add("category")
        self._refresh()

    def edited_fields(self) -> set[str]:
        """Which of "title" and "category" the user has changed."""
        return set(self._edited)

    def clear_edits(self) -> None:
        """Revert: drop the edits and show the stream's current values."""
        self._edited.clear()
        self.title_edit.setText(self._values["title"])
        self._select_category(self._values["category"])
        self._refresh()

    # -- internals -----------------------------------------------------------------------

    def _select_category(self, category_id: str) -> bool:
        """Select `category_id`; an unknown id (or no list) leaves the field empty."""
        index = self.category_combo.findData(category_id) if category_id else -1
        self.category_combo.setCurrentIndex(index)
        return index >= 0

    def _mark(self, field: str) -> None:
        self._edited.add(field)
        self._refresh()

    def _refresh(self) -> None:
        editable = self._editable
        has_title = bool(self._values["title"])
        self.title_caption.setVisible(editable or has_title)
        self.title_label.setText(self._values["title"])
        self.title_label.setVisible(not editable and has_title)
        self.title_edit.setVisible(editable)
        for widget in (self.category_caption, self.category_combo, self.save_button,
                       self.revert_button):
            widget.setVisible(editable)
        # No list, or the video's category not in it: empty and locked.
        self.category_combo.setEnabled(self.category_combo.currentIndex() >= 0)
        self.title_caption.setText(
            TITLE_LABEL + (" (edited)" if "title" in self._edited else ""))
        self.category_caption.setText(
            CATEGORY_LABEL + (" (edited)" if "category" in self._edited else ""))
