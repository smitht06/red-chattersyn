"""The App Store build's terms agreement window (App Review guideline 1.2): shown
before the main window until the user agrees on this Mac.

Shown with show() and awaited through a future, never exec(): it runs inside the
qasync loop, where a nested event loop would wedge other tasks.
"""

from __future__ import annotations

import asyncio

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from .. import edition
from ..config import links
from ..config.settings import Settings

TITLE = "Before you start"
AGREED_KEY = "terms.agreed"


def _text_html() -> str:
    twitch = f'<a href="{links.TWITCH_COMMUNITY_GUIDELINES}">Twitch\'s Community Guidelines</a>'
    youtube = (f'<a href="{links.YOUTUBE_COMMUNITY_GUIDELINES}">'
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
        self.setWindowTitle(TITLE)
        self.agreed = False
        layout = QVBoxLayout(self)
        text = QLabel(_text_html(), self)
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


async def ask(settings: Settings) -> bool:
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
