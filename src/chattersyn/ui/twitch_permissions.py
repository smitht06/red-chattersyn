"""Twitch permissions: the "Connect Twitch" level chooser.

Sign-in asks for one of three cumulative levels (services/twitch/auth.py
LEVELS) instead of every permission; "Chat + moderate" is preselected because
moderators are one of ChatterSyn's main audiences.
"""

from __future__ import annotations

import urllib.parse

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from ..models.message import Message, Platform, TextRun
from ..services.twitch.auth import BLOCKS_MANAGE_SCOPE

DEFAULT_LEVEL = "moderate"

# Internal link in a "Grant permission" row: ChatView hands chattersyn: links to
# the window instead of a browser.
GRANT_PREFIX = "chattersyn:grant-twitch?"
GRANTED_ROW = "Twitch permission granted — try /{command} again."

# (level, choice label, what it allows) — texts from the accounts spec.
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


# -- "Grant permission" rows ---------------------------------------------------------------


def grant_link(command: str, scope: str, **fields: str) -> str:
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


BLOCK_COMMAND = "block"  # the grant link of the row an ignore adds (chat safety)
BLOCK_GRANTED_ROW = "Twitch permission granted — {name} is blocked on Twitch too."
BLOCK_FAILED_ROW = "Twitch permission granted, but couldn't block {name} on Twitch: {reason}."


def block_grant_row(platform: Platform, channel: str, user_id: str, name: str) -> Message:
    """The row an ignore adds when the login lacks the block permission."""
    text = f"Blocking {name} on Twitch too needs a new Twitch permission. "
    msg = Message.system(platform, channel, text + "Grant permission")
    link = grant_link(BLOCK_COMMAND, BLOCKS_MANAGE_SCOPE, user_id=user_id, name=name)
    msg.runs = [TextRun(text), TextRun("Grant permission", link=link)]
    return msg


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
