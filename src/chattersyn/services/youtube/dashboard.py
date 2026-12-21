"""Texts and rules of the dashboard's YouTube section (youtube-dashboard
capability); YouTube entries in the Activity feed live in services/feed_text.py.
No widgets: the controller formats times and passes them in."""

from __future__ import annotations

from chattersyn.services.feed_text import count_text as _count

from .service import WatchState

DEFAULT_REGION = "US"
DEFAULT_LANGUAGE = "en"

# States that keep the last answer to "may the user edit this stream?": the
# stream is being checked again, waits for quota, or its chat went away, but
# nothing says it stopped being live or scheduled.
_KEEPS_EDITABLE = {WatchState.RESOLVING, WatchState.QUOTA_EXHAUSTED, WatchState.UNAVAILABLE}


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
