"""PinController: chat pins for the window. Twitch announces pin changes nowhere (no
IRC, no EventSub), so checking is the only way to see pins made on twitch.tv."""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject

from ..core.async_tools import spawn
from ..models import Message, Platform
from ..services.twitch import auth
from ..services.twitch.helix import ChatPin, HelixError, failure_row, pin_from_helix

if TYPE_CHECKING:
    from .main_window import MainWindow
    from .tab import Tab

log = logging.getLogger(__name__)

PIN_CHECK_SECONDS = 30


def _same(a: ChatPin | None, b: ChatPin | None) -> bool:
    if a is None or b is None:
        return a is b
    return (a.message_id, a.ends_at, a.pinned_by_name, a.text) == (
        b.message_id, b.ends_at, b.pinned_by_name, b.text)


class PinController(QObject):
    """Chat pins: real Twitch pins where the user may pin (broadcaster or moderator,
    signed in with the chat-messages permission), local pins elsewhere, and a check of
    every shown channel's pin every 30 seconds. A child of the window."""

    def __init__(self, win: MainWindow):
        super().__init__(win)
        self._win = win
        self._broadcaster_ids: dict[str, str] = {}
        # Bumped by every pin or unpin from ChatterSyn: a check already running when it
        # happened throws its stale answer away.
        self._generation: dict[str, int] = {}
        self._pins: dict[str, ChatPin | None] = {}
        self.check_task: asyncio.Future | None = None

    def start_checks(self) -> None:
        """Start the 30-second check loop (once)."""
        if self.check_task is None:
            self.check_task = asyncio.ensure_future(self.check_loop())

    async def stop_checks(self) -> None:
        """Stop the check loop and wait for it to end."""
        task, self.check_task = self.check_task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    def on_pin_requested(self, tab: Tab, msg: Message, duration=None) -> None:
        """A row's pin button or Moderate menu."""
        spawn(self.pin(tab, msg, duration))

    def on_twitch_unpin_requested(self, tab: Tab, message_id: str) -> None:
        """The × on the banner's Twitch pin."""
        spawn(self.unpin(tab, message_id))

    def _helix_and_tokens(self):
        twitch = self._win.twitch
        helix = getattr(twitch, "helix", None) if twitch is not None else None
        tokens = getattr(twitch, "tokens", None) if twitch is not None else None
        return helix, tokens

    def may_pin(self, channel: str) -> bool:
        """Broadcaster or moderator of `channel`, signed in with the permission."""
        helix, tokens = self._helix_and_tokens()
        if not channel or helix is None or tokens is None or not getattr(tokens, "user_id", ""):
            return False
        if auth.CHAT_MESSAGES_SCOPE not in (getattr(tokens, "scopes", None) or []):
            return False
        return self._win.moderation.state.has_twitch_rights(channel)

    def pin_mode(self, tab: Tab, msg: Message) -> str:
        """"real" for a Twitch row in a channel where the user may pin, else "local"."""
        if msg.platform is Platform.TWITCH and self.may_pin(tab.twitch_channel):
            return "real"
        return "local"

    async def broadcaster_id(self, channel: str) -> str | None:
        """`channel`'s Twitch user id, looked up once; None for an unknown channel."""
        if channel not in self._broadcaster_ids:
            helix, _ = self._helix_and_tokens()
            user = await helix.user_by_login(channel)
            if not user or not user.get("id"):
                return None
            self._broadcaster_ids[channel] = str(user["id"])
        return self._broadcaster_ids[channel]

    def _bump(self, channel: str) -> None:
        self._generation[channel] = self._generation.get(channel, 0) + 1

    def _apply(self, channel: str, pin: ChatPin | None, *, force: bool = False) -> None:
        """Show `pin` (or no pin) in every tab on `channel`."""
        self._pins[channel] = pin
        for tab in self._win.notebook.tabs:
            if tab.twitch_channel != channel:
                continue
            if not force and _same(tab.pin_banner.twitch_pin(), pin):
                continue  # per tab: a tab opened later still gets the known pin
            chat_msg = tab.view.message_model.message_by_id(pin.message_id) if pin else None
            tab.pin_banner.set_twitch_pin(pin, chat_msg)

    def _pin_from_message(self, msg: Message, duration: int | None) -> ChatPin:
        twitch = self._win.twitch
        me = twitch.self_author() if twitch is not None and hasattr(twitch, "self_author") else None
        author = msg.author
        ends_at = (dt.datetime.now(dt.UTC) + dt.timedelta(seconds=duration)
                   if duration is not None else None)
        return ChatPin(
            message_id=msg.id,
            sender_login=author.login if author else "",
            sender_name=author.name if author else "",
            pinned_by_name=me.name if me is not None else "",
            text=msg.plain,
            ends_at=ends_at,
        )

    async def pin(self, tab: Tab, msg: Message, duration) -> None:
        """The hover button / Moderate menu: a real pin where possible, else local."""
        if duration == "local" or self.pin_mode(tab, msg) != "real":
            tab.show_local_pin(msg)
            return
        channel = tab.twitch_channel
        helix, tokens = self._helix_and_tokens()
        try:
            broadcaster = await self.broadcaster_id(channel)
            if broadcaster is None:
                tab.twitch_note(failure_row("pin", None))
                return
            await helix.pin_chat_message(broadcaster, tokens.user_id, msg.id, duration)
        except asyncio.CancelledError:
            raise
        except HelixError as exc:
            tab.twitch_note(failure_row("pin", exc.status))
            return
        except Exception as exc:
            log.warning("pin failed in %s: %s", channel, exc)
            tab.twitch_note(failure_row("pin", None))
            return
        self._bump(channel)
        self._apply(channel, self._pin_from_message(msg, duration), force=True)
        spawn(self.check_channel(channel))  # Twitch's own end time and pinner

    async def unpin(self, tab: Tab, message_id: str) -> None:
        """The banner's × on the Twitch pin row."""
        channel = tab.twitch_channel
        if not self.may_pin(channel):
            tab.twitch_note(failure_row("unpin", 403))
            return
        helix, tokens = self._helix_and_tokens()
        try:
            broadcaster = await self.broadcaster_id(channel)
            if broadcaster is None:
                tab.twitch_note(failure_row("unpin", None))
                return
            await helix.unpin_chat_message(broadcaster, tokens.user_id, message_id)
        except asyncio.CancelledError:
            raise
        except HelixError as exc:
            tab.twitch_note(failure_row("unpin", exc.status))
            return
        except Exception as exc:
            log.warning("unpin failed in %s: %s", channel, exc)
            tab.twitch_note(failure_row("unpin", None))
            return
        self._bump(channel)
        self._apply(channel, None, force=True)
        spawn(self.check_channel(channel))

    async def unpin_current(self, tab: Tab) -> None:
        """/unpin: ask Twitch for the current pin, then unpin it."""
        channel = tab.twitch_channel
        _, tokens = self._helix_and_tokens()
        if (tokens is not None and channel and self._win.moderation.state.has_twitch_rights(channel)
                and auth.CHAT_MESSAGES_SCOPE not in (getattr(tokens, "scopes", None) or [])):
            self._win.accounts.grant_note(tab, "unpin", auth.CHAT_MESSAGES_SCOPE)  # rights, no permission
            return
        if not self.may_pin(channel):
            tab.twitch_note(failure_row("unpin", 403))
            return
        helix, tokens = self._helix_and_tokens()
        try:
            broadcaster = await self.broadcaster_id(channel)
            if broadcaster is None:  # couldn't look the channel up: not "no pin"
                tab.twitch_note(failure_row("unpin", None))
                return
            entry = await helix.get_chat_pin(broadcaster, tokens.user_id)
        except asyncio.CancelledError:
            raise
        except HelixError as exc:
            tab.twitch_note(failure_row("unpin", exc.status))
            return
        except Exception as exc:
            log.warning("unpin lookup failed in %s: %s", channel, exc)
            tab.twitch_note(failure_row("unpin", None))
            return
        current = pin_from_helix(entry) if entry else None
        if current is None:
            tab.twitch_note("There's no pinned message.")
            return
        await self.unpin(tab, current.message_id)

    async def check_channel(self, channel: str) -> None:
        """Ask Twitch for `channel`'s pin; a failure changes nothing."""
        if not self.may_pin(channel):
            if self._pins.get(channel) is not None:
                self._apply(channel, None)  # rights lost: Twitch won't tell us any more
            return
        generation = self._generation.get(channel, 0)
        helix, tokens = self._helix_and_tokens()
        try:
            broadcaster = await self.broadcaster_id(channel)
            if broadcaster is None:
                return
            entry = await helix.get_chat_pin(broadcaster, tokens.user_id)
            current = pin_from_helix(entry) if entry else None
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # network/HTTP/odd answer: keep the banner, try next time
            log.info("pin check failed for %s: %s", channel, exc)
            return
        if self._generation.get(channel, 0) != generation:
            return  # a pin/unpin from ChatterSyn happened meanwhile: this answer is stale
        self._apply(channel, current)

    async def check_all(self) -> None:
        """One round: each channel shown in a tab, once."""
        channels = sorted({tab.twitch_channel for tab in self._win.notebook.tabs if tab.twitch_channel})
        for channel in channels:
            await self.check_channel(channel)

    async def check_loop(self) -> None:
        """Check every shown channel's pin every 30 seconds until cancelled."""
        while True:
            try:
                await self.check_all()
            except asyncio.CancelledError:
                raise
            except Exception:  # never let one bad round end the checks for the session
                log.exception("pin check round failed")
            await asyncio.sleep(PIN_CHECK_SECONDS)
