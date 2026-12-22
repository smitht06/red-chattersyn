"""MainWindow: the one window. It owns the services (outside demo mode), the notebook
of tabs and the controllers that do the work; ARCHITECTURE.md maps who does what."""

from __future__ import annotations

import inspect
import logging
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QEvent, QSettings, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QMainWindow,
    QMessageBox,
)

from .. import edition, version
from ..config import SecretsStore, Settings, config_dir
from ..core.async_tools import bridge, spawn
from ..models import Message, Platform
from ..services.autocomplete import ChatIndex
from ..services.commands import CommandController, load_user_commands
from ..services.highlights import HighlightController
from ..services.logger import ChatLogger
from ..services.send import SendCoordinator
from ..services.twitch.auth import DEFAULT_TWITCH_CLIENT_ID
from ..services.twitch.service import TwitchService
from ..services.youtube.service import YouTubeService
from . import theme
from .account_controller import AccountController
from .bridge_router import BridgeRouter
from .dashboard_actions import QuickActionsController
from .dashboard_controller import DashboardController
from .eventsub_controller import EventSubController
from .fake_feed import FakeFeed
from .input_controller import InputController
from .menus import MenuController
from .moderation_controller import ModerationController
from .notebook import Notebook
from .notices import UpdateChecker
from .overlay_controller import OverlayController
from .pin_controller import PinController
from .popups import PopupController
from .settings_dialog import SettingsDialog
from .tab import Tab
from .usercard_controller import UsercardController
from .youtube_dashboard_controller import YouTubeDashboardController

log = logging.getLogger(__name__)


async def _shutdown_step(name: str, step: Callable[[], object]) -> None:
    """One step of MainWindow.shutdown: an error is logged, never raised, so the
    remaining steps run."""
    try:
        result = step()
        if inspect.isawaitable(result):
            await result
    except Exception:
        log.exception("Shutdown step failed: %s", name)


class MainWindow(QMainWindow):
    """The menu bar, the notebook of tabs and the status bar. Its controllers (public
    attributes) do the work; they reach each other through the window."""

    def __init__(self, settings: Settings, demo: bool = False,
                 qsettings: QSettings | None = None):
        self.qsettings = qsettings or QSettings()
        super().__init__()
        self.settings = settings
        self.moderation = ModerationController(self)
        self.demo = demo

        self.overlay = OverlayController(self)
        self.pins = PinController(self)
        # The welcome panel waits for the services' first sign-in check, so a
        # returning user never sees it flash while saved logins load.
        self.services_started = False

        self.feeds: list[FakeFeed] = []
        self.twitch: TwitchService | None = None
        self.youtube: YouTubeService | None = None
        self.send: SendCoordinator | None = None
        self.logger: ChatLogger | None = None
        self.commands: CommandController | None = None
        self.highlights: HighlightController | None = None

        self.chat_index: ChatIndex | None = None
        self.router = BridgeRouter(self)
        self.accounts = AccountController(self)
        self.input = InputController(self)
        self.usercards = UsercardController(self)
        self.popups = PopupController(self)
        self.menus = MenuController(self)
        self.updates = UpdateChecker(self)
        self.eventsub = EventSubController(self)
        self.quick_actions = QuickActionsController(self)
        self.youtube_dashboard = YouTubeDashboardController(self)

        # The Settings dialog while it is open: its account rows follow sign-ins.
        self.settings_dialog: SettingsDialog | None = None

        self.setWindowTitle(f"ChatterSyn {version()}")
        self.resize(1080, 720)

        self.secrets = SecretsStore(config_dir(), on_fallback=self._warn_secrets_fallback)
        if not demo:
            # A keyring that works again takes over a leftover plaintext
            # secrets.json before any service reads its tokens.
            self.secrets.migrate_file_to_keyring()
            self.twitch = TwitchService(settings, self.secrets)
            self.youtube = YouTubeService(settings, self.secrets)
            self.send = SendCoordinator(
                self.twitch.send, self.youtube.send, settings,
                twitch_author=self.twitch.self_author,
                youtube_author=self.youtube.self_author,
                emote_registry=self.twitch.registry,
            )
            self.send.start()
            self.logger = ChatLogger(settings)
            self.logger.start()
            # Before the bridge->tab router connects below: the controller sets
            # HIGHLIGHTED so rows first paint in the highlighted state.
            self.highlights = HighlightController(settings)
            self.highlights.set_identity_provider(self.twitch.self_author)
            self.highlights.set_skip(self.moderation.skip_predicate())
            self.highlights.start(self)
            self.highlights.highlighted.connect(self.popups.on_highlighted)
            self.commands = CommandController(settings, load_user_commands(config_dir()))
            self.chat_index = ChatIndex()
            self.chat_index.start()

        self.notebook = Notebook(self)
        self.setCentralWidget(self.notebook.stack)
        self.notebook.sync_empty_state()

        self.dashboard = DashboardController(self)
        self.menus.build()
        self.menus.rebind()
        QApplication.instance().installEventFilter(self)
        self._restore_geometry()
        self.dashboard.host.apply_saved_state()
        self.dashboard.sync_channel()
        self.statusBar().showMessage(
            "Demo mode: sample chat, nothing is sent"
            if demo
            else "Connecting to Twitch…"
        )
        self.statusBar().addPermanentWidget(self.updates.notice)

        if not demo:
            self.router.connect_bridge()
            bridge.message.connect(self.usercards.on_usercard_live)
            bridge.send_result.connect(self.input.on_send_result)
            spawn(self._start_services())
            if not edition.is_app_store():  # App Store updates come from the App Store
                self.updates.task = spawn(self.updates.loop())

        saved_tabs = self.settings.get("tabs") or []
        if saved_tabs and self.settings.get("general.restore_tabs", True):
            for tab_conf in saved_tabs:
                if tab_conf.get("type") == "streamer":
                    # A saved Stream tab: the stored twitch_channel is stale
                    # (or empty) — binding re-derives it from live tokens.
                    self.notebook.new_streamer_tab(side_by_side=tab_conf.get("side_by_side", False))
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
            self.notebook.new_streamer_tab()

        theme.theme_notifier.changed.connect(self._on_theme_changed)
        self._announce_settings_problem()
        spawn(self.overlay.apply())

    def _announce_settings_problem(self) -> None:
        """Settings.load recovered from a damaged settings.json: say so once."""
        problem = getattr(self.settings, "load_problem", "")
        if not problem:
            return
        self.statusBar().showMessage(problem)
        if self.notebook.tabs:
            tab = self.notebook.tabs[0]
            tab.add_message(Message.system(
                Platform.SYSTEM, tab.system_channel(Platform.TWITCH), problem))

    def open_settings(self, page: str | None = None) -> None:
        """Settings, on the page called `page` (default: the first, General)."""
        twitch_status, youtube_status = "Not connected", "Not connected"
        if not self.demo:
            twitch_status = self.accounts.twitch_account_status()
            youtube_status = self.accounts.youtube_account_status()
        dialog = SettingsDialog(
            self.settings, config_dir(),
            twitch_status=twitch_status,
            browser_source_status=self.overlay.status,
            youtube_status=youtube_status,
            youtube_api_key="" if self.demo else (self.secrets.get("youtube_api_key") or ""),
            youtube_api_key_note=(
                "" if self.demo or self.youtube is None
                else self.youtube.api_key_problem()),
            on_youtube_api_key=None if self.demo else self._save_youtube_api_key,
            connect_twitch=None if self.demo else self.accounts.connect_twitch,
            disconnect_twitch=None if self.demo else self.accounts.disconnect_twitch_account,
            connect_youtube=None if self.demo else self.accounts.connect_youtube,
            disconnect_youtube=None if self.demo else self.accounts.disconnect_youtube_account,
            use_own_youtube_client=None if self.demo else self.accounts.use_own_youtube_client,
            has_own_client=(not self.demo and self.youtube is not None
                            and self.youtube.auth.has_own_client()),
            stop_using_own_client=None if self.demo else self.accounts.stop_using_own_client,
            chat_safety=self.moderation.safety,
            parent=self,
        )
        if page:  # a QAction's triggered(bool) may pass False here
            dialog.show_page(page)
        self.settings_dialog = dialog
        try:
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
        finally:
            self.settings_dialog = None
            dialog.deleteLater()  # it belongs to the window: without this, every
            # Settings ever opened stayed in memory until quitting
        if accepted:
            for person in dialog.removed_people():  # what the card's Unignore does
                self.moderation.unignore(person.platform, person.user_id)
            self.moderation.safety.set_hidden_words(dialog.hidden_words())
            self._apply_settings()

    def _save_youtube_api_key(self, value: str) -> None:
        """The Data API key lives in the keyring — an API key in settings.json
        is too leakable."""
        if value:
            self.secrets.set("youtube_api_key", value)
        else:
            self.secrets.delete("youtube_api_key")

    def _apply_settings(self) -> None:
        """Push the just-accepted settings snapshot into the live UI."""
        spawn(self.overlay.apply())
        theme.apply(QApplication.instance(), self.settings.get("theme", "dark"),
                    self.settings.get("ui_scale", 1.0))
        scrollback = int(self.settings.get("scrollback", 1000) or 1000)
        for tab in self.notebook.tabs:
            # Existing models trim to the new cap on their next flush; new
            # tabs read the setting at construction.
            tab.view.message_model.max_messages = scrollback
        self.menus.rebind()
        if not self.settings.get("updates.check", True):
            self.updates.notice.clear()
        if self.demo:
            return
        if self.twitch is not None:
            # The client_id was snapshotted when the service was built —
            # refresh it so Connect works without a restart, and rebuild the
            # Helix client if the settings override changed.
            self.twitch.auth.client_id = (
                self.settings.get("twitch.client_id") or DEFAULT_TWITCH_CLIENT_ID
            )
            spawn(self.twitch.rebuild_helix())
        if self.youtube is not None:
            # The API key was snapshotted at service construction — refresh it
            # from the keyring so a changed key applies without a restart.
            self.youtube.set_api_key(self.secrets.get("youtube_api_key") or "")
        if self.commands is not None:
            self.commands.set_user_commands(load_user_commands(config_dir()))

    def _restore_geometry(self) -> None:
        geometry = self.qsettings.value("main_window/geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)
        state = self.qsettings.value("main_window/state")
        if state is not None:
            self.restoreState(state)

    def _save_geometry(self) -> None:
        self.qsettings.setValue("main_window/geometry", self.saveGeometry())
        self.qsettings.setValue("main_window/state", self.saveState())

    async def _start_services(self) -> None:
        assert self.twitch is not None
        try:
            await self.twitch.start()
            # Not over the "retrying…" text start() may have set, nor over an
            # announced sign-in problem.
            if not self.twitch.unreachable and not self.accounts.twitch_auth_problem:
                self.statusBar().showMessage(
                    "Twitch connected (read-only — connect an account to send)", 8000)
        except Exception as exc:
            log.error("Twitch service start failed: %s", exc)
            self.statusBar().showMessage(f"Twitch: {exc}")
            for tab in self.notebook.tabs:
                tab.add_message(
                    Message.system(Platform.TWITCH, tab.twitch_channel,
                                   f"Twitch unavailable: {exc}"))
        # Stream tabs restored before the services started: bind their Twitch
        # side now that validated tokens (if any) are in place.
        self.notebook.bind_streamer_tabs()
        # Tokens loaded without an auth_state: the dashboard re-reads its page.
        self.dashboard.sync_channel()
        self.eventsub.on_account_changed()
        spawn(self.moderation.sync_block_list())
        if self.youtube is not None:
            try:
                await self.youtube.start()
                # start() awaits the identity load, so the ownership check
                # can run deterministically now — a LIVE event may already
                # have arrived before the identity was known.
                self.moderation.refresh_youtube_ownership()
            except Exception as exc:
                log.error("YouTube service start failed: %s", exc)
        # Live-status poller: the loop body skips ticks while the Helix
        # client is missing (no app credentials yet), so a late create via
        # the settings dialog is picked up automatically.
        spawn(self.notebook.poll_twitch_live())
        self.pins.start_checks()
        self._mark_services_started()

    def _mark_services_started(self) -> None:
        self.services_started = True
        self.update_welcome()

    def any_account(self) -> bool:
        """Whether a Twitch or YouTube account is signed in."""
        return (getattr(self.twitch, "tokens", None) is not None
                or getattr(self.youtube, "tokens", None) is not None)

    def update_welcome(self) -> None:
        """Welcome panel in every chat-less tab while no account is connected.
        Never in demo mode: it has sample chat and can't connect accounts."""
        visible = not self.demo and self.services_started and not self.any_account()
        for tab in self.notebook.tabs:
            tab.set_welcome(visible)

    async def shutdown(self) -> None:
        """Stop everything at quit. A step that fails is logged and the others still
        run; the chat logger stops last, whatever happened before it, to
        write the log's tail after the services have stopped."""
        steps: list[tuple[str, Callable[[], object]]] = []
        if self.updates.task is not None:
            steps.append(("update check", self.updates.task.cancel))
        steps += [("pin checks", self.pins.stop_checks), ("browser source", self.overlay.stop)]
        for name, service in (("sending", self.send), ("YouTube", self.youtube),
                              ("Twitch", self.twitch)):
            if service is not None:
                steps.append((name, service.stop))
        try:
            for name, step in steps:
                await _shutdown_step(name, step)
        finally:
            for name, part in (("chat log", self.logger), ("highlights", self.highlights),
                               ("chat search", self.chat_index)):
                if part is not None:
                    await _shutdown_step(name, part.stop)

    def flush_logs_now(self) -> None:
        """Write the chat logs' queued lines now: the quit watchdog calls this from its
        own thread just before it ends the process."""
        logger = self.logger
        if logger is not None:
            logger.flush_now()

    def on_side_by_side_toggled(self, tab: Tab, enabled: bool) -> None:
        """Show the tab's two chats side by side (or merged) and remember it."""
        tab.set_side_by_side(enabled)
        self.notebook.save_tabs()

    def warn(self, title: str, text: str) -> None:
        """A warning box that doesn't block, for code in an asyncio task: the nested
        event loop of QMessageBox.warning wedges the other tasks. An open Settings owns
        the box (else it opens behind it); never a short-lived dialog, which takes it along."""
        settings = self.settings_dialog
        parent = settings if settings is not None and settings.isVisible() else self
        box = QMessageBox(QMessageBox.Icon.Warning, title, text,
                          QMessageBox.StandardButton.Ok, parent)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.open()

    def add_tab(self, twitch_channel: str, youtube_target: str | None,
                side_by_side: bool = False) -> Tab:
        """Open a tab (see Notebook.add_tab)."""
        return self.notebook.add_tab(twitch_channel, youtube_target, side_by_side)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self.notebook.report_visibility()

    def eventFilter(self, obj, event):  # noqa: N802 — Qt override
        if event.type() == QEvent.Type.Quit and obj is QApplication.instance():
            # Ctrl+Q closes every window in no fixed order: the detached
            # dashboard window must not read its close as an Attach.
            self.dashboard.host.quitting()
            # Qt's own handling would close every window and then stop the event
            # loop at once, before app._main's async shutdown has run. Close the
            # windows only: lastWindowClosed starts the shutdown, and its end
            # stops the loop.
            QApplication.closeAllWindows()
            return True
        if event.type() == QEvent.Type.Wheel and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta:
                self.menus.zoom(1.1 if delta > 0 else 1 / 1.1)
            return True  # Ctrl+wheel zooms instead of scrolling the view under it
        return super().eventFilter(obj, event)

    def _on_theme_changed(self) -> None:
        for tab in self.notebook.tabs:
            tab.refresh_visuals()

    def _warn_secrets_fallback(self, path: Path) -> None:
        # Deferred: this fires from inside a sign-in or token-refresh call. The window
        # is the timer's context, so a window that went away drops it.
        QTimer.singleShot(0, self, lambda: QMessageBox.warning(
            self, "ChatterSyn",
            "No system keyring is available, so your sign-in tokens are stored "
            f"unencrypted in:\n{path}\n\n"
            "On Linux, install and unlock gnome-keyring or KWallet, sign in "
            "again, then delete that file."))

    def closeEvent(self, event) -> None:
        for feed in self.feeds:
            feed.stop()
        self.notebook.save_tabs()
        self._save_geometry()
        self.dashboard.stop()
        self.eventsub.shutdown()
        self.dashboard.host.save()
        self.dashboard.host.quitting()
        self.dashboard.host.window.close()
        super().closeEvent(event)
