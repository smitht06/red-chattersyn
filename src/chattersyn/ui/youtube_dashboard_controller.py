"""The dashboard's YouTube section for MainWindow (youtube-dashboard
capability): per-tab YouTube stream facts from the service's state events,
painted into the section for the current tab, the subscriber count, and the
Connect YouTube link. MainWindow keeps one-line hooks; the state lives on
`win._youtube_dash`.

Rules:
- The section reads nothing about the video itself: live state, viewers,
  uptime, title, likes and category come from the tab's own YouTube checks.
- The subscriber count is read only for the current tab, only while the panel
  is shown (folded or not): when it is shown, on a tab switch, when the tab's
  YouTube channel becomes known, then every 10 minutes; never while its quota
  pool is used up. An answer is painted only if its tab is still current.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from collections.abc import Callable
from dataclasses import dataclass, field

from PySide6.QtCore import QDateTime, QLocale, QTimer

from ..core.tasks import spawn
from ..services.youtube.api import YoutubeApiError
from ..services.youtube.dashboard import (
    next_editable,
    region_and_language,
    state_text,
    subscribers_text,
)
from ..services.youtube.quota import Pool
from ..services.youtube.service import WatchState, YoutubeState
from .tab import Tab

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


@dataclass
class YouTubeDashState:
    tabs: dict[str, TabYouTube] = field(default_factory=dict)  # by tab key
    subscribers: dict[str, tuple[int | None, bool]] = field(default_factory=dict)  # by channel
    timer: QTimer | None = None
    edits: dict[EditKey, tuple[str | None, str | None]] = field(default_factory=dict)
    painted: EditKey | None = None  # whose title/category the section holds
    categories: list[tuple[str, str]] | None = None  # (id, name); None = not read
    categories_reading: bool = False
    saving: set[EditKey] = field(default_factory=set)  # one save at a time per video
    closed: bool = False  # the window closed: nothing paints or ticks any more


def _state(win) -> YouTubeDashState:
    state = getattr(win, "_youtube_dash", None)
    if state is None:
        state = win._youtube_dash = YouTubeDashState()
        state.timer = QTimer(win)
        state.timer.setInterval(SUBSCRIBER_INTERVAL_MS)
        state.timer.timeout.connect(lambda: _subscriber_tick(win))
    return state


def _host(win):
    return getattr(win, "_dashboard_host", None)


def _section(win):
    return win._dashboard_host.panel.youtube


def _current_tab(win):
    widget = win._notebook.currentWidget()
    return widget if isinstance(widget, Tab) and widget.youtube_target else None


def _shown(win) -> bool:
    host = _host(win)
    return host is not None and host.shown


def format_when(when: dt.datetime) -> str:
    """A local date and time in the locale's short format."""
    local = QDateTime.fromSecsSinceEpoch(int(when.timestamp())).toLocalTime()
    return QLocale().toString(local, QLocale.FormatType.ShortFormat)


def _format_time(when: dt.datetime) -> str:
    """A local time in the locale's short format ("9:05 PM", "21:05")."""
    local = QDateTime.fromSecsSinceEpoch(int(when.timestamp())).toLocalTime()
    return QLocale().toString(local.time(), QLocale.FormatType.ShortFormat)


# -- hooks -------------------------------------------------------------------------------

def on_state(win, tab, event: YoutubeState, on_tab_changed: Callable[[object, Tab], None]) -> None:
    """A YouTube state event for `tab` (after the tab recorded its ids).
    `on_tab_changed(win, tab)` lets the dashboard header and feed follow; it is
    passed in because dashboard_controller imports this module."""
    state = _state(win)
    record = state.tabs.setdefault(tab.tab_key, TabYouTube())
    channel_known = bool(record.channel_id)
    if event.video_id and record.video_id and event.video_id != record.video_id:
        # Another video: its edits are gone, and so is "editable" until it says.
        state.edits.pop((tab.tab_key, record.video_id), None)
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
    youtube = getattr(win, "_youtube", None)
    own = youtube is not None and youtube.owns_channel(record.channel_id)
    was_editable = record.editable
    record.editable = next_editable(own, event.state, was_editable)
    if record.editable:
        record.signin_lost = False
    elif event.state is WatchState.AUTH_REQUIRED and (was_editable or record.signin_lost):
        _keep_edits(win, tab.tab_key, record)  # a new sign-in brings them back
    elif was_editable:
        state.edits.pop((tab.tab_key, record.video_id), None)  # ended: edits dropped
    on_tab_changed(win, tab)
    if tab is _current_tab(win) and _shown(win):
        paint(win)
        if not channel_known and record.channel_id:
            _read_subscribers(win)  # the channel just became known
        if record.editable and not was_editable:
            _ensure_categories(win)


def on_current_tab(win) -> None:
    """The current tab changed: paint it (cached count at once), then read.
    A hidden panel does nothing: showing it paints and reads."""
    if not _shown(win):
        return
    paint(win)
    _state(win).timer.start()  # 10 minutes from this tab's first read
    _read_subscribers(win)
    _ensure_categories(win)


def on_shown_changed(win, shown: bool) -> None:
    timer = _state(win).timer
    if not shown:
        timer.stop()
        _section(win).stop()
        return
    paint(win)
    timer.start()
    _read_subscribers(win)
    _ensure_categories(win)


def on_account_changed(win) -> None:
    """YouTube sign-in or sign-out: the Connect link and editing follow."""
    on_identity_changed(win)


def on_identity_changed(win) -> None:
    """The signed-in YouTube identity became known or went away: decide again,
    from each tab's last state, whether its stream is the user's own."""
    state = _state(win)
    youtube = getattr(win, "_youtube", None)
    for tab_key, record in state.tabs.items():
        own = youtube is not None and youtube.owns_channel(record.channel_id)
        was_editable = record.editable
        record.editable = own and record.settled in (WatchState.LIVE, WatchState.UPCOMING)
        if record.editable:
            record.signin_lost = False
        elif was_editable and (youtube is None or not youtube.self_channel_id()):
            _keep_edits(win, tab_key, record)  # signed out: kept for the next sign-in
        elif was_editable:
            state.edits.pop((tab_key, record.video_id), None)
    if _shown(win):
        paint(win)
        _ensure_categories(win)


def stop(win) -> None:
    """Window closing: no timer may fire afterwards."""
    state = getattr(win, "_youtube_dash", None)
    if state is not None:
        state.closed = True
        if state.timer is not None:
            state.timer.stop()
    if _host(win) is not None:
        _section(win).stop()


def on_tab_closed(win, tab_key: str) -> None:
    """A tab closed: the panel keeps nothing of it (AVF-84)."""
    state = getattr(win, "_youtube_dash", None)
    if state is None:
        return
    state.tabs.pop(tab_key, None)
    for key in [key for key in state.edits if key[0] == tab_key]:
        del state.edits[key]
    if state.painted is not None and state.painted[0] == tab_key:
        state.painted = None


def _keep_edits(win, tab_key: str, record: TabYouTube) -> None:
    """The stream stops being editable only for want of a sign-in: keep its edits
    (the section's, if it holds them) for when the user signs in again."""
    record.signin_lost = True
    state = _state(win)
    key: EditKey = (tab_key, record.video_id)
    if state.painted == key and _host(win) is not None:
        edits = _section(win).edits()
        if edits != (None, None):
            state.edits[key] = edits


def on_error_dismissed(win) -> None:
    """The ✕ of the YouTube section's error line: that tab's save error is gone."""
    tab = _current_tab(win)
    if tab is not None:
        record_for(win, tab).save_error = ""


def channel_name(win, tab) -> str:
    """The tab's YouTube channel name, "" while unknown."""
    record = _state(win).tabs.get(tab.tab_key)
    return record.channel_title if record is not None else ""


def record_for(win, tab) -> TabYouTube:
    return _state(win).tabs.setdefault(tab.tab_key, TabYouTube())


# -- painting ------------------------------------------------------------------------------

def _needs_connect(win, record: TabYouTube) -> bool:
    youtube = getattr(win, "_youtube", None)
    return (youtube is None or not youtube.can_read()
            or record.state is WatchState.AUTH_REQUIRED)


def paint(win) -> None:
    """The current tab's YouTube stream into the section."""
    tab = _current_tab(win)
    if tab is None or _host(win) is None or _state(win).closed:
        return
    record = record_for(win, tab)
    section = _section(win)
    dash = _state(win)
    state = record.state or WatchState.RESOLVING
    connect = _needs_connect(win, record)
    section.set_connect(connect)
    section.set_channel(record.channel_title)
    key: EditKey = (tab.tab_key, record.video_id)
    restore = None
    if dash.painted != key:
        old = dash.painted
        if old is not None and old[0] != key[0] and section.edited_fields():
            dash.edits[old] = section.edits()  # another tab: keep them for its return
        section.clear_edits()  # the same tab on another video: dropped (D20)
        restore = dash.edits.pop(key, None)
        if old is None or old[0] != key[0]:
            # The error line belongs to its tab (AVF-78).
            if record.save_error:
                section.status.show_error(record.save_error)
            else:
                section.status.clear()
        dash.painted = key
    if record.signin_lost and not record.editable:
        # Kept for the next sign-in (AVF-77): the fields hold them, still marked.
        if restore is None and not section.edited_fields():
            restore = dash.edits.get(key)
    elif not record.editable:
        dash.edits.pop(key, None)
        if section.edited_fields():
            section.clear_edits()
        restore = None
    elif restore is None and not section.edited_fields() and key in dash.edits:
        restore = dash.edits.pop(key)  # signed in again: the kept edits return
    section.set_categories(dash.categories)
    section.set_values(record.title, record.category_id)
    if restore is not None:
        section.set_edits(*restore)
    section.set_editable(record.editable)
    live = state is WatchState.LIVE
    section.set_live(live, record.started_at, record.viewers, record.likes)
    if not _shown(win):
        section.stop()  # the uptime ticks only while the panel shows it (AVF-83)
    if not live:
        scheduled = format_when(record.scheduled_start) if record.scheduled_start else ""
        resume = _format_time(record.resume_at) if record.resume_at else ""
        text = "" if connect and state is WatchState.AUTH_REQUIRED else state_text(
            state, scheduled=scheduled, resume=resume, shared=record.shared_limit)
        section.set_state_text(text)
    count, hidden = _state(win).subscribers.get(record.channel_id, (None, False))
    section.set_subscribers(subscribers_text(count, hidden) if record.channel_id else "")


# -- subscriber count ------------------------------------------------------------------------

def _subscriber_tick(win) -> None:
    """The 10-minute timer: read the current tab's count again."""
    _read_subscribers(win)


def _read_subscribers(win) -> None:
    youtube = getattr(win, "_youtube", None)
    tab = _current_tab(win)
    if youtube is None or tab is None or not _shown(win):
        return
    channel_id = record_for(win, tab).channel_id
    if not channel_id or youtube.pool_resume_at(youtube.public_pool()) is not None:
        return
    spawn(_read(win, tab.tab_key, channel_id))


async def _read(win, tab_key: str, channel_id: str) -> None:
    try:
        data = await win._youtube.api.channel_by_id(channel_id)
    except Exception as exc:  # keep the last count (YDB-48)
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
    _state(win).subscribers[channel_id] = (count, hidden)
    tab = _current_tab(win)
    if tab is not None and tab.tab_key == tab_key and _shown(win):
        paint(win)


# -- category list ------------------------------------------------------------------------

def _ensure_categories(win) -> None:
    """Read the category list when the section shows an editable own stream
    and it has not been read this session (again after a failure)."""
    dash = _state(win)
    youtube = getattr(win, "_youtube", None)
    tab = _current_tab(win)
    if (youtube is None or tab is None or not _shown(win) or dash.categories is not None
            or dash.categories_reading or not record_for(win, tab).editable
            or youtube.pool_resume_at(youtube.public_pool()) is not None):
        return
    dash.categories_reading = True
    spawn(_read_categories(win))


async def _read_categories(win) -> None:
    dash = _state(win)
    region, language = region_and_language(QLocale.system().name())
    try:
        items = await win._youtube.api.video_categories(region, language)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # tried again the next time it is needed (YDB-52)
        log.warning("YouTube category list read failed: %s", exc)
        return
    finally:
        dash.categories_reading = False
    dash.categories = [(str(item.get("id", "")), (item.get("snippet") or {}).get("title", ""))
                       for item in items or [] if (item.get("snippet") or {}).get("assignable")]
    if _shown(win):
        paint(win)


def _category_name(win, category_id: str) -> str:
    return next((name for cid, name in _state(win).categories or [] if cid == category_id),
                category_id)


# -- saving -----------------------------------------------------------------------------------

def _reason(exc: BaseException) -> str:
    if isinstance(exc, YoutubeApiError) and exc.message:
        return exc.message
    return (str(exc).splitlines() or [""])[0].strip() or type(exc).__name__


async def save(win) -> None:
    """Save the edited title and/or category of the current tab's own stream:
    read the video's snippet (1 unit), send it back with the edits (50 units)."""
    tab = _current_tab(win)
    youtube = getattr(win, "_youtube", None)
    if tab is None or youtube is None:
        return
    record = record_for(win, tab)
    section = _section(win)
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
    dash = _state(win)
    if key in dash.saving:
        return  # a second Save while one runs would cost another 51 units
    dash.saving.add(key)
    try:
        await _save(win, youtube, section, key, video_id, title, category)
    finally:
        dash.saving.discard(key)


async def _save(win, youtube, section, key: EditKey, video_id: str,
                title: str | None, category: str | None) -> None:
    record = _state(win).tabs[key[0]]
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
            if _is_painted(win, key):
                section.status.show_error(record.save_error)
        if isinstance(exc, YoutubeApiError) and exc.is_unauthenticated:
            _keep_edits(win, key[0], record)  # a new sign-in is needed: keep them
        return
    dash = _state(win)
    dash.edits.pop(key, None)
    if record.video_id == video_id:
        record.save_error = ""
    # Every tab on this stream shows the saved values at once (AVF-79), and the
    # section, shown or hidden, drops this tab's now-saved edits (AVF-76).
    for other in dash.tabs.values():
        if other.video_id == video_id:
            other.title = title if title is not None else other.title
            other.category_id = category if category is not None else other.category_id
    if dash.painted == key and _host(win) is not None:
        section.clear_edits()
        section.set_values(record.title, record.category_id)
    elif dash.painted is not None and dash.painted[1] == video_id and _host(win) is not None:
        section.set_values(record.title, record.category_id)
    if not _is_painted(win, key):
        return  # saved, but the user moved on: nothing to paint
    sentences = []
    if title is not None:
        sentences.append(f"Title set to {title}.")
    if category is not None:
        sentences.append(f"Category set to {_category_name(win, category)}.")
    section.status.show_success(" ".join(sentences))


def _is_painted(win, key: EditKey) -> bool:
    """True while the section still shows `key` (same tab, same video, shown)."""
    tab = _current_tab(win)
    return (tab is not None and _shown(win) and _state(win).painted == key
            and (tab.tab_key, record_for(win, tab).video_id) == key)
