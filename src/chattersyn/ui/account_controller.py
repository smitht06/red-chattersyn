"""Twitch and YouTube sign-in from the window (accounts capability): Connect,
the own Google client picker, and the browser sign-in flows. Functions take the
MainWindow; the services and their tokens stay on it."""

from __future__ import annotations

import json
import logging

from PySide6.QtCore import QFile, QIODevice, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog,
)

from .. import edition
from ..core.bus import bridge
from ..core.tasks import spawn
from ..services.twitch.auth import (
    LEVELS,
    TwitchAuthError,
)
from ..services.youtube.auth import NO_CLIENT_ID, NOT_A_CLIENT_FILE, YouTubeAuthError
from . import (
    app_store_youtube_box,
    chat_safety_controller,
    twitch_permissions,
)
from .tab import Tab

log = logging.getLogger(__name__)


def read_picked_file(path: str) -> str:
    """The text of a file the user picked in a file dialog, read through QFile: in
    the App Store build's sandbox, Qt hands the file panel's access over to its own
    security-scoped file engine, and a plain Python read is refused (EPERM)."""
    file = QFile(path)
    if not file.open(QIODevice.OpenModeFlag.ReadOnly):
        raise OSError(f"{file.errorString()}: {path}")
    try:
        return file.readAll().data().decode("utf-8")
    finally:
        file.close()


def connect_youtube(win) -> bool:
    """Every Connect YouTube (File menu, welcome panel, Dashboard, Settings).
    True when a Google sign-in started."""
    if win._youtube is None:
        return False
    if edition.is_app_store() and not win._youtube.auth.has_own_client():
        # The App Store build signs in only with an own Google client: the box
        # explains public reading and offers that client (no browser here).
        settings = win._settings_dialog
        parent = settings if settings is not None and settings.isVisible() else win
        app_store_youtube_box.open_box(parent, win._use_own_youtube_client)
        return False
    if not win._youtube.auth.configured():
        # No client at all (a build without the built-in client): ask for the
        # user's own client_secrets.json.
        return bool(win._use_own_youtube_client())
    spawn(win._run_youtube_auth(None))
    return True


def use_own_youtube_client(win) -> bool:
    """Pick a client_secrets.json and sign in with it; True when one was picked."""
    if win._youtube is None:
        return False
    path, _ = QFileDialog.getOpenFileName(
        win, "Select client_secrets.json", "", "JSON files (*.json)")
    if not path:
        return False
    spawn(win._run_youtube_auth(path))
    return True


def stop_using_own_client(win) -> None:
    """Settings → Accounts "Stop Using Own Client": forget the own client and its
    sign-in on this computer (no revoke); the built-in sign-in (in the App Store
    build, the built-in key) is used from now on."""
    if win._youtube is None:
        return
    auth = win._youtube.auth
    signed_in_with_it = auth.clear_client_secrets() and win._youtube.tokens is not None
    if signed_in_with_it:
        win._youtube.tokens = None
        bridge.auth_state.emit("youtube", False, "signed out")
    win._update_settings_account_row("youtube")


async def run_youtube_auth(win, path: str | None) -> None:
    """Google sign-in in the browser; ``path`` first loads the user's own
    client_secrets.json, None uses the configured (usually built-in) client."""
    assert win._youtube is not None
    try:
        if path is not None:
            try:
                data = json.loads(read_picked_file(path))
            except json.JSONDecodeError:
                raise YouTubeAuthError(NOT_A_CLIENT_FILE) from None
            win._youtube.auth.set_client_secrets(data)
        auth_url = await win._youtube.auth.begin_flow()
    except YouTubeAuthError as exc:
        if path is not None and str(exc) in (NOT_A_CLIENT_FILE, NO_CLIENT_ID):
            win._warn("YouTube", str(exc))  # the picked file; the client stays
            return
        win._warn("YouTube", f"Could not start Google sign-in:\n{exc}")
        return
    except OSError as exc:
        what = "load client_secrets.json" if path is not None else "start Google sign-in"
        win._warn("YouTube", f"Could not {what}:\n{exc}")
        return
    QDesktopServices.openUrl(QUrl(auth_url))
    win.statusBar().showMessage("Complete sign-in in your browser…")
    ok = await win._youtube.auth.wait_for_code()
    win._youtube.tokens = await win._youtube.auth.ensure_valid()
    if not ok or win._youtube.tokens is None:
        bridge.auth_state.emit("youtube", False, "sign-in failed or timed out")
        return
    bridge.auth_state.emit("youtube", True, "connected")
    # A shared-quota wait that belongs to another Google client ends now.
    win._youtube.sign_in_completed()
    await win._youtube.load_identity()
    win._refresh_youtube_ownership()
    win.statusBar().showMessage("YouTube account connected", 5000)


def connect_twitch(win) -> bool:
    """Ask which permission level to sign in with, then start sign-in.
    False when there is no Twitch service or the chooser was cancelled."""
    if win._twitch is None:
        return False
    level = twitch_permissions.choose_level(win)
    if level is None:
        return False
    spawn(win._run_twitch_auth(LEVELS[level]))
    return True


async def run_twitch_auth(win, scopes: list[str] | None = None,
                           grant: tuple[Tab, str] | None = None,
                           from_dashboard: bool = False,
                           block_target: tuple[str, str] | None = None) -> None:
    """Twitch sign-in in the browser asking for `scopes` (None = every
    permission). `grant` is (tab, command) when a chat row's "Grant permission"
    started it; `from_dashboard` when the dashboard's did (no chat row at all);
    `block_target` (user id, name) when it was an ignore's row: that person is
    blocked once the grant goes through."""
    assert win._twitch is not None
    try:
        auth_url = await win._twitch.auth.begin_flow(scopes)
    except TwitchAuthError as exc:
        win._warn("Twitch", str(exc))
        return
    QDesktopServices.openUrl(QUrl(auth_url))
    win.statusBar().showMessage("Complete Twitch sign-in in your browser…")
    try:
        tokens = await win._twitch.auth.wait_for_code()
    except TwitchAuthError as exc:
        win._warn("Twitch", f"Twitch sign-in failed: {exc}")
        return
    except Exception as exc:  # network hiccup in validate/exchange plumbing
        log.exception("Twitch sign-in failed after the browser callback")
        win._warn("Twitch", f"Twitch sign-in failed after the browser callback: {exc}")
        return
    if tokens is None:
        if grant is not None or from_dashboard:
            win.statusBar().clearMessage()  # not "Complete Twitch sign-in…" (AVF-71)
            return  # declined or timed out: the saved login stays as it was
        bridge.auth_state.emit("twitch", False, "sign-in failed or timed out")
        return
    # Fresh IRC connection on the new identity. reconnect() returns
    # False when the token refresh failed and it kept the old
    # connection — it has already emitted auth_state(False), so the
    # status bar must not overwrite that with "connected". The success
    # emit fires only AFTER the swap: the token check inside reconnect
    # takes several network round trips, and announcing "authenticated"
    # before it completes lies while a refresh is failing.
    try:
        connected = await win._twitch.reconnect()
    except Exception as exc:
        log.exception("Twitch reconnect failed after sign-in")
        win._warn("Twitch", f"Twitch connection failed after sign-in: {exc}")
        return
    if connected:
        bridge.auth_state.emit("twitch", True, "connected")
        win.statusBar().showMessage("Twitch account connected", 5000)
        if grant is not None and block_target is not None:
            await chat_safety_controller.block_after_grant(win, grant[0], *block_target)
        elif grant is not None:
            grant_tab, command = grant
            win._twitch_note(
                grant_tab, twitch_permissions.GRANTED_ROW.format(command=command))
        spawn(chat_safety_controller.sync_block_list(win))  # a new account or grant
