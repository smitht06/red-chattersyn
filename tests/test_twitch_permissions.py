"""Twitch permission levels at sign-in (accounts capability): PRF-1..5, THM-7, TUF-9."""

import asyncio
import types
import urllib.parse

import httpx
import pytest
import respx
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QLabel, QPushButton, QRadioButton

from chattersyn.config.settings import Settings
from chattersyn.models.message import Author
from chattersyn.services.twitch import auth
from chattersyn.services.twitch.helix import BASE, Helix
from chattersyn.services.twitch.mod_commands import HelixCommand
from chattersyn.ui import twitch_permissions
from chattersyn.ui.main_window import MainWindow

# AVF-65: the block permissions (chat safety) are in the Chat level, so in every level.
CHAT = ["chat:read", "chat:edit", "user:read:blocked_users", "user:manage:blocked_users"]
MODERATE = CHAT + [
    "moderator:manage:banned_users", "moderator:read:followers",
    "moderator:manage:warnings", "moderator:manage:announcements",
    "moderator:manage:chat_settings", "moderator:manage:shoutouts",
    "moderator:manage:shield_mode", "moderator:manage:chat_messages"]
CHANNEL = MODERATE + [
    "channel:manage:moderators", "channel:manage:vips", "channel:manage:raids",
    "channel:edit:commercial", "channel:manage:broadcast",
    # TES-33: the EventSub permissions joined the my-channel level.
    "channel:read:redemptions", "channel:read:hype_train"]


class _Store:
    def __init__(self):
        self.data = {}

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value):
        self.data[key] = value

    def delete(self, key):
        self.data.pop(key, None)


async def _requested_scopes(scopes):
    twitch_auth = auth.TwitchAuth("cid", _Store(), ports=(0,))
    try:
        url = await twitch_auth.begin_flow(scopes)
    finally:
        await twitch_auth.close()
    return urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["scope"][0].split()


# -- levels -------------------------------------------------------------------------------


def test_levels_are_cumulative_in_order():
    """PRF-3 / TES-33 / AVF-65: the full level asks for all 19 permissions, in order."""
    assert auth.LEVELS["chat"] == CHAT
    assert auth.LEVELS["moderate"] == MODERATE
    assert auth.LEVELS["channel"] == CHANNEL
    assert auth.SCOPES == CHANNEL


async def test_chat_level_requests_only_chat():
    """PRF-2: chat:read, chat:edit and the two block permissions, nothing else."""
    assert await _requested_scopes(auth.LEVELS["chat"]) == [
        "chat:read", "chat:edit", "user:read:blocked_users", "user:manage:blocked_users"]


async def test_full_level_requests_every_command_permission():
    """THM-7: the eleven command permissions are in the full level's request."""
    requested = await _requested_scopes(auth.LEVELS["channel"])
    for scope in (auth.WARNINGS_SCOPE, auth.ANNOUNCEMENTS_SCOPE, auth.CHAT_SETTINGS_SCOPE,
                  auth.SHOUTOUTS_SCOPE, auth.SHIELD_SCOPE, auth.CHAT_MESSAGES_SCOPE,
                  auth.MODERATORS_SCOPE, auth.VIPS_SCOPE, auth.RAIDS_SCOPE,
                  auth.COMMERCIAL_SCOPE, auth.BROADCAST_SCOPE):
        assert scope in requested
    assert len(requested) == 19  # TES-33: + redemptions and hype train; AVF-65: + blocks


async def test_moderate_level_requests_follow_permission():
    """TUF-9."""
    requested = await _requested_scopes(auth.LEVELS["moderate"])
    for scope in ("moderator:read:followers", "chat:read", "chat:edit",
                  "moderator:manage:banned_users"):
        assert scope in requested
    assert "channel:manage:raids" not in requested


def test_chat_level_has_block_scopes_AVF_65(qapp):
    """AVF-65: the Chat level holds chat:read, chat:edit and both block permissions,
    and the chooser's Chat line says so."""
    assert auth.LEVELS["chat"] == [
        "chat:read", "chat:edit", auth.BLOCKS_READ_SCOPE, auth.BLOCKS_MANAGE_SCOPE]
    assert auth.BLOCKS_READ_SCOPE == "user:read:blocked_users"
    assert auth.BLOCKS_MANAGE_SCOPE == "user:manage:blocked_users"
    for level in ("moderate", "channel"):
        assert {auth.BLOCKS_READ_SCOPE, auth.BLOCKS_MANAGE_SCOPE} <= set(auth.LEVELS[level])
    dialog = twitch_permissions.PermissionChooser()
    lines = [label.text() for label in dialog.findChildren(QLabel)]
    assert "Read and send chat messages, and block people." in lines
    dialog.deleteLater()


def test_level_for_block_scope_is_chat():
    """A missing block permission is granted at the Chat level (the lowest that has
    it), keeping what the login already has."""
    assert auth.level_for_scope(auth.BLOCKS_MANAGE_SCOPE) == "chat"
    assert auth.level_for_scope(auth.BLOCKS_READ_SCOPE) == "chat"
    assert auth.grant_scopes(auth.BLOCKS_MANAGE_SCOPE, ["chat:read", "chat:edit"]) == CHAT
    assert auth.grant_scopes(auth.BLOCKS_MANAGE_SCOPE, MODERATE[:2] + MODERATE[4:]) == [
        *CHAT, *MODERATE[4:]]


def test_level_for_scope_and_grant_scopes():
    assert auth.level_for_scope("moderator:manage:chat_settings") == "moderate"
    assert auth.level_for_scope("channel:manage:raids") == "channel"
    # moderate level + what the login has, level order first, no duplicates
    assert auth.grant_scopes("moderator:manage:chat_settings", CHAT) == MODERATE
    assert auth.grant_scopes("channel:manage:raids", MODERATE) == CHANNEL
    assert auth.grant_scopes("moderator:manage:warnings", [*CHAT, "user:read:email"]) == [
        *MODERATE, "user:read:email"]


# -- chooser ------------------------------------------------------------------------------


def test_chooser_texts_and_default(qapp):
    """PRF-1: three choices with their lines, 'Chat + moderate' selected."""
    dialog = twitch_permissions.PermissionChooser()
    assert dialog.windowTitle() == "Connect Twitch"
    radios = dialog.findChildren(QRadioButton)
    assert [r.text() for r in radios] == ["Chat", "Chat + moderate", "Chat + moderate + my channel"]
    assert [r.isChecked() for r in radios] == [False, True, False]
    assert dialog.selected_level() == "moderate"
    lines = [label.text() for label in dialog.findChildren(QLabel)]
    assert "Read and send chat messages, and block people." in lines  # AVF-65
    assert ("Also moderate where you're a moderator: bans, timeouts, deleting and "
            "pinning messages, announcements, chat modes, warnings, shoutouts, shield "
            "mode and follow dates.") in lines
    # TES-34: the my-channel line names the EventSub permissions too.
    assert ("Also run your own channel: raids, ads, title, category, stream markers, "
            "moderators, VIPs, channel-point redemptions and hype trains.") in lines
    buttons = [b.text() for b in dialog.findChildren(QPushButton)]
    assert "Continue" in buttons and "Cancel" in buttons
    radios[0].setChecked(True)
    assert dialog.selected_level() == "chat"
    radios[2].setChecked(True)
    assert dialog.selected_level() == "channel"
    dialog.deleteLater()


# -- MainWindow ---------------------------------------------------------------------------


@pytest.fixture
def qsettings(tmp_path):
    return QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat)


@pytest.fixture
async def win(qapp, qsettings):
    w = MainWindow(Settings({"tabs": [{"twitch_channel": "alice"}]}), demo=True,
                   qsettings=qsettings)
    for feed in list(w._feeds):
        feed.stop()
    w._feeds.clear()
    yield w
    twitch = w._twitch
    if twitch is not None and getattr(twitch, "helix", None) is not None:
        await twitch.helix.close()
    w.close()


class _FakeSignIn:
    """A Twitch service whose sign-in records the requested scopes."""

    def __init__(self):
        self.requested = []
        outer = self

        class Auth:
            async def begin_flow(self, scopes=None):
                outer.requested.append(scopes)
                return "http://example"

            async def wait_for_code(self):
                return None

        self.auth = Auth()
        self.tokens = None


def _no_browser(monkeypatch):
    opened = []
    monkeypatch.setattr("chattersyn.ui.account_controller.QDesktopServices",
                        types.SimpleNamespace(openUrl=opened.append))
    return opened


async def test_cancel_opens_no_browser(win, monkeypatch):
    """PRF-4."""
    fake = _FakeSignIn()
    win._twitch = fake
    opened = _no_browser(monkeypatch)
    monkeypatch.setattr(twitch_permissions, "choose_level", lambda parent: None)
    assert win._connect_twitch() is False
    await asyncio.sleep(0)
    assert fake.requested == [] and opened == []


async def test_continue_signs_in_with_the_level(win, monkeypatch):
    """PRF-2 through the window: the chosen level is what sign-in asks for."""
    fake = _FakeSignIn()
    win._twitch = fake
    _no_browser(monkeypatch)
    monkeypatch.setattr(twitch_permissions, "choose_level", lambda parent: "chat")
    assert win._connect_twitch() is True
    for _ in range(3):
        await asyncio.sleep(0)
    assert fake.requested == [auth.LEVELS["chat"]]


class _FullService:
    def __init__(self):
        async def token():
            return "tok"
        self.helix = Helix("cid", token)
        self.tokens = auth.TwitchTokens(access_token="tok", refresh_token="r", login="me",
                                        user_id="7", scopes=list(auth.SCOPES))

    def self_author(self):
        return Author(name="me", login="me", user_id="7")


async def test_earlier_full_login_keeps_working(win):
    """PRF-5: a login with all 15 permissions runs commands with no grant/reconnect row."""
    with respx.mock:
        respx.get(f"{BASE}/users").mock(side_effect=lambda request: httpx.Response(
            200, json={"data": [{"id": "2" if request.url.params.get("login") == "alice"
                                 else "1", "login": request.url.params.get("login"),
                                 "display_name": request.url.params.get("login")}]}))
        route = respx.post(f"{BASE}/chat/shoutouts").mock(return_value=httpx.Response(204))
        win._twitch = _FullService()
        tab = win._tabs[0]
        await win._twitch_helix_command(tab, HelixCommand("shoutout", user="bob"))
        assert route.called
        tab.message_model.flush()
        rows = [m.plain for m in tab.message_model.all_messages() if m.is_system]
        assert not any("permission" in row or "Reconnect" in row for row in rows)


# -- grant rows and the grant flow (task 1.2) ---------------------------------------------

from chattersyn.core.bus import bridge  # noqa: E402
from chattersyn.models.message import TextRun  # noqa: E402
from chattersyn.services.commands import ModAction  # noqa: E402
from chattersyn.ui.chat_view import ChatView  # noqa: E402


class _ScopedService(_FullService):
    def __init__(self, scopes):
        super().__init__()
        self.tokens.scopes = list(scopes)


def _system(tab):
    tab.message_model.flush()
    return [m for m in tab.message_model.all_messages() if m.is_system]


def _grant_text(command):
    return f"ChatterSyn needs more Twitch permission for /{command}. Grant permission"


def _assert_grant_row(msg, command, scope):
    assert msg.plain == _grant_text(command)
    links = [run for run in msg.runs if isinstance(run, TextRun) and run.link]
    assert [run.text for run in links] == ["Grant permission"]
    assert twitch_permissions.parse_grant_link(links[0].link) == (command, scope)


def test_grant_link_round_trip():
    url = twitch_permissions.grant_link("slow", "moderator:manage:chat_settings")
    assert url.startswith("chattersyn:grant-twitch?")
    assert twitch_permissions.parse_grant_link(url) == ("slow", "moderator:manage:chat_settings")
    assert twitch_permissions.parse_grant_link("https://example.com") is None
    assert twitch_permissions.parse_grant_link("chattersyn:grant-twitch?command=x") is None


async def test_missing_permission_row_for_slow(win):
    """THM-6: a mod lacking moderator:manage:chat_settings types /slow."""
    with respx.mock:
        users = respx.get(f"{BASE}/users").mock(return_value=httpx.Response(200, json={"data": []}))
        win._twitch = _ScopedService([s for s in auth.LEVELS["moderate"]
                                      if s != auth.CHAT_SETTINGS_SCOPE])
        tab = win._tabs[0]
        await win._twitch_helix_command(tab, HelixCommand("slow", seconds=5))
        assert not users.called
        _assert_grant_row(_system(tab)[-1], "slow", auth.CHAT_SETTINGS_SCOPE)


async def test_chat_level_announce(win):
    """PRF-14."""
    with respx.mock:
        route = respx.post(f"{BASE}/chat/announcements").mock(return_value=httpx.Response(204))
        win._twitch = _ScopedService(auth.LEVELS["chat"])
        tab = win._tabs[0]
        await win._twitch_helix_command(tab, HelixCommand("announce", text="hello"))
        assert not route.called
        _assert_grant_row(_system(tab)[-1], "announce", auth.ANNOUNCEMENTS_SCOPE)


async def test_card_ban_without_permission(win):
    """PRF-13: the user card's Ban runs /ban."""
    with respx.mock:
        route = respx.post(f"{BASE}/moderation/bans").mock(return_value=httpx.Response(200))
        win._twitch = _ScopedService([s for s in auth.LEVELS["moderate"]
                                      if s != auth.MODERATION_SCOPE])
        tab = win._tabs[0]
        await win._twitch_mod(tab, ModAction("ban", "bob"))
        assert not route.called
        _assert_grant_row(_system(tab)[-1], "ban", auth.MODERATION_SCOPE)


def test_chat_view_emits_internal_links(qapp):
    """A chattersyn: link never reaches the browser; the view hands it to the window."""
    view = ChatView(Settings({}))
    got = []
    view.internal_link_activated.connect(got.append)
    url = twitch_permissions.grant_link("raid", auth.RAIDS_SCOPE)
    view._activate_link(url)
    assert got == [url]
    assert view._tooltip_for(("link", url)) == ""  # the internal URL is never shown
    view.deleteLater()


class _GrantTwitch:
    """Sign-in fake for the grant flow."""

    def __init__(self, scopes, *, approve: bool):
        self.requested = []
        self.reconnects = 0
        self.tokens = auth.TwitchTokens(access_token="old", refresh_token="r", login="me",
                                        user_id="7", scopes=list(scopes))
        outer = self

        class Auth:
            async def begin_flow(self, scopes=None):
                outer.requested.append(scopes)
                return "http://example"

            async def wait_for_code(self):
                return object() if approve else None

        self.auth = Auth()

    async def reconnect(self):
        self.reconnects += 1
        return True


async def _click_grant(win, monkeypatch, twitch, command, scope):
    win._twitch = twitch
    _no_browser(monkeypatch)
    tab = win._tabs[0]
    win._on_internal_link(tab, twitch_permissions.grant_link(command, scope))
    for _ in range(5):
        await asyncio.sleep(0)
    return tab


async def test_grant_asks_for_moderate_level(win, monkeypatch):
    """PRF-6."""
    twitch = _GrantTwitch(auth.LEVELS["chat"], approve=False)
    await _click_grant(win, monkeypatch, twitch, "slow", auth.CHAT_SETTINGS_SCOPE)
    assert twitch.requested == [auth.LEVELS["moderate"]]


async def test_grant_asks_for_channel_level(win, monkeypatch):
    """PRF-7."""
    twitch = _GrantTwitch(auth.LEVELS["moderate"], approve=False)
    await _click_grant(win, monkeypatch, twitch, "raid", auth.RAIDS_SCOPE)
    assert twitch.requested == [auth.LEVELS["channel"]]


async def test_declined_grant_keeps_the_login(win, monkeypatch, bridge_slot):
    """PRF-8 / Review Focus 1: no read-only fallback, no reconnect."""
    states = []
    bridge_slot(bridge.auth_state, lambda platform, ok, detail: states.append((platform, ok)))
    twitch = _GrantTwitch(auth.LEVELS["chat"], approve=False)
    await _click_grant(win, monkeypatch, twitch, "slow", auth.CHAT_SETTINGS_SCOPE)
    assert ("twitch", False) not in states
    assert twitch.reconnects == 0
    assert twitch.tokens.access_token == "old"
    assert twitch.tokens.scopes == auth.LEVELS["chat"]


async def test_approved_grant_says_try_again(win, monkeypatch):
    """PRF-63: the command isn't run again."""
    with respx.mock:
        raid = respx.post(f"{BASE}/raids").mock(return_value=httpx.Response(200, json={}))
        twitch = _GrantTwitch(auth.LEVELS["moderate"], approve=True)
        tab = await _click_grant(win, monkeypatch, twitch, "raid", auth.RAIDS_SCOPE)
        assert twitch.reconnects == 1
        assert _system(tab)[-1].plain == "Twitch permission granted — try /raid again."
        assert not raid.called


def test_grant_link_is_drawn_and_clickable(qapp):
    """Final review: the system row must render its "Grant permission" run as a link,
    and a click on it must reach the window (not just the handlers)."""
    from PySide6.QtGui import QTextCursor

    from chattersyn.models.message import Platform

    view = ChatView(Settings({}))
    msg = twitch_permissions.grant_row(Platform.TWITCH, "alice", "raid", auth.RAIDS_SCOPE)
    layout = view._delegate._layout_for(msg, 600, 1.0)
    doc = layout.doc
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
    assert anchors == [("Grant permission", twitch_permissions.grant_link("raid", auth.RAIDS_SCOPE))]
    assert doc.toPlainText() == msg.plain
    cursor = QTextCursor(doc)
    cursor.setPosition(doc.toPlainText().index("Grant") + 2)
    assert cursor.charFormat().anchorHref().startswith("chattersyn:grant-twitch?")
    view.deleteLater()
