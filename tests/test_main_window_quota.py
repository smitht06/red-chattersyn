"""YQB-28/48/49/57/58, GSI-10..16: MainWindow renders the YouTube quota wait."""

import datetime as dt
import os
import time
import types

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QDialog

from chattersyn.config.settings import Settings
from chattersyn.models.message import TextRun
from chattersyn.services.youtube.quota import Pool
from chattersyn.services.youtube.service import QuotaPoolState, WatchState, YoutubeState
from chattersyn.ui.bridge_router import format_resume as _format_resume
from chattersyn.ui.chat_view import ChatView
from chattersyn.ui.main_window import MainWindow
from chattersyn.ui.quota_texts import SETTINGS_ACCOUNTS_LINK, quota_row
from chattersyn.ui.settings_dialog import SettingsDialog

RESUME = dt.datetime(2026, 11, 10, 8, 5, tzinfo=dt.UTC)
RESUME_LOCAL = "09:05"  # TZ is pinned to Europe/Berlin (CET, UTC+1) below
SHARED_ROW = (
    "ChatterSyn's daily YouTube quota, shared by everyone who uses its built-in Google "
    f"sign-in, is used up until {RESUME_LOCAL}. Your own YouTube API key (for public "
    "chats) or your own Google client (for everything) avoids it: Settings → Accounts")
SETTINGS_LINK = "chattersyn:settings-accounts"


# time.tzset is POSIX-only (absent on Windows): the tests that check a local
# resume time pin TZ with it and are skipped where it is missing.
needs_tzset = pytest.mark.skipif(
    not hasattr(time, "tzset"), reason="time.tzset is POSIX-only (needed to pin TZ)")


@pytest.fixture
def berlin_time():
    old = os.environ.get("TZ")
    os.environ["TZ"] = "Europe/Berlin"
    time.tzset()
    yield
    if old is None:
        del os.environ["TZ"]
    else:
        os.environ["TZ"] = old
    time.tzset()


def in_berlin(test):
    """Run `test` with local time pinned to Europe/Berlin (skipped without tzset)."""
    return needs_tzset(pytest.mark.usefixtures("berlin_time")(test))


@pytest.fixture
def qsettings(tmp_path):
    return QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat)


@pytest.fixture
async def win(qapp, qsettings):
    w = MainWindow(Settings({"tabs": [{"twitch_channel": "chan"}]}), demo=True,
                   qsettings=qsettings)
    for feed in list(w._feeds):
        feed.stop()
    w._feeds.clear()
    yield w
    w.close()


class _FakeSend:
    def __init__(self):
        self.calls = []

    def discard_request(self, key):
        pass

    def send(self, tab_key, text, targets, reply_parent_id=None, reply_parent_login=None):
        self.calls.append((text, targets.twitch_enabled, targets.youtube_enabled))
        return {}


def _yt_tab(win, channel="", target="@handle"):
    tab = win.add_tab(channel, target)
    tab.youtube_target = target  # demo mode skips the watch that normally sets it
    tab.youtube_live_chat_id = "lc1"
    return tab


def _system_texts(tab):
    tab._flush()
    return [m.plain for m in tab.view.message_model.all_messages() if m.is_system]


def _quota_rows(tab):
    """The chat's quota rows as (text, links)."""
    tab._flush()
    return [(m.plain, [r.link for r in m.runs if isinstance(r, TextRun) and r.link])
            for m in tab.view.message_model.all_messages()
            if m.is_system and "quota" in m.plain]


def _wait(tab, pool, *, shared_limit):
    return YoutubeState(
        watch_key=tab.tab_key, state=WatchState.QUOTA_EXHAUSTED, resume_at=RESUME,
        quota_pool=pool, shared_limit=shared_limit)


def _live(tab):
    return YoutubeState(
        watch_key=tab.tab_key, state=WatchState.LIVE, video_id="v1",
        live_chat_id="lc1", title="Stream", channel_title="Chan", channel_id="UC1",
        viewers=7)


@in_berlin
def test_format_resume_is_local_time():
    assert _format_resume(RESUME) == RESUME_LOCAL


@in_berlin
async def test_quota_exhausted_status_shows_resume_time(win):
    """YQB-28: a shared-pool wait under the built-in client says "Shared"."""
    tab = win._tabs[0]
    win._on_youtube_state(_wait(tab, Pool.SHARED, shared_limit=True))
    assert tab.header._status_label.text() == \
        f"Shared YouTube quota used up · resumes at {RESUME_LOCAL}"


async def test_key_pool_wait_does_not_block_sending(win):  # YQB-27 / ruling
    tab = win._tabs[0]
    win._on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.QUOTA_EXHAUSTED, resume_at=RESUME))
    assert tab.header.youtube_enabled()
    assert tab.header._youtube_chip.isEnabled()


@in_berlin
async def test_shared_pool_blocks_toggle_with_resume_tooltip(win):
    """YQB-28: the shared pool's run-out under the built-in client blocks every tab's
    YouTube send toggle, with a "Shared" tooltip."""
    tab = win._tabs[0]
    other = _yt_tab(win, "other")
    win._on_bridge_event(QuotaPoolState(Pool.SHARED, RESUME, shared_limit=True))
    for t in (tab, other):
        assert not t.header.youtube_enabled()
        assert not t.header._youtube_chip.isEnabled()
        assert t.header._youtube_chip.toolTip() == \
            f"Shared YouTube quota used up — resumes at {RESUME_LOCAL}"
    assert win._shared_pool_resume_at == RESUME


async def test_key_pool_state_leaves_toggle_alone(win):
    tab = win._tabs[0]
    win._on_bridge_event(QuotaPoolState(Pool.KEY, RESUME))
    assert tab.header.youtube_enabled()
    assert tab.header._youtube_chip.isEnabled()
    assert win._shared_pool_resume_at is None


async def test_live_event_keeps_toggle_blocked_while_shared_out(win):  # YQB-57
    tab = win._tabs[0]
    win._on_bridge_event(QuotaPoolState(Pool.SHARED, RESUME))
    win._on_youtube_state(_live(tab))
    assert tab.header._status_label.text().startswith("Chan · 7 viewers")
    assert not tab.header.youtube_enabled()
    assert not tab.header._youtube_chip.isEnabled()
    assert "quota used up" in tab.header._youtube_chip.toolTip()


async def test_live_event_unblocks_when_pool_is_fine(win):
    tab = win._tabs[0]
    tab.header.set_youtube_send_enabled(False, "x")
    win._on_youtube_state(_live(tab))
    assert tab.header.youtube_enabled()


async def test_dual_send_while_waiting_goes_to_twitch_only(win):  # YQB-48
    tab = win._tabs[0]
    tab.youtube_live_chat_id = "lc1"
    win._send = _FakeSend()
    win._on_bridge_event(QuotaPoolState(Pool.SHARED, RESUME))
    win._send_text(tab, "hello")
    assert win._send.calls == [("hello", True, False)]


@in_berlin
async def test_youtube_only_send_while_waiting_is_refused(win):
    """YQB-49: a YouTube-only send during the built-in client's shared run-out is
    refused with the "Shared" text."""
    tab = _yt_tab(win)
    win._send = _FakeSend()
    tab.header._twitch_chip.setChecked(False)
    win._on_bridge_event(QuotaPoolState(Pool.SHARED, RESUME, shared_limit=True))
    win._send_text(tab, "hello")
    assert win._send.calls == []
    texts = _system_texts(tab)
    assert f"Shared YouTube quota used up — resumes at {RESUME_LOCAL}" in texts
    assert not any("nothing to send" in t for t in texts)


async def test_nothing_enabled_without_youtube_target_keeps_old_text(win):
    tab = win._tabs[0]  # Twitch-only tab
    win._send = _FakeSend()
    tab.header._twitch_chip.setChecked(False)
    win._on_bridge_event(QuotaPoolState(Pool.SHARED, RESUME))
    win._send_text(tab, "hello")
    assert win._send.calls == []
    assert any("nothing to send" in t for t in _system_texts(tab))


async def test_toggle_restored_when_shared_pool_resumes(win):  # YQB-58
    tab = win._tabs[0]
    assert tab.header.youtube_enabled()
    win._on_bridge_event(QuotaPoolState(Pool.SHARED, RESUME))
    win._on_bridge_event(QuotaPoolState(Pool.SHARED, None))
    assert tab.header.youtube_enabled()
    assert tab.header._youtube_chip.isEnabled()
    assert tab.header._youtube_chip.toolTip() == "Send to YouTube (toggle)"
    assert win._shared_pool_resume_at is None


async def test_toggle_off_before_stays_off_after_resume(win):  # YQB-58 (A24)
    tab = win._tabs[0]
    tab.header._youtube_chip.setChecked(False)
    win._on_bridge_event(QuotaPoolState(Pool.SHARED, RESUME))
    win._on_bridge_event(QuotaPoolState(Pool.SHARED, None))
    assert tab.header._youtube_chip.isEnabled()
    assert not tab.header.youtube_enabled()


async def test_tab_opened_while_shared_out_starts_blocked(win):
    win._on_bridge_event(QuotaPoolState(Pool.SHARED, RESUME))
    tab = win.add_tab("late", None)
    assert not tab.header._youtube_chip.isEnabled()
    assert not tab.header.youtube_enabled()


@in_berlin
async def test_gsi10_own_client_texts(win):
    """GSI-10: the shared pool runs out while the sign-in uses the user's own Google
    client: the status, tooltip, refusal and quota row don't say "Shared", and no
    shared-limit row appears."""
    tab = _yt_tab(win)
    win._send = _FakeSend()
    win._on_bridge_event(QuotaPoolState(Pool.SHARED, RESUME))
    win._on_youtube_state(_wait(tab, Pool.SHARED, shared_limit=False))
    assert tab.header._status_label.text() == \
        f"YouTube quota used up · resumes at {RESUME_LOCAL}"
    assert tab.header._youtube_chip.toolTip() == \
        f"YouTube quota used up — resumes at {RESUME_LOCAL}"
    assert _quota_rows(tab) == [(f"YouTube quota used up · resumes at {RESUME_LOCAL}", [])]
    tab.header._twitch_chip.setChecked(False)
    win._send_text(tab, "hello")
    assert win._send.calls == []
    assert _system_texts(tab)[-1] == f"YouTube quota used up — resumes at {RESUME_LOCAL}"


@in_berlin
async def test_gsi11_shared_limit_row(win):
    """GSI-11: the shared pool runs out under the built-in client and a tab reads its
    chat with the sign-in: its chat shows the shared-limit row, with the resume time its
    status shows and a "Settings → Accounts" link."""
    tab = _yt_tab(win)
    win._on_bridge_event(QuotaPoolState(Pool.SHARED, RESUME, shared_limit=True))
    win._on_youtube_state(_wait(tab, Pool.SHARED, shared_limit=True))
    assert _quota_rows(tab) == [(SHARED_ROW, [SETTINGS_LINK])]
    row = [m for m in tab.view.message_model.all_messages() if m.plain == SHARED_ROW][0]
    assert row.runs[-1] == TextRun("Settings → Accounts", link=SETTINGS_LINK)
    assert tab.header._status_label.text() == \
        f"Shared YouTube quota used up · resumes at {RESUME_LOCAL}"


@in_berlin
async def test_gsi13_one_row_per_run_out(win):
    """GSI-13: a tab that already shows the shared-limit row gets no second one when it
    or another tab reports the run-out again; the next run-out gets its own row."""
    one, two = _yt_tab(win, "one"), _yt_tab(win, "two")
    win._on_bridge_event(QuotaPoolState(Pool.SHARED, RESUME, shared_limit=True))
    for tab in (one, two, one, two):
        win._on_youtube_state(_wait(tab, Pool.SHARED, shared_limit=True))
    assert [len(_quota_rows(t)) for t in (one, two)] == [1, 1]
    win._on_bridge_event(QuotaPoolState(Pool.SHARED, None))
    win._on_bridge_event(QuotaPoolState(Pool.SHARED, RESUME, shared_limit=True))
    win._on_youtube_state(_wait(one, Pool.SHARED, shared_limit=True))
    assert [len(_quota_rows(t)) for t in (one, two)] == [2, 2]


@in_berlin
async def test_gsi14_tab_opened_during_the_wait(win):
    """GSI-14: a YouTube tab opened while a shared-pool run-out under the built-in
    client waits shows the shared-limit row once; a Twitch-only tab shows none."""
    win._on_bridge_event(QuotaPoolState(Pool.SHARED, RESUME, shared_limit=True))
    late = win.add_tab("late", "@late")
    twitch_only = win.add_tab("x", None)
    win._on_youtube_state(_wait(late, Pool.SHARED, shared_limit=True))
    assert _quota_rows(late) == [(SHARED_ROW, [SETTINGS_LINK])]
    assert _quota_rows(twitch_only) == []


@in_berlin
async def test_gsi15_key_reading_tab_gets_the_row(win):
    """GSI-15: the shared pool runs out under the built-in client while a tab reads its
    chat with the user's API key: it shows the shared-limit row once, keeps its normal
    status, and its YouTube send toggle's tooltip says "Shared"."""
    tab = _yt_tab(win)
    win._on_youtube_state(_live(tab))
    win._on_bridge_event(QuotaPoolState(Pool.SHARED, RESUME, shared_limit=True))
    win._on_youtube_state(_live(tab))
    assert _quota_rows(tab) == [(SHARED_ROW, [SETTINGS_LINK])]
    assert tab.header._status_label.text().startswith("Chan · 7 viewers")
    assert tab.header._youtube_chip.toolTip() == \
        f"Shared YouTube quota used up — resumes at {RESUME_LOCAL}"


@in_berlin
async def test_gsi16_key_pool_row(win):
    """GSI-16: the user's API key uses up its daily quota: the chat of a tab whose reads
    wait shows the plain quota row, and no shared-limit row appears."""
    tab = _yt_tab(win)
    win._on_bridge_event(QuotaPoolState(Pool.KEY, RESUME))
    win._on_youtube_state(_wait(tab, Pool.KEY, shared_limit=False))
    assert _quota_rows(tab) == [(f"YouTube quota used up · resumes at {RESUME_LOCAL}", [])]


async def test_gsi12_link_opens_settings_on_accounts(win, monkeypatch):
    """GSI-12: a click on "Settings → Accounts" in the shared-limit row opens Settings
    on its Accounts page; Settings opened from the menu starts on General."""
    shown = []

    def fake_exec(dialog):
        shown.append(dialog._nav.item(dialog._stack.currentIndex()).text())
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(SettingsDialog, "exec", fake_exec)
    tab = _yt_tab(win)
    win._on_internal_link(tab, SETTINGS_ACCOUNTS_LINK)
    win._open_settings()
    assert shown == ["Accounts", "General"]


def test_gsi12_shared_limit_link_is_drawn(qapp):
    """GSI-12: the chat view draws the shared-limit row's "Settings → Accounts" as a
    link (a model-only test once missed an undrawn link), and nothing else in it."""
    view = ChatView(Settings({}))
    msg = quota_row("lc1", "09:05", shared_limit=True, watch_key="k1")
    doc = view._delegate._layout_for(msg, 600, 1.0).doc
    anchors = []
    block = doc.begin()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            fragment = it.fragment()
            if fragment.charFormat().isAnchor():
                anchors.append((fragment.text(), fragment.charFormat().anchorHref()))
            it += 1
        block = block.next()
    assert anchors == [("Settings → Accounts", SETTINGS_ACCOUNTS_LINK)]
    assert doc.toPlainText() == msg.plain
    view.deleteLater()


APP_STORE_ROW = (
    "The App Store version's daily YouTube quota, shared by everyone who uses it, is "
    f"used up until {RESUME_LOCAL}. Your own YouTube API key avoids it: Settings → Accounts")


@in_berlin
async def test_app_store_pool_row_AVF_59(win, monkeypatch):
    """AVF-59: the App Store pool runs out while two tabs read public chats: both say
    "Shared YouTube quota used up · resumes at HH:MM" and get the row once each, with a
    working "Settings → Accounts" link; sends are not blocked by it."""
    one, two = _yt_tab(win, "one"), _yt_tab(win, "two")
    win._on_bridge_event(QuotaPoolState(Pool.APP_STORE, RESUME))
    for tab in (one, two, one, two):
        win._on_youtube_state(_wait(tab, Pool.APP_STORE, shared_limit=False))
    for tab in (one, two):
        assert tab.header._status_label.text() == \
            f"Shared YouTube quota used up · resumes at {RESUME_LOCAL}"
        assert _quota_rows(tab) == [(APP_STORE_ROW, [SETTINGS_LINK])]
    shown = []

    def fake_exec(dialog):
        shown.append(dialog._nav.item(dialog._stack.currentIndex()).text())
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(SettingsDialog, "exec", fake_exec)
    win._on_internal_link(one, SETTINGS_ACCOUNTS_LINK)
    assert shown == ["Accounts"]


async def test_builtin_key_rejected_tab_text_AVF_61(win):
    """AVF-61: a tab paused by a rejected built-in key says so."""
    from chattersyn.services.youtube.service import BUILTIN_KEY_PAUSED

    tab = _yt_tab(win)
    win._on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.AUTH_REQUIRED, detail=BUILTIN_KEY_PAUSED))
    assert tab.header._status_label.text() == \
        "YouTube reading paused · add your own API key in Settings → Accounts"


@in_berlin
async def test_quota_row_logged_AVF_64(win):
    """AVF-64: the shared-limit row in a tab while chat logging is on lands in that
    channel's chat log (its rows never pass the message bridge)."""
    logged = []
    win._logger = types.SimpleNamespace(log_row=logged.append)
    tab = _yt_tab(win)
    tab.youtube_video_id = "vid1"
    win._on_bridge_event(QuotaPoolState(Pool.SHARED, RESUME, shared_limit=True))
    win._on_youtube_state(_wait(tab, Pool.SHARED, shared_limit=True))
    assert [m.plain for m in logged] == [SHARED_ROW]
    assert logged[0].extra.get("video_id") == "vid1"


@in_berlin
async def test_tooltip_after_signing_in_again_AVF_63(win):
    """AVF-63: the shared pool ran out under the built-in client; the user disconnects
    and signs in again with it: the send toggle's tooltip is the wait's, not "signed
    out"."""
    tab = _yt_tab(win)
    win._on_bridge_event(QuotaPoolState(Pool.SHARED, RESUME, shared_limit=True))
    win._on_auth_state("youtube", False, "signed out")
    assert tab.header._youtube_chip.toolTip() == "signed out"
    win._on_auth_state("youtube", True, "connected")
    assert tab.header._youtube_chip.toolTip() == \
        f"Shared YouTube quota used up — resumes at {RESUME_LOCAL}"
    assert not tab.header._youtube_chip.isEnabled()
