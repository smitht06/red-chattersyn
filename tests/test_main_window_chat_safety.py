"""Hidden messages stay off chat, the OBS page, the feed and highlights, but not the
chat log (chat-safety): AVF-1, AVF-116, AVF-117, AVF-118, AVF-19, AVF-20, AVF-21,
AVF-22."""

import datetime as dt

import pytest
from PySide6.QtCore import QSettings

from chattersyn.config.settings import Settings
from chattersyn.core.bus import bridge
from chattersyn.models.message import Author, Message, Platform
from chattersyn.services.chat_safety import IgnoredPerson
from chattersyn.services.highlights import HighlightController
from chattersyn.services.logger import ChatLogger
from chattersyn.services.twitch.mapper import ClearChat
from chattersyn.ui import chat_safety_controller
from chattersyn.ui.main_window import MainWindow
from chattersyn.ui.overlay_bridge import OverlayBridge

BOB = IgnoredPerson(Platform.TWITCH, "123", "bob")


@pytest.fixture
async def win(qapp, tmp_path):
    w = MainWindow(Settings({"tabs": [{"twitch_channel": "chan"}, {"twitch_channel": "other"}]}),
                   demo=True,
                   qsettings=QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    for feed in list(w._feeds):
        feed.stop()
    w._feeds.clear()
    yield w
    w.close()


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


def _texts(tab):
    tab.message_model.flush()
    return [m.plain for m in tab.message_model.all_messages()]


def _ignore(win, person=BOB):
    win._safety.ignore(person)
    chat_safety_controller.apply_ignore(win, person)


def _feed(win, channel="chan"):
    return [(e.login, e.text) for e in win._dashboard.feed.entries(channel)]


async def test_ignore_hides_in_every_tab_AVF_1(win):
    """AVF-1: bob's messages leave both tabs at once; his later ones don't show."""
    chan, other = win._tabs
    win._on_bridge_message(_chat("chan", "bob in chan"))
    win._on_bridge_message(_chat("other", "bob in other"))
    win._on_bridge_message(_chat("chan", "ann here", user_id="9", login="ann"))
    assert "bob in chan" in _texts(chan) and "bob in other" in _texts(other)
    _ignore(win)
    assert "bob in chan" not in _texts(chan) and "ann here" in _texts(chan)
    assert "bob in other" not in _texts(other)
    win._on_bridge_message(_chat("chan", "bob again"))
    assert "bob again" not in _texts(chan)


async def test_ignore_removes_from_obs_page_AVF_116(win):
    """AVF-116: bob's message already on the OBS page leaves it."""
    tab = win._tabs[0]
    shown, removed = [], []
    win._overlay_bridge = OverlayBridge(tab.message_model, shown.append, removed.append)
    try:
        win._on_bridge_message(_chat("chan", "bob on stream"))
        win._on_bridge_message(_chat("chan", "ann on stream", user_id="9", login="ann"))
        tab.message_model.flush()
        bob_id = next(e["id"] for e in shown if "bob on stream" in str(e))
        _ignore(win)
        assert removed == [[bob_id]]
    finally:
        win._overlay_bridge.detach()
        win._overlay_bridge = None


async def test_ignore_removes_feed_entry_AVF_117(win):
    """AVF-117: the Activity feed no longer shows bob's follow."""
    win._on_bridge_message(_event("follow"))
    win._on_bridge_message(_event("follow", user_id="9", login="ann"))
    assert ("bob", "follow") in _feed(win)
    _ignore(win)
    assert _feed(win) == [("ann", "follow")]


async def test_moderation_row_stays_AVF_118(win):
    """AVF-118: the row saying bob was timed out stays after ignoring bob."""
    tab = win._tabs[0]
    win._on_bridge_message(_chat("chan", "bob says"))
    tab.message_model.flush()
    win._on_bridge_event(ClearChat(channel="chan", user="bob", duration=60))
    _ignore(win)
    assert _texts(tab) == ["bob was timed out for 60s."]


async def test_ignored_message_not_on_obs_page_AVF_19(win):
    """AVF-19: an ignored person's new message never reaches the OBS page."""
    _ignore(win)
    tab = win._tabs[0]
    shown = []
    win._overlay_bridge = OverlayBridge(tab.message_model, shown.append, lambda ids: None)
    try:
        win._on_bridge_message(_chat("chan", "bob on stream"))
        tab.message_model.flush()
        assert shown == []
    finally:
        win._overlay_bridge.detach()
        win._overlay_bridge = None


async def test_ignored_mention_no_highlight_AVF_20(win, monkeypatch):
    """AVF-20: an ignored person's mention makes no highlight, mention or sound."""
    _ignore(win)
    highlights = HighlightController(win._settings)
    highlights.set_identity_provider(lambda: Author(name="me", login="me", user_id="1"))
    highlights.set_skip(chat_safety_controller.skip_predicate(win))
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


async def test_ignored_message_still_logged_AVF_21(win, tmp_path):
    """AVF-21: an ignored person's message is still in the channel's chat log."""
    logger = ChatLogger(Settings({"logging": {"path": str(tmp_path / "logs")}}))
    logger._today = lambda: "2026-12-21"
    logger.start()
    _ignore(win)
    try:
        bridge.message.emit(_chat("chan", "logged anyway"))
    finally:
        await logger.stop()
    assert "bob: logged anyway" in (tmp_path / "logs" / "twitch-chan" / "2026-12-21.log"
                                    ).read_text(encoding="utf-8")
    assert "logged anyway" not in _texts(win._tabs[0])


async def test_ignored_redemption_nowhere_AVF_22(win):
    """AVF-22: an ignored person's redemption shows neither in chat nor in the feed."""
    _ignore(win)
    win._on_bridge_message(_event("redemption"))
    assert "bob redemption" not in _texts(win._tabs[0])
    assert _feed(win) == []


async def test_hidden_word_row_hidden_but_own_shows(win, monkeypatch):
    """A hidden word hides another person's message; the user's own (here: a message
    typed on Twitch's site, which comes back through chat) still shows (AVF-18)."""
    win._safety.set_hidden_words(["darn"])
    me = Author(name="me", login="me", user_id="1")
    monkeypatch.setattr(chat_safety_controller, "_own_author",
                        lambda w, platform: me if platform is Platform.TWITCH else None)
    win._on_bridge_message(_chat("chan", "oh darn", user_id="9", login="ann"))
    win._on_bridge_message(_chat("chan", "darn it", user_id="1", login="me"))
    assert _texts(win._tabs[0]) == ["darn it"]


async def test_unignore_shows_only_new_messages_AVF_2(win):
    """AVF-2: after Unignore, bob's new "hi" shows; his messages hidden while ignored
    don't come back."""
    from chattersyn.ui.usercard import UsercardTarget
    tab = win._tabs[0]
    target = UsercardTarget(platform=Platform.TWITCH, login="bob", display_name="bob",
                            user_id="123", channel_id="chan")
    win._on_bridge_message(_chat("chan", "before"))
    chat_safety_controller.ignore(win, target)
    assert win._safety.is_ignored(Platform.TWITCH, "123")
    win._on_bridge_message(_chat("chan", "while ignored"))
    chat_safety_controller.unignore(win, Platform.TWITCH, "123")
    assert not win._safety.is_ignored(Platform.TWITCH, "123")
    win._on_bridge_message(_chat("chan", "hi"))
    assert _texts(tab) == ["hi"]


async def test_card_ignore_button_ignores(win):
    """The card's Ignore and Unignore reach the controller from the window's card."""
    tab = win._tabs[0]
    msg = _chat("chan", "click my name")
    win._on_bridge_message(msg)
    tab.message_model.flush()
    win._show_usercard(msg, "bob")
    popup = win._usercard_popup
    from PySide6.QtWidgets import QPushButton
    next(b for b in popup.findChildren(QPushButton) if b.text() == "Ignore").click()
    assert win._safety.is_ignored(Platform.TWITCH, "123")
    assert "click my name" not in _texts(tab)
    next(b for b in popup.findChildren(QPushButton) if b.text() == "Unignore").click()
    assert not win._safety.is_ignored(Platform.TWITCH, "123")
    popup.close()


async def test_remove_from_list_is_unignore_AVF_6(win, monkeypatch):
    """AVF-6: removing bob from "Ignored people" and pressing OK unignores him, by the
    same path as the card's Unignore (which also unblocks on Twitch)."""
    from PySide6.QtWidgets import QDialog

    from chattersyn.ui.settings_dialog import SettingsDialog
    _ignore(win)
    calls = []
    real = chat_safety_controller.unignore
    monkeypatch.setattr(chat_safety_controller, "unignore",
                        lambda w, platform, user_id: (calls.append((platform, user_id)),
                                                      real(w, platform, user_id)))

    def remove_bob_and_ok(dialog):
        dialog._ignored_list.setCurrentRow(0)
        dialog._remove_ignored_button.click()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(SettingsDialog, "exec", remove_bob_and_ok)
    win._open_settings("Safety")
    assert calls == [(Platform.TWITCH, "123")]
    assert not win._safety.is_ignored(Platform.TWITCH, "123")


async def test_hidden_words_saved_on_ok(win, monkeypatch):
    from PySide6.QtWidgets import QDialog

    from chattersyn.ui.settings_dialog import SettingsDialog

    def add_word_and_ok(dialog):
        dialog._hidden_entry.setText("darn")
        dialog._add_hidden_button.click()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(SettingsDialog, "exec", add_word_and_ok)
    win._open_settings("Safety")
    assert win._safety.hidden_words() == ["darn"]
    win._on_bridge_message(_chat("chan", "oh darn", user_id="9", login="ann"))
    assert _texts(win._tabs[0]) == []


# -- blocking on Twitch (task 2.6) --------------------------------------------------------

import asyncio  # noqa: E402
import types  # noqa: E402

import httpx  # noqa: E402

from chattersyn.core import tasks  # noqa: E402
from chattersyn.services.twitch.auth import (  # noqa: E402
    BLOCKS_MANAGE_SCOPE,
    BLOCKS_READ_SCOPE,
)
from chattersyn.services.twitch.helix import HelixError  # noqa: E402
from chattersyn.ui.usercard import UsercardTarget  # noqa: E402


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


def _signed_in(win, helix, scopes=(BLOCKS_READ_SCOPE, BLOCKS_MANAGE_SCOPE), user_id="7"):
    win._twitch = types.SimpleNamespace(
        helix=helix,
        tokens=types.SimpleNamespace(login="me", user_id=user_id,
                                     scopes=["chat:read", "chat:edit", *scopes]),
        self_author=lambda: Author(name="me", login="me", user_id=user_id))


async def _settle():
    for _ in range(10):
        pending = tasks.running()
        if not pending:
            return
        await asyncio.gather(*pending, return_exceptions=True)


def _card(user_id="123", login="bob", platform=Platform.TWITCH):
    return UsercardTarget(platform=platform, login=login, display_name=login,
                          user_id=user_id, channel_id="chan")


async def test_ignore_blocks_AVF_7(win):
    """AVF-7: ignoring Twitch bob while signed in with the block permissions blocks
    him on that account, and remembers which account he is blocked for."""
    helix = _BlockHelix()
    _signed_in(win, helix)
    try:
        chat_safety_controller.ignore(win, _card())
        await _settle()
        assert helix.calls == [("block", "123")]
        assert win._safety.people() == [IgnoredPerson(Platform.TWITCH, "123", "bob", "7")]
    finally:
        win._twitch = None


async def test_unignore_unblocks_AVF_8(win):
    """AVF-8: unignoring bob then unblocks him on Twitch."""
    helix = _BlockHelix()
    _signed_in(win, helix)
    try:
        chat_safety_controller.ignore(win, _card())
        await _settle()
        chat_safety_controller.unignore(win, Platform.TWITCH, "123")
        await _settle()
        assert helix.calls == [("block", "123"), ("unblock", "123")]
        assert not win._safety.is_ignored(Platform.TWITCH, "123")
    finally:
        win._twitch = None


async def test_no_block_without_block_permissions(win):
    helix = _BlockHelix()
    _signed_in(win, helix, scopes=())
    try:
        chat_safety_controller.ignore(win, _card())
        await _settle()
        assert helix.calls == []
        assert win._safety.people() == [IgnoredPerson(Platform.TWITCH, "123", "bob")]
    finally:
        win._twitch = None


async def test_youtube_ignore_sends_nothing_AVF_10(win):
    """AVF-10: ignoring a YouTube chatter sends nothing anywhere."""
    helix = _BlockHelix()
    _signed_in(win, helix)
    try:
        chat_safety_controller.ignore(win, _card("UCx", "spam", Platform.YOUTUBE))
        await _settle()
        assert helix.calls == []
        assert win._safety.is_ignored(Platform.YOUTUBE, "UCx")
    finally:
        win._twitch = None


async def test_block_failure_row_AVF_9(win):
    """AVF-9: a block that fails because Twitch can't be reached leaves bob ignored in
    ChatterSyn only, with a row in the current tab."""
    helix = _BlockHelix(fail=httpx.ConnectError("no route"))
    _signed_in(win, helix)
    try:
        chat_safety_controller.ignore(win, _card())
        await _settle()
        assert win._safety.people() == [IgnoredPerson(Platform.TWITCH, "123", "bob")]
        assert _texts(win._notebook.currentWidget())[-1] == "Couldn't block bob on Twitch: can't reach Twitch."
    finally:
        win._twitch = None


async def test_block_refused_row_names_twitchs_reason(win):
    helix = _BlockHelix(fail=HelixError("Invalid target_user_id", status=400))
    _signed_in(win, helix)
    try:
        chat_safety_controller.ignore(win, _card())
        await _settle()
        assert _texts(win._notebook.currentWidget())[-1] == (
            "Couldn't block bob on Twitch: Invalid target_user_id.")
    finally:
        win._twitch = None


STILL_BLOCKED = ("carol is still blocked on Twitch: unblock them on twitch.tv, or they'll "
                 "be ignored again when ChatterSyn next reads your block list.")


async def test_unignore_signed_out_row_AVF_119(win):
    """AVF-119: carol, blocked for the user's account, is unignored while signed out:
    she is unignored, and the current tab says she is still blocked on Twitch."""
    win._safety.ignore(IgnoredPerson(Platform.TWITCH, "55", "carol", blocked_for="7"))
    chat_safety_controller.unignore(win, Platform.TWITCH, "55")
    await _settle()
    assert not win._safety.is_ignored(Platform.TWITCH, "55")
    assert _texts(win._notebook.currentWidget())[-1] == STILL_BLOCKED


async def test_unignore_other_account_or_failed_unblock_row(win):
    helix = _BlockHelix()
    _signed_in(win, helix, user_id="8")  # another account than the one she's blocked for
    try:
        win._safety.ignore(IgnoredPerson(Platform.TWITCH, "55", "carol", blocked_for="7"))
        chat_safety_controller.unignore(win, Platform.TWITCH, "55")
        await _settle()
        assert helix.calls == [] and _texts(win._notebook.currentWidget())[-1] == STILL_BLOCKED
        _signed_in(win, _BlockHelix(fail=httpx.ConnectError("x")), user_id="7")
        win._safety.ignore(IgnoredPerson(Platform.TWITCH, "55", "carol", blocked_for="7"))
        chat_safety_controller.unignore(win, Platform.TWITCH, "55")
        await _settle()
        assert not win._safety.is_ignored(Platform.TWITCH, "55")
        assert _texts(win._notebook.currentWidget()).count(STILL_BLOCKED) == 2
    finally:
        win._twitch = None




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


async def test_blocked_on_twitch_tv_ignored_AVF_11(win):
    """AVF-11: carol, blocked on twitch.tv, is ignored as blocked for this account;
    her messages don't show and the Safety list has her."""
    helix = _ListHelix([("55", "carol")])
    _signed_in(win, helix)
    try:
        await chat_safety_controller.sync_block_list(win)
        assert helix.reads == ["7"]
        assert win._safety.people() == [IgnoredPerson(Platform.TWITCH, "55", "carol", "7")]
        win._on_bridge_message(_chat("chan", "carol here", user_id="55", login="carol"))
        assert "carol here" not in _texts(win._tabs[0])
        assert helix.calls == []  # mirroring never blocks or unblocks
    finally:
        win._twitch = None


async def test_unblocked_on_twitch_tv_AVF_12(win):
    """AVF-12: carol came from the block list and is gone from it: no longer ignored."""
    win._safety.ignore(IgnoredPerson(Platform.TWITCH, "55", "carol", blocked_for="7"))
    _signed_in(win, _ListHelix([]))
    try:
        await chat_safety_controller.sync_block_list(win)
        assert win._safety.people() == []
    finally:
        win._twitch = None


async def test_failed_read_changes_nothing_AVF_121(win):
    """AVF-121: a block-list read that fails leaves the ignore list as it was."""
    before = [IgnoredPerson(Platform.TWITCH, "55", "carol", blocked_for="7")]
    win._safety.ignore(before[0])
    for error in (httpx.ConnectError("down"), HelixError("nope", status=500)):
        _signed_in(win, _ListHelix(fail=error))
        try:
            await chat_safety_controller.sync_block_list(win)
            assert win._safety.people() == before
        finally:
            win._twitch = None


async def test_no_read_without_the_read_permission(win):
    helix = _ListHelix([("55", "carol")])
    _signed_in(win, helix, scopes=())
    try:
        await chat_safety_controller.sync_block_list(win)
        assert helix.reads == [] and win._safety.people() == []
    finally:
        win._twitch = None


async def test_earlier_ignore_stays_local_AVF_13(win):
    """AVF-13: dave, ignored while signed out, stays ignored after signing in with the
    block permissions, and isn't blocked on Twitch."""
    dave = IgnoredPerson(Platform.TWITCH, "66", "dave")
    win._safety.ignore(dave)
    helix = _ListHelix([])
    _signed_in(win, helix)
    try:
        await chat_safety_controller.sync_block_list(win)
        await _settle()
        assert win._safety.people() == [dave]
        assert helix.calls == []
    finally:
        win._twitch = None


async def test_other_account_stays_AVF_120(win):
    """AVF-120: carol, blocked for account A, stays ignored when account B's list
    doesn't have her."""
    carol = IgnoredPerson(Platform.TWITCH, "55", "carol", blocked_for="A")
    win._safety.ignore(carol)
    _signed_in(win, _ListHelix([]), user_id="B")
    try:
        await chat_safety_controller.sync_block_list(win)
        assert win._safety.people() == [carol]
    finally:
        win._twitch = None


async def test_ignore_during_read_wins(win):
    """Review Focus 3: an ignore or unignore made while the read runs isn't undone by
    the read's older answer."""
    win._safety.ignore(IgnoredPerson(Platform.TWITCH, "55", "carol", blocked_for="7"))
    gate = asyncio.Event()
    helix = _ListHelix([("55", "carol")], gate=gate)  # the list still has carol
    _signed_in(win, helix)
    try:
        read = asyncio.ensure_future(chat_safety_controller.sync_block_list(win))
        await asyncio.sleep(0)
        chat_safety_controller.unignore(win, Platform.TWITCH, "55")  # unblocks carol
        chat_safety_controller.ignore(win, _card("123", "bob"))  # blocks bob
        await _settle()
        helix.rows = [{"user_id": "55", "user_login": "carol", "display_name": "carol"}]
        gate.set()
        await read
        assert not win._safety.is_ignored(Platform.TWITCH, "55")  # not re-ignored
        assert win._safety.is_ignored(Platform.TWITCH, "123")  # not unignored
    finally:
        win._twitch = None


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


async def test_read_started_after_ignore_keeps_it(win):
    """Final review I1: a read that starts after an ignore, while Twitch's block is still
    under way, answers with the list from before the block; the ignore stays."""
    read_gate, block_gate = asyncio.Event(), asyncio.Event()
    helix = _SlowBlockHelix([], gate=read_gate, block_gate=block_gate)
    _signed_in(win, helix)
    try:
        chat_safety_controller.ignore(win, _card("123", "bob"))  # block_user waits
        read = asyncio.ensure_future(chat_safety_controller.sync_block_list(win))
        await asyncio.sleep(0)
        block_gate.set()  # the block finishes: bob is now blocked for this account
        for _ in range(5):
            await asyncio.sleep(0)
        read_gate.set()  # the read answers with the old list, without bob
        await read
        await _settle()
        assert win._safety.is_ignored(Platform.TWITCH, "123")
    finally:
        win._twitch = None


async def test_read_during_unblock_keeps_the_unignore(win):
    """Final review I1, mirror: a read that starts after an unignore and answers
    before Twitch's unblock is done still lists the person; they aren't ignored again."""
    win._safety.ignore(IgnoredPerson(Platform.TWITCH, "55", "carol", blocked_for="7"))
    block_gate = asyncio.Event()
    helix = _SlowBlockHelix([("55", "carol")], block_gate=block_gate)
    _signed_in(win, helix)
    try:
        chat_safety_controller.unignore(win, Platform.TWITCH, "55")  # unblock_user waits
        await chat_safety_controller.sync_block_list(win)  # the list still has carol
        assert not win._safety.is_ignored(Platform.TWITCH, "55")
        block_gate.set()
        await _settle()
        assert not win._safety.is_ignored(Platform.TWITCH, "55")
    finally:
        win._twitch = None


async def test_block_list_read_after_sign_in(win, monkeypatch):
    """The list is read after a Twitch sign-in or grant succeeds."""
    reads = []

    async def fake_sync(w):
        reads.append(w)

    monkeypatch.setattr(chat_safety_controller, "sync_block_list", fake_sync)

    class _Auth:
        async def begin_flow(self, scopes):
            return "https://id.twitch.tv/auth"

        async def wait_for_code(self):
            return object()

    async def reconnect():
        return True

    monkeypatch.setattr("chattersyn.ui.account_controller.QDesktopServices",
                        types.SimpleNamespace(openUrl=lambda url: None))
    win._twitch = types.SimpleNamespace(auth=_Auth(), reconnect=reconnect, tokens=None,
                                        helix=None, self_author=lambda: None)
    try:
        await win._run_twitch_auth(["chat:read"])
        await _settle()
        assert reads == [win]
    finally:
        win._twitch = None


# -- asking for and granting the block permissions (task 2.8) -----------------------

from chattersyn.models.message import TextRun  # noqa: E402
from chattersyn.services.twitch import auth as twitch_auth  # noqa: E402
from chattersyn.ui import twitch_permissions  # noqa: E402

GRANT_ROW = "Blocking bob on Twitch too needs a new Twitch permission. Grant permission"


def _current_rows(win):
    tab = win._notebook.currentWidget()
    tab.message_model.flush()
    return tab.message_model.all_messages()


def _link(msg):
    return next(run.link for run in msg.runs if isinstance(run, TextRun) and run.link)


async def test_ignore_without_permission_adds_grant_row_AVF_14(win):
    """AVF-14: an older Twitch sign-in ignores bob: his messages go at once, and the
    tab offers the block permission."""
    _signed_in(win, _BlockHelix(), scopes=())
    try:
        win._on_bridge_message(_chat("chan", "bob talks"))
        chat_safety_controller.ignore(win, _card())
        assert "bob talks" not in _texts(win._tabs[0])
        row = _current_rows(win)[-1]
        assert row.plain == GRANT_ROW
        assert [r.text for r in row.runs if isinstance(r, TextRun) and r.link] == [
            "Grant permission"]
        assert twitch_permissions.parse_grant_link(_link(row)) == (
            "block", twitch_auth.BLOCKS_MANAGE_SCOPE)
        assert twitch_permissions.grant_target(_link(row)) == ("123", "bob")
    finally:
        win._twitch = None


async def test_signed_out_ignore_adds_no_row(win):
    chat_safety_controller.ignore(win, _card())
    assert _current_rows(win) == []


async def test_nobody_else_is_asked_AVF_15(win, monkeypatch):
    """AVF-15: an older sign-in using ChatterSyn without ignoring anyone is never asked
    for a permission or to sign in again."""
    asked = []
    monkeypatch.setattr(twitch_permissions, "choose_level", lambda parent: asked.append(1))
    _signed_in(win, _ListHelix([("55", "carol")]), scopes=())
    try:
        await chat_safety_controller.sync_block_list(win)
        win._on_bridge_message(_chat("chan", "hello", user_id="9", login="ann"))
        rows = [m.plain for tab in win._tabs for m in (tab.message_model.flush(),
                tab.message_model.all_messages())[1]]
        assert not any("ermission" in row or "sign in" in row for row in rows)
        assert asked == []
    finally:
        win._twitch = None


class _GrantAuth:
    def __init__(self, tokens):
        self.tokens = tokens
        self.asked: list[list[str]] = []

    async def begin_flow(self, scopes):
        self.asked.append(list(scopes))
        return "https://id.twitch.tv/auth"

    async def wait_for_code(self):
        return self.tokens


def _grant_service(win, monkeypatch, *, tokens, helix):
    monkeypatch.setattr("chattersyn.ui.account_controller.QDesktopServices",
                        types.SimpleNamespace(openUrl=lambda url: None))

    async def reconnect():
        return True

    _signed_in(win, helix)
    win._twitch.auth = _GrantAuth(tokens)
    win._twitch.reconnect = reconnect
    return win._twitch


async def test_declined_grant_clears_status_AVF_71(win, monkeypatch):
    """AVF-71: after a declined grant the status bar no longer says to finish signing
    in."""
    _grant_service(win, monkeypatch, tokens=None, helix=_BlockHelix())
    try:
        await win._run_twitch_auth(["chat:read"], grant=(win._tabs[0], "block"),
                                   block_target=("123", "bob"))
        assert win.statusBar().currentMessage() != "Complete Twitch sign-in in your browser…"
    finally:
        win._twitch = None


async def test_block_grant_asks_chat_level_AVF_72(win, monkeypatch):
    """AVF-72: the block row's Grant permission asks for the Chat level plus what the
    saved login already has."""
    started = []

    async def fake_auth(scopes=None, grant=None, from_dashboard=False, block_target=None):
        started.append((scopes, grant[1] if grant else None, block_target))

    old = ["chat:read", "chat:edit", "moderator:manage:banned_users"]
    _signed_in(win, _BlockHelix(), scopes=())
    win._twitch.tokens.scopes = list(old)
    monkeypatch.setattr(win, "_run_twitch_auth", fake_auth)
    try:
        row = twitch_permissions.block_grant_row(Platform.TWITCH, "chan", "123", "bob")
        win._on_internal_link(win._tabs[0], _link(row))
        await _settle()
        assert started == [([*twitch_auth.LEVELS["chat"], "moderator:manage:banned_users"],
                            "block", ("123", "bob"))]
    finally:
        win._twitch = None


async def test_grant_blocks_and_says_so_AVF_73(win, monkeypatch):
    """AVF-73: approving the grant from the ignore row blocks bob and says so."""
    helix = _BlockHelix()
    _grant_service(win, monkeypatch, tokens=object(), helix=helix)
    win._safety.ignore(IgnoredPerson(Platform.TWITCH, "123", "bob"))
    try:
        await win._run_twitch_auth(twitch_auth.LEVELS["chat"], grant=(win._tabs[0], "block"),
                                   block_target=("123", "bob"))
        await _settle()
        assert ("block", "123") in helix.calls
        assert win._safety.people() == [IgnoredPerson(Platform.TWITCH, "123", "bob", "7")]
        assert _texts(win._tabs[0])[-1] == "Twitch permission granted — bob is blocked on Twitch too."
    finally:
        win._twitch = None


async def test_grant_then_block_fails_AVF_122(win, monkeypatch):
    """AVF-122: the grant works but the block fails: bob stays ignored in ChatterSyn."""
    helix = _BlockHelix(fail=httpx.ConnectError("down"))
    _grant_service(win, monkeypatch, tokens=object(), helix=helix)
    win._safety.ignore(IgnoredPerson(Platform.TWITCH, "123", "bob"))
    try:
        await win._run_twitch_auth(twitch_auth.LEVELS["chat"], grant=(win._tabs[0], "block"),
                                   block_target=("123", "bob"))
        await _settle()
        assert win._safety.people() == [IgnoredPerson(Platform.TWITCH, "123", "bob")]
        assert _texts(win._tabs[0])[-1] == (
            "Twitch permission granted, but couldn't block bob on Twitch: can't reach Twitch.")
    finally:
        win._twitch = None
