"""Chat safety in the window: which rows show, and what an ignore removes
(chat-safety capability). Functions take the MainWindow (`win`)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING

import httpx

from ..core.tasks import spawn
from ..models.message import Author, Message, Platform
from ..services.chat_safety import IgnoredPerson, actor_id
from ..services.twitch.auth import BLOCKS_MANAGE_SCOPE, BLOCKS_READ_SCOPE
from ..services.twitch.helix import HelixError
from . import dashboard_controller, twitch_permissions

log = logging.getLogger(__name__)

if TYPE_CHECKING:
    from .usercard import UsercardTarget


def _own_author(win, platform: Platform) -> Author | None:
    """The signed-in account on `platform`, or None."""
    service = {Platform.TWITCH: win._twitch, Platform.YOUTUBE: win._youtube}.get(platform)
    if service is None:
        return None
    try:
        return service.self_author()
    except AttributeError:
        return None


def _is_own(win, msg: Message) -> bool:
    own = _own_author(win, msg.platform)
    return (own is not None and bool(own.user_id) and msg.author is not None
            and msg.author.user_id == own.user_id)


def allows(win, msg: Message) -> bool:
    """False for a hidden message: from an ignored person, or holding a hidden word
    (never the user's own)."""
    return not win._safety.hides(msg, own=_is_own(win, msg))


def skip_predicate(win) -> Callable[[Message], bool]:
    """For HighlightController.set_skip: hidden messages, and EventSub rows whose chat
    switch is off, make no highlight or sound (AVF-101)."""
    from . import eventsub_controller

    return lambda msg: (not allows(win, msg)
                        or not eventsub_controller.shows_in_chat(win._settings, msg))


def apply_ignore(win, person: IgnoredPerson) -> None:
    """Remove `person`'s chat and event rows from every tab, their messages from the
    OBS page and their Activity feed entries. Moderation rows have no actor id and
    stay."""
    def by_person(msg: Message) -> bool:
        return msg.platform is person.platform and actor_id(msg) == person.user_id

    overlay = win._overlay_bridge
    for tab in win._tabs:
        removed = tab.message_model.remove_where(by_person)
        if removed and overlay is not None and overlay.model is tab.message_model:
            overlay.forget(removed)
    dashboard_controller.forget_person(win, person.platform, person.user_id)


def can_block(win) -> bool:
    """Signed in to Twitch with both block permissions."""
    twitch = win._twitch
    tokens = getattr(twitch, "tokens", None) if twitch is not None else None
    if tokens is None or not tokens.user_id or getattr(twitch, "helix", None) is None:
        return False
    return {BLOCKS_READ_SCOPE, BLOCKS_MANAGE_SCOPE} <= set(tokens.scopes or [])


def _current_tab(win):
    from .tab import Tab
    widget = win._notebook.currentWidget()
    return widget if isinstance(widget, Tab) else None


def _row(win, text: str) -> None:
    """A row in the current tab (block and unblock outcomes)."""
    tab = _current_tab(win)
    if tab is not None:
        tab.add_message(Message.system(Platform.TWITCH, tab.twitch_channel, text))


def _reason(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPError):
        return "can't reach Twitch"
    return str(exc).rstrip(".") or "Twitch refused it"


def _still_blocked(win, person: IgnoredPerson) -> None:
    _row(win, f"{person.name} is still blocked on Twitch: unblock them on twitch.tv, or "
              "they'll be ignored again when ChatterSyn next reads your block list.")


def ignore(win, target: UsercardTarget) -> None:
    """The card's Ignore: add the person to the ignore list and remove their rows; a
    Twitch person is also blocked on the signed-in account when ChatterSyn may."""
    if not target.user_id:
        return
    person = IgnoredPerson(target.platform, target.user_id, target.display_name or target.login)
    _note_user_change(win, person.platform, person.user_id)
    win._safety.ignore(person)
    apply_ignore(win, person)
    if person.platform is not Platform.TWITCH:
        return
    if can_block(win):
        _begin_change(win, person.platform, person.user_id)
        spawn(_block(win, person, win._twitch.tokens.user_id))
    elif _signed_in(win):  # an older sign-in: offer the block permission (AVF-14)
        tab = _current_tab(win)
        if tab is not None:
            tab.add_message(twitch_permissions.block_grant_row(
                Platform.TWITCH, tab.twitch_channel, person.user_id, person.name))


def _signed_in(win) -> bool:
    tokens = getattr(win._twitch, "tokens", None) if win._twitch is not None else None
    return bool(tokens is not None and tokens.user_id)


async def block_after_grant(win, tab, user_id: str, name: str) -> None:
    """The grant from an ignore's row went through: block the person now, and say
    how it went in the row's tab."""
    _begin_change(win, Platform.TWITCH, user_id)
    try:
        await win._twitch.helix.block_user(user_id)
    except (HelixError, httpx.HTTPError) as exc:  # stays ignored in ChatterSyn only
        text = twitch_permissions.BLOCK_FAILED_ROW.format(name=name, reason=_reason(exc))
    else:
        known = next((p for p in win._safety.people()
                      if p.platform is Platform.TWITCH and p.user_id == user_id), None)
        if known is not None:
            win._safety.ignore(replace(known, blocked_for=win._twitch.tokens.user_id))
        text = twitch_permissions.BLOCK_GRANTED_ROW.format(name=name)
    finally:
        _end_change(win, Platform.TWITCH, user_id)
    tab.add_message(Message.system(Platform.TWITCH, tab.twitch_channel, text))


async def _block(win, person: IgnoredPerson, account_id: str) -> None:
    """Spawned after `_begin_change`."""
    try:
        await win._twitch.helix.block_user(person.user_id)
    except (HelixError, httpx.HTTPError) as exc:  # stays ignored in ChatterSyn only
        _row(win, f"Couldn't block {person.name} on Twitch: {_reason(exc)}.")
        return
    else:
        if win._safety.is_ignored(person.platform, person.user_id):
            win._safety.ignore(replace(person, blocked_for=account_id))
    finally:
        _end_change(win, person.platform, person.user_id)


def unignore(win, platform: Platform, user_id: str) -> None:
    """The card's Unignore (and the Safety page's Remove): their new messages show;
    the ones hidden meanwhile don't come back. A person blocked for the signed-in
    account is unblocked there; one ChatterSyn can't unblock now gets a row."""
    _note_user_change(win, platform, user_id)
    person = win._safety.unignore(platform, user_id)
    if person is None or not person.blocked_for:
        return
    if can_block(win) and win._twitch.tokens.user_id == person.blocked_for:
        _begin_change(win, person.platform, person.user_id)
        spawn(_unblock(win, person))
    else:
        _still_blocked(win, person)


async def _unblock(win, person: IgnoredPerson) -> None:
    """Spawned after `_begin_change`."""
    try:
        await win._twitch.helix.unblock_user(person.user_id)
    except (HelixError, httpx.HTTPError):
        _still_blocked(win, person)
    finally:
        _end_change(win, person.platform, person.user_id)


def on_card_ignore(win, target: UsercardTarget, ignored: bool) -> None:
    """UsercardPopup.ignore_toggled."""
    if ignored:
        ignore(win, target)
    else:
        unignore(win, target.platform, target.user_id)


# -- Twitch's block list ------------------------------------------------------------


def _note_user_change(win, platform: Platform, user_id: str) -> None:
    """A user ignore or unignore: block-list reads still running leave this person
    alone, so their older answer can't undo it (Review Focus 3)."""
    for touched in getattr(win, "_block_reads", []):
        touched.add((platform, user_id))


def _begin_change(win, platform: Platform, user_id: str) -> None:
    """A block or unblock is about to go to Twitch: a block-list read that answers
    before it is done may hold the list from before it, so reads leave this person
    alone until `_end_change` (Review Focus 3). Called when the request is spawned,
    not when it starts running."""
    pending = getattr(win, "_block_changes", None)
    if pending is None:
        pending = win._block_changes = {}
    key = (platform, user_id)
    pending[key] = pending.get(key, 0) + 1


def _end_change(win, platform: Platform, user_id: str) -> None:
    """The block or unblock is done: reads still running leave the person alone too."""
    _note_user_change(win, platform, user_id)
    pending = getattr(win, "_block_changes", {})
    key = (platform, user_id)
    if pending.get(key, 0) > 1:
        pending[key] -= 1
    else:
        pending.pop(key, None)


def _left_alone(win, touched: set, user_id: str) -> bool:
    key = (Platform.TWITCH, user_id)
    return key in touched or key in getattr(win, "_block_changes", {})


async def sync_block_list(win) -> None:
    """Mirror the signed-in Twitch account's block list: everyone on it is ignored as
    blocked for that account; people blocked for it who left the list are unignored;
    every other entry stays. A read that fails changes nothing."""
    twitch = win._twitch
    tokens = getattr(twitch, "tokens", None) if twitch is not None else None
    if (tokens is None or not tokens.user_id or getattr(twitch, "helix", None) is None
            or BLOCKS_READ_SCOPE not in (tokens.scopes or [])):
        return
    account = tokens.user_id
    touched: set[tuple[Platform, str]] = set()
    reads = getattr(win, "_block_reads", None)
    if reads is None:
        reads = win._block_reads = []
    reads.append(touched)
    try:
        rows = await twitch.helix.blocked_users(account)
    except (HelixError, httpx.HTTPError) as exc:
        log.info("Reading the Twitch block list failed: %s", exc)
        return
    finally:
        reads.remove(touched)
    safety = win._safety
    on_list = {row["user_id"]: row for row in rows}
    current = {p.user_id: p for p in safety.people() if p.platform is Platform.TWITCH}
    for user_id, row in on_list.items():
        if _left_alone(win, touched, user_id):
            continue
        known = current.get(user_id)
        if known is not None and known.blocked_for == account:
            continue
        person = IgnoredPerson(Platform.TWITCH, user_id,
                               row.get("display_name") or row.get("user_login") or user_id,
                               blocked_for=account)
        safety.ignore(person)
        apply_ignore(win, person)
    for person in current.values():
        if (person.blocked_for == account and person.user_id not in on_list
                and not _left_alone(win, touched, person.user_id)):
            safety.unignore(Platform.TWITCH, person.user_id)

