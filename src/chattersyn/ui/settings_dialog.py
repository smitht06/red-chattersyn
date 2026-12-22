"""Settings dialog: a page list on the left, the chosen page on the right.

The dialog edits a copy of the settings and writes everything back in accept():
`settings.set_batch` (which saves settings.json) plus commands.json. MainWindow
applies the rest (theme, scale, hotkeys, reloaded parts) after exec() returns.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import config, edition, version
from ..config import Settings, diagnostics_dir, notices_path
from ..services.commands import load_user_commands, save_user_commands
from ..services.logger import YOUTUBE_LOG_DAYS, logs_root
from ..services.moderation import ChatSafety, IgnoredPerson
from .settings_lists import CommandsPage, HighlightsPage, HotkeysPage, ModerationActionsPage
from .settings_pages import BrowserSourcePage, EmotesPage, SafetyPage

_NAV_STYLE = """
QListWidget { background: #1b1b1b; border: none; font-size: 10pt; }
QListWidget::item { padding: 8px 14px; color: #cccccc; }
QListWidget::item:selected { background: #33334d; color: #ffffff; }
"""


class SettingsDialog(QDialog):
    """The settings dialog. Make a new one for each opening: it edits a copy."""

    def __init__(
        self,
        settings: Settings,
        config_dir: Path,
        *,
        twitch_status: str = "",
        youtube_status: str = "",
        youtube_api_key: str = "",
        youtube_api_key_note: str = "",
        on_youtube_api_key: Callable[[str], None] | None = None,
        connect_twitch: Callable[[], bool] | None = None,
        disconnect_twitch: Callable[[], None] | None = None,
        connect_youtube: Callable[[], bool] | None = None,
        disconnect_youtube: Callable[[], None] | None = None,
        use_own_youtube_client: Callable[[], None] | None = None,
        has_own_client: bool = False,
        stop_using_own_client: Callable[[], None] | None = None,
        browser_source_status: str = "Off.",
        chat_safety: ChatSafety | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.resize(760, 520)
        self._settings = settings
        self._config_dir = config_dir
        self._connect_twitch = connect_twitch
        self._disconnect_twitch = disconnect_twitch
        self._connect_youtube = connect_youtube
        self._disconnect_youtube = disconnect_youtube
        self._use_own_youtube_client = use_own_youtube_client
        self._has_own_client = has_own_client
        self._stop_using_own_client = stop_using_own_client
        # The YouTube API key lives in the keyring, not settings.json: MainWindow
        # hands it in and receives it back.
        self._on_youtube_api_key = on_youtube_api_key

        outer = QHBoxLayout(self)
        self._nav = QListWidget(self)
        self._nav.setFixedWidth(150)
        self._nav.setStyleSheet(_NAV_STYLE)
        self._stack = QStackedWidget(self)
        outer.addWidget(self._nav)
        outer.addWidget(self._stack, 1)

        self.commands_page = CommandsPage(load_user_commands(config_dir), self)
        self.emotes_page = EmotesPage(settings, self)
        self.highlights_page = HighlightsPage(_dicts(settings.get("highlights")), self)
        self.moderation_page = ModerationActionsPage(
            _dicts(settings.get("moderation_actions")), self)
        self.safety_page = SafetyPage(chat_safety, self)
        self.hotkeys_page = HotkeysPage(settings, self)
        self.browser_source_page = BrowserSourcePage(settings, browser_source_status, self)
        self._add_page("General", self._build_general())
        self._add_page("Accounts", self._build_accounts(
            twitch_status, youtube_status, youtube_api_key, youtube_api_key_note))
        self._add_page("Commands", self.commands_page)
        self._add_page("Emotes", self.emotes_page)
        self._add_page("Highlights", self.highlights_page)
        self._add_page("Moderation", self.moderation_page)
        self._add_page("Safety", self.safety_page)
        self._add_page("Notifications", self._build_notifications())
        self._add_page("Hotkeys", self.hotkeys_page)
        self._add_page("Browser Sources", self.browser_source_page)
        self._add_page("About", self._build_about())

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons, 0, Qt.AlignmentFlag.AlignBottom)
        self._nav.currentRowChanged.connect(self._stack.setCurrentIndex)

    def _add_page(self, title: str, widget: QWidget) -> None:
        QListWidgetItem(title, self._nav)
        self._stack.addWidget(widget)

    def show_page(self, title: str) -> None:
        """Select the page called `title` (an unknown title changes nothing)."""
        for row in range(self._nav.count()):
            if self._nav.item(row).text() == title:
                self._nav.setCurrentRow(row)
                return

    def set_twitch_status(self, text: str) -> None:
        """Set the Accounts page's Twitch status line."""
        self._twitch_status_label.setText(text)

    def set_youtube_status(self, text: str) -> None:
        """Set the Accounts page's YouTube status line."""
        self._youtube_status_label.setText(text)

    def _build_general(self) -> QWidget:
        page = QWidget(self)
        form = QFormLayout(page)
        self._theme = QComboBox(page)
        self._theme.addItems(["dark", "light"])
        self._theme.setCurrentText(self._settings.get("theme", "dark"))
        form.addRow("Theme:", self._theme)

        self._scale = QDoubleSpinBox(page)
        self._scale.setRange(0.8, 1.5)
        self._scale.setSingleStep(0.05)
        self._scale.setValue(float(self._settings.get("ui_scale", 1.0)))
        form.addRow("UI scale:", self._scale)

        self._scrollback = QSpinBox(page)
        self._scrollback.setRange(100, 100000)
        self._scrollback.setValue(int(self._settings.get("scrollback", 1000)))
        form.addRow("Scrollback (rows):", self._scrollback)

        self._timestamps = QCheckBox("Show timestamps", page)
        self._timestamps.setChecked(bool(self._settings.get("timestamps.enabled", True)))
        form.addRow("", self._timestamps)

        self._timestamp_format = QLineEdit(
            self._settings.get("timestamps.format", "HH:mm:ss"), page)
        form.addRow("Timestamp format:", self._timestamp_format)

        self._badges = QCheckBox("Show Twitch chat badges", page)
        self._badges.setChecked(bool(self._settings.get("badges.enabled", True)))
        form.addRow("", self._badges)

        self._show_follows = QCheckBox("Show follows in chat", page)
        self._show_follows.setChecked(bool(self._settings.get("eventsub.show_follows", True)))
        form.addRow("", self._show_follows)
        self._show_redemptions = QCheckBox("Show channel-point redemptions in chat", page)
        self._show_redemptions.setChecked(
            bool(self._settings.get("eventsub.show_redemptions", True)))
        self._show_redemptions.setToolTip("Also covers automatic rewards and Power-ups.")
        form.addRow("", self._show_redemptions)
        self._show_hype_trains = QCheckBox("Show hype trains in chat", page)
        self._show_hype_trains.setChecked(
            bool(self._settings.get("eventsub.show_hype_trains", True)))
        form.addRow("", self._show_hype_trains)

        self._restore_tabs = QCheckBox("Restore tabs from the last session", page)
        self._restore_tabs.setChecked(
            bool(self._settings.get("general.restore_tabs", True)))
        form.addRow("", self._restore_tabs)

        self._idle_jump = QCheckBox(
            "Jump back to new messages after 15 seconds of inactivity", page)
        self._idle_jump.setChecked(
            bool(self._settings.get("general.jump_to_latest_when_idle", True)))
        self._idle_jump.setToolTip(
            "When you've scrolled up in a chat and stop moving the mouse, "
            "scrolling or typing in it for 15 seconds, the chat returns to the "
            "newest messages and follows them again.")
        form.addRow("", self._idle_jump)

        # The App Store build makes no update check (its updates come from the
        # App Store), so it has no switch for one.
        self._check_updates: QCheckBox | None = None
        if not edition.is_app_store():
            self._check_updates = QCheckBox("Check for new versions", page)
            self._check_updates.setChecked(bool(self._settings.get("updates.check", True)))
            self._check_updates.setToolTip(
                "Once a day, ask GitHub whether a newer ChatterSyn has been released.")
            form.addRow("", self._check_updates)

        self._chat_logs = QCheckBox("Save chat logs to files", page)
        self._chat_logs.setChecked(bool(self._settings.get("logging.enabled", True)))
        self._chat_logs.setToolTip(
            f"One text file per channel per day. YouTube chat logs are deleted "
            f"after {YOUTUBE_LOG_DAYS} days.")
        open_chat_logs = QPushButton("Open Chat Log Folder", page)
        open_chat_logs.clicked.connect(self._open_chat_logs)
        logs_row = QHBoxLayout()
        logs_row.addWidget(self._chat_logs)
        logs_row.addWidget(open_chat_logs)
        logs_row.addStretch(1)
        form.addRow("", logs_row)
        return page

    def _open_chat_logs(self) -> None:
        folder = logs_root(self._settings)
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _build_accounts(self, twitch_status: str, youtube_status: str,
                        youtube_api_key: str = "",
                        youtube_api_key_note: str = "") -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.addWidget(QLabel("<b>Twitch</b>", page))
        twitch_form = QFormLayout()
        self._twitch_status_label = QLabel(twitch_status or "Not connected", page)
        twitch_form.addRow("Status:", self._twitch_status_label)
        row = QHBoxLayout()
        connect = QPushButton("Connect Account…", page)
        connect.clicked.connect(self._on_connect_twitch)
        disconnect = QPushButton("Disconnect", page)
        disconnect.clicked.connect(self._on_disconnect_twitch)
        row.addWidget(connect)
        row.addWidget(disconnect)
        row.addStretch(1)
        twitch_form.addRow("", row)
        layout.addLayout(twitch_form)

        layout.addSpacing(12)
        layout.addWidget(QLabel("<b>YouTube</b>", page))
        youtube_form = QFormLayout()
        self._youtube_status_label = QLabel(youtube_status or "Not connected", page)
        youtube_form.addRow("Status:", self._youtube_status_label)
        row = QHBoxLayout()
        connect_youtube = QPushButton("Connect Account…", page)
        connect_youtube.clicked.connect(self._on_connect_youtube)
        disconnect = QPushButton("Disconnect", page)
        disconnect.clicked.connect(self._on_disconnect_youtube)
        row.addWidget(connect_youtube)
        row.addWidget(disconnect)
        row.addStretch(1)
        youtube_form.addRow("", row)
        reach = QLabel("Disconnecting also signs ChatterSyn out of YouTube on your "
                       "other computers.", page)
        reach.setWordWrap(True)
        reach.setStyleSheet("color: #8a8a8a;")
        youtube_form.addRow("", reach)
        layout.addLayout(youtube_form)

        # Power users: read without signing in, or use their own Google project.
        layout.addSpacing(8)
        layout.addWidget(QLabel("<b>YouTube: advanced</b>", page))
        advanced = QFormLayout()
        self._api_key = QLineEdit(youtube_api_key, page)
        self._api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self._api_key.setPlaceholderText("Optional: read chat without signing in")
        advanced.addRow("Data API key:", self._api_key)
        # Set when Google rejected the key (YouTubeService.api_key_problem()).
        self._api_key_note = QLabel(youtube_api_key_note, page)
        self._api_key_note.setWordWrap(True)
        self._api_key_note.setStyleSheet("color: #c0392b; font-size: 9pt;")
        self._api_key_note.setHidden(not youtube_api_key_note)
        advanced.addRow("", self._api_key_note)
        own_client = QPushButton("Use Own Google Client…", page)
        own_client.setToolTip("Sign in through your own Google Cloud project's client_secrets.json")
        own_client.clicked.connect(self._on_use_own_youtube_client)
        own_row = QHBoxLayout()
        own_row.addWidget(own_client)
        self._stop_own_client = QPushButton("Stop Using Own Client", page)
        self._stop_own_client.setToolTip(
            "Forget your own Google client and its sign-in on this computer")
        self._stop_own_client.clicked.connect(self._on_stop_using_own_client)
        self._stop_own_client.setHidden(not self._has_own_client)
        own_row.addWidget(self._stop_own_client)
        own_row.addStretch(1)
        advanced.addRow("", own_row)
        layout.addLayout(advanced)
        note = QLabel(
            "Note: Google projects in Testing mode expire sign-ins after 7 days, "
            "so you'll be asked to connect again.", page)
        note.setWordWrap(True)
        note.setStyleSheet("color: #8a8a8a; font-size: 9pt;")
        layout.addWidget(note)
        layout.addStretch(1)
        return page

    def _build_notifications(self) -> QWidget:
        page = QWidget(self)
        form = QFormLayout(page)
        self._notify_mentions = QCheckBox("Highlight mentions", page)
        self._notify_mentions.setChecked(
            bool(self._settings.get("notifications.mentions", True)))
        self._notify_sound = QCheckBox("Play a sound", page)
        self._notify_sound.setChecked(
            bool(self._settings.get("notifications.sound", False)))
        self._notify_live = QCheckBox("Notify when a followed stream goes live",
                                      page)
        self._notify_live.setChecked(
            bool(self._settings.get("notifications.live", False)))
        form.addRow("", self._notify_mentions)
        form.addRow("", self._notify_sound)
        form.addRow("", self._notify_live)
        return page

    def _build_about(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.addWidget(QLabel(
            f"<h2>ChatterSyn {version()}</h2>"
            "A Chatterino-style chat client for Twitch and YouTube live chat "
            "in one merged feed.", page))
        about_links = QLabel(
            "Free software under the BSD 3-Clause License, built with Python, "
            "PySide6 (Qt, LGPLv3) and qasync.<br><br>"
            f'<a href="{config.SITE}">Homepage</a> · '
            f'<a href="{config.PRIVACY_POLICY}">Privacy policy</a> · '
            f'<a href="{config.TERMS}">Terms</a> · '
            f'<a href="{config.SOURCE}">Source code</a><br>'
            "YouTube features use YouTube API Services: "
            f'<a href="{config.YOUTUBE_TERMS}">YouTube Terms of Service</a> · '
            f'<a href="{config.GOOGLE_PRIVACY}">Google Privacy Policy</a><br>'
            "Revoke ChatterSyn's access at any time: "
            f'<a href="{config.GOOGLE_CONNECTIONS}">Google account</a> · '
            f'<a href="{config.TWITCH_CONNECTIONS}">Twitch connections</a><br>'
            f'Contact: <a href="mailto:{config.SUPPORT_EMAIL}">{config.SUPPORT_EMAIL}</a> · '
            f'<a href="{config.ISSUES}">GitHub Issues</a>', page)
        about_links.setOpenExternalLinks(True)
        about_links.setWordWrap(True)
        layout.addWidget(about_links)
        # Read each time Settings opens: the App Store build shows it only on the
        # US storefront (App Review 3.1.1(a)); every other build always does.
        if edition.kofi_allowed():
            kofi = QLabel(f'<a href="{config.KOFI}">Support ChatterSyn on Ko-fi</a>', page)
            kofi.setOpenExternalLinks(True)
            layout.addWidget(kofi)
        layout.addWidget(QLabel(
            "Settings live in settings.json and commands.json next to the app "
            "data directory.", page))
        open_logs = QPushButton("Open Diagnostic Log Folder", page)
        open_logs.clicked.connect(self._open_diagnostics)
        row = QHBoxLayout()
        row.addWidget(open_logs)
        notices = notices_path()
        if notices is not None:  # builds only: a source run has no notices file
            licences = QPushButton("Open-source licences", page)
            licences.clicked.connect(
                lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(notices))))
            row.addWidget(licences)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addStretch(1)
        return page

    def _open_diagnostics(self) -> None:
        folder = diagnostics_dir()
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


    def _on_connect_twitch(self) -> None:
        # The callback opens the permission chooser first: only a started
        # sign-in (True) changes the status.
        if self._connect_twitch is not None and self._connect_twitch():
            self.set_twitch_status("Sign-in started — complete it in your browser…")

    def _on_disconnect_twitch(self) -> None:
        if self._disconnect_twitch is not None:
            self._disconnect_twitch()
            self.set_twitch_status("Not connected")

    def _on_connect_youtube(self) -> None:
        # Like Twitch: only a started sign-in (True) changes the status, not the
        # App Store YouTube message or a cancelled client_secrets.json picker.
        if self._connect_youtube is not None and self._connect_youtube():
            self.set_youtube_status("Sign-in started — complete it in your browser…")

    def _on_use_own_youtube_client(self) -> None:
        if self._use_own_youtube_client is not None:
            self._use_own_youtube_client()

    def _on_stop_using_own_client(self) -> None:
        if self._stop_using_own_client is not None:
            self._stop_using_own_client()
        self._stop_own_client.hide()
        self.set_youtube_status("Not connected")

    def _on_disconnect_youtube(self) -> None:
        if self._disconnect_youtube is not None:
            self._disconnect_youtube()
            self.set_youtube_status("Not connected")


    def removed_people(self) -> list[IgnoredPerson]:
        """People removed from "Ignored people" (MainWindow unignores them on OK)."""
        return self.safety_page.removed_people()

    def hidden_words(self) -> list[str]:
        """The "Hidden words" list as edited (MainWindow saves it on OK)."""
        return self.safety_page.hidden_words()

    def accept(self) -> None:  # noqa: D102 (Qt override)
        values = {
            "theme": self._theme.currentText(),
            "ui_scale": round(self._scale.value(), 2),
            "scrollback": self._scrollback.value(),
            "timestamps.enabled": self._timestamps.isChecked(),
            "timestamps.format": self._timestamp_format.text().strip() or "HH:mm:ss",
            "badges.enabled": self._badges.isChecked(),
            "eventsub.show_follows": self._show_follows.isChecked(),
            "eventsub.show_redemptions": self._show_redemptions.isChecked(),
            "eventsub.show_hype_trains": self._show_hype_trains.isChecked(),
            **self.emotes_page.values(),
            "general.restore_tabs": self._restore_tabs.isChecked(),
            "general.jump_to_latest_when_idle": self._idle_jump.isChecked(),
            "logging.enabled": self._chat_logs.isChecked(),
            "highlights": self.highlights_page.values(),
            "moderation_actions": self.moderation_page.values(),
            "notifications.mentions": self._notify_mentions.isChecked(),
            "notifications.sound": self._notify_sound.isChecked(),
            "notifications.live": self._notify_live.isChecked(),
            "hotkeys": self.hotkeys_page.values(),
            "browser_source": self.browser_source_page.values(),
        }
        if self._check_updates is not None:  # absent in the App Store build: keep the stored value
            values["updates.check"] = self._check_updates.isChecked()
        self._settings.set_batch(values)
        if self._on_youtube_api_key is not None:
            self._on_youtube_api_key(self._api_key.text().strip())
        save_user_commands(self._config_dir, self.commands_page.values())
        super().accept()


def _dicts(entries) -> list[dict]:
    """Copies of the dict entries in a settings list (anything else is skipped)."""
    return [dict(entry) for entry in (entries or []) if isinstance(entry, dict)]
