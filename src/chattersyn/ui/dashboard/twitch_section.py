"""The Dashboard's Twitch sections: Stream info (live state, viewers, uptime,
followers, editable title and category) and Quick actions (ad, marker, raid, shield
mode, chat modes). Widgets only: the controllers make the Helix calls."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from PySide6.QtCore import QStringListModel, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QCompleter,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from chattersyn.services.twitch.dashboard import Access, Control, format_uptime

from .section import FoldSection, StatusLine

TITLE_LABEL = "Title"
CATEGORY_LABEL = "Category"


def _now() -> datetime:
    return datetime.now(UTC)


class StreamInfoSection(FoldSection):
    """Stream info: live state, viewers, uptime, followers, and the editable title and category."""
    save_requested = Signal()
    category_typed = Signal(str)
    grant_clicked = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__("Stream info", parent)
        self.clock: Callable[[], datetime] = _now
        self._started_at = ""
        self._values = {"title": "", "category": ""}
        self._edited: set[str] = set()
        self._picked_id: str | None = None
        self._suggestions: dict[str, str] = {}
        self._grant_scopes = ("", "")

        self.state_label = QLabel("Offline", self.body)
        font = self.state_label.font()
        font.setBold(True)
        self.state_label.setFont(font)
        self.viewers_label = QLabel(self.body)
        self.uptime_label = QLabel(self.body)
        self.followers_label = QLabel(self.body)
        self.viewers_label.hide()
        self.uptime_label.hide()
        self.followers_label.hide()
        facts = QHBoxLayout()
        for label in (self.state_label, self.viewers_label, self.uptime_label):
            facts.addWidget(label)
        facts.addStretch(1)

        self.title_caption = QLabel(TITLE_LABEL, self.body)
        self.title_edit = QLineEdit(self.body)
        self.category_caption = QLabel(CATEGORY_LABEL, self.body)
        self.category_edit = QLineEdit(self.body)
        self._model = QStringListModel(self)
        self._completer = QCompleter(self._model, self)
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.category_edit.setCompleter(self._completer)

        self.grant_button = QPushButton("Grant permission", self.body)
        self.grant_button.setFlat(True)
        self.grant_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.grant_button.setStyleSheet(
            "QPushButton { color: #4a9eff; text-decoration: underline; }")
        self.grant_button.hide()
        self.save_button = QPushButton("Save", self.body)
        self.revert_button = QPushButton("Revert", self.body)
        buttons = QHBoxLayout()
        buttons.addWidget(self.grant_button)
        buttons.addStretch(1)
        buttons.addWidget(self.revert_button)
        buttons.addWidget(self.save_button)
        self.status = StatusLine(self.body)

        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(facts)
        layout.addWidget(self.followers_label)
        layout.addWidget(self.title_caption)
        layout.addWidget(self.title_edit)
        layout.addWidget(self.category_caption)
        layout.addWidget(self.category_edit)
        layout.addLayout(buttons)
        layout.addWidget(self.status)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

        self.title_edit.textEdited.connect(lambda _t: self._mark("title"))
        self.category_edit.textEdited.connect(self._category_edited)
        self._completer.activated.connect(self._picked)
        self.title_edit.returnPressed.connect(self.save_requested)
        self.category_edit.returnPressed.connect(self.save_requested)
        self.save_button.clicked.connect(self.save_requested)
        self.revert_button.clicked.connect(self.clear_edits)
        self.grant_button.clicked.connect(self._grant)
        self._refresh()

    # -- live facts ----------------------------------------------------------------

    def set_live(self, started_at: str | None, viewers: int | None) -> None:
        """Live with its start time and viewers, or offline (None)."""
        live = bool(started_at)
        self._started_at = started_at or ""
        self.state_label.setText("Live" if live else "Offline")
        self.viewers_label.setVisible(live and viewers is not None)
        if viewers is not None:
            self.viewers_label.setText(f"{viewers:,} viewer" + ("" if viewers == 1 else "s"))
        self.uptime_label.setVisible(live)
        if live:
            self._tick()
            self._timer.start()
        else:
            self._timer.stop()

    def set_followers(self, count: int | None) -> None:
        """The follower count; None hides it."""
        self.followers_label.setVisible(count is not None)
        if count is not None:
            self.followers_label.setText(f"{count:,} follower" + ("" if count == 1 else "s"))

    def stop(self) -> None:
        """Stop the uptime clock."""
        self._timer.stop()

    def _tick(self) -> None:
        self.uptime_label.setText(format_uptime(self._started_at, self.clock()))

    # -- values and edits ------------------------------------------------------------

    def set_channel_values(self, title: str, category: str) -> None:
        """Twitch's title and category; fields the user is editing keep their text."""
        self._values = {"title": title, "category": category}
        for field in ("title", "category"):
            if field not in self._edited:
                self._edit(field).setText(self._values[field])

    def values(self) -> tuple[str, str]:
        """The channel's last known (title, category), not the edit boxes."""
        return self._values["title"], self._values["category"]

    def edited_fields(self) -> set[str]:
        """The fields the user changed and hasn't saved."""
        return set(self._edited)

    def edits(self) -> tuple[str | None, str | None, str | None]:
        """The edited title, category and picked category id (None where unchanged)."""
        title = self.title_edit.text() if "title" in self._edited else None
        category = self.category_edit.text() if "category" in self._edited else None
        return title, category, self._picked_id if category is not None else None

    def set_edits(self, title: str | None, category: str | None,
                  category_id: str | None) -> None:
        """Put back unsaved edits (a tab coming back)."""
        if title is not None:
            self.title_edit.setText(title)
            self._edited.add("title")
        if category is not None:
            self.category_edit.setText(category)
            self._edited.add("category")
            self._picked_id = category_id
        self._refresh()

    def clear_edits(self) -> None:
        """Drop the edits: the fields show Twitch's values again."""
        self._edited.clear()
        self._picked_id = None
        for field in ("title", "category"):
            self._edit(field).setText(self._values[field])
        self._refresh()

    def set_suggestions(self, results: list[dict]) -> None:
        """Category suggestions from a search, offered while the field has focus."""
        self._suggestions = {str(r.get("name", "")): str(r.get("id", "")) for r in results}
        self._model.setStringList(list(self._suggestions))
        if self._suggestions and self.category_edit.hasFocus():
            self._completer.complete()

    def suggestion_names(self) -> list[str]:
        """The suggested category names."""
        return self._model.stringList()

    def set_access(self, title: Access, category: Access) -> None:
        """Enable the fields for what the account may change; disabled ones say why."""
        for edit, access in ((self.title_edit, title), (self.category_edit, category)):
            edit.setEnabled(access.usable)
            edit.setToolTip("" if access.usable else access.tooltip)
        for button in (self.save_button, self.revert_button):
            button.setEnabled(title.usable or category.usable)
        self._grant_scopes = (title.grant_scope, category.grant_scope)
        self.grant_button.setVisible(any(self._grant_scopes))

    # -- internals -----------------------------------------------------------------

    def _edit(self, field: str) -> QLineEdit:
        return self.title_edit if field == "title" else self.category_edit

    def _mark(self, field: str) -> None:
        self._edited.add(field)
        self._refresh()

    def _category_edited(self, text: str) -> None:
        self._picked_id = None
        self._mark("category")
        self.category_typed.emit(text)

    def _picked(self, name: str) -> None:
        self.category_edit.setText(name)
        self._picked_id = self._suggestions.get(name)
        self._mark("category")

    def _grant(self) -> None:
        scope = next((s for s in self._grant_scopes if s), "")
        self.grant_clicked.emit(scope)

    def _refresh(self) -> None:
        self.title_caption.setText(
            TITLE_LABEL + (" (edited)" if "title" in self._edited else ""))
        self.category_caption.setText(
            CATEGORY_LABEL + (" (edited)" if "category" in self._edited else ""))


AD_LENGTHS = (30, 60, 90, 120, 150, 180)
SLOW_RANGE = (3, 120)
FOLLOWERS_RANGE = (0, 129_600)
SHIELD_TEXT = "Shield mode"
SHIELD_UNKNOWN_TEXT = "Shield mode: unknown"
_GRANT_ORDER = (Control.AD, Control.MARKER, Control.RAID, Control.SHIELD, Control.CHAT_MODES)


class QuickActionsSection(FoldSection):
    """Quick actions: run an ad, add a marker, raid, shield mode and the chat modes."""
    run_ad = Signal(int)
    add_marker = Signal()
    raid = Signal(str)
    cancel_raid = Signal()
    shield = Signal(bool)
    chat_mode = Signal(str, bool, int)
    mode_value = Signal(str, int)
    ad_length_changed = Signal(int)
    grant_clicked = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__("Quick actions", parent)
        body = self.body
        self._shield: bool | None = None
        self._modes: dict[str, bool] = {"slow": False, "followers": False,
                                        "subs": False, "emote": False}
        self._defaults = {"slow": 30, "followers": 10}
        self._last: dict[str, int] = dict(self._defaults)
        self._grant_scopes: dict[Control, str] = {}
        self._raid_channel = ""
        self._typing: set[str] = set()

        self.ad_length = QComboBox(body)
        for n in AD_LENGTHS:
            self.ad_length.addItem(f"{n} s", n)
        self.ad_length.setCurrentIndex(self.ad_length.findData(60))
        self.ad_button = QPushButton("Run ad", body)
        self.marker_button = QPushButton("Add marker", body)
        row1 = QHBoxLayout()
        for w in (self.ad_length, self.ad_button, self.marker_button):
            row1.addWidget(w)
        row1.addStretch(1)

        self.raid_target = QLineEdit(body)
        self.raid_target.setPlaceholderText("Channel to raid")
        self._raid_model = QStringListModel(self)
        completer = QCompleter(self._raid_model, self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.raid_target.setCompleter(completer)
        self.raid_button = QPushButton("Raid", body)
        self.cancel_raid_button = QPushButton("Cancel raid", body)
        self.cancel_raid_button.hide()
        row2 = QHBoxLayout()
        row2.addWidget(self.raid_target, 1)
        row2.addWidget(self.raid_button)
        row2.addWidget(self.cancel_raid_button)

        # Inline confirmation row (no dialog).
        self._confirm_kind = ""
        self.confirm_row = QWidget(body)
        self.confirm_label = QLabel(self.confirm_row)
        self.confirm_label.setTextFormat(Qt.TextFormat.PlainText)
        self.confirm_yes = QPushButton("Run", self.confirm_row)
        self.confirm_no = QPushButton("Cancel", self.confirm_row)
        crow = QHBoxLayout(self.confirm_row)
        crow.setContentsMargins(0, 0, 0, 0)
        crow.addWidget(self.confirm_label, 1)
        crow.addWidget(self.confirm_yes)
        crow.addWidget(self.confirm_no)
        self.confirm_row.hide()

        self.shield_toggle = self._toggle(SHIELD_TEXT)
        self.slow_toggle = self._toggle("Slow mode")
        self.followers_toggle = self._toggle("Followers-only")
        self.subs_toggle = self._toggle("Subscribers-only")
        self.emote_toggle = self._toggle("Emote-only")
        self.slow_value = self._spin(*SLOW_RANGE, " s")
        self.followers_value = self._spin(*FOLLOWERS_RANGE, " min")
        grid = QGridLayout()
        grid.addWidget(self.shield_toggle, 0, 0, 1, 2)
        grid.addWidget(self.slow_toggle, 1, 0)
        grid.addWidget(self.slow_value, 1, 1)
        grid.addWidget(self.followers_toggle, 2, 0)
        grid.addWidget(self.followers_value, 2, 1)
        grid.addWidget(self.subs_toggle, 3, 0, 1, 2)
        grid.addWidget(self.emote_toggle, 4, 0, 1, 2)
        grid.setColumnStretch(0, 1)

        self.grant_button = QPushButton("Grant permission", body)
        self.grant_button.setFlat(True)
        self.grant_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.grant_button.setStyleSheet(
            "QPushButton { color: #4a9eff; text-decoration: underline; }")
        self.grant_button.hide()
        self.status = StatusLine(body)

        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(row1)
        layout.addLayout(row2)
        layout.addWidget(self.confirm_row)
        layout.addLayout(grid)
        layout.addWidget(self.grant_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.status)

        self.ad_length.currentIndexChanged.connect(
            lambda _i: self.ad_length_changed.emit(self.ad_length.currentData()))
        self.ad_button.clicked.connect(self._ask_ad)
        self.marker_button.clicked.connect(self.add_marker)
        self.raid_button.clicked.connect(self._ask_raid)
        self.raid_target.returnPressed.connect(self._ask_raid)
        self.cancel_raid_button.clicked.connect(self.cancel_raid)
        self.confirm_yes.clicked.connect(self._confirmed)
        self.confirm_no.clicked.connect(self.confirm_row.hide)
        self.shield_toggle.clicked.connect(self._shield_clicked)
        for mode, toggle in self._mode_toggles().items():
            toggle.clicked.connect(lambda _c=False, m=mode: self._mode_clicked(m))
        for mode, spin in (("slow", self.slow_value), ("followers", self.followers_value)):
            spin.editingFinished.connect(lambda m=mode: self._field_finished(m))
            spin.lineEdit().textEdited.connect(lambda _t, m=mode: self._typing.add(m))
        self.grant_button.clicked.connect(self._grant)
        self._show_modes()

    # -- API -----------------------------------------------------------------------

    def set_ad_length(self, seconds: int) -> None:
        """Select the remembered ad length without a signal."""
        index = self.ad_length.findData(seconds)
        if index >= 0:
            blocked = self.ad_length.blockSignals(True)
            self.ad_length.setCurrentIndex(index)  # programmatic: no signal
            self.ad_length.blockSignals(blocked)

    def set_raid_pending(self, pending: bool) -> None:
        """While a raid counts down, Cancel raid replaces Raid."""
        self.raid_button.setVisible(not pending)
        self.cancel_raid_button.setVisible(pending)
        if pending and self._confirm_kind == "raid":
            self.confirm_row.hide()

    def set_raid_suggestions(self, names: list[str]) -> None:
        """The channels offered in the raid field."""
        self._raid_model.setStringList(list(names))

    def set_shield(self, state: bool | None) -> None:
        """Twitch's shield state; None shows it as unknown."""
        self._shield = state
        self.shield_toggle.setChecked(bool(state))
        # Unknown is neither on nor off: say so instead of looking like "off".
        self.shield_toggle.setText(SHIELD_TEXT if state is not None else SHIELD_UNKNOWN_TEXT)

    def shield_state(self) -> bool | None:
        """The shield state last set (None = unknown)."""
        return self._shield

    def set_mode_defaults(self, slow: int, followers: int) -> None:
        """The remembered slow-mode seconds and followers-only minutes."""
        self._defaults = {"slow": slow, "followers": followers}
        self._show_modes()

    def set_modes(self, state: dict) -> None:
        """The chat-mode toggles follow Twitch's ROOMSTATE."""
        slow = state.get("slow")
        followers = state.get("followers_only")
        self._modes["slow"] = isinstance(slow, int) and slow > 0
        self._modes["followers"] = isinstance(followers, int) and followers >= 0
        self._modes["subs"] = bool(state.get("subs_only"))
        self._modes["emote"] = bool(state.get("emote_only"))
        if self._modes["slow"]:
            self._defaults_shown("slow", slow)
        if self._modes["followers"]:
            self._defaults_shown("followers", followers)
        self._show_modes()

    def dismiss_confirm(self) -> None:
        """Hide the inline confirmation without emitting anything."""
        self.confirm_row.hide()

    def set_access(self, access: dict[Control, Access]) -> None:
        """Enable each control for what the account may do; disabled ones say why."""
        groups = {
            Control.AD: (self.ad_length, self.ad_button),
            Control.MARKER: (self.marker_button,),
            Control.RAID: (self.raid_target, self.raid_button, self.cancel_raid_button),
            Control.SHIELD: (self.shield_toggle,),
            Control.CHAT_MODES: (self.slow_toggle, self.followers_toggle, self.subs_toggle,
                                 self.emote_toggle, self.slow_value, self.followers_value),
        }
        for control, widgets in groups.items():
            entry = access.get(control)
            usable = entry is None or entry.usable
            for w in widgets:
                w.setEnabled(usable)
                w.setToolTip("" if usable else entry.tooltip)
            if not usable and self._confirm_kind == {Control.AD: "ad", Control.RAID: "raid"}.get(control):
                self.dismiss_confirm()
        self._grant_scopes = {c: access[c].grant_scope for c in _GRANT_ORDER
                              if c in access and access[c].grant_scope}
        self.grant_button.setVisible(bool(self._grant_scopes))

    # -- internals -----------------------------------------------------------------

    def _toggle(self, text: str) -> QPushButton:
        button = QPushButton(text, self.body)
        button.setCheckable(True)
        return button

    def _spin(self, low: int, high: int, suffix: str) -> QSpinBox:
        spin = QSpinBox(self.body)
        spin.setRange(low, high)
        spin.setSuffix(suffix)
        spin.setKeyboardTracking(False)
        return spin

    def _mode_toggles(self) -> dict[str, QPushButton]:
        return {"slow": self.slow_toggle, "followers": self.followers_toggle,
                "subs": self.subs_toggle, "emote": self.emote_toggle}

    def _spin_for(self, mode: str) -> QSpinBox:
        return self.slow_value if mode == "slow" else self.followers_value

    def _editing(self, mode: str) -> bool:
        return mode in self._typing or self._spin_for(mode).hasFocus()

    def _defaults_shown(self, mode: str, value: int) -> None:
        if self._editing(mode):
            return
        spin = self._spin_for(mode)
        spin.setValue(value)
        self._last[mode] = spin.value()

    def _show_modes(self) -> None:
        for mode, toggle in self._mode_toggles().items():
            toggle.setChecked(self._modes[mode])
        for mode, spin in (("slow", self.slow_value), ("followers", self.followers_value)):
            if not self._modes[mode] and not self._editing(mode):
                spin.setValue(self._defaults[mode])
                self._last[mode] = spin.value()

    def _show_confirm(self, kind: str, text: str, yes: str) -> None:
        self._confirm_kind = kind
        self.confirm_label.setText(text)
        self.confirm_yes.setText(yes)
        self.confirm_row.show()

    def _ask_ad(self) -> None:
        self._show_confirm("ad", f"Run a {self.ad_length.currentData()} s ad now?", "Run")

    def _ask_raid(self) -> None:
        channel = self.raid_target.text().strip().lstrip("#")
        if not channel or not self.raid_button.isVisibleTo(self):
            return
        self._raid_channel = channel
        self._show_confirm("raid", f"Raid {channel}?", "Raid")

    def _confirmed(self) -> None:
        kind = self._confirm_kind
        self.confirm_row.hide()
        if kind == "ad":
            self.run_ad.emit(self.ad_length.currentData())
        elif kind == "raid":
            self.raid.emit(self._raid_channel)

    def _shield_clicked(self) -> None:
        self.shield_toggle.setChecked(bool(self._shield))  # state follows set_shield
        self.shield.emit(not self._shield)

    def _mode_clicked(self, mode: str) -> None:
        on = self._modes[mode]
        self._mode_toggles()[mode].setChecked(on)  # state follows set_modes
        if on:
            self.chat_mode.emit(mode, False, 0)
        else:
            value = {"slow": self.slow_value, "followers": self.followers_value}.get(mode)
            self.chat_mode.emit(mode, True, value.value() if value else 0)

    def _field_finished(self, mode: str) -> None:
        spin = self._spin_for(mode)
        self._typing.discard(mode)
        if not self._modes[mode]:
            self._defaults[mode] = spin.value()  # remembered while off
        if spin.value() != self._last.get(mode):
            self._last[mode] = spin.value()
            self.mode_value.emit(mode, spin.value())

    def _grant(self) -> None:
        scope = next(iter(self._grant_scopes.values()), "")
        self.grant_clicked.emit(scope)
