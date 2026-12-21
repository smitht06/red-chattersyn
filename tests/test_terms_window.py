"""The terms agreement window in the App Store build (AVF-34..38, AVF-111)."""

import asyncio

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from chattersyn import app as app_module
from chattersyn.config.settings import Settings
from chattersyn.ui import terms_window
from chattersyn.ui.terms_window import TermsWindow, ask, needs_agreement

TEXT = (
    "ChatterSyn shows live Twitch and YouTube chats. There's no tolerance for "
    "objectionable content or abusive users: Twitch's Community Guidelines and YouTube's "
    "Community Guidelines apply to everything you send and read here. You can ignore, "
    "block and report people from their user card, and hide words in Settings → Safety.")


def _shown_terms():
    return [w for w in QApplication.topLevelWidgets()
            if isinstance(w, TermsWindow) and w.isVisible()]


def _press(window, text):
    [button] = [b for b in window.findChildren(QPushButton) if b.text() == text]
    button.click()


def test_window_text_AVF_111(qapp):
    """AVF-111: title, text, both guideline links, Agree and Quit."""
    window = TermsWindow()
    try:
        assert window.windowTitle() == "Before you start"
        [label] = [lb for lb in window.findChildren(QLabel) if "Community" in lb.text()]
        assert label.openExternalLinks()
        doc = label.text()
        assert "There's no tolerance for objectionable content or abusive users" in doc
        assert 'href="https://safety.twitch.tv/s/article/Community-Guidelines"' in doc
        assert ('href="https://www.youtube.com/howyoutubeworks/policies/'
                'community-guidelines/"') in doc
        from PySide6.QtGui import QTextDocument
        plain = QTextDocument()
        plain.setHtml(doc)
        assert plain.toPlainText() == TEXT
        assert sorted(b.text() for b in window.findChildren(QPushButton)) == ["Agree", "Quit"]
    finally:
        window.deleteLater()


def test_needs_agreement(app_store):
    """AVF-35/37: an App Store user who hasn't agreed (accounts or not) is asked; once
    agreed, never again."""
    assert needs_agreement(Settings({}))
    assert needs_agreement(Settings({"tabs": [{"twitch_channel": "chan"}]}))
    assert not needs_agreement(Settings({"terms": {"agreed": True}}))


def test_other_builds_never_AVF_38():
    """AVF-38: the other builds never show it."""
    assert not needs_agreement(Settings({}))


async def test_agree_is_remembered_AVF_37(qapp, app_store, tmp_path):
    settings = Settings({}, path=tmp_path / "settings.json")
    task = asyncio.ensure_future(ask(settings))
    await asyncio.sleep(0)
    [window] = _shown_terms()
    _press(window, "Agree")
    assert await task is True
    assert Settings.load(tmp_path).get("terms.agreed") is True
    assert not needs_agreement(Settings.load(tmp_path))


async def test_close_is_quit(qapp, app_store, tmp_path):
    settings = Settings({}, path=tmp_path / "settings.json")
    task = asyncio.ensure_future(ask(settings))
    await asyncio.sleep(0)
    [window] = _shown_terms()
    window.close()
    assert await task is False
    assert needs_agreement(settings)


class _Built(Exception):
    pass


@pytest.fixture
def main_parts(monkeypatch, tmp_path):
    """_main without the disk cache or a real MainWindow: a fake window records when
    it is built (and whether the terms window was still showing then)."""
    built = []

    class FakeWindow:
        def __init__(self, settings, demo=False):
            built.append(bool(_shown_terms()))

        def show(self):
            pass

    async def fake_quit(window):
        return None

    monkeypatch.setattr(app_module, "MainWindow", FakeWindow)
    monkeypatch.setattr(app_module, "_quit", fake_quit)
    monkeypatch.setattr(app_module, "cache_dir", lambda: tmp_path / "cache")
    monkeypatch.setattr(app_module, "_prune_disk_cache", lambda disk: None)
    yield built


async def test_first_start_shows_before_main_window_AVF_34(qapp, app_store, main_parts,
                                                          tmp_path):
    """AVF-34/35: the agreement window shows first; Agree opens the main window."""
    settings = Settings({"tabs": [{"twitch_channel": "chan"}]}, path=tmp_path / "s.json")
    task = asyncio.ensure_future(app_module._main(qapp, settings, demo=True))
    await asyncio.sleep(0)
    [window] = _shown_terms()
    assert main_parts == []
    _press(window, "Agree")
    for _ in range(5):
        await asyncio.sleep(0)
    assert main_parts == [False]
    qapp.lastWindowClosed.emit()
    assert await task is None
    qapp.setQuitOnLastWindowClosed(True)


async def test_quit_exits_without_window_AVF_36(qapp, app_store, main_parts, tmp_path):
    """AVF-36: Quit ends without a main window, and the window shows again next time."""
    settings = Settings({}, path=tmp_path / "s.json")
    task = asyncio.ensure_future(app_module._main(qapp, settings, demo=True))
    await asyncio.sleep(0)
    [window] = _shown_terms()
    assert not qapp.quitOnLastWindowClosed()  # closing it must not stop the loop
    _press(window, "Quit")
    assert await task is None
    assert main_parts == []
    assert needs_agreement(Settings.load(tmp_path))
    qapp.setQuitOnLastWindowClosed(True)


async def test_other_builds_open_the_window_at_once(qapp, main_parts, tmp_path):
    """AVF-38 through _main: no agreement window, the main window opens."""
    task = asyncio.ensure_future(app_module._main(qapp, Settings({}), demo=True))
    for _ in range(3):
        await asyncio.sleep(0)
    assert main_parts == [False]
    qapp.lastWindowClosed.emit()
    assert await task is None
    qapp.setQuitOnLastWindowClosed(True)


def test_module_exports():
    assert terms_window.TITLE == "Before you start"
