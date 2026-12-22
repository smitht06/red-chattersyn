"""DashboardController: the Dashboard panel's Twitch side and Activity feed. The
YouTube section, the quick actions and EventSub have their own controllers."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QTimer

from ..core.async_tools import spawn
from ..models import Message, Platform
from ..services.twitch import auth as twitch_auth
from ..services.twitch.dashboard import (
    Access,
    ActivityFeed,
    Control,
    feed_grant_scope,
    pick_category,
)
from ..services.twitch.dashboard import access as control_access
from .dashboard.panel import DashboardHost, DashboardPanel
from .tab import Tab

if TYPE_CHECKING:
    from .main_window import MainWindow

log = logging.getLogger(__name__)

SUGGEST_DELAY_MS = 300


def youtube_key(channel_id: str) -> str:
    """The Activity feed key of a YouTube channel's events."""
    return f"yt:{channel_id}" if channel_id else ""


def reason(exc: BaseException) -> str:
    """The first line of an error, for a status line."""
    return (str(exc).splitlines() or [""])[0].strip() or type(exc).__name__


class DashboardController(QObject):
    """The Dashboard panel: follows the current tab's Twitch channel, keeps Stream info
    fresh, saves title and category edits and fills the Activity feed. Reads only while
    shown, and paints an answer only if its channel is still shown (`current`)."""

    def __init__(self, win: MainWindow):
        super().__init__(win)
        self._win = win
        self.host = DashboardHost(win, DashboardPanel(win), win.qsettings)
        self.panel = self.host.panel
        self.channel = ""  # the channel the panel follows
        self.streams: dict[str, dict | None] = {}  # last poll per channel
        self.edits: dict[str, tuple[str | None, str | None, str | None]] = {}
        self.suggest_text = ""
        self.access: dict[Control, Access] = {}  # for the shown channel
        self.feed = ActivityFeed()  # in memory only
        self.suggest_timer = QTimer(self)  # debounce for category suggestions
        self.suggest_timer.setSingleShot(True)
        self.suggest_timer.setInterval(SUGGEST_DELAY_MS)
        self.suggest_timer.timeout.connect(self._suggest_now)
        info = self.panel.stream_info
        info.save_requested.connect(lambda: spawn(self.save()))
        info.category_typed.connect(self._category_typed)
        info.grant_clicked.connect(self.on_grant)
        self.panel.feed.grant_clicked.connect(self.on_grant)
        self.panel.feed.failure_dismissed.connect(
            lambda: win.eventsub.dismiss(self.shown_channel()))
        self.panel.quick_actions.grant_clicked.connect(self.on_grant)
        self.panel.feed.entry_clicked.connect(self._on_entry_clicked)
        self.panel.youtube.connect_clicked.connect(lambda: win.accounts.connect_youtube())
        self.panel.youtube.save_requested.connect(lambda: spawn(win.youtube_dashboard.save()))
        self.panel.youtube.status.dismiss_button.clicked.connect(
            lambda: win.youtube_dashboard.on_error_dismissed())
        win.quick_actions.wire(self.panel.quick_actions)
        self.panel.connect_clicked.connect(win.accounts.connect_twitch)
        self.host.shown_changed.connect(self.on_shown_changed)
        win.notebook.currentChanged.connect(lambda _index: self.sync_channel())

    def sync_channel(self) -> None:
        """Follow the current tab: the header's name, the sections and the reads."""
        self.host.set_channel(self.header_name())
        self.on_current_tab()

    def helix(self):
        """The Twitch Helix client, None without the Twitch service."""
        return getattr(self._win.twitch, "helix", None)

    def has_account(self) -> bool:
        """True with a saved Twitch login."""
        return getattr(self._win.twitch, "tokens", None) is not None

    def shown_channel(self) -> str:
        """The Twitch channel of the current tab ("" for none)."""
        widget = self._win.notebook.currentWidget()
        return (widget.twitch_channel or "") if isinstance(widget, Tab) else ""

    def current(self, channel: str) -> bool:
        """True while `channel` is still what the panel shows, panel visible."""
        return (bool(channel) and self.host.shown and self.shown_channel() == channel
                and self.has_account())

    def stop(self) -> None:
        """Window closing: no timer may fire afterwards."""
        win = self._win
        self.suggest_timer.stop()
        self.panel.stream_info.stop()
        win.youtube_dashboard.stop()
        win.quick_actions.stop()

    def on_tabs_changed(self) -> None:
        """A tab was added or closed: the raid suggestions follow the open tabs."""
        self._win.quick_actions.on_tabs_changed()

    def _on_entry_clicked(self, entry) -> None:
        """An Activity feed entry: the person's user card."""
        win = self._win
        tab = self._current_tab()
        if tab is None:
            return
        if entry.platform is Platform.YOUTUBE:
            win.input.open_usercard_by_login(tab, entry.login, platform=Platform.YOUTUBE,
                                        name=entry.name, user_id=entry.user_id)
        else:
            win.input.open_usercard_by_login(tab, entry.login)

    def note_youtube_message(self, msg: Message, channel_id: str) -> None:
        """One routed YouTube message of the stream on YouTube channel `channel_id`:
        record feed events (shown or not), repaint when the current tab shows it."""
        if not channel_id:
            return
        key = youtube_key(channel_id)
        if self.feed.add(msg, key) is not None and key == self._youtube_feed_key():
            self._paint_feed()

    def _current_tab(self) -> Tab | None:
        widget = self._win.notebook.currentWidget()
        return widget if isinstance(widget, Tab) else None

    def _youtube_feed_key(self) -> str:
        tab = self._current_tab()
        return youtube_key(tab.youtube_channel_id) if tab is not None else ""

    def header_name(self) -> str:
        """The panel header's name: the tab's Twitch channel, else its YouTube
        channel's name ("" while unknown)."""
        tab = self._current_tab()
        if tab is None:
            return ""
        return tab.twitch_channel or self._win.youtube_dashboard.channel_name(tab)

    def on_youtube_tab_changed(self, tab) -> None:
        """A tab's YouTube stream reported new facts: header and feed follow when
        it is the current tab."""
        if tab is not self._current_tab():
            return
        self.host.set_channel(self.header_name())
        self._apply_page()  # a tab opened while running gets its target after it became current
        self._paint_feed()

    def note_message(self, msg: Message) -> None:
        """One routed Twitch message: record feed events for its channel (every
        channel, shown or not), and repaint when it is the shown channel's."""
        if self.feed.add(msg) is not None and msg.channel_id == self.shown_channel():
            self._paint_feed()

    def forget_person(self, platform: Platform, user_id: str) -> None:
        """Drop an ignored person's Activity feed entries, and repaint."""
        if self.feed.forget(platform, user_id):
            self._paint_feed()

    def _paint_feed(self) -> None:
        """The current tab's feed: its Twitch channel's and its YouTube channel's."""
        keys = [self.shown_channel(), self._youtube_feed_key()]
        self.panel.feed.set_entries(
            self.feed.merged(keys), self._win.settings.get("timestamps.format", "HH:mm:ss"))

    def on_roomstate(self, channel: str) -> None:
        """ROOMSTATE merged for `channel`: the chat-mode toggles follow the real state."""
        self._win.quick_actions.on_roomstate(channel)

    def _apply_page(self) -> None:
        """The sections the current tab has; without a Twitch account the Connect
        Twitch line stands where Stream info and Quick actions go."""
        tab = self._current_tab()
        self.panel.set_layout(twitch=bool(self.shown_channel()),
                               youtube=bool(tab is not None and tab.youtube_target),
                               twitch_connect=not self.has_account())
        self._apply_access()

    def _tokens(self):
        return getattr(self._win.twitch, "tokens", None)

    def _scopes(self) -> list[str]:
        return list(getattr(self._tokens(), "scopes", None) or [])

    def _apply_access(self) -> None:
        """Who may use which control, for the shown channel, pushed to both sections."""
        win = self._win
        channel = self.shown_channel()
        tokens = self._tokens()
        broadcaster = bool(channel) and tokens is not None and tokens.login == channel
        moderator = bool(channel) and win.moderation.state.has_twitch_rights(channel)
        scopes = self._scopes()
        live = channel in win.notebook.twitch_live
        result = {control: control_access(control, broadcaster=broadcaster, moderator=moderator,
                                          scopes=scopes, live=live) for control in Control}
        self.access = result
        panel = self.panel
        panel.stream_info.set_access(result[Control.TITLE], result[Control.CATEGORY])
        panel.quick_actions.set_access(result)
        self._paint_feed_access()

    def _paint_feed_access(self) -> None:
        """The Activity feed's Grant link and EventSub failure line, for the shown channel."""
        win = self._win
        feed = self.panel.feed
        channel = self.shown_channel()
        tokens = self._tokens()
        if not channel or tokens is None:
            feed.set_grant("")
            feed.status.clear()
            return
        feed.set_grant(feed_grant_scope(tokens.login == channel,
                                        win.moderation.state.has_twitch_rights(channel), self._scopes()))
        line = win.eventsub.failure_line(channel)
        if line:
            feed.status.show_error(line)
        else:
            feed.status.clear()

    def on_feed_status(self, channel: str) -> None:
        """EventSub failure or recovery for `channel`: repaint when it is shown."""
        if channel == self.shown_channel():
            self._paint_feed_access()

    def on_user_state(self, channel: str) -> None:
        """USERSTATE: the mod rights for `channel` may have changed."""
        if channel and channel == self.shown_channel():
            self._apply_access()

    def _apply_live(self, channel: str) -> None:
        stream = self.streams.get(channel)
        info = self.panel.stream_info
        if stream is None:
            info.set_live(None, None)
        else:
            info.set_live(stream.get("started_at") or None, stream.get("viewer_count"))

    def _spawn_refresh(self) -> None:
        if self.helix() is not None and self.current(self.shown_channel()):
            spawn(self.refresh())  # nothing to read (hidden, no account): no task at all

    def on_current_tab(self) -> None:
        """The current tab changed (or the window just started)."""
        win = self._win
        panel = self.panel
        channel = self.shown_channel()
        panel.quick_actions.dismiss_confirm()  # an armed confirmation must not follow the tab
        changed = channel != self.channel
        if changed:
            info = panel.stream_info
            if self.channel and info.edited_fields():
                self.edits[self.channel] = info.edits()
            self.channel = channel
            info.set_channel_values("", "")
            info.set_followers(None)
            info.clear_edits()
            stored = self.edits.pop(channel, None) if channel else None
            if stored is not None:
                info.set_edits(*stored)
            self._apply_live(channel)
        self._apply_page()
        self._paint_feed()
        win.quick_actions.on_channel(channel, changed)
        self._spawn_refresh()
        win.youtube_dashboard.on_current_tab()

    def on_shown_changed(self, shown: bool) -> None:
        """The panel was shown or hidden: the View menu and the tab headers follow, and
        a shown panel paints and reads."""
        if self._win.menus.dashboard_action is not None:
            self._win.menus.dashboard_action.setChecked(shown)
        for tab in self._win.notebook.tabs:
            tab.header.set_dashboard_shown(shown)
        if shown:
            self._apply_page()
            self._paint_feed()
            self._spawn_refresh()
        self._win.youtube_dashboard.on_shown_changed(shown)

    def on_account_changed(self) -> None:
        """Sign-in or sign-out: the page switches without a restart."""
        self._apply_page()
        self._spawn_refresh()

    def on_stream(self, channel: str, stream: dict | None) -> None:
        """One stream-poll result (None = offline)."""
        self.streams[channel] = stream
        if channel and channel == self.shown_channel():
            self._apply_live(channel)
            self._apply_access()

    def on_poll_round(self) -> None:
        """A live-status round ended: read the shown channel again."""
        self._spawn_refresh()

    async def refresh(self) -> None:
        """Channel info and followers for the shown channel, if the panel is shown."""
        win = self._win
        channel = self.shown_channel()
        helix = self.helix()
        if helix is None or not self.current(channel):
            return
        try:
            broadcaster = await win.pins.broadcaster_id(channel)
            if broadcaster is None:
                return
            reads = [helix.channel_info(broadcaster), helix.channel_followers(broadcaster)]
            shield = win.quick_actions.shield_usable()
            if shield:  # only the broadcaster and moderators may read it
                reads.append(helix.shield_mode(broadcaster, win.quick_actions.moderator_id()))
            info, followers, *rest = await asyncio.gather(*reads, return_exceptions=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("dashboard read failed for %s: %s", channel, exc)
            return
        if not self.current(channel):
            return  # the user moved on while Twitch answered
        if shield and isinstance(rest[0], BaseException):
            log.warning("dashboard shield read failed for %s: %s", channel, rest[0])
        else:
            win.quick_actions.paint_shield(channel, rest[0] if shield else None)
        section = self.panel.stream_info
        if isinstance(info, BaseException):
            log.warning("dashboard channel info failed for %s: %s", channel, info)
        elif info is not None:
            section.set_channel_values(info.get("title", ""), info.get("game_name", ""))
        if isinstance(followers, BaseException):
            log.warning("dashboard followers failed for %s: %s", channel, followers)
        elif followers is not None:
            section.set_followers(followers)

    async def save(self) -> None:
        """Save the edited title and/or category in one Helix call."""
        channel = self.shown_channel()
        helix = self.helix()
        info = self.panel.stream_info
        title, category, picked_id = info.edits()
        if helix is None or not self.current(channel) or (title is None and category is None):
            return
        try:
            broadcaster = await self._win.pins.broadcaster_id(channel)
            if broadcaster is None:
                raise RuntimeError(f"unknown channel {channel}")
            game_id = category_name = None
            if category is not None:
                if picked_id:
                    game_id, category_name = picked_id, category
                else:
                    pick = pick_category(category, await helix.search_categories(category))
                    if pick is None:
                        if self.current(channel):
                            info.status.show_error(f"No Twitch category matches {category}.")
                        return
                    game_id, category_name = pick["id"], pick["name"]
            await helix.modify_channel(broadcaster, title=title, game_id=game_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if self.current(channel):
                info.status.show_error(f"Save failed: {reason(exc)}")
            return
        self.edits.pop(channel, None)
        if not self.current(channel):
            return  # saved, but the user moved on: nothing to paint
        sentences = []
        if title is not None:
            sentences.append(f"Title set to {title}.")
        if category_name is not None:
            sentences.append(f"Category set to {category_name}.")
        current = info.values()
        info.set_channel_values(title if title is not None else current[0],
                                category_name if category_name is not None else current[1])
        info.clear_edits()
        info.status.show_success(" ".join(sentences))

    def _category_typed(self, text: str) -> None:
        self.suggest_text = text.strip()
        if not self.suggest_text or not self.access.get(Control.CATEGORY, Access(False)).usable:
            self.suggest_timer.stop()
            return
        self.suggest_timer.start()

    def _suggest_now(self) -> None:
        channel = self.shown_channel()
        text = self.suggest_text
        if text and self.helix() is not None and self.current(channel):
            spawn(self._suggest(channel, text))

    async def _suggest(self, channel: str, text: str) -> None:
        try:
            results = await self.helix().search_categories(text)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("category search failed: %s", exc)
            return
        info = self.panel.stream_info
        if self.current(channel) and info.category_edit.text().strip() == text:
            info.set_suggestions(results)

    def on_grant(self, scope: str) -> None:
        """A Grant permission link: sign in again asking for `scope` too."""
        win = self._win
        if scope and getattr(win, "twitch", None) is not None:
            spawn(win.accounts.run_twitch_auth(
                twitch_auth.grant_scopes(scope, self._scopes()), from_dashboard=True))
