"""UsercardController: the user card opened from a name in chat, filled with
account details as each lookup answers (Twitch Helix or YouTube channels.list)."""

from __future__ import annotations

import asyncio
import functools
import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject

from ..core.async_tools import spawn
from ..models import Message, Platform
from ..services.commands import expand_placeholders
from ..services.twitch.auth import FOLLOWERS_SCOPE
from .usercard import UsercardPopup, UsercardTarget, recent_messages_for

if TYPE_CHECKING:
    from .main_window import MainWindow
    from .tab import Tab

log = logging.getLogger(__name__)


class UsercardController(QObject):
    """Opens one user card at a time and keeps it filled. A child of the window."""

    def __init__(self, win: MainWindow):
        super().__init__(win)
        self._win = win
        self.popup: UsercardPopup | None = None

    def show_usercard(self, msg: Message, login: str, *, from_row: bool = True) -> None:
        """Username click: card at the cursor, Helix/YouTube data pushed in async.
        from_row=False: opened by name (/usercard, mods/VIPs list), so no
        "Delete message" button even when the scrollback has a row."""
        win = self._win
        if msg.author is None:
            return
        tabs = win.notebook.tabs_for_message(msg)
        if not tabs:
            return
        tab = tabs[0]
        author = msg.author
        me = win.twitch.self_author() if win.twitch is not None else None
        if msg.platform is Platform.YOUTUBE:
            # On YouTube, self is the signed-in channel's id: mod buttons never
            # target yourself.
            my_id = win.youtube.self_channel_id() if win.youtube is not None else ""
            is_self = bool(my_id and author.user_id
                           and my_id.lower() == author.user_id.lower())
        else:
            is_self = bool(me and (me.login or "").lower() == (author.login or login).lower())
        target = UsercardTarget(
            platform=msg.platform,
            login=(author.login or login).lower() or login,
            display_name=author.name or login,
            user_id=author.user_id,
            avatar_url=author.avatar_url,
            color=author.color,
            is_self=is_self,
            channel_id=msg.channel_id,
        )
        recent = [(tab, m) for m in
                  recent_messages_for(tab.view.message_model.all_messages(), target.login)]
        if self.popup is not None:
            self.popup.close()
        if msg.platform is Platform.TWITCH:
            self_is_mod = bool(tab.twitch_channel) and win.moderation.state.has_twitch_rights(
                tab.twitch_channel)
        else:
            self_is_mod = bool(tab.youtube_live_chat_id) and win.moderation.state.has_youtube_rights(
                tab.youtube_live_chat_id)
        popup = UsercardPopup(
            win.settings, target, recent, parent=win,
            self_is_mod=self_is_mod,
            custom_actions=self.usercard_custom_actions(tab, msg, target),
            delete_message_id=(msg.id if from_row and msg.platform is Platform.TWITCH
                               and self_is_mod and self.is_own_message(msg, target)
                               else ""),
            ignored=win.moderation.safety.is_ignored(target.platform, target.user_id),
        )
        popup.action_requested.connect(
            functools.partial(self.on_usercard_action, tab, target))
        popup.ignore_toggled.connect(
            functools.partial(win.moderation.on_card_ignore, target))
        popup.closed.connect(self.on_usercard_closed)
        self.popup = popup
        popup.show_at_cursor()
        spawn(
            self.enrich_usercard(popup, target, tab.twitch_channel, self_is_mod))

    @staticmethod
    def is_own_message(msg: Message, target: UsercardTarget) -> bool:
        """True when the card was opened from a real message by the target
        (not an @mention click, a system row or a synthetic /usercard one)."""
        return (msg.author is not None and not msg.is_system
                and not msg.extra.get("synthetic")
                and (msg.author.login or "").lower() == target.login)

    def usercard_custom_actions(self, tab: Tab, msg: Message,
                                 target: UsercardTarget) -> list[dict]:
        """Settings → Moderation templates filled in for this card. Templates that use
        {msg.*} are left out when the card wasn't opened from the target's own message:
        they'd act on the wrong message or an empty id."""
        win = self._win
        own_message = self.is_own_message(msg, target)
        variables = {
            "user.name": target.display_name,
            "user.login": target.login,
            "msg.id": msg.id if own_message else "",
            "msg.text": msg.plain if own_message else "",
            "channel.name": tab.twitch_channel,
        }
        actions: list[dict] = []
        for entry in win.settings.get("moderation_actions", []) or []:
            if not isinstance(entry, dict) or not entry.get("name"):
                continue
            template = str(entry.get("template") or "")
            if "{msg." in template and not own_message:
                continue
            try:
                text = expand_placeholders(template, [], variables)
            except Exception:
                continue
            if text.strip():
                actions.append({"name": str(entry["name"]), "template": text})
        return actions

    def on_usercard_action(self, tab: Tab, target: UsercardTarget, text: str) -> None:
        """A card button: Twitch runs it as a chat command, YouTube through the API."""
        win = self._win
        if target.platform is Platform.TWITCH:
            win.input.run_command(tab, text)
            return
        cmd = text.split()[0] if text.split() else ""
        if not target.user_id and cmd != "/delete":
            # Server-side actions need the channel id (liveChatBans can't
            # look users up by name); /delete is a local hide that only
            # needs the login.
            win.moderation.yt_note(tab, f"no channel id recorded for {target.display_name} — action skipped")
            return
        if cmd == "/ban":
            spawn(win.moderation.yt_ban(tab, target.user_id))
        elif cmd == "/unban":
            spawn(win.moderation.yt_unban(tab, target.user_id, target.display_name))
        elif cmd == "/timeout":
            spawn(win.moderation.yt_ban(tab, target.user_id, duration=300))
        elif cmd == "/delete":
            # The chat the card's row came from: rows outlive an ended chat that
            # clears the tab's chat id, and the local hide must keep working.
            win.moderation.yt_hide_user(tab, target.channel_id or tab.youtube_live_chat_id,
                                        target.login, target.display_name)

    def on_usercard_live(self, msg: Message) -> None:
        """Recent-messages live append while the card is open."""
        win = self._win
        popup = self.popup
        if popup is None or msg.author is None:
            return
        if (msg.author.login or "").lower() != popup.target.login.lower():
            return
        for tab in win.notebook.tabs_for_message(msg):
            popup.append_recent((tab, msg))
            break

    def on_usercard_closed(self) -> None:
        """The card closed."""
        self.popup = None

    async def enrich_usercard(self, popup: UsercardPopup, target: UsercardTarget,
                               channel: str, self_is_mod: bool) -> None:
        """Helix/YouTube field expansion; the popup may have closed meanwhile.
        `channel` is the Twitch channel of the tab the card came from."""
        try:
            if target.platform is Platform.TWITCH:
                await self.enrich_twitch_usercard(popup, target, channel, self_is_mod)
            else:
                await self.enrich_youtube_usercard(popup, target)
        except Exception as exc:  # enrichment is best-effort
            log.debug("usercard enrichment failed: %s", exc)

    async def enrich_twitch_usercard(self, popup: UsercardPopup, target: UsercardTarget,
                                      channel: str, self_is_mod: bool) -> None:
        """Each detail is its own lookup and fills its own row as it answers,
        so one failing lookup never hides the others. The follow date is
        about `channel` and only its broadcaster and mods may ask for it."""
        win = self._win
        if win.twitch is None or win.twitch.helix is None:
            return  # anonymous read: Author fields only
        helix = win.twitch.helix
        user_id = target.user_id
        try:
            user = await helix.user_by_login(target.login)
        except Exception as exc:  # keep going with the id from the chat row
            log.debug("usercard user lookup failed: %s", exc)
        else:
            if user is None:
                return  # no such Twitch user (renamed or deleted)
            if self.popup is not popup:
                return
            popup.set_details(created_at=user.get("created_at", ""),
                              avatar_url=user.get("profile_image_url") or None)
            user_id = user.get("id") or user_id
            popup.set_user_id(user_id)  # a card opened from an @mention can now Ignore
        if not user_id or self.popup is not popup:
            return
        await asyncio.gather(
            self.usercard_follower_total(popup, user_id),
            self.usercard_follow_date(popup, user_id, channel, self_is_mod),
        )

    async def usercard_follower_total(self, popup: UsercardPopup, user_id: str) -> None:
        """Fill in the Twitch follower count."""
        win = self._win
        try:
            followers = await win.twitch.helix.channel_followers(user_id)
        except Exception as exc:
            log.debug("usercard follower count failed: %s", exc)
            return
        if followers is not None and self.popup is popup:
            popup.set_details(followers=followers)

    async def usercard_follow_date(self, popup: UsercardPopup, user_id: str,
                                    channel: str, self_is_mod: bool) -> None:
        """Fill in since when the user follows `channel` (broadcaster and mods only)."""
        win = self._win
        tokens = win.twitch.tokens
        if not (self_is_mod and channel and tokens is not None
                and FOLLOWERS_SCOPE in tokens.scopes):
            return
        try:
            broadcaster = await win.twitch.helix.user_by_login(channel)
            if broadcaster is None or not broadcaster.get("id") or broadcaster["id"] == user_id:
                return  # unknown channel, or the broadcaster's own card
            followed_at = await win.twitch.helix.channel_follower_since(
                broadcaster["id"], user_id)
        except Exception as exc:
            log.debug("usercard follow lookup failed: %s", exc)
            return
        if followed_at and self.popup is popup:
            popup.set_details(followage=followed_at, followage_channel=channel)

    async def enrich_youtube_usercard(self, popup: UsercardPopup,
                                       target: UsercardTarget) -> None:
        """Fill in a YouTube channel's start date and subscriber count."""
        win = self._win
        if win.youtube is None or not target.user_id:
            return
        try:
            data = await win.youtube.api.channel_by_id(target.user_id)
        except Exception:  # no OAuth/API key: skip silently
            return
        if data is None or self.popup is not popup:
            return
        items = data.get("items", [])
        if not items:
            return
        item = items[0]
        subscribers = str(item.get("statistics", {}).get("subscriberCount") or "")
        popup.set_details(
            created_at=item.get("snippet", {}).get("publishedAt", ""),
            followers=int(subscribers) if subscribers.isdigit() else None,
        )
