"""Names for icon-only buttons (accessibility): PRF-47..49."""

import datetime as dt

from PySide6.QtCore import QEvent, QPointF, QSettings, Qt
from PySide6.QtGui import QColor, QMouseEvent
from PySide6.QtWidgets import QAbstractButton, QApplication

from chattersyn.config.settings import Settings
from chattersyn.models.message import Author, Message, Platform, TextRun
from chattersyn.ui import theme
from chattersyn.ui.input_widget import InputWidget
from chattersyn.ui.main_window import MainWindow
from chattersyn.ui.pin_banner import PinRow
from chattersyn.ui.tab import Tab


def test_emote_button(qapp):
    """PRF-47."""
    widget = InputWidget(Settings({}))
    assert widget._emote_button.accessibleName() == "Emote picker"
    widget.deleteLater()


def test_pin_banner_close_buttons(qapp):
    """PRF-48."""
    twitch = PinRow("twitch", Platform.TWITCH, "Bob", QColor("#fff"), [TextRun("hi")])
    local = PinRow("local", Platform.TWITCH, "Bob", QColor("#fff"), [TextRun("hi")])
    assert twitch.close_button.accessibleName() == "Unpin"
    assert local.close_button.accessibleName() == "Close"
    twitch.deleteLater()
    local.deleteLater()


def test_chat_pin_button(qapp):
    """PRF-49: the hover pin button on a row the user may pin on Twitch."""
    theme.apply(qapp, "dark")
    tab = Tab(Settings({}))
    tab.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    tab.resize(500, 400)
    tab.show()
    try:
        tab.set_chat_pin_mode(lambda msg: "real")
        tab.add_message(Message(id="m1", platform=Platform.TWITCH, channel_id="ch",
                                ts=dt.datetime.now(), author=Author("bob", login="bob"),
                                runs=[TextRun("hello")], plain="hello"))
        tab._flush()
        QApplication.processEvents()
        view = tab.view
        pos = QPointF(view.visualRect(view.model().index(0, 0)).center())
        QApplication.sendEvent(view.viewport(), QMouseEvent(
            QEvent.Type.MouseMove, pos, view.viewport().mapToGlobal(pos),
            Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
        assert view.pin_button.accessibleName() == "Pin on Twitch"
    finally:
        tab.close()


async def test_every_symbol_button_has_a_name(qapp, tmp_path):
    """Every button whose text has no letters gets an accessible name."""
    win = MainWindow(Settings({"tabs": [{"twitch_channel": "chan"}]}), demo=True,
                     qsettings=QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    try:
        for feed in list(win._feeds):
            feed.stop()
        nameless = [
            (type(button).__name__, button.text(), button.toolTip())
            for button in win.findChildren(QAbstractButton)
            if not any(ch.isalpha() for ch in button.text()) and not button.accessibleName()
        ]
        assert nameless == []
    finally:
        win.close()
