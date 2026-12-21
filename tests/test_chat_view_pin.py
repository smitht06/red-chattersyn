"""pinned-messages 2.1: the hover pin button and the Moderate pin lengths
(PIN-4, PIN-5, PIN-15)."""

import datetime as dt
from itertools import count

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QMenu

from chattersyn.config.settings import Settings
from chattersyn.models.message import Author, Message, Platform, TextRun
from chattersyn.ui import theme
from chattersyn.ui.tab import Tab

_ids = count()


def _msg(text="hello chat", *, msg_id=None, platform=Platform.TWITCH, system=False):
    return Message(id=msg_id if msg_id is not None else f"p{next(_ids)}", platform=platform,
                   channel_id="ch", ts=dt.datetime.now(),
                   author=None if system else Author("bob", login="bob", color="#1e90ff"),
                   runs=[TextRun(text)], plain=text)


@pytest.fixture
def tab(qapp):
    theme.apply(qapp, "dark")
    t = Tab(Settings({}))
    t.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    t.resize(500, 400)
    t.show()
    yield t
    t.close()


def _add(tab, msg):
    tab.add_message(msg)
    tab._flush()
    QApplication.processEvents()
    return msg


def _hover(tab, row=0):
    view = tab.view
    rect = view.visualRect(view.model().index(row, 0))
    pos = QPointF(rect.center())
    QApplication.sendEvent(view.viewport(), QMouseEvent(
        QEvent.Type.MouseMove, pos, view.viewport().mapToGlobal(pos),
        Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
    return rect


def _requests(tab):
    seen = []
    tab.pin_requested.connect(lambda msg, duration: seen.append((msg, duration)))
    return seen


def test_hover_shows_pin_button_at_the_rows_right(tab):
    tab.view.set_chat_pin_mode(lambda msg: "real")
    _add(tab, _msg())
    rect = _hover(tab)
    button = tab.view.pin_button
    assert button.isVisible()
    assert button.toolTip() == "Pin on Twitch (everyone sees it)"
    assert button.geometry().right() <= rect.right()
    assert button.geometry().right() >= rect.right() - 40
    assert rect.top() <= button.geometry().center().y() <= rect.bottom()


def test_local_mode_tooltip(tab):
    tab.view.set_chat_pin_mode(lambda msg: "local")
    _add(tab, _msg(platform=Platform.YOUTUBE))
    _hover(tab)
    assert tab.view.pin_button.toolTip() == "Pin for me only (viewers don't see it)"


def test_no_button_on_system_rows(tab):
    """PIN-4."""
    tab.view.set_chat_pin_mode(lambda msg: "real")
    _add(tab, _msg("Twitch connected", system=True))
    _hover(tab)
    assert not tab.view.pin_button.isVisible()


def test_own_message_gets_its_button_when_the_id_arrives(tab):
    """PIN-4 / PIN-15: an own row waiting for its id has no button; the same
    row has one once the id is set in place."""
    tab.view.set_chat_pin_mode(lambda msg: "real")
    msg = _add(tab, _msg(msg_id="optimistic-abc"))
    _hover(tab)
    assert not tab.view.pin_button.isVisible()
    msg.id = "real-1"
    _hover(tab)
    assert tab.view.pin_button.isVisible()


def test_click_real_and_local(tab):
    seen = _requests(tab)
    mode = {"value": "real"}
    tab.view.set_chat_pin_mode(lambda msg: mode["value"])
    msg = _add(tab, _msg())
    _hover(tab)
    tab.view.pin_button.click()
    mode["value"] = "local"
    _hover(tab)
    tab.view.pin_button.click()
    assert seen == [(msg, None), (msg, "local")]


def test_leaving_hides_the_button(tab):
    tab.view.set_chat_pin_mode(lambda msg: "real")
    _add(tab, _msg())
    _hover(tab)
    QApplication.sendEvent(tab.view.viewport(), QEvent(QEvent.Type.Leave))
    assert not tab.view.pin_button.isVisible()


def _moderate_labels(menu: QMenu) -> list[str]:
    return [action.text() for action in menu.actions() if action.text()]


def test_moderate_menu_pin_lengths(tab):
    """PIN-5: five real lengths; "Pin for 5 minutes" asks for 300 s."""
    seen = _requests(tab)
    tab.view.set_chat_pin_mode(lambda msg: "real")
    msg = _add(tab, _msg())
    menu = tab.view.moderate_menu(msg)
    labels = _moderate_labels(menu)
    for label in ("Pin until the stream ends", "Pin for 1 minute", "Pin for 5 minutes",
                  "Pin for 10 minutes", "Pin for 30 minutes"):
        assert label in labels
    assert "Pin for me only" not in labels
    next(a for a in menu.actions() if a.text() == "Pin for 5 minutes").trigger()
    next(a for a in menu.actions() if a.text() == "Pin until the stream ends").trigger()
    assert seen == [(msg, 300), (msg, None)]


def test_moderate_menu_local_pin(tab):
    seen = _requests(tab)
    tab.view.set_chat_pin_mode(lambda msg: "local")
    msg = _add(tab, _msg(platform=Platform.YOUTUBE))
    menu = tab.view.moderate_menu(msg)
    labels = _moderate_labels(menu)
    assert "Pin for me only" in labels and "Pin for 5 minutes" not in labels
    next(a for a in menu.actions() if a.text() == "Pin for me only").trigger()
    assert seen == [(msg, "local")]


def test_default_mode_is_local(tab):
    _add(tab, _msg())
    _hover(tab)
    assert tab.view.pin_button.toolTip() == "Pin for me only (viewers don't see it)"


def test_own_message_pin_icon_at_once_AVF_102(tab):
    """AVF-102: with the mouse resting on an own row, the pin icon appears when
    its real id arrives, without another mouse move."""
    from PySide6.QtTest import QTest
    tab.view.set_chat_pin_mode(lambda msg: "real")
    msg = _add(tab, _msg(msg_id="optimistic-xyz"))
    _hover(tab)
    assert not tab.view.pin_button.isVisible()
    msg.id = "real-2"
    QTest.qWait(400)
    assert tab.view.pin_button.isVisible()
