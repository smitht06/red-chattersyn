"""Texts and rules of the dashboard's YouTube section and of YouTube entries in
the Activity feed (youtube-dashboard capability). No widgets: the controller
formats times and passes them in."""

from __future__ import annotations

from chattersyn.models.message import Message

from .service import WatchState

DEFAULT_REGION = "US"
DEFAULT_LANGUAGE = "en"

# States that keep the last answer to "may the user edit this stream?": the
# stream is being checked again, waits for quota, or its chat went away, but
# nothing says it stopped being live or scheduled.
_KEEPS_EDITABLE = {WatchState.RESOLVING, WatchState.QUOTA_EXHAUSTED, WatchState.UNAVAILABLE}


def _count(n: int, word: str) -> str:
    return f"{n:,} {word}" if n == 1 else f"{n:,} {word}s"


def _int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def feed_text(msg: Message) -> str | None:
    """The Activity feed text of a YouTube chat item; None for items that get
    no entry (chat, received gifted memberships, anything else)."""
    extra = msg.extra
    kind = extra.get("youtube_type", "")
    if kind in ("superChatEvent", "superStickerEvent"):
        amount = (extra.get("superchat") or {}).get("amountDisplayString", "")
        what = "Super Chat" if kind == "superChatEvent" else "Super Sticker"
        return f"sent a {what}: {amount}"
    details = extra.get("membership") or {}
    if kind == "newSponsorEvent":
        if details.get("isUpgrade"):
            level = details.get("memberLevelName") or ""
            return f"upgraded membership to {level}" if level else "upgraded membership"
        return "became a member"
    if kind == "memberMilestoneChatEvent":
        return f"member for {_count(_int(details.get('memberMonth')), 'month')}"
    if kind == "membershipGiftingEvent":
        return f"gifted {_count(_int(details.get('giftMembershipsCount')), 'membership')}"
    return None


def likes_text(n: int | None) -> str:
    return "" if n is None else _count(n, "like")


def subscribers_text(count: int | None, hidden: bool) -> str:
    if hidden:
        return "Subscribers hidden"
    return "" if count is None else _count(count, "subscriber")


def state_text(state: WatchState, *, scheduled: str = "", resume: str = "",
               shared: bool = False) -> str:
    """The section's line for a not-live state ("" for LIVE and for sign-in
    needed, which shows the Connect YouTube link instead). `shared`: the wait is
    for the built-in Google client's shared quota."""
    quota = "shared YouTube quota" if shared else "YouTube quota"
    return {
        WatchState.RESOLVING: "Checking…",
        WatchState.UPCOMING: f"Scheduled for {scheduled}" if scheduled else "Scheduled",
        WatchState.OFFLINE: "Offline",
        WatchState.ENDED: "Stream ended",
        WatchState.NOT_FOUND: "Channel not found",
        WatchState.UNAVAILABLE: "Chat unavailable",
        WatchState.QUOTA_EXHAUSTED: f"Waiting for {quota} until {resume}",
    }.get(state, "")


def region_and_language(locale_name: str) -> tuple[str, str]:
    """("DE", "de") for "de_DE"; the United States and English stand in for a
    missing country or language ("C", "en")."""
    base = locale_name.split(".")[0].split("@")[0]
    language, _, country = base.partition("_")
    if not language.isalpha() or language == "C" or language == "POSIX":
        language = DEFAULT_LANGUAGE
    country = country.upper() if len(country) == 2 and country.isalpha() else DEFAULT_REGION
    return country, language.lower()


def next_editable(own: bool, state: WatchState, was_editable: bool) -> bool:
    """May the user edit the stream after `state`? Live or scheduled own
    streams yes; a re-check, quota wait or vanished chat keeps the last answer."""
    if not own:
        return False
    if state in (WatchState.LIVE, WatchState.UPCOMING):
        return True
    if state in _KEEPS_EDITABLE:
        return was_editable
    return False
