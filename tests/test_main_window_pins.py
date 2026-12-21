"""pinned-messages 2.2: real Twitch pins, local pins, and the 30-second check
(PIN-1, 2, 3, 6, 7, 8, 10, 12, 16, 17), through a demo MainWindow with a fake
Twitch."""

import asyncio
import types

import pytest
from PySide6.QtCore import QSettings

from chattersyn.config.settings import Settings
from chattersyn.models.message import Author, Message, Platform
from chattersyn.services.commands import CommandController
from chattersyn.services.twitch import auth
from chattersyn.services.twitch.helix import HelixError
from chattersyn.ui import pin_controller
from chattersyn.ui.main_window import MainWindow


class FakeHelix:
    def __init__(self):
        self.current = None          # the entry get_chat_pin returns
        self.fail_get = False
        self.fail_pin = None         # HTTP status to refuse a pin with
        self.calls = []

    async def user_by_login(self, login):
        self.calls.append(("user", login))
        return {"id": f"id-{login}"}

    async def get_chat_pin(self, broadcaster_id, moderator_id):
        self.calls.append(("get", broadcaster_id))
        if self.fail_get:
            raise HelixError("boom", status=500)
        return self.current

    async def pin_chat_message(self, broadcaster_id, moderator_id, message_id, duration):
        self.calls.append(("pin", broadcaster_id, message_id, duration))
        if self.fail_pin:
            raise HelixError("no", status=self.fail_pin)

    async def unpin_chat_message(self, broadcaster_id, moderator_id, message_id):
        self.calls.append(("unpin", broadcaster_id, message_id))
        if self.current and self.current.get("message_id") == message_id:
            self.current = None  # as Twitch: the pin is gone

    def count(self, kind):
        return sum(1 for call in self.calls if call[0] == kind)


def _entry(message_id="m9", text="pinned elsewhere", by="OtherMod", ends_at=None):
    return {"message_id": message_id, "sender_user_login": "ann", "sender_user_name": "Ann",
            "pinned_by_user_name": by, "message": {"text": text, "fragments": [
                {"type": "text", "text": text}]}, "ends_at": ends_at}


@pytest.fixture
async def win(qapp, tmp_path):
    w = MainWindow(Settings({"tabs": [{"twitch_channel": "chan"}, {"twitch_channel": "other"}]}),
                   demo=True,
                   qsettings=QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    for feed in list(w._feeds):
        feed.stop()
    w._feeds.clear()
    helix = FakeHelix()
    w._twitch = types.SimpleNamespace(
        helix=helix,
        tokens=types.SimpleNamespace(user_id="u1", login="me",
                                     scopes=[auth.CHAT_MESSAGES_SCOPE]),
        self_author=lambda: Author("Me", login="me"))
    w._moderation.has_twitch_rights = lambda channel: channel == "chan"
    w.fake_helix = helix
    yield w
    w.close()


def _tab(win, channel):
    return next(tab for tab in win._tabs if tab.twitch_channel == channel)


def _msg(channel="chan", platform=Platform.TWITCH, msg_id="m1", text="hi"):
    return Message(id=msg_id, platform=platform, channel_id=channel, ts=Message.text(
        platform, channel, Author("Bob", login="bob"), text).ts,
        author=Author("Bob", login="bob", color="#1e90ff"), runs=[], plain=text)


def _notes(tab):
    tab._flush()
    return [m.plain for m in tab.view.message_model.all_messages() if m.is_system]


def _twitch_row(tab):
    rows = [row for row in tab.pin_banner.rows() if row.kind == "twitch"]
    return rows[0] if rows else None


async def test_one_click_real_pin(win):
    """PIN-1: PUT without a duration; the banner shows it before any check."""
    tab = _tab(win, "chan")
    msg = _msg()
    await pin_controller.pin(win, tab, msg, None)
    assert ("pin", "id-chan", "m1", None) in win.fake_helix.calls
    assert win.fake_helix.count("get") == 0
    row = _twitch_row(tab)
    assert row is not None and row.name_text() == "Bob"
    assert row.meta_text() == "pinned by Me · until the stream ends"


async def test_timed_pin_counts_down(win):
    tab = _tab(win, "chan")
    await pin_controller.pin(win, tab, _msg(), 300)
    assert ("pin", "id-chan", "m1", 300) in win.fake_helix.calls
    assert _twitch_row(tab).meta_text() == "pinned by Me · 5:00 left"


async def test_youtube_row_pins_locally(win):
    """PIN-2."""
    tab = _tab(win, "chan")
    msg = _msg(platform=Platform.YOUTUBE, msg_id="y1")
    assert pin_controller.pin_mode(win, tab, msg) == "local"
    await pin_controller.pin(win, tab, msg, None)
    assert win.fake_helix.calls == []
    assert [row.kind for row in tab.pin_banner.rows()] == ["local"]


async def test_channel_you_dont_moderate_pins_locally(win):
    """PIN-3."""
    tab = _tab(win, "other")
    msg = _msg(channel="other")
    assert pin_controller.pin_mode(win, tab, msg) == "local"
    await pin_controller.pin(win, tab, msg, None)
    assert win.fake_helix.calls == []
    assert [row.kind for row in tab.pin_banner.rows()] == ["local"]


async def test_missing_scope_pins_locally(win):
    win._twitch.tokens.scopes = []
    assert pin_controller.pin_mode(win, _tab(win, "chan"), _msg()) == "local"


async def test_check_finds_a_pin_made_elsewhere_and_its_end(win):
    """PIN-6, PIN-7."""
    tab = _tab(win, "chan")
    win.fake_helix.current = _entry()
    await pin_controller.check_all(win)
    row = _twitch_row(tab)
    assert row is not None and row.name_text() == "Ann"
    assert row.meta_text() == "pinned by OtherMod · until the stream ends"
    win.fake_helix.current = None
    await pin_controller.check_all(win)
    assert _twitch_row(tab) is None


async def test_channel_you_dont_moderate_is_never_asked(win):
    """PIN-8."""
    win.fake_helix.current = _entry()
    await pin_controller.check_all(win)
    assert ("get", "id-other") not in win.fake_helix.calls
    assert ("user", "other") not in win.fake_helix.calls
    assert _twitch_row(_tab(win, "other")) is None


async def test_unpin_from_the_banner(win):
    """PIN-10: × sends DELETE and the row goes once Twitch accepts."""
    tab = _tab(win, "chan")
    win.fake_helix.current = _entry()
    await pin_controller.check_all(win)
    await pin_controller.unpin(win, tab, "m9")
    assert ("unpin", "id-chan", "m9") in win.fake_helix.calls
    assert _twitch_row(tab) is None


async def test_banner_x_is_wired(win):
    tab = _tab(win, "chan")
    win.fake_helix.current = _entry()
    await pin_controller.check_all(win)
    _twitch_row(tab).close_button.click()
    for _ in range(5):
        await asyncio.sleep(0)
    assert ("unpin", "id-chan", "m9") in win.fake_helix.calls


async def test_hover_click_is_wired(win):
    tab = _tab(win, "chan")
    tab.pin_requested.emit(_msg(), None)
    for _ in range(5):
        await asyncio.sleep(0)
    assert ("pin", "id-chan", "m1", None) in win.fake_helix.calls
    assert tab.view._chat_pin_mode(_msg()) == "real"


async def test_refused_pin_shows_why_and_keeps_the_banner(win):
    """PIN-12."""
    tab = _tab(win, "chan")
    win.fake_helix.current = _entry()
    await pin_controller.check_all(win)
    win.fake_helix.fail_pin = 403
    await pin_controller.pin(win, tab, _msg(), None)
    assert "Couldn't pin the message: you're not allowed to pin in this channel." in _notes(tab)
    assert _twitch_row(tab).name_text() == "Ann"


async def test_one_check_per_channel(win):
    """PIN-16: two tabs on #chan over 60 s -> 3 checks, 1 channel lookup."""
    win.add_tab("chan", None)
    win.fake_helix.current = _entry()
    for _ in range(3):  # on open, at 30 s, at 60 s
        await pin_controller.check_all(win)
    assert win.fake_helix.count("get") == 3
    assert win.fake_helix.count("user") == 1
    tabs = [tab for tab in win._tabs if tab.twitch_channel == "chan"]
    assert len(tabs) == 2 and all(_twitch_row(tab) is not None for tab in tabs)


async def test_failed_check_changes_nothing(win):
    """PIN-17."""
    tab = _tab(win, "chan")
    win.fake_helix.current = _entry()
    await pin_controller.check_all(win)
    before = _notes(tab)
    win.fake_helix.fail_get = True
    await pin_controller.check_all(win)
    assert _twitch_row(tab) is not None and _notes(tab) == before


async def test_stale_check_answer_is_dropped(win):
    """Review Focus 3: a check that started before an unpin can't bring the pin back."""
    tab = _tab(win, "chan")
    win.fake_helix.current = _entry()
    await pin_controller.check_all(win)
    gate = asyncio.Event()
    real_get = win.fake_helix.get_chat_pin

    async def slow_get(b, m):
        entry = await real_get(b, m)
        await gate.wait()
        return entry
    win.fake_helix.get_chat_pin = slow_get
    check = asyncio.ensure_future(pin_controller.check_channel(win, "chan"))
    await asyncio.sleep(0)
    await pin_controller.unpin(win, tab, "m9")
    gate.set()
    await check
    assert _twitch_row(tab) is None


async def test_check_loop_runs_and_shutdown_cancels_it(win, monkeypatch):
    monkeypatch.setattr(pin_controller, "PIN_CHECK_SECONDS", 0.01)
    win._start_pin_checks()
    await asyncio.sleep(0.05)
    assert win.fake_helix.count("get") >= 2
    await win._stop_pin_checks()
    assert win._pin_task is None


# -- /unpin (2.3) -----------------------------------------------------------------------


async def _run(win, tab, text):
    win._commands = CommandController(Settings({}))  # demo mode has none
    win._run_command(tab, text)
    for _ in range(10):
        await asyncio.sleep(0)


async def test_unpin_command_unpins_the_current_pin(win):
    """PIN-13."""
    tab = _tab(win, "chan")
    win.fake_helix.current = _entry()
    await pin_controller.check_all(win)
    await _run(win, tab, "/unpin")
    assert ("unpin", "id-chan", "m9") in win.fake_helix.calls
    assert _twitch_row(tab) is None


async def test_unpin_command_with_no_pin(win):
    tab = _tab(win, "chan")
    await _run(win, tab, "/unpin")
    assert "There's no pinned message." in _notes(tab)
    assert win.fake_helix.count("unpin") == 0


async def test_unpin_command_without_rights(win):
    tab = _tab(win, "other")
    await _run(win, tab, "/unpin")
    assert "Couldn't unpin the message: you're not allowed to pin in this channel." in _notes(tab)
    assert win.fake_helix.calls == []


async def test_pin_command_row(win):
    """PIN-14 in the window."""
    tab = _tab(win, "chan")
    await _run(win, tab, "/pin hello")
    assert "To pin a message, click the pin icon on it." in _notes(tab)
    assert win.fake_helix.calls == []


# -- final review fixes ----------------------------------------------------------------


async def test_tab_opened_later_gets_the_known_pin(win):
    """Final review I-1: a tab opened after the pin is known shows it at the next check."""
    win.fake_helix.current = _entry()
    await pin_controller.check_all(win)
    tab2 = win.add_tab("chan", None)
    await pin_controller.check_all(win)
    assert _twitch_row(tab2) is not None and _twitch_row(tab2).name_text() == "Ann"


async def test_malformed_answer_does_not_stop_the_checks(win, monkeypatch):
    """Final review I-2: a bad answer is skipped; the loop keeps checking."""
    tab = _tab(win, "chan")
    win.fake_helix.current = _entry()
    win.fake_helix.current["message"]["fragments"] = [None]
    await pin_controller.check_all(win)  # must not raise
    monkeypatch.setattr(pin_controller, "PIN_CHECK_SECONDS", 0.01)
    win._start_pin_checks()
    await asyncio.sleep(0.03)
    win.fake_helix.current = _entry()
    await asyncio.sleep(0.05)
    assert not win._pin_task.done()
    assert _twitch_row(tab) is not None
    await win._stop_pin_checks()


async def test_pin_and_unpin_check_again_right_after(win):
    """Final review (spec): a pin or unpin from ChatterSyn is followed by a check."""
    tab = _tab(win, "chan")
    win.fake_helix.current = _entry(message_id="m1", by="Me")
    await pin_controller.pin(win, tab, _msg(), None)
    for _ in range(5):
        await asyncio.sleep(0)
    assert win.fake_helix.count("get") == 1
    await pin_controller.unpin(win, tab, "m1")
    for _ in range(5):
        await asyncio.sleep(0)
    assert win.fake_helix.count("get") == 2


async def test_unpin_command_without_the_permission(win):
    """PRF-15: a moderator whose login lacks moderator:manage:chat_messages."""
    win._twitch.tokens.scopes = ["chat:read", "chat:edit"]
    tab = _tab(win, "chan")
    await _run(win, tab, "/unpin")
    assert ("ChatterSyn needs more Twitch permission for /unpin. Grant permission"
            in _notes(tab))
    assert win.fake_helix.calls == []


# -- app-store-view-only-and-fixes 6.3 ---------------------------------------------------


async def test_closed_tab_countdown_stops_AVF_103(win):
    """AVF-103: closing a tab whose banner counts down a Twitch pin stops it."""
    import datetime as dt
    tab = _tab(win, "chan")
    ends = (dt.datetime.now(dt.UTC) + dt.timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    win.fake_helix.current = _entry(ends_at=ends)
    await pin_controller.check_all(win)
    assert tab.pin_banner.timer_active()
    win._twitch.part = lambda channel: None
    win._close_tab(win._notebook.indexOf(tab))
    assert not tab.pin_banner.timer_active()


async def test_unpin_failed_lookup_AVF_104(win):
    """AVF-104: /unpin when #chan can't be looked up says it couldn't unpin."""
    tab = _tab(win, "chan")

    async def no_user(login):
        return None
    win.fake_helix.user_by_login = no_user
    await _run(win, tab, "/unpin")
    notes = _notes(tab)
    assert any(n.startswith("Couldn't unpin the message:") for n in notes)
    assert "There's no pinned message." not in notes


async def test_pin_click_stopped_at_quit(win):
    """PRF-42: a pin click still waiting for Twitch is cancelled at quit."""
    from chattersyn.core import tasks
    tab = _tab(win, "chan")
    started = asyncio.Event()

    async def slow_pin(*args):
        started.set()
        await asyncio.sleep(3600)
    win.fake_helix.pin_chat_message = slow_pin
    tab.pin_requested.emit(_msg(), None)
    await asyncio.wait_for(started.wait(), 1)
    await tasks.cancel_all()
    assert not any(not t.done() for t in asyncio.all_tasks()
                   if "slow_pin" in repr(t.get_coro()) or "pin(" in repr(t.get_coro()))
