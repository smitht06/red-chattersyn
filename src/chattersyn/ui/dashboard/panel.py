"""The Dashboard panel: its frame (header over the sections the current tab has),
the Activity feed section, and DashboardHost, the dock (or window) it lives in.
Widgets only: the controllers make the Twitch and YouTube calls."""

from __future__ import annotations

from PySide6.QtCore import QObject, QSettings, Qt, Signal
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDockWidget,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from chattersyn.services.twitch.dashboard import FeedEntry
from chattersyn.ui.message_delegate import format_timestamp
from chattersyn.ui.theme import platform_logo

from .section import FoldSection, StatusLine
from .twitch_section import QuickActionsSection, StreamInfoSection
from .youtube_section import YouTubeSection

EMPTY_TEXT = "No activity yet."
_ENTRY_ROLE = Qt.ItemDataRole.UserRole


class ActivityFeedSection(FoldSection):
    """The Activity feed: recent follows, subs, gifts, raids, cheers and YouTube events, newest first."""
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
        """Show `entries` (or the empty text), times in `ts_format`."""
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


TITLE = "Dashboard"


class DashboardPanel(QWidget):
    """The panel's frame: a header (title, Detach, ✕) over the sections the current tab has."""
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
        """The Detach button reads Attach while the panel has its own window."""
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
        """Every section, top to bottom."""
        return [self.stream_info, self.quick_actions, self.youtube, self.feed]

    def folded_titles(self) -> list[str]:
        """Titles of the folded sections."""
        return [s.title for s in self.sections() if s.folded]

    def set_folded(self, names: list[str]) -> None:
        """Fold the sections named in `names`, unfold the rest."""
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


FIRST_WIDTH = 320
MIN_WIDTH = 260
DETACHED_SIZE = (420, 700)


class DetachedWindow(QWidget):
    """The panel's own top-level window (no parent: not owned by the main window).
    The user closing it docks the panel again, unless the app is quitting."""

    def __init__(self, host: DashboardHost):
        super().__init__(None, Qt.WindowType.Window)
        self._host = host
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.panel_layout = layout

    def closeEvent(self, event) -> None:
        event.accept()
        self._host._on_window_closed()


class DashboardHost(QObject):
    """Shows and hides the panel, docked on the right or in its own window. Hidden
    by default; the dock cannot be closed, floated or moved by hand (the panel
    draws its own header with a ✕)."""

    shown_changed = Signal(bool)

    def __init__(self, win: QMainWindow, panel: DashboardPanel, qsettings: QSettings):
        super().__init__(win)
        self._win = win
        self._panel = panel
        self._qsettings = qsettings
        self._dock = QDockWidget("Dashboard", win)
        self._dock.setObjectName("twitch_dashboard")
        self._dock.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea)
        self._dock.setFeatures(QDockWidget.DockWidgetFeature.NoDockWidgetFeatures)
        self._dock.setTitleBarWidget(QWidget(self._dock))  # empty: no Qt title bar
        self._dock.setWidget(panel)
        win.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self._dock)
        self._shown = False
        self._detached = False
        self._quitting = False
        self._dock_width = FIRST_WIDTH
        self._shortcut: QShortcut | None = None
        self._window = DetachedWindow(self)
        win.destroyed.connect(self._window.deleteLater)  # parentless: would outlive the window
        panel.setMinimumWidth(MIN_WIDTH)
        self._dock.hide()
        panel.hide_clicked.connect(self.hide_panel)
        panel.detach_clicked.connect(self._toggle_detached)

    @property
    def dock(self) -> QDockWidget:
        """The dock widget the attached panel sits in."""
        return self._dock

    @property
    def panel(self) -> DashboardPanel:
        """The panel."""
        return self._panel

    @property
    def shown(self) -> bool:
        """True while the panel shows, attached or not."""
        return self._shown

    def toggle(self) -> None:
        """Show the panel, or hide it when it shows."""
        if self.shown:
            self.hide_panel()
        else:
            self.show_panel()

    def show_panel(self) -> None:
        """Show the panel."""
        self._set_shown(True)

    def hide_panel(self) -> None:
        """Hide the panel."""
        self._set_shown(False)

    @property
    def detached(self) -> bool:
        """True while the panel has its own window."""
        return self._detached

    @property
    def window(self) -> DetachedWindow:
        """The window the detached panel sits in."""
        return self._window

    def set_channel(self, channel: str) -> None:
        """The panel's title and the detached window's title follow the tab."""
        self._panel.set_title(channel)
        self._window.setWindowTitle(self._panel.header_title.text())

    def set_hotkey(self, sequence: str) -> None:
        """Bind the toggle hotkey inside the detached window (empty = none)."""
        if self._shortcut is not None:
            self._shortcut.setParent(None)
            self._shortcut.deleteLater()
            self._shortcut = None
        if sequence:
            self._shortcut = QShortcut(QKeySequence(sequence), self._window)
            self._shortcut.activated.connect(self.toggle)

    def quitting(self) -> None:
        """The app is closing: the detached window's next close is not an Attach."""
        self._quitting = True

    def detach(self) -> None:
        """Move the panel into its own window."""
        if self._detached:
            return
        if self._shown:
            self._remember_dock_width()
        self._detached = True
        self._dock.setWidget(None)
        self._window.panel_layout.addWidget(self._panel)
        self._panel.show()
        self._panel.set_detached(True)
        self._dock.hide()
        if self._shown:
            self._show_window()

    def attach(self) -> None:
        """Move the panel back into the dock."""
        if not self._detached:
            return
        self._detached = False
        self._qsettings.setValue("dashboard/window_geometry", self._window.saveGeometry())
        self._window.hide()
        self._window.panel_layout.removeWidget(self._panel)
        self._dock.setWidget(self._panel)
        self._panel.set_detached(False)
        if self._shown:
            self._show_dock()
        else:
            self._dock.hide()

    def save(self) -> None:
        """Remember shown, detached, sizes and folded sections for the next start."""
        q = self._qsettings
        q.setValue("dashboard/shown", self._shown)
        q.setValue("dashboard/detached", self._detached)
        if self._detached:
            q.setValue("dashboard/window_geometry", self._window.saveGeometry())
        else:
            if self._shown:
                self._remember_dock_width()
        q.setValue("dashboard/dock_width", self._dock_width)
        q.setValue("dashboard/folded", self._panel.folded_titles())

    def apply_saved_state(self) -> None:
        """Apply the saved `dashboard/*` keys; they win over the window's
        restoreState() (which records the dock's visibility). Call it right
        after the window state is restored."""
        q = self._qsettings
        width = q.value("dashboard/dock_width", FIRST_WIDTH, type=int)
        self._dock_width = max(MIN_WIDTH, width)
        folded = q.value("dashboard/folded", [])
        if isinstance(folded, str):
            folded = [folded]
        self._panel.blockSignals(True)  # set_folded emits once per section
        try:
            self._panel.set_folded(list(folded or []))
        finally:
            self._panel.blockSignals(False)
        geometry = q.value("dashboard/window_geometry")
        if geometry is not None:
            self._window.restoreGeometry(geometry)
        else:
            self._window.resize(*DETACHED_SIZE)
        if q.value("dashboard/detached", False, type=bool):
            self.detach()
        shown = q.value("dashboard/shown", False, type=bool)
        changed = shown != self._shown
        self._shown = shown
        self._apply_visibility()
        if changed:
            self.shown_changed.emit(shown)

    # -- internals -----------------------------------------------------------------

    def _toggle_detached(self) -> None:
        if self._detached:
            self.attach()
        else:
            self.detach()

    def _on_window_closed(self) -> None:
        if self._quitting or not self._detached:
            return
        self.attach()

    def _remember_dock_width(self) -> None:
        if not self._detached and self._dock.isVisible():
            self._dock_width = max(MIN_WIDTH, self._dock.width())

    def _show_dock(self) -> None:
        self._dock.show()
        self._win.resizeDocks([self._dock], [self._dock_width], Qt.Orientation.Horizontal)

    def _show_window(self) -> None:
        self._window.show()
        self._window.raise_()

    def _apply_visibility(self) -> None:
        if self._detached:
            self._dock.hide()
            self._window.setVisible(self._shown)
        else:
            self._window.hide()
            if self._shown:
                self._show_dock()
            else:
                self._dock.hide()

    def _set_shown(self, shown: bool) -> None:
        if shown == self._shown:
            return
        if not shown:
            self._remember_dock_width()
        self._shown = shown
        self._apply_visibility()
        self.shown_changed.emit(shown)
