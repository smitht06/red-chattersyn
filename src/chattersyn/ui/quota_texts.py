"""Texts and chat rows for a used-up YouTube quota pool.

"Shared" marks ChatterSyn's own daily quota: the shared pool's run-out while the
Google sign-in uses the built-in client, whose quota everyone using that sign-in
shares. `when` is the resume time as local "HH:MM".
"""

from __future__ import annotations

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


def quota_row(channel: str, when: str, *, shared_limit: bool, watch_key: str) -> Message:
    """A tab's chat row for a run-out: the shared-limit row with its Settings link
    (shared_limit), else the plain status text."""
    extra = {"watch_key": watch_key}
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
