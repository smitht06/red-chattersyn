"""Chat pins for the main window: real Twitch pins where the user may pin
(broadcaster or moderator, sign-in with the chat-messages permission), local
pins everywhere else, and one shared check every 30 seconds per channel for
the channel's current pin. Twitch announces pin changes nowhere (no IRC, no
EventSub), so checking is the only way to see pins made on twitch.tv.

A per-channel generation counter makes a check that was already in flight
when the user pinned or unpinned throw its (now stale) answer away.
MainWindow keeps thin delegates; the state lives on `win._chat_pins`.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ..core.tasks import spawn
from ..models.message import Message, Platform
from ..services.twitch import auth
from ..services.twitch.helix import HelixError
from ..services.twitch.pins import ChatPin, failure_row, pin_from_helix

if TYPE_CHECKING:
    from .tab import Tab

log = logging.getLogger(__name__)

PIN_CHECK_SECONDS = 30


@dataclass
class PinState:
    broadcaster_ids: dict[str, str] = field(default_factory=dict)
    generation: dict[str, int] = field(default_factory=dict)
    pins: dict[str, ChatPin | None] = field(default_factory=dict)


def _state(win) -> PinState:
    state = getattr(win, "_chat_pins", None)
    if state is None:
        state = win._chat_pins = PinState()
    return state


def _helix_and_tokens(win):
    twitch = getattr(win, "_twitch", None)
    helix = getattr(twitch, "helix", None) if twitch is not None else None
    tokens = getattr(twitch, "tokens", None) if twitch is not None else None
    return helix, tokens


def may_pin(win, channel: str) -> bool:
    """Broadcaster or moderator of `channel`, signed in with the permission."""
    helix, tokens = _helix_and_tokens(win)
    if not channel or helix is None or tokens is None or not getattr(tokens, "user_id", ""):
        return False
    if auth.CHAT_MESSAGES_SCOPE not in (getattr(tokens, "scopes", None) or []):
        return False
    return win._moderation.has_twitch_rights(channel)


def pin_mode(win, tab: Tab, msg: Message) -> str:
    """"real" for a Twitch row in a channel where the user may pin, else "local"."""
    if msg.platform is Platform.TWITCH and may_pin(win, tab.twitch_channel):
        return "real"
    return "local"


async def broadcaster_id(win, channel: str) -> str | None:
    state = _state(win)
    if channel not in state.broadcaster_ids:
        helix, _ = _helix_and_tokens(win)
        user = await helix.user_by_login(channel)
        if not user or not user.get("id"):
            return None
        state.broadcaster_ids[channel] = str(user["id"])
    return state.broadcaster_ids[channel]


def _bump(win, channel: str) -> None:
    state = _state(win)
    state.generation[channel] = state.generation.get(channel, 0) + 1


def _same(a: ChatPin | None, b: ChatPin | None) -> bool:
    if a is None or b is None:
        return a is b
    return (a.message_id, a.ends_at, a.pinned_by_name, a.text) == (
        b.message_id, b.ends_at, b.pinned_by_name, b.text)


def _apply(win, channel: str, pin: ChatPin | None, *, force: bool = False) -> None:
    """Show `pin` (or no pin) in every tab on `channel`."""
    _state(win).pins[channel] = pin
    for tab in win._tabs:
        if tab.twitch_channel != channel:
            continue
        if not force and _same(tab.pin_banner.twitch_pin(), pin):
            continue  # per tab: a tab opened later still gets the known pin
        chat_msg = tab.view.message_model.message_by_id(pin.message_id) if pin else None
        tab.pin_banner.set_twitch_pin(pin, chat_msg)


def _pin_from_message(win, msg: Message, duration: int | None) -> ChatPin:
    twitch = getattr(win, "_twitch", None)
    me = twitch.self_author() if twitch is not None and hasattr(twitch, "self_author") else None
    author = msg.author
    ends_at = (dt.datetime.now(dt.UTC) + dt.timedelta(seconds=duration)
               if duration is not None else None)
    return ChatPin(
        message_id=msg.id,
        sender_login=author.login if author else "",
        sender_name=author.name if author else "",
        pinned_by_name=me.name if me is not None else "",
        text=msg.plain,
        ends_at=ends_at,
    )


async def pin(win, tab: Tab, msg: Message, duration) -> None:
    """The hover button / Moderate menu: a real pin where possible, else local."""
    if duration == "local" or pin_mode(win, tab, msg) != "real":
        tab.show_local_pin(msg)
        return
    channel = tab.twitch_channel
    helix, tokens = _helix_and_tokens(win)
    try:
        broadcaster = await broadcaster_id(win, channel)
        if broadcaster is None:
            win._twitch_note(tab, failure_row("pin", None))
            return
        await helix.pin_chat_message(broadcaster, tokens.user_id, msg.id, duration)
    except asyncio.CancelledError:
        raise
    except HelixError as exc:
        win._twitch_note(tab, failure_row("pin", exc.status))
        return
    except Exception as exc:
        log.warning("pin failed in %s: %s", channel, exc)
        win._twitch_note(tab, failure_row("pin", None))
        return
    _bump(win, channel)
    _apply(win, channel, _pin_from_message(win, msg, duration), force=True)
    spawn(check_channel(win, channel))  # Twitch's own end time and pinner


async def unpin(win, tab: Tab, message_id: str) -> None:
    """The banner's × on the Twitch pin row."""
    channel = tab.twitch_channel
    if not may_pin(win, channel):
        win._twitch_note(tab, failure_row("unpin", 403))
        return
    helix, tokens = _helix_and_tokens(win)
    try:
        broadcaster = await broadcaster_id(win, channel)
        if broadcaster is None:
            win._twitch_note(tab, failure_row("unpin", None))
            return
        await helix.unpin_chat_message(broadcaster, tokens.user_id, message_id)
    except asyncio.CancelledError:
        raise
    except HelixError as exc:
        win._twitch_note(tab, failure_row("unpin", exc.status))
        return
    except Exception as exc:
        log.warning("unpin failed in %s: %s", channel, exc)
        win._twitch_note(tab, failure_row("unpin", None))
        return
    _bump(win, channel)
    _apply(win, channel, None, force=True)
    spawn(check_channel(win, channel))


async def unpin_current(win, tab: Tab) -> None:
    """/unpin: ask Twitch for the current pin, then unpin it."""
    channel = tab.twitch_channel
    _, tokens = _helix_and_tokens(win)
    if (tokens is not None and channel and win._moderation.has_twitch_rights(channel)
            and auth.CHAT_MESSAGES_SCOPE not in (getattr(tokens, "scopes", None) or [])):
        win._grant_note(tab, "unpin", auth.CHAT_MESSAGES_SCOPE)  # rights, no permission
        return
    if not may_pin(win, channel):
        win._twitch_note(tab, failure_row("unpin", 403))
        return
    helix, tokens = _helix_and_tokens(win)
    try:
        broadcaster = await broadcaster_id(win, channel)
        if broadcaster is None:  # couldn't look the channel up: not "no pin"
            win._twitch_note(tab, failure_row("unpin", None))
            return
        entry = await helix.get_chat_pin(broadcaster, tokens.user_id)
    except asyncio.CancelledError:
        raise
    except HelixError as exc:
        win._twitch_note(tab, failure_row("unpin", exc.status))
        return
    except Exception as exc:
        log.warning("unpin lookup failed in %s: %s", channel, exc)
        win._twitch_note(tab, failure_row("unpin", None))
        return
    current = pin_from_helix(entry) if entry else None
    if current is None:
        win._twitch_note(tab, "There's no pinned message.")
        return
    await unpin(win, tab, current.message_id)


async def check_channel(win, channel: str) -> None:
    """Ask Twitch for `channel`'s pin; a failure changes nothing."""
    state = _state(win)
    if not may_pin(win, channel):
        if state.pins.get(channel) is not None:
            _apply(win, channel, None)  # rights lost: Twitch won't tell us any more
        return
    generation = state.generation.get(channel, 0)
    helix, tokens = _helix_and_tokens(win)
    try:
        broadcaster = await broadcaster_id(win, channel)
        if broadcaster is None:
            return
        entry = await helix.get_chat_pin(broadcaster, tokens.user_id)
        current = pin_from_helix(entry) if entry else None
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # network/HTTP/odd answer: keep the banner, try next time
        log.info("pin check failed for %s: %s", channel, exc)
        return
    if state.generation.get(channel, 0) != generation:
        return  # a pin/unpin from ChatterSyn happened meanwhile: this answer is stale
    _apply(win, channel, current)


async def check_all(win) -> None:
    """One round: each channel shown in a tab, once."""
    channels = sorted({tab.twitch_channel for tab in win._tabs if tab.twitch_channel})
    for channel in channels:
        await check_channel(win, channel)


async def check_loop(win) -> None:
    while True:
        try:
            await check_all(win)
        except asyncio.CancelledError:
            raise
        except Exception:  # never let one bad round end the checks for the session
            log.exception("pin check round failed")
        await asyncio.sleep(PIN_CHECK_SECONDS)
