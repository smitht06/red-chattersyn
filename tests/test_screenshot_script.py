"""scripts/screenshot.py's store scenes (app-store capability): AVF-50, the App Store
screenshots show no YouTube sign-in and no File/View/Help bar inside the window."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
import screenshot
from PySide6.QtCore import QSettings

from chattersyn import edition
from chattersyn.config.settings import Settings
from chattersyn.services.youtube.service import NO_ACCOUNT_HINT
from chattersyn.ui.main_window import MainWindow


@pytest.mark.parametrize("scene", screenshot.SCENES)
async def test_store_scene_hides_menu_bar_AVF_50(qapp, monkeypatch, scene):
    monkeypatch.setattr(edition, "APP_STORE", False)
    monkeypatch.setattr(edition, "APP_STORE_YOUTUBE_KEY", "")
    screenshot.prepare_app_store()
    assert edition.is_app_store() and edition.app_store_youtube_key()
    scratch = QSettings(str(Path(tempfile.mkdtemp()) / "s.ini"), QSettings.Format.IniFormat)
    window = MainWindow(Settings(), demo=True, qsettings=scratch)
    try:
        for feed in list(window._feeds):
            feed.stop()
        screenshot.setup_scene(window, scene, app_store=True)
        assert not window.menuBar().isVisible()
        for tab in window._tabs:
            texts = [m.plain for m in tab.view.message_model.all_messages()]
            assert NO_ACCOUNT_HINT not in texts
            assert "Connect your Google account" not in tab.header._status_label.text()
    finally:
        window.close()


def test_docstring_loop_passes_app_store():
    assert "--app-store" in screenshot.__doc__
