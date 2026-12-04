"""Quick actions section of the Twitch dashboard: ad, marker, raid, shield mode
and chat modes. Widgets only: the controller persists values and calls Helix."""

from __future__ import annotations

from PySide6.QtCore import QStringListModel, Qt, Signal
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

from chattersyn.services.twitch.dashboard import Access, Control

from .section import FoldSection, StatusLine

AD_LENGTHS = (30, 60, 90, 120, 150, 180)
SLOW_RANGE = (3, 120)
FOLLOWERS_RANGE = (0, 129_600)
SHIELD_TEXT = "Shield mode"
SHIELD_UNKNOWN_TEXT = "Shield mode: unknown"
_GRANT_ORDER = (Control.AD, Control.MARKER, Control.RAID, Control.SHIELD, Control.CHAT_MODES)


class QuickActionsSection(FoldSection):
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
        index = self.ad_length.findData(seconds)
        if index >= 0:
            blocked = self.ad_length.blockSignals(True)
            self.ad_length.setCurrentIndex(index)  # programmatic: no signal
            self.ad_length.blockSignals(blocked)

    def set_raid_pending(self, pending: bool) -> None:
        self.raid_button.setVisible(not pending)
        self.cancel_raid_button.setVisible(pending)
        if pending and self._confirm_kind == "raid":
            self.confirm_row.hide()

    def set_raid_suggestions(self, names: list[str]) -> None:
        self._raid_model.setStringList(list(names))

    def set_shield(self, state: bool | None) -> None:
        self._shield = state
        self.shield_toggle.setChecked(bool(state))
        # Unknown is neither on nor off: say so instead of looking like "off".
        self.shield_toggle.setText(SHIELD_TEXT if state is not None else SHIELD_UNKNOWN_TEXT)

    def shield_state(self) -> bool | None:
        return self._shield

    def set_mode_defaults(self, slow: int, followers: int) -> None:
        self._defaults = {"slow": slow, "followers": followers}
        self._show_modes()

    def set_modes(self, state: dict) -> None:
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
