"""QuickActionsController: the Twitch dashboard's ad, marker, raid, shield mode and
chat modes. The toggles show Twitch's real state (a click never flips them locally),
and answers go to the section's status line, never to the chat."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QTimer

from ..core.async_tools import spawn
from ..services.twitch.dashboard import Control
from .dashboard_controller import reason
from .tab import Tab

if TYPE_CHECKING:
    from .main_window import MainWindow

log = logging.getLogger(__name__)

RAID_COUNTDOWN_MS = 90_000
_AD, _SLOW, _FOLLOWERS = "dashboard/ad_length", "dashboard/slow_seconds", "dashboard/followers_minutes"
_DEFAULTS = {_AD: 60, _SLOW: 30, _FOLLOWERS: 10}
_MODE_KEYS = {"slow": _SLOW, "followers": _FOLLOWERS}
_MODE_NAMES = {"slow": "Slow mode", "followers": "Followers-only mode",
               "subs": "Subscribers-only mode", "emote": "Emote-only mode"}
_MODE_FIELDS = {"subs": "subscriber_mode", "emote": "emote_mode"}


def _load(settings, key: str) -> int:
    if not settings.contains(key):
        return _DEFAULTS[key]
    try:
        return int(settings.value(key))
    except (TypeError, ValueError):
        return _DEFAULTS[key]


class QuickActionsController(QObject):
    """Quick actions of the Twitch dashboard: wires the section's signals to Helix,
    remembers the numbers and keeps one raid countdown per channel. A child of the
    window."""

    def __init__(self, win: MainWindow):
        super().__init__(win)
        self._win = win
        self.timers: dict[str, QTimer] = {}  # raid countdown per channel

    def _qa(self):
        return self._win.dashboard.panel.quick_actions

    def wire(self, qa) -> None:
        """Load the remembered numbers and wire the section's signals (called by the
        dashboard while it builds the panel)."""
        win = self._win
        settings = win.qsettings
        qa.set_ad_length(_load(settings, _AD))
        qa.set_mode_defaults(_load(settings, _SLOW), _load(settings, _FOLLOWERS))
        qa.ad_length_changed.connect(lambda n: settings.setValue(_AD, n))
        qa.run_ad.connect(lambda n: self._go(self.run_ad(win.dashboard.shown_channel(), n)))
        qa.add_marker.connect(lambda: self._go(self.add_marker(win.dashboard.shown_channel())))
        qa.raid.connect(lambda target: self._go(self.raid(win.dashboard.shown_channel(), target)))
        qa.cancel_raid.connect(lambda: self._go(self.cancel_raid(win.dashboard.shown_channel())))
        qa.shield.connect(lambda on: self._go(self.set_shield(win.dashboard.shown_channel(), on)))
        qa.chat_mode.connect(lambda m, on, v: self._chat_mode(m, on, v))
        qa.mode_value.connect(lambda m, v: self._mode_value(m, v))

    def _go(self, coro) -> None:
        if self._win.dashboard.helix() is None:
            coro.close()
            return
        spawn(coro)

    def stop(self) -> None:
        """Window closing: no countdown may fire afterwards."""
        for timer in self.timers.values():
            timer.stop()

    def twitch_channels(self) -> list[str]:
        """The open tabs' Twitch channels, in tab order, once each."""
        win = self._win
        seen: list[str] = []
        for index in range(win.notebook.count()):
            widget = win.notebook.widget(index)
            name = widget.twitch_channel if isinstance(widget, Tab) else ""
            if name and name not in seen:
                seen.append(name)
        return seen

    def on_tabs_changed(self) -> None:
        """The raid suggestions follow the open tabs."""
        self._qa().set_raid_suggestions(self.twitch_channels())

    def on_channel(self, channel: str, changed: bool) -> None:
        """The panel follows `channel` now (`changed`: a different one than before)."""
        qa = self._qa()
        self.on_tabs_changed()
        qa.set_modes(self._win.router.roomstate.get(channel, {}) if channel else {})
        timer = self.timers.get(channel)
        qa.set_raid_pending(timer is not None and timer.isActive())
        if changed:
            qa.set_shield(None)

    def on_roomstate(self, channel: str) -> None:
        """ROOMSTATE for `channel`: the toggles follow when it is shown."""
        win = self._win
        if channel == win.dashboard.shown_channel():
            self._qa().set_modes(win.router.roomstate.get(channel, {}))

    def shield_usable(self) -> bool:
        """True when the account may use shield mode in the shown channel."""
        entry = self._win.dashboard.access.get(Control.SHIELD)
        return entry is not None and entry.usable

    def moderator_id(self) -> str:
        """The signed-in user's Twitch id."""
        return str(self._win.twitch.tokens.user_id)

    def paint_shield(self, channel: str, active: bool | None) -> None:
        """Show `channel`'s shield state while it is shown."""
        if self._win.dashboard.current(channel):
            self._qa().set_shield(active if self.shield_usable() else None)

    async def _run(self, channel: str, action: str, call, ok: str) -> bool:
        """`call(helix, broadcaster_id)`; paint `ok` or "<action> failed: ..." if still shown."""
        win = self._win
        helix = win.dashboard.helix()
        if helix is None or not channel:
            return False
        status = self._qa().status
        try:
            broadcaster = await win.pins.broadcaster_id(channel)
            if broadcaster is None:
                raise RuntimeError(f"unknown channel {channel}")
            await call(helix, broadcaster)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if win.dashboard.current(channel):
                status.show_error(f"{action} failed: {reason(exc)}")
            return False
        if win.dashboard.current(channel):
            status.show_success(ok)
        return True

    async def run_ad(self, channel: str, length: int) -> None:
        """Start a commercial of `length` seconds."""
        await self._run(channel, "Run ad",
                   lambda h, b: h.start_commercial(b, length), f"Commercial started ({length} s).")

    async def add_marker(self, channel: str) -> None:
        """Add a stream marker."""
        await self._run(channel, "Add marker", lambda h, b: h.create_marker(b),
                   "Stream marker added.")

    async def raid(self, channel: str, target: str) -> None:
        """Raid `target`, then count down until Twitch starts it."""
        win = self._win
        target = target.strip().lstrip("#").lower()
        helix = win.dashboard.helix()
        if helix is None or not target:
            return
        try:
            user = await helix.user_by_login(target)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            user, error = None, reason(exc)
        else:
            error = f"no Twitch channel named {target}." if not user or not user.get("id") else ""
        if error:
            if win.dashboard.current(channel):
                self._qa().status.show_error(f"Raid failed: {error}")
            return
        if await self._run(channel, "Raid", lambda h, b: h.start_raid(b, str(user["id"])),
                      f"Raiding {target}."):
            self._start_countdown(channel)

    def _start_countdown(self, channel: str) -> None:
        win = self._win
        timer = self.timers.get(channel)
        if timer is None:
            timer = self.timers[channel] = QTimer(win)
            timer.setSingleShot(True)
            timer.setInterval(RAID_COUNTDOWN_MS)
            timer.timeout.connect(lambda: self._countdown_over(channel))
        timer.start()
        if win.dashboard.shown_channel() == channel:
            self._qa().set_raid_pending(True)

    def _countdown_over(self, channel: str) -> None:
        if self._win.dashboard.shown_channel() == channel:
            self._qa().set_raid_pending(False)

    async def cancel_raid(self, channel: str) -> None:
        """Cancel the pending raid."""
        if await self._run(channel, "Cancel raid", lambda h, b: h.cancel_raid(b), "Raid cancelled."):
            timer = self.timers.get(channel)
            if timer is not None:
                timer.stop()
            self._countdown_over(channel)

    async def set_shield(self, channel: str, active: bool) -> None:
        """Turn shield mode on or off and show Twitch's state after it."""
        state: list[bool | None] = [None]

        async def call(helix, broadcaster):
            mod = self.moderator_id()
            await helix.set_shield_mode(broadcaster, mod, active)
            try:
                state[0] = await helix.shield_mode(broadcaster, mod)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("shield read-back failed: %s", exc)
                state[0] = active

        if await self._run(channel, "Shield mode", call,
                      "Shield mode on." if active else "Shield mode off."):
            self.paint_shield(channel, state[0])

    def _chat_mode(self, mode: str, on: bool, value: int) -> None:
        win = self._win
        if mode in _MODE_KEYS and on:
            win.qsettings.setValue(_MODE_KEYS[mode], value)
        self._go(self.set_chat_mode(win.dashboard.shown_channel(), mode, on, value))

    def _mode_value(self, mode: str, value: int) -> None:
        win = self._win
        win.qsettings.setValue(_MODE_KEYS[mode], value)
        state = win.router.roomstate.get(win.dashboard.shown_channel(), {})
        key = {"slow": "slow", "followers": "followers_only"}[mode]
        current = state.get(key)
        if isinstance(current, int) and (current > 0 if mode == "slow" else current >= 0):
            self._chat_mode(mode, True, value)

    async def set_chat_mode(self, channel: str, mode: str, on: bool, value: int) -> None:
        """Turn a chat mode on (with its value) or off."""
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
        await self._run(channel, name,
                   lambda h, b: h.update_chat_settings(b, self.moderator_id(), **fields), text)
