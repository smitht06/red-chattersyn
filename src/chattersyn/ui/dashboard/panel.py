"""DashboardPanel: the frame of the Twitch dashboard — header (title, Detach,
✕) over a page: the three sections, or a message when there is no channel or
no account. Widgets only: no settings, no Twitch calls."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedLayout,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .activity_feed import ActivityFeedSection
from .quick_actions import QuickActionsSection
from .section import FoldSection
from .stream_info import StreamInfoSection

TITLE = "Twitch Dashboard"
PAGES = ("content", "no_channel", "no_account")


class DashboardPanel(QWidget):
    detach_clicked = Signal()
    hide_clicked = Signal()
    connect_clicked = Signal()
    folded_changed = Signal(list)  # titles of the folded sections

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.header_title = QLabel(TITLE, self)
        self.header_title.setTextFormat(Qt.TextFormat.PlainText)  # channel names are not markup
        font = self.header_title.font()
        font.setBold(True)
        self.header_title.setFont(font)
        self.detach_button = QPushButton("Detach", self)
        self.detach_button.clicked.connect(self.detach_clicked)
        self.hide_button = QToolButton(self)
        self.hide_button.setText("✕")
        self.hide_button.setAccessibleName("Hide")
        self.hide_button.setToolTip("Hide the dashboard")
        self.hide_button.clicked.connect(self.hide_clicked)
        header = QHBoxLayout()
        header.addWidget(self.header_title, 1)
        header.addWidget(self.detach_button)
        header.addWidget(self.hide_button)

        self._content = QWidget(self)
        self._sections_layout = QVBoxLayout(self._content)
        self._sections_layout.setContentsMargins(0, 0, 0, 0)
        self.stream_info = self._add_section(StreamInfoSection(), 0)
        self.quick_actions = self._add_section(QuickActionsSection(), 0)
        self.feed = self._add_section(ActivityFeedSection(), 1)
        # A folded feed gives the leftover height to a trailing spacer.
        self._sections_layout.addStretch(0)
        self._tail_index = self._sections_layout.count() - 1
        self.feed.fold_changed.connect(self._on_feed_folded)

        self._pages = QStackedLayout()
        self._pages.addWidget(self._content)
        self._pages.addWidget(self._message_page("This tab has no Twitch channel."))
        self._pages.addWidget(self._message_page(
            "Connect your Twitch account to use the dashboard.", link="Connect Twitch"))

        root = QVBoxLayout(self)
        root.addLayout(header)
        root.addLayout(self._pages, 1)

    # -- API -----------------------------------------------------------------------

    def set_title(self, channel: str) -> None:
        self.header_title.setText(f"{TITLE} — {channel}" if channel else TITLE)

    def set_detached(self, detached: bool) -> None:
        self.detach_button.setText("Attach" if detached else "Detach")

    def set_page(self, page: str) -> None:
        self._pages.setCurrentIndex(PAGES.index(page))

    def sections(self) -> list[FoldSection]:
        return [self.stream_info, self.quick_actions, self.feed]

    def folded_titles(self) -> list[str]:
        return [s.title for s in self.sections() if s.folded]

    def set_folded(self, names: list[str]) -> None:
        for section in self.sections():
            section.set_folded(section.title in names)

    # -- internals -----------------------------------------------------------------

    def _add_section(self, section: FoldSection, stretch: int) -> FoldSection:
        """Put `section` in the layout; later tasks build their own FoldSection
        subclasses and swap them in here."""
        section.fold_changed.connect(lambda _f: self.folded_changed.emit(self.folded_titles()))
        self._sections_layout.addWidget(section, stretch)
        return section

    def _on_feed_folded(self, folded: bool) -> None:
        self._sections_layout.setStretchFactor(self.feed, 0 if folded else 1)
        self._sections_layout.setStretch(self._tail_index, 1 if folded else 0)

    def _message_page(self, text: str, link: str = "") -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        label = QLabel(text, page)
        label.setWordWrap(True)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addStretch(1)
        layout.addWidget(label)
        if link:
            button = QPushButton(link, page)
            button.setFlat(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setStyleSheet("QPushButton { color: #4a9eff; text-decoration: underline; }")
            button.clicked.connect(self.connect_clicked)
            layout.addWidget(button, 0, Qt.AlignmentFlag.AlignCenter)
        layout.addStretch(2)
        return page
