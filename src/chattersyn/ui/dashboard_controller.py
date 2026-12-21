"""The Dashboard panel's brain (the panel opens on every tab): follows the current
tab's Twitch channel, picks which sections show (the Connect Twitch line replaces
only the Twitch sections), keeps Stream info and Quick actions fresh and saves
Twitch title and category edits, and fills the Activity feed with Twitch and
YouTube events by their own time. The YouTube section has its own controller,
youtube_dashboard_controller. MainWindow keeps one-line hooks; the state lives
on `win._dashboard`.

Rules that every later part of the dashboard relies on:
- Reads (channel info, followers, and later the shield state) happen only for
  the shown channel and only while the panel is shown, so a hidden panel costs
  no Twitch requests.
- An async answer is painted only if its channel is still the shown channel
  and the panel is still shown (`_current`); otherwise it is dropped.
- Unsaved title/category edits belong to a channel and come back when the tab
  does.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

from PySide6.QtCore import QTimer

from ..core.tasks import spawn
from ..models.message import Message, Platform
from ..services.twitch import auth as twitch_auth
from ..services.twitch.dashboard import (
    Access,
    ActivityFeed,
    Control,
    access,
    feed_grant_scope,
    pick_category,
)
from . import dashboard_actions, eventsub_controller, youtube_dashboard_controller
from .dashboard_shared import current as _current
from .dashboard_shared import has_account as _has_account
from .dashboard_shared import helix as _helix
from .dashboard_shared import panel as _panel
from .dashboard_shared import reason as _reason
from .dashboard_shared import shown_channel
from .pin_controller import broadcaster_id
from .tab import Tab

log = logging.getLogger(__name__)


@dataclass
class DashboardState:
    channel: str = ""  # the channel the panel currently follows
    streams: dict[str, dict | None] = field(default_factory=dict)  # last poll per channel
    edits: dict[str, tuple[str | None, str | None, str | None]] = field(default_factory=dict)
    suggest_timer: QTimer | None = None  # debounce for category suggestions
    suggest_text: str = ""
    access: dict[Control, Access] = field(default_factory=dict)  # for the shown channel
    feed: ActivityFeed = field(default_factory=ActivityFeed)  # in memory only


SUGGEST_DELAY_MS = 300


def _state(win) -> DashboardState:
    state = getattr(win, "_dashboard", None)
    if state is None:
        state = win._dashboard = DashboardState()
        _connect(win, state)
    return state


def _connect(win, state: DashboardState) -> None:
    panel = _panel(win)
    info = panel.stream_info
    timer = state.suggest_timer = QTimer(win)
    timer.setSingleShot(True)
    timer.setInterval(SUGGEST_DELAY_MS)
    timer.timeout.connect(lambda: _suggest_now(win))
    info.save_requested.connect(lambda: spawn(save(win)))
    info.category_typed.connect(lambda text: _category_typed(win, text))
    info.grant_clicked.connect(lambda scope: on_grant(win, scope))
    panel.feed.grant_clicked.connect(lambda scope: on_grant(win, scope))
    panel.feed.failure_dismissed.connect(
        lambda: eventsub_controller.dismiss(win, shown_channel(win)))
    panel.quick_actions.grant_clicked.connect(lambda scope: on_grant(win, scope))
    panel.feed.entry_clicked.connect(lambda entry: _on_entry_clicked(win, entry))
    panel.youtube.connect_clicked.connect(lambda: win._connect_youtube())
    panel.youtube.save_requested.connect(lambda: spawn(youtube_dashboard_controller.save(win)))
    panel.youtube.status.dismiss_button.clicked.connect(
        lambda: youtube_dashboard_controller.on_error_dismissed(win))
    dashboard_actions.connect(win)


def stop(win) -> None:
    """Window closing: no timer may fire afterwards."""
    state = getattr(win, "_dashboard", None)
    if state is not None and state.suggest_timer is not None:
        state.suggest_timer.stop()
    if getattr(win, "_dashboard_host", None) is not None:
        win._dashboard_host.panel.stream_info.stop()
    youtube_dashboard_controller.stop(win)
    dashboard_actions.stop(win)


def on_tabs_changed(win) -> None:
    """A tab was added or closed: the raid suggestions follow the open tabs."""
    if getattr(win, "_dashboard_host", None) is not None:
        _state(win)
        dashboard_actions.on_tabs_changed(win)


def _on_entry_clicked(win, entry) -> None:
    tab = _current_tab(win)
    if tab is None:
        return
    if entry.platform is Platform.YOUTUBE:
        win._open_usercard_by_login(tab, entry.login, platform=Platform.YOUTUBE,
                                    name=entry.name, user_id=entry.user_id)
    else:
        win._open_usercard_by_login(tab, entry.login)


def note_youtube_message(win, msg: Message, channel_id: str) -> None:
    """One routed YouTube message of the stream on YouTube channel `channel_id`:
    record feed events (shown or not), repaint when the current tab shows it."""
    if getattr(win, "_dashboard_host", None) is None or not channel_id:
        return
    key = youtube_key(channel_id)
    if _state(win).feed.add(msg, key) is not None and key == _youtube_feed_key(win):
        _paint_feed(win)


def youtube_key(channel_id: str) -> str:
    return f"yt:{channel_id}" if channel_id else ""


def _current_tab(win) -> Tab | None:
    widget = win._notebook.currentWidget()
    return widget if isinstance(widget, Tab) else None


def _youtube_feed_key(win) -> str:
    tab = _current_tab(win)
    return youtube_key(tab.youtube_channel_id) if tab is not None else ""


def header_name(win) -> str:
    """The panel header's name: the tab's Twitch channel, else its YouTube
    channel's name ("" while unknown)."""
    tab = _current_tab(win)
    if tab is None:
        return ""
    return tab.twitch_channel or youtube_dashboard_controller.channel_name(win, tab)


def on_youtube_tab_changed(win, tab) -> None:
    """A tab's YouTube stream reported new facts: header and feed follow when
    it is the current tab."""
    if getattr(win, "_dashboard_host", None) is None or tab is not _current_tab(win):
        return
    win._dashboard_host.set_channel(header_name(win))
    _apply_page(win)  # a tab opened while running gets its target after it became current
    _paint_feed(win)


def note_message(win, msg: Message) -> None:
    """One routed Twitch message: record feed events for its channel (every
    channel, shown or not), and repaint when it is the shown channel's."""
    if getattr(win, "_dashboard_host", None) is None:
        return
    state = _state(win)
    if state.feed.add(msg) is not None and msg.channel_id == shown_channel(win):
        _paint_feed(win)


def forget_person(win, platform: Platform, user_id: str) -> None:
    """Drop an ignored person's Activity feed entries, and repaint."""
    if getattr(win, "_dashboard_host", None) is None:
        return
    if _state(win).feed.forget(platform, user_id):
        _paint_feed(win)


def _paint_feed(win) -> None:
    """The current tab's feed: its Twitch channel's and its YouTube channel's."""
    keys = [shown_channel(win), _youtube_feed_key(win)]
    _panel(win).feed.set_entries(
        _state(win).feed.merged(keys), win._settings.get("timestamps.format", "HH:mm:ss"))


def on_roomstate(win, channel: str) -> None:
    """ROOMSTATE merged for `channel`: the chat-mode toggles follow the real state."""
    if getattr(win, "_dashboard_host", None) is not None:
        _state(win)
        dashboard_actions.on_roomstate(win, channel)


def _apply_page(win) -> None:
    """The sections the current tab has; without a Twitch account the Connect
    Twitch line stands where Stream info and Quick actions go."""
    tab = _current_tab(win)
    _panel(win).set_layout(twitch=bool(shown_channel(win)),
                           youtube=bool(tab is not None and tab.youtube_target),
                           twitch_connect=not _has_account(win))
    _apply_access(win)


def _scopes(win) -> list[str]:
    tokens = getattr(getattr(win, "_twitch", None), "tokens", None)
    return list(getattr(tokens, "scopes", None) or [])


def _apply_access(win) -> None:
    """Who may use which control, for the shown channel, pushed to both sections."""
    channel = shown_channel(win)
    tokens = getattr(getattr(win, "_twitch", None), "tokens", None)
    broadcaster = bool(channel) and tokens is not None and tokens.login == channel
    moderator = bool(channel) and win._moderation.has_twitch_rights(channel)
    scopes = _scopes(win)
    live = channel in win._twitch_live
    result = {control: access(control, broadcaster=broadcaster, moderator=moderator,
                              scopes=scopes, live=live) for control in Control}
    _state(win).access = result
    panel = _panel(win)
    panel.stream_info.set_access(result[Control.TITLE], result[Control.CATEGORY])
    panel.quick_actions.set_access(result)
    _paint_feed_access(win)


def _paint_feed_access(win) -> None:
    """The Activity feed's Grant link and EventSub failure line, for the shown channel."""
    feed = _panel(win).feed
    channel = shown_channel(win)
    tokens = getattr(getattr(win, "_twitch", None), "tokens", None)
    if not channel or tokens is None:
        feed.set_grant("")
        feed.status.clear()
        return
    feed.set_grant(feed_grant_scope(tokens.login == channel,
                                    win._moderation.has_twitch_rights(channel), _scopes(win)))
    line = eventsub_controller.failure_line(win, channel)
    if line:
        feed.status.show_error(line)
    else:
        feed.status.clear()


def on_feed_status(win, channel: str) -> None:
    """EventSub failure or recovery for `channel`: repaint when it is shown."""
    if getattr(win, "_dashboard_host", None) is not None and channel == shown_channel(win):
        _paint_feed_access(win)


def on_user_state(win, channel: str) -> None:
    """USERSTATE: the mod rights for `channel` may have changed."""
    if channel and channel == shown_channel(win):
        _apply_access(win)


def _apply_live(win, channel: str) -> None:
    stream = _state(win).streams.get(channel)
    info = _panel(win).stream_info
    if stream is None:
        info.set_live(None, None)
    else:
        info.set_live(stream.get("started_at") or None, stream.get("viewer_count"))


def _spawn_refresh(win) -> None:
    if _helix(win) is not None and _current(win, shown_channel(win)):
        spawn(refresh(win))  # nothing to read (hidden, no account): no task at all


def on_current_tab(win) -> None:
    """The current tab changed (or the window just started)."""
    state = _state(win)
    panel = _panel(win)
    channel = shown_channel(win)
    panel.quick_actions.dismiss_confirm()  # an armed confirmation must not follow the tab
    changed = channel != state.channel
    if changed:
        info = panel.stream_info
        if state.channel and info.edited_fields():
            state.edits[state.channel] = info.edits()
        state.channel = channel
        info.set_channel_values("", "")
        info.set_followers(None)
        info.clear_edits()
        stored = state.edits.pop(channel, None) if channel else None
        if stored is not None:
            info.set_edits(*stored)
        _apply_live(win, channel)
    _apply_page(win)
    _paint_feed(win)
    dashboard_actions.on_channel(win, channel, changed)
    _spawn_refresh(win)
    youtube_dashboard_controller.on_current_tab(win)


def on_shown_changed(win, shown: bool) -> None:
    if shown:
        _apply_page(win)
        _paint_feed(win)
        _spawn_refresh(win)
    youtube_dashboard_controller.on_shown_changed(win, shown)


def on_account_changed(win) -> None:
    """Sign-in or sign-out: the page switches without a restart."""
    _apply_page(win)
    _spawn_refresh(win)


def on_stream(win, channel: str, stream: dict | None) -> None:
    """One stream-poll result (None = offline)."""
    _state(win).streams[channel] = stream
    if channel and channel == shown_channel(win):
        _apply_live(win, channel)
        _apply_access(win)


def on_poll_round(win) -> None:
    _spawn_refresh(win)


async def refresh(win) -> None:
    """Channel info and followers for the shown channel, if the panel is shown."""
    channel = shown_channel(win)
    helix = _helix(win)
    if helix is None or not _current(win, channel):
        return
    try:
        broadcaster = await broadcaster_id(win, channel)
        if broadcaster is None:
            return
        reads = [helix.channel_info(broadcaster), helix.channel_followers(broadcaster)]
        shield = dashboard_actions.shield_usable(win)
        if shield:  # only the broadcaster and moderators may read it
            reads.append(helix.shield_mode(broadcaster, dashboard_actions.moderator_id(win)))
        info, followers, *rest = await asyncio.gather(*reads, return_exceptions=True)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        log.warning("dashboard read failed for %s: %s", channel, exc)
        return
    if not _current(win, channel):
        return  # the user moved on while Twitch answered
    if shield and isinstance(rest[0], BaseException):
        log.warning("dashboard shield read failed for %s: %s", channel, rest[0])
    else:
        dashboard_actions.paint_shield(win, channel, rest[0] if shield else None)
    section = _panel(win).stream_info
    if isinstance(info, BaseException):
        log.warning("dashboard channel info failed for %s: %s", channel, info)
    elif info is not None:
        section.set_channel_values(info.get("title", ""), info.get("game_name", ""))
    if isinstance(followers, BaseException):
        log.warning("dashboard followers failed for %s: %s", channel, followers)
    elif followers is not None:
        section.set_followers(followers)


# -- saving ---------------------------------------------------------------------------

async def save(win) -> None:
    """Save the edited title and/or category in one Helix call."""
    channel = shown_channel(win)
    helix = _helix(win)
    info = _panel(win).stream_info
    title, category, picked_id = info.edits()
    if helix is None or not _current(win, channel) or (title is None and category is None):
        return
    try:
        broadcaster = await broadcaster_id(win, channel)
        if broadcaster is None:
            raise RuntimeError(f"unknown channel {channel}")
        game_id = category_name = None
        if category is not None:
            if picked_id:
                game_id, category_name = picked_id, category
            else:
                pick = pick_category(category, await helix.search_categories(category))
                if pick is None:
                    if _current(win, channel):
                        info.status.show_error(f"No Twitch category matches {category}.")
                    return
                game_id, category_name = pick["id"], pick["name"]
        await helix.modify_channel(broadcaster, title=title, game_id=game_id)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        if _current(win, channel):
            info.status.show_error(f"Save failed: {_reason(exc)}")
        return
    _state(win).edits.pop(channel, None)
    if not _current(win, channel):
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


# -- category suggestions ------------------------------------------------------------

def _category_typed(win, text: str) -> None:
    state = _state(win)
    state.suggest_text = text.strip()
    if not state.suggest_text or not state.access.get(Control.CATEGORY, Access(False)).usable:
        state.suggest_timer.stop()
        return
    state.suggest_timer.start()


def _suggest_now(win) -> None:
    channel = shown_channel(win)
    text = _state(win).suggest_text
    if text and _helix(win) is not None and _current(win, channel):
        spawn(_suggest(win, channel, text))


async def _suggest(win, channel: str, text: str) -> None:
    try:
        results = await _helix(win).search_categories(text)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        log.warning("category search failed: %s", exc)
        return
    info = _panel(win).stream_info
    if _current(win, channel) and info.category_edit.text().strip() == text:
        info.set_suggestions(results)


# -- Grant permission ------------------------------------------------------------------

def on_grant(win, scope: str) -> None:
    if scope and getattr(win, "_twitch", None) is not None:
        spawn(win._run_twitch_auth(
            twitch_auth.grant_scopes(scope, _scopes(win)), from_dashboard=True))
