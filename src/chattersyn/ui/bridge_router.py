"""BridgeRouter: what the services report on the bridge (chat rows, events, room and
user state, YouTube watch states, quota pools, connection and sign-in states) reaches
the right tabs and panels."""

from __future__ import annotations

import datetime as dt
import functools
import logging
import time
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QTimer

from ..core.async_tools import bridge
from ..core.text import link_runs
from ..models import Message, MessageFlags, Platform, TextRun
from ..services.emotes.emote_registry import emote_runs
from ..services.moderation import STACK_MAX_MESSAGES, STACK_WINDOW
from ..services.twitch.mapper import ClearChat, ClearMsg, RoomState, UserState
from ..services.twitch.service import EXPIRED_MESSAGE, REJECTED_MESSAGE
from ..services.youtube.quota import Pool, QuotaPoolState
from ..services.youtube.service import BUILTIN_KEY_PAUSED, NO_ACCOUNT_HINT
from ..services.youtube.watch import WatchState, YoutubeState
from . import eventsub_controller, notices
from .tab import Tab, format_stream_status

if TYPE_CHECKING:
    from .main_window import MainWindow

log = logging.getLogger(__name__)


def chat_mode_text(state: dict) -> str:
    """Compact chat-mode label from a merged ROOMSTATE."""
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


def clearchat_row(event: ClearChat, count: int) -> Message:
    """The "(N times)"-stackable system row for a timeout/ban."""
    what = ("permanently banned" if event.duration is None
            else f"timed out for {event.duration}s")
    times = f" ({count} times)" if count > 1 else ""
    return Message.system(
        Platform.TWITCH, event.channel,
        f"{event.user} was {what}.{times}",
        extra={"clearchat_user": event.user.lower()})


def restack_clearchat(m: Message, event: ClearChat, count: int) -> None:
    """Rewrite a ban/timeout row as the user's latest one, with its "(N times)" count."""
    what = ("permanently banned" if event.duration is None
            else f"timed out for {event.duration}s")
    m.plain = f"{event.user} was {what}. ({count} times)"
    m.runs = [TextRun(m.plain)]
    m.extra["clearchat_user"] = event.user.lower()


class BridgeRouter(QObject):
    """Routes the bridge's service events to the window's tabs and panels, and keeps
    the per-channel state that takes: clear-chat counts and rows, ROOMSTATE and the
    shared YouTube quota wait. A child of the window, so its connections go with it."""

    def __init__(self, win: MainWindow):
        super().__init__(win)
        self._win = win
        self.msgs_since_clearchat: dict[str, int] = {}  # channel -> rows since the last CLEARCHAT row
        self.clearchat_rows: dict[tuple[str, str, str], str] = {}  # (tab_key, channel, login) -> row id
        self.roomstate: dict[str, dict] = {}  # channel -> merged ROOMSTATE tags
        self.roomstate_text: dict[str, str] = {}  # channel -> last chat-mode label
        # When the shared YouTube pool (sends, bans, Stream tab) is usable again; None
        # while it is fine. Drives every tab's YouTube send switch.
        self.shared_pool_resume_at: dt.datetime | None = None
        # The run-out belongs to the built-in Google client: "Shared" texts and rows.
        self.shared_pool_limit = False
        self.quota_rows: dict[str, set[Pool | None]] = {}  # tab_key -> pools with a row

    def connect_bridge(self) -> None:
        """Receive the services' chat rows, events, sign-ins and connection states."""
        bridge.message.connect(self.on_bridge_message)
        bridge.event.connect(self.on_bridge_event)
        bridge.auth_state.connect(self.on_auth_state)
        bridge.connection_state.connect(self.on_connection_state)

    def on_bridge_message(self, msg: Message) -> None:
        """A chat row: into every tab showing its chat, unless hidden by chat safety."""
        win = self._win
        if msg.platform is Platform.YOUTUBE:
            if win.send is not None and win.send.note_echo(msg):
                return  # our own send echoing back — optimistic row already shown
            if not win.moderation.allows(msg):
                return  # hidden: no tab, no feed (the chat log has it)
            emotified = False
            for tab in win.notebook.tabs:
                if ((msg.channel_id and tab.youtube_live_chat_id == msg.channel_id)
                        or msg.extra.get("watch_key") == tab.tab_key):
                    if not emotified:
                        # One shared Message per live chat: convert once,
                        # scoped to the first matching tab's Twitch channel.
                        self.render_youtube_emotes(msg, tab.twitch_channel)
                        emotified = True
                    tab.add_message(msg)  # several tabs may share one live chat
            # Feed events once per message, for the stream's YouTube channel.
            owner = next((t for t in win.notebook.tabs if t.youtube_channel_id
                          and msg.channel_id and t.youtube_live_chat_id == msg.channel_id),
                         None)
            if owner is not None:
                win.dashboard.note_youtube_message(msg, owner.youtube_channel_id)
            return
        if not win.moderation.allows(msg):
            return  # hidden: no tab, no feed (the chat log has it)
        routed = False
        show = eventsub_controller.shows_in_chat(win.settings, msg)
        for tab in win.notebook.tabs:
            if tab.twitch_channel == msg.channel_id:
                if show:
                    tab.add_message(msg)
                routed = True
        if routed:
            win.dashboard.note_message(msg)  # once, not per tab
            if not show:
                return  # a switched-off EventSub row: feed only, not chat
            if msg.extra.get("eventsub"):
                return  # an EventSub row neither counts nor breaks "(N times)"
            # "(N times)" stacking window: count rows since the last
            # ClearChat row; a new post by the user restarts their stack.
            # Counted once per inbound message — several tabs may share one
            # channel, and counting per tab would close the window early.
            self.msgs_since_clearchat[msg.channel_id] = (
                self.msgs_since_clearchat.get(msg.channel_id, 0) + 1)
            if msg.author is not None:
                win.moderation.state.clear_stack(msg.channel_id, msg.author.login)

    def render_youtube_emotes(self, msg: Message, twitch_channel: str) -> None:
        """Show known emote names in a YouTube chat row as images (ChatterSyn
        only — youtube.com shows the text). Plain chat rows only: system
        rows and already-structured runs are left as they are."""
        win = self._win
        if msg.is_system or msg.runs != [TextRun(msg.plain)]:
            return
        registry = win.twitch.registry if win.twitch is not None else None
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

    def on_bridge_event(self, event) -> None:
        """Twitch clears, deletions, user and room state; YouTube watch and quota states."""
        win = self._win
        if isinstance(event, ClearChat):
            if event.user is None:
                # Full clear: rows stay, grayed. Every "(N times)" stack restarts,
                # so a later timeout folds below the clear row.
                self.msgs_since_clearchat[event.channel] = 0
                win.moderation.state.clear_stacks_for_channel(event.channel)
                for tab in win.notebook.tabs:
                    if tab.twitch_channel != event.channel:
                        continue
                    tab.view.message_model.update_flags_for_channel(
                        event.channel, MessageFlags.DISABLED, True)
                    tab.add_message(Message.system(
                        Platform.TWITCH, event.channel,
                        "Chat has been cleared by a moderator."))
                return
            # Count once per event, not per tab: several tabs may share a channel.
            since = self.msgs_since_clearchat.get(event.channel, 0)
            self.msgs_since_clearchat[event.channel] = 0
            login = event.user.lower()
            if event.duration == 0:
                # /untimeout arrives as a ban-duration=0 ClearChat: un-gray,
                # no stack entry, no "(N times)" inflation.
                win.moderation.state.clear_disabled(event.channel, login)
                win.moderation.state.clear_stack(event.channel, login)
                for tab in win.notebook.tabs:
                    if tab.twitch_channel != event.channel:
                        continue
                    tab.view.message_model.update_flags_for_user(
                        event.channel, login, MessageFlags.DISABLED, False)
                    tab.add_message(Message.system(
                        Platform.TWITCH, event.channel, f"{event.user} was unbanned."))
                return
            if not self._clearchat_stackable(event.channel, login, since):
                win.moderation.state.clear_stack(event.channel, login)
            count = win.moderation.state.note_clearchat(
                event.channel, login, event.duration)
            for tab in win.notebook.tabs:
                if tab.twitch_channel != event.channel:
                    continue
                # The user's rows stay visible but grayed (disabled overlay).
                tab.view.message_model.update_flags_for_user(
                    event.channel, login, MessageFlags.DISABLED, True)
                if count > 1:
                    row_id = self.clearchat_rows.get(
                        (tab.tab_key, event.channel, login))
                    if row_id is not None and tab.view.message_model.update_message(
                            row_id, functools.partial(
                                restack_clearchat, event=event, count=count)):
                        continue  # stacked "(N times)" onto the existing row
                msg = clearchat_row(event, count)
                tab.add_message(msg)
                self.clearchat_rows[(tab.tab_key, event.channel, login)] = msg.id
            if event.duration is not None and event.duration > 0:
                # Un-gray when the timeout ends. The timer carries its deadline:
                # timers fire up to ~5% early, and a wall-clock check would then
                # read the early fire as a newer ban and never un-gray.
                deadline = win.moderation.state.disabled_until(event.channel, login)
                # The router (a window child) is the timer's context: a deleted
                # window drops the timer.
                QTimer.singleShot(
                    event.duration * 1000, self,
                    functools.partial(self.expire_disable, event.channel, login, deadline))
        elif isinstance(event, ClearMsg):
            for tab in win.notebook.tabs:
                if tab.twitch_channel == event.channel:
                    tab.view.message_model.mark_deleted(event.target_msg_id)
        elif isinstance(event, UserState):
            self.on_user_state(event)
        elif isinstance(event, RoomState):
            # A partial ROOMSTATE carries only the changed mode: merge it. The label
            # is kept for tabs that open on a channel already joined.
            merged = self.roomstate.setdefault(event.channel, {})
            merged.update(event.state)
            text = chat_mode_text(merged)
            self.roomstate_text[event.channel] = text
            for tab in win.notebook.tabs:
                if tab.twitch_channel == event.channel:
                    tab.header.set_chat_modes(text)
            win.dashboard.on_roomstate(event.channel)
        elif isinstance(event, YoutubeState):
            self.on_youtube_state(event)
        elif isinstance(event, QuotaPoolState):
            self.on_quota_pool_state(event)

    def expire_disable(self, channel: str, login: str, deadline: float | None) -> None:
        """A timeout ran out: un-gray the user's rows, unless a newer timeout or ban
        replaced `deadline` (the one this timer was armed for). A missing entry was
        pruned as expired, so the rows still un-gray."""
        win = self._win
        if win.moderation.state.disabled_until(channel, login) != deadline:
            if win.moderation.state.is_disabled(channel, login):
                return
        else:
            win.moderation.state.clear_disabled(channel, login)
        for tab in win.notebook.tabs:
            if tab.twitch_channel == channel:
                tab.view.message_model.update_flags_for_user(
                    channel, login, MessageFlags.DISABLED, False)

    def _clearchat_stackable(self, channel: str, login: str, since: int) -> bool:
        """True when a new ClearChat folds onto the previous row (within 5 s and 20
        rows; `since` is the row count before it)."""
        win = self._win
        last = win.moderation.state.last_clearchat(channel, login)
        if last is None:
            return False
        if time.monotonic() - last > STACK_WINDOW:
            return False
        return since <= STACK_MAX_MESSAGES

    def on_user_state(self, event: UserState) -> None:
        """USERSTATE: per-channel mod rights for the connected account."""
        win = self._win
        channel = event.channel.lstrip("#").lower()
        win.moderation.state.set_twitch_mod(channel, event.mod)
        win.moderation.state.note_twitch_self_badges(channel, event.badges)
        author = win.twitch.self_author() if win.twitch is not None else None
        if author is not None:
            win.moderation.state.set_self_identity(author.name)
        win.dashboard.on_user_state(channel)
        win.eventsub.sync()  # moderator status may have changed

    def on_youtube_state(self, event: YoutubeState) -> None:
        """A YouTube watch's state: the tab's header, status line and rows."""
        win = self._win
        tab = win.notebook.tab_by_key(event.watch_key)
        if tab is None:
            return
        if event.live_chat_id:
            tab.youtube_live_chat_id = event.live_chat_id
        if event.video_id:
            tab.youtube_video_id = event.video_id
        if event.channel_id:
            tab.youtube_channel_id = event.channel_id
        win.youtube_dashboard.on_state(tab, event)
        state = event.state
        if state is WatchState.LIVE:
            if win.youtube is not None and event.live_chat_id and event.channel_id:
                if win.youtube.self_channel_id():
                    # Ownership known: record it (user card mod actions).
                    win.moderation.state.set_youtube_owner(
                        event.live_chat_id,
                        win.youtube.owns_channel(event.channel_id))
                elif win.youtube.tokens is not None:
                    # Identity unknown (its startup fetch failed): retry it.
                    win.moderation.start_identity_retry()
            tab.set_youtube(event.title or tab.youtube_title, live=True)
            tab.header.set_viewer_count(Platform.YOUTUBE, event.viewers or 0)
            # Stats come from the initial resolution and the ~120 s refresh
            # (service _stats_loop); parts present at the time are shown.
            tab.set_youtube_status(format_stream_status(
                event.channel_title or "", event.viewers or 0,
                event.started_at.isoformat() if event.started_at else "") or "live")
            # Reads continuing (the key pool) must not re-enable sends while
            # the shared pool they bill against is used up.
            if self.shared_pool_resume_at is None:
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
                tab.set_youtube_status(notices.status_text(
                    format_resume(event.resume_at),
                    shared=event.shared_limit or app_store_pool))
                self.add_quota_row(tab, event.quota_pool, event.resume_at,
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
            # The old live chat is gone: forget its id and ban memory so Ban, Unban
            # and Hide stop targeting it. QUOTA_EXHAUSTED and AUTH_REQUIRED keep the
            # id: that chat is still alive, just not readable now.
            win.moderation.state.forget_youtube_chat(tab.youtube_live_chat_id)
            tab.youtube_live_chat_id = ""

    def quota_block_reason(self) -> str:
        """The YouTube send switch's tooltip while the shared pool is used up."""
        resume_at = self.shared_pool_resume_at
        if resume_at is None:
            return ""
        return notices.block_reason(format_resume(resume_at),
                                        shared=self.shared_pool_limit)

    def add_quota_row(self, tab: Tab, pool: Pool | None, resume_at: dt.datetime,
                       shared_limit: bool) -> None:
        """One quota row per tab per run-out of `pool`, however often the tab
        learns of it; the next one is due after that pool's reset."""
        win = self._win
        shown = self.quota_rows.setdefault(tab.tab_key, set())
        if pool in shown:
            return
        shown.add(pool)
        row = notices.quota_row(
            tab.youtube_live_chat_id or "", format_resume(resume_at),
            shared_limit=shared_limit, watch_key=tab.tab_key,
            app_store=pool is Pool.APP_STORE)
        if tab.youtube_video_id:
            row.extra["video_id"] = tab.youtube_video_id  # the channel's log file
        tab.add_message(row)
        if win.logger is not None:
            win.logger.log_row(row)

    def on_quota_pool_state(self, event: QuotaPoolState) -> None:
        """The shared pool ran out (block every tab's YouTube sending and, under the
        built-in client, add the shared-limit row) or is usable again (unblock, and
        the next run-out shows its rows again)."""
        win = self._win
        if event.resume_at is None:
            for shown in self.quota_rows.values():
                shown.discard(event.pool)
        if event.pool is not Pool.SHARED:
            return  # key-pool reads never block sends
        self.shared_pool_resume_at = event.resume_at
        self.shared_pool_limit = event.resume_at is not None and event.shared_limit
        for tab in win.notebook.tabs:
            if event.resume_at is None:
                tab.header.set_youtube_send_enabled(True)
                continue
            tab.header.set_youtube_send_enabled(False, self.quota_block_reason())
            if self.shared_pool_limit and tab.youtube_target:
                # Tabs reading with the user's API key get it too: their sends wait.
                self.add_quota_row(tab, Pool.SHARED, event.resume_at, True)

    def on_connection_state(self, info: dict) -> None:
        """Twitch reachability (bridge.connection_state). "unreachable" repeats
        on every failed attempt, so it only re-shows the one status text."""
        win = self._win
        if info.get("platform") != "twitch":
            return
        win.update_welcome()
        state, detail = info.get("state"), info.get("detail")
        if state == "unreachable":
            win.accounts.twitch_retrying = True
            win.statusBar().showMessage("Twitch: can't reach Twitch — retrying…")
        elif state == "connected" and detail == "signed_in":
            if win.accounts.twitch_retrying:
                win.statusBar().showMessage("Twitch connected")
            win.accounts.twitch_retrying = False
            win.accounts.twitch_auth_problem = ""
        elif state == "connected" and detail == "anonymous" and win.accounts.twitch_retrying:
            # A read-only connection is back too. An announced rejection has
            # already cleared the flag, so its text stays.
            win.statusBar().showMessage(
                "Twitch connected (read-only — connect an account to send)", 8000)
            win.accounts.twitch_retrying = False

    def on_auth_state(self, platform: str, ok: bool, detail: str) -> None:
        """A sign-in finished or failed: update the welcome panel, status bar and accounts."""
        win = self._win
        win.update_welcome()
        if ok:
            win.statusBar().showMessage(f"{platform} authenticated", 5000)
            if platform == "twitch":
                win.accounts.twitch_auth_problem = ""
                win.notebook.bind_streamer_tabs()
                win.dashboard.on_account_changed()
                win.eventsub.on_account_changed()
            elif platform == "youtube":
                for tab in win.notebook.tabs:
                    if self.shared_pool_resume_at is None:
                        tab.header.set_youtube_send_enabled(True)
                    else:  # still waiting: the wait's tooltip, not "signed out"
                        tab.header.set_youtube_send_enabled(
                            False, self.quota_block_reason())
                # Fresh tokens apply immediately instead of after the
                # 60-120 s poll sleep of the existing watch loop.
                win.notebook.rewatch_streamer_tabs()
                win.youtube_dashboard.on_account_changed()
            win.accounts.update_settings_account_row(platform)
            return
        text = detail if detail == NO_ACCOUNT_HINT else f"{platform}: {detail}"
        if platform == "twitch":
            win.accounts.twitch_retrying = False
            # Only the announced sign-in messages go to the Settings account
            # row; sign-out and failed Connect flows keep today's row.
            if detail in (EXPIRED_MESSAGE, REJECTED_MESSAGE):
                win.accounts.twitch_auth_problem = detail
            if detail.startswith("Twitch"):
                text = detail  # the new texts already name Twitch
            win.dashboard.on_account_changed()
            win.eventsub.on_account_changed()
        win.statusBar().showMessage(text)
        if platform == "youtube":
            # The service cleared the identity — drop every recorded
            # ownership entry or user cards would keep offering mod actions.
            win.moderation.state.clear_youtube_ownership()
            for tab in win.notebook.tabs:
                tab.header.set_youtube_send_enabled(False, detail)
            win.youtube_dashboard.on_account_changed()
        for tab in win.notebook.tabs:
            tab.add_message(Message.system(
                Platform.TWITCH if platform == "twitch" else Platform.SYSTEM,
                tab.twitch_channel, text))
        win.accounts.update_settings_account_row(platform)
