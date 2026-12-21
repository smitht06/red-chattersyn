"""Connect YouTube in the App Store build: the App Store YouTube box (AVF-29..31,
AVF-74, AVF-75)."""

import asyncio
import json
import types

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QMessageBox, QPushButton

from chattersyn.config.settings import Settings
from chattersyn.core.bus import bridge
from chattersyn.services.youtube.auth import CLIENT_SECRETS_KEY, YouTubeAuth
from chattersyn.services.youtube.service import YouTubeService
from chattersyn.ui import main_window as mw
from chattersyn.ui.main_window import MainWindow

BOX_TEXT = (
    "The App Store version reads public YouTube chats without signing in. To send "
    "messages, moderate or edit your stream on YouTube, sign in with your own Google "
    "Cloud client.")
OWN_CLIENT = {"installed": {"client_id": "own.apps.googleusercontent.com",
                            "client_secret": "test-secret",
                            "token_uri": "https://oauth2.googleapis.com/token",
                            "redirect_uris": ["http://localhost"]}}


class _Secrets:
    def __init__(self, data=None):
        self.data = dict(data or {})

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value):
        self.data[key] = value

    def delete(self, key):
        self.data.pop(key, None)


@pytest.fixture
async def win(qapp, tmp_path, monkeypatch, app_store):
    """A real (non-demo) App Store window whose services never run; a YouTube
    stand-in carries a real YouTubeAuth with no own client."""
    async def started(self):
        self._mark_services_started()

    monkeypatch.setattr(mw.MainWindow, "_start_services", started)
    w = MainWindow(Settings({}), demo=False,
                   qsettings=QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    for service in (w._youtube, w._twitch):
        if service is not None:
            await service.stop()
    if w._update_task is not None:
        w._update_task.cancel()
    w._twitch = None
    w._youtube = types.SimpleNamespace(auth=YouTubeAuth(None, _Secrets()))
    w._mark_services_started()
    w.opened_urls = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: w.opened_urls.append(url))
    w.sign_ins = []

    async def fake_run(path):
        w.sign_ins.append(path)

    monkeypatch.setattr(w, "_run_youtube_auth", fake_run)
    yield w
    w._youtube = None
    w.close()


def _boxes(w):
    return [b for b in w.findChildren(QMessageBox) if b.isVisible()]


def _buttons(box):
    return {b.text(): b for b in box.findChildren(QPushButton)}


async def test_connect_youtube_opens_box_AVF_29(win):
    """AVF-29: File → Connect YouTube Account… with no own client opens the box, no
    browser, and the box doesn't mention a later version."""
    assert win._connect_youtube() is False
    await asyncio.sleep(0)
    [box] = _boxes(win)
    assert box.text() == BOX_TEXT
    assert "later" not in box.text().lower()
    assert set(_buttons(box)) == {"Use Own Google Client…", "Close"}
    assert win.opened_urls == [] and win.sign_ins == []
    _buttons(box)["Close"].click()
    assert _boxes(win) == []


async def test_file_menu_connect_youtube_opens_box_AVF_29(win):
    """AVF-29 through the File menu action itself."""
    [action] = [a for a in win.menuBar().actions()[0].menu().actions()
                if a.text() == "Connect YouTube Account…"]
    action.trigger()
    assert [b.text() for b in _boxes(win)] == [BOX_TEXT]


async def test_box_own_client_signs_in_AVF_30(win, monkeypatch, tmp_path):
    """AVF-30: "Use Own Google Client…" picks a client_secrets.json and starts that
    client's sign-in, as Settings → Accounts' button does."""
    path = tmp_path / "client_secrets.json"
    path.write_text(json.dumps(OWN_CLIENT))
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        lambda *a, **k: (str(path), "JSON files (*.json)"))
    win._connect_youtube()
    [box] = _boxes(win)
    _buttons(box)["Use Own Google Client…"].click()
    await asyncio.sleep(0)
    assert win.sign_ins == [str(path)]
    assert _boxes(win) == []


async def test_saved_own_client_signs_in_AVF_31(win):
    """AVF-31: with an own client saved, Connect YouTube starts its sign-in, no box."""
    win._youtube.auth = YouTubeAuth(None, _Secrets({CLIENT_SECRETS_KEY: json.dumps(OWN_CLIENT)}))
    assert win._connect_youtube() is True
    await asyncio.sleep(0)
    assert win.sign_ins == [None]
    assert _boxes(win) == []


async def test_welcome_connect_youtube_box_AVF_74(win):
    """AVF-74 / MAS-65: the welcome panel's Connect YouTube opens the box, no browser."""
    buttons = {b.text(): b for b in win._tabs[0].welcome.findChildren(QPushButton)}
    buttons["Connect YouTube"].click()
    await asyncio.sleep(0)
    assert [b.text() for b in _boxes(win)] == [BOX_TEXT]
    assert win.opened_urls == [] and win.sign_ins == []


async def test_no_connect_google_status_AVF_75(app_store):
    """AVF-75: the App Store build starting with no account and no own key never says
    "Connect your Google account to see YouTube chat here." (with or without its key)."""
    hints = []
    conn = bridge.auth_state.connect(lambda p, ok, detail: hints.append(detail))
    svc = YouTubeService(Settings({}), _Secrets())
    svc.auth.configured = lambda: False
    try:
        await svc.start()
        assert "Connect your Google account to see YouTube chat here." not in hints
    finally:
        bridge.auth_state.disconnect(conn)
        await svc.stop()
