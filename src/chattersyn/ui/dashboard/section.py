"""FoldSection (a titled, foldable block) and StatusLine (a one-line result)."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QToolButton, QVBoxLayout, QWidget

SUCCESS_MS = 5000


class FoldSection(QWidget):
    """A header button (title + arrow) over a body that folds away."""

    fold_changed = Signal(bool)

    def __init__(self, title: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.title = title
        self._folded = False
        self.header_button = QToolButton(self)
        self.header_button.setText(title)
        self.header_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.header_button.setArrowType(Qt.ArrowType.DownArrow)
        self.header_button.setAutoRaise(True)
        self.header_button.clicked.connect(lambda: self.set_folded(not self._folded))
        self.body = QWidget(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.header_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.body, 1)

    @property
    def folded(self) -> bool:
        """Whether the body is hidden."""
        return self._folded

    def set_folded(self, folded: bool) -> None:
        """Hide or show the body."""
        if folded == self._folded:
            return
        self._folded = folded
        self.body.setVisible(not folded)
        self.header_button.setArrowType(
            Qt.ArrowType.RightArrow if folded else Qt.ArrowType.DownArrow)
        self.fold_changed.emit(folded)


class StatusLine(QWidget):
    """One line under an action: a success fades after 5 s, an error stays
    until its ✕ is clicked."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._label = QLabel("", self)
        self._label.setTextFormat(Qt.TextFormat.PlainText)  # Twitch text is not markup
        self._label.setWordWrap(True)
        self.dismiss_button = QToolButton(self)
        self.dismiss_button.setText("✕")
        self.dismiss_button.setAccessibleName("Dismiss")
        self.dismiss_button.setToolTip("Dismiss")
        self.dismiss_button.setAutoRaise(True)
        self.dismiss_button.clicked.connect(self.clear)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self._label, 1)
        row.addWidget(self.dismiss_button, 0, Qt.AlignmentFlag.AlignTop)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(SUCCESS_MS)
        self._timer.timeout.connect(self.clear)
        self.hide()

    def text(self) -> str:
        """The shown text."""
        return self._label.text()

    def show_success(self, text: str) -> None:
        """Show `text` for a few seconds."""
        self._label.setText(text)
        self.dismiss_button.hide()
        self.show()
        self._timer.start()

    def show_error(self, text: str) -> None:
        """Show `text` until dismissed or cleared."""
        self._timer.stop()
        self._label.setText(text)
        self.dismiss_button.show()
        self.show()

    def clear(self) -> None:
        """Hide the line."""
        self._timer.stop()
        self._label.clear()
        self.hide()
