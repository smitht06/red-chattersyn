"""EventSubController: the window's Twitch EventSub client (follows, redemptions,
hype trains), whose rows go to the chat and the Activity feed."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QObject

from ..core.async_tools import bridge, spawn
from ..models import Message
from ..services.twitch.dashboard import kinds_for
from ..services.twitch.eventsub import KIND_SCOPE, EventSubClient, Failure, failure_text

if TYPE_CHECKING:
    from .main_window import MainWindow

client_factory = EventSubClient  # tests swap in a fake

_SWITCH = {"follow": "eventsub.show_follows", "redemption": "eventsub.show_redemptions",
           "hype_train": "eventsub.show_hype_trains"}


def shows_in_chat(settings, msg: Message) -> bool:
    """False for an EventSub row whose chat-row switch is off (the feed still
    gets it). Every other row shows."""
    key = _SWITCH.get(msg.extra.get("eventsub") or "")
    return key is None or bool(settings.get(key, True))


class EventSubController(QObject):
    """The EventSub client's lifetime around sign-in, what it receives (open tabs, the
    user's role there, the login's permissions) and the per-channel failure state the
    Activity feed shows. A child of the window."""

    def __init__(self, win: MainWindow):
        super().__init__(win)
        self._win = win
        self.client = None  # the running EventSubClient, if any
        self.login = ""
        self.failures: dict[str, Failure] = {}  # latest per channel
        self.dismissed: dict[str, Failure] = {}  # the failure whose ✕ was clicked

    def _tokens(self):
        return getattr(self._win.twitch, "tokens", None)

    def wanted(self) -> dict[str, frozenset[str]]:
        """Watched channels -> the kinds to receive there: follows where the user is
        broadcaster or moderator, everything on the own channel, and only kinds the
        saved login has the permission for."""
        win = self._win
        tokens = self._tokens()
        if tokens is None:
            return {}
        scopes = set(getattr(tokens, "scopes", None) or [])
        login = (getattr(tokens, "login", "") or "").lower()
        result: dict[str, frozenset[str]] = {}
        for tab in win.notebook.tabs:
            channel = tab.twitch_channel
            if not channel or channel in result:
                continue
            kinds = kinds_for(broadcaster=channel == login,
                              moderator=win.moderation.state.has_twitch_rights(channel))
            kinds = frozenset(k for k in kinds if KIND_SCOPE[k] in scopes)
            if kinds:
                result[channel] = kinds
        return result

    def on_account_changed(self) -> None:
        """Sign-in, a grant, sign-out or Disconnect: start, update or stop the client.
        A saved login is enough: the client reads the service's current Helix when it
        needs it (Settings -> OK rebuilds it; an offline launch creates it later)."""
        win = self._win
        tokens = self._tokens()
        if tokens is None:
            if self.client is not None:
                spawn(self.stop())
            return
        login = getattr(tokens, "login", "") or ""
        if self.client is not None and self.login != login:
            old, self.client = self.client, None  # another account: a fresh session
            self.failures.clear()
            self.dismissed.clear()
            spawn(old.stop())
        if self.client is None:
            holder: list = []

            def on_message(msg: Message) -> None:
                if holder and self.client is holder[0]:  # never a stopped client's rows
                    bridge.message.emit(msg)

            def on_status(channel: str, failure: Failure | None) -> None:
                if holder and self.client is holder[0]:
                    self._on_status(channel, failure)

            def helix():
                return getattr(win.twitch, "helix", None)

            new = client_factory(helix, getattr(tokens, "user_id", ""), on_message, on_status,
                                 user_login=login)
            holder.append(new)
            self.client, self.login = new, login
            new.start()
        self.sync()

    def sync(self) -> None:
        """Tabs, roles or permissions changed: tell the client what to receive."""
        current = self.client
        if current is not None:
            current.set_wanted(self.wanted())

    async def stop(self) -> None:
        """Stop the client and forget its failures."""
        current, self.client = self.client, None
        self.failures.clear()
        self.dismissed.clear()
        if current is not None:
            await current.stop()

    def shutdown(self) -> None:
        """Window closing: stop without waiting."""
        if self.client is not None:
            spawn(self.stop())

    def failure_line(self, channel: str) -> str:
        """The Activity feed's failure line for `channel` ("" for none): its latest
        failure, unless dismissed, naming only events the role and login allow."""
        failure = self.failures.get(channel)
        if failure is None or self.dismissed.get(channel) == failure:
            return ""
        kinds = failure.kinds & self.wanted().get(channel, frozenset())
        return failure_text(kinds, failure.reason) if kinds else ""

    def dismiss(self, channel: str) -> None:
        """The line's ✕: hide this failure until a new one (after recovery, or with
        another reason) arrives. Retries go on."""
        if channel in self.failures:
            self.dismissed[channel] = self.failures[channel]

    def _on_status(self, channel: str, failure: Failure | None) -> None:
        if failure is None:
            self.failures.pop(channel, None)
            self.dismissed.pop(channel, None)  # recovered: the next failure shows again
        else:
            self.failures[channel] = failure
        self._win.dashboard.on_feed_status(channel)
