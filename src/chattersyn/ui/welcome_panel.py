"""WelcomePanel: what a tab shows while no account is connected and no chat has
arrived (first-run capability) — what to do next instead of an error."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget


class WelcomePanel(QWidget):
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
