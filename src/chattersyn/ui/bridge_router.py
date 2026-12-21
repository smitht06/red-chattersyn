"""Bridge routing: what the services report on `core.bus.bridge` (chat rows,
events, room and user state, YouTube watch states, quota pools, connection and
sign-in states) reaches the right tabs and panels. Functions take the
MainWindow; MainWindow keeps one-line slots for the bridge connections, which
Qt drops with the window."""

from __future__ import annotations

import asyncio
import datetime as dt
import functools
import logging
import time

from PySide6.QtCore import QTimer

from ..core.text import link_runs
from ..models.message import Message, MessageFlags, Platform, TextRun
from ..services.emotes.youtube_emoji import emote_runs
from ..services.moderation import STACK_MAX_MESSAGES, STACK_WINDOW
from ..services.twitch.mapper import ClearChat, ClearMsg, RoomState, UserState
from ..services.twitch.service import EXPIRED_MESSAGE, REJECTED_MESSAGE
from ..services.youtube.quota import Pool
from ..services.youtube.service import (
    BUILTIN_KEY_PAUSED,
    NO_ACCOUNT_HINT,
    QuotaPoolState,
    WatchState,
    YoutubeState,
)
from . import (
    chat_safety_controller,
    dashboard_controller,
    eventsub_controller,
    quota_texts,
    youtube_dashboard_controller,
)
from .tab import Tab

log = logging.getLogger(__name__)


def chat_mode_text(state: dict) -> str:
    """Compact chat-mode summary from a mapped ROOMSTATE (docs/m4.md)."""
    parts = []
    if state.get("subs_only"):
        parts.append("subs-only")
    if state.get("emote_only"):
        parts.append("emote-only")
    if state.get("r9k"):
        parts.append("r9k")
    if state.get("followers_only", -1) >= 0:
        parts.append("followers-only")
    if state.get("slow"):
        parts.append(f"slow {state['slow']}s")
    return " · ".join(parts)


def format_resume(resume_at: dt.datetime) -> str:
    """A quota resume time (aware UTC from the service) as local "HH:MM"."""
    return resume_at.astimezone().strftime("%H:%M")


def on_bridge_message(win, msg: Message) -> None:
    if msg.platform is Platform.YOUTUBE:
        if win._send is not None and win._send.note_echo(msg):
            return  # our own send echoing back — optimistic row already shown
        if not chat_safety_controller.allows(win, msg):
            return  # hidden: no tab, no feed (the chat log has it)
        emotified = False
        for tab in win._tabs:
            if ((msg.channel_id and tab.youtube_live_chat_id == msg.channel_id)
                    or msg.extra.get("watch_key") == tab.tab_key):
                if not emotified:
                    # One shared Message per live chat: convert once,
                    # scoped to the first matching tab's Twitch channel.
                    win._render_youtube_emotes(msg, tab.twitch_channel)
                    emotified = True
                tab.add_message(msg)  # several tabs may share one live chat
        # Feed events once per message, for the stream's YouTube channel.
        owner = next((t for t in win._tabs if t.youtube_channel_id
                      and msg.channel_id and t.youtube_live_chat_id == msg.channel_id),
                     None)
        if owner is not None:
            dashboard_controller.note_youtube_message(win, msg, owner.youtube_channel_id)
        return
    if not chat_safety_controller.allows(win, msg):
        return  # hidden: no tab, no feed (the chat log has it)
    routed = False
    show = eventsub_controller.shows_in_chat(win._settings, msg)
    for tab in win._tabs:
        if tab.twitch_channel == msg.channel_id:
            if show:
                tab.add_message(msg)
            routed = True
    if routed:
        dashboard_controller.note_message(win, msg)  # once, not per tab
        if not show:
            return  # a switched-off EventSub row: feed only, not chat
        if msg.extra.get("eventsub"):
            return  # an EventSub row neither counts nor breaks "(N times)" (AVF-100)
        # "(N times)" stacking window: count rows since the last
        # ClearChat row; a new post by the user restarts their stack.
        # Counted once per inbound message — several tabs may share one
        # channel, and counting per tab would close the window early.
        win._msgs_since_clearchat[msg.channel_id] = (
            win._msgs_since_clearchat.get(msg.channel_id, 0) + 1)
        if msg.author is not None:
            win._moderation.clear_stack(msg.channel_id, msg.author.login)


def render_youtube_emotes(win, msg: Message, twitch_channel: str) -> None:
    """Show known emote names in a YouTube chat row as images (ChatterSyn
    only — youtube.com shows the text). Plain chat rows only: system
    rows and already-structured runs are left as they are."""
    if msg.is_system or msg.runs != [TextRun(msg.plain)]:
        return
    registry = win._twitch.registry if win._twitch is not None else None
    runs = emote_runs(msg.plain, registry, twitch_channel or None)
    # Then links (chat-display): plain text pieces get http(s)/www. links.
    linked: list = []
    for run in runs:
        if isinstance(run, TextRun) and not run.link:
            linked.extend(link_runs(run.text))
        else:
            linked.append(run)
    if linked != [TextRun(msg.plain)]:
        msg.runs = linked


def on_bridge_event(win, event) -> None:
    if isinstance(event, ClearChat):
        if event.user is None:
            # Full clear: rows stay visible but grayed (docs/m4.md
            # "disable all") — scrollback survives for search/copy.
            # The clear starts a new epoch: break every "(N times)"
            # stack and the 20-message window so a later timeout folds
            # below the clear marker, not onto the pre-clear row.
            win._msgs_since_clearchat[event.channel] = 0
            win._moderation.clear_stacks_for_channel(event.channel)
            for tab in win._tabs:
                if tab.twitch_channel != event.channel:
                    continue
                tab.view.message_model.update_flags_for_channel(
                    event.channel, MessageFlags.DISABLED, True)
                tab.add_message(Message.system(
                    Platform.TWITCH, event.channel,
                    "Chat has been cleared by a moderator."))
            return
        # Bookkeeping runs ONCE per event — several tabs may share the
        # channel, and per-tab runs would inflate stack counts and the
        # 20-message window.
        since = win._msgs_since_clearchat.get(event.channel, 0)
        win._msgs_since_clearchat[event.channel] = 0
        login = event.user.lower()
        if event.duration == 0:
            # /untimeout arrives as a ban-duration=0 ClearChat: un-gray,
            # no stack entry, no "(N times)" inflation.
            win._moderation.clear_disabled(event.channel, login)
            win._moderation.clear_stack(event.channel, login)
            for tab in win._tabs:
                if tab.twitch_channel != event.channel:
                    continue
                tab.view.message_model.update_flags_for_user(
                    event.channel, login, MessageFlags.DISABLED, False)
                tab.add_message(Message.system(
                    Platform.TWITCH, event.channel, f"{event.user} was unbanned."))
            return
        if not clearchat_stackable(win, event.channel, login, since):
            win._moderation.clear_stack(event.channel, login)
        count = win._moderation.note_clearchat(
            event.channel, login, event.duration)
        for tab in win._tabs:
            if tab.twitch_channel != event.channel:
                continue
            # The user's rows stay visible but grayed (disabled overlay).
            tab.view.message_model.update_flags_for_user(
                event.channel, login, MessageFlags.DISABLED, True)
            if count > 1:
                row_id = win._clearchat_rows.get(
                    (tab.tab_key, event.channel, login))
                if row_id is not None and tab.view.message_model.update_message(
                        row_id, functools.partial(
                            win._restack_clearchat, event=event, count=count)):
                    continue  # stacked "(N times)" onto the existing row
            msg = clearchat_row(win, tab, event, count)
            tab.add_message(msg)
            win._clearchat_rows[(tab.tab_key, event.channel, login)] = msg.id
        if event.duration is not None and event.duration > 0:
            # The timeout expires on its own: un-gray then. The timer is
            # armed with the deadline it corresponds to — coarse timers
            # fire up to ~5% early, and comparing against the wall clock
            # at fire time would misread an early fire as "a newer ban
            # is active" and never un-gray.
            deadline = win._moderation.disabled_until(event.channel, login)
            # The window is the timer's context: a window that went away
            # drops the timer instead of running it on deleted widgets (AVF-86).
            QTimer.singleShot(
                event.duration * 1000, win,
                functools.partial(win._expire_disable, event.channel, login, deadline))
    elif isinstance(event, ClearMsg):
        for tab in win._tabs:
            if tab.twitch_channel == event.channel:
                tab.view.message_model.mark_deleted(event.target_msg_id)
    elif isinstance(event, UserState):
        win._on_user_state(event)
    elif isinstance(event, RoomState):
        # Chat-mode indicator (docs/m4.md: ROOMSTATE-driven menu; YouTube
        # exposes no in-feed chat-mode signal, so Twitch-only). The last
        # label is cached so tabs added later (same channel, no fresh
        # ROOMSTATE — the IRC join is a no-op) replay it immediately.
        # A partial ROOMSTATE carries only the changed mode: merge it.
        merged = win._roomstate.setdefault(event.channel, {})
        merged.update(event.state)
        text = chat_mode_text(merged)
        win._roomstate_text[event.channel] = text
        for tab in win._tabs:
            if tab.twitch_channel == event.channel:
                tab.header.set_chat_modes(text)
        dashboard_controller.on_roomstate(win, event.channel)
    elif isinstance(event, YoutubeState):
        win._on_youtube_state(event)
    elif isinstance(event, QuotaPoolState):
        on_quota_pool_state(win, event)


def expire_disable(win, channel: str, login: str, deadline: float | None) -> None:
    """A timeout's duration has passed: un-gray the user's rows.
    `deadline` is the entry value this timer was armed for — if a newer
    timeout/ban replaced it (or an untimeout cleared it), leave the rows
    alone. A missing entry means it was pruned as expired by an
    is_disabled/disabled_logins call: nothing newer is active, so the
    rows must still un-gray."""
    if win._moderation.disabled_until(channel, login) != deadline:
        if win._moderation.is_disabled(channel, login):
            return
    else:
        win._moderation.clear_disabled(channel, login)
    for tab in win._tabs:
        if tab.twitch_channel == channel:
            tab.view.message_model.update_flags_for_user(
                channel, login, MessageFlags.DISABLED, False)


def clearchat_row(win, tab: Tab, event: ClearChat, count: int) -> Message:
    """The "(N times)"-stackable system row for a timeout/ban."""
    what = ("permanently banned" if event.duration is None
            else f"timed out for {event.duration}s")
    times = f" ({count} times)" if count > 1 else ""
    return Message.system(
        Platform.TWITCH, event.channel,
        f"{event.user} was {what}.{times}",
        extra={"clearchat_user": event.user.lower()})


def restack_clearchat(m: Message, event: ClearChat, count: int) -> None:
    what = ("permanently banned" if event.duration is None
            else f"timed out for {event.duration}s")
    m.plain = f"{event.user} was {what}. ({count} times)"
    m.runs = [TextRun(m.plain)]
    m.extra["clearchat_user"] = event.user.lower()


def clearchat_stackable(win, channel: str, login: str, since: int) -> bool:
    """True when a new ClearChat folds onto the previous row (5s /
    20-message window; docs/m4.md). `since` is the message count before
    this ClearChat."""
    last = win._moderation.last_clearchat(channel, login)
    if last is None:
        return False
    if time.monotonic() - last > STACK_WINDOW:
        return False
    return since <= STACK_MAX_MESSAGES


def on_user_state(win, event: UserState) -> None:
    """USERSTATE: per-channel mod rights for the connected account."""
    channel = event.channel.lstrip("#").lower()
    win._moderation.set_twitch_mod(channel, event.mod)
    win._moderation.note_twitch_self_badges(channel, event.badges)
    author = win._twitch.self_author() if win._twitch is not None else None
    if author is not None:
        win._moderation.set_self_identity(author.name)
    dashboard_controller.on_user_state(win, channel)
    eventsub_controller.sync(win)  # moderator status may have changed


def on_youtube_state(win, event: YoutubeState) -> None:
    tab = win._tab_by_key(event.watch_key)
    if tab is None:
        return
    if event.live_chat_id:
        tab.youtube_live_chat_id = event.live_chat_id
    if event.video_id:
        tab.youtube_video_id = event.video_id
    if event.channel_id:
        tab.youtube_channel_id = event.channel_id
    youtube_dashboard_controller.on_state(
        win, tab, event, dashboard_controller.on_youtube_tab_changed)
    state = event.state
    if state is WatchState.LIVE:
        if win._youtube is not None and event.live_chat_id and event.channel_id:
            if win._youtube.self_channel_id():
                # Ownership known: record it (user card mod actions).
                win._moderation.set_youtube_owner(
                    event.live_chat_id,
                    win._youtube.owns_channel(event.channel_id))
            elif win._youtube.tokens is not None:
                # Identity unknown (its startup fetch failed): retry it.
                # The event gate fires at most once per 5 minutes and
                # never while a retry loop is running; the loop itself
                # keeps retrying until the identity resolves — a stable
                # reader connection emits no further LIVE events to
                # re-trigger on.
                now = time.monotonic()
                if (now - win._identity_retry_at > 300
                        and (win._identity_retry_task is None
                             or win._identity_retry_task.done())):
                    win._identity_retry_at = now
                    win._identity_retry_task = asyncio.ensure_future(
                        win._retry_identity())
        tab.set_youtube(event.title or tab.youtube_title, live=True)
        tab.header.set_viewer_count(Platform.YOUTUBE, event.viewers or 0)
        # Stats come from the initial resolution and the ~120 s refresh
        # (service _stats_loop); parts present at the time are shown.
        tab.set_youtube_status(win._format_stream_status(
            event.channel_title or "", event.viewers or 0,
            event.started_at.isoformat() if event.started_at else "") or "live")
        # Reads continuing (the key pool) must not re-enable sends while
        # the shared pool they bill against is used up.
        if win._shared_pool_resume_at is None:
            tab.header.set_youtube_send_enabled(True)
    elif state is WatchState.UPCOMING:
        tab.set_youtube(event.title or tab.youtube_title, live=False)
        tab.header.set_viewer_count(Platform.YOUTUBE, None)
        tab.set_youtube_status("upcoming — connecting when the stream starts")
    elif state is WatchState.OFFLINE:
        tab.set_youtube(event.title or tab.youtube_title, live=False)
        tab.header.set_viewer_count(Platform.YOUTUBE, None)
        # offlineAt: the header keeps "offline since HH:MM" until it goes
        # live again (the resolver re-checks periodically).
        tab.set_youtube_status(
            "offline — connecting when the stream starts"
            f" · offline since {dt.datetime.now():%H:%M}")
    elif state is WatchState.ENDED:
        tab.set_youtube(event.title or tab.youtube_title, live=False)
        tab.header.set_viewer_count(Platform.YOUTUBE, None)
        tab.set_youtube_status(f"stream ended · offline since {dt.datetime.now():%H:%M}")
    elif state is WatchState.UNAVAILABLE:
        tab.set_youtube_status("chat unavailable")
        if event.detail:
            tab.add_message(Message.system(
                Platform.YOUTUBE, event.live_chat_id or "",
                f"YouTube chat unavailable: {event.detail}",
                extra={"watch_key": tab.tab_key}))
    elif state is WatchState.QUOTA_EXHAUSTED:
        # Only this tab's READS wait. The send toggle follows the shared
        # pool alone (QuotaPoolState), since sends always use the sign-in.
        if event.resume_at is None:
            tab.set_youtube_status("YouTube quota used up")
        else:
            app_store_pool = event.quota_pool is Pool.APP_STORE
            tab.set_youtube_status(quota_texts.status_text(
                format_resume(event.resume_at),
                shared=event.shared_limit or app_store_pool))
            add_quota_row(win, tab, event.quota_pool, event.resume_at,
                                event.shared_limit)
    elif state is WatchState.AUTH_REQUIRED:
        tab.set_youtube_status(event.detail if event.detail == BUILTIN_KEY_PAUSED
                               else "YouTube auth required")
        tab.header.set_youtube_send_enabled(
            False, "Connect a Google account (Settings → Accounts) to send")
    elif state is WatchState.NOT_FOUND:
        tab.set_youtube("—", live=False)
        tab.set_youtube_status("not found — check the URL/handle")
    elif state is WatchState.RESOLVING:
        tab.set_youtube_status("resolving…")
    if (state in (WatchState.UPCOMING, WatchState.OFFLINE, WatchState.ENDED,
                  WatchState.UNAVAILABLE, WatchState.NOT_FOUND)
            and tab.youtube_live_chat_id):
        # Every non-live resolution state means the old live chat is
        # gone: drop the dead id, its ownership entry and the ban-id
        # memory so Ban/Unban/Hide stop targeting it (and user cards
        # stop offering them during the re-resolve gap). NOT_FOUND/OFFLINE/
        # UPCOMING are normally unreachable with a live id (ENDED/
        # UNAVAILABLE always precede them) but guard the exception
        # bypass in the watch loop. QUOTA_EXHAUSTED/AUTH_REQUIRED keep
        # the id — the chat is still alive, just unwatchable.
        win._moderation.forget_youtube_chat(tab.youtube_live_chat_id)
        tab.youtube_live_chat_id = ""


def quota_block_reason(win) -> str:
    resume_at = win._shared_pool_resume_at
    if resume_at is None:
        return ""
    return quota_texts.block_reason(format_resume(resume_at),
                                    shared=win._shared_pool_limit)


def add_quota_row(win, tab: Tab, pool: Pool | None, resume_at: dt.datetime,
                   shared_limit: bool) -> None:
    """One quota row per tab per run-out of `pool`, however often the tab
    learns of it; the next one is due after that pool's reset."""
    shown = win._quota_rows.setdefault(tab.tab_key, set())
    if pool in shown:
        return
    shown.add(pool)
    row = quota_texts.quota_row(
        tab.youtube_live_chat_id or "", format_resume(resume_at),
        shared_limit=shared_limit, watch_key=tab.tab_key,
        app_store=pool is Pool.APP_STORE)
    if tab.youtube_video_id:
        row.extra["video_id"] = tab.youtube_video_id  # the channel's log file
    tab.add_message(row)
    if win._logger is not None:
        win._logger.log_row(row)


def on_quota_pool_state(win, event: QuotaPoolState) -> None:
    """The shared pool ran out (block every tab's YouTube send toggle; under
    the built-in client every YouTube tab gets the shared-limit row) or is
    usable again (unblock; the header restores the earlier on/off). A pool
    usable again makes its next run-out's rows due."""
    if event.resume_at is None:
        for shown in win._quota_rows.values():
            shown.discard(event.pool)
    if event.pool is not Pool.SHARED:
        return  # key-pool reads never block sends
    win._shared_pool_resume_at = event.resume_at
    win._shared_pool_limit = event.resume_at is not None and event.shared_limit
    for tab in win._tabs:
        if event.resume_at is None:
            tab.header.set_youtube_send_enabled(True)
            continue
        tab.header.set_youtube_send_enabled(False, quota_block_reason(win))
        if win._shared_pool_limit and tab.youtube_target:
            # Tabs reading with the user's API key get it too: their sends wait.
            add_quota_row(win, tab, Pool.SHARED, event.resume_at, True)


def on_connection_state(win, info: dict) -> None:
    """Twitch reachability (bridge.connection_state). "unreachable" repeats
    on every failed attempt, so it only re-shows the one status text."""
    if info.get("platform") != "twitch":
        return
    win._update_welcome()
    state, detail = info.get("state"), info.get("detail")
    if state == "unreachable":
        win._twitch_retrying = True
        win.statusBar().showMessage("Twitch: can't reach Twitch — retrying…")
    elif state == "connected" and detail == "signed_in":
        if win._twitch_retrying:
            win.statusBar().showMessage("Twitch connected")
        win._twitch_retrying = False
        win._twitch_auth_problem = ""
    elif state == "connected" and detail == "anonymous" and win._twitch_retrying:
        # A read-only connection is back too. An announced rejection has
        # already cleared the flag, so its text stays.
        win.statusBar().showMessage(
            "Twitch connected (read-only — connect an account to send)", 8000)
        win._twitch_retrying = False


def on_auth_state(win, platform: str, ok: bool, detail: str) -> None:
    win._update_welcome()
    if ok:
        win.statusBar().showMessage(f"{platform} authenticated", 5000)
        if platform == "twitch":
            win._twitch_auth_problem = ""
            win._bind_streamer_tabs()
            dashboard_controller.on_account_changed(win)
            eventsub_controller.on_account_changed(win)
        elif platform == "youtube":
            for tab in win._tabs:
                if win._shared_pool_resume_at is None:
                    tab.header.set_youtube_send_enabled(True)
                else:  # still waiting: the wait's tooltip, not "signed out"
                    tab.header.set_youtube_send_enabled(
                        False, quota_block_reason(win))
            # Fresh tokens apply immediately instead of after the
            # 60-120 s poll sleep of the existing watch loop.
            win._rewatch_streamer_tabs()
            youtube_dashboard_controller.on_account_changed(win)
        win._update_settings_account_row(platform)
        return
    text = detail if detail == NO_ACCOUNT_HINT else f"{platform}: {detail}"
    if platform == "twitch":
        win._twitch_retrying = False
        # Only the announced sign-in messages go to the Settings account
        # row; sign-out and failed Connect flows keep today's row.
        if detail in (EXPIRED_MESSAGE, REJECTED_MESSAGE):
            win._twitch_auth_problem = detail
        if detail.startswith("Twitch"):
            text = detail  # the new texts already name Twitch
        dashboard_controller.on_account_changed(win)
        eventsub_controller.on_account_changed(win)
    win.statusBar().showMessage(text)
    if platform == "youtube":
        # The service cleared the identity — drop every recorded
        # ownership entry or user cards would keep offering mod actions.
        win._moderation.clear_youtube_ownership()
        for tab in win._tabs:
            tab.header.set_youtube_send_enabled(False, detail)
        youtube_dashboard_controller.on_account_changed(win)
    for tab in win._tabs:
        tab.add_message(Message.system(
            Platform.TWITCH if platform == "twitch" else Platform.SYSTEM,
            tab.twitch_channel, text))
    win._update_settings_account_row(platform)
