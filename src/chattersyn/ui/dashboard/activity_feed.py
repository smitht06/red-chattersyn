"""Activity feed section of the Twitch dashboard: the channel's recent
follows, subs, gifts, raids and cheers, newest first. Widgets only: the
controller supplies the entries and handles a click on a name."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget

from chattersyn.services.twitch.dashboard import FeedEntry
from chattersyn.ui.message_delegate import format_timestamp
from chattersyn.ui.platform_logos import platform_logo

from .section import FoldSection, StatusLine

EMPTY_TEXT = "No activity yet."
_ENTRY_ROLE = Qt.ItemDataRole.UserRole


class ActivityFeedSection(FoldSection):
    entry_clicked = Signal(object)  # the FeedEntry; never for an anonymous entry
    grant_clicked = Signal(str)  # the missing permission (EventSub events)
    failure_dismissed = Signal()  # the failure line's ✕ was clicked

    def __init__(self, parent: QWidget | None = None):
        super().__init__("Activity feed", parent)
        self._grant_scope = ""
        self.list = QListWidget(self.body)
        self.list.setWordWrap(True)
        self.list.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.list.itemClicked.connect(self._on_clicked)
        self.grant_button = QPushButton("Grant permission", self.body)
        self.grant_button.setFlat(True)
        self.grant_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.grant_button.setStyleSheet(
            "QPushButton { color: #4a9eff; text-decoration: underline; }")
        self.grant_button.clicked.connect(lambda: self.grant_clicked.emit(self._grant_scope))
        self.grant_button.hide()
        self.status = StatusLine(self.body)
        self.status.dismiss_button.clicked.connect(self.failure_dismissed.emit)
        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.grant_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.status)
        layout.addWidget(self.list)
        self.set_entries([], "HH:mm:ss")

    def set_grant(self, scope: str) -> None:
        """Show "Grant permission" for `scope` ("" hides it)."""
        self._grant_scope = scope
        self.grant_button.setVisible(bool(scope))

    def set_entries(self, entries: list[FeedEntry], ts_format: str) -> None:
        self.list.clear()
        if not entries:
            item = QListWidgetItem(EMPTY_TEXT)
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(item)
            return
        for entry in entries:
            who = f"{entry.name} " if entry.name else ""  # hype trains have no user
            item = QListWidgetItem(
                f"{format_timestamp(entry.ts, ts_format)}  {who}{entry.text}")
            item.setData(_ENTRY_ROLE, entry)
            logo = platform_logo(entry.platform, 16, self.devicePixelRatioF())
            if logo is not None:
                item.setIcon(QIcon(logo))
            self.list.addItem(item)

    def _on_clicked(self, item: QListWidgetItem) -> None:
        entry = item.data(_ENTRY_ROLE)
        if isinstance(entry, FeedEntry) and entry.login:
            self.entry_clicked.emit(entry)
