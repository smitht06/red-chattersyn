"""The App Store YouTube message (app-store capability).

The App Store build has no built-in Google client until Google verifies the app.
While the user has saved no own Google client, every Connect YouTube in that build
shows this message instead of starting a sign-in; its "Use Own Google Client…"
button goes on to the client_secrets.json picker.
"""

from __future__ import annotations

from PySide6.QtWidgets import QMessageBox, QWidget

TITLE = "Connect YouTube"
MESSAGE = (
    "YouTube sign-in isn't in the App Store version yet — it's coming in an update. "
    "Until then, you can read public YouTube chats with your own Data API key, or sign "
    "in through your own Google Cloud project."
)
USE_OWN_CLIENT = "Use Own Google Client…"


def message_box(parent: QWidget | None) -> QMessageBox:
    """The message with its "Use Own Google Client…" and "Close" buttons."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Information)
    box.setWindowTitle(TITLE)
    box.setText(MESSAGE)
    box.addButton(USE_OWN_CLIENT, QMessageBox.ButtonRole.AcceptRole)
    box.setEscapeButton(box.addButton("Close", QMessageBox.ButtonRole.RejectRole))
    return box


def ask_use_own_client(parent: QWidget | None) -> bool:
    """Show the message; True when the user pressed "Use Own Google Client…"."""
    box = message_box(parent)
    try:
        box.exec()
        clicked = box.clickedButton()
        return clicked is not None and box.buttonRole(clicked) == QMessageBox.ButtonRole.AcceptRole
    finally:
        box.deleteLater()
