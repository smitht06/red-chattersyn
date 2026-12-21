"""MainWindow: menu bar + notebook of merged-feed tabs.

Non-demo mode owns TwitchService, YouTubeService and the SendCoordinator;
all messages/events/auth notices arrive through the Bridge and are routed
to the matching tab's feed. SendResult transitions drive the input chips,
system rows and the "Send to Twitch only" offer banner.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import functools
import inspect
import logging
import sys
import time
from collections.abc import Callable
from pathlib import Path

import httpx
from PySide6.QtCore import QEvent, QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QDialog,
    QInputDialog,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
)

from .. import edition, version
from ..config import links
from ..config.paths import config_dir
from ..config.secrets import SecretsStore
from ..config.settings import Settings
from ..core.bus import bridge
from ..core.tasks import spawn
from ..core.text import TWITCH_MESSAGE_LIMIT, YOUTUBE_MESSAGE_LIMIT
from ..models.message import Author, Message, Platform
from ..services import updates
from ..services.autocomplete import build_candidates
from ..services.chat_index import ChatIndex
from ..services.chat_safety import ChatSafety
from ..services.commands import (
    CommandContext,
    CommandController,
    ModAction,
    expand_placeholders,
    load_user_commands,
)
from ..services.emojis import emoji_dataset
from ..services.highlights import HighlightController
from ..services.logger import ChatLogger
from ..services.moderation import ModerationState
from ..services.overlay_server import OverlayServer
from ..services.send import SendCoordinator, SendResult, SendTargets
from ..services.twitch import auth as twitch_auth
from ..services.twitch.auth import (
    DEFAULT_TWITCH_CLIENT_ID,
    MODERATION_SCOPE,
)
from ..services.twitch.mapper import ClearChat, UserState
from ..services.twitch.mod_commands import HelixCommand
from ..services.twitch.service import TwitchService
from ..services.youtube.quota import Pool
from ..services.youtube.resolver import MINE_TARGET
from ..services.youtube.service import (
    YouTubeService,
    YoutubeState,
)
from . import (
    account_controller,
    bridge_router,
    chat_safety_controller,
    dashboard_controller,
    eventsub_controller,
    moderation_controller,
    overlay_controller,
    pin_controller,
    quota_texts,
    theme,
    twitch_commands,
    twitch_permissions,
    usercard_controller,
    youtube_dashboard_controller,
)
from .dashboard.host import DashboardHost
from .dashboard.panel import DashboardPanel
from .emote_picker import EmotePickerPopup
from .empty_tab_page import EmptyTabPage
from .fake_feed import FakeFeed
from .mentions_popup import MentionsPopup
from .notebook import Notebook
from .overlay_bridge import OverlayBridge
from .search_popup import SearchPopup
from .settings_dialog import SettingsDialog
from .tab import Tab
from .update_notice import UpdateNotice
from .user_list_popup import UserListPopup
from .usercard import UsercardPopup, UsercardTarget, recent_messages_for

log = logging.getLogger(__name__)


async def _shutdown_step(name: str, step: Callable[[], object]) -> None:
    """One step of MainWindow.shutdown: an error is logged, never raised, so the
    remaining steps run (AVF-92)."""
    try:
        result = step()
        if inspect.isawaitable(result):
            await result
    except Exception:
        log.exception("Shutdown step failed: %s", name)

_PLATFORM_LABEL = {Platform.TWITCH: "Twitch", Platform.YOUTUBE: "YouTube"}
TWITCH_LIVE_POLL_SECONDS = 60.0  # Helix streams poll cadence per joined channel


def _tab_title(twitch_channel: str, youtube_target: str) -> str:
    """Notebook label: only the chats the tab actually has, never a bare '?'."""
    if youtube_target == MINE_TARGET:
        # Stream tab: the Twitch side binds to the login when connected.
        return twitch_channel or "Your Stream"
    parts = []
    if twitch_channel:
        parts.append(twitch_channel)
    if youtube_target:
        target = youtube_target[:11] + "…" if len(youtube_target) > 11 else youtube_target
        parts.append(target)
    return " + ".join(parts)


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings, demo: bool = False,
                 qsettings: QSettings | None = None):
        self._qsettings = qsettings or QSettings()
        super().__init__()
        self._settings = settings
        self._safety = ChatSafety(settings)  # ignore list + hidden words
        self._demo = demo
        self._tabs: list[Tab] = []
        self._streamer_tabs: list[Tab] = []  # Stream tabs: own Twitch + own live YouTube
        # The OBS browser source (Settings → Browser Sources).
        self._overlay: OverlayServer | None = None
        self._overlay_bridge: OverlayBridge | None = None
        self._overlay_status = "Off."
        self._overlay_lock = asyncio.Lock()  # one start/stop/restyle at a time
        self._pin_task: asyncio.Task | None = None  # the 30-second Twitch pin check
        # The welcome panel waits for the services' first sign-in check, so a
        # returning user never sees it flash while saved logins load.
        self._services_started = False
        # Daily update check (services/updates.py); clock, fetch and sleep are
        # attributes so tests can drive the loop without waiting or a network.
        self._update_task: asyncio.Future | None = None
        self._update_clock = time.time
        self._update_fetch = self._fetch_releases
        self._update_sleep = asyncio.sleep
        self._feeds: list[FakeFeed] = []
        self._twitch: TwitchService | None = None
        self._youtube: YouTubeService | None = None
        self._send: SendCoordinator | None = None
        self._logger: ChatLogger | None = None
        self._commands: CommandController | None = None
        self._offers: dict[str, tuple[str, Platform]] = {}  # tab_key -> (key, platform)
        self._search_popup: SearchPopup | None = None
        self._highlights: HighlightController | None = None
        self._mentions_popup: MentionsPopup | None = None
        self._user_list_popup: UserListPopup | None = None
        self._usercard_popup: UsercardPopup | None = None
        self._chat_index: ChatIndex | None = None
        self._emote_picker: EmotePickerPopup | None = None
        self._moderation = ModerationState()
        self._msgs_since_clearchat: dict[str, int] = {}  # twitch channel -> messages since last CC row
        self._clearchat_rows: dict[tuple[str, str, str], str] = {}  # (tab_key, channel, login) -> system row id
        # When the shared YouTube quota pool (sends, bans, Stream tab) is usable
        # again; None while it is fine. Drives every tab's YouTube send toggle.
        self._shared_pool_resume_at: dt.datetime | None = None
        # The shared pool's current run-out belongs to the built-in Google client
        # (ChatterSyn's daily quota): "Shared" texts and the shared-limit row.
        self._shared_pool_limit = False
        # tab_key -> the pools whose current run-out already has a row in that tab.
        self._quota_rows: dict[str, set[Pool | None]] = {}
        self._identity_retry_at = 0.0  # monotonic stamp of the last identity retry
        self._identity_retry_task: asyncio.Task | None = None
        self._roomstate: dict[str, dict] = {}  # twitch channel -> merged ROOMSTATE tags
        self._roomstate_text: dict[str, str] = {}  # twitch channel -> last chat-mode label
        self._twitch_live: dict[str, dt.datetime] = {}  # channel -> last poll saw it live
        self._twitch_offline_since: dict[str, dt.datetime] = {}  # channel -> went down at
        # "Twitch: can't reach Twitch — retrying…" is up in the status bar.
        self._twitch_retrying = False
        # The last announced Twitch sign-in problem; shown in the Settings
        # account row until chat next connects signed in.
        self._twitch_auth_problem = ""
        # The Settings dialog while it is open: its account rows follow sign-ins.
        self._settings_dialog: SettingsDialog | None = None

        self.setWindowTitle(f"ChatterSyn {version()}")
        self.resize(1080, 720)

        self._secrets = SecretsStore(config_dir(), on_fallback=self._warn_secrets_fallback)
        if not demo:
            # A keyring that works again takes over a leftover plaintext
            # secrets.json before any service reads its tokens.
            self._secrets.migrate_file_to_keyring()
            self._twitch = TwitchService(settings, self._secrets)
            self._youtube = YouTubeService(settings, self._secrets)
            self._send = SendCoordinator(
                self._twitch.send, self._youtube.send, settings,
                twitch_author=self._twitch.self_author,
                youtube_author=self._youtube.self_author,
                emote_registry=self._twitch.registry,
            )
            self._send.start()
            self._logger = ChatLogger(settings)
            self._logger.start()
            # Before the bridge->tab router connects below: the controller sets
            # HIGHLIGHTED so rows first paint in the highlighted state.
            self._highlights = HighlightController(settings)
            self._highlights.set_identity_provider(self._twitch.self_author)
            self._highlights.set_skip(chat_safety_controller.skip_predicate(self))
            self._highlights.start(self)
            self._highlights.highlighted.connect(self._on_highlighted)
            self._commands = CommandController(settings, load_user_commands(config_dir()))
            self._chat_index = ChatIndex()
            self._chat_index.start()

        self._notebook = Notebook(self)
        self._notebook.new_tab_requested.connect(self._new_streamer_tab)
        self._notebook.tabCloseRequested.connect(self._close_tab)
        self._notebook.currentChanged.connect(lambda _index: self._report_visibility())
        # Stack: notebook while tabs exist, link page when the last one closes.
        self._empty_tab_page = EmptyTabPage(self)
        self._empty_tab_page.new_stream.connect(self._new_streamer_tab)
        self._empty_tab_page.new_twitch.connect(self._new_twitch_tab)
        self._empty_tab_page.new_youtube.connect(self._new_youtube_tab)
        self._stack = QStackedWidget(self)
        self._stack.addWidget(self._notebook)
        self._stack.addWidget(self._empty_tab_page)
        self.setCentralWidget(self._stack)
        self._sync_empty_state()

        self._dashboard_host = DashboardHost(self, DashboardPanel(self), self._qsettings)
        self._dashboard_host.shown_changed.connect(self._on_dashboard_shown_changed)
        self._dashboard_host.panel.connect_clicked.connect(self._connect_twitch)
        self._notebook.currentChanged.connect(lambda _index: self._sync_dashboard_channel())
        self._build_menus()
        overflow = self.menuBar().findChild(QAbstractButton, "qt_menubar_ext_button")
        if overflow is not None:  # Qt's "more menus" arrow on a narrow window
            overflow.setAccessibleName("More menus")
        self._setup_hotkeys()
        QApplication.instance().installEventFilter(self)
        self._restore_geometry()
        self._dashboard_host.apply_saved_state()
        self._sync_dashboard_channel()
        self.statusBar().showMessage(
            "Demo mode: sample chat, nothing is sent"
            if demo
            else "Connecting to Twitch…"
        )
        self._update_notice = UpdateNotice(self)
        self._update_notice.dismissed.connect(self._on_update_dismissed)
        self.statusBar().addPermanentWidget(self._update_notice)

        if not demo:
            bridge.message.connect(self._on_bridge_message)
            bridge.message.connect(self._on_usercard_live)
            bridge.event.connect(self._on_bridge_event)
            bridge.auth_state.connect(self._on_auth_state)
            bridge.connection_state.connect(self._on_connection_state)
            bridge.send_result.connect(self._on_send_result)
            spawn(self._start_services())
            if not edition.is_app_store():  # App Store updates come from the App Store
                self._update_task = spawn(self._update_loop())

        saved_tabs = self._settings.get("tabs") or []
        if saved_tabs and self._settings.get("general.restore_tabs", True):
            for tab_conf in saved_tabs:
                if tab_conf.get("type") == "streamer":
                    # A saved Stream tab: the stored twitch_channel is stale
                    # (or empty) — binding re-derives it from live tokens.
                    self._new_streamer_tab(side_by_side=tab_conf.get("side_by_side", False))
                    continue
                youtube_conf = tab_conf.get("youtube") or {}
                self.add_tab(
                    tab_conf.get("twitch_channel", ""),
                    youtube_conf.get("video_id") or youtube_conf.get("channel_id") or "",
                    side_by_side=tab_conf.get("side_by_side", False),
                )
        else:
            # First run (or restore disabled): the user's own Stream tab —
            # their Twitch channel once connected, their YouTube live stream.
            self._new_streamer_tab()

        theme.theme_notifier.changed.connect(self._on_theme_changed)
        self._announce_settings_problem()
        spawn(self._apply_overlay())

    # -- OBS browser source ----------------------------------------------------------

    async def _apply_overlay(self) -> None:
        return await overlay_controller.apply_overlay(self)

    async def _stop_overlay(self) -> None:
        return await overlay_controller.stop_overlay(self)

    def _announce_settings_problem(self) -> None:
        """Settings.load recovered from a damaged settings.json: say so once."""
        problem = getattr(self._settings, "load_problem", "")
        if not problem:
            return
        self.statusBar().showMessage(problem)
        if self._tabs:
            tab = self._tabs[0]
            tab.add_message(Message.system(
                Platform.SYSTEM, self._system_channel(tab, Platform.TWITCH), problem))

    # -- menus -----------------------------------------------------------------------

    def _build_menus(self) -> None:
        file_menu = self.menuBar().addMenu("&File")
        # Shortcuts for New Tab / Close Tab live in the hotkey registry
        # (settings hotkeys.*) — the menu actions carry no key of their own.
        stream_tab_action = QAction("New Stream Tab", self)
        stream_tab_action.triggered.connect(self._new_streamer_tab)
        file_menu.addAction(stream_tab_action)

        twitch_tab_action = QAction("New Twitch Tab", self)
        twitch_tab_action.triggered.connect(self._new_twitch_tab)
        file_menu.addAction(twitch_tab_action)

        youtube_tab_action = QAction("New YouTube Tab", self)
        youtube_tab_action.triggered.connect(self._new_youtube_tab)
        file_menu.addAction(youtube_tab_action)

        file_menu.addSeparator()

        close_tab_action = QAction("Close Tab", self)
        close_tab_action.triggered.connect(lambda: self._close_tab(self._notebook.currentIndex()))
        file_menu.addAction(close_tab_action)

        file_menu.addSeparator()
        connect_youtube_action = QAction("Connect YouTube Account…", self)
        connect_youtube_action.triggered.connect(self._connect_youtube)
        file_menu.addAction(connect_youtube_action)

        connect_twitch_action = QAction("Connect Twitch Account…", self)
        connect_twitch_action.triggered.connect(self._connect_twitch)
        file_menu.addAction(connect_twitch_action)

        file_menu.addSeparator()
        preferences_action = QAction("Preferences…", self)
        preferences_action.triggered.connect(self._open_settings)
        file_menu.addAction(preferences_action)

        file_menu.addSeparator()
        quit_action = QAction("Quit", self)
        quit_action.setShortcut(QKeySequence("Ctrl+Q"))
        quit_action.triggered.connect(QApplication.instance().quit)
        file_menu.addAction(quit_action)

        view_menu = self.menuBar().addMenu("&View")
        theme_action = QAction("Switch Light/Dark Theme", self)
        theme_action.triggered.connect(self._toggle_theme)
        view_menu.addAction(theme_action)
        mentions_action = QAction("Mentions", self)
        mentions_action.triggered.connect(self._open_mentions)
        view_menu.addAction(mentions_action)
        picker_action = QAction("Emote Picker", self)
        picker_action.triggered.connect(self._open_emote_picker_for_current)
        view_menu.addAction(picker_action)
        view_menu.addSeparator()
        # Zoom key bindings live in the hotkey registry (settings hotkeys.*), so
        # users can rebind them; these menu actions carry no key of their own.
        zoom_in = QAction("Zoom In", self)
        zoom_in.triggered.connect(lambda: self._zoom(1.1))
        view_menu.addAction(zoom_in)
        zoom_out = QAction("Zoom Out", self)
        zoom_out.triggered.connect(lambda: self._zoom(1 / 1.1))
        view_menu.addAction(zoom_out)
        zoom_reset = QAction("Reset Zoom", self)
        zoom_reset.triggered.connect(lambda: self._zoom(1.0, reset=True))
        view_menu.addAction(zoom_reset)

        view_menu.addSeparator()
        self._dashboard_action = QAction("Dashboard", self)
        self._dashboard_action.setCheckable(True)
        self._dashboard_action.setChecked(self._dashboard_host.shown)
        self._dashboard_action.triggered.connect(self._dashboard_host.toggle)
        view_menu.addAction(self._dashboard_action)

        help_menu = self.menuBar().addMenu("&Help")
        about_action = QAction("About ChatterSyn", self)
        about_action.triggered.connect(self._show_about)
        help_menu.addAction(about_action)

    # -- settings + hotkeys --------------------------------------------------------

    def _setup_hotkeys(self) -> None:
        """Central hotkey registry: one QShortcut per settings action.
        WindowShortcut context (the default) means the shortcut only fires
        when the focused widget doesn't consume the key — the chat view's
        own Ctrl+F handler wins while the chat has focus."""
        self._hotkey_shortcuts: dict[str, QShortcut] = {}
        self._rebind_hotkeys()

    def _rebind_hotkeys(self) -> None:
        for shortcut in self._hotkey_shortcuts.values():
            shortcut.deleteLater()
        self._hotkey_shortcuts.clear()
        for name, handler in self._hotkey_handlers().items():
            sequence = self._settings.get(f"hotkeys.{name}") or ""
            if not sequence:
                continue
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.activated.connect(handler)
            self._hotkey_shortcuts[name] = shortcut
        self._dashboard_host.set_hotkey(self._settings.get("hotkeys.toggle_dashboard") or "")
        for tab in self._tabs:  # tooltips quote the current hotkey
            tab.header.refresh_dashboard_tooltip()

    def _sync_dashboard_channel(self) -> None:
        self._dashboard_host.set_channel(dashboard_controller.header_name(self))
        dashboard_controller.on_current_tab(self)

    def _on_dashboard_shown_changed(self, shown: bool) -> None:
        self._dashboard_action.setChecked(shown)
        dashboard_controller.on_shown_changed(self, shown)
        for tab in self._tabs:
            tab.header.set_dashboard_shown(shown)

    def _hotkey_handlers(self) -> dict[str, Callable[[], None]]:
        return {
            "open_settings": self._open_settings,
            "new_tab": self._new_streamer_tab,
            "close_tab": lambda: self._close_tab(self._notebook.currentIndex()),
            "next_tab": self._notebook_next,
            "prev_tab": self._notebook_prev,
            "focus_input": self._focus_input,
            "toggle_search": self._toggle_search,
            "toggle_theme": self._toggle_theme,
            "emote_picker": self._open_emote_picker_for_current,
            "zoom_in": lambda: self._zoom(1.1),
            "zoom_out": lambda: self._zoom(1 / 1.1),
            "zoom_reset": lambda: self._zoom(1.0, reset=True),
            "toggle_dashboard": self._dashboard_host.toggle,
        }

    def _notebook_next(self) -> None:
        count = self._notebook.count()
        if count:
            self._notebook.setCurrentIndex((self._notebook.currentIndex() + 1) % count)

    def _notebook_prev(self) -> None:
        count = self._notebook.count()
        if count:
            self._notebook.setCurrentIndex((self._notebook.currentIndex() - 1) % count)

    def _focus_input(self) -> None:
        widget = self._notebook.currentWidget()
        if isinstance(widget, Tab):
            widget.input.focus_input()

    def _toggle_search(self) -> None:
        widget = self._notebook.currentWidget()
        if isinstance(widget, Tab):
            self._on_search_requested(widget, "", False)

    def _twitch_account_status(self) -> str:
        """The Twitch account row of Settings → Accounts."""
        tokens = self._twitch.tokens if self._twitch is not None else None
        if tokens is not None:
            return f"Connected as {tokens.login}" if tokens.login else "Connected"
        if self._twitch_auth_problem:
            return f"Not connected — {self._twitch_auth_problem}"
        return "Not connected"

    def _youtube_account_status(self) -> str:
        """The YouTube account row of Settings → Accounts."""
        if self._youtube is not None and self._youtube.tokens is not None:
            return "Connected"
        if (self._youtube is not None and self._youtube.auth.configured()
                and not self._youtube.auth.uses_builtin_client()):
            return "Own Google client loaded — not connected"
        return "Not connected"

    def _update_settings_account_row(self, platform: str) -> None:
        """An open Settings dialog follows sign-ins: a sign-in started from Settings →
        Accounts finishes while it is still open (MAS-12)."""
        if self._settings_dialog is None:
            return
        if platform == "youtube":
            self._settings_dialog.set_youtube_status(self._youtube_account_status())
        elif platform == "twitch":
            self._settings_dialog.set_twitch_status(self._twitch_account_status())

    def _open_settings(self, page: str | None = None) -> None:
        """Settings, on the page called `page` (default: the first, General)."""
        twitch_status, youtube_status = "Not connected", "Not connected"
        if not self._demo:
            twitch_status = self._twitch_account_status()
            youtube_status = self._youtube_account_status()
        dialog = SettingsDialog(
            self._settings, config_dir(),
            twitch_status=twitch_status,
            browser_source_status=self._overlay_status,
            youtube_status=youtube_status,
            youtube_api_key="" if self._demo else (self._secrets.get("youtube_api_key") or ""),
            youtube_api_key_note=(
                "" if self._demo or self._youtube is None
                else self._youtube.api_key_problem()),
            on_youtube_api_key=None if self._demo else self._save_youtube_api_key,
            connect_twitch=None if self._demo else self._connect_twitch,
            disconnect_twitch=None if self._demo else self._disconnect_twitch_account,
            connect_youtube=None if self._demo else self._connect_youtube,
            disconnect_youtube=None if self._demo else self._disconnect_youtube_account,
            use_own_youtube_client=None if self._demo else self._use_own_youtube_client,
            has_own_client=(not self._demo and self._youtube is not None
                            and self._youtube.auth.has_own_client()),
            stop_using_own_client=None if self._demo else self._stop_using_own_client,
            chat_safety=self._safety,
            parent=self,
        )
        if page:  # a QAction's triggered(bool) may pass False here
            dialog.show_page(page)
        self._settings_dialog = dialog
        try:
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
        finally:
            self._settings_dialog = None
            dialog.deleteLater()  # it belongs to the window: without this, every
            # Settings ever opened stayed in memory until quitting (AVF-89)
        if accepted:
            for person in dialog.removed_people():  # what the card's Unignore does
                chat_safety_controller.unignore(self, person.platform, person.user_id)
            self._safety.set_hidden_words(dialog.hidden_words())
            self._apply_settings()

    def _save_youtube_api_key(self, value: str) -> None:
        """The Data API key lives in the keyring — an API key in settings.json
        is too leakable."""
        if value:
            self._secrets.set("youtube_api_key", value)
        else:
            self._secrets.delete("youtube_api_key")

    def _apply_settings(self) -> None:
        """Push the just-accepted settings snapshot into the live UI."""
        spawn(self._apply_overlay())
        theme.apply(QApplication.instance(), self._settings.get("theme", "dark"),
                    self._settings.get("ui_scale", 1.0))
        scrollback = int(self._settings.get("scrollback", 1000) or 1000)
        for tab in self._tabs:
            # Existing models trim to the new cap on their next flush; new
            # tabs read the setting at construction.
            tab.view.message_model.max_messages = scrollback
        self._rebind_hotkeys()
        if not self._settings.get("updates.check", True):
            self._update_notice.clear()
        if self._demo:
            return
        if self._twitch is not None:
            # The client_id was snapshotted when the service was built —
            # refresh it so Connect works without a restart, and rebuild the
            # Helix client if the settings override changed.
            self._twitch.auth.client_id = (
                self._settings.get("twitch.client_id") or DEFAULT_TWITCH_CLIENT_ID
            )
            spawn(self._twitch.rebuild_helix())
        if self._youtube is not None:
            # The API key was snapshotted at service construction — refresh it
            # from the keyring so a changed key applies without a restart.
            self._youtube.set_api_key(self._secrets.get("youtube_api_key") or "")
        if self._commands is not None:
            self._commands.set_user_commands(load_user_commands(config_dir()))

    def _disconnect_twitch_account(self) -> None:
        if self._twitch is not None:
            spawn(self._disconnect_twitch())

    async def _disconnect_twitch(self) -> None:
        assert self._twitch is not None
        await self._twitch.disconnect()
        bridge.auth_state.emit("twitch", False, "signed out — read-only mode")

    def _disconnect_youtube_account(self) -> None:
        if self._youtube is None:
            return
        token = self._youtube.auth.revocable_token()
        self._youtube.auth.clear_token()
        # Signed out now, before the emit: MainWindow's auth handler runs ahead of
        # the service's own, and the welcome panel checks the tokens.
        self._youtube.tokens = None
        if token:  # revoke in the background; the stored sign-in is already gone
            spawn(self._youtube.auth.revoke(token))
        # The service and MainWindow auth_state handlers drop the identity
        # and moderation ownership in response to the failure emit.
        bridge.auth_state.emit("youtube", False, "signed out")

    # -- geometry --------------------------------------------------------------------

    def _restore_geometry(self) -> None:
        geometry = self._qsettings.value("main_window/geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)
        state = self._qsettings.value("main_window/state")
        if state is not None:
            self.restoreState(state)

    def _save_geometry(self) -> None:
        self._qsettings.setValue("main_window/geometry", self.saveGeometry())
        self._qsettings.setValue("main_window/state", self.saveState())

    # -- services ----------------------------------------------------------------

    async def _start_services(self) -> None:
        assert self._twitch is not None
        try:
            await self._twitch.start()
            # Not over the "retrying…" text start() may have set, nor over an
            # announced sign-in problem.
            if not self._twitch.unreachable and not self._twitch_auth_problem:
                self.statusBar().showMessage(
                    "Twitch connected (read-only — connect an account to send)", 8000)
        except Exception as exc:
            log.error("Twitch service start failed: %s", exc)
            self.statusBar().showMessage(f"Twitch: {exc}")
            for tab in self._tabs:
                tab.add_message(
                    Message.system(Platform.TWITCH, tab.twitch_channel,
                                   f"Twitch unavailable: {exc}"))
        # Stream tabs restored before the services started: bind their Twitch
        # side now that validated tokens (if any) are in place.
        self._bind_streamer_tabs()
        # Tokens loaded without an auth_state: the dashboard re-reads its page.
        self._sync_dashboard_channel()
        eventsub_controller.on_account_changed(self)
        spawn(chat_safety_controller.sync_block_list(self))
        if self._youtube is not None:
            try:
                await self._youtube.start()
                # start() awaits the identity load, so the ownership check
                # can run deterministically now — a LIVE event may already
                # have arrived before the identity was known.
                self._refresh_youtube_ownership()
            except Exception as exc:
                log.error("YouTube service start failed: %s", exc)
        # Live-status poller: the loop body skips ticks while the Helix
        # client is missing (no app credentials yet), so a late create via
        # the settings dialog is picked up automatically.
        spawn(self._poll_twitch_live())
        self._start_pin_checks()
        self._mark_services_started()

    def _mark_services_started(self) -> None:
        self._services_started = True
        self._update_welcome()

    # -- update notice ----------------------------------------------------------------

    async def _update_loop(self) -> None:
        """Wait a moment after start-up, then check once a day (counted across
        restarts through updates.last_check). Each wait lasts at most
        WAKE_CHECK_SECONDS and _check_for_update re-reads the wall clock, so a
        check that came due while the computer slept runs soon after waking."""
        await self._update_sleep(updates.START_DELAY)
        while True:
            await self._check_for_update()
            last = float(self._settings.get("updates.last_check", 0.0) or 0.0)
            wait = last + updates.CHECK_INTERVAL - self._update_clock()
            await self._update_sleep(min(updates.WAKE_CHECK_SECONDS, max(60.0, wait)))

    async def _check_for_update(self) -> None:
        if edition.is_app_store() or not self._settings.get("updates.check", True):
            return
        now = self._update_clock()
        if not updates.due(float(self._settings.get("updates.last_check", 0.0) or 0.0), now):
            return
        self._settings.set_batch({"updates.last_check": now})
        try:
            answer = await self._update_fetch()
        except Exception as exc:  # a failed check changes nothing visible
            log.info("update check failed: %r", exc)
            return
        release = updates.pick_release(answer, version())
        if release is None or release.version == self._settings.get("updates.dismissed", ""):
            return
        method = updates.install_method(executable=Path(sys.executable),
                                        is_macos=sys.platform == "darwin")
        self._update_notice.show_release(
            updates.notice_text(release.version, method), release.url, release.version)

    async def _fetch_releases(self) -> object:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            return await updates.fetch_releases(client)

    def _on_update_dismissed(self, dismissed_version: str) -> None:
        self._settings.set_batch({"updates.dismissed": dismissed_version})

    def _any_account(self) -> bool:
        return (getattr(self._twitch, "tokens", None) is not None
                or getattr(self._youtube, "tokens", None) is not None)

    def _update_welcome(self) -> None:
        """Welcome panel in every chat-less tab while no account is connected.
        Never in demo mode: it has sample chat and can't connect accounts."""
        visible = not self._demo and self._services_started and not self._any_account()
        for tab in self._tabs:
            tab.set_welcome(visible)

    async def _poll_twitch_live(self) -> None:
        """Helix streams poll per joined channel (~60 s): drives the header
        live dot and the uptime/viewers status (or "offline since HH:MM"
        after a stream goes down)."""
        while True:
            # Poll first, then sleep: a restored tab's live dot and viewer
            # count shouldn't sit empty for the first minute.
            if self._twitch is not None and self._twitch.helix is not None:
                channels = {tab.twitch_channel for tab in self._tabs if tab.twitch_channel}
                for channel in channels:
                    await self._poll_twitch_channel(channel)
                dashboard_controller.on_poll_round(self)
            await asyncio.sleep(TWITCH_LIVE_POLL_SECONDS)

    async def _poll_twitch_channel(self, channel: str) -> None:
        if self._twitch is None or self._twitch.helix is None:
            return
        try:
            stream = await self._twitch.helix.streams(channel)
        except Exception as exc:  # network/HTTP: skip, retry next tick
            log.warning("Twitch live poll failed for %s: %s", channel, exc)
            return
        self._apply_twitch_stream(channel, stream)

    def _apply_twitch_stream(self, channel: str, stream: dict | None) -> None:
        now = dt.datetime.now()
        if stream is not None:
            self._twitch_live[channel] = now
            self._twitch_offline_since.pop(channel, None)
            text = self._format_stream_status(
                stream.get("title") or "", stream.get("viewer_count") or 0,
                stream.get("started_at") or "")
        else:
            offline = self._twitch_offline_since.get(channel)
            if channel in self._twitch_live and offline is None:
                offline = now  # first poll after it went down: record when
                self._twitch_offline_since[channel] = offline
            self._twitch_live.pop(channel, None)
            text = f"offline since {offline:%H:%M}" if offline else ""
        for tab in self._tabs:
            if tab.twitch_channel == channel:
                tab.header.set_twitch(channel, live=stream is not None)
                tab.header.set_viewer_count(
                    Platform.TWITCH,
                    int(stream.get("viewer_count") or 0) if stream is not None else None)
                tab.set_twitch_status(text)
        dashboard_controller.on_stream(self, channel, stream)  # after _twitch_live is current

    @staticmethod
    def _format_stream_status(title: str, viewers: int, started_at: str) -> str:
        """'Title · 1,234 viewers · up 1:02:03' (parts missing -> dropped)."""
        parts: list[str] = []
        if title:
            parts.append(title)
        if viewers:
            parts.append(f"{viewers:,} viewers")
        if started_at:
            try:
                started = dt.datetime.fromisoformat(started_at.replace("Z", "+00:00"))
                delta = dt.datetime.now(dt.UTC) - started
                total = int(delta.total_seconds())
                if total >= 0:
                    hours, rem = divmod(total, 3600)
                    minutes, seconds = divmod(rem, 60)
                    parts.append(f"up {hours}:{minutes:02d}:{seconds:02d}")
            except ValueError:
                pass  # malformed started_at: skip the uptime part
        return " · ".join(parts) or "live"

    async def shutdown(self) -> None:
        """Stop everything at quit. A step that fails is logged and the others still
        run (AVF-92); the chat logger stops last, whatever happened before it, to
        write the log's tail after the services have stopped."""
        async def stop_overlay() -> None:
            async with self._overlay_lock:  # an apply still running must not restart it
                await self._stop_overlay()

        steps: list[tuple[str, Callable[[], object]]] = []
        if self._update_task is not None:
            steps.append(("update check", self._update_task.cancel))
        steps += [("pin checks", self._stop_pin_checks), ("browser source", stop_overlay)]
        for name, service in (("sending", self._send), ("YouTube", self._youtube),
                              ("Twitch", self._twitch)):
            if service is not None:
                steps.append((name, service.stop))
        try:
            for name, step in steps:
                await _shutdown_step(name, step)
        finally:
            for name, part in (("chat log", self._logger), ("highlights", self._highlights),
                               ("chat search", self._chat_index)):
                if part is not None:
                    await _shutdown_step(name, part.stop)

    def flush_logs_now(self) -> None:
        """Write the chat logs' queued lines now: the quit watchdog calls this from its
        own thread just before it ends the process (AVF-91)."""
        logger = self._logger
        if logger is not None:
            logger.flush_now()

    # -- bridge routing -----------------------------------------------------------------

    def _on_bridge_message(self, msg: Message) -> None:
        return bridge_router.on_bridge_message(self, msg)

    def _render_youtube_emotes(self, msg: Message, twitch_channel: str) -> None:
        return bridge_router.render_youtube_emotes(self, msg, twitch_channel)

    def _on_bridge_event(self, event) -> None:
        return bridge_router.on_bridge_event(self, event)

    def _expire_disable(self, channel: str, login: str, deadline: float | None) -> None:
        return bridge_router.expire_disable(self, channel, login, deadline)

    @staticmethod
    def _restack_clearchat(m: Message, event: ClearChat, count: int) -> None:
        return bridge_router.restack_clearchat(m, event, count)

    def _on_user_state(self, event: UserState) -> None:
        return bridge_router.on_user_state(self, event)

    def _on_youtube_state(self, event: YoutubeState) -> None:
        return bridge_router.on_youtube_state(self, event)

    def _on_connection_state(self, info: dict) -> None:
        return bridge_router.on_connection_state(self, info)

    def _on_auth_state(self, platform: str, ok: bool, detail: str) -> None:
        return bridge_router.on_auth_state(self, platform, ok, detail)

    # -- moderation rights (user card mod actions) ------------------------------------

    def _refresh_youtube_ownership(self) -> None:
        return moderation_controller.refresh_youtube_ownership(self)

    async def _retry_identity(self) -> None:
        return await moderation_controller.retry_identity(self)

    def _on_delete_requested(self, tab: Tab, msg: Message) -> None:
        return moderation_controller.on_delete_requested(self, tab, msg)

    def _on_side_by_side_toggled(self, tab: Tab, enabled: bool) -> None:
        tab.set_side_by_side(enabled)
        self._save_tabs()

    def _on_pin_requested(self, tab: Tab, msg: Message, duration=None) -> None:
        spawn(pin_controller.pin(self, tab, msg, duration))

    def _on_twitch_unpin_requested(self, tab: Tab, message_id: str) -> None:
        spawn(pin_controller.unpin(self, tab, message_id))

    def _start_pin_checks(self) -> None:
        if self._pin_task is None:
            self._pin_task = asyncio.ensure_future(pin_controller.check_loop(self))

    async def _stop_pin_checks(self) -> None:
        task, self._pin_task = self._pin_task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    # -- send path ------------------------------------------------------------------------

    def _queue_send(self, tab: Tab, text: str) -> None:
        if self._send is None:
            return
        reply = tab.consume_reply_prefix(text)  # banner up + "@Name " intact
        if reply is not None:
            rest, parent_id, parent_login = reply
            self._send_text(tab, rest, reply_parent_id=parent_id,
                            reply_parent_login=parent_login)
            return
        if text[:1] in ("/", "."):
            self._run_command(tab, text)
            return
        self._send_text(tab, text)

    def _on_reply_requested(self, tab: Tab, msg: Message) -> None:
        """Context-menu Reply: Twitch sets the reply banner; YouTube has no
        reply protocol, so a plain '@Name ' mention goes into the input."""
        if msg.author is None or msg.is_system:
            return
        name = msg.author.name or msg.author.login
        if msg.platform is not Platform.TWITCH:
            tab.input.insert_mention(name)
            return
        tab.show_reply(msg.id, (msg.author.login or name).lower(), name)

    def _on_search_requested(self, tab: Tab, selection: str, all_tabs: bool) -> None:
        """Ctrl+F: snapshot every visible message ONCE, then open the popup
        (messages arriving after open are excluded — parity)."""
        tabs = self._tabs if all_tabs else [tab]
        entries: list[tuple[Tab, Message]] = [
            (t, msg)
            for t in tabs
            for msg in t.view.message_model.all_messages()
        ]
        if self._search_popup is not None:
            self._search_popup.close()
        self._search_popup = SearchPopup(self._settings, entries, selection, parent=self)
        self._search_popup.go_to_requested.connect(self._on_search_go_to)
        self._search_popup.closed.connect(self._on_search_closed)
        self._search_popup.show_near(self)
        self._search_popup.focus_input()

    def _on_search_go_to(self, tab: Tab, msg: Message) -> None:
        tab.scroll_to_message(msg.id)

    def _on_search_closed(self) -> None:
        self._search_popup = None

    # -- mentions ------------------------------------------------------------------------

    def _open_mentions(self) -> None:
        """/mentions and View > Mentions: the highlight store, newest first."""
        if self._highlights is None:
            return
        entries: list[tuple[Tab, Message]] = []
        for msg in self._highlights.messages():
            for tab in self._tabs_for_message(msg):
                entries.append((tab, msg))
        if self._mentions_popup is not None:
            self._mentions_popup.close()
        self._mentions_popup = MentionsPopup(self._settings, entries, parent=self)
        self._mentions_popup.go_to_requested.connect(self._on_mentions_go_to)
        self._mentions_popup.clear_requested.connect(self._on_mentions_clear)
        self._mentions_popup.closed.connect(self._on_mentions_closed)
        self._mentions_popup.show_near(self)

    def _tabs_for_message(self, msg: Message) -> list[Tab]:
        """Tabs a message would route to (mirrors _on_bridge_message)."""
        if msg.platform is Platform.YOUTUBE:
            return [tab for tab in self._tabs
                    if (msg.channel_id and tab.youtube_live_chat_id == msg.channel_id)
                    or msg.extra.get("watch_key") == tab.tab_key]
        return [tab for tab in self._tabs if tab.twitch_channel == msg.channel_id]

    def _on_highlighted(self, msg: Message) -> None:
        """Live append to the open /mentions popup."""
        if self._mentions_popup is None:
            return
        for tab in self._tabs_for_message(msg):
            self._mentions_popup.append(tab, msg)

    def _on_mentions_go_to(self, tab: Tab, msg: Message) -> None:
        tab.scroll_to_message(msg.id)

    def _on_mentions_clear(self) -> None:
        if self._highlights is not None:
            self._highlights.clear()
        if self._mentions_popup is not None:
            self._mentions_popup.clear()

    def _on_mentions_closed(self) -> None:
        self._mentions_popup = None

    # -- autocomplete + emote picker -------------------------------------------------

    def _completion_source_for(self, tab: Tab):
        """Per-tab (text, cursor) -> CompletionResult, built from the chatter
        index (Twitch snapshot + YouTube chatters), the emote registry and the
        command tables. `:` degrades to emoji-only without a Twitch channel."""
        def source(text: str, cursor: int):
            users = self._chatters_for(tab)
            emotes = (self._twitch.registry.all_emotes()
                      if self._twitch is not None and tab.twitch_channel else [])
            commands = []
            if self._commands is not None:
                commands = self._commands.builtin_names()
                commands += [f"/{cmd.name}" for cmd in self._commands.user_commands]
            return build_candidates(
                text, cursor, users=users, emotes=emotes, commands=commands,
                emojis=emoji_dataset(), reply_prefix=tab.reply_prefix())

        return source

    def _open_emote_picker_for_current(self) -> None:
        widget = self._notebook.currentWidget()
        if isinstance(widget, Tab):
            self._open_emote_picker(widget)

    def _open_emote_picker(self, tab: Tab) -> None:
        if self._twitch is None:
            return
        if self._emote_picker is not None:
            self._emote_picker.close()
        picker = EmotePickerPopup(
            self._settings, self._twitch.registry,
            default_tab="Subs" if tab.twitch_channel else "Emojis", parent=self)
        picker.insert_requested.connect(functools.partial(self._on_picker_insert, tab))
        picker.closed.connect(self._on_emote_picker_closed)
        self._emote_picker = picker
        picker.show_above(tab.input)

    def _on_picker_insert(self, tab: Tab, text: str) -> None:
        tab.input.insert_text(text)

    def _on_emote_picker_closed(self) -> None:
        self._emote_picker = None

    def _run_command(self, tab: Tab, text: str) -> None:
        """Dispatch '/'- and '.'-prefixed input; unhandled (e.g. /me) sends."""
        if self._commands is None:
            self._send_text(tab, text)
            return
        outcome = self._commands.dispatch(text, self._command_context(tab))
        if not outcome.handled:
            self._send_text(tab, text)  # /me and .me pass through to Twitch
            return
        if outcome.system:
            tab.add_message(Message.system(
                outcome.system_platform,
                self._system_channel(tab, outcome.system_platform),
                outcome.system))
        if outcome.send_text:
            self._send_text(
                tab, outcome.send_text,
                reply_parent_id=outcome.reply_parent_id or None,
                reply_parent_login=outcome.reply_parent_login or None,
                force_twitch_only=outcome.twitch_only)
        if outcome.twitch_mod is not None:
            spawn(self._twitch_mod(tab, outcome.twitch_mod))
        if outcome.twitch_helix is not None:
            spawn(self._twitch_helix_command(tab, outcome.twitch_helix))
        if outcome.twitch_unpin:
            spawn(pin_controller.unpin_current(self, tab))

    async def _twitch_mod(self, tab: Tab, action: ModAction) -> None:
        """Ban/timeout/unban through Helix (Twitch removed the IRC forms in
        2023). A ban or timeout comes back as the server's CLEARCHAT, so only
        failures and unbans (which have no IRC echo) add a row."""
        twitch = self._twitch
        helix = twitch.helix if twitch is not None else None
        tokens = twitch.tokens if twitch is not None else None
        if helix is None or tokens is None:
            self._twitch_note(tab, "Connect a Twitch account to moderate.")
            return
        verb = "unban" if action.kind == "unban" else ("timeout" if action.duration else "ban")
        if MODERATION_SCOPE not in tokens.scopes:
            self._grant_note(tab, verb, MODERATION_SCOPE)
            return
        try:
            channel = await helix.user_by_login(tab.twitch_channel)
            if action.by_id:
                user_id = action.user
            else:
                user = await helix.user_by_login(action.user)
                user_id = user["id"] if user else ""
            if not channel or not user_id:
                self._twitch_note(tab, f"No Twitch user named {action.user} — {verb} not sent.")
                return
            if action.kind == "unban":
                await helix.unban_user(channel["id"], tokens.user_id, user_id)
            else:
                await helix.ban_user(channel["id"], tokens.user_id, user_id,
                                     duration=action.duration, reason=action.reason)
        except Exception as exc:
            self._twitch_note(tab, f"Twitch {verb} failed: {exc}")
            return
        if action.kind == "unban":
            self._twitch_note(tab, f"You removed the ban/timeout on {action.user}.")

    # Helix command running lives in twitch_commands.py.
    async def _twitch_helix_command(self, tab: Tab, cmd: HelixCommand) -> None:
        await twitch_commands.twitch_helix_command(self, tab, cmd)

    def _show_user_list(self, tab: Tab, name: str, names: list[str]) -> None:
        twitch_commands.show_user_list(self, tab, name, names)

    def _on_user_list_closed(self) -> None:
        self._user_list_popup = None

    def _twitch_note(self, tab: Tab, text: str) -> None:
        tab.add_message(Message.system(
            Platform.TWITCH, self._system_channel(tab, Platform.TWITCH), text))

    def _grant_note(self, tab: Tab, command: str, scope: str) -> None:
        """The "needs more Twitch permission" row with its Grant permission link."""
        tab.add_message(twitch_permissions.grant_row(
            Platform.TWITCH, self._system_channel(tab, Platform.TWITCH), command, scope))

    def _on_internal_link(self, tab: Tab, url: str) -> None:
        """A chattersyn: link clicked in a chat row: the shared-limit row's
        Settings → Accounts, or Grant permission."""
        if url == quota_texts.SETTINGS_ACCOUNTS_LINK:
            # A click comes from a Qt signal, outside any asyncio task: exec() is safe.
            self._open_settings("Accounts")
            return
        grant = twitch_permissions.parse_grant_link(url)
        twitch = self._twitch
        if grant is None or twitch is None:
            return
        command, scope = grant
        tokens = getattr(twitch, "tokens", None)
        current = list(getattr(tokens, "scopes", None) or [])
        spawn(self._run_twitch_auth(
            twitch_auth.grant_scopes(scope, current), grant=(tab, command),
            block_target=twitch_permissions.grant_target(url)))

    def _command_context(self, tab: Tab) -> CommandContext:
        author = self._twitch.self_author() if self._twitch is not None else None
        return CommandContext(
            twitch_channel=tab.twitch_channel,
            youtube_live_chat_id=tab.youtube_live_chat_id,
            my_login=author.login if author else "",
            my_name=author.name if author else "",
            find_last_from=functools.partial(self._find_last_from, tab),
            clear_view=tab.view.message_model.clear,
            copy_text=lambda text: QApplication.clipboard().setText(text),
            open_url=lambda url: QDesktopServices.openUrl(QUrl(url)),
            open_mentions=self._open_mentions,
            list_chatters=lambda: self._chatters_for(tab),
            open_usercard=lambda login: self._open_usercard_by_login(tab, login),
        )

    def _chatters_for(self, tab: Tab) -> list[str]:
        """Current chatter names for the pair (Twitch + YouTube, deduped)."""
        users: list[str] = []
        if self._chat_index is not None:
            users = self._chat_index.users(tab.twitch_channel)
            if tab.youtube_live_chat_id:
                seen = {name.lower() for name in users}
                for name in self._chat_index.users(tab.youtube_live_chat_id):
                    if name.lower() not in seen:
                        seen.add(name.lower())
                        users.append(name)
        return users

    def _open_usercard_by_login(self, tab: Tab, login: str, *,
                                platform: Platform | None = None, name: str = "",
                                user_id: str = "") -> None:
        """/usercard: open the card from a name (last matching message, or a
        synthesized author when the chatter has no rows in the scrollback).
        `platform` YOUTUBE (an Activity feed entry) forces the YouTube card,
        with `name` and `user_id` for a synthesized author."""
        msg = self._find_last_from(tab, login)
        if msg is not None and platform is not None and msg.platform is not platform:
            msg = None
        if msg is None:
            if platform is Platform.YOUTUBE:
                msg = Message.text(Platform.YOUTUBE, tab.youtube_live_chat_id,
                                   Author(name=name or login, login=login, user_id=user_id),
                                   "")
            elif tab.youtube_live_chat_id and not tab.twitch_channel and platform is None:
                # YouTube-only tab: the card must take the YouTube branch
                # (Ban/Unban/Timeout/Delete) instead of a Twitch layout.
                msg = Message.text(Platform.YOUTUBE, tab.youtube_live_chat_id,
                                   Author(name=login, login=login), "")
            else:
                msg = Message.text(Platform.TWITCH, tab.twitch_channel,
                                   Author(name=login, login=login), "")
            msg.extra["synthetic"] = True  # no real row: no {msg.*} actions
        self._show_usercard(msg, login, from_row=False)

    def _find_last_from(self, tab: Tab, login: str) -> Message | None:
        for msg in reversed(tab.view.message_model.all_messages()):
            if msg.author is not None and msg.author.login.lower() == login:
                return msg
        return None

    def _send_text(self, tab: Tab, text: str, *, reply_parent_id: str | None = None,
                   reply_parent_login: str | None = None,
                   force_twitch_only: bool = False) -> None:
        if self._send is None:
            return
        tab.hide_offer()
        pending_offer = self._offers.pop(tab.tab_key, None)
        if pending_offer is not None:
            self._send.discard_request(pending_offer[0])  # banner hidden: offer void
        tab.input.clear_send_chips()

        youtube_enabled = tab.header.youtube_enabled() and not force_twitch_only
        # force_twitch_only (moderation commands) bypasses the Twitch send
        # toggle: the shield/action implies the mod command must go out even
        # while the user keeps personal sends to one platform.
        twitch_enabled = tab.header.twitch_enabled() or force_twitch_only
        if youtube_enabled and not tab.youtube_live_chat_id:
            tab.add_message(Message.system(
                Platform.YOUTUBE, "",
                "no live chat connected yet — message not sent to YouTube",
                extra={"watch_key": tab.tab_key}))
            youtube_enabled = False  # never silently drop: the row above says why

        if not twitch_enabled and not youtube_enabled:
            if (tab.youtube_target and self._shared_pool_resume_at is not None
                    and tab.header.youtube_send_blocked()):
                # YouTube is what the user wants, but its send toggle waits
                # for the shared quota: say when it comes back.
                tab.add_message(Message.system(
                    Platform.YOUTUBE, tab.youtube_live_chat_id,
                    bridge_router.quota_block_reason(self),
                    extra={"watch_key": tab.tab_key}))
                return
            tab.add_message(Message.system(
                Platform.SYSTEM, tab.twitch_channel,
                "nothing to send to — enable a send toggle"))
            return

        targets = SendTargets(
            twitch_channel=tab.twitch_channel,
            youtube_live_chat_id=tab.youtube_live_chat_id,
            twitch_enabled=twitch_enabled,
            youtube_enabled=youtube_enabled,
        )
        optimistic = self._send.send(
            tab.tab_key, text, targets,
            reply_parent_id=reply_parent_id,
            reply_parent_login=reply_parent_login)
        for msg in optimistic.values():
            tab.add_message(msg)
            # Twitch never echoes own messages, so log them here (AVF-106); a
            # YouTube send reaches the log through its echo on the bridge.
            if self._logger is not None and msg.platform is Platform.TWITCH:
                self._logger.log_row(msg)

    def _on_send_result(self, result: SendResult) -> None:
        tab = self._tab_by_key(result.tab_key)
        if tab is None:
            return
        label = _PLATFORM_LABEL.get(result.platform, "?")
        if result.state == "validation_failed":
            tab.input.show_send_chip(_chip_name(result.platform), "blocked", "error")
            if result.offer is not None:
                self._offers[result.tab_key] = (result.key, result.offer)
                tab.show_offer(
                    f"[{label}] rejected: {result.error}", result.offer_label)
            else:
                tab.add_message(Message.system(
                    result.platform, self._system_channel(tab, result.platform),
                    f"{label} rejected: {result.error}",
                    extra={"watch_key": tab.tab_key}))
        elif result.state == "queued":
            tab.input.show_send_chip(_chip_name(result.platform), "⏳ queued…", "pending")
        elif result.state == "sending":
            tab.input.show_send_chip(_chip_name(result.platform), "⏳ sending…", "pending")
        elif result.state == "retrying":
            tab.input.show_send_chip(
                _chip_name(result.platform),
                f"⏳ retrying in {result.retry_after:.0f} s", "pending",
                cancel=functools.partial(self._send.cancel, result.key, result.platform))
        elif result.state == "sent":
            suffix = " (truncated)" if result.truncated else ""
            tab.input.show_send_chip(_chip_name(result.platform), f"✓{suffix}", "ok")
        elif result.state == "failed":
            tab.input.show_send_chip(_chip_name(result.platform), "failed", "error")
            if result.message_id:
                tab.view.message_model.mark_deleted(result.message_id)
            tab.add_message(Message.system(
                result.platform, self._system_channel(tab, result.platform),
                f"{label} send failed: {result.error}",
                extra={"watch_key": tab.tab_key}))
        elif result.state == "cancelled":
            tab.input.hide_send_chip(_chip_name(result.platform))
            if result.message_id:
                tab.view.message_model.mark_deleted(result.message_id)

    def _accept_offer(self, tab: Tab) -> None:
        pending = self._offers.pop(tab.tab_key, None)
        if pending is None or self._send is None:
            return
        request_key, platform = pending
        tab.hide_offer()
        msg = self._send.send_offer(request_key, platform)
        if msg is not None:
            tab.add_message(msg)

    @staticmethod
    def _system_channel(tab: Tab, platform: Platform) -> str:
        if platform is Platform.TWITCH:
            return tab.twitch_channel
        return tab.youtube_live_chat_id or tab.youtube_video_id or ""

    # -- YouTube account ---------------------------------------------------------------------

    def _warn(self, title: str, text: str) -> None:
        """A warning box that doesn't block, for code running in an asyncio task.
        QMessageBox.warning runs a nested event loop: inside a coroutine, that loop
        resumes other tasks while this one is still running, asyncio refuses them
        ("Cannot enter into task"), they never run again, and quitting then waits
        for them forever (MAS-74). An open Settings owns the box: owned by the main
        window, it opened behind Settings and blocked it. Never a short-lived dialog
        such as a file picker: Qt deletes those when they close, and the box went
        with them (AVF-88)."""
        settings = self._settings_dialog
        parent = settings if settings is not None and settings.isVisible() else self
        box = QMessageBox(QMessageBox.Icon.Warning, title, text,
                          QMessageBox.StandardButton.Ok, parent)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.open()

    def _connect_youtube(self) -> bool:
        return account_controller.connect_youtube(self)

    def _use_own_youtube_client(self) -> bool:
        return account_controller.use_own_youtube_client(self)

    def _stop_using_own_client(self) -> None:
        return account_controller.stop_using_own_client(self)

    async def _run_youtube_auth(self, path: str | None) -> None:
        return await account_controller.run_youtube_auth(self, path)

    def _connect_twitch(self) -> bool:
        return account_controller.connect_twitch(self)

    async def _run_twitch_auth(self, scopes: list[str] | None = None,
                               grant: tuple[Tab, str] | None = None,
                               from_dashboard: bool = False,
                               block_target: tuple[str, str] | None = None) -> None:
        return await account_controller.run_twitch_auth(self, scopes, grant, from_dashboard, block_target)

    # -- Twitch account ---------------------------------------------------------------------

    # -- tabs ------------------------------------------------------------------------

    def _tab_by_key(self, tab_key: str) -> Tab | None:
        for tab in self._tabs:
            if tab.tab_key == tab_key:
                return tab
        return None

    def add_tab(self, twitch_channel: str, youtube_target: str | None,
                side_by_side: bool = False) -> Tab:
        twitch_channel = twitch_channel.strip().lstrip("#@").lower()
        youtube_target = (youtube_target or "").strip()
        tab = Tab(self._settings, twitch_channel, youtube_target)
        self._tabs.append(tab)
        title = _tab_title(twitch_channel, youtube_target)
        self._notebook.add_chat_tab(tab, title)
        tab.usercard_requested.connect(self._show_usercard)
        tab.reply_requested.connect(functools.partial(self._on_reply_requested, tab))
        tab.search_requested.connect(functools.partial(self._on_search_requested, tab))
        tab.offer_accept.connect(functools.partial(self._accept_offer, tab))
        tab.offer_edit.connect(tab.input.focus_input)
        tab.header.send_toggle_changed.connect(
            functools.partial(self._on_send_toggle, tab))
        tab.header.side_by_side_toggled.connect(
            functools.partial(self._on_side_by_side_toggled, tab))
        tab.header.dashboard_clicked.connect(self._dashboard_host.toggle)
        tab.header.set_dashboard_shown(self._dashboard_host.shown)
        tab.delete_requested.connect(functools.partial(self._on_delete_requested, tab))
        tab.pin_requested.connect(functools.partial(self._on_pin_requested, tab))
        tab.twitch_unpin_requested.connect(functools.partial(self._on_twitch_unpin_requested, tab))
        tab.internal_link_activated.connect(functools.partial(self._on_internal_link, tab))
        tab.welcome.connect_twitch.connect(lambda: self._connect_twitch())
        tab.welcome.connect_youtube.connect(lambda: self._connect_youtube())
        tab.welcome.open_channel.connect(lambda: self._new_twitch_tab())
        tab.set_welcome(not self._demo and self._services_started and not self._any_account())
        tab.set_chat_pin_mode(functools.partial(pin_controller.pin_mode, self, tab))
        tab.set_side_by_side(side_by_side)
        # Replay the cached chat-mode label: an already-joined channel gets
        # no fresh ROOMSTATE (the join is a no-op), but the header must
        # still show the current modes.
        tab.header.set_chat_modes(self._roomstate_text.get(twitch_channel, ""))
        if self._shared_pool_resume_at is not None:
            tab.header.set_youtube_send_enabled(False, bridge_router.quota_block_reason(self))
            if self._shared_pool_limit and youtube_target:
                bridge_router.add_quota_row(self, tab, Pool.SHARED, self._shared_pool_resume_at, True)
        self._sync_send_limits(tab)
        self._sync_empty_state()
        dashboard_controller.on_tabs_changed(self)
        eventsub_controller.sync(self)
        self._save_tabs()

        if self._demo:
            feed = FakeFeed(tab, twitch_channel or "redcyberdragon29", "Demo Stream")
            self._feeds.append(feed)
            tab.set_send_handler(feed.handle_send)
            feed.start()
        else:
            tab.set_send_handler(functools.partial(self._queue_send, tab))
            tab.input.set_completion_source(self._completion_source_for(tab))
            tab.input.emote_picker_requested.connect(
                functools.partial(self._open_emote_picker, tab))
            spawn(self._join_twitch(tab))
            if self._youtube is not None and youtube_target:
                tab.youtube_target = youtube_target
                self._youtube.watch(youtube_target, tab.tab_key)
        self._report_visibility()
        return tab

    def _report_visibility(self) -> None:
        """Tell the YouTube service which tab is on screen: the selected tab
        while the window is not minimized (the notebook shows one tab at a time).
        New watches start on-screen, so this runs after every watch()."""
        if self._youtube is None:
            return
        current = self._notebook.currentWidget()
        minimized = self.isMinimized()
        for tab in self._tabs:
            if tab.youtube_target:
                self._youtube.set_on_screen(
                    tab.tab_key, tab is current and not minimized)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._report_visibility()

    async def _join_twitch(self, tab: Tab) -> None:
        if self._twitch is None or not tab.twitch_channel:
            return
        if not await self._twitch.join_channel(tab.twitch_channel):
            tab.add_message(Message.system(
                Platform.TWITCH, tab.twitch_channel,
                "Twitch join limit reached — channel not joined"))

    def _on_send_toggle(self, tab: Tab, platform: str, enabled: bool) -> None:
        # Dual sends cap both platforms at YouTube's 200; Twitch-only
        # restores the 500-codepoint counter.
        self._sync_send_limits(tab)

    def _sync_send_limits(self, tab: Tab) -> None:
        dual = tab.header.twitch_enabled() and tab.header.youtube_enabled()
        tab.input.set_twitch_limit(YOUTUBE_MESSAGE_LIMIT if dual else TWITCH_MESSAGE_LIMIT)

    def _new_streamer_tab(self, side_by_side: bool = False) -> Tab:
        """Stream tab: the signed-in user's own Twitch channel chat (joinable
        while offline) + the live chat of their current YouTube stream, which
        auto-attaches when they go live (waiting placeholder before that)."""
        tab = self.add_tab("", MINE_TARGET, side_by_side=side_by_side)
        self._streamer_tabs.append(tab)
        overlay_controller.bind_overlay(self)
        tab.set_youtube("Your Stream")  # don't leak the "mine:" sentinel into the header
        tab.set_youtube_status("waiting for your live stream…")
        tab.header.show_viewer_counts(True)
        self._bind_streamer_tabs()  # binds immediately if Twitch is already connected
        # add_tab saved before the streamer registry entry existed; re-save so
        # restore records {"type": "streamer"} instead of a plain "mine:" tab.
        self._save_tabs()
        return tab

    def _bind_streamer_tabs(self) -> None:
        """Point every unbound Stream tab's Twitch side at the signed-in
        login. Idempotent (already-bound tabs are skipped) and sticky: a
        later Twitch disconnect keeps the channel (anonymous IRC re-joins it
        read-only) and the title keeps the login."""
        login = ""
        if self._twitch is not None and self._twitch.tokens is not None:
            login = self._twitch.tokens.login
        if not login:
            return
        bound = False
        for tab in self._streamer_tabs:
            if tab.twitch_channel:
                continue
            tab.set_twitch(login)
            self._retitle_tab(tab)
            spawn(self._join_twitch(tab))
            # Live dot + viewer count now, not at the next poll tick.
            spawn(self._poll_twitch_channel(login))
            bound = True
        if bound:
            self._sync_dashboard_channel()  # the current tab may be one of them
            eventsub_controller.sync(self)

    def _retitle_tab(self, tab: Tab) -> None:
        index = self._notebook.indexOf(tab)
        if index >= 0:
            self._notebook.setTabText(
                index, _tab_title(tab.twitch_channel, tab.youtube_target))

    def _rewatch_streamer_tabs(self) -> None:
        """Restart every Stream tab's mine-watch after YouTube (re)auth: the
        running watch loop would otherwise keep polling with its old token
        for up to the full sleep interval."""
        if self._youtube is None:
            return
        for tab in self._streamer_tabs:
            self._youtube.unwatch(tab.tab_key)
            self._youtube.watch(tab.youtube_target, tab.tab_key)
        self._report_visibility()

    def _new_twitch_tab(self) -> None:
        twitch, ok = QInputDialog.getText(self, "New Twitch Tab", "Twitch channel:")
        if not ok:
            return
        twitch = twitch.strip().lstrip("#@").lower()
        if not twitch:  # an empty name opens nothing
            return
        self.add_tab(twitch, None)

    def _new_youtube_tab(self) -> None:
        youtube, ok = QInputDialog.getText(
            self, "New YouTube Tab",
            "YouTube live video URL / video ID / @handle:")
        if not ok:
            return
        youtube = youtube.strip()
        if not youtube:  # a tab with no chats at all would be useless
            return
        self.add_tab("", youtube)

    def _sync_empty_state(self) -> None:
        """Show the link page in place of an empty notebook, and vice versa."""
        self._stack.setCurrentWidget(
            self._empty_tab_page if self._notebook.count() == 0 else self._notebook)

    def _close_tab(self, index: int) -> None:
        if index < 0:
            return
        widget = self._notebook.widget(index)
        self._notebook.removeTab(index)
        if isinstance(widget, Tab) and widget in self._tabs:
            self._tabs.remove(widget)
            if widget in self._streamer_tabs:
                self._streamer_tabs.remove(widget)
                overlay_controller.bind_overlay(self)
            self._offers.pop(widget.tab_key, None)
            self._quota_rows.pop(widget.tab_key, None)
            youtube_dashboard_controller.on_tab_closed(self, widget.tab_key)
            widget.pin_banner.stop()
            still_joined = widget.twitch_channel and any(
                tab.twitch_channel == widget.twitch_channel for tab in self._tabs)
            if not still_joined:
                if self._twitch is not None and widget.twitch_channel:
                    self._twitch.part(widget.twitch_channel)  # only part when no other tab joins it
                if widget.twitch_channel:
                    # The chat-mode label cache is stale once nothing joins
                    # the channel: modes may change while unjoined, and a
                    # refused re-join (90-channel cap) would replay the old
                    # label forever.
                    self._roomstate_text.pop(widget.twitch_channel, None)
                    self._roomstate.pop(widget.twitch_channel, None)
            if self._youtube is not None:
                self._youtube.unwatch(widget.tab_key)
        # Drop feeds for closed tabs (stop their tasks).
        remaining: list[FakeFeed] = []
        for feed in self._feeds:
            if feed.tab is widget:
                feed.stop()
            else:
                remaining.append(feed)
        self._feeds = remaining
        self._sync_empty_state()
        dashboard_controller.on_tabs_changed(self)
        eventsub_controller.sync(self)
        self._save_tabs()

    # -- actions -----------------------------------------------------------------------

    def _toggle_theme(self) -> None:
        current = self._settings.get("theme", "dark")
        new_theme = "light" if current == "dark" else "dark"
        self._settings.set("theme", new_theme)
        theme.apply(QApplication.instance(), new_theme, self._settings.get("ui_scale", 1.0))
        self._settings.save()

    def _zoom(self, factor: float, reset: bool = False) -> None:
        scale = 1.0 if reset else self._settings.get("ui_scale", 1.0) * factor
        self._settings.set("ui_scale", scale)
        theme.apply(QApplication.instance(), self._settings.get("theme", "dark"), scale)
        self._settings.save()

    def eventFilter(self, obj, event):  # noqa: N802 — Qt override
        if event.type() == QEvent.Type.Quit and obj is QApplication.instance():
            # Ctrl+Q closes every window in no fixed order: the detached
            # dashboard window must not read its close as an Attach.
            self._dashboard_host.quitting()
            # Qt's own handling would close every window and then stop the event
            # loop at once, before app._main's async shutdown has run. Close the
            # windows only: lastWindowClosed starts the shutdown, and its end
            # stops the loop (MAS-74).
            QApplication.closeAllWindows()
            return True
        if event.type() == QEvent.Type.Wheel and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta:
                self._zoom(1.1 if delta > 0 else 1 / 1.1)
            return True  # Ctrl+wheel zooms instead of scrolling the view under it
        return super().eventFilter(obj, event)

    def _on_theme_changed(self) -> None:
        for tab in self._tabs:
            tab.refresh_visuals()

    def _show_usercard(self, msg: Message, login: str, *, from_row: bool = True) -> None:
        """Username click: card at the cursor, Helix/YouTube data pushed in async.
        from_row=False: opened by name (/usercard, mods/VIPs list), so no
        "Delete message" button even when the scrollback has a row."""
        if msg.author is None:
            return
        tabs = self._tabs_for_message(msg)
        if not tabs:
            return
        tab = tabs[0]
        author = msg.author
        me = self._twitch.self_author() if self._twitch is not None else None
        if msg.platform is Platform.YOUTUBE:
            # The Twitch self login is meaningless for YouTube rows: self =
            # the connected account's own channel id (docs/m4.md: mod buttons
            # never target yourself).
            my_id = self._youtube.self_channel_id() if self._youtube is not None else ""
            is_self = bool(my_id and author.user_id
                           and my_id.lower() == author.user_id.lower())
        else:
            is_self = bool(me and (me.login or "").lower() == (author.login or login).lower())
        target = UsercardTarget(
            platform=msg.platform,
            login=(author.login or login).lower() or login,
            display_name=author.name or login,
            user_id=author.user_id,
            avatar_url=author.avatar_url,
            color=author.color,
            is_self=is_self,
            channel_id=msg.channel_id,
        )
        recent = [(tab, m) for m in
                  recent_messages_for(tab.view.message_model.all_messages(), target.login)]
        if self._usercard_popup is not None:
            self._usercard_popup.close()
        if msg.platform is Platform.TWITCH:
            self_is_mod = bool(tab.twitch_channel) and self._moderation.has_twitch_rights(
                tab.twitch_channel)
        else:
            self_is_mod = bool(tab.youtube_live_chat_id) and self._moderation.has_youtube_rights(
                tab.youtube_live_chat_id)
        popup = UsercardPopup(
            self._settings, target, recent, parent=self,
            self_is_mod=self_is_mod,
            custom_actions=self._usercard_custom_actions(tab, msg, target),
            delete_message_id=(msg.id if from_row and msg.platform is Platform.TWITCH
                               and self_is_mod and self._is_own_message(msg, target)
                               else ""),
            ignored=self._safety.is_ignored(target.platform, target.user_id),
        )
        popup.action_requested.connect(
            functools.partial(self._on_usercard_action, tab, target))
        popup.ignore_toggled.connect(
            functools.partial(chat_safety_controller.on_card_ignore, self, target))
        popup.closed.connect(self._on_usercard_closed)
        self._usercard_popup = popup
        popup.show_at_cursor()
        spawn(
            self._enrich_usercard(popup, target, tab.twitch_channel, self_is_mod))

    @staticmethod
    def _is_own_message(msg: Message, target: UsercardTarget) -> bool:
        """True when the card was opened from a real message by the target
        (not an @mention click, a system row or a synthetic /usercard one)."""
        return (msg.author is not None and not msg.is_system
                and not msg.extra.get("synthetic")
                and (msg.author.login or "").lower() == target.login)

    def _usercard_custom_actions(self, tab: Tab, msg: Message,
                                 target: UsercardTarget) -> list[dict]:
        """Settings → Moderation templates, fully expanded for this card
        ({user.*}, {channel.name}, and {msg.id}/{msg.text} from the row the
        card was opened from). Templates that need a message are left out
        when there is no real message from the target (an @mention click, or
        a /usercard with nothing in the scrollback) — they'd act on the wrong
        message or an empty id."""
        own_message = self._is_own_message(msg, target)
        variables = {
            "user.name": target.display_name,
            "user.login": target.login,
            "msg.id": msg.id if own_message else "",
            "msg.text": msg.plain if own_message else "",
            "channel.name": tab.twitch_channel,
        }
        actions: list[dict] = []
        for entry in self._settings.get("moderation_actions", []) or []:
            if not isinstance(entry, dict) or not entry.get("name"):
                continue
            template = str(entry.get("template") or "")
            if "{msg." in template and not own_message:
                continue
            try:
                text = expand_placeholders(template, [], variables)
            except Exception:
                continue
            if text.strip():
                actions.append({"name": str(entry["name"]), "template": text})
        return actions

    def _on_usercard_action(self, tab: Tab, target: UsercardTarget, text: str) -> None:
        if target.platform is Platform.TWITCH:
            # Twitch mod commands run through Helix (_twitch_mod /
            # _twitch_helix_command) via the command controller.
            self._run_command(tab, text)
            return
        cmd = text.split()[0] if text.split() else ""
        if not target.user_id and cmd != "/delete":
            # Server-side actions need the channel id (liveChatBans can't
            # look users up by name); /delete is a local hide that only
            # needs the login.
            moderation_controller.yt_note(self, tab, f"no channel id recorded for {target.display_name} — action skipped")
            return
        if cmd == "/ban":
            spawn(moderation_controller.yt_ban(self, tab, target.user_id))
        elif cmd == "/unban":
            spawn(moderation_controller.yt_unban(self, tab, target.user_id, target.display_name))
        elif cmd == "/timeout":
            spawn(moderation_controller.yt_ban(self, tab, target.user_id, duration=300))
        elif cmd == "/delete":
            # The chat the card's row came from (falls back to the tab id
            # for synthesized cards): rows survive a UNAVAILABLE/ENDED that
            # clears the tab id, and the local hide must keep working.
            moderation_controller.yt_hide_user(self, tab, target.channel_id or tab.youtube_live_chat_id,
                               target.login, target.display_name)

    def _on_usercard_live(self, msg: Message) -> None:
        """Recent-messages live append while the card is open."""
        popup = self._usercard_popup
        if popup is None or msg.author is None:
            return
        if (msg.author.login or "").lower() != popup.target.login.lower():
            return
        for tab in self._tabs_for_message(msg):
            popup.append_recent((tab, msg))
            break

    def _on_usercard_closed(self) -> None:
        self._usercard_popup = None

    # User-card enrichment lives in usercard_controller.py.
    async def _enrich_usercard(self, popup: UsercardPopup, target: UsercardTarget,
                               channel: str, self_is_mod: bool) -> None:
        await usercard_controller.enrich_usercard(self, popup, target, channel, self_is_mod)

    async def _enrich_twitch_usercard(self, popup: UsercardPopup, target: UsercardTarget,
                                      channel: str, self_is_mod: bool) -> None:
        await usercard_controller.enrich_twitch_usercard(
            self, popup, target, channel, self_is_mod)

    async def _usercard_follower_total(self, popup: UsercardPopup, user_id: str) -> None:
        await usercard_controller.usercard_follower_total(self, popup, user_id)

    async def _usercard_follow_date(self, popup: UsercardPopup, user_id: str,
                                    channel: str, self_is_mod: bool) -> None:
        await usercard_controller.usercard_follow_date(self, popup, user_id, channel, self_is_mod)

    async def _enrich_youtube_usercard(self, popup: UsercardPopup,
                                       target: UsercardTarget) -> None:
        await usercard_controller.enrich_youtube_usercard(self, popup, target)

    def _warn_secrets_fallback(self, path: Path) -> None:
        # Deferred: this fires from inside a sign-in or token-refresh call. The window
        # is the timer's context, so a window that went away drops it (AVF-87).
        QTimer.singleShot(0, self, lambda: QMessageBox.warning(
            self, "ChatterSyn",
            "No system keyring is available, so your sign-in tokens are stored "
            f"unencrypted in:\n{path}\n\n"
            "On Linux, install and unlock gnome-keyring or KWallet, sign in "
            "again, then delete that file."))

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            "About ChatterSyn",
            f"<b>ChatterSyn {version()}</b><br>"
            "A Chatterino-style chat client for Twitch + YouTube live chat. "
            "One input, two chats.<br><br>"
            f'<a href="{links.SITE}">Homepage</a> · '
            f'<a href="{links.PRIVACY_POLICY}">Privacy policy</a> · '
            f'<a href="{links.TERMS}">Terms</a><br><br>'
            "Licenses, YouTube terms and the diagnostic log: Settings → About.",
        )

    def closeEvent(self, event) -> None:
        for feed in self._feeds:
            feed.stop()
        self._save_tabs()
        self._save_geometry()
        dashboard_controller.stop(self)
        eventsub_controller.shutdown(self)
        self._dashboard_host.save()
        self._dashboard_host.quitting()
        self._dashboard_host.window.close()
        super().closeEvent(event)

    def _save_tabs(self) -> None:
        """Persist the open tabs in the restore format: {"type": "streamer"}
        for Stream tabs (their Twitch side re-binds from live tokens), and
        {twitch_channel, youtube: {video_id}} for plain tabs. Called on every
        tab mutation and at close, so a crash still restores the last state.
        Demo mode never writes — running --demo must not clobber real tabs."""
        if self._demo:
            return
        saved = []
        for tab in self._tabs:
            if tab in self._streamer_tabs:
                entry: dict = {"type": "streamer"}
            else:
                entry = {"twitch_channel": tab.twitch_channel}
                target = (tab.youtube_target or "").strip()
                if target:
                    entry["youtube"] = {"video_id": target}
            if tab.side_by_side():
                entry["side_by_side"] = True
            saved.append(entry)
        self._settings.set("tabs", saved)
        self._settings.save()


def _chip_name(platform: Platform) -> str:
    return "twitch" if platform is Platform.TWITCH else "youtube"
