"""ui.input_controller: moderation commands and replies."""

import asyncio

import httpx
import pytest
import respx
from fakes import make_message, texts
from PySide6.QtWidgets import QPushButton

from chattersyn.config import Settings
from chattersyn.models import Author, MessageFlags, Platform
from chattersyn.services.commands import CommandController
from chattersyn.services.send import SendCoordinator, SendTargets
from chattersyn.services.twitch import auth
from chattersyn.services.twitch.helix import BASE, Helix
from chattersyn.services.twitch.mod_commands import HelixCommand
from chattersyn.ui.input_widget import InputWidget
from chattersyn.ui.tab import Tab
from chattersyn.ui.usercard import UsercardTarget

# -- THM-5, THM-6, THM-8, THM-11: MainWindow runs Helix moderation commands. -------------


BASE_SCOPES = ["chat:read", "chat:edit"]
USERS = {
    "alice": {"id": "2", "login": "alice", "display_name": "alice"},
    "bob": {"id": "1", "login": "bob", "display_name": "Bob"},
}


class _Service:
    def __init__(self, scopes):
        async def token():
            return "tok"
        self.helix = Helix("cid", token)
        self.tokens = auth.TwitchTokens(access_token="tok", refresh_token="r", login="me",
                                        user_id="7", scopes=list(scopes))

    def self_author(self):
        return Author(name="me", login="me", user_id="7")


def _users_route():
    def answer(request):
        user = USERS.get(request.url.params.get("login"))
        return httpx.Response(200, json={"data": [user] if user else []})
    return respx.get(f"{BASE}/users").mock(side_effect=answer)


async def test_confirmation_row_added(win):
    """Success adds one system row."""
    with respx.mock:
        _users_route()
        route = respx.post(f"{BASE}/chat/shoutouts").mock(return_value=httpx.Response(204))
        win.twitch = _Service([*BASE_SCOPES, auth.SHOUTOUTS_SCOPE])
        tab = win.notebook.tabs[0]
        await win.input.twitch_helix_command(tab, HelixCommand("shoutout", user="bob"))
        assert route.called
        assert texts(tab, system=True) == ["You gave bob a shoutout."]


async def test_custom_action_runs_helix_command(win):
    """THM-5: a card action's text goes through the Helix path."""
    with respx.mock:
        _users_route()
        route = respx.post(f"{BASE}/chat/shoutouts").mock(return_value=httpx.Response(204))
        win.twitch = _Service([*BASE_SCOPES, auth.SHOUTOUTS_SCOPE])
        win.commands = CommandController(win.settings, [])  # demo mode has none
        tab = win.notebook.tabs[0]
        target = UsercardTarget(platform=Platform.TWITCH, login="bob", display_name="Bob",
                                user_id="1", channel_id="alice")
        win.usercards.on_usercard_action(tab, target, "/shoutout bob")
        for _ in range(200):
            if route.called:
                break
            await asyncio.sleep(0.01)
        assert route.called


async def test_old_login_asks_to_reconnect(win):
    """THM-6: a login without the scope sends nothing."""
    with respx.mock:
        users = _users_route()
        route = respx.post(f"{BASE}/chat/shoutouts").mock(return_value=httpx.Response(204))
        win.twitch = _Service(BASE_SCOPES)
        tab = win.notebook.tabs[0]
        await win.input.twitch_helix_command(tab, HelixCommand("shoutout", user="bob"))
        assert not route.called and not users.called
        assert texts(tab, system=True) == [
            "ChatterSyn needs more Twitch permission for /shoutout. Grant permission"]


async def test_not_signed_in(win):
    """THM-8."""
    win.twitch = None
    tab = win.notebook.tabs[0]
    await win.input.twitch_helix_command(tab, HelixCommand("uptime"))
    assert texts(tab, system=True) == ["Connect a Twitch account to moderate."]


async def test_twitch_refusal_row(win):
    """THM-11: Twitch's message is shown."""
    with respx.mock:
        _users_route()
        respx.post(f"{BASE}/raids").mock(return_value=httpx.Response(
            400, json={"message": "The broadcaster is not live."}))
        win.twitch = _Service([*BASE_SCOPES, auth.RAIDS_SCOPE])
        tab = win.notebook.tabs[0]
        await win.input.twitch_helix_command(tab, HelixCommand("raid", user="bob"))
        assert texts(tab, system=True) == ["Twitch /raid failed: The broadcaster is not live."]


async def test_raid_resolves_target_channel_id(win):
    """Review focus 3: broadcaster = tab channel, target resolved by login."""
    with respx.mock:
        _users_route()
        route = respx.post(f"{BASE}/raids").mock(return_value=httpx.Response(200, json={}))
        win.twitch = _Service([*BASE_SCOPES, auth.RAIDS_SCOPE])
        tab = win.notebook.tabs[0]
        await win.input.twitch_helix_command(tab, HelixCommand("raid", user="bob"))
        params = route.calls.last.request.url.params
        assert params["from_broadcaster_id"] == "2"
        assert params["to_broadcaster_id"] == "1"


async def test_click_opens_usercard(win, monkeypatch):
    """THM-16/18: the popup opens titled, and a click opens that user's card."""
    from chattersyn.ui.popups import UserListPopup
    monkeypatch.setattr(UserListPopup, "show_at_cursor", lambda self: None)
    opened = []
    monkeypatch.setattr(win.input, "open_usercard_by_login",
                        lambda tab, login: opened.append((tab, login)))
    tab = win.notebook.tabs[0]
    win.input.show_user_list(tab, "mods", ["carol", "bob"])
    popup = win.input.user_list_popup
    assert popup.title_text() == "Moderators (2)"
    assert popup.visible_names() == ["bob", "carol"]
    popup.user_clicked.emit("bob")
    assert opened == [(tab, "bob")]


async def test_empty_vips_popup_text(win, monkeypatch):
    from chattersyn.ui.popups import UserListPopup
    monkeypatch.setattr(UserListPopup, "show_at_cursor", lambda self: None)
    win.input.show_user_list(win.notebook.tabs[0], "vips", [])
    assert win.input.user_list_popup.title_text() == "VIPs (0)"
    assert win.input.user_list_popup.empty_label.text() == "No VIPs."


async def test_mod_refused_shows_row_no_popup(win):
    """THM-24: a refused /vips is a failure row and no popup."""
    with respx.mock:
        _users_route()
        respx.get(f"{BASE}/channels/vips").mock(return_value=httpx.Response(
            403, json={"message": "Only the broadcaster can view VIPs."}))
        win.twitch = _Service([*BASE_SCOPES, auth.VIPS_SCOPE])
        tab = win.notebook.tabs[0]
        await win.input.twitch_helix_command(tab, HelixCommand("vips"))
        assert win.input.user_list_popup is None
        assert texts(tab, system=True) == ["Twitch /vips failed: Only the broadcaster can view VIPs."]


# -- user card "Delete message" (THM-19, THM-20) ---------------------------------------------


def _open_card(win, msg, monkeypatch):
    from chattersyn.ui import usercard

    async def no_enrich(*args, **kwargs):
        return None

    monkeypatch.setattr(usercard.UsercardPopup, "show_at_cursor", lambda self: None)
    monkeypatch.setattr(win.usercards, "enrich_usercard", no_enrich)
    monkeypatch.setattr(win.moderation.state, "has_twitch_rights", lambda channel: True)
    win.usercards.show_usercard(msg, "bob")
    popup = win.usercards.popup
    return popup, {b.text(): b for b in popup._mod_buttons}


def _bob_message(win, **extra):
    import datetime as dt

    from chattersyn.models import Message
    tab = win.notebook.tabs[0]
    return Message(id="m-1", platform=Platform.TWITCH, channel_id="alice",
                   ts=dt.datetime(2026, 11, 10, 9, 0, 0),
                   author=Author(name="Bob", login="bob", user_id="1"),
                   plain="hi", extra=extra), tab


async def test_delete_button_deletes_message(win, monkeypatch):
    """THM-19: pressing it runs DELETE /moderation/chat?message_id=m-1."""
    msg, _tab = _bob_message(win)
    with respx.mock:
        _users_route()
        route = respx.delete(f"{BASE}/moderation/chat").mock(return_value=httpx.Response(204))
        win.twitch = _Service([*BASE_SCOPES, auth.CHAT_MESSAGES_SCOPE])
        win.commands = CommandController(win.settings, [])
        _popup, buttons = _open_card(win, msg, monkeypatch)
        buttons["Delete message"].click()
        for _ in range(200):
            if route.called:
                break
            await asyncio.sleep(0.01)
        assert route.called
        assert route.calls.last.request.url.params["message_id"] == "m-1"


async def test_no_delete_button_from_usercard_command(win, monkeypatch):
    """THM-20: a synthetic /usercard message has no real id."""
    win.twitch = _Service(BASE_SCOPES)
    msg, _tab = _bob_message(win, synthetic=True)
    _popup, buttons = _open_card(win, msg, monkeypatch)
    assert "Ban" in buttons and "Delete message" not in buttons


def _stub_card(win, monkeypatch):
    from chattersyn.ui import usercard

    async def no_enrich(*args, **kwargs):
        return None

    monkeypatch.setattr(usercard.UsercardPopup, "show_at_cursor", lambda self: None)
    monkeypatch.setattr(win.usercards, "enrich_usercard", no_enrich)
    monkeypatch.setattr(win.moderation.state, "has_twitch_rights", lambda channel: True)


async def test_no_delete_button_when_opened_by_name_with_rows(win, monkeypatch):
    """THM-20: /usercard bob with bob already in the scrollback: no button."""
    _stub_card(win, monkeypatch)
    win.twitch = _Service(BASE_SCOPES)
    msg, tab = _bob_message(win)
    tab.add_message(msg)
    tab.message_model.flush()
    win.input.open_usercard_by_login(tab, "bob")
    popup = win.usercards.popup
    assert popup is not None
    texts = {b.text() for b in popup._mod_buttons}
    assert "Ban" in texts and "Delete message" not in texts


async def test_list_click_card_has_no_delete_button(win, monkeypatch):
    """THM-20: a click in the mods/VIPs popup opens a card without the button."""
    from chattersyn.ui.popups import UserListPopup
    monkeypatch.setattr(UserListPopup, "show_at_cursor", lambda self: None)
    _stub_card(win, monkeypatch)
    win.twitch = _Service(BASE_SCOPES)
    msg, tab = _bob_message(win)
    tab.add_message(msg)
    tab.message_model.flush()
    win.input.show_user_list(tab, "mods", ["bob"])
    win.input.user_list_popup.user_clicked.emit("bob")
    popup = win.usercards.popup
    assert popup is not None
    texts = {b.text() for b in popup._mod_buttons}
    assert "Ban" in texts and "Delete message" not in texts


async def test_right_click_delete_runs_helix_delete(win):
    """Right-click Moderate > Delete message sends DELETE /moderation/chat."""
    msg, tab = _bob_message(win)
    with respx.mock:
        _users_route()
        route = respx.delete(f"{BASE}/moderation/chat").mock(return_value=httpx.Response(204))
        win.twitch = _Service([*BASE_SCOPES, auth.CHAT_MESSAGES_SCOPE])
        win.commands = CommandController(win.settings, [])
        win.moderation.on_delete_requested(tab, msg)
        for _ in range(200):
            if route.called:
                break
            await asyncio.sleep(0.01)
        assert route.called
        assert route.calls.last.request.url.params["message_id"] == "m-1"
        assert not any("not implemented" in r for r in texts(tab, system=True))


async def test_shoutout_moderator_is_token_user(win):
    """Review focus 3: moderator_id is the signed-in user."""
    with respx.mock:
        _users_route()
        route = respx.post(f"{BASE}/chat/shoutouts").mock(return_value=httpx.Response(204))
        win.twitch = _Service([*BASE_SCOPES, auth.SHOUTOUTS_SCOPE])
        tab = win.notebook.tabs[0]
        await win.input.twitch_helix_command(tab, HelixCommand("shoutout", user="bob"))
        params = route.calls.last.request.url.params
        assert params["moderator_id"] == win.twitch.tokens.user_id == "7"


async def test_setgame_search_400_shows_twitch_message(win):
    """Minor 4: a failing GET shows Twitch's message, not httpx text."""
    with respx.mock:
        _users_route()
        respx.get(f"{BASE}/search/categories").mock(return_value=httpx.Response(
            400, json={"message": "bad query"}))
        win.twitch = _Service([*BASE_SCOPES, auth.BROADCAST_SCOPE])
        tab = win.notebook.tabs[0]
        await win.input.twitch_helix_command(tab, HelixCommand("setgame", text="x"))
        assert texts(tab, system=True) == ["Twitch /setgame failed: bad query"]


# -- Reply flow: banner state, mention insertion, Twitch-only reply fields. --------------


class _Twitch:
    def __init__(self):
        self.calls: list[tuple[str, str, dict]] = []

    async def __call__(self, channel, text, **kwargs):
        self.calls.append((channel, text, kwargs))
        return kwargs.get("optimistic")


class _YouTube:
    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    async def __call__(self, live_chat_id, text):
        self.calls.append((live_chat_id, text))
        return {"id": f"yt-{len(self.calls)}"}


# -- InputWidget ------------------------------------------------------------------------


def test_insert_mention_at_cursor(qapp):
    widget = InputWidget(Settings({}))
    widget.set_text("say ")
    widget.set_cursor_position(4)
    widget.insert_mention("bob")
    assert widget.text() == "say @bob "


def test_insert_mention_empty_input(qapp):
    widget = InputWidget(Settings({}))
    widget.insert_mention("bob")
    assert widget.text() == "@bob "


# -- Tab reply banner ---------------------------------------------------------------------


@pytest.fixture
def tab(qapp):
    return Tab(Settings({}), "forsen")


def test_show_reply_sets_banner_and_mention(tab):
    tab.show_reply("m1", "alice", "Alice")
    assert not tab._reply_banner.isHidden()
    assert "Alice" in tab._reply_label.text()
    assert tab.input.text() == "@Alice "
    assert tab._reply_parent == ("m1", "alice")


def test_consume_reply_prefix_intact(tab):
    tab.show_reply("m1", "alice", "Alice")
    consumed = tab.consume_reply_prefix("@Alice hello there")
    assert consumed == ("hello there", "m1", "alice")
    assert tab._reply_parent is None
    assert tab._reply_banner.isHidden()


def test_consume_reply_prefix_edited_away_keeps_state(tab):
    tab.show_reply("m1", "alice", "Alice")
    assert tab.consume_reply_prefix("plain message") is None
    # the banner stays: the user edited the mention, this is a plain send
    assert tab._reply_parent == ("m1", "alice")


def test_consume_without_banner_is_none(tab):
    assert tab.consume_reply_prefix("@Alice x") is None


def test_cancel_removes_prefix_and_emits(tab):
    tab.show_reply("m1", "alice", "Alice")
    got = []
    tab.reply_cancelled.connect(lambda: got.append(1))
    tab._reply_banner.findChild(QPushButton).click()
    assert got == [1]
    assert tab.input.text() == ""
    assert tab._reply_banner.isHidden()


def test_show_reply_replaces_previous_mention(tab):
    tab.show_reply("m1", "alice", "Alice")
    tab.input.set_text("@Alice hello")
    tab.show_reply("m2", "bob", "Bob")
    assert tab.input.text() == "@Bob hello"
    assert tab._reply_parent == ("m2", "bob")


def test_hide_reply_keeps_input_without_remove_flag(tab):
    tab.show_reply("m1", "alice", "Alice")
    tab.hide_reply()
    assert tab.input.text() == "@Alice "  # only state + banner cleared
    assert tab._reply_parent is None


def test_view_reply_signal_reaches_tab(tab, qapp):
    got = []
    tab.reply_requested.connect(got.append)
    msg = make_message(msg_id="m1")
    tab.view.reply_requested.emit(msg)
    assert got == [msg]


# -- SendCoordinator reply fields -----------------------------------------------------------


def test_make_optimistic_carries_reply_fields():
    coord = SendCoordinator(_Twitch(), _YouTube(), Settings({}))
    msg = coord._make_optimistic(
        Platform.TWITCH, SendTargets(twitch_channel="forsen"),
        "hi", False, False, "m1", "alice")
    assert msg.flags & MessageFlags.REPLY
    assert msg.reply_parent == "m1"
    assert msg.reply_parent_name == "alice"


def test_make_optimistic_without_reply_is_plain():
    coord = SendCoordinator(_Twitch(), _YouTube(), Settings({}))
    msg = coord._make_optimistic(
        Platform.TWITCH, SendTargets(twitch_channel="forsen"), "hi", False, False)
    assert msg.flags == MessageFlags.NONE
    assert msg.reply_parent is None
    assert msg.reply_parent_name is None


async def test_send_attaches_reply_to_twitch_only():
    twitch, youtube = _Twitch(), _YouTube()
    coord = SendCoordinator(twitch, youtube, Settings({}))
    coord.start()
    targets = SendTargets(twitch_channel="forsen", youtube_live_chat_id="chat1")
    optimistic = coord.send(
        "t1", "hello", targets, reply_parent_id="m1", reply_parent_login="alice")
    tw_msg, yt_msg = optimistic[Platform.TWITCH], optimistic[Platform.YOUTUBE]
    assert tw_msg.flags & MessageFlags.REPLY
    assert tw_msg.reply_parent == "m1"
    # YouTube has no reply protocol: plain message, no reply header
    assert not (yt_msg.flags & MessageFlags.REPLY)
    assert yt_msg.reply_parent is None
    await asyncio.sleep(0)  # let the workers execute
    assert twitch.calls[0][2]["reply_parent_id"] == "m1"
    assert twitch.calls[0][2]["reply_parent_login"] == "alice"
    assert youtube.calls[0] == ("chat1", "hello")
    await coord.stop()


# -- the send path: Enter, send results, the "Send to … only" offer. --------------------


class _RecordingSend:
    """A send coordinator that records what the controller asks of it."""

    def __init__(self):
        self.sent, self.discarded, self.offers = [], [], []

    def send(self, tab_key, text, targets, reply_parent_id=None, reply_parent_login=None):
        self.sent.append((text, targets.twitch_enabled, reply_parent_id, reply_parent_login))
        return {}

    def discard_request(self, key):
        self.discarded.append(key)

    def send_offer(self, key, platform):
        self.offers.append((key, platform))
        return make_message("held", msg_id="held-1", channel="alice")

    def cancel(self, key, platform):
        pass


def _chip(tab, name):
    """The (text, kind) of a platform's send chip, or None."""
    chip = tab.input._chips.get(name)
    return None if chip is None else (chip._label.text(), chip.kind)


def _result(state, **fields):
    from chattersyn.services.send import SendResult
    return SendResult(key="k1", tab_key=fields.pop("tab_key"), platform=Platform.TWITCH,
                      state=state, **fields)


async def test_enter_sends_plain_text_and_replies(win):
    """Enter sends plain text; with the reply banner up it sends a reply without the @prefix."""
    win.send = send = _RecordingSend()
    tab = win.notebook.tabs[0]
    win.input.queue_send(tab, "hello")
    tab.show_reply("parent-1", "bob", "Bob")
    win.input.queue_send(tab, tab.reply_prefix() + "hi bob")
    assert send.sent == [("hello", True, None, None), ("hi bob", True, "parent-1", "bob")]


async def test_enter_without_a_send_coordinator_does_nothing(win):
    """No send coordinator (services not started): Enter adds no row."""
    win.send = None
    tab = win.notebook.tabs[0]
    before = texts(tab)
    win.input.queue_send(tab, "hello")
    assert texts(tab) == before


async def test_nothing_to_send_to_says_so(win):
    """Both send switches off: a system row says to enable one, nothing is sent."""
    win.send = send = _RecordingSend()
    tab = win.notebook.tabs[0]
    tab.header._twitch_chip.setChecked(False)
    win.input.send_text(tab, "hello")
    assert send.sent == []
    assert texts(tab, system=True)[-1] == "nothing to send to — enable a send toggle"


@pytest.mark.parametrize(("state", "fields", "chip"), [
    ("queued", {}, ("⏳ queued…", "pending")),
    ("sending", {}, ("⏳ sending…", "pending")),
    ("retrying", {"retry_after": 4.2}, ("⏳ retrying in 4 s", "pending")),
    ("sent", {}, ("✓", "ok")),
    ("sent", {"truncated": True}, ("✓ (truncated)", "ok")),
    ("failed", {"error": "boom"}, ("failed", "error")),
])
async def test_send_result_chips(win, state, fields, chip):
    """Each send state shows its chip under the input."""
    win.send = _RecordingSend()
    tab = win.notebook.tabs[0]
    win.input.on_send_result(_result(state, tab_key=tab.tab_key, **fields))
    assert _chip(tab, "twitch") == chip


async def test_failed_send_adds_a_row_and_cancel_hides_the_chip(win):
    """A failed send says why in chat; a cancelled one removes its chip."""
    win.send = _RecordingSend()
    tab = win.notebook.tabs[0]
    win.input.on_send_result(_result("failed", tab_key=tab.tab_key, error="boom"))
    assert texts(tab, system=True)[-1] == "Twitch send failed: boom"
    win.input.on_send_result(_result("cancelled", tab_key=tab.tab_key))
    assert _chip(tab, "twitch") is None


async def test_rejected_send_offers_the_other_chat(win):
    """A rejection with an offer shows the banner; accepting sends the held message there."""
    win.send = send = _RecordingSend()
    tab = win.notebook.tabs[0]
    win.input.on_send_result(_result("validation_failed", tab_key=tab.tab_key, error="too long",
                                     offer="twitch", offer_label="Send to Twitch only"))
    assert not tab._offer_banner.isHidden()
    assert _chip(tab, "twitch") == ("blocked", "error")
    win.input.accept_offer(tab)
    assert send.offers == [("k1", "twitch")]
    assert tab._offer_banner.isHidden()
    assert texts(tab)[-1] == "held"


async def test_rejected_send_without_offer_adds_a_row(win):
    """A rejection with no other chat to offer says why in chat."""
    win.send = _RecordingSend()
    tab = win.notebook.tabs[0]
    win.input.on_send_result(_result("validation_failed", tab_key=tab.tab_key, error="too long"))
    assert texts(tab, system=True)[-1] == "Twitch rejected: too long"


async def test_typing_again_drops_the_waiting_offer(win):
    """A new send hides the offer banner and discards the held request."""
    win.send = send = _RecordingSend()
    tab = win.notebook.tabs[0]
    win.input.on_send_result(_result("validation_failed", tab_key=tab.tab_key, error="too long",
                                     offer="twitch", offer_label="Send to Twitch only"))
    win.input.send_text(tab, "shorter")
    assert send.discarded == ["k1"]
    assert tab._offer_banner.isHidden()
    assert win.input.offers == {}
