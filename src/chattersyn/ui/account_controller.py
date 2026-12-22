"""Twitch and YouTube accounts from the window: Connect, the Twitch permission chooser
and its "Grant permission" rows, the own Google client, the browser sign-ins and the
Settings → Accounts rows."""

from __future__ import annotations

import json
import logging
import urllib.parse
from typing import TYPE_CHECKING

from PySide6.QtCore import QFile, QIODevice, QObject, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from .. import edition
from ..core.async_tools import bridge, spawn
from ..models import Message, Platform, TextRun
from ..services.twitch import auth as twitch_auth
from ..services.twitch.auth import BLOCKS_MANAGE_SCOPE, LEVELS, TwitchAuthError
from ..services.youtube.auth import NO_CLIENT_ID, NOT_A_CLIENT_FILE, YouTubeAuthError
from . import notices

if TYPE_CHECKING:
    from .main_window import MainWindow
    from .tab import Tab

log = logging.getLogger(__name__)

# Sign-in asks for one of three cumulative levels (services/twitch/auth.py LEVELS);
# "Chat + moderate" is preselected: moderators are a main audience.
DEFAULT_LEVEL = "moderate"

# The link in a "Grant permission" row: ChatView hands chattersyn: links to the window.
GRANT_PREFIX = "chattersyn:grant-twitch?"
GRANTED_ROW = "Twitch permission granted — try /{command} again."
BLOCK_COMMAND = "block"  # the grant link of the row an ignore adds (chat safety)
BLOCK_GRANTED_ROW = "Twitch permission granted — {name} is blocked on Twitch too."
BLOCK_FAILED_ROW = "Twitch permission granted, but couldn't block {name} on Twitch: {reason}."

# (level, choice label, what it allows)
LEVEL_CHOICES: list[tuple[str, str, str]] = [
    ("chat", "Chat", "Read and send chat messages, and block people."),
    ("moderate", "Chat + moderate",
     "Also moderate where you're a moderator: bans, timeouts, deleting and pinning "
     "messages, announcements, chat modes, warnings, shoutouts, shield mode and "
     "follow dates."),
    ("channel", "Chat + moderate + my channel",
     "Also run your own channel: raids, ads, title, category, stream markers, "
     "moderators, VIPs, channel-point redemptions and hype trains."),
]


def read_picked_file(path: str) -> str:
    """The text of a file picked in a file dialog, read through QFile: in the App Store
    sandbox only Qt's file engine holds the picker's access (a plain read gets EPERM)."""
    file = QFile(path)
    if not file.open(QIODevice.OpenModeFlag.ReadOnly):
        raise OSError(f"{file.errorString()}: {path}")
    try:
        return file.readAll().data().decode("utf-8")
    finally:
        file.close()


class PermissionChooser(QDialog):
    """Pick the Twitch permission level before sign-in opens the browser."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Connect Twitch")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("What will you use ChatterSyn for on Twitch?", self))
        self._group = QButtonGroup(self)
        self._levels: dict[QRadioButton, str] = {}
        for level, label, line in LEVEL_CHOICES:
            radio = QRadioButton(label, self)
            radio.setChecked(level == DEFAULT_LEVEL)
            self._group.addButton(radio)
            self._levels[radio] = level
            layout.addWidget(radio)
            detail = QLabel(line, self)
            detail.setWordWrap(True)
            detail.setIndent(22)
            detail.setStyleSheet("color: #8a8a8a;")
            layout.addWidget(detail)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel", self)
        cancel.clicked.connect(self.reject)
        proceed = QPushButton("Continue", self)
        proceed.setDefault(True)
        proceed.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(proceed)
        layout.addLayout(buttons)
        self.setWindowModality(Qt.WindowModality.ApplicationModal)

    def selected_level(self) -> str:
        """The checked level."""
        checked = self._group.checkedButton()
        return self._levels.get(checked, DEFAULT_LEVEL)


def choose_level(parent: QWidget | None) -> str | None:
    """Show the chooser; the chosen level, or None when cancelled."""
    dialog = PermissionChooser(parent)
    try:
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return dialog.selected_level()
    finally:
        dialog.deleteLater()


# -- "Grant permission" rows -----------------------------------------------------------


def grant_link(command: str, scope: str, **fields: str) -> str:
    """The chattersyn: link that signs in again with `scope` for `command`."""
    return GRANT_PREFIX + urllib.parse.urlencode({"command": command, "scope": scope,
                                                  **fields})


def parse_grant_link(url: str) -> tuple[str, str] | None:
    """(command, scope) of a grant link, or None for anything else."""
    if not url.startswith(GRANT_PREFIX):
        return None
    query = urllib.parse.parse_qs(url[len(GRANT_PREFIX):])
    command = (query.get("command") or [""])[0]
    scope = (query.get("scope") or [""])[0]
    return (command, scope) if command and scope else None


def grant_target(url: str) -> tuple[str, str] | None:
    """(user id, name) of the person a block grant link is for, else None."""
    grant = parse_grant_link(url)
    if grant is None or grant[0] != BLOCK_COMMAND:
        return None
    query = urllib.parse.parse_qs(url[len(GRANT_PREFIX):])
    user_id = (query.get("user_id") or [""])[0]
    return (user_id, (query.get("name") or [user_id])[0]) if user_id else None


def grant_row(platform: Platform, channel: str, command: str, scope: str) -> Message:
    """The system row for a command whose permission the login lacks."""
    text = f"ChatterSyn needs more Twitch permission for /{command}. "
    msg = Message.system(platform, channel, text + "Grant permission")
    msg.runs = [TextRun(text), TextRun("Grant permission", link=grant_link(command, scope))]
    return msg


def block_grant_row(platform: Platform, channel: str, user_id: str, name: str) -> Message:
    """The row an ignore adds when the login lacks the block permission."""
    text = f"Blocking {name} on Twitch too needs a new Twitch permission. "
    msg = Message.system(platform, channel, text + "Grant permission")
    link = grant_link(BLOCK_COMMAND, BLOCKS_MANAGE_SCOPE, user_id=user_id, name=name)
    msg.runs = [TextRun(text), TextRun("Grant permission", link=link)]
    return msg


class AccountController(QObject):
    """Sign-in and sign-out for the window: every Connect button, the browser flows,
    the own Google client and the Settings account rows. A child of the window."""

    def __init__(self, win: MainWindow):
        super().__init__(win)
        self._win = win
        # "Twitch: can't reach Twitch — retrying…" is up in the status bar.
        self.twitch_retrying = False
        # The last announced Twitch sign-in problem; Settings shows it until chat next
        # connects signed in.
        self.twitch_auth_problem = ""

    # -- Settings → Accounts ----------------------------------------------------------

    def twitch_account_status(self) -> str:
        """The Twitch account row of Settings → Accounts."""
        twitch = self._win.twitch
        tokens = twitch.tokens if twitch is not None else None
        if tokens is not None:
            return f"Connected as {tokens.login}" if tokens.login else "Connected"
        if self.twitch_auth_problem:
            return f"Not connected — {self.twitch_auth_problem}"
        return "Not connected"

    def youtube_account_status(self) -> str:
        """The YouTube account row of Settings → Accounts."""
        youtube = self._win.youtube
        if youtube is not None and youtube.tokens is not None:
            return "Connected"
        if (youtube is not None and youtube.auth.configured()
                and not youtube.auth.uses_builtin_client()):
            return "Own Google client loaded — not connected"
        return "Not connected"

    def update_settings_account_row(self, platform: str) -> None:
        """An open Settings dialog follows sign-ins: one started from Settings →
        Accounts finishes while it is still open."""
        dialog = self._win.settings_dialog
        if dialog is None:
            return
        if platform == "youtube":
            dialog.set_youtube_status(self.youtube_account_status())
        elif platform == "twitch":
            dialog.set_twitch_status(self.twitch_account_status())

    def disconnect_twitch_account(self) -> None:
        """Sign out of Twitch (the token is revoked); chat goes on read-only."""
        if self._win.twitch is not None:
            spawn(self._disconnect_twitch())

    async def _disconnect_twitch(self) -> None:
        twitch = self._win.twitch
        assert twitch is not None
        await twitch.disconnect()
        bridge.auth_state.emit("twitch", False, "signed out — read-only mode")

    def disconnect_youtube_account(self) -> None:
        """Sign out of YouTube and revoke the grant at Google in the background."""
        youtube = self._win.youtube
        if youtube is None:
            return
        token = youtube.auth.revocable_token()
        youtube.auth.clear_token()
        # Signed out before the emit: the window's handler runs ahead of the
        # service's own, and the welcome panel checks the tokens.
        youtube.tokens = None
        if token:
            spawn(youtube.auth.revoke(token))
        bridge.auth_state.emit("youtube", False, "signed out")

    # -- YouTube ----------------------------------------------------------------------

    def connect_youtube(self) -> bool:
        """Every Connect YouTube (File menu, welcome panel, Dashboard, Settings).
        True when a Google sign-in started."""
        win = self._win
        if win.youtube is None:
            return False
        if edition.is_app_store() and not win.youtube.auth.has_own_client():
            # The App Store build signs in only with an own Google client: the box
            # explains public reading and offers that client.
            dialog = win.settings_dialog
            parent = dialog if dialog is not None and dialog.isVisible() else win
            notices.open_youtube_box(parent, self.use_own_youtube_client)
            return False
        if not win.youtube.auth.configured():
            # A build without the built-in client: ask for the user's own.
            return bool(self.use_own_youtube_client())
        spawn(self.run_youtube_auth(None))
        return True

    def use_own_youtube_client(self) -> bool:
        """Pick a client_secrets.json and sign in with it; True when one was picked."""
        win = self._win
        if win.youtube is None:
            return False
        path, _ = QFileDialog.getOpenFileName(
            win, "Select client_secrets.json", "", "JSON files (*.json)")
        if not path:
            return False
        spawn(self.run_youtube_auth(path))
        return True

    def stop_using_own_client(self) -> None:
        """Settings → Accounts "Stop Using Own Client": forget the own client and its
        sign-in on this computer (no revoke); the built-in sign-in or key takes over."""
        youtube = self._win.youtube
        if youtube is None:
            return
        signed_in_with_it = youtube.auth.clear_client_secrets() and youtube.tokens is not None
        if signed_in_with_it:
            youtube.tokens = None
            bridge.auth_state.emit("youtube", False, "signed out")
        self.update_settings_account_row("youtube")

    async def run_youtube_auth(self, path: str | None) -> None:
        """Google sign-in in the browser; `path` first loads the user's own
        client_secrets.json, None uses the configured (usually built-in) client."""
        win = self._win
        assert win.youtube is not None
        try:
            if path is not None:
                try:
                    data = json.loads(read_picked_file(path))
                except json.JSONDecodeError:
                    raise YouTubeAuthError(NOT_A_CLIENT_FILE) from None
                win.youtube.auth.set_client_secrets(data)
            auth_url = await win.youtube.auth.begin_flow()
        except YouTubeAuthError as exc:
            if path is not None and str(exc) in (NOT_A_CLIENT_FILE, NO_CLIENT_ID):
                win.warn("YouTube", str(exc))  # the picked file; the client stays
                return
            win.warn("YouTube", f"Could not start Google sign-in:\n{exc}")
            return
        except OSError as exc:
            what = "load client_secrets.json" if path is not None else "start Google sign-in"
            win.warn("YouTube", f"Could not {what}:\n{exc}")
            return
        QDesktopServices.openUrl(QUrl(auth_url))
        win.statusBar().showMessage("Complete sign-in in your browser…")
        ok = await win.youtube.auth.wait_for_code()
        win.youtube.tokens = await win.youtube.auth.ensure_valid()
        if not ok or win.youtube.tokens is None:
            bridge.auth_state.emit("youtube", False, "sign-in failed or timed out")
            return
        bridge.auth_state.emit("youtube", True, "connected")
        # A shared-quota wait that belongs to another Google client ends now.
        win.youtube.sign_in_completed()
        await win.youtube.load_identity()
        win.moderation.refresh_youtube_ownership()
        win.statusBar().showMessage("YouTube account connected", 5000)

    # -- Twitch -----------------------------------------------------------------------

    def connect_twitch(self) -> bool:
        """Ask which permission level to sign in with, then start sign-in. False when
        there is no Twitch service or the chooser was cancelled."""
        win = self._win
        if win.twitch is None:
            return False
        level = choose_level(win)
        if level is None:
            return False
        spawn(self.run_twitch_auth(LEVELS[level]))
        return True

    async def run_twitch_auth(self, scopes: list[str] | None = None,
                              grant: tuple[Tab, str] | None = None,
                              from_dashboard: bool = False,
                              block_target: tuple[str, str] | None = None) -> None:
        """Twitch sign-in in the browser for `scopes` (None: every permission). `grant`
        (tab, command), `from_dashboard` and `block_target` (user id, name) say which
        Grant permission link started it; a block target is blocked once it's granted."""
        win = self._win
        assert win.twitch is not None
        try:
            auth_url = await win.twitch.auth.begin_flow(scopes)
        except TwitchAuthError as exc:
            win.warn("Twitch", str(exc))
            return
        QDesktopServices.openUrl(QUrl(auth_url))
        win.statusBar().showMessage("Complete Twitch sign-in in your browser…")
        try:
            tokens = await win.twitch.auth.wait_for_code()
        except TwitchAuthError as exc:
            win.warn("Twitch", f"Twitch sign-in failed: {exc}")
            return
        except Exception as exc:  # network hiccup in validate/exchange plumbing
            log.exception("Twitch sign-in failed after the browser callback")
            win.warn("Twitch", f"Twitch sign-in failed after the browser callback: {exc}")
            return
        if tokens is None:
            if grant is not None or from_dashboard:
                win.statusBar().clearMessage()  # not "Complete Twitch sign-in…"
                return  # declined or timed out: the saved login stays as it was
            bridge.auth_state.emit("twitch", False, "sign-in failed or timed out")
            return
        # Announce success only after the new connection is up: reconnect() returns
        # False when the token check failed, and has then emitted the failure itself.
        try:
            connected = await win.twitch.reconnect()
        except Exception as exc:
            log.exception("Twitch reconnect failed after sign-in")
            win.warn("Twitch", f"Twitch connection failed after sign-in: {exc}")
            return
        if connected:
            bridge.auth_state.emit("twitch", True, "connected")
            win.statusBar().showMessage("Twitch account connected", 5000)
            if grant is not None and block_target is not None:
                await win.moderation.block_after_grant(grant[0], *block_target)
            elif grant is not None:
                grant_tab, command = grant
                grant_tab.twitch_note(GRANTED_ROW.format(command=command))
            spawn(win.moderation.sync_block_list())  # a new account or grant

    def grant_note(self, tab: Tab, command: str, scope: str) -> None:
        """The "needs more Twitch permission" row, with its Grant permission link."""
        tab.add_message(grant_row(
            Platform.TWITCH, tab.system_channel(Platform.TWITCH), command, scope))

    def on_internal_link(self, tab: Tab, url: str) -> None:
        """A chattersyn: link clicked in a chat row: the shared-limit row's Settings →
        Accounts, or Grant permission."""
        win = self._win
        if url == notices.SETTINGS_ACCOUNTS_LINK:
            # A click comes from a Qt signal, outside any asyncio task: exec() is safe.
            win.open_settings("Accounts")
            return
        grant = parse_grant_link(url)
        twitch = win.twitch
        if grant is None or twitch is None:
            return
        command, scope = grant
        tokens = getattr(twitch, "tokens", None)
        current = list(getattr(tokens, "scopes", None) or [])
        spawn(self.run_twitch_auth(
            twitch_auth.grant_scopes(scope, current), grant=(tab, command),
            block_target=grant_target(url)))
