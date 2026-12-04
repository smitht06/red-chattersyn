"""Stream info section of the Twitch dashboard: live state, viewers, uptime,
followers, and the editable title and category. Widgets only: the controller
does the Twitch calls."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from PySide6.QtCore import QStringListModel, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCompleter,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from chattersyn.services.twitch.dashboard import Access, format_uptime

from .section import FoldSection, StatusLine

TITLE_LABEL = "Title"
CATEGORY_LABEL = "Category"


def _now() -> datetime:
    return datetime.now(UTC)


class StreamInfoSection(FoldSection):
    save_requested = Signal()
    category_typed = Signal(str)
    grant_clicked = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__("Stream info", parent)
        self.clock: Callable[[], datetime] = _now
        self._started_at = ""
        self._values = {"title": "", "category": ""}
        self._edited: set[str] = set()
        self._picked_id: str | None = None
        self._suggestions: dict[str, str] = {}
        self._grant_scopes = ("", "")

        self.state_label = QLabel("Offline", self.body)
        font = self.state_label.font()
        font.setBold(True)
        self.state_label.setFont(font)
        self.viewers_label = QLabel(self.body)
        self.uptime_label = QLabel(self.body)
        self.followers_label = QLabel(self.body)
        self.viewers_label.hide()
        self.uptime_label.hide()
        self.followers_label.hide()
        facts = QHBoxLayout()
        for label in (self.state_label, self.viewers_label, self.uptime_label):
            facts.addWidget(label)
        facts.addStretch(1)

        self.title_caption = QLabel(TITLE_LABEL, self.body)
        self.title_edit = QLineEdit(self.body)
        self.category_caption = QLabel(CATEGORY_LABEL, self.body)
        self.category_edit = QLineEdit(self.body)
        self._model = QStringListModel(self)
        self._completer = QCompleter(self._model, self)
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.category_edit.setCompleter(self._completer)

        self.grant_button = QPushButton("Grant permission", self.body)
        self.grant_button.setFlat(True)
        self.grant_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.grant_button.setStyleSheet(
            "QPushButton { color: #4a9eff; text-decoration: underline; }")
        self.grant_button.hide()
        self.save_button = QPushButton("Save", self.body)
        self.revert_button = QPushButton("Revert", self.body)
        buttons = QHBoxLayout()
        buttons.addWidget(self.grant_button)
        buttons.addStretch(1)
        buttons.addWidget(self.revert_button)
        buttons.addWidget(self.save_button)
        self.status = StatusLine(self.body)

        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(facts)
        layout.addWidget(self.followers_label)
        layout.addWidget(self.title_caption)
        layout.addWidget(self.title_edit)
        layout.addWidget(self.category_caption)
        layout.addWidget(self.category_edit)
        layout.addLayout(buttons)
        layout.addWidget(self.status)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

        self.title_edit.textEdited.connect(lambda _t: self._mark("title"))
        self.category_edit.textEdited.connect(self._category_edited)
        self._completer.activated.connect(self._picked)
        self.title_edit.returnPressed.connect(self.save_requested)
        self.category_edit.returnPressed.connect(self.save_requested)
        self.save_button.clicked.connect(self.save_requested)
        self.revert_button.clicked.connect(self.clear_edits)
        self.grant_button.clicked.connect(self._grant)
        self._refresh()

    # -- live facts ----------------------------------------------------------------

    def set_live(self, started_at: str | None, viewers: int | None) -> None:
        live = bool(started_at)
        self._started_at = started_at or ""
        self.state_label.setText("Live" if live else "Offline")
        self.viewers_label.setVisible(live and viewers is not None)
        if viewers is not None:
            self.viewers_label.setText(f"{viewers:,} viewer" + ("" if viewers == 1 else "s"))
        self.uptime_label.setVisible(live)
        if live:
            self._tick()
            self._timer.start()
        else:
            self._timer.stop()

    def set_followers(self, count: int | None) -> None:
        self.followers_label.setVisible(count is not None)
        if count is not None:
            self.followers_label.setText(f"{count:,} follower" + ("" if count == 1 else "s"))

    def stop(self) -> None:
        self._timer.stop()

    def _tick(self) -> None:
        self.uptime_label.setText(format_uptime(self._started_at, self.clock()))

    # -- values and edits ------------------------------------------------------------

    def set_channel_values(self, title: str, category: str) -> None:
        self._values = {"title": title, "category": category}
        for field in ("title", "category"):
            if field not in self._edited:
                self._edit(field).setText(self._values[field])

    def values(self) -> tuple[str, str]:
        """The channel's last known (title, category), not the edit boxes."""
        return self._values["title"], self._values["category"]

    def edited_fields(self) -> set[str]:
        return set(self._edited)

    def edits(self) -> tuple[str | None, str | None, str | None]:
        title = self.title_edit.text() if "title" in self._edited else None
        category = self.category_edit.text() if "category" in self._edited else None
        return title, category, self._picked_id if category is not None else None

    def set_edits(self, title: str | None, category: str | None,
                  category_id: str | None) -> None:
        if title is not None:
            self.title_edit.setText(title)
            self._edited.add("title")
        if category is not None:
            self.category_edit.setText(category)
            self._edited.add("category")
            self._picked_id = category_id
        self._refresh()

    def clear_edits(self) -> None:
        self._edited.clear()
        self._picked_id = None
        for field in ("title", "category"):
            self._edit(field).setText(self._values[field])
        self._refresh()

    def set_suggestions(self, results: list[dict]) -> None:
        self._suggestions = {str(r.get("name", "")): str(r.get("id", "")) for r in results}
        self._model.setStringList(list(self._suggestions))
        if self._suggestions and self.category_edit.hasFocus():
            self._completer.complete()

    def suggestion_names(self) -> list[str]:
        return self._model.stringList()

    def set_access(self, title: Access, category: Access) -> None:
        for edit, access in ((self.title_edit, title), (self.category_edit, category)):
            edit.setEnabled(access.usable)
            edit.setToolTip("" if access.usable else access.tooltip)
        for button in (self.save_button, self.revert_button):
            button.setEnabled(title.usable or category.usable)
        self._grant_scopes = (title.grant_scope, category.grant_scope)
        self.grant_button.setVisible(any(self._grant_scopes))

    # -- internals -----------------------------------------------------------------

    def _edit(self, field: str) -> QLineEdit:
        return self.title_edit if field == "title" else self.category_edit

    def _mark(self, field: str) -> None:
        self._edited.add(field)
        self._refresh()

    def _category_edited(self, text: str) -> None:
        self._picked_id = None
        self._mark("category")
        self.category_typed.emit(text)

    def _picked(self, name: str) -> None:
        self.category_edit.setText(name)
        self._picked_id = self._suggestions.get(name)
        self._mark("category")

    def _grant(self) -> None:
        scope = next((s for s in self._grant_scopes if s), "")
        self.grant_clicked.emit(scope)

    def _refresh(self) -> None:
        self.title_caption.setText(
            TITLE_LABEL + (" (edited)" if "title" in self._edited else ""))
        self.category_caption.setText(
            CATEGORY_LABEL + (" (edited)" if "category" in self._edited else ""))
