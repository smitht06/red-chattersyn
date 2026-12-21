"""The App Store YouTube box: what the App Store build's YouTube does without a sign-in,
and the way to sign in with an own Google Cloud client.

Opened with open(), never exec(): Connect YouTube can run while asyncio tasks are
waiting (qasync), and a nested event loop would wedge them.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox, QWidget

TEXT = (
    "The App Store version reads public YouTube chats without signing in. To send "
    "messages, moderate or edit your stream on YouTube, sign in with your own Google "
    "Cloud client.")
USE_OWN_CLIENT = "Use Own Google Client…"
CLOSE = "Close"


def open_box(parent: QWidget, use_own_client: Callable[[], object]) -> QMessageBox:
    """Open the box over `parent`; "Use Own Google Client…" calls `use_own_client`
    after the box closes."""
    box = QMessageBox(QMessageBox.Icon.Information, "YouTube", TEXT,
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
