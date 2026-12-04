"""EventSub wiring for MainWindow (twitch-eventsub capability): which channels
and kinds to receive (open tabs, the user's role there, the login's
permissions), the client's lifetime around sign-in, its rows on the bridge, and
the per-channel failure state the dashboard's Activity feed shows."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..core.bus import bridge
from ..core.tasks import spawn
from ..models.message import Message
from ..services.twitch.dashboard import kinds_for
from ..services.twitch.eventsub import KIND_SCOPE, EventSubClient, Failure, failure_text

client_factory = EventSubClient  # tests swap in a fake


@dataclass
class EventSubState:
    client: object | None = None
    login: str = ""
    failures: dict[str, Failure] = field(default_factory=dict)  # latest per channel
    dismissed: dict[str, Failure] = field(default_factory=dict)  # failure whose ✕ was clicked


def _state(win) -> EventSubState:
    state = getattr(win, "_eventsub_state", None)
    if state is None:
        state = win._eventsub_state = EventSubState()
    return state


def client(win):
    return _state(win).client


def _tokens(win):
    return getattr(getattr(win, "_twitch", None), "tokens", None)


def wanted(win) -> dict[str, frozenset[str]]:
    """Watched channels -> the kinds to receive there: follows where the user is
    broadcaster or moderator, everything on the own channel, and only kinds the
    saved login has the permission for."""
    tokens = _tokens(win)
    if tokens is None:
        return {}
    scopes = set(getattr(tokens, "scopes", None) or [])
    login = (getattr(tokens, "login", "") or "").lower()
    result: dict[str, frozenset[str]] = {}
    for tab in win._tabs:
        channel = tab.twitch_channel
        if not channel or channel in result:
            continue
        kinds = kinds_for(broadcaster=channel == login,
                          moderator=win._moderation.has_twitch_rights(channel))
        kinds = frozenset(k for k in kinds if KIND_SCOPE[k] in scopes)
        if kinds:
            result[channel] = kinds
    return result


def on_account_changed(win) -> None:
    """Sign-in, a grant, sign-out or Disconnect: start, update or stop the client.
    A saved login is enough: the client reads the service's current Helix when it
    needs it (Settings -> OK rebuilds it; an offline launch creates it later)."""
    tokens = _tokens(win)
    state = _state(win)
    if tokens is None:
        if state.client is not None:
            spawn(stop(win))
        return
    login = getattr(tokens, "login", "") or ""
    if state.client is not None and state.login != login:
        old, state.client = state.client, None  # another account: a fresh session
        state.failures.clear()
        state.dismissed.clear()
        spawn(old.stop())
    if state.client is None:
        holder: list = []

        def on_message(msg: Message) -> None:
            if holder and _state(win).client is holder[0]:  # never a stopped client's rows
                bridge.message.emit(msg)

        def on_status(channel: str, failure: Failure | None) -> None:
            if holder and _state(win).client is holder[0]:
                _on_status(win, channel, failure)

        def helix():
            return getattr(getattr(win, "_twitch", None), "helix", None)

        new = client_factory(helix, getattr(tokens, "user_id", ""), on_message, on_status,
                             user_login=login)
        holder.append(new)
        state.client, state.login = new, login
        new.start()
    sync(win)


def sync(win) -> None:
    """Tabs, roles or permissions changed: tell the client what to receive."""
    current = _state(win).client
    if current is not None:
        current.set_wanted(wanted(win))


async def stop(win) -> None:
    state = _state(win)
    current, state.client = state.client, None
    state.failures.clear()
    state.dismissed.clear()
    if current is not None:
        await current.stop()


def shutdown(win) -> None:
    """Window closing: stop without waiting."""
    if _state(win).client is not None:
        spawn(stop(win))


_SWITCH = {"follow": "eventsub.show_follows", "redemption": "eventsub.show_redemptions",
           "hype_train": "eventsub.show_hype_trains"}


def shows_in_chat(settings, msg: Message) -> bool:
    """False for an EventSub row whose chat-row switch is off (the feed still
    gets it). Every other row shows."""
    key = _SWITCH.get(msg.extra.get("eventsub") or "")
    return key is None or bool(settings.get(key, True))


def failure_line(win, channel: str) -> str:
    """The Activity feed's failure line for `channel` ("" for none): its latest
    failure, unless dismissed, naming only events the role and login allow."""
    state = _state(win)
    failure = state.failures.get(channel)
    if failure is None or state.dismissed.get(channel) == failure:
        return ""
    kinds = failure.kinds & wanted(win).get(channel, frozenset())
    return failure_text(kinds, failure.reason) if kinds else ""


def dismiss(win, channel: str) -> None:
    """The line's ✕: hide this failure until a new one (after recovery, or with
    another reason) arrives. Retries go on."""
    state = _state(win)
    if channel in state.failures:
        state.dismissed[channel] = state.failures[channel]


def _on_status(win, channel: str, failure: Failure | None) -> None:
    state = _state(win)
    if failure is None:
        state.failures.pop(channel, None)
        state.dismissed.pop(channel, None)  # recovered: the next failure shows again
    else:
        state.failures[channel] = failure
    from . import dashboard_controller  # here: dashboard_controller imports this module
    dashboard_controller.on_feed_status(win, channel)
