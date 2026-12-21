"""Texts and chat rows for a used-up YouTube quota pool.

"Shared" marks ChatterSyn's own daily quota: the shared pool's run-out while the
Google sign-in uses the built-in client, whose quota everyone using that sign-in
shares. `when` is the resume time as local "HH:MM".
"""

from __future__ import annotations

import datetime as dt

from ..models.message import Message, Platform, TextRun

# The shared-limit row's link: opens Settings on its Accounts page.
SETTINGS_ACCOUNTS_LINK = "chattersyn:settings-accounts"
_SETTINGS_ACCOUNTS = "Settings → Accounts"


def _used_up(shared: bool) -> str:
    return "Shared YouTube quota used up" if shared else "YouTube quota used up"


def status_text(when: str, *, shared: bool) -> str:
    """A waiting tab's YouTube status."""
    return f"{_used_up(shared)} · resumes at {when}"


def block_reason(when: str, *, shared: bool) -> str:
    """The YouTube send toggle's tooltip, and a refused YouTube-only send."""
    return f"{_used_up(shared)} — resumes at {when}"


def _app_store_text(when: str) -> str:
    return ("The App Store version's daily YouTube quota, shared by everyone who uses "
            f"it, is used up until {when}. Your own YouTube API key avoids it: ")


def app_store_row(resume_at: dt.datetime) -> str:
    """The App Store pool's row text, with the resume time as local "HH:MM"."""
    return _app_store_text(resume_at.astimezone().strftime("%H:%M")) + _SETTINGS_ACCOUNTS


def quota_row(channel: str, when: str, *, shared_limit: bool, watch_key: str,
              app_store: bool = False) -> Message:
    """A tab's chat row for a run-out: the App Store pool's row (app_store) or the
    shared-limit row, each with its Settings link, else the plain status text."""
    extra = {"watch_key": watch_key}
    if app_store:
        text = _app_store_text(when)
        msg = Message.system(Platform.YOUTUBE, channel, text + _SETTINGS_ACCOUNTS,
                             extra=extra)
        msg.runs = [TextRun(text), TextRun(_SETTINGS_ACCOUNTS, link=SETTINGS_ACCOUNTS_LINK)]
        return msg
    if not shared_limit:
        return Message.system(Platform.YOUTUBE, channel, status_text(when, shared=False),
                              extra=extra)
    text = (
        "ChatterSyn's daily YouTube quota, shared by everyone who uses its built-in "
        f"Google sign-in, is used up until {when}. Your own YouTube API key (for public "
        "chats) or your own Google client (for everything) avoids it: ")
    msg = Message.system(Platform.YOUTUBE, channel, text + _SETTINGS_ACCOUNTS, extra=extra)
    msg.runs = [TextRun(text), TextRun(_SETTINGS_ACCOUNTS, link=SETTINGS_ACCOUNTS_LINK)]
    return msg
