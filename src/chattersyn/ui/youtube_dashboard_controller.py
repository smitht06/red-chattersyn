"""YouTubeDashboardController: the Dashboard's YouTube section. Stream facts come
from each tab's own YouTube checks; the subscriber count is read for the current tab
only while the panel shows, then every 10 minutes, never while its quota is used up."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PySide6.QtCore import QDateTime, QLocale, QObject, QTimer

from ..core.async_tools import spawn
from ..services.youtube.api import YoutubeApiError
from ..services.youtube.quota import Pool
from ..services.youtube.service import next_editable, region_and_language, state_text, subscribers_text
from ..services.youtube.watch import WatchState, YoutubeState
from .tab import Tab

if TYPE_CHECKING:
    from .main_window import MainWindow

log = logging.getLogger(__name__)

SUBSCRIBER_INTERVAL_MS = 600_000  # 10 minutes

# A re-check, a quota wait or a vanished chat says nothing about whether the
# stream is still live or scheduled.
_PASSING = {WatchState.RESOLVING, WatchState.QUOTA_EXHAUSTED, WatchState.UNAVAILABLE}


@dataclass
class TabYouTube:
    """What the dashboard knows about one tab's YouTube stream."""

    state: WatchState | None = None
    channel_title: str = ""
    channel_id: str = ""
    video_id: str = ""
    title: str = ""
    category_id: str = ""
    viewers: int | None = None
    started_at: dt.datetime | None = None
    likes: int | None = None
    scheduled_start: dt.datetime | None = None
    resume_at: dt.datetime | None = None
    shared_limit: bool = False  # the wait is the built-in client's shared quota
    editable: bool = False  # the user's own stream, live or scheduled
    settled: WatchState | None = None  # last state that was not a check/wait/hiccup
    save_error: str = ""  # this tab's failed save, shown on it until its ✕
    signin_lost: bool = False  # not editable only for want of a sign-in: edits kept


EditKey = tuple[str, str]  # (tab key, video id)

# The snippet fields videos.update accepts; read-only ones are not sent back.
# defaultAudioLanguage resets to en-US when omitted, so it goes back as well.
WRITABLE_SNIPPET = ("title", "description", "tags", "categoryId", "defaultLanguage",
                    "defaultAudioLanguage")



def format_when(when: dt.datetime) -> str:
    """A local date and time in the locale's short format."""
    local = QDateTime.fromSecsSinceEpoch(int(when.timestamp())).toLocalTime()
    return QLocale().toString(local, QLocale.FormatType.ShortFormat)


def _format_time(when: dt.datetime) -> str:
    """A local time in the locale's short format ("9:05 PM", "21:05")."""
    local = QDateTime.fromSecsSinceEpoch(int(when.timestamp())).toLocalTime()
    return QLocale().toString(local.time(), QLocale.FormatType.ShortFormat)


# -- hooks -------------------------------------------------------------------------------


# -- painting ------------------------------------------------------------------------------


# -- subscriber count ------------------------------------------------------------------------


# -- category list ------------------------------------------------------------------------


# -- saving -----------------------------------------------------------------------------------

def _reason(exc: BaseException) -> str:
    if isinstance(exc, YoutubeApiError) and exc.message:
        return exc.message
    return (str(exc).splitlines() or [""])[0].strip() or type(exc).__name__


class YouTubeDashboardController(QObject):
    """The dashboard's YouTube section: per-tab stream facts from the service's state
    events, the subscriber count, the Connect YouTube link and title and category
    editing of the user's own stream. A child of the window."""

    def __init__(self, win: MainWindow):
        super().__init__(win)
        self._win = win
        self.tabs: dict[str, TabYouTube] = {}  # by tab key
        self.subscribers: dict[str, tuple[int | None, bool]] = {}  # by channel id: count, hidden
        self.edits: dict[EditKey, tuple[str | None, str | None]] = {}
        self.painted: EditKey | None = None  # whose title/category the section holds
        self.categories: list[tuple[str, str]] | None = None  # (id, name); None = not read
        self.categories_reading = False
        self.saving: set[EditKey] = set()  # one save at a time per video
        self.closed = False  # the window closed: nothing paints or ticks any more
        self.timer = QTimer(self)
        self.timer.setInterval(SUBSCRIBER_INTERVAL_MS)
        self.timer.timeout.connect(self._subscriber_tick)

    def _section(self):
        return self._win.dashboard.panel.youtube

    def _current_tab(self):
        widget = self._win.notebook.currentWidget()
        return widget if isinstance(widget, Tab) and widget.youtube_target else None

    def _shown(self) -> bool:
        return self._win.dashboard.host.shown

    def on_state(self, tab: Tab, event: YoutubeState) -> None:
        """A YouTube state event for `tab` (after the tab recorded its ids)."""
        win = self._win
        record = self.tabs.setdefault(tab.tab_key, TabYouTube())
        channel_known = bool(record.channel_id)
        if event.video_id and record.video_id and event.video_id != record.video_id:
            # Another video: its edits are gone, and so is "editable" until it says.
            self.edits.pop((tab.tab_key, record.video_id), None)
            record.editable = False
            record.settled = None
            record.title = record.category_id = ""
        record.state = event.state
        if event.state not in _PASSING:
            record.settled = event.state
        for name in ("channel_title", "channel_id", "video_id", "title", "category_id"):
            value = getattr(event, name) or ""
            if value:
                setattr(record, name, value)
        if event.state is WatchState.LIVE:
            record.viewers = event.viewers
            record.started_at = event.started_at
            record.likes = event.likes
        if event.state is WatchState.UPCOMING:
            record.scheduled_start = event.scheduled_start
        if event.state is WatchState.QUOTA_EXHAUSTED:
            record.resume_at = event.resume_at
            record.shared_limit = event.shared_limit
        youtube = win.youtube
        own = youtube is not None and youtube.owns_channel(record.channel_id)
        was_editable = record.editable
        record.editable = next_editable(own, event.state, was_editable)
        if record.editable:
            record.signin_lost = False
        elif event.state is WatchState.AUTH_REQUIRED and (was_editable or record.signin_lost):
            self._keep_edits(tab.tab_key, record)  # a new sign-in brings them back
        elif was_editable:
            self.edits.pop((tab.tab_key, record.video_id), None)  # ended: edits dropped
        win.dashboard.on_youtube_tab_changed(tab)
        if tab is self._current_tab() and self._shown():
            self.paint()
            if not channel_known and record.channel_id:
                self._read_subscribers()  # the channel just became known
            if record.editable and not was_editable:
                self._ensure_categories()

    def on_current_tab(self) -> None:
        """The current tab changed: paint it (cached count at once), then read.
        A hidden panel does nothing: showing it paints and reads."""
        if not self._shown():
            return
        self.paint()
        self.timer.start()  # 10 minutes from this tab's first read
        self._read_subscribers()
        self._ensure_categories()

    def on_shown_changed(self, shown: bool) -> None:
        """The panel was shown or hidden."""
        timer = self.timer
        if not shown:
            timer.stop()
            self._section().stop()
            return
        self.paint()
        timer.start()
        self._read_subscribers()
        self._ensure_categories()

    def on_account_changed(self) -> None:
        """YouTube sign-in or sign-out: the Connect link and editing follow."""
        self.on_identity_changed()

    def on_identity_changed(self) -> None:
        """The signed-in YouTube identity became known or went away: decide again,
        from each tab's last state, whether its stream is the user's own."""
        youtube = self._win.youtube
        for tab_key, record in self.tabs.items():
            own = youtube is not None and youtube.owns_channel(record.channel_id)
            was_editable = record.editable
            record.editable = own and record.settled in (WatchState.LIVE, WatchState.UPCOMING)
            if record.editable:
                record.signin_lost = False
            elif was_editable and (youtube is None or not youtube.self_channel_id()):
                self._keep_edits(tab_key, record)  # signed out: kept for the next sign-in
            elif was_editable:
                self.edits.pop((tab_key, record.video_id), None)
        if self._shown():
            self.paint()
            self._ensure_categories()

    def stop(self) -> None:
        """Window closing: no timer may fire afterwards."""
        self.closed = True
        self.timer.stop()
        self._section().stop()

    def on_tab_closed(self, tab_key: str) -> None:
        """A tab closed: the panel keeps nothing of it."""
        self.tabs.pop(tab_key, None)
        for key in [key for key in self.edits if key[0] == tab_key]:
            del self.edits[key]
        if self.painted is not None and self.painted[0] == tab_key:
            self.painted = None

    def _keep_edits(self, tab_key: str, record: TabYouTube) -> None:
        """The stream stops being editable only for want of a sign-in: keep its edits
        (the section's, if it holds them) for when the user signs in again."""
        record.signin_lost = True
        key: EditKey = (tab_key, record.video_id)
        if self.painted == key:
            edits = self._section().edits()
            if edits != (None, None):
                self.edits[key] = edits

    def on_error_dismissed(self) -> None:
        """The ✕ of the YouTube section's error line: that tab's save error is gone."""
        tab = self._current_tab()
        if tab is not None:
            self.record_for(tab).save_error = ""

    def channel_name(self, tab) -> str:
        """The tab's YouTube channel name, "" while unknown."""
        record = self.tabs.get(tab.tab_key)
        return record.channel_title if record is not None else ""

    def record_for(self, tab: Tab) -> TabYouTube:
        """What the section knows about `tab`'s stream."""
        return self.tabs.setdefault(tab.tab_key, TabYouTube())

    def _needs_connect(self, record: TabYouTube) -> bool:
        youtube = self._win.youtube
        return (youtube is None or not youtube.can_read()
                or record.state is WatchState.AUTH_REQUIRED)

    def paint(self) -> None:
        """The current tab's YouTube stream into the section."""
        tab = self._current_tab()
        if tab is None or self.closed:
            return
        record = self.record_for(tab)
        section = self._section()
        state = record.state or WatchState.RESOLVING
        connect = self._needs_connect(record)
        section.set_connect(connect)
        section.set_channel(record.channel_title)
        key: EditKey = (tab.tab_key, record.video_id)
        restore = None
        if self.painted != key:
            old = self.painted
            if old is not None and old[0] != key[0] and section.edited_fields():
                self.edits[old] = section.edits()  # another tab: keep them for its return
            section.clear_edits()  # the same tab on another video: dropped
            restore = self.edits.pop(key, None)
            if old is None or old[0] != key[0]:
                # The error line belongs to its tab.
                if record.save_error:
                    section.status.show_error(record.save_error)
                else:
                    section.status.clear()
            self.painted = key
        if record.signin_lost and not record.editable:
            # Kept for the next sign-in: the fields hold them, still marked.
            if restore is None and not section.edited_fields():
                restore = self.edits.get(key)
        elif not record.editable:
            self.edits.pop(key, None)
            if section.edited_fields():
                section.clear_edits()
            restore = None
        elif restore is None and not section.edited_fields() and key in self.edits:
            restore = self.edits.pop(key)  # signed in again: the kept edits return
        section.set_categories(self.categories)
        section.set_values(record.title, record.category_id)
        if restore is not None:
            section.set_edits(*restore)
        section.set_editable(record.editable)
        live = state is WatchState.LIVE
        section.set_live(live, record.started_at, record.viewers, record.likes)
        if not self._shown():
            section.stop()  # the uptime ticks only while the panel shows it
        if not live:
            scheduled = format_when(record.scheduled_start) if record.scheduled_start else ""
            resume = _format_time(record.resume_at) if record.resume_at else ""
            text = "" if connect and state is WatchState.AUTH_REQUIRED else state_text(
                state, scheduled=scheduled, resume=resume, shared=record.shared_limit)
            section.set_state_text(text)
        count, hidden = self.subscribers.get(record.channel_id, (None, False))
        section.set_subscribers(subscribers_text(count, hidden) if record.channel_id else "")

    def _subscriber_tick(self) -> None:
        """The 10-minute timer: read the current tab's count again."""
        self._read_subscribers()

    def _read_subscribers(self) -> None:
        youtube = self._win.youtube
        tab = self._current_tab()
        if youtube is None or tab is None or not self._shown():
            return
        channel_id = self.record_for(tab).channel_id
        if not channel_id or youtube.pool_resume_at(youtube.public_pool()) is not None:
            return
        spawn(self._read(tab.tab_key, channel_id))

    async def _read(self, tab_key: str, channel_id: str) -> None:
        try:
            data = await self._win.youtube.api.channel_by_id(channel_id)
        except Exception as exc:  # keep the last count
            log.warning("subscriber count read failed for %s: %s", channel_id, exc)
            return
        items = (data or {}).get("items") or []
        if not items:
            return
        stats = items[0].get("statistics") or {}
        hidden = bool(stats.get("hiddenSubscriberCount"))
        raw = stats.get("subscriberCount")
        try:
            count = int(raw) if raw not in (None, "") else None
        except (TypeError, ValueError):
            count = None
        self.subscribers[channel_id] = (count, hidden)
        tab = self._current_tab()
        if tab is not None and tab.tab_key == tab_key and self._shown():
            self.paint()

    def _ensure_categories(self) -> None:
        """Read the category list when the section shows an editable own stream
        and it has not been read this session (again after a failure)."""
        youtube = self._win.youtube
        tab = self._current_tab()
        if (youtube is None or tab is None or not self._shown() or self.categories is not None
                or self.categories_reading or not self.record_for(tab).editable
                or youtube.pool_resume_at(youtube.public_pool()) is not None):
            return
        self.categories_reading = True
        spawn(self._read_categories())

    async def _read_categories(self) -> None:
        region, language = region_and_language(QLocale.system().name())
        try:
            items = await self._win.youtube.api.video_categories(region, language)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # tried again the next time it is needed
            log.warning("YouTube category list read failed: %s", exc)
            return
        finally:
            self.categories_reading = False
        self.categories = [(str(item.get("id", "")), (item.get("snippet") or {}).get("title", ""))
                           for item in items or [] if (item.get("snippet") or {}).get("assignable")]
        if self._shown():
            self.paint()

    def _category_name(self, category_id: str) -> str:
        return next((name for cid, name in self.categories or [] if cid == category_id),
                    category_id)

    async def save(self) -> None:
        """Save the edited title and/or category of the current tab's own stream:
        read the video's snippet (1 unit), send it back with the edits (50 units)."""
        tab = self._current_tab()
        youtube = self._win.youtube
        if tab is None or youtube is None:
            return
        record = self.record_for(tab)
        section = self._section()
        title, category = section.edits()
        if not record.editable or not record.video_id or (title is None and category is None):
            return
        resume = youtube.pool_resume_at(Pool.SHARED)
        if resume is not None:
            quota = "Shared YouTube quota" if youtube.shared_limit_reached() else "YouTube quota"
            record.save_error = f"{quota} used up until {_format_time(resume)}."
            section.status.show_error(record.save_error)
            return
        key: EditKey = (tab.tab_key, record.video_id)
        video_id = record.video_id
        if key in self.saving:
            return  # a second Save while one runs would cost another 51 units
        self.saving.add(key)
        try:
            await self._save(youtube, section, key, video_id, title, category)
        finally:
            self.saving.discard(key)

    async def _save(self, youtube, section, key: EditKey, video_id: str,
                    title: str | None, category: str | None) -> None:
        record = self.tabs[key[0]]
        try:
            data = await youtube.api.videos(video_id, signin=True)
            items = (data or {}).get("items") or []
            if not items:
                raise RuntimeError("video not found")
            current = items[0].get("snippet") or {}
            snippet = {name: current[name] for name in WRITABLE_SNIPPET if name in current}
            if title is not None:
                snippet["title"] = title
            if category is not None:
                snippet["categoryId"] = category
            await youtube.api.update_video_snippet(video_id, snippet)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if record.video_id == video_id:
                record.save_error = f"Save failed: {_reason(exc)}"  # its tab's, until ✕
                if self._is_painted(key):
                    section.status.show_error(record.save_error)
            if isinstance(exc, YoutubeApiError) and exc.is_unauthenticated:
                self._keep_edits(key[0], record)  # a new sign-in is needed: keep them
            return
        self.edits.pop(key, None)
        if record.video_id == video_id:
            record.save_error = ""
        # Every tab on this stream shows the saved values at once, and the
        # section, shown or hidden, drops this tab's now-saved edits.
        for other in self.tabs.values():
            if other.video_id == video_id:
                other.title = title if title is not None else other.title
                other.category_id = category if category is not None else other.category_id
        if self.painted == key:
            section.clear_edits()
            section.set_values(record.title, record.category_id)
        elif self.painted is not None and self.painted[1] == video_id:
            section.set_values(record.title, record.category_id)
        if not self._is_painted(key):
            return  # saved, but the user moved on: nothing to paint
        sentences = []
        if title is not None:
            sentences.append(f"Title set to {title}.")
        if category is not None:
            sentences.append(f"Category set to {self._category_name(category)}.")
        section.status.show_success(" ".join(sentences))

    def _is_painted(self, key: EditKey) -> bool:
        """True while the section still shows `key` (same tab, same video, shown)."""
        tab = self._current_tab()
        return (tab is not None and self._shown() and self.painted == key
                and (tab.tab_key, self.record_for(tab).video_id) == key)
