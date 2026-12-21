"""Daily update check and the status-bar notice (update-notice capability):
PRF-23..27, PRF-34, PRF-64."""

import asyncio

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QCheckBox

from chattersyn.config.settings import Settings
from chattersyn.services import updates
from chattersyn.ui.main_window import MainWindow
from chattersyn.ui.settings_dialog import SettingsDialog

NOW = 2_000_000_000.0
NEWER = "v99.0.0"


def _release(tag):
    return {"tag_name": tag, "draft": False, "prerelease": False,
            "html_url": f"https://github.com/smitht06/red-chattersyn/releases/tag/{tag}"}


@pytest.fixture(autouse=True)
def _no_installed_cask(monkeypatch, tmp_path):
    """The notice text never depends on this computer: on a Mac with ChatterSyn's
    Homebrew cask installed, the real check adds "brew upgrade". Look for the cask in
    an empty folder instead."""
    real = updates.install_method
    monkeypatch.setattr(updates, "install_method",
                        lambda **kwargs: real(**kwargs, caskroom=tmp_path / "Caskroom" / "chattersyn"))


@pytest.fixture
async def win(qapp, tmp_path):
    w = MainWindow(Settings({}), demo=True,
                   qsettings=QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    for feed in list(w._feeds):
        feed.stop()
    w._feeds.clear()
    yield w
    w.close()


class _Net:
    """Injected clock and fetch; counts requests."""

    def __init__(self, win, answers=None, now=NOW):
        self.now = now
        self.calls = 0
        self.answers = list(answers or [])
        win._update_clock = lambda: self.now
        win._update_fetch = self.fetch

    async def fetch(self):
        self.calls += 1
        answer = self.answers.pop(0) if self.answers else []
        if isinstance(answer, Exception):
            raise answer
        return answer


def _stop_after(delays, count):
    async def sleep(seconds):
        delays.append(seconds)
        if len(delays) >= count:
            raise asyncio.CancelledError
    return sleep


def _notice(win):
    return win._update_notice


async def test_demo_never_checks(win):
    """PRF-27."""
    assert win._update_task is None


async def test_first_start_checks_once_after_the_delay(win):
    """PRF-23."""
    net = _Net(win, [[]])
    delays = []
    win._update_sleep = _stop_after(delays, 2)
    with pytest.raises(asyncio.CancelledError):
        await win._update_loop()
    assert delays[0] == updates.START_DELAY
    assert net.calls == 1
    assert win._settings.get("updates.last_check") == NOW


async def test_restart_the_same_day_waits(win):
    """PRF-24: checked 2 h ago → no request until 24 h after that check."""
    win._settings.set("updates.last_check", NOW - 2 * 3600)
    net = _Net(win)
    delays = []
    win._update_sleep = _stop_after(delays, 2)
    with pytest.raises(asyncio.CancelledError):
        await win._update_loop()
    assert net.calls == 0
    assert delays[1] <= updates.WAKE_CHECK_SECONDS  # wakes often, still no request


async def test_check_after_sleep_AVF_105(win):
    """AVF-105: the Mac sleeps 30 h during a wait that began 20 h after the
    last check; the check runs within one wake interval of waking."""
    win._settings.set("updates.last_check", NOW - 20 * 3600)
    net = _Net(win, [[]])
    delays = []

    async def sleep(seconds):
        delays.append(seconds)
        if len(delays) == 2:
            net.now += 30 * 3600  # the wall clock jumps; monotonic time didn't
        if len(delays) >= 3:
            raise asyncio.CancelledError
    win._update_sleep = sleep
    with pytest.raises(asyncio.CancelledError):
        await win._update_loop()
    assert delays[1] <= updates.WAKE_CHECK_SECONDS == 900
    assert net.calls == 1


async def test_setting_off_sends_nothing(win):
    """PRF-25."""
    win._settings.set("updates.check", False)
    net = _Net(win, [[_release(NEWER)]])
    await win._check_for_update()
    assert net.calls == 0
    assert not _notice(win).isVisibleTo(win)


@pytest.mark.parametrize("answer", [RuntimeError("offline"), {"message": "rate limited"}, None])
async def test_failed_check_shows_nothing(win, answer):
    """PRF-26."""
    _Net(win, [answer])
    await win._check_for_update()
    assert not _notice(win).isVisibleTo(win)
    for tab in win._tabs:
        tab.message_model.flush()
        assert not [m for m in tab.message_model.all_messages() if m.is_system]


async def test_newer_release_shows_and_dismiss_remembers(win, tmp_path):
    """PRF-34: ✕ hides it for that version, across restarts; a newer one shows again."""
    _Net(win, [[_release(NEWER)]])
    await win._check_for_update()
    notice = _notice(win)
    assert notice.isVisibleTo(win)
    assert notice.text() == "ChatterSyn 99.0.0 is available"
    assert notice.url() == "https://github.com/smitht06/red-chattersyn/releases/tag/v99.0.0"
    notice.dismiss_button.click()
    assert not notice.isVisibleTo(win)
    assert win._settings.get("updates.dismissed") == "99.0.0"

    restarted = MainWindow(win._settings, demo=True,
                           qsettings=QSettings(str(tmp_path / "qt2.ini"), QSettings.Format.IniFormat))
    try:
        net = _Net(restarted, [[_release(NEWER)], [_release("v99.0.1"), _release(NEWER)]],
                   now=NOW + 25 * 3600)
        await restarted._check_for_update()
        assert not _notice(restarted).isVisibleTo(restarted)
        net.now += 25 * 3600
        await restarted._check_for_update()
        assert _notice(restarted).text() == "ChatterSyn 99.0.1 is available"
    finally:
        restarted.close()


async def test_turning_the_setting_off_hides_the_notice(win):
    """PRF-64."""
    _Net(win, [[_release(NEWER)]])
    await win._check_for_update()
    assert _notice(win).isVisibleTo(win)
    win._settings.set("updates.check", False)
    win._apply_settings()
    assert not _notice(win).isVisibleTo(win)


async def test_app_store_never_checks(qapp, tmp_path, monkeypatch, app_store):
    """MAS-63: a real (non-demo) start of the App Store build sends no update request."""
    from chattersyn.ui import main_window as mw

    async def started(self):
        self._mark_services_started()

    monkeypatch.setattr(mw.MainWindow, "_start_services", started)
    w = MainWindow(Settings({"updates": {"check": True, "last_check": 0.0}}), demo=False,
                   qsettings=QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    try:
        for service in (w._youtube, w._twitch):
            if service is not None:
                await service.stop()
        w._twitch = None
        w._youtube = None
        started_loop = w._update_task
        if started_loop is not None:
            started_loop.cancel()  # no update request from a test, even in RED
        assert started_loop is None
        net = _Net(w, [[_release(NEWER)]], now=NOW + 25 * 3600)
        await w._check_for_update()
        assert net.calls == 0
        assert not _notice(w).isVisibleTo(w)
    finally:
        w.close()


def test_app_store_hides_the_switch(qapp, tmp_path, app_store):
    """MAS-64."""
    dialog = SettingsDialog(Settings({}), tmp_path)
    try:
        boxes = [b for b in dialog.findChildren(QCheckBox) if b.text() == "Check for new versions"]
        assert boxes == []
    finally:
        dialog.deleteLater()


@pytest.mark.parametrize("stored", [True, False])
def test_app_store_save_keeps_updates_check(qapp, tmp_path, app_store, stored):
    """MAS-64: with the switch hidden, OK leaves the stored value as it was."""
    settings = Settings({"updates": {"check": stored}})
    dialog = SettingsDialog(settings, tmp_path)
    dialog.accept()
    assert settings.get("updates.check") is stored
    dialog.deleteLater()


def test_general_page_has_the_switch(qapp, tmp_path):
    settings = Settings({})
    dialog = SettingsDialog(settings, tmp_path)
    box = next(b for b in dialog.findChildren(QCheckBox) if b.text() == "Check for new versions")
    assert box.isChecked()
    box.setChecked(False)
    dialog.accept()
    assert settings.get("updates.check") is False
    dialog.deleteLater()


def test_due():
    assert updates.due(0.0, NOW)
    assert not updates.due(NOW - 3600, NOW)
    assert updates.due(NOW - updates.CHECK_INTERVAL, NOW)
    assert updates.due(NOW + 3600, NOW)  # a clock set back: check rather than wait forever
