"""Moderation rights for the user card's mod actions (moderation capability):
which YouTube channels the signed-in account owns, the identity retry, and the
YouTube ban, unban, hide and delete actions. Functions take the MainWindow; the
state stays on it (`_moderation`)."""

from __future__ import annotations

import asyncio
import logging

from ..models.message import Message, MessageFlags, Platform
from . import (
    youtube_dashboard_controller,
)
from .tab import Tab

log = logging.getLogger(__name__)

IDENTITY_RETRY_SECONDS = 300.0  # pause between YouTube identity retry attempts


def refresh_youtube_ownership(win) -> None:
    """Re-run the owner check once the connected identity is known
    (identity loads after a LIVE event when connecting mid-stream)."""
    if win._youtube is None or not win._youtube.self_channel_id():
        return
    for tab in win._tabs:
        if tab.youtube_live_chat_id and tab.youtube_channel_id:
            win._moderation.set_youtube_owner(
                tab.youtube_live_chat_id,
                win._youtube.owns_channel(tab.youtube_channel_id))
    youtube_dashboard_controller.on_identity_changed(win)  # own stream: editable now


async def retry_identity(win) -> None:
    """Identity fetch failed at startup: retry until it resolves (or the
    account signs out), re-checking ownership for every live tab after
    each attempt. LIVE events won't re-trigger on a stable reader
    connection, so the loop owns its cadence."""
    if win._youtube is None:
        return
    while win._youtube.tokens is not None:
        await win._youtube.load_identity()
        win._refresh_youtube_ownership()
        if win._youtube.self_channel_id():
            return
        await asyncio.sleep(IDENTITY_RETRY_SECONDS)


async def yt_ban(win, tab: Tab, channel_id: str, duration: int = 0) -> None:
    """liveChatBans.insert (permanent, or `duration` seconds). The ban id
    comes back in the insert response and is remembered for Unban; the
    live chat itself emits the ban event, so only failures add a row."""
    assert win._youtube is not None
    lcid = tab.youtube_live_chat_id
    if not lcid:
        yt_note(win, tab, "no live chat connected — ban not sent")
        return
    try:
        resp = await win._youtube.api.live_chat_ban(lcid, channel_id, duration=duration)
    except Exception as exc:
        yt_note(win, tab, f"YouTube ban failed: {exc}")
        return
    ban_id = resp.get("id") if isinstance(resp, dict) else None
    if ban_id:
        win._moderation.remember_youtube_ban(lcid, channel_id, ban_id)


async def yt_unban(win, tab: Tab, channel_id: str, name: str) -> None:
    """liveChatBans.delete with the remembered ban id."""
    assert win._youtube is not None
    lcid = tab.youtube_live_chat_id
    if not lcid:
        yt_note(win, tab, "no live chat connected — unban not sent")
        return
    ban_id = win._moderation.youtube_ban_id(lcid, channel_id)
    if ban_id is None:
        yt_note(win, tab, f"no ban recorded for {name}")
        return
    try:
        await win._youtube.api.live_chat_unban(ban_id)
    except Exception as exc:
        yt_note(win, tab, f"YouTube unban failed: {exc}")
        return
    win._moderation.clear_youtube_ban(lcid, channel_id)
    yt_note(win, tab, f"unbanned {name}")


def yt_hide_user(win, tab: Tab, channel_id: str, login: str, name: str) -> None:
    """Local hide ('delete'): gray the user's rows without a server call."""
    rows = tab.view.message_model.update_flags_for_user(
        channel_id, login, MessageFlags.DISABLED, True)
    yt_note(win, tab, f"You hid {name}'s messages ({rows} row{'s' if rows != 1 else ''})")


def yt_note(win, tab: Tab, text: str) -> None:
    tab.add_message(Message.system(
        Platform.YOUTUBE, tab.youtube_live_chat_id or "",
        text, extra={"watch_key": tab.tab_key}))


def on_delete_requested(win, tab: Tab, msg: Message) -> None:
    """'Moderate' > Delete message: YouTube = local hide of the one row;
    Twitch runs /delete <id> (same scope check, failure row, Helix call)."""
    if msg.platform is Platform.YOUTUBE:
        tab.view.message_model.update_message(
            msg.id, lambda m: setattr(m, "flags", m.flags | MessageFlags.DISABLED))
        return
    if msg.id:
        win._run_command(tab, f"/delete {msg.id}")
