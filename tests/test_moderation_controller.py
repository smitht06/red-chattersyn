"""ui.moderation_controller: moderation in the window and hidden messages."""

import asyncio
import datetime as dt
import types

import pytest
from fakes import run_tasks, texts

from chattersyn.config import Settings
from chattersyn.core.async_tools import bridge
from chattersyn.models import Author, Badge, Message, MessageFlags, Platform
from chattersyn.services.commands import CommandController, ModAction
from chattersyn.services.highlights import HighlightController
from chattersyn.services.logger import ChatLogger
from chattersyn.services.moderation import IgnoredPerson
from chattersyn.services.twitch.mapper import ClearChat, ClearMsg, RoomState, UserState
from chattersyn.services.youtube.watch import WatchState, YoutubeState
from chattersyn.ui.overlay_controller import OverlayBridge
from chattersyn.ui.usercard import UsercardTarget

# -- MainWindow moderation wiring: ClearChat "(N times)" stacking, USERSTATE -------------
# shield gating, YouTube owner checks, row/context-menu moderation actions.
#
# All tests are async: the demo-mode MainWindow's FakeFeed starts an asyncio
# task, which needs a running loop (pytest-asyncio auto mode).


@pytest.fixture
async def win(make_window):
    """One Twitch tab, redcyberdragon29."""
    return make_window([{"twitch_channel": "redcyberdragon29"}])


def _tw_msg(channel="redcyberdragon29", login="bob", name="Bob"):
    return Message.text(Platform.TWITCH, channel, Author(name=name, login=login), "hello")


def _system_rows(win):
    return [m for m in win.notebook.tabs[0].view.message_model.all_messages() if m.is_system]


# -- ClearChat stacking -----------------------------------------------------------


async def test_clearchat_grays_rows_and_stacks(win):
    tab = win.notebook.tabs[0]
    tab.add_message(_tw_msg())
    tab.add_message(_tw_msg())
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    tab._flush()

    rows = tab.view.message_model.all_messages()
    user_rows = [m for m in rows if m.author is not None]
    assert user_rows and all(m.flags & MessageFlags.DISABLED for m in user_rows)
    assert len(_system_rows(win)) == 1
    assert _system_rows(win)[0].plain == "Bob was timed out for 600s. (2 times)"


async def test_clearchat_stack_restarts_when_user_posts_again(win):
    tab = win.notebook.tabs[0]
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    tab._flush()
    win.router.on_bridge_message(_tw_msg())  # the user posts again: fresh stack
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    tab._flush()

    assert [m.plain for m in _system_rows(win)] == [
        "Bob was timed out for 600s.", "Bob was timed out for 600s."]


async def test_clearchat_stack_expires_after_window(win, monkeypatch):
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    monkeypatch.setattr("chattersyn.ui.bridge_router.time.monotonic", lambda: 1e9)
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    win.notebook.tabs[0]._flush()
    assert len(_system_rows(win)) == 2  # outside 5s window: a fresh row


async def test_clearchat_stack_breaks_after_20_messages(win):
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    for i in range(21):
        win.router.on_bridge_message(_tw_msg(login=f"user{i}", name=f"User{i}"))
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    win.notebook.tabs[0]._flush()
    assert len(_system_rows(win)) == 2


async def test_clearchat_full_clear_grays_all_rows(win):
    """A full clear grays every row but keeps it, so search and copy still see the scrollback."""
    tab = win.notebook.tabs[0]
    tab.add_message(_tw_msg())
    tab.add_message(_tw_msg())
    tab._flush()
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user=None))
    tab._flush()
    rows = tab.view.message_model.all_messages()
    assert len(rows) == 3
    assert all(m.flags & MessageFlags.DISABLED for m in rows if m.author is not None)
    assert "cleared by a moderator" in rows[-1].plain


# -- mod rights (gate the user card's moderation actions) ----------------------------


async def test_userstate_mod_grants_rights(win):
    assert not win.moderation.state.has_twitch_rights("redcyberdragon29")
    win.router.on_user_state(UserState(channel="#redcyberdragon29", mod=True, badges=[]))
    assert win.moderation.state.has_twitch_rights("redcyberdragon29")


async def test_self_badges_grant_rights(win):
    win.router.on_user_state(UserState(channel="#redcyberdragon29", mod=False,
                                 badges=[Badge("moderator", "1")]))
    assert win.moderation.state.has_twitch_rights("redcyberdragon29")


async def test_header_has_no_moderation_mode_button(win):
    """Moderation lives on the user card now; the per-tab shield is gone."""
    header = win.notebook.tabs[0].header
    assert not hasattr(header, "_shield")
    assert not hasattr(header, "moderation_toggled")


# -- row actions --------------------------------------------------------------------


async def test_delete_requested_youtube_hides_one_row(win):
    tab = win.notebook.tabs[0]
    msg = Message.text(Platform.YOUTUBE, "lc1", Author("bad", login="bad"), "spam")
    tab.add_message(msg)
    tab._flush()
    win.moderation.on_delete_requested(tab, msg)
    assert msg.flags & MessageFlags.DISABLED


async def test_delete_requested_twitch_runs_delete_command(win, monkeypatch):
    tab = win.notebook.tabs[0]
    ran = []
    monkeypatch.setattr(win.input, "run_command", lambda t, text: ran.append((t, text)))
    msg = _tw_msg()
    win.moderation.on_delete_requested(tab, msg)
    assert ran == [(tab, f"/delete {msg.id}")]


async def test_pin_requested_shows_banner(win):
    """Signed out (demo): the pin is local, shown once the pin task runs."""
    tab = win.notebook.tabs[0]
    win.pins.on_pin_requested(tab, _tw_msg())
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
    tab = win.notebook.tabs[0]
    tab.youtube_live_chat_id = "lc1"
    api = _FakeYtApi()
    win.youtube = types.SimpleNamespace(api=api, self_channel_id=lambda: "UCme")
    return win, tab, api


async def test_youtube_ban_records_ban_id(win_yt):
    win, tab, api = win_yt
    msg = Message.text(Platform.YOUTUBE, "lc1", Author("bad", login="bad", user_id="UCbad"), "hi")
    win.usercards.on_usercard_action(tab, _yt_target(msg), "/ban bad")
    await asyncio.sleep(0)
    assert api.bans == [("lc1", "UCbad", 0)]
    assert win.moderation.state.youtube_ban_id("lc1", "UCbad") == "ban-1"


async def test_youtube_timeout_is_300s(win_yt):
    win, tab, api = win_yt
    msg = Message.text(Platform.YOUTUBE, "lc1", Author("bad", login="bad", user_id="UCbad"), "hi")
    win.usercards.on_usercard_action(tab, _yt_target(msg), "/timeout bad 300")
    await asyncio.sleep(0)
    assert api.bans == [("lc1", "UCbad", 300)]


async def test_youtube_unban_deletes_remembered_ban(win_yt):
    win, tab, api = win_yt
    win.moderation.state.remember_youtube_ban("lc1", "UCbad", "ban-7")
    win.usercards.on_usercard_action(
        tab, UsercardTarget(Platform.YOUTUBE, "bad", "Bad", user_id="UCbad"),
        "/unban bad")
    await asyncio.sleep(0)
    assert api.unbans == ["ban-7"]
    assert win.moderation.state.youtube_ban_id("lc1", "UCbad") is None


async def test_usercard_youtube_delete_hides_locally(win):
    tab = win.notebook.tabs[0]
    tab.youtube_live_chat_id = "lc1"
    author = Author("Bad", login="bad", user_id="UCbad")
    tab.add_message(Message.text(Platform.YOUTUBE, "lc1", author, "spam"))
    tab.add_message(Message.text(Platform.YOUTUBE, "lc1", author, "more"))
    tab._flush()
    win.usercards.on_usercard_action(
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
    tab1 = win.notebook.tabs[0]
    tab2 = win.add_tab("redcyberdragon29", None)
    win.feeds[-1].stop()  # demo feed would inject rows into tab2
    for tab in (tab1, tab2):
        tab.add_message(_tw_msg())
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    for tab in (tab1, tab2):
        tab._flush()
        system = [m for m in tab.view.message_model.all_messages() if m.is_system]
        # Bookkeeping runs once per event: both tabs show the same count.
        assert len(system) == 1
        assert system[0].plain == "Bob was timed out for 600s. (2 times)"
        user_rows = [m for m in tab.view.message_model.all_messages() if m.author is not None]
        assert user_rows and all(m.flags & MessageFlags.DISABLED for m in user_rows)


async def test_clearchat_untimeout_ungrays_without_stacking(win):
    """/untimeout (ban-duration=0) un-grays the rows with no "(N times)" count and no lasting entry."""
    tab = win.notebook.tabs[0]
    tab.add_message(_tw_msg())
    tab._flush()
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=0))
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
    tab = win.notebook.tabs[0]
    tab.add_message(_tw_msg())
    tab._flush()
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    rows = [m for m in tab.view.message_model.all_messages() if m.author is not None]
    assert all(m.flags & MessageFlags.DISABLED for m in rows)
    assert len(fired) == 1
    clock["now"] = 601  # the timeout is over
    fired[0]()
    assert not any(m.flags & MessageFlags.DISABLED for m in rows)


async def test_timeout_expiry_skipped_when_newer_ban_active(win, monkeypatch):
    """A re-ban replaces the deadline: the old timer fires but leaves the ban's rows gray."""
    fired: list = []
    monkeypatch.setattr(
        "chattersyn.ui.main_window.QTimer.singleShot",
        lambda ms, *args: fired.append(args[-1]))
    clock = {"now": 0.0}
    monkeypatch.setattr(
        "chattersyn.services.moderation.time.monotonic", lambda: clock["now"])
    tab = win.notebook.tabs[0]
    tab.add_message(_tw_msg())
    tab._flush()
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=None))  # permaban
    tab._flush()
    assert len(fired) == 1  # only the timed entry scheduled a timer
    clock["now"] = 601
    fired[0]()  # the 600s timeout expired, but the ban is now permanent
    rows = [m for m in tab.view.message_model.all_messages() if m.author is not None]
    assert all(m.flags & MessageFlags.DISABLED for m in rows)


# -- rights re-evaluation -------------------------------------------------------------


async def test_userstate_demotion_revokes_rights(win):
    win.router.on_user_state(UserState(channel="#redcyberdragon29", mod=True, badges=[]))
    assert win.moderation.state.has_twitch_rights("redcyberdragon29")
    win.router.on_user_state(UserState(channel="#redcyberdragon29", mod=False, badges=[]))
    assert not win.moderation.state.has_twitch_rights("redcyberdragon29")


async def test_tab_readd_keeps_cached_rights(win):
    win.router.on_user_state(UserState(channel="#redcyberdragon29", mod=True, badges=[]))
    win.notebook.close_tab(0)
    win.add_tab("redcyberdragon29", None)
    win.feeds[-1].stop()
    assert win.moderation.state.has_twitch_rights("redcyberdragon29")


# -- YouTube ownership / lifecycle ----------------------------------------------------


async def test_youtube_live_event_records_ownership(win):
    tab = win.notebook.tabs[0]
    win.youtube = types.SimpleNamespace(
        self_channel_id=lambda: "UCme",
        owns_channel=lambda cid: cid == "UCme",
        tokens="tok",
    )
    win.router.on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.LIVE,
        live_chat_id="lc1", channel_id="UCme", title="own stream"))
    assert win.moderation.state.has_youtube_rights("lc1") is True


async def test_youtube_ended_clears_stale_live_chat_id(win):
    tab = win.notebook.tabs[0]
    tab.youtube_live_chat_id = "lc1"
    win.moderation.state.set_youtube_owner("lc1", True)
    win.moderation.state.remember_youtube_ban("lc1", "UCbad", "ban-1")
    win.router.on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.ENDED))
    assert tab.youtube_live_chat_id == ""
    assert not win.moderation.state.has_youtube_rights("lc1")
    assert win.moderation.state.youtube_ban_id("lc1", "UCbad") is None


async def test_youtube_ban_success_adds_no_rows(win_yt):
    """YouTube announces its own bans (userBannedEvent), so a successful ban adds no app row."""
    win, tab, api = win_yt
    msg = Message.text(Platform.YOUTUBE, "lc1", Author("bad", login="bad", user_id="UCbad"), "hi")
    before = len(tab.view.message_model.all_messages())
    win.usercards.on_usercard_action(tab, _yt_target(msg), "/ban bad")
    await asyncio.sleep(0)
    assert api.bans == [("lc1", "UCbad", 0)]
    assert len(tab.view.message_model.all_messages()) == before


async def test_usercard_self_youtube_hides_mod_buttons(win):
    """Your own YouTube rows must not offer Ban/Unban/Timeout/Delete."""
    tab = win.notebook.tabs[0]
    tab.youtube_live_chat_id = "lc1"
    win.moderation.state.set_youtube_owner("lc1", True)
    win.youtube = types.SimpleNamespace(self_channel_id=lambda: "UCme")
    msg = Message.text(Platform.YOUTUBE, "lc1",
                       Author("Me", login="ucme", user_id="UCme"), "hello")
    tab.add_message(msg)
    tab._flush()
    win.usercards.show_usercard(msg, "ucme")
    popup = win.usercards.popup
    assert popup is not None
    assert popup.target.is_self
    assert popup._mod_frame.isHidden()
    popup.close()


async def test_mod_command_bypasses_twitch_toggle(win):
    """Twitch-only moderation commands go out even with the Twitch chip off."""
    class FakeSend:
        def __init__(self):
            self.calls = []

        def discard_request(self, key):
            pass

        def send(self, tab_key, text, targets, reply_parent_id=None, reply_parent_login=None):
            self.calls.append((text, targets.twitch_enabled, targets.youtube_enabled))
            return {}

    tab = win.notebook.tabs[0]
    tab.youtube_live_chat_id = "lc1"
    win.send = FakeSend()
    tab.header._twitch_chip.setChecked(False)  # user sends personally to YouTube only
    win.input.send_text(tab, "/ban bob", force_twitch_only=True)
    assert win.send.calls == [("/ban bob", True, False)]


async def test_search_snapshot_includes_disabled_rows(win):
    """Grayed-out rows stay in the Ctrl+F snapshot."""
    tab = win.notebook.tabs[0]
    msg = _tw_msg()
    tab.add_message(msg)
    tab._flush()
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    tab._flush()
    win.popups.on_search_requested(tab, "", False)
    popup = win.popups.search
    assert popup is not None
    snapshot = [m for _, m in popup._entries]
    assert msg in snapshot and msg.flags & MessageFlags.DISABLED
    popup.close()


# -- timer semantics (verification pass: coarse timers fire early) --------------------


async def test_timeout_expiry_fires_early_still_ungrays(win, monkeypatch):
    """A timer that fires a little early still un-grays: the armed deadline decides, not the clock."""
    fired: list = []
    monkeypatch.setattr(
        "chattersyn.ui.main_window.QTimer.singleShot",
        lambda ms, *args: fired.append(args[-1]))
    clock = {"now": 0.0}
    monkeypatch.setattr(
        "chattersyn.services.moderation.time.monotonic", lambda: clock["now"])
    tab = win.notebook.tabs[0]
    tab.add_message(_tw_msg())
    tab._flush()
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    assert len(fired) == 1
    fired[0]()  # clock still at 0: BEFORE the 600 s deadline
    rows = [m for m in tab.view.message_model.all_messages() if m.author is not None]
    assert not any(m.flags & MessageFlags.DISABLED for m in rows)


async def test_timeout_expiry_skipped_when_newer_timeout_active(win, monkeypatch):
    """A re-timeout replaces the deadline: the old timer fires but leaves the rows gray."""
    fired: list = []
    monkeypatch.setattr(
        "chattersyn.ui.main_window.QTimer.singleShot",
        lambda ms, *args: fired.append(args[-1]))
    clock = {"now": 0.0}
    monkeypatch.setattr(
        "chattersyn.services.moderation.time.monotonic", lambda: clock["now"])
    tab = win.notebook.tabs[0]
    tab.add_message(_tw_msg())
    tab._flush()
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    clock["now"] = 60.0
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=1200))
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
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    assert len(fired) == 1
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=0))
    assert len(fired) == 1


async def test_timeout_expiry_ungrays_when_entry_pruned_before_fire(win, monkeypatch):
    """An expired entry pruned before its timer fires still un-grays its rows."""
    fired: list = []
    monkeypatch.setattr(
        "chattersyn.ui.main_window.QTimer.singleShot",
        lambda ms, *args: fired.append(args[-1]))
    clock = {"now": 0.0}
    monkeypatch.setattr(
        "chattersyn.services.moderation.time.monotonic", lambda: clock["now"])
    tab = win.notebook.tabs[0]
    tab.add_message(_tw_msg())
    tab._flush()
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    assert len(fired) == 1
    clock["now"] = 700.0
    win.moderation.state.disabled_logins("redcyberdragon29")  # prunes the expired entry
    fired[0]()
    rows = [m for m in tab.view.message_model.all_messages() if m.author is not None]
    assert not any(m.flags & MessageFlags.DISABLED for m in rows)


async def test_clearchat_full_clear_breaks_stack(win):
    """After a full clear, a later timeout of the same user doesn't fold onto the row above the clear."""
    tab = win.notebook.tabs[0]
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user=None))
    win.router.on_bridge_event(ClearChat(channel="redcyberdragon29", user="Bob", duration=600))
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

    win.youtube = FakeYt()
    monkeypatch.setattr("chattersyn.ui.moderation_controller.IDENTITY_RETRY_SECONDS", 0)
    await win.moderation.retry_identity()
    assert win.youtube.calls == 2  # first failed, second resolved


async def test_identity_retry_stops_when_signed_out(win):
    class FakeYt:
        tokens = None

        async def load_identity(self):
            raise AssertionError("must not run without tokens")

    win.youtube = FakeYt()
    await win.moderation.retry_identity()  # loop never entered


async def test_youtube_live_unknown_identity_schedules_retry(win, monkeypatch):
    """LIVE with an unknown identity starts one retry per 300 s, never while a retry loop runs."""
    captured: list = []
    state = {"done": False}

    def fake_ensure(coro):
        captured.append(coro)
        return types.SimpleNamespace(done=lambda: state["done"])

    monkeypatch.setattr(asyncio, "ensure_future", fake_ensure)
    clock = {"now": 1000.0}
    monkeypatch.setattr(
        "chattersyn.ui.moderation_controller.time.monotonic", lambda: clock["now"])
    tab = win.notebook.tabs[0]
    win.youtube = types.SimpleNamespace(
        self_channel_id=lambda: "",
        owns_channel=lambda cid: False,
        tokens="tok")
    event = YoutubeState(
        watch_key=tab.tab_key, state=WatchState.LIVE,
        live_chat_id="lc1", channel_id="UCother", title="t")
    win.router.on_youtube_state(event)
    assert len(captured) == 1
    win.router.on_youtube_state(event)  # throttled by the 300 s window
    assert len(captured) == 1
    clock["now"] = 1500
    win.router.on_youtube_state(event)  # window open but a loop is in flight
    assert len(captured) == 1
    state["done"] = True
    win.router.on_youtube_state(event)
    assert len(captured) == 2
    for coro in captured:  # never scheduled: close them so none is left un-awaited
        coro.close()


# -- YouTube lifecycle (verification pass: UNAVAILABLE orphaned ownership) -------------


async def test_youtube_unavailable_forgets_live_chat(win):
    tab = win.notebook.tabs[0]
    tab.youtube_live_chat_id = "lc1"
    win.moderation.state.set_youtube_owner("lc1", True)
    win.moderation.state.remember_youtube_ban("lc1", "UCbad", "ban-1")
    win.router.on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.UNAVAILABLE, detail="ended"))
    assert tab.youtube_live_chat_id == ""
    assert not win.moderation.state.has_youtube_rights("lc1")
    assert win.moderation.state.youtube_ban_id("lc1", "UCbad") is None


async def test_youtube_not_found_forgets_stale_live_chat(win):
    """NOT_FOUND on a re-resolve drops the dead chat id, so no mod actions target an ended chat."""
    tab = win.notebook.tabs[0]
    tab.youtube_live_chat_id = "lc1"
    win.moderation.state.set_youtube_owner("lc1", True)
    win.router.on_youtube_state(YoutubeState(
        watch_key=tab.tab_key, state=WatchState.NOT_FOUND))
    assert tab.youtube_live_chat_id == ""
    assert not win.moderation.state.has_youtube_rights("lc1")


# -- usercard without a channel id ------------------------------------------------------


async def test_usercard_youtube_delete_without_user_id_hides_by_login(win):
    """A /usercard card without a channel id: /delete hides locally by login."""
    tab = win.notebook.tabs[0]
    tab.youtube_live_chat_id = "lc1"
    tab.add_message(Message.text(Platform.YOUTUBE, "lc1", Author("Bad", login="bad"), "spam"))
    tab._flush()
    win.usercards.on_usercard_action(
        tab, UsercardTarget(Platform.YOUTUBE, "bad", "Bad"), "/delete bad")
    tab._flush()
    rows = [m for m in tab.view.message_model.all_messages() if m.author is not None]
    assert rows and all(m.flags & MessageFlags.DISABLED for m in rows)
    assert "hid Bad" in _system_rows(win)[-1].plain


async def test_usercard_youtube_ban_without_user_id_skips(win):
    """A server action without the channel id shows the note and calls no API."""
    tab = win.notebook.tabs[0]
    tab.youtube_live_chat_id = "lc1"
    win.youtube = types.SimpleNamespace(api=_FakeYtApi())
    win.usercards.on_usercard_action(
        tab, UsercardTarget(Platform.YOUTUBE, "bad", "Bad"), "/ban bad")
    tab._flush()
    assert "no channel id recorded" in _system_rows(win)[-1].plain


async def test_usercard_delete_uses_rows_chat_id_after_clear(win):
    """After the tab's chat id is cleared, a card's /delete uses the chat id of the row it came from."""
    tab = win.notebook.tabs[0]
    tab.add_message(Message.text(
        Platform.YOUTUBE, "lc1", Author("Bad", login="bad"), "spam"))
    tab._flush()
    target = UsercardTarget(Platform.YOUTUBE, "bad", "Bad", channel_id="lc1")
    tab.youtube_live_chat_id = ""  # chat id cleared while the card was open
    win.usercards.on_usercard_action(tab, target, "/delete bad")
    tab._flush()
    rows = [m for m in tab.view.message_model.all_messages() if m.author is not None]
    assert rows and all(m.flags & MessageFlags.DISABLED for m in rows)
    assert "hid Bad" in _system_rows(win)[-1].plain


# -- ROOMSTATE replay + auth status -----------------------------------------------------


async def test_roomstate_label_replayed_on_new_tab(win):
    win.router.on_bridge_event(RoomState(channel="redcyberdragon29", state={"slow": 30, "subs_only": True}))
    assert not win.notebook.tabs[0].header._modes_label.isHidden()
    tab2 = win.add_tab("redcyberdragon29", None)
    win.feeds[-1].stop()
    assert not tab2.header._modes_label.isHidden()
    assert "slow 30s" in tab2.header._modes_label.text()


async def test_roomstate_cache_dropped_when_last_tab_closes(win):
    """Closing a channel's last tab drops its ROOMSTATE cache, so a re-join never replays a stale label."""
    win.router.on_bridge_event(RoomState(channel="redcyberdragon29", state={"slow": 30}))
    assert win.router.roomstate_text.get("redcyberdragon29")
    win.notebook.close_tab(0)
    assert "redcyberdragon29" not in win.router.roomstate_text


async def test_twitch_auth_failed_reconnect_claims_no_connection(win, monkeypatch):
    """reconnect() False: the connection wasn't swapped, so no status says connected."""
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

    win.twitch = FakeTwitch()
    monkeypatch.setattr(
        "chattersyn.ui.account_controller.QDesktopServices",
        types.SimpleNamespace(openUrl=lambda u: None))
    await win.accounts.run_twitch_auth()
    assert win.statusBar().currentMessage() not in ("Twitch account connected", "twitch authenticated")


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

    win.twitch = FakeTwitch()
    monkeypatch.setattr(
        "chattersyn.ui.account_controller.QDesktopServices",
        types.SimpleNamespace(openUrl=lambda u: None))
    await win.accounts.run_twitch_auth()
    assert win.statusBar().currentMessage() == "Twitch account connected"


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
    win.twitch = _fake_twitch(helix)
    win.commands = CommandController(win.settings)  # demo mode has none
    sent = []
    monkeypatch.setattr(win.input, "send_text", lambda *a, **k: sent.append(a))
    tab = win.notebook.tabs[0]
    win.input.run_command(tab, "/timeout bob 10m spam")
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert sent == []  # never posted to chat as text
    assert helix.calls == [("ban", ("100", "999", "200"), {"duration": 600, "reason": "spam"})]


async def test_twitch_unban_adds_confirmation_row(win):
    helix = _FakeHelix()
    win.twitch = _fake_twitch(helix)
    tab = win.notebook.tabs[0]
    await win.input.twitch_mod(tab, ModAction("unban", "bob"))
    tab._flush()
    assert helix.calls == [("unban", ("100", "999", "200"))]
    assert _system_rows(win)[-1].plain == "You removed the ban/timeout on bob."


async def test_twitch_ban_without_scope_asks_to_reconnect(win):
    helix = _FakeHelix()
    win.twitch = _fake_twitch(helix, scopes=("chat:read", "chat:edit"))
    tab = win.notebook.tabs[0]
    await win.input.twitch_mod(tab, ModAction("ban", "bob"))
    tab._flush()
    assert helix.calls == []
    assert _system_rows(win)[-1].plain == (
        "ChatterSyn needs more Twitch permission for /ban. Grant permission")


async def test_twitch_ban_failure_and_unknown_user_reported(win):
    win.twitch = _fake_twitch(_FakeHelix(fail=RuntimeError("already banned")))
    tab = win.notebook.tabs[0]
    await win.input.twitch_mod(tab, ModAction("ban", "bob"))
    await win.input.twitch_mod(tab, ModAction("ban", "ghost", duration=60))
    tab._flush()
    assert [m.plain for m in _system_rows(win)[-2:]] == [
        "Twitch ban failed: already banned",
        "No Twitch user named ghost — timeout not sent."]


def _yt_target(msg):
    return UsercardTarget(Platform.YOUTUBE, msg.author.login, msg.author.name,
                          user_id=msg.author.user_id, channel_id=msg.channel_id)


# -- user card custom actions -------------------------------------------------------


def _with_actions(win, monkeypatch, actions):
    real_get = win.settings.get
    monkeypatch.setattr(win.settings, "get", lambda key, default=None: (
        actions if key == "moderation_actions" else real_get(key, default)))


async def test_usercard_custom_actions_expand_message_placeholders(win, monkeypatch):
    """Card actions get every placeholder; {msg.*} comes from the row the card was opened from."""
    _with_actions(win, monkeypatch, [
        {"name": "Purge", "template": "/timeout {user.login} 1"},
        {"name": "Delete msg", "template": "/delete {msg.id}"},
        {"name": "Quote", "template": "/announce {user.name} said: {msg.text} in {channel.name}"},
    ])
    tab = win.notebook.tabs[0]
    msg = _tw_msg()
    target = UsercardTarget(Platform.TWITCH, "bob", "Bob")
    actions = win.usercards.usercard_custom_actions(tab, msg, target)
    assert actions == [
        {"name": "Purge", "template": "/timeout bob 1"},
        {"name": "Delete msg", "template": f"/delete {msg.id}"},
        {"name": "Quote", "template": "/announce Bob said: hello in redcyberdragon29"},
    ]


async def test_usercard_drops_message_actions_without_targets_message(win, monkeypatch):
    """A card with no message of its own (an @mention, /usercard) leaves out the {msg.*} actions."""
    _with_actions(win, monkeypatch, [
        {"name": "Purge", "template": "/timeout {user.login} 1"},
        {"name": "Delete msg", "template": "/delete {msg.id}"},
    ])
    tab = win.notebook.tabs[0]
    target = UsercardTarget(Platform.TWITCH, "bob", "Bob")
    mention_row = _tw_msg(login="alice", name="Alice")  # Alice's row mentioning Bob
    assert win.usercards.usercard_custom_actions(tab, mention_row, target) == [
        {"name": "Purge", "template": "/timeout bob 1"}]
    synthetic = _tw_msg()
    synthetic.extra["synthetic"] = True
    assert [a["name"] for a in win.usercards.usercard_custom_actions(tab, synthetic, target)] == ["Purge"]


# -- own messages (OMI-6) ------------------------------------------------------------


async def test_mod_delete_marks_own_row(win):
    """OMI-6: once the own row holds Twitch's id, a CLEARMSG for it greys it out."""
    tab = win.notebook.tabs[0]
    own = Message.text(Platform.TWITCH, "redcyberdragon29",
                       Author(name="Me", login="me"), "hello", id="optimistic-1")
    tab.add_message(own)
    tab._flush()
    own.id = "abc-1"  # what TwitchIrc does when USERSTATE answers
    win.router.on_bridge_event(ClearMsg(channel="redcyberdragon29", target_msg_id="abc-1", login="me"))
    assert own.flags & MessageFlags.DELETED


# -- Hidden messages stay off chat, the OBS page, the feed and highlights, but not the ---
# chat log (chat-safety): AVF-1, AVF-116, AVF-117, AVF-118, AVF-19, AVF-20, AVF-21,
# AVF-22.


BOB = IgnoredPerson(Platform.TWITCH, "123", "bob")


@pytest.fixture
async def two_tab_win(make_window):
    """Two Twitch tabs: chan and other."""
    return make_window([{"twitch_channel": "chan"}, {"twitch_channel": "other"}])


_n = 0


def _chat(channel="chan", plain="hi there", user_id="123", login="bob", extra=None):
    global _n
    _n += 1
    return Message(id=f"m{_n}", platform=Platform.TWITCH, channel_id=channel,
                   ts=dt.datetime(2026, 12, 21, 9, 0, _n % 60),
                   author=Author(name=login, login=login, user_id=user_id),
                   plain=plain, extra=extra or {})


def _event(kind, channel="chan", user_id="123", login="bob"):
    return _chat(channel, f"{login} {kind}", user_id, login,
                 extra={"eventsub": kind, "feed_text": kind, "sub_type": f"channel.{kind}"})


def _ignore(two_tab_win, person=BOB):
    two_tab_win.moderation.safety.ignore(person)
    two_tab_win.moderation.apply_ignore(person)


def _feed(two_tab_win, channel="chan"):
    return [(e.login, e.text) for e in two_tab_win.dashboard.feed.entries(channel)]


async def test_ignore_hides_in_every_tab_AVF_1(two_tab_win):
    """AVF-1: bob's messages leave both tabs at once; his later ones don't show."""
    chan, other = two_tab_win.notebook.tabs
    two_tab_win.router.on_bridge_message(_chat("chan", "bob in chan"))
    two_tab_win.router.on_bridge_message(_chat("other", "bob in other"))
    two_tab_win.router.on_bridge_message(_chat("chan", "ann here", user_id="9", login="ann"))
    assert "bob in chan" in texts(chan) and "bob in other" in texts(other)
    _ignore(two_tab_win)
    assert "bob in chan" not in texts(chan) and "ann here" in texts(chan)
    assert "bob in other" not in texts(other)
    two_tab_win.router.on_bridge_message(_chat("chan", "bob again"))
    assert "bob again" not in texts(chan)


async def test_ignore_removes_from_obs_page_AVF_116(two_tab_win):
    """AVF-116: bob's message already on the OBS page leaves it."""
    tab = two_tab_win.notebook.tabs[0]
    shown, removed = [], []
    two_tab_win.overlay.bridge = OverlayBridge(tab.message_model, shown.append, removed.append)
    try:
        two_tab_win.router.on_bridge_message(_chat("chan", "bob on stream"))
        two_tab_win.router.on_bridge_message(_chat("chan", "ann on stream", user_id="9", login="ann"))
        tab.message_model.flush()
        bob_id = next(e["id"] for e in shown if "bob on stream" in str(e))
        _ignore(two_tab_win)
        assert removed == [[bob_id]]
    finally:
        two_tab_win.overlay.bridge.detach()
        two_tab_win.overlay.bridge = None


async def test_ignore_removes_feed_entry_AVF_117(two_tab_win):
    """AVF-117: the Activity feed no longer shows bob's follow."""
    two_tab_win.router.on_bridge_message(_event("follow"))
    two_tab_win.router.on_bridge_message(_event("follow", user_id="9", login="ann"))
    assert ("bob", "follow") in _feed(two_tab_win)
    _ignore(two_tab_win)
    assert _feed(two_tab_win) == [("ann", "follow")]


async def test_moderation_row_stays_AVF_118(two_tab_win):
    """AVF-118: the row saying bob was timed out stays after ignoring bob."""
    tab = two_tab_win.notebook.tabs[0]
    two_tab_win.router.on_bridge_message(_chat("chan", "bob says"))
    tab.message_model.flush()
    two_tab_win.router.on_bridge_event(ClearChat(channel="chan", user="bob", duration=60))
    _ignore(two_tab_win)
    assert texts(tab) == ["bob was timed out for 60s."]


async def test_ignored_message_not_on_obs_page_AVF_19(two_tab_win):
    """AVF-19: an ignored person's new message never reaches the OBS page."""
    _ignore(two_tab_win)
    tab = two_tab_win.notebook.tabs[0]
    shown = []
    two_tab_win.overlay.bridge = OverlayBridge(tab.message_model, shown.append, lambda ids: None)
    try:
        two_tab_win.router.on_bridge_message(_chat("chan", "bob on stream"))
        tab.message_model.flush()
        assert shown == []
    finally:
        two_tab_win.overlay.bridge.detach()
        two_tab_win.overlay.bridge = None


async def test_ignored_mention_no_highlight_AVF_20(two_tab_win, monkeypatch):
    """AVF-20: an ignored person's mention makes no highlight, mention or sound."""
    _ignore(two_tab_win)
    highlights = HighlightController(two_tab_win.settings)
    highlights.set_identity_provider(lambda: Author(name="me", login="me", user_id="1"))
    highlights.set_skip(two_tab_win.moderation.skip_predicate())
    sounds = []
    monkeypatch.setattr(highlights, "_play_sound", lambda: sounds.append(1))
    highlights.start(None)
    try:
        ignored = _chat("chan", "hey me, look")
        bridge.message.emit(ignored)
        control = _chat("chan", "hey me too", user_id="9", login="ann")
        bridge.message.emit(control)
    finally:
        highlights.stop()
    assert highlights.messages() == [control]  # the control mention did highlight
    assert not ignored.flags & ignored.flags.HIGHLIGHTED


async def test_ignored_message_still_logged_AVF_21(two_tab_win, tmp_path):
    """AVF-21: an ignored person's message is still in the channel's chat log."""
    logger = ChatLogger(Settings({"logging": {"path": str(tmp_path / "logs")}}))
    logger._today = lambda: "2026-12-21"
    logger.start()
    _ignore(two_tab_win)
    try:
        bridge.message.emit(_chat("chan", "logged anyway"))
    finally:
        await logger.stop()
    assert "bob: logged anyway" in (tmp_path / "logs" / "twitch-chan" / "2026-12-21.log"
                                    ).read_text(encoding="utf-8")
    assert "logged anyway" not in texts(two_tab_win.notebook.tabs[0])


async def test_ignored_redemption_nowhere_AVF_22(two_tab_win):
    """AVF-22: an ignored person's redemption shows neither in chat nor in the feed."""
    _ignore(two_tab_win)
    two_tab_win.router.on_bridge_message(_event("redemption"))
    assert "bob redemption" not in texts(two_tab_win.notebook.tabs[0])
    assert _feed(two_tab_win) == []


async def test_hidden_word_row_hidden_but_own_shows(two_tab_win, monkeypatch):
    """A hidden word hides another person's message; the user's own still shows (AVF-18)."""
    two_tab_win.moderation.safety.set_hidden_words(["darn"])
    me = Author(name="me", login="me", user_id="1")
    monkeypatch.setattr(two_tab_win.moderation, "_own_author",
                        lambda platform: me if platform is Platform.TWITCH else None)
    two_tab_win.router.on_bridge_message(_chat("chan", "oh darn", user_id="9", login="ann"))
    two_tab_win.router.on_bridge_message(_chat("chan", "darn it", user_id="1", login="me"))
    assert texts(two_tab_win.notebook.tabs[0]) == ["darn it"]


async def test_unignore_shows_only_new_messages_AVF_2(two_tab_win):
    """AVF-2: After Unignore, bob's new messages show; the ones hidden while ignored don't come back."""
    from chattersyn.ui.usercard import UsercardTarget
    tab = two_tab_win.notebook.tabs[0]
    target = UsercardTarget(platform=Platform.TWITCH, login="bob", display_name="bob",
                            user_id="123", channel_id="chan")
    two_tab_win.router.on_bridge_message(_chat("chan", "before"))
    two_tab_win.moderation.ignore(target)
    assert two_tab_win.moderation.safety.is_ignored(Platform.TWITCH, "123")
    two_tab_win.router.on_bridge_message(_chat("chan", "while ignored"))
    two_tab_win.moderation.unignore(Platform.TWITCH, "123")
    assert not two_tab_win.moderation.safety.is_ignored(Platform.TWITCH, "123")
    two_tab_win.router.on_bridge_message(_chat("chan", "hi"))
    assert texts(tab) == ["hi"]


async def test_card_ignore_button_ignores(two_tab_win):
    """The card's Ignore and Unignore reach the controller from the window's card."""
    tab = two_tab_win.notebook.tabs[0]
    msg = _chat("chan", "click my name")
    two_tab_win.router.on_bridge_message(msg)
    tab.message_model.flush()
    two_tab_win.usercards.show_usercard(msg, "bob")
    popup = two_tab_win.usercards.popup
    from PySide6.QtWidgets import QPushButton
    next(b for b in popup.findChildren(QPushButton) if b.text() == "Ignore").click()
    assert two_tab_win.moderation.safety.is_ignored(Platform.TWITCH, "123")
    assert "click my name" not in texts(tab)
    next(b for b in popup.findChildren(QPushButton) if b.text() == "Unignore").click()
    assert not two_tab_win.moderation.safety.is_ignored(Platform.TWITCH, "123")
    popup.close()


async def test_remove_from_list_is_unignore_AVF_6(two_tab_win, monkeypatch):
    """AVF-6: Removing bob from "Ignored people" and pressing OK unignores him like the card's Unignore."""
    from PySide6.QtWidgets import QDialog

    from chattersyn.ui.settings_dialog import SettingsDialog
    _ignore(two_tab_win)
    calls = []
    real = two_tab_win.moderation.unignore
    monkeypatch.setattr(two_tab_win.moderation, "unignore",
                        lambda platform, user_id: (calls.append((platform, user_id)),
                                                   real(platform, user_id)))

    def remove_bob_and_ok(dialog):
        dialog.safety_page.ignored_list.setCurrentRow(0)
        dialog.safety_page.remove_ignored_button.click()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(SettingsDialog, "exec", remove_bob_and_ok)
    two_tab_win.open_settings("Safety")
    assert calls == [(Platform.TWITCH, "123")]
    assert not two_tab_win.moderation.safety.is_ignored(Platform.TWITCH, "123")


async def test_hidden_words_saved_on_ok(two_tab_win, monkeypatch):
    from PySide6.QtWidgets import QDialog

    from chattersyn.ui.settings_dialog import SettingsDialog

    def add_word_and_ok(dialog):
        dialog.safety_page.hidden_entry.setText("darn")
        dialog.safety_page.add_hidden_button.click()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(SettingsDialog, "exec", add_word_and_ok)
    two_tab_win.open_settings("Safety")
    assert two_tab_win.moderation.safety.hidden_words() == ["darn"]
    two_tab_win.router.on_bridge_message(_chat("chan", "oh darn", user_id="9", login="ann"))
    assert texts(two_tab_win.notebook.tabs[0]) == []


# -- blocking on Twitch (task 2.6) --------------------------------------------------------


import httpx  # noqa: E402

from chattersyn.services.twitch.auth import (  # noqa: E402
    BLOCKS_MANAGE_SCOPE,
    BLOCKS_READ_SCOPE,
)
from chattersyn.services.twitch.helix import HelixError  # noqa: E402


class _BlockHelix:
    def __init__(self, fail: Exception | None = None):
        self.calls: list[tuple[str, str]] = []
        self.fail = fail

    async def block_user(self, target_user_id):
        self.calls.append(("block", target_user_id))
        if self.fail:
            raise self.fail

    async def unblock_user(self, target_user_id):
        self.calls.append(("unblock", target_user_id))
        if self.fail:
            raise self.fail


def _signed_in(two_tab_win, helix, scopes=(BLOCKS_READ_SCOPE, BLOCKS_MANAGE_SCOPE), user_id="7"):
    two_tab_win.twitch = types.SimpleNamespace(
        helix=helix,
        tokens=types.SimpleNamespace(login="me", user_id=user_id,
                                     scopes=["chat:read", "chat:edit", *scopes]),
        self_author=lambda: Author(name="me", login="me", user_id=user_id))


def _card(user_id="123", login="bob", platform=Platform.TWITCH):
    return UsercardTarget(platform=platform, login=login, display_name=login,
                          user_id=user_id, channel_id="chan")


async def test_ignore_blocks_AVF_7(two_tab_win):
    """AVF-7: With the block permissions, ignoring bob blocks him on Twitch and remembers the account."""
    helix = _BlockHelix()
    _signed_in(two_tab_win, helix)
    try:
        two_tab_win.moderation.ignore(_card())
        await run_tasks()
        assert helix.calls == [("block", "123")]
        assert two_tab_win.moderation.safety.people() == [IgnoredPerson(Platform.TWITCH, "123", "bob", "7")]
    finally:
        two_tab_win.twitch = None


async def test_unignore_unblocks_AVF_8(two_tab_win):
    """AVF-8: unignoring bob then unblocks him on Twitch."""
    helix = _BlockHelix()
    _signed_in(two_tab_win, helix)
    try:
        two_tab_win.moderation.ignore(_card())
        await run_tasks()
        two_tab_win.moderation.unignore(Platform.TWITCH, "123")
        await run_tasks()
        assert helix.calls == [("block", "123"), ("unblock", "123")]
        assert not two_tab_win.moderation.safety.is_ignored(Platform.TWITCH, "123")
    finally:
        two_tab_win.twitch = None


async def test_no_block_without_block_permissions(two_tab_win):
    helix = _BlockHelix()
    _signed_in(two_tab_win, helix, scopes=())
    try:
        two_tab_win.moderation.ignore(_card())
        await run_tasks()
        assert helix.calls == []
        assert two_tab_win.moderation.safety.people() == [IgnoredPerson(Platform.TWITCH, "123", "bob")]
    finally:
        two_tab_win.twitch = None


async def test_youtube_ignore_sends_nothing_AVF_10(two_tab_win):
    """AVF-10: ignoring a YouTube chatter sends nothing anywhere."""
    helix = _BlockHelix()
    _signed_in(two_tab_win, helix)
    try:
        two_tab_win.moderation.ignore(_card("UCx", "spam", Platform.YOUTUBE))
        await run_tasks()
        assert helix.calls == []
        assert two_tab_win.moderation.safety.is_ignored(Platform.YOUTUBE, "UCx")
    finally:
        two_tab_win.twitch = None


async def test_block_failure_row_AVF_9(two_tab_win):
    """AVF-9: A block that can't reach Twitch leaves bob ignored locally, with a row in the current tab."""
    helix = _BlockHelix(fail=httpx.ConnectError("no route"))
    _signed_in(two_tab_win, helix)
    try:
        two_tab_win.moderation.ignore(_card())
        await run_tasks()
        assert two_tab_win.moderation.safety.people() == [IgnoredPerson(Platform.TWITCH, "123", "bob")]
        assert texts(two_tab_win.notebook.currentWidget())[-1] == "Couldn't block bob on Twitch: can't reach Twitch."
    finally:
        two_tab_win.twitch = None


async def test_block_refused_row_names_twitchs_reason(two_tab_win):
    helix = _BlockHelix(fail=HelixError("Invalid target_user_id", status=400))
    _signed_in(two_tab_win, helix)
    try:
        two_tab_win.moderation.ignore(_card())
        await run_tasks()
        assert texts(two_tab_win.notebook.currentWidget())[-1] == (
            "Couldn't block bob on Twitch: Invalid target_user_id.")
    finally:
        two_tab_win.twitch = None


STILL_BLOCKED = ("carol is still blocked on Twitch: unblock them on twitch.tv, or they'll "
                 "be ignored again when ChatterSyn next reads your block list.")


async def test_unignore_signed_out_row_AVF_119(two_tab_win):
    """AVF-119: unignoring carol while signed out; the tab says she is still blocked on Twitch."""
    two_tab_win.moderation.safety.ignore(IgnoredPerson(Platform.TWITCH, "55", "carol", blocked_for="7"))
    two_tab_win.moderation.unignore(Platform.TWITCH, "55")
    await run_tasks()
    assert not two_tab_win.moderation.safety.is_ignored(Platform.TWITCH, "55")
    assert texts(two_tab_win.notebook.currentWidget())[-1] == STILL_BLOCKED


async def test_unignore_other_account_or_failed_unblock_row(two_tab_win):
    helix = _BlockHelix()
    _signed_in(two_tab_win, helix, user_id="8")  # another account than the one she's blocked for
    try:
        two_tab_win.moderation.safety.ignore(IgnoredPerson(Platform.TWITCH, "55", "carol", blocked_for="7"))
        two_tab_win.moderation.unignore(Platform.TWITCH, "55")
        await run_tasks()
        assert helix.calls == [] and texts(two_tab_win.notebook.currentWidget())[-1] == STILL_BLOCKED
        _signed_in(two_tab_win, _BlockHelix(fail=httpx.ConnectError("x")), user_id="7")
        two_tab_win.moderation.safety.ignore(IgnoredPerson(Platform.TWITCH, "55", "carol", blocked_for="7"))
        two_tab_win.moderation.unignore(Platform.TWITCH, "55")
        await run_tasks()
        assert not two_tab_win.moderation.safety.is_ignored(Platform.TWITCH, "55")
        assert texts(two_tab_win.notebook.currentWidget()).count(STILL_BLOCKED) == 2
    finally:
        two_tab_win.twitch = None


# -- Twitch's block list (task 2.7) ----------------------------------------------------


class _ListHelix(_BlockHelix):
    def __init__(self, rows=(), fail=None, gate=None):
        super().__init__()
        self.rows = [{"user_id": uid, "user_login": login, "display_name": login}
                     for uid, login in rows]
        self.read_fail = fail
        self.gate = gate
        self.reads: list[str] = []

    async def blocked_users(self, broadcaster_id):
        self.reads.append(broadcaster_id)
        if self.gate is not None:
            await self.gate.wait()
        if self.read_fail:
            raise self.read_fail
        return list(self.rows)


async def test_blocked_on_twitch_tv_ignored_AVF_11(two_tab_win):
    """AVF-11: carol, blocked on twitch.tv, is ignored for this account and listed under Safety."""
    helix = _ListHelix([("55", "carol")])
    _signed_in(two_tab_win, helix)
    try:
        await two_tab_win.moderation.sync_block_list()
        assert helix.reads == ["7"]
        assert two_tab_win.moderation.safety.people() == [IgnoredPerson(Platform.TWITCH, "55", "carol", "7")]
        two_tab_win.router.on_bridge_message(_chat("chan", "carol here", user_id="55", login="carol"))
        assert "carol here" not in texts(two_tab_win.notebook.tabs[0])
        assert helix.calls == []  # mirroring never blocks or unblocks
    finally:
        two_tab_win.twitch = None


async def test_unblocked_on_twitch_tv_AVF_12(two_tab_win):
    """AVF-12: carol came from the block list and is gone from it: no longer ignored."""
    two_tab_win.moderation.safety.ignore(IgnoredPerson(Platform.TWITCH, "55", "carol", blocked_for="7"))
    _signed_in(two_tab_win, _ListHelix([]))
    try:
        await two_tab_win.moderation.sync_block_list()
        assert two_tab_win.moderation.safety.people() == []
    finally:
        two_tab_win.twitch = None


async def test_failed_read_changes_nothing_AVF_121(two_tab_win):
    """AVF-121: a block-list read that fails leaves the ignore list as it was."""
    before = [IgnoredPerson(Platform.TWITCH, "55", "carol", blocked_for="7")]
    two_tab_win.moderation.safety.ignore(before[0])
    for error in (httpx.ConnectError("down"), HelixError("nope", status=500)):
        _signed_in(two_tab_win, _ListHelix(fail=error))
        try:
            await two_tab_win.moderation.sync_block_list()
            assert two_tab_win.moderation.safety.people() == before
        finally:
            two_tab_win.twitch = None


async def test_no_read_without_the_read_permission(two_tab_win):
    helix = _ListHelix([("55", "carol")])
    _signed_in(two_tab_win, helix, scopes=())
    try:
        await two_tab_win.moderation.sync_block_list()
        assert helix.reads == [] and two_tab_win.moderation.safety.people() == []
    finally:
        two_tab_win.twitch = None


async def test_earlier_ignore_stays_local_AVF_13(two_tab_win):
    """AVF-13: dave, ignored while signed out, stays a local ignore after sign-in, not blocked."""
    dave = IgnoredPerson(Platform.TWITCH, "66", "dave")
    two_tab_win.moderation.safety.ignore(dave)
    helix = _ListHelix([])
    _signed_in(two_tab_win, helix)
    try:
        await two_tab_win.moderation.sync_block_list()
        await run_tasks()
        assert two_tab_win.moderation.safety.people() == [dave]
        assert helix.calls == []
    finally:
        two_tab_win.twitch = None


async def test_other_account_stays_AVF_120(two_tab_win):
    """AVF-120: carol, blocked for account A, stays ignored when account B's block list lacks her."""
    carol = IgnoredPerson(Platform.TWITCH, "55", "carol", blocked_for="A")
    two_tab_win.moderation.safety.ignore(carol)
    _signed_in(two_tab_win, _ListHelix([]), user_id="B")
    try:
        await two_tab_win.moderation.sync_block_list()
        assert two_tab_win.moderation.safety.people() == [carol]
    finally:
        two_tab_win.twitch = None


async def test_ignore_during_read_wins(two_tab_win):
    """An ignore or unignore made while the block list is read isn't undone by its older answer."""
    two_tab_win.moderation.safety.ignore(IgnoredPerson(Platform.TWITCH, "55", "carol", blocked_for="7"))
    gate = asyncio.Event()
    helix = _ListHelix([("55", "carol")], gate=gate)  # the list still has carol
    _signed_in(two_tab_win, helix)
    try:
        read = asyncio.ensure_future(two_tab_win.moderation.sync_block_list())
        await asyncio.sleep(0)
        two_tab_win.moderation.unignore(Platform.TWITCH, "55")  # unblocks carol
        two_tab_win.moderation.ignore(_card("123", "bob"))  # blocks bob
        await run_tasks()
        helix.rows = [{"user_id": "55", "user_login": "carol", "display_name": "carol"}]
        gate.set()
        await read
        assert not two_tab_win.moderation.safety.is_ignored(Platform.TWITCH, "55")  # not re-ignored
        assert two_tab_win.moderation.safety.is_ignored(Platform.TWITCH, "123")  # not unignored
    finally:
        two_tab_win.twitch = None


class _SlowBlockHelix(_ListHelix):
    """Block and unblock wait for `block_gate`."""

    def __init__(self, rows=(), gate=None, block_gate=None):
        super().__init__(rows, gate=gate)
        self.block_gate = block_gate

    async def block_user(self, target_user_id):
        await self.block_gate.wait()
        await super().block_user(target_user_id)

    async def unblock_user(self, target_user_id):
        await self.block_gate.wait()
        await super().unblock_user(target_user_id)


async def test_read_started_after_ignore_keeps_it(two_tab_win):
    """A read that starts during an ignore's block answers with the old list; the ignore stays."""
    read_gate, block_gate = asyncio.Event(), asyncio.Event()
    helix = _SlowBlockHelix([], gate=read_gate, block_gate=block_gate)
    _signed_in(two_tab_win, helix)
    try:
        two_tab_win.moderation.ignore(_card("123", "bob"))  # block_user waits
        read = asyncio.ensure_future(two_tab_win.moderation.sync_block_list())
        await asyncio.sleep(0)
        block_gate.set()  # the block finishes: bob is now blocked for this account
        for _ in range(5):
            await asyncio.sleep(0)
        read_gate.set()  # the read answers with the old list, without bob
        await read
        await run_tasks()
        assert two_tab_win.moderation.safety.is_ignored(Platform.TWITCH, "123")
    finally:
        two_tab_win.twitch = None


async def test_read_during_unblock_keeps_the_unignore(two_tab_win):
    """A read that answers before an unblock is done still lists the person; they stay unignored."""
    two_tab_win.moderation.safety.ignore(IgnoredPerson(Platform.TWITCH, "55", "carol", blocked_for="7"))
    block_gate = asyncio.Event()
    helix = _SlowBlockHelix([("55", "carol")], block_gate=block_gate)
    _signed_in(two_tab_win, helix)
    try:
        two_tab_win.moderation.unignore(Platform.TWITCH, "55")  # unblock_user waits
        await two_tab_win.moderation.sync_block_list()  # the list still has carol
        assert not two_tab_win.moderation.safety.is_ignored(Platform.TWITCH, "55")
        block_gate.set()
        await run_tasks()
        assert not two_tab_win.moderation.safety.is_ignored(Platform.TWITCH, "55")
    finally:
        two_tab_win.twitch = None


async def test_block_list_read_after_sign_in(two_tab_win, monkeypatch):
    """The list is read after a Twitch sign-in or grant succeeds."""
    reads = []

    async def fake_sync():
        reads.append(two_tab_win)

    monkeypatch.setattr(two_tab_win.moderation, "sync_block_list", fake_sync)

    class _Auth:
        async def begin_flow(self, scopes):
            return "https://id.twitch.tv/auth"

        async def wait_for_code(self):
            return object()

    async def reconnect():
        return True

    monkeypatch.setattr("chattersyn.ui.account_controller.QDesktopServices",
                        types.SimpleNamespace(openUrl=lambda url: None))
    two_tab_win.twitch = types.SimpleNamespace(auth=_Auth(), reconnect=reconnect, tokens=None,
                                        helix=None, self_author=lambda: None)
    try:
        await two_tab_win.accounts.run_twitch_auth(["chat:read"])
        await run_tasks()
        assert reads == [two_tab_win]
    finally:
        two_tab_win.twitch = None


# -- asking for and granting the block permissions (task 2.8) -----------------------

from chattersyn.models import TextRun  # noqa: E402
from chattersyn.services.twitch import auth as twitch_auth  # noqa: E402
from chattersyn.ui import account_controller  # noqa: E402

GRANT_ROW = "Blocking bob on Twitch too needs a new Twitch permission. Grant permission"


def _current_rows(two_tab_win):
    tab = two_tab_win.notebook.currentWidget()
    tab.message_model.flush()
    return tab.message_model.all_messages()


def _link(msg):
    return next(run.link for run in msg.runs if isinstance(run, TextRun) and run.link)


async def test_ignore_without_permission_adds_grant_row_AVF_14(two_tab_win):
    """AVF-14: an older sign-in ignores bob: his messages go and the tab offers the permission."""
    _signed_in(two_tab_win, _BlockHelix(), scopes=())
    try:
        two_tab_win.router.on_bridge_message(_chat("chan", "bob talks"))
        two_tab_win.moderation.ignore(_card())
        assert "bob talks" not in texts(two_tab_win.notebook.tabs[0])
        row = _current_rows(two_tab_win)[-1]
        assert row.plain == GRANT_ROW
        assert [r.text for r in row.runs if isinstance(r, TextRun) and r.link] == [
            "Grant permission"]
        assert account_controller.parse_grant_link(_link(row)) == (
            "block", twitch_auth.BLOCKS_MANAGE_SCOPE)
        assert account_controller.grant_target(_link(row)) == ("123", "bob")
    finally:
        two_tab_win.twitch = None


async def test_signed_out_ignore_adds_no_row(two_tab_win):
    two_tab_win.moderation.ignore(_card())
    assert _current_rows(two_tab_win) == []


async def test_nobody_else_is_asked_AVF_15(two_tab_win, monkeypatch):
    """AVF-15: An older sign-in that ignores nobody is never asked for a permission or a new sign-in."""
    asked = []
    monkeypatch.setattr(account_controller, "choose_level", lambda parent: asked.append(1))
    _signed_in(two_tab_win, _ListHelix([("55", "carol")]), scopes=())
    try:
        await two_tab_win.moderation.sync_block_list()
        two_tab_win.router.on_bridge_message(_chat("chan", "hello", user_id="9", login="ann"))
        rows = [m.plain for tab in two_tab_win.notebook.tabs for m in (tab.message_model.flush(),
                tab.message_model.all_messages())[1]]
        assert not any("ermission" in row or "sign in" in row for row in rows)
        assert asked == []
    finally:
        two_tab_win.twitch = None


class _GrantAuth:
    def __init__(self, tokens):
        self.tokens = tokens
        self.asked: list[list[str]] = []

    async def begin_flow(self, scopes):
        self.asked.append(list(scopes))
        return "https://id.twitch.tv/auth"

    async def wait_for_code(self):
        return self.tokens


def _grant_service(two_tab_win, monkeypatch, *, tokens, helix):
    monkeypatch.setattr("chattersyn.ui.account_controller.QDesktopServices",
                        types.SimpleNamespace(openUrl=lambda url: None))

    async def reconnect():
        return True

    _signed_in(two_tab_win, helix)
    two_tab_win.twitch.auth = _GrantAuth(tokens)
    two_tab_win.twitch.reconnect = reconnect
    return two_tab_win.twitch


async def test_declined_grant_clears_status_AVF_71(two_tab_win, monkeypatch):
    """AVF-71: After a declined grant the status bar no longer says to finish signing in."""
    _grant_service(two_tab_win, monkeypatch, tokens=None, helix=_BlockHelix())
    try:
        await two_tab_win.accounts.run_twitch_auth(["chat:read"], grant=(two_tab_win.notebook.tabs[0], "block"),
                                   block_target=("123", "bob"))
        assert two_tab_win.statusBar().currentMessage() != "Complete Twitch sign-in in your browser…"
    finally:
        two_tab_win.twitch = None


async def test_block_grant_asks_chat_level_AVF_72(two_tab_win, monkeypatch):
    """AVF-72: The block row's Grant permission asks for the Chat level plus the saved login's scopes."""
    started = []

    async def fake_auth(scopes=None, grant=None, from_dashboard=False, block_target=None):
        started.append((scopes, grant[1] if grant else None, block_target))

    old = ["chat:read", "chat:edit", "moderator:manage:banned_users"]
    _signed_in(two_tab_win, _BlockHelix(), scopes=())
    two_tab_win.twitch.tokens.scopes = list(old)
    monkeypatch.setattr(two_tab_win.accounts, "run_twitch_auth", fake_auth)
    try:
        row = account_controller.block_grant_row(Platform.TWITCH, "chan", "123", "bob")
        two_tab_win.accounts.on_internal_link(two_tab_win.notebook.tabs[0], _link(row))
        await run_tasks()
        assert started == [([*twitch_auth.LEVELS["chat"], "moderator:manage:banned_users"],
                            "block", ("123", "bob"))]
    finally:
        two_tab_win.twitch = None


async def test_grant_blocks_and_says_so_AVF_73(two_tab_win, monkeypatch):
    """AVF-73: approving the grant from the ignore row blocks bob and says so."""
    helix = _BlockHelix()
    _grant_service(two_tab_win, monkeypatch, tokens=object(), helix=helix)
    two_tab_win.moderation.safety.ignore(IgnoredPerson(Platform.TWITCH, "123", "bob"))
    try:
        await two_tab_win.accounts.run_twitch_auth(twitch_auth.LEVELS["chat"], grant=(two_tab_win.notebook.tabs[0], "block"),
                                   block_target=("123", "bob"))
        await run_tasks()
        assert ("block", "123") in helix.calls
        assert two_tab_win.moderation.safety.people() == [IgnoredPerson(Platform.TWITCH, "123", "bob", "7")]
        assert texts(two_tab_win.notebook.tabs[0])[-1] == "Twitch permission granted — bob is blocked on Twitch too."
    finally:
        two_tab_win.twitch = None


async def test_grant_then_block_fails_AVF_122(two_tab_win, monkeypatch):
    """AVF-122: the grant works but the block fails: bob stays ignored in ChatterSyn."""
    helix = _BlockHelix(fail=httpx.ConnectError("down"))
    _grant_service(two_tab_win, monkeypatch, tokens=object(), helix=helix)
    two_tab_win.moderation.safety.ignore(IgnoredPerson(Platform.TWITCH, "123", "bob"))
    try:
        await two_tab_win.accounts.run_twitch_auth(twitch_auth.LEVELS["chat"], grant=(two_tab_win.notebook.tabs[0], "block"),
                                   block_target=("123", "bob"))
        await run_tasks()
        assert two_tab_win.moderation.safety.people() == [IgnoredPerson(Platform.TWITCH, "123", "bob")]
        assert texts(two_tab_win.notebook.tabs[0])[-1] == (
            "Twitch permission granted, but couldn't block bob on Twitch: can't reach Twitch.")
    finally:
        two_tab_win.twitch = None
