"""Twitch pinned chat messages (Helix /chat/pins): the answer as a ChatPin, and
the failure rows shown in chat. Qt-free.

Only the broadcaster or a moderator may read or set the pin, and Twitch sends
no IRC or EventSub event when it changes, so the app checks for it (see
ui/pin_controller.py).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Literal

# One-click pin = until the stream ends (None); right-click offers the rest.
PIN_LENGTHS: tuple[int | None, ...] = (None, 60, 300, 600, 1800)

_REASONS = {
    403: "you're not allowed to pin in this channel",
    404: "the message is gone",
    409: "it's already pinned",
    429: "too many pins, try again in a moment",
}


@dataclass
class ChatPin:
    message_id: str
    sender_login: str
    sender_name: str
    pinned_by_name: str
    text: str
    emote_ranges: list[tuple[str, int, int]] = field(default_factory=list)
    ends_at: dt.datetime | None = None  # None = until the stream ends


def _parse_time(value) -> dt.datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def pin_from_helix(entry: dict) -> ChatPin | None:
    """One `data[]` entry of Get Pinned Chat Message; None when unusable."""
    if not isinstance(entry, dict) or not entry.get("message_id"):
        return None
    message = entry.get("message")
    message = message if isinstance(message, dict) else {}
    text, ranges = "", []
    for fragment in message.get("fragments") or []:
        if not isinstance(fragment, dict):
            continue
        piece = str(fragment.get("text") or "")
        emote = fragment.get("emote")
        emote = emote if isinstance(emote, dict) else {}
        if fragment.get("type") == "emote" and emote.get("id"):
            ranges.append((str(emote["id"]), len(text), len(text) + len(piece)))
        text += piece
    if not text:
        text = str(message.get("text") or "")
    return ChatPin(
        message_id=str(entry["message_id"]),
        sender_login=str(entry.get("sender_user_login") or ""),
        sender_name=str(entry.get("sender_user_name") or entry.get("sender_user_login") or ""),
        pinned_by_name=str(entry.get("pinned_by_user_name")
                           or entry.get("pinned_by_user_login") or ""),
        text=text,
        emote_ranges=ranges,
        ends_at=_parse_time(entry.get("ends_at")),
    )


def failure_row(action: Literal["pin", "unpin"], status: int | None) -> str:
    reason = _REASONS.get(status) or f"Twitch said {status if status else 'no answer'}"
    return f"Couldn't {action} the message: {reason}."
