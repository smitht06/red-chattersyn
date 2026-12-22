"""Moderation and chat safety in the window: mod rights and the user card's YouTube
actions, which rows show (ignore list, hidden words) and the mirror of Twitch's block
list."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING

import httpx
from PySide6.QtCore import QObject

from ..core.async_tools import spawn
from ..models import Author, Message, MessageFlags, Platform
from ..services.moderation import ChatSafety, IgnoredPerson, ModerationState, actor_id
from ..services.twitch.auth import BLOCKS_MANAGE_SCOPE, BLOCKS_READ_SCOPE
from ..services.twitch.helix import HelixError
from . import account_controller, eventsub_controller
from .tab import Tab

if TYPE_CHECKING:
    from .main_window import MainWindow
    from .usercard import UsercardTarget

log = logging.getLogger(__name__)

IDENTITY_RETRY_SECONDS = 300.0  # pause between YouTube identity retry attempts


def _reason(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPError):
        return "can't reach Twitch"
    return str(exc).rstrip(".") or "Twitch refused it"


class ModerationController(QObject):
    """Mod rights (`state`), the ignore list and hidden words (`safety`), the user
    card's YouTube ban, unban and hide, and Twitch block-list sync. A child of the
    window."""

    def __init__(self, win: MainWindow):
        super().__init__(win)
        self._win = win
        self.state = ModerationState()
        self.safety = ChatSafety(win.settings)
        self.identity_retry_at = 0.0  # monotonic stamp of the last identity retry
        self.identity_retry_task: asyncio.Future | None = None
        # Block-list reads running now: each set holds the people changed meanwhile,
        # whom that read's answer must leave alone.
        self._block_reads: list[set[tuple[Platform, str]]] = []
        # (platform, user id) -> blocks or unblocks still on their way to Twitch.
        self._block_changes: dict[tuple[Platform, str], int] = {}

    # -- YouTube ownership ------------------------------------------------------------

    def refresh_youtube_ownership(self) -> None:
        """Re-run the owner check once the signed-in identity is known (it loads after
        a LIVE event when connecting mid-stream)."""
        win = self._win
        if win.youtube is None or not win.youtube.self_channel_id():
            return
        for tab in win.notebook.tabs:
            if tab.youtube_live_chat_id and tab.youtube_channel_id:
                self.state.set_youtube_owner(
                    tab.youtube_live_chat_id,
                    win.youtube.owns_channel(tab.youtube_channel_id))
        win.youtube_dashboard.on_identity_changed()  # own stream: editable now

    def start_identity_retry(self) -> None:
        """A LIVE event while the identity is unknown: start retry_identity, at most
        once per 5 minutes and never while one runs (a stable reader sends no more
        LIVE events, so the loop keeps going until the identity resolves)."""
        now = time.monotonic()
        if (now - self.identity_retry_at > 300
                and (self.identity_retry_task is None or self.identity_retry_task.done())):
            self.identity_retry_at = now
            self.identity_retry_task = asyncio.ensure_future(self.retry_identity())

    async def retry_identity(self) -> None:
        """Retry the identity fetch until it resolves or the account signs out,
        re-checking ownership for every live tab after each attempt."""
        win = self._win
        if win.youtube is None:
            return
        while win.youtube.tokens is not None:
            await win.youtube.load_identity()
            self.refresh_youtube_ownership()
            if win.youtube.self_channel_id():
                return
            await asyncio.sleep(IDENTITY_RETRY_SECONDS)

    # -- the user card's YouTube actions ----------------------------------------------

    async def yt_ban(self, tab: Tab, channel_id: str, duration: int = 0) -> None:
        """Ban (permanent, or `duration` seconds). The ban id is kept for Unban; the
        chat itself shows the ban, so only failures add a row."""
        youtube = self._win.youtube
        assert youtube is not None
        lcid = tab.youtube_live_chat_id
        if not lcid:
            self.yt_note(tab, "no live chat connected — ban not sent")
            return
        try:
            resp = await youtube.api.live_chat_ban(lcid, channel_id, duration=duration)
        except Exception as exc:
            self.yt_note(tab, f"YouTube ban failed: {exc}")
            return
        ban_id = resp.get("id") if isinstance(resp, dict) else None
        if ban_id:
            self.state.remember_youtube_ban(lcid, channel_id, ban_id)

    async def yt_unban(self, tab: Tab, channel_id: str, name: str) -> None:
        """Unban with the remembered ban id."""
        youtube = self._win.youtube
        assert youtube is not None
        lcid = tab.youtube_live_chat_id
        if not lcid:
            self.yt_note(tab, "no live chat connected — unban not sent")
            return
        ban_id = self.state.youtube_ban_id(lcid, channel_id)
        if ban_id is None:
            self.yt_note(tab, f"no ban recorded for {name}")
            return
        try:
            await youtube.api.live_chat_unban(ban_id)
        except Exception as exc:
            self.yt_note(tab, f"YouTube unban failed: {exc}")
            return
        self.state.clear_youtube_ban(lcid, channel_id)
        self.yt_note(tab, f"unbanned {name}")

    def yt_hide_user(self, tab: Tab, channel_id: str, login: str, name: str) -> None:
        """Local hide: gray the user's rows without a server call."""
        rows = tab.view.message_model.update_flags_for_user(
            channel_id, login, MessageFlags.DISABLED, True)
        self.yt_note(tab, f"You hid {name}'s messages ({rows} row{'s' if rows != 1 else ''})")

    def yt_note(self, tab: Tab, text: str) -> None:
        """A YouTube system row in `tab`."""
        tab.add_message(Message.system(
            Platform.YOUTUBE, tab.youtube_live_chat_id or "",
            text, extra={"watch_key": tab.tab_key}))

    def on_delete_requested(self, tab: Tab, msg: Message) -> None:
        """Moderate > Delete message: YouTube hides the one row locally; Twitch runs
        /delete <id>."""
        if msg.platform is Platform.YOUTUBE:
            tab.view.message_model.update_message(
                msg.id, lambda m: setattr(m, "flags", m.flags | MessageFlags.DISABLED))
            return
        if msg.id:
            self._win.input.run_command(tab, f"/delete {msg.id}")

    # -- which rows show --------------------------------------------------------------

    def _own_author(self, platform: Platform) -> Author | None:
        """The signed-in account on `platform`, or None."""
        win = self._win
        service = {Platform.TWITCH: win.twitch, Platform.YOUTUBE: win.youtube}.get(platform)
        if service is None:
            return None
        try:
            return service.self_author()
        except AttributeError:
            return None

    def _is_own(self, msg: Message) -> bool:
        own = self._own_author(msg.platform)
        return (own is not None and bool(own.user_id) and msg.author is not None
                and msg.author.user_id == own.user_id)

    def allows(self, msg: Message) -> bool:
        """False for a hidden message: from an ignored person, or holding a hidden word
        (never the user's own)."""
        return not self.safety.hides(msg, own=self._is_own(msg))

    def skip_predicate(self) -> Callable[[Message], bool]:
        """For HighlightController.set_skip: hidden messages, and EventSub rows whose
        chat switch is off, make no highlight or sound."""
        return lambda msg: (not self.allows(msg)
                            or not eventsub_controller.shows_in_chat(self._win.settings, msg))

    def apply_ignore(self, person: IgnoredPerson) -> None:
        """Remove `person`'s chat and event rows from every tab, the OBS page and the
        Activity feed. Moderation rows have no actor id and stay."""
        def by_person(msg: Message) -> bool:
            return msg.platform is person.platform and actor_id(msg) == person.user_id

        win = self._win
        overlay = win.overlay.bridge
        for tab in win.notebook.tabs:
            removed = tab.message_model.remove_where(by_person)
            if removed and overlay is not None and overlay.model is tab.message_model:
                overlay.forget(removed)
        win.dashboard.forget_person(person.platform, person.user_id)

    # -- ignore and block -------------------------------------------------------------

    def can_block(self) -> bool:
        """Signed in to Twitch with both block permissions."""
        twitch = self._win.twitch
        tokens = getattr(twitch, "tokens", None) if twitch is not None else None
        if tokens is None or not tokens.user_id or getattr(twitch, "helix", None) is None:
            return False
        return {BLOCKS_READ_SCOPE, BLOCKS_MANAGE_SCOPE} <= set(tokens.scopes or [])

    def _signed_in(self) -> bool:
        twitch = self._win.twitch
        tokens = getattr(twitch, "tokens", None) if twitch is not None else None
        return bool(tokens is not None and tokens.user_id)

    def _current_tab(self) -> Tab | None:
        widget = self._win.notebook.currentWidget()
        return widget if isinstance(widget, Tab) else None

    def _row(self, text: str) -> None:
        """A row in the current tab (block and unblock outcomes)."""
        tab = self._current_tab()
        if tab is not None:
            tab.add_message(Message.system(Platform.TWITCH, tab.twitch_channel, text))

    def _still_blocked(self, person: IgnoredPerson) -> None:
        self._row(f"{person.name} is still blocked on Twitch: unblock them on twitch.tv, "
                  "or they'll be ignored again when ChatterSyn next reads your block list.")

    def ignore(self, target: UsercardTarget) -> None:
        """The card's Ignore: add the person to the ignore list and remove their rows; a
        Twitch person is also blocked on the signed-in account when ChatterSyn may."""
        if not target.user_id:
            return
        person = IgnoredPerson(target.platform, target.user_id,
                               target.display_name or target.login)
        self._note_user_change(person.platform, person.user_id)
        self.safety.ignore(person)
        self.apply_ignore(person)
        if person.platform is not Platform.TWITCH:
            return
        if self.can_block():
            self._begin_change(person.platform, person.user_id)
            spawn(self._block(person, self._win.twitch.tokens.user_id))
        elif self._signed_in():  # an older sign-in: offer the block permission
            tab = self._current_tab()
            if tab is not None:
                tab.add_message(account_controller.block_grant_row(
                    Platform.TWITCH, tab.twitch_channel, person.user_id, person.name))

    async def block_after_grant(self, tab: Tab, user_id: str, name: str) -> None:
        """The grant from an ignore's row went through: block the person now, and say
        how it went in the row's tab."""
        win = self._win
        self._begin_change(Platform.TWITCH, user_id)
        try:
            await win.twitch.helix.block_user(user_id)
        except (HelixError, httpx.HTTPError) as exc:  # stays ignored in ChatterSyn only
            text = account_controller.BLOCK_FAILED_ROW.format(name=name, reason=_reason(exc))
        else:
            known = next((p for p in self.safety.people()
                          if p.platform is Platform.TWITCH and p.user_id == user_id), None)
            if known is not None:
                self.safety.ignore(replace(known, blocked_for=win.twitch.tokens.user_id))
            text = account_controller.BLOCK_GRANTED_ROW.format(name=name)
        finally:
            self._end_change(Platform.TWITCH, user_id)
        tab.add_message(Message.system(Platform.TWITCH, tab.twitch_channel, text))

    async def _block(self, person: IgnoredPerson, account_id: str) -> None:
        """Spawned after `_begin_change`."""
        try:
            await self._win.twitch.helix.block_user(person.user_id)
        except (HelixError, httpx.HTTPError) as exc:  # stays ignored in ChatterSyn only
            self._row(f"Couldn't block {person.name} on Twitch: {_reason(exc)}.")
            return
        else:
            if self.safety.is_ignored(person.platform, person.user_id):
                self.safety.ignore(replace(person, blocked_for=account_id))
        finally:
            self._end_change(person.platform, person.user_id)

    def unignore(self, platform: Platform, user_id: str) -> None:
        """The card's Unignore (and the Safety page's Remove): new messages show, hidden
        ones don't come back. A person blocked for the signed-in account is unblocked
        there; one ChatterSyn can't unblock now gets a row."""
        self._note_user_change(platform, user_id)
        person = self.safety.unignore(platform, user_id)
        if person is None or not person.blocked_for:
            return
        if self.can_block() and self._win.twitch.tokens.user_id == person.blocked_for:
            self._begin_change(person.platform, person.user_id)
            spawn(self._unblock(person))
        else:
            self._still_blocked(person)

    async def _unblock(self, person: IgnoredPerson) -> None:
        """Spawned after `_begin_change`."""
        try:
            await self._win.twitch.helix.unblock_user(person.user_id)
        except (HelixError, httpx.HTTPError):
            self._still_blocked(person)
        finally:
            self._end_change(person.platform, person.user_id)

    def on_card_ignore(self, target: UsercardTarget, ignored: bool) -> None:
        """UsercardPopup.ignore_toggled."""
        if ignored:
            self.ignore(target)
        else:
            self.unignore(target.platform, target.user_id)

    # -- Twitch's block list ----------------------------------------------------------

    def _note_user_change(self, platform: Platform, user_id: str) -> None:
        """An ignore or unignore: block-list reads still running leave this person
        alone, so their older answer can't undo it."""
        for touched in self._block_reads:
            touched.add((platform, user_id))

    def _begin_change(self, platform: Platform, user_id: str) -> None:
        """A block or unblock is about to go to Twitch: a read answering before it is
        done may hold the old list, so reads leave this person alone until
        `_end_change`. Called when the request is spawned."""
        key = (platform, user_id)
        self._block_changes[key] = self._block_changes.get(key, 0) + 1

    def _end_change(self, platform: Platform, user_id: str) -> None:
        """The block or unblock is done: reads still running leave the person alone too."""
        self._note_user_change(platform, user_id)
        key = (platform, user_id)
        if self._block_changes.get(key, 0) > 1:
            self._block_changes[key] -= 1
        else:
            self._block_changes.pop(key, None)

    def _left_alone(self, touched: set, user_id: str) -> bool:
        key = (Platform.TWITCH, user_id)
        return key in touched or key in self._block_changes

    async def sync_block_list(self) -> None:
        """Mirror the signed-in Twitch account's block list: everyone on it is ignored
        as blocked for that account; people blocked for it who left the list are
        unignored; every other entry stays. A read that fails changes nothing."""
        twitch = self._win.twitch
        tokens = getattr(twitch, "tokens", None) if twitch is not None else None
        if (tokens is None or not tokens.user_id or getattr(twitch, "helix", None) is None
                or BLOCKS_READ_SCOPE not in (tokens.scopes or [])):
            return
        account = tokens.user_id
        touched: set[tuple[Platform, str]] = set()
        self._block_reads.append(touched)
        try:
            rows = await twitch.helix.blocked_users(account)
        except (HelixError, httpx.HTTPError) as exc:
            log.info("Reading the Twitch block list failed: %s", exc)
            return
        finally:
            self._block_reads.remove(touched)
        on_list = {row["user_id"]: row for row in rows}
        current = {p.user_id: p for p in self.safety.people()
                   if p.platform is Platform.TWITCH}
        for user_id, row in on_list.items():
            if self._left_alone(touched, user_id):
                continue
            known = current.get(user_id)
            if known is not None and known.blocked_for == account:
                continue
            person = IgnoredPerson(Platform.TWITCH, user_id,
                                   row.get("display_name") or row.get("user_login") or user_id,
                                   blocked_for=account)
            self.safety.ignore(person)
            self.apply_ignore(person)
        for person in current.values():
            if (person.blocked_for == account and person.user_id not in on_list
                    and not self._left_alone(touched, person.user_id)):
                self.safety.unignore(Platform.TWITCH, person.user_id)
