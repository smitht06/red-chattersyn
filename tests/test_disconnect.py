"""Disconnect revokes access (accounts capability): PRF-10, PRF-11, PRF-12."""

import asyncio
import json
import types

import httpx
import pytest
import respx
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QLabel

from chattersyn.config.settings import Settings
from chattersyn.services.youtube.auth import TOKEN_KEY, YouTubeAuth
from chattersyn.ui.main_window import MainWindow
from chattersyn.ui.settings_dialog import SettingsDialog

REVOKE = "https://oauth2.googleapis.com/revoke"
NOTE = "Disconnecting also signs ChatterSyn out of YouTube on your other computers."


class _Store:
    def __init__(self, data=None):
        self.data = dict(data or {})

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value):
        self.data[key] = value

    def delete(self, key):
        self.data.pop(key, None)


def _blob():
    return json.dumps({"token": "acc-old", "refresh_token": "ref-old",
                       "token_uri": "https://oauth2.googleapis.com/token",
                       "client_id": "cid", "client_secret": "s",
                       "expiry": "2020-01-01T00:00:00Z"})


@pytest.fixture
async def win(qapp, tmp_path):
    w = MainWindow(Settings({"tabs": [{"twitch_channel": "alice"}]}), demo=True,
                   qsettings=QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    for feed in list(w._feeds):
        feed.stop()
    w._feeds.clear()
    yield w
    w.close()


async def _disconnect_youtube(win, store):
    win._youtube = types.SimpleNamespace(auth=YouTubeAuth(None, store))
    win._disconnect_youtube_account()
    for _ in range(10):
        await asyncio.sleep(0)


@respx.mock
async def test_youtube_disconnect_revokes(win):
    """PRF-10: Google's revoke for the stored token; the stored sign-in is gone."""
    route = respx.post(REVOKE).mock(return_value=httpx.Response(200))
    store = _Store({TOKEN_KEY: _blob()})
    await _disconnect_youtube(win, store)
    assert route.called
    assert "token=ref-old" in route.calls.last.request.content.decode()
    assert TOKEN_KEY not in store.data


@respx.mock
async def test_youtube_disconnect_offline_still_deletes(win):
    """PRF-11 (YouTube)."""
    respx.post(REVOKE).mock(side_effect=httpx.ConnectError("network down"))
    store = _Store({TOKEN_KEY: _blob()})
    await _disconnect_youtube(win, store)
    assert TOKEN_KEY not in store.data


@respx.mock
async def test_revoke_reports_failure_without_raising():
    respx.post(REVOKE).mock(side_effect=httpx.ConnectError("network down"))
    assert await YouTubeAuth(None, _Store()).revoke("ref-old") is False


def test_youtube_disconnect_note(qapp, tmp_path):
    """PRF-12."""
    dialog = SettingsDialog(Settings({}), tmp_path)
    assert NOTE in [label.text() for label in dialog.findChildren(QLabel)]
    dialog.deleteLater()


def test_settings_status_reads_not_connected_at_once(qapp, tmp_path):
    """PRF-9/PRF-11: the status doesn't wait for the revoke."""
    dialog = SettingsDialog(Settings({}), tmp_path, disconnect_twitch=lambda: None,
                            disconnect_youtube=lambda: None)
    dialog.set_twitch_status("Connected as me")
    dialog._on_disconnect_twitch()
    dialog._on_disconnect_youtube()
    assert dialog._twitch_status_label.text() == "Not connected"
    assert dialog._youtube_status_label.text() == "Not connected"
    dialog.deleteLater()
