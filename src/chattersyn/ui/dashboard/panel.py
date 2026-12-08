"""DashboardPanel: the frame of the dashboard — header (title, Detach, ✕)
over the sections the current tab has (set_layout). Widgets only: no
settings, no Twitch or YouTube calls."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .activity_feed import ActivityFeedSection
from .quick_actions import QuickActionsSection
from .section import FoldSection
from .stream_info import StreamInfoSection
from .youtube_section import YouTubeSection

TITLE = "Dashboard"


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
        # Without a Twitch account this line stands where the Twitch sections go.
        self.twitch_connect = self._connect_line(
            "Connect your Twitch account to use the Twitch sections.", "Connect Twitch")
        self._sections_layout.addWidget(self.twitch_connect)
        self.twitch_connect.hide()
        self.stream_info = self._add_section(StreamInfoSection(), 0)
        self.quick_actions = self._add_section(QuickActionsSection(), 0)
        self.youtube = self._add_section(YouTubeSection(), 0)
        self.feed = self._add_section(ActivityFeedSection(), 1)
        # A folded feed gives the leftover height to a trailing spacer.
        self._sections_layout.addStretch(0)
        self._tail_index = self._sections_layout.count() - 1
        self.feed.fold_changed.connect(self._on_feed_folded)

        root = QVBoxLayout(self)
        root.addLayout(header)
        root.addWidget(self._content, 1)

    # -- API -----------------------------------------------------------------------

    def set_title(self, name: str) -> None:
        """Header "Dashboard — <name>": the tab's Twitch channel, or its YouTube
        channel's name on a YouTube-only tab ("" while none is known)."""
        self.header_title.setText(f"{TITLE} — {name}" if name else TITLE)

    def set_detached(self, detached: bool) -> None:
        self.detach_button.setText("Attach" if detached else "Detach")

    def set_layout(self, *, twitch: bool, youtube: bool, twitch_connect: bool) -> None:
        """Show the sections the current tab has: Stream info and Quick actions
        for a Twitch channel (or the Connect Twitch line without an account),
        the YouTube section for a YouTube chat, the Activity feed always."""
        self.twitch_connect.setVisible(twitch and twitch_connect)
        for section in (self.stream_info, self.quick_actions):
            section.setVisible(twitch and not twitch_connect)
        self.youtube.setVisible(youtube)
        self.feed.show()

    def sections(self) -> list[FoldSection]:
        return [self.stream_info, self.quick_actions, self.youtube, self.feed]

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

    def _connect_line(self, text: str, link: str) -> QWidget:
        line = QWidget(self._content)
        layout = QVBoxLayout(line)
        layout.setContentsMargins(0, 4, 0, 4)
        label = QLabel(text, line)
        label.setWordWrap(True)
        button = QPushButton(link, line)
        button.setFlat(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setStyleSheet("QPushButton { color: #4a9eff; text-decoration: underline; }")
        button.clicked.connect(self.connect_clicked)
        layout.addWidget(label)
        layout.addWidget(button, 0, Qt.AlignmentFlag.AlignLeft)
        return line
