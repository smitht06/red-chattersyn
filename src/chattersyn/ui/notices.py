"""Notices: the welcome panel, empty-tab page, update notice and check, App Store YouTube
box, used-up quota texts and the terms window. Boxes open with open() or show(), never
exec(): under qasync a nested event loop wedges the waiting tasks."""

from __future__ import annotations

import asyncio
import datetime as dt
import html
import logging
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

import httpx
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import config, edition, version
from ..config import Settings
from ..models import Message, Platform, TextRun
from ..services import updates

if TYPE_CHECKING:
    from .main_window import MainWindow

log = logging.getLogger(__name__)


class WelcomePanel(QWidget):
    """What a tab shows while no account is connected and no chat has arrived: what
    to do next instead of an error."""

    connect_twitch = Signal()
    connect_youtube = Signal()
    open_channel = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.addStretch(1)
        title = QLabel("Welcome to ChatterSyn", self)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        font = title.font()
        font.setPointSizeF(font.pointSizeF() * 1.6)
        font.setBold(True)
        title.setFont(font)
        layout.addWidget(title)
        row = QHBoxLayout()
        row.addStretch(1)
        for text, signal in (("Connect Twitch", self.connect_twitch),
                             ("Connect YouTube", self.connect_youtube),
                             ("Open a channel…", self.open_channel)):
            button = QPushButton(text, self)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(signal)
            row.addWidget(button)
        row.addStretch(1)
        layout.addLayout(row)
        line = QLabel("Twitch chat works without an account.", self)
        line.setAlignment(Qt.AlignmentFlag.AlignCenter)
        line.setStyleSheet("color: #8a8a8a;")
        layout.addWidget(line)
        layout.addStretch(2)


_LINKS = (
    '<a href="stream">new stream tab</a> · '
    '<a href="twitch">new twitch tab</a> · '
    '<a href="youtube">new youtube tab</a>'
)


class EmptyTabPage(QWidget):
    """Stands in for the notebook when every tab is closed, with links to open one."""

    new_stream = Signal()
    new_twitch = Signal()
    new_youtube = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.addStretch(2)

        heading = QLabel("No chats open", self)
        heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        font = heading.font()
        font.setPointSizeF(font.pointSizeF() * 1.6)
        heading.setFont(font)
        layout.addWidget(heading)

        subtitle = QLabel("Add a tab to start watching:", self)
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(subtitle)

        links = QLabel(_LINKS, self)
        links.setAlignment(Qt.AlignmentFlag.AlignCenter)
        links.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        links.linkActivated.connect(self._on_link)
        layout.addWidget(links)
        layout.addStretch(3)

    def _on_link(self, href: str) -> None:
        if href == "stream":
            self.new_stream.emit()
        elif href == "twitch":
            self.new_twitch.emit()
        elif href == "youtube":
            self.new_youtube.emit()


class UpdateNotice(QWidget):
    """The quiet "ChatterSyn X.Y.Z is available" link in the status bar, with a ✕ that
    hides it for that version."""

    dismissed = Signal(str)  # the version the user dismissed

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._version = ""
        self._text = ""
        self._url = ""
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 4, 0)
        layout.setSpacing(2)
        self._label = QLabel(self)
        self._label.setTextFormat(Qt.TextFormat.RichText)
        self._label.setOpenExternalLinks(True)
        self.dismiss_button = QToolButton(self)
        self.dismiss_button.setText("✕")
        self.dismiss_button.setAutoRaise(True)
        self.dismiss_button.setToolTip("Hide until the next version")
        self.dismiss_button.setAccessibleName("Hide until the next version")
        self.dismiss_button.clicked.connect(self._on_dismiss)
        layout.addWidget(self._label)
        layout.addWidget(self.dismiss_button)
        self.hide()

    def show_release(self, text: str, url: str, version: str) -> None:
        """Show `text` as a link to `url` for `version`."""
        self._text, self._url, self._version = text, url, version
        self._label.setText(f'<a href="{html.escape(url, quote=True)}">{html.escape(text)}</a>')
        self._label.setToolTip(url)
        self.show()

    def clear(self) -> None:
        """Hide the notice."""
        self._version = ""
        self.hide()

    def text(self) -> str:
        """The text shown."""
        return self._text

    def url(self) -> str:
        """The release page it links to."""
        return self._url

    def _on_dismiss(self) -> None:
        version = self._version
        self.clear()
        if version:
            self.dismissed.emit(version)


# The App Store YouTube box: what the App Store build's YouTube does without a
# sign-in, and the way to sign in with an own Google Cloud client.
YOUTUBE_BOX_TEXT = (
    "The App Store version reads public YouTube chats without signing in. To send "
    "messages, moderate or edit your stream on YouTube, sign in with your own Google "
    "Cloud client.")
USE_OWN_CLIENT = "Use Own Google Client…"
CLOSE = "Close"


def open_youtube_box(parent: QWidget, use_own_client: Callable[[], object]) -> QMessageBox:
    """Open the box over `parent`; "Use Own Google Client…" calls `use_own_client`
    after the box closes."""
    box = QMessageBox(QMessageBox.Icon.Information, "YouTube", YOUTUBE_BOX_TEXT,
                      QMessageBox.StandardButton.NoButton, parent)
    own = box.addButton(USE_OWN_CLIENT, QMessageBox.ButtonRole.AcceptRole)
    box.addButton(CLOSE, QMessageBox.ButtonRole.RejectRole)
    box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

    def finished(_result: int) -> None:
        if box.clickedButton() is own:
            use_own_client()

    box.finished.connect(finished)
    box.open()
    return box


# Used-up YouTube quota. "Shared" is ChatterSyn's own daily quota, which everyone
# using the built-in Google sign-in shares; `when` is the resume time as local "HH:MM".

# The shared-limit row's link: opens Settings on its Accounts page.
SETTINGS_ACCOUNTS_LINK = "chattersyn:settings-accounts"
_SETTINGS_ACCOUNTS = "Settings → Accounts"


def _used_up(shared: bool) -> str:
    return "Shared YouTube quota used up" if shared else "YouTube quota used up"


def status_text(when: str, *, shared: bool) -> str:
    """A waiting tab's YouTube status."""
    return f"{_used_up(shared)} · resumes at {when}"


def block_reason(when: str, *, shared: bool) -> str:
    """The YouTube send toggle's tooltip, and a refused YouTube-only send."""
    return f"{_used_up(shared)} — resumes at {when}"


def _app_store_text(when: str) -> str:
    return ("The App Store version's daily YouTube quota, shared by everyone who uses "
            f"it, is used up until {when}. Your own YouTube API key avoids it: ")


def app_store_row(resume_at: dt.datetime) -> str:
    """The App Store pool's row text, with the resume time as local "HH:MM"."""
    return _app_store_text(resume_at.astimezone().strftime("%H:%M")) + _SETTINGS_ACCOUNTS


def quota_row(channel: str, when: str, *, shared_limit: bool, watch_key: str,
              app_store: bool = False) -> Message:
    """A tab's chat row for a run-out: the App Store pool's row (app_store) or the
    shared-limit row, each with its Settings link, else the plain status text."""
    extra = {"watch_key": watch_key}
    if app_store:
        text = _app_store_text(when)
        msg = Message.system(Platform.YOUTUBE, channel, text + _SETTINGS_ACCOUNTS,
                             extra=extra)
        msg.runs = [TextRun(text), TextRun(_SETTINGS_ACCOUNTS, link=SETTINGS_ACCOUNTS_LINK)]
        return msg
    if not shared_limit:
        return Message.system(Platform.YOUTUBE, channel, status_text(when, shared=False),
                              extra=extra)
    text = (
        "ChatterSyn's daily YouTube quota, shared by everyone who uses its built-in "
        f"Google sign-in, is used up until {when}. Your own YouTube API key (for public "
        "chats) or your own Google client (for everything) avoids it: ")
    msg = Message.system(Platform.YOUTUBE, channel, text + _SETTINGS_ACCOUNTS, extra=extra)
    msg.runs = [TextRun(text), TextRun(_SETTINGS_ACCOUNTS, link=SETTINGS_ACCOUNTS_LINK)]
    return msg


# The App Store build's terms window (App Review guideline 1.2), shown before the
# main window until the user agrees on this Mac.
TERMS_TITLE = "Before you start"
AGREED_KEY = "terms.agreed"


def _terms_html() -> str:
    twitch = f'<a href="{config.TWITCH_COMMUNITY_GUIDELINES}">Twitch\'s Community Guidelines</a>'
    youtube = (f'<a href="{config.YOUTUBE_COMMUNITY_GUIDELINES}">'
               "YouTube's Community Guidelines</a>")
    return (
        "ChatterSyn shows live Twitch and YouTube chats. There's no tolerance for "
        f"objectionable content or abusive users: {twitch} and {youtube} apply to "
        "everything you send and read here. You can ignore, block and report people "
        "from their user card, and hide words in Settings → Safety.")


class TermsWindow(QDialog):
    """"Before you start": the text, the two guideline links, Agree and Quit."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(TERMS_TITLE)
        self.agreed = False
        layout = QVBoxLayout(self)
        text = QLabel(_terms_html(), self)
        text.setTextFormat(Qt.TextFormat.RichText)
        text.setWordWrap(True)
        text.setOpenExternalLinks(True)
        text.setMinimumWidth(420)
        layout.addWidget(text)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        quit_button = QPushButton("Quit", self)
        quit_button.clicked.connect(self.reject)
        agree = QPushButton("Agree", self)
        agree.setDefault(True)
        agree.clicked.connect(self._agree)
        buttons.addWidget(quit_button)
        buttons.addWidget(agree)
        layout.addLayout(buttons)

    def _agree(self) -> None:
        self.agreed = True
        self.accept()

    def closeEvent(self, event: QCloseEvent) -> None:  # closing = Quit
        self.reject()
        super().closeEvent(event)


def needs_agreement(settings: Settings) -> bool:
    """The App Store build, before the user has agreed on this Mac."""
    return edition.is_app_store() and settings.get(AGREED_KEY, False) is not True


async def ask_terms(settings: Settings) -> bool:
    """Show the window and wait for the answer. Agree is saved and returns True; Quit
    or closing the window returns False (asked again at the next start)."""
    window = TermsWindow()
    answer: asyncio.Future[bool] = asyncio.get_running_loop().create_future()

    def finished(_result: int) -> None:
        if not answer.done():
            answer.set_result(window.agreed)

    window.finished.connect(finished)
    window.show()
    window.raise_()
    try:
        agreed = await answer
    finally:
        window.hide()
        window.deleteLater()
    if agreed:
        settings.set(AGREED_KEY, True)
        settings.save()
    return agreed


class UpdateChecker(QObject):
    """The daily new-version check (Settings → General) and its status-bar notice.
    The App Store build has none: its updates come from the App Store."""

    def __init__(self, win: MainWindow):
        super().__init__(win)
        self._win = win
        self.task: asyncio.Future | None = None
        # Attributes, so tests can drive the loop without waiting or a network.
        self.clock = time.time
        self.sleep = asyncio.sleep
        self.notice = UpdateNotice(win)
        self.notice.dismissed.connect(self.dismissed)

    async def loop(self) -> None:
        """Check a moment after start-up, then once a day (across restarts, through
        updates.last_check). Waits last at most WAKE_CHECK_SECONDS, so a check that
        came due during sleep runs soon after waking."""
        settings = self._win.settings
        await self.sleep(updates.START_DELAY)
        while True:
            await self.check()
            last = float(settings.get("updates.last_check", 0.0) or 0.0)
            wait = last + updates.CHECK_INTERVAL - self.clock()
            await self.sleep(min(updates.WAKE_CHECK_SECONDS, max(60.0, wait)))

    async def check(self) -> None:
        """Ask GitHub for releases when a check is due; show a newer one."""
        settings = self._win.settings
        if edition.is_app_store() or not settings.get("updates.check", True):
            return
        now = self.clock()
        if not updates.due(float(settings.get("updates.last_check", 0.0) or 0.0), now):
            return
        settings.set_batch({"updates.last_check": now})
        try:
            answer = await self.fetch()
        except Exception as exc:  # a failed check changes nothing visible
            log.info("update check failed: %r", exc)
            return
        release = updates.pick_release(answer, version())
        if release is None or release.version == settings.get("updates.dismissed", ""):
            return
        method = updates.install_method(executable=Path(sys.executable),
                                        is_macos=sys.platform == "darwin")
        self.notice.show_release(
            updates.notice_text(release.version, method), release.url, release.version)

    async def fetch(self) -> object:
        """GitHub's release list."""
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            return await updates.fetch_releases(client)

    def dismissed(self, dismissed_version: str) -> None:
        """The notice's ✕: no notice again for this version."""
        self._win.settings.set_batch({"updates.dismissed": dismissed_version})
