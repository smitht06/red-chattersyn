"""Settings pages that edit a list: commands, highlights, moderation actions, hotkeys.

Each page edits its own copy; SettingsDialog.accept reads the page's `values()`.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..config import Settings
from ..models import Author, Message, Platform
from ..services.commands import UserCommand
from ..services.highlights import HighlightMatcher

HOTKEY_DEFAULTS = {
    "open_settings": "Ctrl+,",
    "new_tab": "Ctrl+T",
    "close_tab": "Ctrl+W",
    "next_tab": "Ctrl+Tab",
    "prev_tab": "Ctrl+Shift+Tab",
    "focus_input": "Ctrl+L",
    "toggle_search": "Ctrl+F",
    "toggle_theme": "",
    "emote_picker": "Ctrl+E",
    "zoom_in": "Ctrl+=",
    "zoom_out": "Ctrl+-",
    "zoom_reset": "Ctrl+0",
    "toggle_dashboard": "Ctrl+D",
}

HOTKEY_LABELS = {
    "open_settings": "Open settings",
    "new_tab": "New tab",
    "close_tab": "Close tab",
    "next_tab": "Next tab",
    "prev_tab": "Previous tab",
    "focus_input": "Focus message input",
    "toggle_search": "Search messages",
    "toggle_theme": "Toggle light/dark theme",
    "emote_picker": "Open emote picker",
    "zoom_in": "Zoom in",
    "zoom_out": "Zoom out",
    "zoom_reset": "Reset zoom",
    "toggle_dashboard": "Dashboard",
}

_ACCEPTED = QDialog.DialogCode.Accepted


def _ok_cancel(dialog: QDialog, on_ok) -> QDialogButtonBox:
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                               | QDialogButtonBox.StandardButton.Cancel, dialog)
    buttons.accepted.connect(on_ok)
    buttons.rejected.connect(dialog.reject)
    return buttons


class _KeyCaptureDialog(QDialog):
    """Grabs the next key combination (Esc cancels, Backspace clears)."""

    def __init__(self, current: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Set Shortcut")
        self._sequence = ""
        self._done = False  # set once a key (or Backspace) has been captured
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            f"Current: {current or '(none)'}\n\n"
            "Press the new key combination.\n"
            "Esc cancels — Backspace clears the shortcut.", self))
        self._captured = QLabel("…", self)
        self._captured.setStyleSheet("font-weight: bold; padding: 6px;")
        layout.addWidget(self._captured)
        layout.addWidget(_ok_cancel(self, self._accept_sequence))

    def _accept_sequence(self) -> None:
        if self._done:  # OK does nothing until a key was captured
            self.accept()

    def sequence(self) -> str:
        """The captured shortcut ("" when Backspace cleared it)."""
        return self._sequence

    def keyPressEvent(self, event) -> None:  # noqa: D102 (Qt override)
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.reject()
            return
        if key == Qt.Key.Key_Backspace:
            self._sequence = ""  # an empty result still counts as chosen
            self._done = True
            self._captured.setText("(cleared — press again to set)")
            return
        if key in (Qt.Key.Key_Control, Qt.Key.Key_Shift,
                   Qt.Key.Key_Alt, Qt.Key.Key_Meta):
            return  # modifiers alone are not a shortcut
        text = QKeySequence(event.keyCombination()).toString()
        if text:
            self._sequence = text
            self._done = True
            self._captured.setText(text)


class _HighlightEditor(QDialog):
    """Add or edit one highlight rule."""

    def __init__(self, entry: dict | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Highlight")
        entry = entry or {"text": "", "regex": False, "case_sensitive": False,
                          "color": "#7a5cff", "alert": True, "sound": False}
        self._color = entry.get("color") or "#7a5cff"
        form = QFormLayout(self)
        self._text = QLineEdit(str(entry.get("text") or ""), self)
        self._regex = QCheckBox("Treat as regular expression", self)
        self._regex.setChecked(bool(entry.get("regex")))
        self._case = QCheckBox("Case sensitive", self)
        self._case.setChecked(bool(entry.get("case_sensitive")))
        self._color_button = QPushButton(self._color, self)
        self._color_button.clicked.connect(self._pick_color)
        self._alert = QCheckBox("Show in /mentions", self)
        self._alert.setChecked(bool(entry.get("alert")))
        self._sound = QCheckBox("Play sound", self)
        self._sound.setChecked(bool(entry.get("sound")))
        form.addRow("Text:", self._text)
        form.addRow("", self._regex)
        form.addRow("", self._case)
        form.addRow("Color:", self._color_button)
        form.addRow("", self._alert)
        form.addRow("", self._sound)
        form.addRow(_ok_cancel(self, self.accept))

    def _pick_color(self) -> None:
        color = QColorDialog.getColor()
        if color.isValid():
            self._color = color.name()
            self._color_button.setText(self._color)

    def entry(self) -> dict:
        """The rule as settings.json stores it."""
        return {
            "text": self._text.text().strip(),
            "regex": self._regex.isChecked(),
            "case_sensitive": self._case.isChecked(),
            "color": self._color,
            "alert": self._alert.isChecked(),
            "sound": self._sound.isChecked(),
        }


class _TextPairEditor(QDialog):
    """Add or edit one (name, template) pair: a command or a moderation action."""

    def __init__(self, title: str, name_label: str, value_label: str,
                 name: str = "", value: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        form = QFormLayout(self)
        self._name = QLineEdit(name, self)
        self._value = QLineEdit(value, self)
        form.addRow(f"{name_label}:", self._name)
        form.addRow(f"{value_label}:", self._value)
        form.addRow(_ok_cancel(self, self._validate))

    def _validate(self) -> None:
        if not self._name.text().strip():
            QMessageBox.warning(self, "Invalid", "The name must not be empty.")
            return
        self.accept()

    def values(self) -> tuple[str, str]:
        """The name and the template, trimmed."""
        return self._name.text().strip(), self._value.text().strip()


class _TablePage(QWidget):
    """A table of `items` with Add…, Edit… and Remove buttons under it."""

    def __init__(self, columns: list[str], items: list, parent: QWidget):
        super().__init__(parent)
        self.items = items
        self.box = QVBoxLayout(self)
        self.table = QTableWidget(0, len(columns), self)
        self.table.setHorizontalHeaderLabels(columns)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.box.addWidget(self.table)
        row = QHBoxLayout()
        for text, slot in (("Add…", self.add), ("Edit…", self.edit),
                           ("Remove", self.remove_selected)):
            button = QPushButton(text, self)
            button.clicked.connect(slot)
            row.addWidget(button)
        row.addStretch(1)
        self.box.addLayout(row)

    def _cells(self, item) -> list[QTableWidgetItem]:
        raise NotImplementedError

    def _ask(self, item):
        """Open the editor on `item` (None: a new one); the result, or None if cancelled."""
        raise NotImplementedError

    def _changed(self) -> None:
        self.reload()

    def reload(self) -> None:
        """Fill the table from `items`."""
        self.table.setRowCount(len(self.items))
        for row, item in enumerate(self.items):
            for column, cell in enumerate(self._cells(item)):
                self.table.setItem(row, column, cell)

    def add(self) -> None:
        """Ask for a new item and append it."""
        item = self._ask(None)
        if item is not None:
            self.items.append(item)
            self._changed()

    def edit(self) -> None:
        """Edit the selected item."""
        row = self.table.currentRow()
        if row < 0:
            return
        item = self._ask(self.items[row])
        if item is not None:
            self.items[row] = item
            self._changed()

    def remove_selected(self) -> None:
        """Remove the selected item."""
        row = self.table.currentRow()
        if row >= 0:
            self.items.pop(row)
            self.reload()


def _yes_no(value) -> QTableWidgetItem:
    return QTableWidgetItem("yes" if value else "no")


class CommandsPage(_TablePage):
    """User commands (commands.json): trigger, output, shown in the context menu."""

    def __init__(self, commands: list[UserCommand], parent: QWidget):
        super().__init__(["Trigger", "Output", "In context menu"], commands, parent)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.reload()

    def _cells(self, command: UserCommand) -> list[QTableWidgetItem]:
        shown = QTableWidgetItem()
        shown.setFlags(shown.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        shown.setCheckState(Qt.CheckState.Checked if command.show_in_context_menu
                            else Qt.CheckState.Unchecked)
        return [QTableWidgetItem(command.name), QTableWidgetItem(command.func), shown]

    def _ask(self, command: UserCommand | None) -> UserCommand | None:
        old = (command.name, command.func) if command else ()
        editor = _TextPairEditor("Edit Command" if command else "Add Command",
                                 "Trigger", "Output", *old, parent=self)
        if editor.exec() != _ACCEPTED:
            return None
        name, func = editor.values()
        return UserCommand(name, func, show_in_context_menu=bool(
            command and command.show_in_context_menu))

    def values(self) -> list[UserCommand]:
        """The table as shown, cell edits included; rows without a trigger are dropped."""
        table = self.table
        commands: list[UserCommand] = []
        for row in range(table.rowCount()):
            name = (table.item(row, 0).text() if table.item(row, 0) else "").strip()
            func = table.item(row, 1).text() if table.item(row, 1) else ""
            if not name:
                continue
            item = table.item(row, 2)
            shown = item.checkState() == Qt.CheckState.Checked if item else False
            commands.append(UserCommand(name, func, show_in_context_menu=shown))
        return commands


class HighlightsPage(_TablePage):
    """Highlight rules, with a test line that shows whether a sample message matches."""

    def __init__(self, entries: list[dict], parent: QWidget):
        super().__init__(["Text", "Regex", "Case", "Color", "Mentions"], entries, parent)
        test_row = QHBoxLayout()
        test_row.addWidget(QLabel("Test:", self))
        self.test = QLineEdit(self)
        self.test.setPlaceholderText("Type a sample message…")
        self.test.textChanged.connect(self.preview_match)
        test_row.addWidget(self.test, 1)
        self.preview = QLabel("", self)
        test_row.addWidget(self.preview)
        self.box.addLayout(test_row)
        self.reload()

    def _cells(self, entry: dict) -> list[QTableWidgetItem]:
        return [QTableWidgetItem(str(entry.get("text", ""))), _yes_no(entry.get("regex")),
                _yes_no(entry.get("case_sensitive")),
                QTableWidgetItem(str(entry.get("color", ""))), _yes_no(entry.get("alert"))]

    def _ask(self, entry: dict | None) -> dict | None:
        editor = _HighlightEditor(entry, self)
        return editor.entry() if editor.exec() == _ACCEPTED else None

    def _changed(self) -> None:
        self.reload()
        self.preview_match()

    def preview_match(self) -> None:
        """Show whether the test line matches a rule, in that rule's colour."""
        text = self.test.text()
        if not text.strip() or not self.items:
            self.preview.setText("")
            return
        matcher = HighlightMatcher(Settings({"highlights": self.items}))
        hit = matcher.match(Message.text(Platform.TWITCH, "test", Author("tester"), text))
        if hit is None:
            self.preview.setText("no match")
            self.preview.setStyleSheet("color: #8a8a8a;")
        else:
            self.preview.setText(f"matches ({hit.color})")
            self.preview.setStyleSheet(f"color: {hit.color}; font-weight: bold;")

    def values(self) -> list[dict]:
        """The rules as edited."""
        return self.items


class ModerationActionsPage(_TablePage):
    """Buttons on a user's card that send a command template."""

    def __init__(self, actions: list[dict], parent: QWidget):
        super().__init__(["Button", "Command template"], actions, parent)
        hint = QLabel(
            "These appear as buttons on a user's card (click their name) when "
            "you can moderate the channel. Placeholders: {user.name}, "
            "{user.login}, {channel.name}, {msg.id}, {msg.text}. Actions using "
            "{msg.*} only show when the card was opened from that user's "
            "message.", self)
        hint.setWordWrap(True)
        self.box.addWidget(hint)
        self.reload()

    def _cells(self, entry: dict) -> list[QTableWidgetItem]:
        return [QTableWidgetItem(str(entry.get("name", ""))),
                QTableWidgetItem(str(entry.get("template", "")))]

    def _ask(self, entry: dict | None) -> dict | None:
        old = () if entry is None else (entry.get("name", ""), entry.get("template", ""))
        editor = _TextPairEditor(
            "Add Moderation Action" if entry is None else "Edit Moderation Action",
            "Button label", "Command template", *old, parent=self)
        if editor.exec() != _ACCEPTED:
            return None
        name, template = editor.values()
        return {"name": name, "template": template}

    def values(self) -> list[dict]:
        """The actions as edited."""
        return self.items


class HotkeysPage(QWidget):
    """One shortcut per action; setting one takes it away from any other action."""

    def __init__(self, settings: Settings, parent: QWidget):
        super().__init__(parent)
        # An absent key means the default binding; a cleared "" stays empty.
        self.bindings: dict[str, str] = {}
        for name, default in HOTKEY_DEFAULTS.items():
            value = settings.get(f"hotkeys.{name}")
            self.bindings[name] = default if value is None else str(value)
        layout = QVBoxLayout(self)
        self.table = QTableWidget(0, 2, self)
        self.table.setHorizontalHeaderLabels(["Action", "Shortcut"])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        layout.addWidget(self.table)
        row = QHBoxLayout()
        set_button = QPushButton("Set Shortcut…", self)
        set_button.clicked.connect(self.set_selected)
        clear_button = QPushButton("Clear", self)
        clear_button.clicked.connect(self.clear_selected)
        row.addWidget(set_button)
        row.addWidget(clear_button)
        row.addStretch(1)
        layout.addLayout(row)
        self.reload()

    def reload(self) -> None:
        """Fill the table from `bindings`."""
        self.table.setRowCount(len(HOTKEY_DEFAULTS))
        for row, name in enumerate(HOTKEY_DEFAULTS):
            self.table.setItem(row, 0, QTableWidgetItem(HOTKEY_LABELS[name]))
            self.table.setItem(row, 1, QTableWidgetItem(self.bindings[name]))

    def _selected(self) -> str | None:
        row = self.table.currentRow()
        return None if row < 0 else list(HOTKEY_DEFAULTS)[row]

    def set_selected(self) -> None:
        """Capture a new shortcut for the selected action."""
        name = self._selected()
        if name is None:
            return
        capture = _KeyCaptureDialog(self.bindings[name], self)
        if capture.exec() == _ACCEPTED:
            sequence = capture.sequence()
            for other, value in self.bindings.items():
                if other != name and value and value == sequence:
                    self.bindings[other] = ""
            self.bindings[name] = sequence
            self.reload()

    def clear_selected(self) -> None:
        """Remove the selected action's shortcut."""
        name = self._selected()
        if name is not None:
            self.bindings[name] = ""
            self.reload()

    def values(self) -> dict[str, str]:
        """Every action's shortcut ("" for none)."""
        return self.bindings
