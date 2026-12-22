"""Settings pages: Emotes (emoji for YouTube), Safety and Browser Sources.

Each page edits its own copy; SettingsDialog.accept reads it back.
"""

from __future__ import annotations

from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QFontComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..config import Settings
from ..core.image_cache import image_cache
from ..models import Platform
from ..services.emotes.emote_registry import DEFAULT_EMOJI, emoji_map
from ..services.moderation import ChatSafety, IgnoredPerson


class EmotesPage(QWidget):
    """What YouTube gets for emotes (YouTube chat is plain text), and the image cache."""

    def __init__(self, settings: Settings, parent: QWidget):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        explain = QLabel(
            "YouTube chat can't show Twitch, 7TV, BTTV or FFZ emotes, so emotes in "
            "your messages are sent to Twitch only and left out of the YouTube "
            "copy. A message that's only emotes isn't sent to YouTube at all.", self)
        explain.setWordWrap(True)
        layout.addWidget(explain)
        self.use_emoji = QCheckBox("On YouTube, replace emotes with a matching emoji", self)
        self.use_emoji.setToolTip(
            "Uses the table below, e.g. KEKW → 🤣. Emotes without an emoji are "
            "still left out. Twitch always gets the real emote.")
        self.use_emoji.setChecked(bool(settings.get("youtube_emotes.emoji", False)))
        layout.addWidget(self.use_emoji)

        table_label = QLabel("Emote → emoji (names are case-sensitive):", self)
        layout.addWidget(table_label)
        self.table = QTableWidget(0, 2, self)
        self.table.setHorizontalHeaderLabels(["Emote", "Emoji"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        for name, emoji in sorted(emoji_map(settings).items(), key=lambda kv: kv[0].lower()):
            self.append_row(name, emoji)
        self.table.setColumnWidth(0, 200)  # fits FeelsGoodMan, ResidentSleeper…
        layout.addWidget(self.table, 1)
        # Takes the table's space while it's hidden, so the page stays packed at the top.
        self._filler = QWidget(self)
        self._filler.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout.addWidget(self._filler, 1)

        row = QHBoxLayout()
        add = QPushButton("Add", self)
        add.clicked.connect(self._add_row)
        remove = QPushButton("Remove", self)
        remove.clicked.connect(self._remove_row)
        reset = QPushButton("Reset to defaults", self)
        reset.clicked.connect(self.reset_rows)
        for button in (add, remove, reset):
            row.addWidget(button)
        # The table only matters while emoji sending is on.
        self._emoji_widgets = (table_label, self.table, add, remove, reset)
        self.use_emoji.toggled.connect(self._show_table)
        self._show_table(self.use_emoji.isChecked())
        row.addStretch(1)
        self.clear_cache = QPushButton("Clear emote cache", self)
        self.clear_cache.setToolTip("Delete downloaded emote/badge images from disk")
        self.clear_cache.setEnabled(image_cache.disk is not None)
        self.clear_cache.clicked.connect(self._clear_image_cache)
        row.addWidget(self.clear_cache)
        layout.addLayout(row)

    def _show_table(self, enabled: bool) -> None:
        for widget in self._emoji_widgets:
            widget.setVisible(enabled)
        self._filler.setVisible(not enabled)

    def append_row(self, name: str = "", emoji: str = "") -> int:
        """Add a table row; its index."""
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(name))
        self.table.setItem(row, 1, QTableWidgetItem(emoji))
        return row

    def _add_row(self) -> None:
        row = self.append_row()
        self.table.setCurrentCell(row, 0)
        self.table.editItem(self.table.item(row, 0))

    def _remove_row(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)

    def reset_rows(self) -> None:
        """Put the built-in emote → emoji table back."""
        self.table.setRowCount(0)
        for name, emoji in sorted(DEFAULT_EMOJI.items(), key=lambda kv: kv[0].lower()):
            self.append_row(name, emoji)

    def rows(self) -> dict[str, str]:
        """The table's complete rows (a saved table replaces the defaults)."""
        rows: dict[str, str] = {}
        for row in range(self.table.rowCount()):
            cells = [self.table.item(row, column) for column in (0, 1)]
            name, emoji = ((cell.text() if cell else "").strip() for cell in cells)
            if name and emoji:
                rows[name] = emoji
        return rows

    def _clear_image_cache(self) -> None:
        if image_cache.disk is None:
            return
        try:
            image_cache.disk.clear()
        except OSError as exc:
            QMessageBox.warning(self, "Clear emote cache", f"Couldn't clear the cache: {exc}")
            return
        self.clear_cache.setText("Cache cleared")
        self.clear_cache.setEnabled(False)

    def values(self) -> dict:
        """The page's settings; an unedited table is stored as None to follow the defaults."""
        rows = self.rows()
        return {"youtube_emotes.emoji": self.use_emoji.isChecked(),
                "youtube_emotes.map": None if rows == DEFAULT_EMOJI else rows}


def _person_row(person: IgnoredPerson) -> str:
    platform = "YouTube" if person.platform is Platform.YOUTUBE else "Twitch"
    return f"{person.name or person.user_id} · {platform}"


class SafetyPage(QWidget):
    """Ignored people and hidden words. Edits apply on OK, through MainWindow, so a
    removal does what the card's Unignore does (it also unblocks on Twitch)."""

    def __init__(self, safety: ChatSafety | None, parent: QWidget):
        super().__init__(parent)
        self._people: list[IgnoredPerson] = safety.people() if safety else []
        self._removed: list[IgnoredPerson] = []
        self._hidden: list[str] = safety.hidden_words() if safety else []
        layout = QVBoxLayout(self)
        layout.addWidget(self._heading("Ignored people"))
        self.ignored_list = QListWidget(self)
        for person in self._people:
            self.ignored_list.addItem(_person_row(person))
        layout.addWidget(self.ignored_list)
        people_buttons = QHBoxLayout()
        self.remove_ignored_button = QPushButton("Remove", self)
        self.remove_ignored_button.clicked.connect(self._remove_ignored)
        people_buttons.addWidget(self.remove_ignored_button)
        people_buttons.addStretch(1)
        layout.addLayout(people_buttons)
        layout.addWidget(self._hint(
            "Their messages and events don't show in ChatterSyn. Ignore and Unignore "
            "are on a user's card (click their name)."))

        layout.addWidget(self._heading("Hidden words"))
        self.hidden_list = QListWidget(self)
        self.hidden_list.addItems(self._hidden)
        layout.addWidget(self.hidden_list)
        words_row = QHBoxLayout()
        self.hidden_entry = QLineEdit(self)
        self.hidden_entry.setPlaceholderText("A word or phrase")
        self.hidden_entry.returnPressed.connect(self._add_hidden_word)
        self.add_hidden_button = QPushButton("Add", self)
        self.add_hidden_button.clicked.connect(self._add_hidden_word)
        self.remove_hidden_button = QPushButton("Remove", self)
        self.remove_hidden_button.clicked.connect(self._remove_hidden_word)
        words_row.addWidget(self.hidden_entry, 1)
        words_row.addWidget(self.add_hidden_button)
        words_row.addWidget(self.remove_hidden_button)
        layout.addLayout(words_row)
        layout.addWidget(self._hint(
            "Messages with one of these as a whole word, in any case, don't show. "
            "Your own messages always show; chat logs still keep everything."))

    def _heading(self, text: str) -> QLabel:
        label = QLabel(text, self)
        label.setStyleSheet("font-weight: bold;")
        return label

    def _hint(self, text: str) -> QLabel:
        label = QLabel(text, self)
        label.setWordWrap(True)
        return label

    def _remove_ignored(self) -> None:
        row = self.ignored_list.currentRow()
        if 0 <= row < len(self._people):
            self._removed.append(self._people.pop(row))
            self.ignored_list.takeItem(row)

    def _add_hidden_word(self) -> None:
        word = self.hidden_entry.text().strip()
        self.hidden_entry.clear()
        if word and word.lower() not in (w.lower() for w in self._hidden):
            self._hidden.append(word)
            self.hidden_list.addItem(word)

    def _remove_hidden_word(self) -> None:
        row = self.hidden_list.currentRow()
        if 0 <= row < len(self._hidden):
            del self._hidden[row]
            self.hidden_list.takeItem(row)

    def removed_people(self) -> list[IgnoredPerson]:
        """People removed from "Ignored people"."""
        return list(self._removed)

    def hidden_words(self) -> list[str]:
        """The "Hidden words" list as edited."""
        return list(self._hidden)


def _qcolor(value: str) -> QColor:
    """#RRGGBB or #AARRGGBB (Qt's order) to a QColor."""
    color = QColor(value)
    return color if color.isValid() else QColor("#ffffff")


class BrowserSourcePage(QWidget):
    """The OBS browser source: on/off, the URL to paste into OBS, and the look."""

    def __init__(self, settings: Settings, status: str, parent: QWidget):
        super().__init__(parent)
        conf = settings.get("browser_source") or {}
        form = QFormLayout(self)
        self.enabled = QCheckBox("Show chat as a browser source for OBS", self)
        self.enabled.setChecked(bool(conf.get("enabled", False)))
        form.addRow("", self.enabled)

        self.port = QSpinBox(self)
        self.port.setRange(1024, 65535)
        self.port.setValue(int(conf.get("port", 17830)))
        self.url = QLineEdit(self)
        self.url.setReadOnly(True)
        self.copy = QPushButton("Copy", self)
        self.copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.url.text()))
        url_row = QHBoxLayout()
        url_row.addWidget(self.url, 1)
        url_row.addWidget(self.copy)
        form.addRow("URL:", url_row)
        self.port.valueChanged.connect(self._show_url)
        self._show_url()
        form.addRow("Port:", self.port)
        self.status = QLabel(status, self)
        self.status.setWordWrap(True)
        form.addRow("Status:", self.status)
        hint = QLabel("In OBS: Sources → + → Browser, paste the URL, size 400 × 600. "
                      "Start ChatterSyn before OBS — or press Refresh on the source if "
                      "OBS loaded it first.", self)
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #8a8a8a;")
        form.addRow("", hint)

        self.font_box = QFontComboBox(self)
        # "" is the page's own default font. The combo always shows some font,
        # so only a font the user picks is saved.
        self.font_family = str(conf.get("font_family") or "")
        if self.font_family:
            self.font_box.setCurrentFont(self.font_family)
        self.font_box.currentFontChanged.connect(
            lambda font: setattr(self, "font_family", font.family()))
        self.font_size = QSpinBox(self)
        self.font_size.setRange(10, 72)
        self.font_size.setSuffix(" px")
        self.font_size.setValue(int(conf.get("font_size", 20)))
        font_row = QHBoxLayout()
        font_row.addWidget(self.font_box, 1)
        font_row.addWidget(self.font_size)
        form.addRow("Font:", font_row)

        self.text_color = str(conf.get("text_color", "#ffffff"))
        self.background = str(conf.get("background", "#00000000"))
        self.text_button = QPushButton("Text colour…", self)
        self.text_button.clicked.connect(lambda: self._pick_color("text"))
        self.background_button = QPushButton("Background…", self)
        self.background_button.clicked.connect(lambda: self._pick_color("background"))
        colour_row = QHBoxLayout()
        colour_row.addWidget(self.text_button)
        colour_row.addWidget(self.background_button)
        colour_row.addStretch(1)
        form.addRow("Colours:", colour_row)
        self._show_colors()
        self.bg_fill = QCheckBox(
            "Background fills the whole source (not just behind messages)", self)
        self.bg_fill.setChecked(bool(conf.get("background_fills_source", True)))
        form.addRow("", self.bg_fill)

        self.outline = self._switch(form, "Outline the text (easier to read over video)",
                                    conf.get("outline", True))
        self.icons = self._switch(form, "Platform icons (Twitch / YouTube)",
                                  conf.get("show_platform_icons", True))
        self.badges = self._switch(form, "Badges", conf.get("show_badges", True))
        self.emotes = self._switch(form, "Emotes as images", conf.get("show_emotes", True))
        self.timestamps = self._switch(form, "Timestamps", conf.get("show_timestamps", False))

        fade = int(conf.get("fade_seconds", 30))
        self.keep = QCheckBox("Keep messages until the limit is reached", self)
        self.keep.setChecked(fade <= 0)
        self.fade = QSpinBox(self)
        self.fade.setRange(1, 600)
        self.fade.setSuffix(" s")
        self.fade.setValue(fade if fade > 0 else 30)
        self.fade.setEnabled(fade > 0)
        self.keep.toggled.connect(lambda keep: self.fade.setEnabled(not keep))
        form.addRow("", self.keep)
        form.addRow("Fade messages after:", self.fade)
        self.limit = QSpinBox(self)
        self.limit.setRange(5, 200)
        self.limit.setValue(int(conf.get("max_messages", 50)))
        form.addRow("Show at most:", self.limit)

    def _switch(self, form: QFormLayout, text: str, checked) -> QCheckBox:
        box = QCheckBox(text, self)
        box.setChecked(bool(checked))
        form.addRow("", box)
        return box

    def _show_url(self) -> None:
        self.url.setText(f"http://localhost:{self.port.value()}/chat")

    def _pick_color(self, which: str) -> None:
        current = self.text_color if which == "text" else self.background
        options = (QColorDialog.ColorDialogOption.ShowAlphaChannel
                   if which == "background" else QColorDialog.ColorDialogOption(0))
        color = QColorDialog.getColor(_qcolor(current), self, "Pick a colour", options)
        if not color.isValid():
            return
        if which == "text":
            self.text_color = color.name(QColor.NameFormat.HexRgb)
        else:
            self.background = color.name(QColor.NameFormat.HexArgb)
        self._show_colors()

    def _show_colors(self) -> None:
        """Each colour button shows its colour as a swatch along its left edge."""
        text = _qcolor(self.text_color)
        background = _qcolor(self.background)
        self.text_button.setStyleSheet(
            f"QPushButton {{ border-left: 14px solid {text.name()}; padding-left: 6px; }}")
        swatch = (f"rgba({background.red()},{background.green()},{background.blue()},"
                  f"{background.alphaF():.2f})")
        self.background_button.setStyleSheet(
            f"QPushButton {{ border-left: 14px solid {swatch}; padding-left: 6px; }}")
        self.text_button.setToolTip(f"Text colour: {self.text_color}")
        transparent = " (transparent)" if background.alpha() == 0 else ""
        self.background_button.setToolTip(
            f"Background: {self.background}{transparent} — fills the whole source")

    def values(self) -> dict:
        """The browser source settings as stored under "browser_source"."""
        return {
            "enabled": self.enabled.isChecked(),
            "port": self.port.value(),
            "font_family": self.font_family,
            "font_size": self.font_size.value(),
            "text_color": self.text_color,
            "background": self.background,
            "background_fills_source": self.bg_fill.isChecked(),
            "outline": self.outline.isChecked(),
            "show_platform_icons": self.icons.isChecked(),
            "show_badges": self.badges.isChecked(),
            "show_emotes": self.emotes.isChecked(),
            "show_timestamps": self.timestamps.isChecked(),
            "fade_seconds": 0 if self.keep.isChecked() else self.fade.value(),
            "max_messages": self.limit.value(),
        }
