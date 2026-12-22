"""MenuController: the window's menu bar and its hotkeys (Settings → Hotkeys), and the
small actions behind them: tab switching, theme, zoom and About."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import QAbstractButton, QApplication, QMessageBox

from .. import config, version
from . import theme
from .tab import Tab

if TYPE_CHECKING:
    from .main_window import MainWindow


class MenuController(QObject):
    """Builds the menus and keeps one QShortcut per hotkey setting. A child of the
    window."""

    def __init__(self, win: MainWindow):
        super().__init__(win)
        self._win = win
        self.shortcuts: dict[str, QShortcut] = {}
        self.dashboard_action: QAction | None = None

    def _action(self, menu, text: str, slot: Callable) -> QAction:
        action = QAction(text, self._win)
        action.triggered.connect(slot)
        menu.addAction(action)
        return action

    def build(self) -> None:
        """The File, View and Help menus. Their keys live in the hotkey settings, so
        users can rebind them; only Quit has its own."""
        win = self._win
        notebook = win.notebook
        file_menu = win.menuBar().addMenu("&File")
        self._action(file_menu, "New Stream Tab", notebook.new_streamer_tab)
        self._action(file_menu, "New Twitch Tab", notebook.new_twitch_tab)
        self._action(file_menu, "New YouTube Tab", notebook.new_youtube_tab)
        file_menu.addSeparator()
        self._action(file_menu, "Close Tab", lambda: notebook.close_tab(notebook.currentIndex()))
        file_menu.addSeparator()
        self._action(file_menu, "Connect YouTube Account…", win.accounts.connect_youtube)
        self._action(file_menu, "Connect Twitch Account…", win.accounts.connect_twitch)
        file_menu.addSeparator()
        self._action(file_menu, "Preferences…", win.open_settings)
        file_menu.addSeparator()
        quit_action = self._action(file_menu, "Quit", QApplication.instance().quit)
        quit_action.setShortcut(QKeySequence("Ctrl+Q"))

        view_menu = win.menuBar().addMenu("&View")
        self._action(view_menu, "Switch Light/Dark Theme", self.toggle_theme)
        self._action(view_menu, "Mentions", win.popups.open_mentions)
        self._action(view_menu, "Emote Picker", win.input.open_emote_picker_for_current)
        view_menu.addSeparator()
        self._action(view_menu, "Zoom In", lambda: self.zoom(1.1))
        self._action(view_menu, "Zoom Out", lambda: self.zoom(1 / 1.1))
        self._action(view_menu, "Reset Zoom", lambda: self.zoom(1.0, reset=True))
        view_menu.addSeparator()
        self.dashboard_action = self._action(view_menu, "Dashboard", win.dashboard.host.toggle)
        self.dashboard_action.setCheckable(True)
        self.dashboard_action.setChecked(win.dashboard.host.shown)

        help_menu = win.menuBar().addMenu("&Help")
        self._action(help_menu, "About ChatterSyn", self.show_about)

        overflow = win.menuBar().findChild(QAbstractButton, "qt_menubar_ext_button")
        if overflow is not None:  # Qt's "more menus" arrow on a narrow window
            overflow.setAccessibleName("More menus")

    def rebind(self) -> None:
        """One QShortcut per hotkey setting. The default WindowShortcut context fires
        only when the focused widget doesn't take the key: the chat view's own Ctrl+F
        wins while it has focus."""
        win = self._win
        for shortcut in self.shortcuts.values():
            shortcut.deleteLater()
        self.shortcuts.clear()
        for name, handler in self.hotkey_handlers().items():
            sequence = win.settings.get(f"hotkeys.{name}") or ""
            if not sequence:
                continue
            shortcut = QShortcut(QKeySequence(sequence), win)
            shortcut.activated.connect(handler)
            self.shortcuts[name] = shortcut
        win.dashboard.host.set_hotkey(win.settings.get("hotkeys.toggle_dashboard") or "")
        for tab in win.notebook.tabs:  # tooltips quote the current hotkey
            tab.header.refresh_dashboard_tooltip()

    def hotkey_handlers(self) -> dict[str, Callable[[], None]]:
        """What each hotkey setting does."""
        win = self._win
        notebook = win.notebook
        return {
            "open_settings": win.open_settings,
            "new_tab": notebook.new_streamer_tab,
            "close_tab": lambda: notebook.close_tab(notebook.currentIndex()),
            "next_tab": self.next_tab,
            "prev_tab": self.prev_tab,
            "focus_input": self.focus_input,
            "toggle_search": self.toggle_search,
            "toggle_theme": self.toggle_theme,
            "emote_picker": win.input.open_emote_picker_for_current,
            "zoom_in": lambda: self.zoom(1.1),
            "zoom_out": lambda: self.zoom(1 / 1.1),
            "zoom_reset": lambda: self.zoom(1.0, reset=True),
            "toggle_dashboard": win.dashboard.host.toggle,
        }

    def next_tab(self) -> None:
        """The next tab, wrapping around."""
        notebook = self._win.notebook
        if notebook.count():
            notebook.setCurrentIndex((notebook.currentIndex() + 1) % notebook.count())

    def prev_tab(self) -> None:
        """The previous tab, wrapping around."""
        notebook = self._win.notebook
        if notebook.count():
            notebook.setCurrentIndex((notebook.currentIndex() - 1) % notebook.count())

    def focus_input(self) -> None:
        """Put the cursor in the current tab's input."""
        widget = self._win.notebook.currentWidget()
        if isinstance(widget, Tab):
            widget.input.focus_input()

    def toggle_search(self) -> None:
        """Open search in the current tab."""
        widget = self._win.notebook.currentWidget()
        if isinstance(widget, Tab):
            self._win.popups.on_search_requested(widget, "", False)

    def toggle_theme(self) -> None:
        """Switch between the dark and the light theme."""
        settings = self._win.settings
        new_theme = "light" if settings.get("theme", "dark") == "dark" else "dark"
        settings.set("theme", new_theme)
        theme.apply(QApplication.instance(), new_theme, settings.get("ui_scale", 1.0))
        settings.save()

    def zoom(self, factor: float, reset: bool = False) -> None:
        """Scale the whole UI by `factor`, or back to 100 %."""
        settings = self._win.settings
        scale = 1.0 if reset else settings.get("ui_scale", 1.0) * factor
        settings.set("ui_scale", scale)
        theme.apply(QApplication.instance(), settings.get("theme", "dark"), scale)
        settings.save()

    def show_about(self) -> None:
        """Help → About ChatterSyn."""
        QMessageBox.about(
            self._win,
            "About ChatterSyn",
            f"<b>ChatterSyn {version()}</b><br>"
            "A Chatterino-style chat client for Twitch + YouTube live chat. "
            "One input, two chats.<br><br>"
            f'<a href="{config.SITE}">Homepage</a> · '
            f'<a href="{config.PRIVACY_POLICY}">Privacy policy</a> · '
            f'<a href="{config.TERMS}">Terms</a><br><br>'
            "Licenses, YouTube terms and the diagnostic log: Settings → About.",
        )
