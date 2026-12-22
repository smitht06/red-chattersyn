"""Notebook: the window's tabs (Chatterino-style bar with a "+" button), the page shown
when none are open, and everything that adds, closes, saves or retitles a tab."""

from __future__ import annotations

import asyncio
import datetime as dt
import functools
import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QInputDialog, QStackedWidget, QTabBar, QTabWidget, QToolButton

from ..core.async_tools import spawn
from ..core.text import TWITCH_MESSAGE_LIMIT, YOUTUBE_MESSAGE_LIMIT
from ..models import Message, Platform
from ..services.youtube.quota import Pool
from ..services.youtube.resolver import MINE_TARGET
from .fake_feed import FakeFeed
from .notices import EmptyTabPage
from .tab import Tab, format_stream_status

if TYPE_CHECKING:
    from .main_window import MainWindow

log = logging.getLogger(__name__)

TWITCH_LIVE_POLL_SECONDS = 60.0  # Helix streams poll cadence per joined channel


def tab_title(twitch_channel: str, youtube_target: str) -> str:
    """Tab label: only the chats the tab has, never a bare '?'."""
    if youtube_target == MINE_TARGET:
        # Stream tab: the Twitch side binds to the login when connected.
        return twitch_channel or "Your Stream"
    parts = []
    if twitch_channel:
        parts.append(twitch_channel)
    if youtube_target:
        target = youtube_target[:11] + "…" if len(youtube_target) > 11 else youtube_target
        parts.append(target)
    return " + ".join(parts)


class Notebook(QTabWidget):
    """The tab bar and its tabs. `stack` (the window's central widget) shows the
    notebook, or `empty_page` once the last tab closes."""

    new_tab_requested = Signal()

    def __init__(self, win: MainWindow):
        super().__init__(win)
        self._win = win
        self.tabs: list[Tab] = []
        self.streamer_tabs: list[Tab] = []  # Stream tabs: own Twitch + own live YouTube
        self.twitch_live: dict[str, dt.datetime] = {}  # channel -> last poll saw it live
        self.twitch_offline_since: dict[str, dt.datetime] = {}  # channel -> went down at
        self.setDocumentMode(True)
        self.setTabsClosable(True)
        self.setMovable(True)

        add_button = QToolButton(self)
        add_button.setText("+")
        add_button.setAutoRaise(True)
        add_button.setToolTip("New tab (Ctrl+T)")
        add_button.setAccessibleName("New tab")
        add_button.clicked.connect(self.new_tab_requested)
        self.setCornerWidget(add_button, Qt.Corner.TopRightCorner)

        self.new_tab_requested.connect(self.new_streamer_tab)
        self.tabCloseRequested.connect(self.close_tab)
        self.currentChanged.connect(lambda _index: self.report_visibility())
        self.empty_page = EmptyTabPage(win)
        self.empty_page.new_stream.connect(self.new_streamer_tab)
        self.empty_page.new_twitch.connect(self.new_twitch_tab)
        self.empty_page.new_youtube.connect(self.new_youtube_tab)
        self.stack = QStackedWidget(win)
        self.stack.addWidget(self)
        self.stack.addWidget(self.empty_page)

    # -- adding and closing -----------------------------------------------------------

    def tabs_for_message(self, msg: Message) -> list[Tab]:
        """The tabs a chat message goes to."""
        if msg.platform is Platform.YOUTUBE:
            return [tab for tab in self.tabs
                    if (msg.channel_id and tab.youtube_live_chat_id == msg.channel_id)
                    or msg.extra.get("watch_key") == tab.tab_key]
        return [tab for tab in self.tabs if tab.twitch_channel == msg.channel_id]

    def tab_by_key(self, tab_key: str) -> Tab | None:
        """The open tab with this key, if any."""
        for tab in self.tabs:
            if tab.tab_key == tab_key:
                return tab
        return None

    def add_tab(self, twitch_channel: str, youtube_target: str | None,
                side_by_side: bool = False) -> Tab:
        """Open a tab, wire it to the window, join its chats and save the tab list."""
        win = self._win
        twitch_channel = twitch_channel.strip().lstrip("#@").lower()
        youtube_target = (youtube_target or "").strip()
        tab = Tab(win.settings, twitch_channel, youtube_target)
        self.tabs.append(tab)
        index = self.addTab(tab, tab_title(twitch_channel, youtube_target))
        for side in (QTabBar.ButtonPosition.LeftSide, QTabBar.ButtonPosition.RightSide):
            button = self.tabBar().tabButton(index, side)  # Qt's own close button
            if button is not None:
                button.setAccessibleName("Close tab")
        self.setCurrentIndex(index)
        tab.usercard_requested.connect(win.usercards.show_usercard)
        tab.reply_requested.connect(functools.partial(win.input.on_reply_requested, tab))
        tab.search_requested.connect(functools.partial(win.popups.on_search_requested, tab))
        tab.offer_accept.connect(functools.partial(win.input.accept_offer, tab))
        tab.offer_edit.connect(tab.input.focus_input)
        tab.header.send_toggle_changed.connect(functools.partial(self.on_send_toggle, tab))
        tab.header.side_by_side_toggled.connect(
            functools.partial(win.on_side_by_side_toggled, tab))
        tab.header.dashboard_clicked.connect(win.dashboard.host.toggle)
        tab.header.set_dashboard_shown(win.dashboard.host.shown)
        tab.delete_requested.connect(functools.partial(win.moderation.on_delete_requested, tab))
        tab.pin_requested.connect(functools.partial(win.pins.on_pin_requested, tab))
        tab.twitch_unpin_requested.connect(
            functools.partial(win.pins.on_twitch_unpin_requested, tab))
        tab.internal_link_activated.connect(functools.partial(win.accounts.on_internal_link, tab))
        tab.welcome.connect_twitch.connect(lambda: win.accounts.connect_twitch())
        tab.welcome.connect_youtube.connect(lambda: win.accounts.connect_youtube())
        tab.welcome.open_channel.connect(lambda: self.new_twitch_tab())
        tab.set_welcome(not win.demo and win.services_started and not win.any_account())
        tab.set_chat_pin_mode(functools.partial(win.pins.pin_mode, tab))
        tab.set_side_by_side(side_by_side)
        # An already-joined channel gets no fresh ROOMSTATE: replay its chat-mode label.
        tab.header.set_chat_modes(win.router.roomstate_text.get(twitch_channel, ""))
        if win.router.shared_pool_resume_at is not None:
            tab.header.set_youtube_send_enabled(False, win.router.quota_block_reason())
            if win.router.shared_pool_limit and youtube_target:
                win.router.add_quota_row(tab, Pool.SHARED, win.router.shared_pool_resume_at, True)
        self.sync_send_limits(tab)
        self.sync_empty_state()
        win.dashboard.on_tabs_changed()
        win.eventsub.sync()
        self.save_tabs()

        if win.demo:
            feed = FakeFeed(tab, twitch_channel or "redcyberdragon29", "Demo Stream")
            win.feeds.append(feed)
            tab.set_send_handler(feed.handle_send)
            feed.start()
        else:
            tab.set_send_handler(functools.partial(win.input.queue_send, tab))
            tab.input.set_completion_source(win.input.completion_source_for(tab))
            tab.input.emote_picker_requested.connect(
                functools.partial(win.input.open_emote_picker, tab))
            spawn(self.join_twitch(tab))
            if win.youtube is not None and youtube_target:
                tab.youtube_target = youtube_target
                win.youtube.watch(youtube_target, tab.tab_key)
        self.report_visibility()
        return tab

    def new_streamer_tab(self, side_by_side: bool = False) -> Tab:
        """Stream tab: the signed-in user's own Twitch chat (joinable while offline) and
        the chat of their YouTube stream, attached once they go live."""
        tab = self.add_tab("", MINE_TARGET, side_by_side=side_by_side)
        self.streamer_tabs.append(tab)
        self._win.overlay.bind()
        tab.set_youtube("Your Stream")  # never show the "mine:" target
        tab.set_youtube_status("waiting for your live stream…")
        tab.header.show_viewer_counts(True)
        self.bind_streamer_tabs()  # at once when Twitch is already connected
        # add_tab saved it as a plain tab: save again as {"type": "streamer"}.
        self.save_tabs()
        return tab

    def new_twitch_tab(self) -> None:
        """Ask for a Twitch channel and open its tab."""
        twitch, ok = QInputDialog.getText(self._win, "New Twitch Tab", "Twitch channel:")
        if not ok:
            return
        twitch = twitch.strip().lstrip("#@").lower()
        if not twitch:  # an empty name opens nothing
            return
        self.add_tab(twitch, None)

    def new_youtube_tab(self) -> None:
        """Ask for a YouTube video or channel and open its tab."""
        youtube, ok = QInputDialog.getText(
            self._win, "New YouTube Tab",
            "YouTube live video URL / video ID / @handle:")
        if not ok:
            return
        youtube = youtube.strip()
        if not youtube:  # a tab with no chats at all would be useless
            return
        self.add_tab("", youtube)

    def close_tab(self, index: int) -> None:
        """Close a tab: part its Twitch channel unless another tab joins it, stop its
        YouTube watch and demo feed, and save the tab list."""
        if index < 0:
            return
        win = self._win
        widget = self.widget(index)
        self.removeTab(index)
        if isinstance(widget, Tab) and widget in self.tabs:
            self.tabs.remove(widget)
            if widget in self.streamer_tabs:
                self.streamer_tabs.remove(widget)
                win.overlay.bind()
            win.input.offers.pop(widget.tab_key, None)
            win.router.quota_rows.pop(widget.tab_key, None)
            win.youtube_dashboard.on_tab_closed(widget.tab_key)
            widget.pin_banner.stop()
            still_joined = widget.twitch_channel and any(
                tab.twitch_channel == widget.twitch_channel for tab in self.tabs)
            if not still_joined:
                if win.twitch is not None and widget.twitch_channel:
                    win.twitch.part(widget.twitch_channel)
                if widget.twitch_channel:
                    # Modes may change while nothing joins the channel, and a refused
                    # re-join would replay the old label forever.
                    win.router.roomstate_text.pop(widget.twitch_channel, None)
                    win.router.roomstate.pop(widget.twitch_channel, None)
            if win.youtube is not None:
                win.youtube.unwatch(widget.tab_key)
        remaining: list[FakeFeed] = []
        for feed in win.feeds:
            if feed.tab is widget:
                feed.stop()
            else:
                remaining.append(feed)
        win.feeds = remaining
        self.sync_empty_state()
        win.dashboard.on_tabs_changed()
        win.eventsub.sync()
        self.save_tabs()

    def sync_empty_state(self) -> None:
        """Show the empty-tab page in place of an empty notebook, and back."""
        self.stack.setCurrentWidget(self.empty_page if self.count() == 0 else self)

    def save_tabs(self) -> None:
        """Save the open tabs: {"type": "streamer"} for Stream tabs, else the Twitch
        channel and YouTube target. Runs on every change, so a crash restores the
        last state; demo mode never writes."""
        win = self._win
        if win.demo:
            return
        saved = []
        for tab in self.tabs:
            if tab in self.streamer_tabs:
                entry: dict = {"type": "streamer"}
            else:
                entry = {"twitch_channel": tab.twitch_channel}
                target = (tab.youtube_target or "").strip()
                if target:
                    entry["youtube"] = {"video_id": target}
            if tab.side_by_side():
                entry["side_by_side"] = True
            saved.append(entry)
        win.settings.set("tabs", saved)
        win.settings.save()

    # -- Stream tabs ------------------------------------------------------------------

    def bind_streamer_tabs(self) -> None:
        """Point every unbound Stream tab's Twitch side at the signed-in login. Bound
        tabs keep their channel after a sign-out (anonymous chat re-joins it)."""
        win = self._win
        login = ""
        if win.twitch is not None and win.twitch.tokens is not None:
            login = win.twitch.tokens.login
        if not login:
            return
        bound = False
        for tab in self.streamer_tabs:
            if tab.twitch_channel:
                continue
            tab.set_twitch(login)
            self.retitle_tab(tab)
            spawn(self.join_twitch(tab))
            spawn(self._poll_twitch_channel(login))  # live dot now, not at the next poll
            bound = True
        if bound:
            win.dashboard.sync_channel()  # the current tab may be one of them
            win.eventsub.sync()

    def rewatch_streamer_tabs(self) -> None:
        """Restart every Stream tab's YouTube watch after a sign-in, so it stops
        polling with the old token."""
        win = self._win
        if win.youtube is None:
            return
        for tab in self.streamer_tabs:
            win.youtube.unwatch(tab.tab_key)
            win.youtube.watch(tab.youtube_target, tab.tab_key)
        self.report_visibility()

    def retitle_tab(self, tab: Tab) -> None:
        """Update a tab's label after its chats changed."""
        index = self.indexOf(tab)
        if index >= 0:
            self.setTabText(index, tab_title(tab.twitch_channel, tab.youtube_target))

    # -- chats ------------------------------------------------------------------------

    async def join_twitch(self, tab: Tab) -> None:
        """Join the tab's Twitch channel; a row says so when the join limit is reached."""
        twitch = self._win.twitch
        if twitch is None or not tab.twitch_channel:
            return
        if not await twitch.join_channel(tab.twitch_channel):
            tab.add_message(Message.system(
                Platform.TWITCH, tab.twitch_channel,
                "Twitch join limit reached — channel not joined"))

    def report_visibility(self) -> None:
        """Tell the YouTube service which tab is on screen: the current one, unless the
        window is minimized. New watches start on-screen, so this runs after watch()."""
        win = self._win
        if win.youtube is None:
            return
        current = self.currentWidget()
        minimized = win.isMinimized()
        for tab in self.tabs:
            if tab.youtube_target:
                win.youtube.set_on_screen(tab.tab_key, tab is current and not minimized)

    def on_send_toggle(self, tab: Tab, platform: str, enabled: bool) -> None:
        """A platform's send switch changed: the length limit may change too."""
        self.sync_send_limits(tab)

    def sync_send_limits(self, tab: Tab) -> None:
        """Dual sends are capped at YouTube's 200; Twitch alone gets 500."""
        dual = tab.header.twitch_enabled() and tab.header.youtube_enabled()
        tab.input.set_twitch_limit(YOUTUBE_MESSAGE_LIMIT if dual else TWITCH_MESSAGE_LIMIT)

    # -- Twitch live status -----------------------------------------------------------

    async def poll_twitch_live(self) -> None:
        """Poll Helix streams for every joined channel about once a minute: the live
        dot, viewers and uptime, or "offline since HH:MM"."""
        win = self._win
        while True:
            # Poll first: a restored tab shouldn't wait a minute for its live dot.
            if win.twitch is not None and win.twitch.helix is not None:
                channels = {tab.twitch_channel for tab in self.tabs if tab.twitch_channel}
                for channel in channels:
                    await self._poll_twitch_channel(channel)
                win.dashboard.on_poll_round()
            await asyncio.sleep(TWITCH_LIVE_POLL_SECONDS)

    async def _poll_twitch_channel(self, channel: str) -> None:
        twitch = self._win.twitch
        if twitch is None or twitch.helix is None:
            return
        try:
            stream = await twitch.helix.streams(channel)
        except Exception as exc:  # network/HTTP: skip, retry next tick
            log.warning("Twitch live poll failed for %s: %s", channel, exc)
            return
        self.apply_twitch_stream(channel, stream)

    def apply_twitch_stream(self, channel: str, stream: dict | None) -> None:
        """Show a Helix streams answer (None = offline) in the channel's tabs."""
        now = dt.datetime.now()
        if stream is not None:
            self.twitch_live[channel] = now
            self.twitch_offline_since.pop(channel, None)
            text = format_stream_status(
                stream.get("title") or "", stream.get("viewer_count") or 0,
                stream.get("started_at") or "")
        else:
            offline = self.twitch_offline_since.get(channel)
            if channel in self.twitch_live and offline is None:
                offline = now  # the first poll after it went down
                self.twitch_offline_since[channel] = offline
            self.twitch_live.pop(channel, None)
            text = f"offline since {offline:%H:%M}" if offline else ""
        for tab in self.tabs:
            if tab.twitch_channel == channel:
                tab.header.set_twitch(channel, live=stream is not None)
                tab.header.set_viewer_count(
                    Platform.TWITCH,
                    int(stream.get("viewer_count") or 0) if stream is not None else None)
                tab.set_twitch_status(text)
        self._win.dashboard.on_stream(channel, stream)  # after twitch_live
