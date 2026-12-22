"""TabHeader: pair summary (Twitch channel + YouTube stream), status and
per-platform send-toggle chips [Tw✓][Yt✓]."""

from __future__ import annotations

import html

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from ..config import Settings
from ..models import Platform
from .theme import platform_logo

VIEWER_LOGO_SIZE = 14
_PLATFORM_NAMES = {Platform.TWITCH: "Twitch", Platform.YOUTUBE: "YouTube"}

TWITCH_DOT = '<span style="color:#9146ff">●</span>'
YOUTUBE_DOT = '<span style="color:#e62117">●</span>'
GRAY_DOT = '<span style="color:#666666">●</span>'

_CHIP_ON = """
QPushButton { background: #2d2d2d; color: #dddddd; border: 1px solid #555555;
              border-radius: 8px; padding: 1px 8px; font-size: 9pt; }
"""
_CHIP_OFF = """
QPushButton { background: #232323; color: #6a6a6a; border: 1px solid #333333;
              border-radius: 8px; padding: 1px 8px; font-size: 9pt; }
"""


class ShrinkableLabel(QLabel):
    """QLabel whose text never sets a minimum width, so a long channel name
    or stream title can't stop the window being resized small. When there
    isn't room the text clips at the widget edge (no ellipsis)."""

    def minimumSizeHint(self) -> QSize:
        # Width 0 lets the layout shrink the label — and so the window —
        # below the full-title width; the height keeps the single text line.
        return QSize(0, super().minimumSizeHint().height())


def format_viewers(count: int) -> str:
    """Compact count for the header: 987, 1,234, 12.3K, 123K, 1.2M."""
    if count < 10_000:
        return f"{count:,}"
    if count < 100_000:
        return f"{count / 1000:.1f}K"
    if count < 1_000_000:
        return f"{count // 1000}K"
    return f"{count / 1_000_000:.1f}M"


class ViewerCount(QWidget):
    """[platform logo] 1,234 — one platform's live viewer count. Not
    shrinkable (unlike the status label), so it stays visible however long
    the title or narrow the window."""

    def __init__(self, platform: Platform, parent=None):
        super().__init__(parent)
        self.platform = platform
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self._logo = QLabel(self)
        self._logo.setFixedSize(VIEWER_LOGO_SIZE, VIEWER_LOGO_SIZE)
        self._count = QLabel(self)
        self._count.setStyleSheet("color: #dddddd; font-size: 9pt; font-weight: bold;")
        layout.addWidget(self._logo)
        layout.addWidget(self._count)
        self._logo_dpr = 0.0
        self.set_count(None)

    def set_count(self, count: int | None) -> None:
        """Live viewer count, or None when not live (shows a gray dash)."""
        name = _PLATFORM_NAMES[self.platform]
        if count is None:
            self._count.setText("—")
            self._count.setStyleSheet("color: #6a6a6a; font-size: 9pt; font-weight: bold;")
            self.setToolTip(f"Not live on {name}")
        else:
            self._count.setText(format_viewers(count))
            self._count.setStyleSheet("color: #dddddd; font-size: 9pt; font-weight: bold;")
            self.setToolTip(f"{count:,} viewer{'s' if count != 1 else ''} on {name}")

    def count_text(self) -> str:
        """The shown count."""
        return self._count.text()

    def showEvent(self, event) -> None:  # noqa: N802 — Qt override
        # Render the logo for the screen it actually lands on (HiDPI-crisp).
        dpr = self.devicePixelRatioF()
        if dpr != self._logo_dpr:
            self._logo_dpr = dpr
            self._logo.setPixmap(platform_logo(self.platform, VIEWER_LOGO_SIZE, dpr))
        super().showEvent(event)


class TabHeader(QWidget):
    """The bar above a tab's chat: channel names, live dots, send chips, viewers and chat modes."""
    send_toggle_changed = Signal(str, bool)  # platform, enabled
    side_by_side_toggled = Signal(bool)  # split Twitch | YouTube into two panes
    dashboard_clicked = Signal()  # the Twitch dashboard button was pressed

    def __init__(self, settings: Settings, twitch_channel: str = "", youtube_title: str = "", parent=None):
        super().__init__(parent)
        self._settings = settings
        self.setObjectName("tabHeader")
        self.setStyleSheet("QWidget#tabHeader { background: #232323; border-bottom: 1px solid #141414; }")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 10, 4)
        layout.setSpacing(10)

        self._twitch_label = ShrinkableLabel(self)
        self._twitch_label.setTextFormat(Qt.TextFormat.RichText)

        self._youtube_label = ShrinkableLabel(self)
        self._youtube_label.setTextFormat(Qt.TextFormat.RichText)

        self._twitch_chip = QPushButton("Tw ✓", self)
        self._twitch_chip.setCheckable(True)
        self._twitch_chip.setChecked(True)
        self._twitch_chip.setToolTip("Send to Twitch (toggle)")
        self._twitch_chip.setStyleSheet(_CHIP_ON)
        self._twitch_chip.toggled.connect(
            lambda on: self._on_chip("twitch", on))

        self._youtube_chip = QPushButton("Yt ✓", self)
        self._youtube_chip.setCheckable(True)
        self._youtube_chip.setChecked(True)
        self._youtube_chip.setToolTip("Send to YouTube (toggle)")
        self._youtube_chip.setStyleSheet(_CHIP_ON)
        self._youtube_chip.toggled.connect(
            lambda on: self._on_chip("youtube", on))
        # Programmatic send block (quota exhausted / auth required): the
        # chip is unchecked + disabled; unblocking restores the user's
        # pre-block preference instead of forcing the toggle back on.
        self._youtube_blocked = False
        self._youtube_pre_block = True
        self._youtube_block_reason = ""

        self._status_label = ShrinkableLabel("", self)
        self._status_label.setStyleSheet("color: #8a8a8a; font-size: 9pt;")

        # Chat-mode indicator (ROOMSTATE-driven: slow/subs-only/…).
        self._modes_label = ShrinkableLabel("", self)
        self._modes_label.setStyleSheet("color: #a0a0c0; font-size: 8.5pt;")
        self._modes_label.hide()


        self._sbs_button = QPushButton("⇶", self)
        self._sbs_button.setCheckable(True)
        self._sbs_button.setToolTip("Side-by-side — Twitch | YouTube")
        self._sbs_button.setAccessibleName("Side by side")
        self._sbs_button.setStyleSheet(_CHIP_OFF)
        self._sbs_button.toggled.connect(self._on_sbs_toggled)

        self.dashboard_button = QPushButton("▤", self)
        self.dashboard_button.setCheckable(True)
        self.dashboard_button.setAccessibleName("Dashboard")
        self.dashboard_button.setStyleSheet(_CHIP_OFF)
        self.dashboard_button.clicked.connect(lambda _checked=False: self.dashboard_clicked.emit())

        # Per-platform live viewer counts (Stream tabs; hidden elsewhere).
        self._viewers_box = QWidget(self)
        viewers_layout = QHBoxLayout(self._viewers_box)
        viewers_layout.setContentsMargins(0, 0, 0, 0)
        viewers_layout.setSpacing(10)
        self._viewers = {platform: ViewerCount(platform, self._viewers_box)
                         for platform in (Platform.TWITCH, Platform.YOUTUBE)}
        for item in self._viewers.values():
            viewers_layout.addWidget(item)
        self._viewers_box.hide()

        layout.addWidget(self._twitch_label)
        layout.addWidget(self._youtube_label)
        layout.addWidget(self._modes_label)
        layout.addStretch(1)
        layout.addWidget(self._viewers_box)
        layout.addWidget(self._sbs_button)
        layout.addWidget(self._twitch_chip)
        layout.addWidget(self._youtube_chip)
        layout.addWidget(self._status_label)
        layout.addWidget(self.dashboard_button)

        self.set_twitch(twitch_channel, live=False)
        self.set_youtube(youtube_title, live=False)
        self.refresh_dashboard_tooltip()

    # -- API ----------------------------------------------------------------------

    def set_twitch(self, channel: str, live: bool = False) -> None:
        """Show the Twitch channel and whether it's live."""
        dot = TWITCH_DOT if live else GRAY_DOT
        name = html.escape(channel or "—")  # shown as written, never as markup
        self._twitch_label.setText(f'{dot} Twitch: <b>{name}</b>')

    def set_youtube(self, title: str, live: bool = False) -> None:
        """Show the YouTube title and whether it's live."""
        dot = YOUTUBE_DOT if live else GRAY_DOT
        label = html.escape(title or "—")
        self._youtube_label.setText(f"{dot} YouTube: <i>{label}</i>")

    def set_status(self, text: str) -> None:
        """Set the status text."""
        self._status_label.setText(text)

    def show_viewer_counts(self, visible: bool) -> None:
        """Show or hide the viewer counts."""
        self._viewers_box.setVisible(visible)

    def viewer_counts_visible(self) -> bool:
        """Whether the viewer counts show."""
        return not self._viewers_box.isHidden()

    def set_viewer_count(self, platform: Platform, count: int | None) -> None:
        """Live viewers for `platform`; None = not live / unknown."""
        self._viewers[platform].set_count(count)

    def viewer_count_text(self, platform: Platform) -> str:
        """The viewer count shown for `platform`."""
        return self._viewers[platform].count_text()

    def set_chat_modes(self, text: str) -> None:
        """Compact ROOMSTATE summary ("slow 30s · subs-only") next to the
        channel labels; empty text hides it. Twitch only: YouTube's chat
        reports no chat modes."""
        self._modes_label.setText(text)
        self._modes_label.setVisible(bool(text))

    def twitch_enabled(self) -> bool:
        """Whether sending to Twitch is on."""
        return self._twitch_chip.isChecked()

    def youtube_enabled(self) -> bool:
        """Whether sending to YouTube is on."""
        return self._youtube_chip.isChecked()

    def set_youtube_send_enabled(self, enabled: bool, reason: str = "") -> None:
        """Block/unblock the YouTube send chip. A blocked chip is unchecked
        and disabled with the reason as tooltip; unblocking restores the
        pre-block checked state."""
        chip = self._youtube_chip
        if not enabled:
            if not self._youtube_blocked:
                self._youtube_pre_block = chip.isChecked()
            self._youtube_blocked = True
            self._youtube_block_reason = reason
            chip.setChecked(False)  # toggled -> "Yt ✗" style + send limit sync
            chip.setEnabled(False)
            chip.setToolTip(reason or "YouTube send unavailable")
        else:
            self._youtube_blocked = False
            self._youtube_block_reason = ""
            chip.setEnabled(True)
            chip.setChecked(self._youtube_pre_block)
            chip.setToolTip("Send to YouTube (toggle)")

    def youtube_send_blocked(self) -> bool:
        """Whether YouTube sending is blocked (quota or sign-in)."""
        return self._youtube_blocked

    def _on_chip(self, platform: str, checked: bool) -> None:
        chip = self._twitch_chip if platform == "twitch" else self._youtube_chip
        chip.setText(f"{'Tw' if platform == 'twitch' else 'Yt'} {'✓' if checked else '✗'}")
        chip.setStyleSheet(_CHIP_ON if checked else _CHIP_OFF)
        self.send_toggle_changed.emit(platform, checked)

    def set_dashboard_shown(self, shown: bool) -> None:
        """Highlight the dashboard button while the panel is shown (no signal)."""
        self.dashboard_button.setChecked(bool(shown))
        self.dashboard_button.setStyleSheet(_CHIP_ON if shown else _CHIP_OFF)

    def refresh_dashboard_tooltip(self) -> None:
        """Tooltip with the current hotkey (call again after a rebind). The
        button works on every tab: each has a Twitch channel or a YouTube chat."""
        key = self._settings.get("hotkeys.toggle_dashboard") or ""
        self.dashboard_button.setToolTip(f"Dashboard ({key})" if key else "Dashboard")

    def set_side_by_side(self, enabled: bool) -> None:
        """Reflect a programmatic side-by-side state (restore) without
        re-emitting the toggle, which would trigger a save loop in main_window."""
        self._sbs_button.blockSignals(True)
        self._sbs_button.setChecked(bool(enabled))
        self._sbs_button.blockSignals(False)
        self._update_sbs_style()

    def _on_sbs_toggled(self, checked: bool) -> None:
        self._update_sbs_style()
        self.side_by_side_toggled.emit(checked)

    def _update_sbs_style(self) -> None:
        self._sbs_button.setStyleSheet(_CHIP_ON if self._sbs_button.isChecked() else _CHIP_OFF)
