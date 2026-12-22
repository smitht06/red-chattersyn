"""ui.account_controller: Twitch sign-in, permissions and disconnecting."""

import asyncio
import json
import types
import urllib.parse

import httpx
import pytest
import respx
from fakes import DictStore, texts
from PySide6.QtWidgets import QLabel, QPushButton, QRadioButton

from chattersyn.config import Settings
from chattersyn.core.async_tools import bridge
from chattersyn.models import Author
from chattersyn.services.twitch import auth
from chattersyn.services.twitch.auth import TwitchTokens
from chattersyn.services.twitch.helix import BASE, Helix
from chattersyn.services.twitch.mod_commands import HelixCommand
from chattersyn.services.twitch.service import EXPIRED_MESSAGE, REJECTED_MESSAGE
from chattersyn.services.youtube.auth import TOKEN_KEY, YouTubeAuth
from chattersyn.ui import account_controller
from chattersyn.ui.main_window import MainWindow
from chattersyn.ui.settings_dialog import SettingsDialog

# -- TSR-10/11/25: MainWindow renders Twitch reachability and sign-in rejections. --------


RETRYING = "Twitch: can't reach Twitch — retrying…"


@pytest.fixture
async def win(make_window):
    """Two Twitch tabs: chan and two."""
    return make_window([{"twitch_channel": "chan"}, {"twitch_channel": "two"}])


def _event(state, detail=""):
    return {"platform": "twitch", "channel_id": "", "state": state, "detail": detail}


def _status(win):
    return win.statusBar().currentMessage()


class _Service:
    """Fake TwitchService: start() reports an unreachable Twitch."""

    helix = None

    def __init__(self, tokens=None, on_event=None):
        self.tokens = tokens
        self.unreachable = False
        self.started = False
        self._on_event = on_event

    async def start(self):
        self.started = True
        self.unreachable = True
        self._on_event(_event("unreachable"))


async def test_launch_unreachable_shows_retrying_without_rows(win):  # TSR-10
    service = _Service(TwitchTokens(access_token="a", refresh_token="r", login="red"),
                       on_event=win.router.on_connection_state)
    win.twitch = service
    before = [texts(t, system=True) for t in win.notebook.tabs]
    await win._start_services()
    assert service.started
    assert _status(win) == RETRYING
    assert [texts(t, system=True) for t in win.notebook.tabs] == before
    assert win.accounts.twitch_account_status() == "Connected as red"


async def test_repeated_unreachable_is_idempotent(win):
    win.router.on_connection_state(_event("unreachable"))
    before = [texts(t, system=True) for t in win.notebook.tabs]
    win.router.on_connection_state(_event("unreachable"))
    win.router.on_connection_state(_event("unreachable"))
    assert _status(win) == RETRYING
    assert [texts(t, system=True) for t in win.notebook.tabs] == before


@pytest.mark.parametrize("mode, status", [
    pytest.param("signed_in", "Twitch connected", id="TSR-11"),
    pytest.param("anonymous", "Twitch connected (read-only — connect an account to send)",
                 id="anonymous"),
])
async def test_connect_after_retrying_shows_status(win, mode, status):
    win.router.on_connection_state(_event("unreachable"))
    win.router.on_connection_state(_event("connected", mode))
    assert _status(win) == status
    assert not win.accounts.twitch_retrying


@pytest.mark.parametrize("mode", ["signed_in", "anonymous"])
async def test_connect_without_retrying_keeps_status(win, mode):
    win.statusBar().showMessage("something else")
    win.router.on_connection_state(_event("connected", mode))
    assert _status(win) == "something else"


async def test_other_platform_events_are_ignored(win):
    win.router.on_connection_state({"platform": "youtube", "state": "unreachable"})
    assert not win.accounts.twitch_retrying


async def test_rejection_outranks_retrying(win):  # TSR-25
    win.router.on_connection_state(_event("unreachable"))
    win.router.on_auth_state("twitch", False, EXPIRED_MESSAGE)
    win.router.on_connection_state(_event("connected", "anonymous"))
    assert _status(win) == EXPIRED_MESSAGE
    assert "Twitch connected" not in _status(win)
    for tab in win.notebook.tabs:
        assert texts(tab, system=True).count(EXPIRED_MESSAGE) == 1


async def test_launch_status_does_not_overwrite_rejection(win):  # TSR-25 via start()
    class Rejecting(_Service):
        async def start(self):
            self.unreachable = False
            win.router.on_auth_state("twitch", False, EXPIRED_MESSAGE)

    win.twitch = Rejecting()
    await win._start_services()
    assert _status(win) == EXPIRED_MESSAGE


async def test_launch_status_shown_when_reachable(win):
    class Fine(_Service):
        async def start(self):
            self.unreachable = False

    win.twitch = Fine()
    await win._start_services()
    assert _status(win).startswith("Twitch connected (read-only")


async def test_old_texts_keep_their_prefix(win):
    win.router.on_auth_state("twitch", False, "signed out — read-only mode")
    assert _status(win) == "twitch: signed out — read-only mode"
    assert "twitch: signed out — read-only mode" in texts(win.notebook.tabs[0], system=True)


async def test_settings_row_shows_problem_until_signed_in_connect(win):
    win.twitch = types.SimpleNamespace(tokens=None)
    assert win.accounts.twitch_account_status() == "Not connected"
    win.router.on_auth_state("twitch", False, EXPIRED_MESSAGE)
    assert win.accounts.twitch_account_status() == f"Not connected — {EXPIRED_MESSAGE}"
    win.router.on_connection_state(_event("connected", "anonymous"))
    assert win.accounts.twitch_account_status() == f"Not connected — {EXPIRED_MESSAGE}"
    win.router.on_connection_state(_event("connected", "signed_in"))
    assert win.accounts.twitch_account_status() == "Not connected"


async def test_successful_connect_flow_clears_problem(win):
    win.twitch = types.SimpleNamespace(tokens=None)
    win.router.on_auth_state("twitch", False, EXPIRED_MESSAGE)
    win.router.on_auth_state("twitch", True, "connected")
    assert win.accounts.twitch_account_status() == "Not connected"


async def test_problem_ignored_while_service_holds_tokens(win):
    win.twitch = types.SimpleNamespace(tokens=TwitchTokens(access_token="a", login="red"))
    win.router.on_auth_state("twitch", False, EXPIRED_MESSAGE)
    assert win.accounts.twitch_account_status() == "Connected as red"


async def test_bridge_signal_is_wired(qapp, qsettings, monkeypatch):
    from chattersyn.ui import main_window as mw

    async def noop(self):
        pass

    monkeypatch.setattr(mw.MainWindow, "_start_services", noop)
    w = MainWindow(Settings({"tabs": [{"twitch_channel": "chan"}]}), demo=False,
                   qsettings=qsettings)
    try:
        bridge.connection_state.emit(_event("unreachable"))
        assert _status(w) == RETRYING
    finally:
        w.close()


@pytest.mark.parametrize("text", [
    "signed out — read-only mode",
    "sign-in failed or timed out",
    "sign-in succeeded but the token refresh failed — try connecting again",
])
async def test_unannounced_failures_stay_out_of_the_account_row(win, text):
    win.twitch = types.SimpleNamespace(tokens=None)
    win.router.on_connection_state(_event("unreachable"))
    win.router.on_auth_state("twitch", False, text)
    assert win.accounts.twitch_account_status() == "Not connected"
    assert not win.accounts.twitch_retrying
    assert win.statusBar().currentMessage() == f"twitch: {text}"


async def test_rejected_message_is_stored(win):
    win.twitch = types.SimpleNamespace(tokens=None)
    win.router.on_auth_state("twitch", False, REJECTED_MESSAGE)
    assert win.accounts.twitch_account_status() == f"Not connected — {REJECTED_MESSAGE}"


async def test_old_login_keeps_working_AVF_66(win, monkeypatch):
    """AVF-66: a login from before the block permissions starts and connects with no reconnect prompt."""
    from PySide6.QtWidgets import QDialog, QMessageBox

    from chattersyn.ui import account_controller
    asked = []
    monkeypatch.setattr(account_controller, "choose_level", lambda parent: asked.append(1))
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: asked.append(args))
    monkeypatch.setattr(QMessageBox, "question", lambda *args: asked.append(args))
    service = _Service(TwitchTokens(access_token="a", refresh_token="r", login="red",
                                    scopes=["chat:read", "chat:edit"]),
                       on_event=win.router.on_connection_state)
    service.start = _connected_start(service)
    win.twitch = service
    await win._start_services()
    win.router.on_auth_state("twitch", True, "connected")
    rows = [row for tab in win.notebook.tabs for row in texts(tab, system=True)]
    assert not any("ermission" in row or "econnect" in row for row in rows)
    assert asked == []
    assert not [d for d in win.findChildren(QDialog) if d.isVisible()]
    assert win.accounts.twitch_account_status() == "Connected as red"


def _connected_start(service):
    async def start():
        service.started = True
        service._on_event(_event("connected", "signed_in"))
    return start


# -- Disconnect revokes access (accounts capability): PRF-10, PRF-11, PRF-12. ------------


REVOKE = "https://oauth2.googleapis.com/revoke"
NOTE = "Disconnecting also signs ChatterSyn out of YouTube on your other computers."




def _blob():
    return json.dumps({"token": "acc-old", "refresh_token": "ref-old",
                       "token_uri": "https://oauth2.googleapis.com/token",
                       "client_id": "cid", "client_secret": "s",
                       "expiry": "2020-01-01T00:00:00Z"})


async def _disconnect_youtube(win, store):
    win.youtube = types.SimpleNamespace(auth=YouTubeAuth(None, store))
    win.accounts.disconnect_youtube_account()
    for _ in range(10):
        await asyncio.sleep(0)


@respx.mock
async def test_youtube_disconnect_revokes(win):
    """PRF-10: Google's revoke for the stored token; the stored sign-in is gone."""
    route = respx.post(REVOKE).mock(return_value=httpx.Response(200))
    store = DictStore({TOKEN_KEY: _blob()})
    await _disconnect_youtube(win, store)
    assert route.called
    assert "token=ref-old" in route.calls.last.request.content.decode()
    assert TOKEN_KEY not in store.data


@respx.mock
async def test_youtube_disconnect_offline_still_deletes(win):
    """PRF-11 (YouTube)."""
    respx.post(REVOKE).mock(side_effect=httpx.ConnectError("network down"))
    store = DictStore({TOKEN_KEY: _blob()})
    await _disconnect_youtube(win, store)
    assert TOKEN_KEY not in store.data


@respx.mock
async def test_revoke_reports_failure_without_raising():
    respx.post(REVOKE).mock(side_effect=httpx.ConnectError("network down"))
    assert await YouTubeAuth(None, DictStore()).revoke("ref-old") is False


def test_youtube_disconnect_note(qapp, tmp_path):
    """PRF-12."""
    dialog = SettingsDialog(Settings({}), tmp_path)
    assert NOTE in [label.text() for label in dialog.findChildren(QLabel)]
    dialog.deleteLater()


def test_settings_status_reads_not_connected_at_once(qapp, tmp_path):
    """PRF-9/PRF-11: the status doesn't wait for the revoke."""
    dialog = SettingsDialog(Settings({}), tmp_path, disconnect_twitch=lambda: None,
                            disconnect_youtube=lambda: None)
    dialog.set_twitch_status("Connected as me")
    dialog._on_disconnect_twitch()
    dialog._on_disconnect_youtube()
    assert dialog._twitch_status_label.text() == "Not connected"
    assert dialog._youtube_status_label.text() == "Not connected"
    dialog.deleteLater()


# -- Twitch permission levels at sign-in (accounts capability): PRF-1..5, THM-7, TUF-9. ---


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




async def _requested_scopes(scopes):
    twitch_auth = auth.TwitchAuth("cid", DictStore(), ports=(0,))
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
    """AVF-65: the Chat level holds chat:read, chat:edit and both block scopes; the chooser says so."""
    assert auth.LEVELS["chat"] == [
        "chat:read", "chat:edit", auth.BLOCKS_READ_SCOPE, auth.BLOCKS_MANAGE_SCOPE]
    assert auth.BLOCKS_READ_SCOPE == "user:read:blocked_users"
    assert auth.BLOCKS_MANAGE_SCOPE == "user:manage:blocked_users"
    for level in ("moderate", "channel"):
        assert {auth.BLOCKS_READ_SCOPE, auth.BLOCKS_MANAGE_SCOPE} <= set(auth.LEVELS[level])
    dialog = account_controller.PermissionChooser()
    lines = [label.text() for label in dialog.findChildren(QLabel)]
    assert "Read and send chat messages, and block people." in lines
    dialog.deleteLater()


def test_level_for_block_scope_is_chat():
    """A missing block permission is granted at the Chat level, keeping the login's scopes."""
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
    dialog = account_controller.PermissionChooser()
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
    win.twitch = fake
    opened = _no_browser(monkeypatch)
    monkeypatch.setattr(account_controller, "choose_level", lambda parent: None)
    assert win.accounts.connect_twitch() is False
    await asyncio.sleep(0)
    assert fake.requested == [] and opened == []


async def test_continue_signs_in_with_the_level(win, monkeypatch):
    """PRF-2 through the window: the chosen level is what sign-in asks for."""
    fake = _FakeSignIn()
    win.twitch = fake
    _no_browser(monkeypatch)
    monkeypatch.setattr(account_controller, "choose_level", lambda parent: "chat")
    assert win.accounts.connect_twitch() is True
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
        win.twitch = _FullService()
        tab = win.notebook.tabs[0]
        await win.input.twitch_helix_command(tab, HelixCommand("shoutout", user="bob"))
        assert route.called
        tab.message_model.flush()
        rows = [m.plain for m in tab.message_model.all_messages() if m.is_system]
        assert not any("permission" in row or "Reconnect" in row for row in rows)


# -- grant rows and the grant flow (task 1.2) ---------------------------------------------

from chattersyn.models import TextRun  # noqa: E402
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
    assert account_controller.parse_grant_link(links[0].link) == (command, scope)


def test_grant_link_round_trip():
    url = account_controller.grant_link("slow", "moderator:manage:chat_settings")
    assert url.startswith("chattersyn:grant-twitch?")
    assert account_controller.parse_grant_link(url) == ("slow", "moderator:manage:chat_settings")
    assert account_controller.parse_grant_link("https://example.com") is None
    assert account_controller.parse_grant_link("chattersyn:grant-twitch?command=x") is None


async def test_missing_permission_row_for_slow(win):
    """THM-6: a mod lacking moderator:manage:chat_settings types /slow."""
    with respx.mock:
        users = respx.get(f"{BASE}/users").mock(return_value=httpx.Response(200, json={"data": []}))
        win.twitch = _ScopedService([s for s in auth.LEVELS["moderate"]
                                      if s != auth.CHAT_SETTINGS_SCOPE])
        tab = win.notebook.tabs[0]
        await win.input.twitch_helix_command(tab, HelixCommand("slow", seconds=5))
        assert not users.called
        _assert_grant_row(_system(tab)[-1], "slow", auth.CHAT_SETTINGS_SCOPE)


async def test_chat_level_announce(win):
    """PRF-14."""
    with respx.mock:
        route = respx.post(f"{BASE}/chat/announcements").mock(return_value=httpx.Response(204))
        win.twitch = _ScopedService(auth.LEVELS["chat"])
        tab = win.notebook.tabs[0]
        await win.input.twitch_helix_command(tab, HelixCommand("announce", text="hello"))
        assert not route.called
        _assert_grant_row(_system(tab)[-1], "announce", auth.ANNOUNCEMENTS_SCOPE)


async def test_card_ban_without_permission(win):
    """PRF-13: the user card's Ban runs /ban."""
    with respx.mock:
        route = respx.post(f"{BASE}/moderation/bans").mock(return_value=httpx.Response(200))
        win.twitch = _ScopedService([s for s in auth.LEVELS["moderate"]
                                      if s != auth.MODERATION_SCOPE])
        tab = win.notebook.tabs[0]
        await win.input.twitch_mod(tab, ModAction("ban", "bob"))
        assert not route.called
        _assert_grant_row(_system(tab)[-1], "ban", auth.MODERATION_SCOPE)


def test_chat_view_emits_internal_links(qapp):
    """A chattersyn: link never reaches the browser; the view hands it to the window."""
    view = ChatView(Settings({}))
    got = []
    view.internal_link_activated.connect(got.append)
    url = account_controller.grant_link("raid", auth.RAIDS_SCOPE)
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
    win.twitch = twitch
    _no_browser(monkeypatch)
    tab = win.notebook.tabs[0]
    win.accounts.on_internal_link(tab, account_controller.grant_link(command, scope))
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
    """The row's "Grant permission" is drawn as a link, and a click reaches the window."""
    from PySide6.QtGui import QTextCursor

    from chattersyn.models import Platform

    view = ChatView(Settings({}))
    msg = account_controller.grant_row(Platform.TWITCH, "alice", "raid", auth.RAIDS_SCOPE)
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
    assert anchors == [("Grant permission", account_controller.grant_link("raid", auth.RAIDS_SCOPE))]
    assert doc.toPlainText() == msg.plain
    cursor = QTextCursor(doc)
    cursor.setPosition(doc.toPlainText().index("Grant") + 2)
    assert cursor.charFormat().anchorHref().startswith("chattersyn:grant-twitch?")
    view.deleteLater()
