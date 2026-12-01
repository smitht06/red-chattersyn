"""UpdateNotice: the quiet "ChatterSyn X.Y.Z is available" link in the status bar
(update-notice capability), with a ✕ that hides it for that version."""

from __future__ import annotations

import html

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QToolButton, QWidget


class UpdateNotice(QWidget):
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
        self._text, self._url, self._version = text, url, version
        self._label.setText(f'<a href="{html.escape(url, quote=True)}">{html.escape(text)}</a>')
        self._label.setToolTip(url)
        self.show()

    def clear(self) -> None:
        self._version = ""
        self.hide()

    def text(self) -> str:
        return self._text

    def url(self) -> str:
        return self._url

    def _on_dismiss(self) -> None:
        version = self._version
        self.clear()
        if version:
            self.dismissed.emit(version)
