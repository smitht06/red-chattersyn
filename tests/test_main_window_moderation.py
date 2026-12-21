"""MainWindow moderation wiring: ClearChat "(N times)" stacking, USERSTATE
shield gating, YouTube owner checks, row/context-menu moderation actions.

All tests are async: the demo-mode MainWindow's FakeFeed starts an asyncio
task, which needs a running loop (pytest-asyncio auto mode).
"""

import asyncio
import types

import pytest
from PySide6.QtCore import QSettings

from chattersyn.config.settings import Settings
from chattersyn.models.message import Author, Badge, Message, MessageFlags, Platform
from chattersyn.services.commands import CommandController, ModAction
from chattersyn.services.twitch.mapper import ClearChat, ClearMsg, RoomState, UserState
from chattersyn.services.youtube.service import WatchState, YoutubeState
from chattersyn.ui.main_window import MainWindow
from chattersyn.ui.usercard import UsercardTarget


@pytest.fixture
async def win(qapp, tmp_path):
    # Temp-file QSettings: geometry save/restore must not touch the real
    # user prefs when tests close the window.
    w = MainWindow(Settings({"tabs": [{"twitch_channel": "redcyberdragon29"}]}), demo=True,
                   qsettings=QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    for feed in list(w._feeds):  # silence the demo feed generator
        feed.stop()
    w._feeds.clear()
    yield w
    w.close()


def _tw_msg(channel="redcyberdragon29", login="bob", name="Bob"):
    return Message.text(Platform.TWITCH, channel, Author(name=name, login=login), "hello")


def _system_rows(win):
    return [m for m in win._tabs[0].view.message_model.all_messages() if m.is_system]


# -- ClearChat stacking -----------------------------------------------------------


async def test_clearchat_grays_rows_and_stacks(win):
    tab = win._tabs[0]
    tab.add_message(_tw_msg())
    tab.add_message(_tw_msg())
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    tab._flush()

    rows = tab.view.message_model.all_messages()
    user_rows = [m for m in rows if m.author is not None]
    assert user_rows and all(m.flags & MessageFlags.DISABLED for m in user_rows)
    assert len(_system_rows(win)) == 1
    assert _system_rows(win)[0].plain == "Bob was timed out for 600s. (2 times)"


async def test_clearchat_stack_restarts_when_user_posts_again(win):
    tab = win._tabs[0]
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    tab._flush()
    win._on_bridge_message(_tw_msg())  # the user posts again: fresh stack
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    tab._flush()

    assert [m.plain for m in _system_rows(win)] == [
        "Bob was timed out for 600s.", "Bob was timed out for 600s."]


async def test_clearchat_stack_expires_after_window(win, monkeypatch):
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    monkeypatch.setattr("chattersyn.ui.main_window.time.monotonic", lambda: 1e9)
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    win._tabs[0]._flush()
    assert len(_system_rows(win)) == 2  # outside 5s window: a fresh row


async def test_clearchat_stack_breaks_after_20_messages(win):
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    for i in range(21):
        win._on_bridge_message(_tw_msg(login=f"user{i}", name=f"User{i}"))
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    win._tabs[0]._flush()
    assert len(_system_rows(win)) == 2


async def test_clearchat_full_clear_grays_all_rows(win):
    """Spec: "'Chat has been cleared by a moderator.' + disable all" — rows
    stay visible but grayed (scrollback survives for search/copy)."""
    tab = win._tabs[0]
    tab.add_message(_tw_msg())
    tab.add_message(_tw_msg())
    tab._flush()
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user=None))
    tab._flush()
    rows = tab.view.message_model.all_messages()
    assert len(rows) == 3
    assert all(m.flags & MessageFlags.DISABLED for m in rows if m.author is not None)
    assert "cleared by a moderator" in rows[-1].plain


# -- mod rights (gate the user card's moderation actions) ----------------------------


async def test_userstate_mod_grants_rights(win):
    assert not win._moderation.has_twitch_rights("redcyberdragon29")
    win._on_user_state(UserState(channel="#redcyberdragon29", mod=True, badges=[]))
    assert win._moderation.has_twitch_rights("redcyberdragon29")


async def test_self_badges_grant_rights(win):
    win._on_user_state(UserState(channel="#redcyberdragon29", mod=False,
                                 badges=[Badge("moderator", "1")]))
    assert win._moderation.has_twitch_rights("redcyberdragon29")


async def test_header_has_no_moderation_mode_button(win):
    """Moderation lives on the user card now; the per-tab shield is gone."""
    header = win._tabs[0].header
    assert not hasattr(header, "_shield")
    assert not hasattr(header, "moderation_toggled")


# -- row actions --------------------------------------------------------------------


async def test_delete_requested_youtube_hides_one_row(win):
    tab = win._tabs[0]
    msg = Message.text(Platform.YOUTUBE, "lc1", Author("bad", login="bad"), "spam")
    tab.add_message(msg)
    tab._flush()
    win._on_delete_requested(tab, msg)
    assert msg.flags & MessageFlags.DISABLED


async def test_delete_requested_twitch_runs_delete_command(win, monkeypatch):
    tab = win._tabs[0]
    ran = []
    monkeypatch.setattr(win, "_run_command", lambda t, text: ran.append((t, text)))
    msg = _tw_msg()
    win._on_delete_requested(tab, msg)
    assert ran == [(tab, f"/delete {msg.id}")]


async def test_pin_requested_shows_banner(win):
    """Signed out (demo): the pin is local, shown once the pin task runs."""
    tab = win._tabs[0]
    win._on_pin_requested(tab, _tw_msg())
    await asyncio.sleep(0)
    assert not tab.pin_banner.isHidden()
    tab.show_local_pin(None)
    assert tab.pin_banner.isHidden()


class _FakeYtApi:
    def __init__(self):
        self.bans: list[tuple] = []
        self.unbans: list[str] = []

    async def live_chat_ban(self, live_chat_id, channel_id, duration=0):
        self.bans.append((live_chat_id, channel_id, duration))
        return {"id": "ban-1"}

    async def live_chat_unban(self, ban_id):
        self.unbans.append(ban_id)
        return {}


@pytest.fixture
async def win_yt(win):
    tab = win._tabs[0]
    tab.youtube_live_chat_id = "lc1"
    api = _FakeYtApi()
    win._youtube = types.SimpleNamespace(api=api, self_channel_id=lambda: "UCme")
    return win, tab, api


async def test_youtube_ban_records_ban_id(win_yt):
    win, tab, api = win_yt
    msg = Message.text(Platform.YOUTUBE, "lc1", Author("bad", login="bad", user_id="UCbad"), "hi")
    win._on_usercard_action(tab, _yt_target(msg), "/ban bad")
    await asyncio.sleep(0)
    assert api.bans == [("lc1", "UCbad", 0)]
    assert win._moderation.youtube_ban_id("lc1", "UCbad") == "ban-1"


async def test_youtube_timeout_is_300s(win_yt):
    win, tab, api = win_yt
    msg = Message.text(Platform.YOUTUBE, "lc1", Author("bad", login="bad", user_id="UCbad"), "hi")
    win._on_usercard_action(tab, _yt_target(msg), "/timeout bad 300")
    await asyncio.sleep(0)
    assert api.bans == [("lc1", "UCbad", 300)]


async def test_youtube_unban_deletes_remembered_ban(win_yt):
    win, tab, api = win_yt
    win._moderation.remember_youtube_ban("lc1", "UCbad", "ban-7")
    win._on_usercard_action(
        tab, UsercardTarget(Platform.YOUTUBE, "bad", "Bad", user_id="UCbad"),
        "/unban bad")
    await asyncio.sleep(0)
    assert api.unbans == ["ban-7"]
    assert win._moderation.youtube_ban_id("lc1", "UCbad") is None


async def test_usercard_youtube_delete_hides_locally(win):
    tab = win._tabs[0]
    tab.youtube_live_chat_id = "lc1"
    author = Author("Bad", login="bad", user_id="UCbad")
    tab.add_message(Message.text(Platform.YOUTUBE, "lc1", author, "spam"))
    tab.add_message(Message.text(Platform.YOUTUBE, "lc1", author, "more"))
    tab._flush()
    win._on_usercard_action(
        tab, UsercardTarget(Platform.YOUTUBE, "bad", "Bad", user_id="UCbad"),
        "/delete bad")
    tab._flush()
    # The note AND the actual hiding must both happen (a no-op hide that
    # only writes the note must fail this test).
    rows = [m for m in tab.view.message_model.all_messages() if m.author is not None]
    assert len(rows) == 2 and all(m.flags & MessageFlags.DISABLED for m in rows)
    assert "Bad" in _system_rows(win)[-1].plain


# -- multi-tab bookkeeping (review: per-tab loop inflated shared state) ------------


async def test_clearchat_two_tabs_same_channel_stack_identically(win):
    tab1 = win._tabs[0]
    tab2 = win.add_tab("redcyberdragon29", None)
    win._feeds[-1].stop()  # demo feed would inject rows into tab2
    for tab in (tab1, tab2):
        tab.add_message(_tw_msg())
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    for tab in (tab1, tab2):
        tab._flush()
        system = [m for m in tab.view.message_model.all_messages() if m.is_system]
        # Bookkeeping runs once per event: both tabs show the same count.
        assert len(system) == 1
        assert system[0].plain == "Bob was timed out for 600s. (2 times)"
        user_rows = [m for m in tab.view.message_model.all_messages() if m.author is not None]
        assert user_rows and all(m.flags & MessageFlags.DISABLED for m in user_rows)


async def test_clearchat_untimeout_ungrays_without_stacking(win):
    """/untimeout arrives as ban-duration=0: rows un-gray, no '(N times)'
    inflation, no permanent entry."""
    tab = win._tabs[0]
    tab.add_message(_tw_msg())
    tab._flush()
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=0))
    tab._flush()
    rows = tab.view.message_model.all_messages()
    user_rows = [m for m in rows if m.author is not None]
    assert user_rows and not any(m.flags & MessageFlags.DISABLED for m in user_rows)
    system = [m for m in rows if m.is_system]
    assert [m.plain for m in system] == ["Bob was timed out for 600s.", "Bob was unbanned."]


async def test_timeout_expiry_ungrays_rows(win, monkeypatch):
    """The DISABLED overlay clears when the timeout duration passes."""
    fired: list = []
    monkeypatch.setattr(
        "chattersyn.ui.main_window.QTimer.singleShot",
        lambda ms, *args: fired.append(args[-1]))
    clock = {"now": 0.0}
    monkeypatch.setattr(
        "chattersyn.services.moderation.time.monotonic", lambda: clock["now"])
    tab = win._tabs[0]
    tab.add_message(_tw_msg())
    tab._flush()
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    rows = [m for m in tab.view.message_model.all_messages() if m.author is not None]
    assert all(m.flags & MessageFlags.DISABLED for m in rows)
    assert len(fired) == 1
    clock["now"] = 601  # the timeout is over
    fired[0]()
    assert not any(m.flags & MessageFlags.DISABLED for m in rows)


async def test_timeout_expiry_skipped_when_newer_ban_active(win, monkeypatch):
    """A re-ban within the window replaces the deadline — the old timer
    fires but must not un-gray the active ban's rows."""
    fired: list = []
    monkeypatch.setattr(
        "chattersyn.ui.main_window.QTimer.singleShot",
        lambda ms, *args: fired.append(args[-1]))
    clock = {"now": 0.0}
    monkeypatch.setattr(
        "chattersyn.services.moderation.time.monotonic", lambda: clock["now"])
    tab = win._tabs[0]
    tab.add_message(_tw_msg())
    tab._flush()
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=None))  # permaban
    tab._flush()
    assert len(fired) == 1  # only the timed entry scheduled a timer
    clock["now"] = 601
    fired[0]()  # the 600s timeout expired, but the ban is now permanent
    rows = [m for m in tab.view.message_model.all_messages() if m.author is not None]
    assert all(m.flags & MessageFlags.DISABLED for m in rows)


# -- rights re-evaluation -------------------------------------------------------------


async def test_userstate_demotion_revokes_rights(win):
    win._on_user_state(UserState(channel="#redcyberdragon29", mod=True, badges=[]))
    assert win._moderation.has_twitch_rights("redcyberdragon29")
    win._on_user_state(UserState(channel="#redcyberdragon29", mod=False, badges=[]))
    assert not win._moderation.has_twitch_rights("redcyberdragon29")


async def test_tab_readd_keeps_cached_rights(win):
    win._on_user_state(UserState(channel="#redcyberdragon29", mod=True, badges=[]))
    win._close_tab(0)
    win.add_tab("redcyberdragon29", None)
    win._feeds[-1].stop()
    assert win._moderation.has_twitch_rights("redcyberdragon29")


# -- YouTube ownership / lifecycle ----------------------------------------------------


async def test_youtube_live_event_records_ownership(win):
    tab = win._tabs[0]
    win._youtube = types.SimpleNamespace(
        self_channel_id=lambda: "UCme",
        owns_channel=lambda cid: cid == "UCme",
        tokens="tok",
    )
    win._on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.LIVE,
        live_chat_id="lc1", channel_id="UCme", title="own stream"))
    assert win._moderation.has_youtube_rights("lc1") is True


async def test_youtube_ended_clears_stale_live_chat_id(win):
    tab = win._tabs[0]
    tab.youtube_live_chat_id = "lc1"
    win._moderation.set_youtube_owner("lc1", True)
    win._moderation.remember_youtube_ban("lc1", "UCbad", "ban-1")
    win._on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.ENDED))
    assert tab.youtube_live_chat_id == ""
    assert not win._moderation.has_youtube_rights("lc1")
    assert win._moderation.youtube_ban_id("lc1", "UCbad") is None


async def test_youtube_ban_success_adds_no_rows(win_yt):
    """Server bans are announced by the live chat's own userBannedEvent —
    a success must not add an app row (double-reporting)."""
    win, tab, api = win_yt
    msg = Message.text(Platform.YOUTUBE, "lc1", Author("bad", login="bad", user_id="UCbad"), "hi")
    before = len(tab.view.message_model.all_messages())
    win._on_usercard_action(tab, _yt_target(msg), "/ban bad")
    await asyncio.sleep(0)
    assert api.bans == [("lc1", "UCbad", 0)]
    assert len(tab.view.message_model.all_messages()) == before


async def test_usercard_self_youtube_hides_mod_buttons(win):
    """Your own YouTube rows must not offer Ban/Unban/Timeout/Delete."""
    tab = win._tabs[0]
    tab.youtube_live_chat_id = "lc1"
    win._moderation.set_youtube_owner("lc1", True)
    win._youtube = types.SimpleNamespace(self_channel_id=lambda: "UCme")
    msg = Message.text(Platform.YOUTUBE, "lc1",
                       Author("Me", login="ucme", user_id="UCme"), "hello")
    tab.add_message(msg)
    tab._flush()
    win._show_usercard(msg, "ucme")
    popup = win._usercard_popup
    assert popup is not None
    assert popup.target.is_self
    assert popup._mod_frame.isHidden()
    popup.close()


async def test_mod_command_bypasses_twitch_toggle(win):
    """twitch_only moderation sends must go out even with the Twitch chip
    off — the shield implies the mod action runs."""
    class FakeSend:
        def __init__(self):
            self.calls = []

        def discard_request(self, key):
            pass

        def send(self, tab_key, text, targets, reply_parent_id=None, reply_parent_login=None):
            self.calls.append((text, targets.twitch_enabled, targets.youtube_enabled))
            return {}

    tab = win._tabs[0]
    tab.youtube_live_chat_id = "lc1"
    win._send = FakeSend()
    tab.header._twitch_chip.setChecked(False)  # user sends personally to YouTube only
    win._send_text(tab, "/ban bob", force_twitch_only=True)
    assert win._send.calls == [("/ban bob", True, False)]


async def test_search_snapshot_includes_disabled_rows(win):
    """Grayed-out rows stay in the Ctrl+F snapshot (visible-but-dimmed
    parity: search/copy see them)."""
    tab = win._tabs[0]
    msg = _tw_msg()
    tab.add_message(msg)
    tab._flush()
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    tab._flush()
    win._on_search_requested(tab, "", False)
    popup = win._search_popup
    assert popup is not None
    snapshot = [m for _, m in popup._entries]
    assert msg in snapshot and msg.flags & MessageFlags.DISABLED
    popup.close()


# -- timer semantics (verification pass: coarse timers fire early) --------------------


async def test_timeout_expiry_fires_early_still_ungrays(win, monkeypatch):
    """Coarse timers fire up to ~5% early — an early fire must still
    un-gray: the armed deadline, not the wall clock, decides."""
    fired: list = []
    monkeypatch.setattr(
        "chattersyn.ui.main_window.QTimer.singleShot",
        lambda ms, *args: fired.append(args[-1]))
    clock = {"now": 0.0}
    monkeypatch.setattr(
        "chattersyn.services.moderation.time.monotonic", lambda: clock["now"])
    tab = win._tabs[0]
    tab.add_message(_tw_msg())
    tab._flush()
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    assert len(fired) == 1
    fired[0]()  # clock still at 0: BEFORE the 600 s deadline
    rows = [m for m in tab.view.message_model.all_messages() if m.author is not None]
    assert not any(m.flags & MessageFlags.DISABLED for m in rows)


async def test_timeout_expiry_skipped_when_newer_timeout_active(win, monkeypatch):
    """A re-timeout replaces the deadline — the old timer fires but must
    not un-gray the active entry's rows."""
    fired: list = []
    monkeypatch.setattr(
        "chattersyn.ui.main_window.QTimer.singleShot",
        lambda ms, *args: fired.append(args[-1]))
    clock = {"now": 0.0}
    monkeypatch.setattr(
        "chattersyn.services.moderation.time.monotonic", lambda: clock["now"])
    tab = win._tabs[0]
    tab.add_message(_tw_msg())
    tab._flush()
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    clock["now"] = 60.0
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=1200))
    tab._flush()
    assert len(fired) == 2
    clock["now"] = 601
    fired[0]()  # the 600 s timer; its deadline was replaced by the 1200 s one
    rows = [m for m in tab.view.message_model.all_messages() if m.author is not None]
    assert all(m.flags & MessageFlags.DISABLED for m in rows)


async def test_untimeout_schedules_no_timer(win, monkeypatch):
    """ban-duration=0 (untimeout) must not arm an expiry timer."""
    fired: list = []
    monkeypatch.setattr(
        "chattersyn.ui.main_window.QTimer.singleShot",
        lambda ms, *args: fired.append(args[-1]))
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    assert len(fired) == 1
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=0))
    assert len(fired) == 1


async def test_timeout_expiry_ungrays_when_entry_pruned_before_fire(win, monkeypatch):
    """If an is_disabled/disabled_logins call pruned the expired entry
    between timer arm and fire, the fire sees no entry — but nothing newer
    is active, so the rows must still un-gray (the deadline check alone
    would return early and leave them grayed forever)."""
    fired: list = []
    monkeypatch.setattr(
        "chattersyn.ui.main_window.QTimer.singleShot",
        lambda ms, *args: fired.append(args[-1]))
    clock = {"now": 0.0}
    monkeypatch.setattr(
        "chattersyn.services.moderation.time.monotonic", lambda: clock["now"])
    tab = win._tabs[0]
    tab.add_message(_tw_msg())
    tab._flush()
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    assert len(fired) == 1
    clock["now"] = 700.0
    win._moderation.disabled_logins("redcyberdragon29")  # prunes the expired entry
    fired[0]()
    rows = [m for m in tab.view.message_model.all_messages() if m.author is not None]
    assert not any(m.flags & MessageFlags.DISABLED for m in rows)


async def test_clearchat_full_clear_breaks_stack(win):
    """A full clear starts a new epoch: a later timeout for the same user
    must not fold onto the pre-clear row above the clear marker."""
    tab = win._tabs[0]
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user=None))
    win._on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    tab._flush()
    assert [m.plain for m in _system_rows(win)] == [
        "Bob was timed out for 600s.",
        "Chat has been cleared by a moderator.",
        "Bob was timed out for 600s."]


# -- YouTube identity retry (verification pass: starvation on stable connections) -----


async def test_identity_retry_loops_until_resolved(win, monkeypatch):
    class FakeYt:
        tokens = "tok"

        def __init__(self):
            self.calls = 0

        def self_channel_id(self):
            return "UCme" if self.calls >= 2 else ""

        async def load_identity(self):
            self.calls += 1

    win._youtube = FakeYt()
    monkeypatch.setattr("chattersyn.ui.moderation_controller.IDENTITY_RETRY_SECONDS", 0)
    await win._retry_identity()
    assert win._youtube.calls == 2  # first failed, second resolved


async def test_identity_retry_stops_when_signed_out(win):
    class FakeYt:
        tokens = None

        async def load_identity(self):
            raise AssertionError("must not run without tokens")

    win._youtube = FakeYt()
    await win._retry_identity()  # loop never entered


async def test_youtube_live_unknown_identity_schedules_retry(win, monkeypatch):
    """LIVE with identity unknown spawns ONE retry per 300 s and never
    while a retry loop is running."""
    captured: list = []
    state = {"done": False}

    def fake_ensure(coro):
        captured.append(coro)
        return types.SimpleNamespace(done=lambda: state["done"])

    monkeypatch.setattr(asyncio, "ensure_future", fake_ensure)
    clock = {"now": 1000.0}
    monkeypatch.setattr(
        "chattersyn.ui.main_window.time.monotonic", lambda: clock["now"])
    tab = win._tabs[0]
    win._youtube = types.SimpleNamespace(
        self_channel_id=lambda: "",
        owns_channel=lambda cid: False,
        tokens="tok")
    event = YoutubeState(
        watch_key=tab.tab_key, state=WatchState.LIVE,
        live_chat_id="lc1", channel_id="UCother", title="t")
    win._on_youtube_state(event)
    assert len(captured) == 1
    win._on_youtube_state(event)  # throttled by the 300 s window
    assert len(captured) == 1
    clock["now"] = 1500
    win._on_youtube_state(event)  # window open but a loop is in flight
    assert len(captured) == 1
    state["done"] = True
    win._on_youtube_state(event)
    assert len(captured) == 2
    for coro in captured:  # never scheduled: close them so none is left un-awaited
        coro.close()


# -- YouTube lifecycle (verification pass: UNAVAILABLE orphaned ownership) -------------


async def test_youtube_unavailable_forgets_live_chat(win):
    tab = win._tabs[0]
    tab.youtube_live_chat_id = "lc1"
    win._moderation.set_youtube_owner("lc1", True)
    win._moderation.remember_youtube_ban("lc1", "UCbad", "ban-1")
    win._on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.UNAVAILABLE, detail="ended"))
    assert tab.youtube_live_chat_id == ""
    assert not win._moderation.has_youtube_rights("lc1")
    assert win._moderation.youtube_ban_id("lc1", "UCbad") is None


async def test_youtube_not_found_forgets_stale_live_chat(win):
    """Hardening: a NOT_FOUND re-resolve that skipped ENDED (exception
    bypass in the watch loop) must still drop the dead chat id instead of
    offering mod actions for a chat that no longer exists."""
    tab = win._tabs[0]
    tab.youtube_live_chat_id = "lc1"
    win._moderation.set_youtube_owner("lc1", True)
    win._on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.NOT_FOUND))
    assert tab.youtube_live_chat_id == ""
    assert not win._moderation.has_youtube_rights("lc1")


# -- usercard without a channel id ------------------------------------------------------


async def test_usercard_youtube_delete_without_user_id_hides_by_login(win):
    """The synthesized /usercard card has no channel id (the chatter has no
    captured rows): /delete is a local hide that only needs the login."""
    tab = win._tabs[0]
    tab.youtube_live_chat_id = "lc1"
    tab.add_message(Message.text(Platform.YOUTUBE, "lc1", Author("Bad", login="bad"), "spam"))
    tab._flush()
    win._on_usercard_action(
        tab, UsercardTarget(Platform.YOUTUBE, "bad", "Bad"), "/delete bad")
    tab._flush()
    rows = [m for m in tab.view.message_model.all_messages() if m.author is not None]
    assert rows and all(m.flags & MessageFlags.DISABLED for m in rows)
    assert "hid Bad" in _system_rows(win)[-1].plain


async def test_usercard_youtube_ban_without_user_id_skips(win):
    """Server-side actions need the channel id; without it the click
    produces the note and no API call."""
    tab = win._tabs[0]
    tab.youtube_live_chat_id = "lc1"
    win._youtube = types.SimpleNamespace(api=_FakeYtApi())
    win._on_usercard_action(
        tab, UsercardTarget(Platform.YOUTUBE, "bad", "Bad"), "/ban bad")
    tab._flush()
    assert "no channel id recorded" in _system_rows(win)[-1].plain


async def test_usercard_delete_uses_rows_chat_id_after_clear(win):
    """A card opened from a row keeps its /delete working after the tab id
    is cleared (UNAVAILABLE/ENDED): it targets the chat the row came from,
    not the (now empty) tab id — 0 rows would silently hide nothing."""
    tab = win._tabs[0]
    tab.add_message(Message.text(
        Platform.YOUTUBE, "lc1", Author("Bad", login="bad"), "spam"))
    tab._flush()
    target = UsercardTarget(Platform.YOUTUBE, "bad", "Bad", channel_id="lc1")
    tab.youtube_live_chat_id = ""  # chat id cleared while the card was open
    win._on_usercard_action(tab, target, "/delete bad")
    tab._flush()
    rows = [m for m in tab.view.message_model.all_messages() if m.author is not None]
    assert rows and all(m.flags & MessageFlags.DISABLED for m in rows)
    assert "hid Bad" in _system_rows(win)[-1].plain


# -- ROOMSTATE replay + auth status -----------------------------------------------------


async def test_roomstate_label_replayed_on_new_tab(win):
    win._on_bridge_event(RoomState(channel="redcyberdragon29", state={"slow": 30, "subs_only": True}))
    assert not win._tabs[0].header._modes_label.isHidden()
    tab2 = win.add_tab("redcyberdragon29", None)
    win._feeds[-1].stop()
    assert not tab2.header._modes_label.isHidden()
    assert "slow 30s" in tab2.header._modes_label.text()


async def test_roomstate_cache_dropped_when_last_tab_closes(win):
    """Closing the last tab for a channel drops the replay cache: modes
    may change while unjoined, and a refused re-join (90-channel cap)
    would otherwise replay the stale label forever."""
    win._on_bridge_event(RoomState(channel="redcyberdragon29", state={"slow": 30}))
    assert win._roomstate_text.get("redcyberdragon29")
    win._close_tab(0)
    assert "redcyberdragon29" not in win._roomstate_text


async def test_twitch_auth_reconnect_failure_skips_connected_status(win, monkeypatch):
    """reconnect() False means the connection was NOT swapped — the status
    bar must not claim the account is connected."""
    class FakeTwitch:
        class Auth:
            async def begin_flow(self, scopes=None):
                return "http://example"

            async def wait_for_code(self):
                return object()

        def __init__(self):
            self.auth = self.Auth()

        async def reconnect(self):
            return False

    win._twitch = FakeTwitch()
    monkeypatch.setattr(
        "chattersyn.ui.account_controller.QDesktopServices",
        types.SimpleNamespace(openUrl=lambda u: None))
    await win._run_twitch_auth()
    assert win.statusBar().currentMessage() != "Twitch account connected"


async def test_twitch_auth_reconnect_success_shows_connected_status(win, monkeypatch):
    class FakeTwitch:
        class Auth:
            async def begin_flow(self, scopes=None):
                return "http://example"

            async def wait_for_code(self):
                return object()

        def __init__(self):
            self.auth = self.Auth()

        async def reconnect(self):
            return True

    win._twitch = FakeTwitch()
    monkeypatch.setattr(
        "chattersyn.ui.account_controller.QDesktopServices",
        types.SimpleNamespace(openUrl=lambda u: None))
    await win._run_twitch_auth()
    assert win.statusBar().currentMessage() == "Twitch account connected"


async def test_twitch_auth_failed_reconnect_never_claims_authenticated(win, monkeypatch):
    """The 'twitch authenticated' status must not appear while the token
    check inside reconnect() is still running — only a swapped connection
    is a connected account."""
    class FakeTwitch:
        class Auth:
            async def begin_flow(self, scopes=None):
                return "http://example"

            async def wait_for_code(self):
                return object()

        def __init__(self):
            self.auth = self.Auth()

        async def reconnect(self):
            return False

    win._twitch = FakeTwitch()
    monkeypatch.setattr(
        "chattersyn.ui.account_controller.QDesktopServices",
        types.SimpleNamespace(openUrl=lambda u: None))
    await win._run_twitch_auth()
    assert win.statusBar().currentMessage() != "twitch authenticated"


# -- Twitch ban/timeout via Helix ----------------------------------------------------


class _FakeHelix:
    def __init__(self, fail: Exception | None = None):
        self.calls = []
        self.fail = fail

    async def user_by_login(self, login):
        return {"id": {"redcyberdragon29": "100", "bob": "200"}[login]} if login in (
            "redcyberdragon29", "bob") else None

    async def ban_user(self, *args, **kwargs):
        if self.fail:
            raise self.fail
        self.calls.append(("ban", args, kwargs))

    async def unban_user(self, *args):
        self.calls.append(("unban", args))


def _fake_twitch(helix, scopes=("chat:read", "chat:edit", "moderator:manage:banned_users")):
    return types.SimpleNamespace(
        helix=helix,
        tokens=types.SimpleNamespace(user_id="999", scopes=list(scopes)),
        self_author=lambda: None)


async def test_slash_timeout_runs_helix_ban_not_chat_send(win, monkeypatch):
    helix = _FakeHelix()
    win._twitch = _fake_twitch(helix)
    win._commands = CommandController(win._settings)  # demo mode has none
    sent = []
    monkeypatch.setattr(win, "_send_text", lambda *a, **k: sent.append(a))
    tab = win._tabs[0]
    win._run_command(tab, "/timeout bob 10m spam")
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert sent == []  # never posted to chat as text
    assert helix.calls == [("ban", ("100", "999", "200"), {"duration": 600, "reason": "spam"})]


async def test_twitch_unban_adds_confirmation_row(win):
    helix = _FakeHelix()
    win._twitch = _fake_twitch(helix)
    tab = win._tabs[0]
    await win._twitch_mod(tab, ModAction("unban", "bob"))
    tab._flush()
    assert helix.calls == [("unban", ("100", "999", "200"))]
    assert _system_rows(win)[-1].plain == "You removed the ban/timeout on bob."


async def test_twitch_ban_without_scope_asks_to_reconnect(win):
    helix = _FakeHelix()
    win._twitch = _fake_twitch(helix, scopes=("chat:read", "chat:edit"))
    tab = win._tabs[0]
    await win._twitch_mod(tab, ModAction("ban", "bob"))
    tab._flush()
    assert helix.calls == []
    assert _system_rows(win)[-1].plain == (
        "ChatterSyn needs more Twitch permission for /ban. Grant permission")


async def test_twitch_ban_failure_and_unknown_user_reported(win):
    win._twitch = _fake_twitch(_FakeHelix(fail=RuntimeError("already banned")))
    tab = win._tabs[0]
    await win._twitch_mod(tab, ModAction("ban", "bob"))
    await win._twitch_mod(tab, ModAction("ban", "ghost", duration=60))
    tab._flush()
    assert [m.plain for m in _system_rows(win)[-2:]] == [
        "Twitch ban failed: already banned",
        "No Twitch user named ghost — timeout not sent."]



def _yt_target(msg):
    return UsercardTarget(Platform.YOUTUBE, msg.author.login, msg.author.name,
                          user_id=msg.author.user_id, channel_id=msg.channel_id)


# -- user card custom actions -------------------------------------------------------


def _with_actions(win, monkeypatch, actions):
    real_get = win._settings.get
    monkeypatch.setattr(win._settings, "get", lambda key, default=None: (
        actions if key == "moderation_actions" else real_get(key, default)))


async def test_usercard_custom_actions_expand_message_placeholders(win, monkeypatch):
    """The card took over the old per-row buttons: templates get the full
    placeholder set, {msg.*} from the row the card was opened from."""
    _with_actions(win, monkeypatch, [
        {"name": "Purge", "template": "/timeout {user.login} 1"},
        {"name": "Delete msg", "template": "/delete {msg.id}"},
        {"name": "Quote", "template": "/announce {user.name} said: {msg.text} in {channel.name}"},
    ])
    tab = win._tabs[0]
    msg = _tw_msg()
    target = UsercardTarget(Platform.TWITCH, "bob", "Bob")
    actions = win._usercard_custom_actions(tab, msg, target)
    assert actions == [
        {"name": "Purge", "template": "/timeout bob 1"},
        {"name": "Delete msg", "template": f"/delete {msg.id}"},
        {"name": "Quote", "template": "/announce Bob said: hello in redcyberdragon29"},
    ]


async def test_usercard_drops_message_actions_without_targets_message(win, monkeypatch):
    """Opened from an @mention in someone else's message (or a /usercard with
    no rows): {msg.*} would point at the wrong message, so those are left out."""
    _with_actions(win, monkeypatch, [
        {"name": "Purge", "template": "/timeout {user.login} 1"},
        {"name": "Delete msg", "template": "/delete {msg.id}"},
    ])
    tab = win._tabs[0]
    target = UsercardTarget(Platform.TWITCH, "bob", "Bob")
    mention_row = _tw_msg(login="alice", name="Alice")  # Alice's row mentioning Bob
    assert win._usercard_custom_actions(tab, mention_row, target) == [
        {"name": "Purge", "template": "/timeout bob 1"}]
    synthetic = _tw_msg()
    synthetic.extra["synthetic"] = True
    assert [a["name"] for a in win._usercard_custom_actions(tab, synthetic, target)] == ["Purge"]


# -- own messages (OMI-6) ------------------------------------------------------------


async def test_mod_delete_marks_own_row(win):
    """OMI-6: once the own row holds Twitch's id, a CLEARMSG for it greys it out."""
    tab = win._tabs[0]
    own = Message.text(Platform.TWITCH, "redcyberdragon29",
                       Author(name="Me", login="me"), "hello", id="optimistic-1")
    tab.add_message(own)
    tab._flush()
    own.id = "abc-1"  # what TwitchIrc does when USERSTATE answers
    win._on_bridge_event(ClearMsg(channel="redcyberdragon29", target_msg_id="abc-1", login="me"))
    assert own.flags & MessageFlags.DELETED
