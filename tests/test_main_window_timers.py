"""Delayed actions end with their window (app-lifecycle): AVF-86, AVF-87.

A one-shot timer the main window arms must die with the window: the suite deletes
every window after each test, and a timer that outlived its window used to fire
into the next test ("Internal C++ object already deleted")."""

import sys

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QSettings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from chattersyn.config.settings import Settings
from chattersyn.models.message import Author, Message, Platform
from chattersyn.services.twitch.mapper import ClearChat
from chattersyn.ui.main_window import MainWindow


def _window(tmp_path) -> MainWindow:
    w = MainWindow(Settings({"tabs": [{"twitch_channel": "chan"}]}), demo=True,
                   qsettings=QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    for feed in list(w._feeds):  # silence the demo feed generator
        feed.stop()
    w._feeds.clear()
    return w


def _delete(window: MainWindow) -> None:
    window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def errors(monkeypatch):
    """Exceptions raised in Qt callbacks reach sys.excepthook."""
    seen: list = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc: seen.append(exc))
    return seen


async def test_timeout_expiry_after_window_gone_AVF_86(tmp_path, errors):
    """AVF-86: a timeout that ends after the main window went away runs nothing."""
    win = _window(tmp_path)
    tab = win._tabs[0]
    tab.add_message(Message.text(Platform.TWITCH, "chan", Author(name="Bob", login="bob"), "hi"))
    tab._flush()
    win._on_bridge_event(ClearChat(channel="chan", user="bob", duration=1))
    _delete(win)
    QTest.qWait(1300)  # past the 1-second timeout
    assert errors == []


async def test_keyring_warning_after_window_gone_AVF_87(tmp_path, errors, monkeypatch):
    """AVF-87: the keyring warning doesn't open once the main window went away."""
    shown: list = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: shown.append(args))
    win = _window(tmp_path)
    win._warn_secrets_fallback(tmp_path / "secrets.json")
    _delete(win)
    QTest.qWait(50)
    assert shown == []
    assert errors == []
