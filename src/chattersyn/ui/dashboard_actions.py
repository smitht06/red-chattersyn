"""Quick actions of the Twitch dashboard: ad, marker, raid, shield mode and chat
modes. Called from `dashboard_controller`; the shown channel and the stale-result
guard (`current`) come from `dashboard_shared`; this module only wires the section's signals to
Helix, remembers the numbers and keeps the raid countdowns.

Rules:
- Chat-mode toggles and the shield switch show Twitch's real state; a click
  never flips them locally (ROOMSTATE / a read-back repaints them).
- No action adds a chat row; the answer goes to the section's status line.
- Texts are the slash-command texts; failures read "<Action> failed: <reason>".
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

from PySide6.QtCore import QTimer

from ..core.tasks import spawn
from ..services.twitch.dashboard import Control
from . import dashboard_shared as shared
from .pin_controller import broadcaster_id
from .tab import Tab

log = logging.getLogger(__name__)

RAID_COUNTDOWN_MS = 90_000
_AD, _SLOW, _FOLLOWERS = "dashboard/ad_length", "dashboard/slow_seconds", "dashboard/followers_minutes"
_DEFAULTS = {_AD: 60, _SLOW: 30, _FOLLOWERS: 10}
_MODE_KEYS = {"slow": _SLOW, "followers": _FOLLOWERS}
_MODE_NAMES = {"slow": "Slow mode", "followers": "Followers-only mode",
               "subs": "Subscribers-only mode", "emote": "Emote-only mode"}
_MODE_FIELDS = {"subs": "subscriber_mode", "emote": "emote_mode"}


@dataclass
class ActionsState:
    timers: dict[str, QTimer] = field(default_factory=dict)  # raid countdown per channel


def _state(win) -> ActionsState:
    return win._dashboard_actions


def _qa(win):
    return shared.panel(win).quick_actions


def connect(win) -> None:
    """Load the remembered numbers and wire the section's signals."""
    win._dashboard_actions = ActionsState()
    qa = _qa(win)
    settings = win._qsettings
    qa.set_ad_length(_load(settings, _AD))
    qa.set_mode_defaults(_load(settings, _SLOW), _load(settings, _FOLLOWERS))
    qa.ad_length_changed.connect(lambda n: settings.setValue(_AD, n))
    qa.run_ad.connect(lambda n: _go(win, run_ad(win, shared.shown_channel(win), n)))
    qa.add_marker.connect(lambda: _go(win, add_marker(win, shared.shown_channel(win))))
    qa.raid.connect(lambda target: _go(win, raid(win, shared.shown_channel(win), target)))
    qa.cancel_raid.connect(lambda: _go(win, cancel_raid(win, shared.shown_channel(win))))
    qa.shield.connect(lambda on: _go(win, set_shield(win, shared.shown_channel(win), on)))
    qa.chat_mode.connect(lambda m, on, v: _chat_mode(win, m, on, v))
    qa.mode_value.connect(lambda m, v: _mode_value(win, m, v))


def _load(settings, key: str) -> int:
    if not settings.contains(key):
        return _DEFAULTS[key]
    try:
        return int(settings.value(key))
    except (TypeError, ValueError):
        return _DEFAULTS[key]


def _go(win, coro) -> None:
    if shared.helix(win) is None:
        coro.close()
        return
    spawn(coro)


def stop(win) -> None:
    state = getattr(win, "_dashboard_actions", None)
    if state is not None:
        for timer in state.timers.values():
            timer.stop()


# -- following the tab ---------------------------------------------------------------

def twitch_channels(win) -> list[str]:
    seen: list[str] = []
    for index in range(win._notebook.count()):
        widget = win._notebook.widget(index)
        name = widget.twitch_channel if isinstance(widget, Tab) else ""
        if name and name not in seen:
            seen.append(name)
    return seen


def on_tabs_changed(win) -> None:
    if getattr(win, "_dashboard_actions", None) is not None:
        _qa(win).set_raid_suggestions(twitch_channels(win))


def on_channel(win, channel: str, changed: bool) -> None:
    """The panel follows `channel` now (`changed`: a different one than before)."""
    qa = _qa(win)
    on_tabs_changed(win)
    qa.set_modes(win._roomstate.get(channel, {}) if channel else {})
    timer = _state(win).timers.get(channel)
    qa.set_raid_pending(timer is not None and timer.isActive())
    if changed:
        qa.set_shield(None)


def on_roomstate(win, channel: str) -> None:
    if getattr(win, "_dashboard_actions", None) is not None and channel == shared.shown_channel(win):
        _qa(win).set_modes(win._roomstate.get(channel, {}))


def shield_usable(win) -> bool:
    entry = shared.access(win).get(Control.SHIELD)
    return entry is not None and entry.usable


def moderator_id(win) -> str:
    return str(win._twitch.tokens.user_id)


def paint_shield(win, channel: str, active: bool | None) -> None:
    if shared.current(win, channel):
        _qa(win).set_shield(active if shield_usable(win) else None)


# -- running an action ---------------------------------------------------------------

async def _run(win, channel: str, action: str, call, ok: str) -> bool:
    """`call(helix, broadcaster_id)`; paint `ok` or "<action> failed: ..." if still shown."""
    helix = shared.helix(win)
    if helix is None or not channel:
        return False
    status = _qa(win).status
    try:
        broadcaster = await broadcaster_id(win, channel)
        if broadcaster is None:
            raise RuntimeError(f"unknown channel {channel}")
        await call(helix, broadcaster)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        if shared.current(win, channel):
            status.show_error(f"{action} failed: {shared.reason(exc)}")
        return False
    if shared.current(win, channel):
        status.show_success(ok)
    return True


async def run_ad(win, channel: str, length: int) -> None:
    await _run(win, channel, "Run ad",
               lambda h, b: h.start_commercial(b, length), f"Commercial started ({length} s).")


async def add_marker(win, channel: str) -> None:
    await _run(win, channel, "Add marker", lambda h, b: h.create_marker(b),
               "Stream marker added.")


async def raid(win, channel: str, target: str) -> None:
    target = target.strip().lstrip("#").lower()
    helix = shared.helix(win)
    if helix is None or not target:
        return
    try:
        user = await helix.user_by_login(target)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        user, error = None, shared.reason(exc)
    else:
        error = f"no Twitch channel named {target}." if not user or not user.get("id") else ""
    if error:
        if shared.current(win, channel):
            _qa(win).status.show_error(f"Raid failed: {error}")
        return
    if await _run(win, channel, "Raid", lambda h, b: h.start_raid(b, str(user["id"])),
                  f"Raiding {target}."):
        _start_countdown(win, channel)


def _start_countdown(win, channel: str) -> None:
    state = _state(win)
    timer = state.timers.get(channel)
    if timer is None:
        timer = state.timers[channel] = QTimer(win)
        timer.setSingleShot(True)
        timer.setInterval(RAID_COUNTDOWN_MS)
        timer.timeout.connect(lambda: _countdown_over(win, channel))
    timer.start()
    if shared.shown_channel(win) == channel:
        _qa(win).set_raid_pending(True)


def _countdown_over(win, channel: str) -> None:
    if shared.shown_channel(win) == channel:
        _qa(win).set_raid_pending(False)


async def cancel_raid(win, channel: str) -> None:
    if await _run(win, channel, "Cancel raid", lambda h, b: h.cancel_raid(b), "Raid cancelled."):
        timer = _state(win).timers.get(channel)
        if timer is not None:
            timer.stop()
        _countdown_over(win, channel)


async def set_shield(win, channel: str, active: bool) -> None:
    state: list[bool | None] = [None]

    async def call(helix, broadcaster):
        mod = moderator_id(win)
        await helix.set_shield_mode(broadcaster, mod, active)
        try:
            state[0] = await helix.shield_mode(broadcaster, mod)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("shield read-back failed: %s", exc)
            state[0] = active

    if await _run(win, channel, "Shield mode", call,
                  "Shield mode on." if active else "Shield mode off."):
        paint_shield(win, channel, state[0])


# -- chat modes ----------------------------------------------------------------------

def _chat_mode(win, mode: str, on: bool, value: int) -> None:
    if mode in _MODE_KEYS and on:
        win._qsettings.setValue(_MODE_KEYS[mode], value)
    _go(win, set_chat_mode(win, shared.shown_channel(win), mode, on, value))


def _mode_value(win, mode: str, value: int) -> None:
    win._qsettings.setValue(_MODE_KEYS[mode], value)
    state = win._roomstate.get(shared.shown_channel(win), {})
    key = {"slow": "slow", "followers": "followers_only"}[mode]
    current = state.get(key)
    if isinstance(current, int) and (current > 0 if mode == "slow" else current >= 0):
        _chat_mode(win, mode, True, value)


async def set_chat_mode(win, channel: str, mode: str, on: bool, value: int) -> None:
    name = _MODE_NAMES[mode]
    if mode == "slow":
        fields = {"slow_mode": on} | ({"slow_mode_wait_time": value} if on else {})
        text = f"{name} on ({value} s)."
    elif mode == "followers":
        fields = {"follower_mode": on} | ({"follower_mode_duration": value} if on else {})
        text = f"{name} on ({f'{value} min' if value else 'any follower'})."
    else:
        fields = {_MODE_FIELDS[mode]: on}
        text = f"{name} on."
    if not on:
        text = f"{name} off."
    await _run(win, channel, name,
               lambda h, b: h.update_chat_settings(b, moderator_id(win), **fields), text)
