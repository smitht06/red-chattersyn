"""Where the Twitch dashboard panel lives: a dock on the right of the main window."""

from __future__ import annotations

from PySide6.QtCore import QObject, QSettings, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QDockWidget, QMainWindow, QVBoxLayout, QWidget

from .panel import DashboardPanel

FIRST_WIDTH = 320
MIN_WIDTH = 260
DETACHED_SIZE = (420, 700)


class DetachedWindow(QWidget):
    """The panel's own top-level window (no parent: not owned by the main window).
    The user closing it docks the panel again, unless the app is quitting."""

    def __init__(self, host: DashboardHost):
        super().__init__(None, Qt.WindowType.Window)
        self._host = host
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.panel_layout = layout

    def closeEvent(self, event) -> None:
        event.accept()
        self._host._on_window_closed()


class DashboardHost(QObject):
    """Shows and hides the panel, docked on the right or in its own window. Hidden
    by default; the dock cannot be closed, floated or moved by hand (the panel
    draws its own header with a ✕)."""

    shown_changed = Signal(bool)

    def __init__(self, win: QMainWindow, panel: DashboardPanel, qsettings: QSettings):
        super().__init__(win)
        self._win = win
        self._panel = panel
        self._qsettings = qsettings
        self._dock = QDockWidget("Twitch Dashboard", win)
        self._dock.setObjectName("twitch_dashboard")
        self._dock.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea)
        self._dock.setFeatures(QDockWidget.DockWidgetFeature.NoDockWidgetFeatures)
        self._dock.setTitleBarWidget(QWidget(self._dock))  # empty: no Qt title bar
        self._dock.setWidget(panel)
        win.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self._dock)
        self._shown = False
        self._detached = False
        self._quitting = False
        self._dock_width = FIRST_WIDTH
        self._shortcut: QShortcut | None = None
        self._window = DetachedWindow(self)
        win.destroyed.connect(self._window.deleteLater)  # parentless: would outlive the window
        panel.setMinimumWidth(MIN_WIDTH)
        self._dock.hide()
        panel.hide_clicked.connect(self.hide_panel)
        panel.detach_clicked.connect(self._toggle_detached)

    @property
    def dock(self) -> QDockWidget:
        return self._dock

    @property
    def panel(self) -> DashboardPanel:
        return self._panel

    @property
    def shown(self) -> bool:
        return self._shown

    def toggle(self) -> None:
        if self.shown:
            self.hide_panel()
        else:
            self.show_panel()

    def show_panel(self) -> None:
        self._set_shown(True)

    def hide_panel(self) -> None:
        self._set_shown(False)

    @property
    def detached(self) -> bool:
        return self._detached

    @property
    def window(self) -> DetachedWindow:
        return self._window

    def set_channel(self, channel: str) -> None:
        """The panel's title and the detached window's title follow the tab."""
        self._panel.set_title(channel)
        self._window.setWindowTitle(self._panel.header_title.text())

    def set_hotkey(self, sequence: str) -> None:
        """Bind the toggle hotkey inside the detached window (empty = none)."""
        if self._shortcut is not None:
            self._shortcut.setParent(None)
            self._shortcut.deleteLater()
            self._shortcut = None
        if sequence:
            self._shortcut = QShortcut(QKeySequence(sequence), self._window)
            self._shortcut.activated.connect(self.toggle)

    def quitting(self) -> None:
        """The app is closing: the detached window's next close is not an Attach."""
        self._quitting = True

    def detach(self) -> None:
        if self._detached:
            return
        if self._shown:
            self._remember_dock_width()
        self._detached = True
        self._dock.setWidget(None)
        self._window.panel_layout.addWidget(self._panel)
        self._panel.show()
        self._panel.set_detached(True)
        self._dock.hide()
        if self._shown:
            self._show_window()

    def attach(self) -> None:
        if not self._detached:
            return
        self._detached = False
        self._qsettings.setValue("dashboard/window_geometry", self._window.saveGeometry())
        self._window.hide()
        self._window.panel_layout.removeWidget(self._panel)
        self._dock.setWidget(self._panel)
        self._panel.set_detached(False)
        if self._shown:
            self._show_dock()
        else:
            self._dock.hide()

    def save(self) -> None:
        q = self._qsettings
        q.setValue("dashboard/shown", self._shown)
        q.setValue("dashboard/detached", self._detached)
        if self._detached:
            q.setValue("dashboard/window_geometry", self._window.saveGeometry())
        else:
            if self._shown:
                self._remember_dock_width()
        q.setValue("dashboard/dock_width", self._dock_width)
        q.setValue("dashboard/folded", self._panel.folded_titles())

    def apply_saved_state(self) -> None:
        """Apply the saved `dashboard/*` keys; they win over the window's
        restoreState() (which records the dock's visibility). Call it right
        after the window state is restored."""
        q = self._qsettings
        width = q.value("dashboard/dock_width", FIRST_WIDTH, type=int)
        self._dock_width = max(MIN_WIDTH, width)
        folded = q.value("dashboard/folded", [])
        if isinstance(folded, str):
            folded = [folded]
        self._panel.blockSignals(True)  # set_folded emits once per section
        try:
            self._panel.set_folded(list(folded or []))
        finally:
            self._panel.blockSignals(False)
        geometry = q.value("dashboard/window_geometry")
        if geometry is not None:
            self._window.restoreGeometry(geometry)
        else:
            self._window.resize(*DETACHED_SIZE)
        if q.value("dashboard/detached", False, type=bool):
            self.detach()
        shown = q.value("dashboard/shown", False, type=bool)
        changed = shown != self._shown
        self._shown = shown
        self._apply_visibility()
        if changed:
            self.shown_changed.emit(shown)

    # -- internals -----------------------------------------------------------------

    def _toggle_detached(self) -> None:
        if self._detached:
            self.attach()
        else:
            self.detach()

    def _on_window_closed(self) -> None:
        if self._quitting or not self._detached:
            return
        self.attach()

    def _remember_dock_width(self) -> None:
        if not self._detached and self._dock.isVisible():
            self._dock_width = max(MIN_WIDTH, self._dock.width())

    def _show_dock(self) -> None:
        self._dock.show()
        self._win.resizeDocks([self._dock], [self._dock_width], Qt.Orientation.Horizontal)

    def _show_window(self) -> None:
        self._window.show()
        self._window.raise_()

    def _apply_visibility(self) -> None:
        if self._detached:
            self._dock.hide()
            self._window.setVisible(self._shown)
        else:
            self._window.hide()
            if self._shown:
                self._show_dock()
            else:
                self._dock.hide()

    def _set_shown(self, shown: bool) -> None:
        if shown == self._shown:
            return
        if not shown:
            self._remember_dock_width()
        self._shown = shown
        self._apply_visibility()
        self.shown_changed.emit(shown)
