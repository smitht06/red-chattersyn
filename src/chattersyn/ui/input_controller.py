"""InputController: what the chat input does: send to one or both chats (with the
"Send to Twitch only" offer and the send chips), commands, replies, completion, the
emote picker and the /mods and /vips list."""

from __future__ import annotations

import asyncio
import datetime as dt
import functools
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication

from ..core.async_tools import spawn
from ..models import Author, Message, Platform
from ..services.autocomplete import build_candidates
from ..services.commands import CommandContext, ModAction
from ..services.emojis import emoji_dataset
from ..services.send import SendResult, SendTargets
from ..services.twitch.auth import MODERATION_SCOPE
from ..services.twitch.mod_commands import COMMAND_SCOPES, HelixCommand, run_helix_command
from .emote_picker import EmotePickerPopup
from .popups import UserListPopup
from .tab import Tab

if TYPE_CHECKING:
    from .main_window import MainWindow

_PLATFORM_LABEL = {Platform.TWITCH: "Twitch", Platform.YOUTUBE: "YouTube"}


def _chip_name(platform: Platform) -> str:
    return "twitch" if platform is Platform.TWITCH else "youtube"


class InputController(QObject):
    """The chat input's actions for every tab. Owns the waiting "Send to … only"
    offers, the emote picker and the user-list popup. A child of the window."""

    def __init__(self, win: MainWindow):
        super().__init__(win)
        self._win = win
        self.offers: dict[str, tuple[str, Platform]] = {}  # tab_key -> (request key, platform)
        self._emote_picker: EmotePickerPopup | None = None
        self.user_list_popup: UserListPopup | None = None

    def queue_send(self, tab: Tab, text: str) -> None:
        """Enter in a tab's input: a reply, a command, or a message to send."""
        win = self._win
        if win.send is None:
            return
        reply = tab.consume_reply_prefix(text)  # banner up + "@Name " intact
        if reply is not None:
            rest, parent_id, parent_login = reply
            self.send_text(tab, rest, reply_parent_id=parent_id,
                           reply_parent_login=parent_login)
            return
        if text[:1] in ("/", "."):
            self.run_command(tab, text)
            return
        self.send_text(tab, text)

    def send_text(self, tab: Tab, text: str, *, reply_parent_id: str | None = None,
                  reply_parent_login: str | None = None,
                  force_twitch_only: bool = False) -> None:
        """Send to the chats whose send switch is on; the rows show at once."""
        win = self._win
        if win.send is None:
            return
        tab.hide_offer()
        pending_offer = self.offers.pop(tab.tab_key, None)
        if pending_offer is not None:
            win.send.discard_request(pending_offer[0])  # banner hidden: offer void
        tab.input.clear_send_chips()

        youtube_enabled = tab.header.youtube_enabled() and not force_twitch_only
        # Moderation commands go to Twitch even while its send switch is off.
        twitch_enabled = tab.header.twitch_enabled() or force_twitch_only
        if youtube_enabled and not tab.youtube_live_chat_id:
            tab.add_message(Message.system(
                Platform.YOUTUBE, "",
                "no live chat connected yet — message not sent to YouTube",
                extra={"watch_key": tab.tab_key}))
            youtube_enabled = False  # never silently drop: the row above says why

        if not twitch_enabled and not youtube_enabled:
            if (tab.youtube_target and win.router.shared_pool_resume_at is not None
                    and tab.header.youtube_send_blocked()):
                # YouTube is what the user wants, but its send toggle waits
                # for the shared quota: say when it comes back.
                tab.add_message(Message.system(
                    Platform.YOUTUBE, tab.youtube_live_chat_id,
                    win.router.quota_block_reason(),
                    extra={"watch_key": tab.tab_key}))
                return
            tab.add_message(Message.system(
                Platform.SYSTEM, tab.twitch_channel,
                "nothing to send to — enable a send toggle"))
            return

        targets = SendTargets(
            twitch_channel=tab.twitch_channel,
            youtube_live_chat_id=tab.youtube_live_chat_id,
            twitch_enabled=twitch_enabled,
            youtube_enabled=youtube_enabled,
        )
        optimistic = win.send.send(
            tab.tab_key, text, targets,
            reply_parent_id=reply_parent_id,
            reply_parent_login=reply_parent_login)
        for msg in optimistic.values():
            tab.add_message(msg)
            # Twitch never echoes own messages, so log them here; a YouTube send
            # reaches the log through its echo.
            if win.logger is not None and msg.platform is Platform.TWITCH:
                win.logger.log_row(msg)

    def on_send_result(self, result: SendResult) -> None:
        """A send's progress: the input's chips, the offer banner, failure rows."""
        win = self._win
        tab = win.notebook.tab_by_key(result.tab_key)
        if tab is None:
            return
        label = _PLATFORM_LABEL.get(result.platform, "?")
        if result.state == "validation_failed":
            tab.input.show_send_chip(_chip_name(result.platform), "blocked", "error")
            if result.offer is not None:
                self.offers[result.tab_key] = (result.key, result.offer)
                tab.show_offer(
                    f"[{label}] rejected: {result.error}", result.offer_label)
            else:
                tab.add_message(Message.system(
                    result.platform, tab.system_channel(result.platform),
                    f"{label} rejected: {result.error}",
                    extra={"watch_key": tab.tab_key}))
        elif result.state == "queued":
            tab.input.show_send_chip(_chip_name(result.platform), "⏳ queued…", "pending")
        elif result.state == "sending":
            tab.input.show_send_chip(_chip_name(result.platform), "⏳ sending…", "pending")
        elif result.state == "retrying":
            tab.input.show_send_chip(
                _chip_name(result.platform),
                f"⏳ retrying in {result.retry_after:.0f} s", "pending",
                cancel=functools.partial(win.send.cancel, result.key, result.platform))
        elif result.state == "sent":
            suffix = " (truncated)" if result.truncated else ""
            tab.input.show_send_chip(_chip_name(result.platform), f"✓{suffix}", "ok")
        elif result.state == "failed":
            tab.input.show_send_chip(_chip_name(result.platform), "failed", "error")
            if result.message_id:
                tab.view.message_model.mark_deleted(result.message_id)
            tab.add_message(Message.system(
                result.platform, tab.system_channel(result.platform),
                f"{label} send failed: {result.error}",
                extra={"watch_key": tab.tab_key}))
        elif result.state == "cancelled":
            tab.input.hide_send_chip(_chip_name(result.platform))
            if result.message_id:
                tab.view.message_model.mark_deleted(result.message_id)

    def accept_offer(self, tab: Tab) -> None:
        """The offer banner's "Send to … only": send the held message there."""
        win = self._win
        pending = self.offers.pop(tab.tab_key, None)
        if pending is None or win.send is None:
            return
        request_key, platform = pending
        tab.hide_offer()
        msg = win.send.send_offer(request_key, platform)
        if msg is not None:
            tab.add_message(msg)

    def on_reply_requested(self, tab: Tab, msg: Message) -> None:
        """Context-menu Reply: Twitch sets the reply banner; YouTube has no
        reply protocol, so a plain '@Name ' mention goes into the input."""
        if msg.author is None or msg.is_system:
            return
        name = msg.author.name or msg.author.login
        if msg.platform is not Platform.TWITCH:
            tab.input.insert_mention(name)
            return
        tab.show_reply(msg.id, (msg.author.login or name).lower(), name)

    def run_command(self, tab: Tab, text: str) -> None:
        """Dispatch '/'- and '.'-prefixed input; unhandled (e.g. /me) sends."""
        win = self._win
        if win.commands is None:
            self.send_text(tab, text)
            return
        outcome = win.commands.dispatch(text, self.command_context(tab))
        if not outcome.handled:
            self.send_text(tab, text)  # /me and .me pass through to Twitch
            return
        if outcome.system:
            tab.add_message(Message.system(
                outcome.system_platform,
                tab.system_channel(outcome.system_platform),
                outcome.system))
        if outcome.send_text:
            self.send_text(
                tab, outcome.send_text,
                reply_parent_id=outcome.reply_parent_id or None,
                reply_parent_login=outcome.reply_parent_login or None,
                force_twitch_only=outcome.twitch_only)
        if outcome.twitch_mod is not None:
            spawn(self.twitch_mod(tab, outcome.twitch_mod))
        if outcome.twitch_helix is not None:
            spawn(self.twitch_helix_command(tab, outcome.twitch_helix))
        if outcome.twitch_unpin:
            spawn(win.pins.unpin_current(tab))

    def command_context(self, tab: Tab) -> CommandContext:
        """What a command may read and do in `tab`."""
        win = self._win
        author = win.twitch.self_author() if win.twitch is not None else None
        return CommandContext(
            twitch_channel=tab.twitch_channel,
            youtube_live_chat_id=tab.youtube_live_chat_id,
            my_login=author.login if author else "",
            my_name=author.name if author else "",
            find_last_from=functools.partial(self.find_last_from, tab),
            clear_view=tab.view.message_model.clear,
            copy_text=lambda text: QApplication.clipboard().setText(text),
            open_url=lambda url: QDesktopServices.openUrl(QUrl(url)),
            open_mentions=win.popups.open_mentions,
            list_chatters=lambda: self.chatters_for(tab),
            open_usercard=lambda login: self.open_usercard_by_login(tab, login),
        )

    async def twitch_mod(self, tab: Tab, action: ModAction) -> None:
        """Ban/timeout/unban through Helix (Twitch removed the IRC forms in
        2023). A ban or timeout comes back as the server's CLEARCHAT, so only
        failures and unbans (which have no IRC echo) add a row."""
        win = self._win
        twitch = win.twitch
        helix = twitch.helix if twitch is not None else None
        tokens = twitch.tokens if twitch is not None else None
        if helix is None or tokens is None:
            tab.twitch_note("Connect a Twitch account to moderate.")
            return
        verb = "unban" if action.kind == "unban" else ("timeout" if action.duration else "ban")
        if MODERATION_SCOPE not in tokens.scopes:
            win.accounts.grant_note(tab, verb, MODERATION_SCOPE)
            return
        try:
            channel = await helix.user_by_login(tab.twitch_channel)
            if action.by_id:
                user_id = action.user
            else:
                user = await helix.user_by_login(action.user)
                user_id = user["id"] if user else ""
            if not channel or not user_id:
                tab.twitch_note(f"No Twitch user named {action.user} — {verb} not sent.")
                return
            if action.kind == "unban":
                await helix.unban_user(channel["id"], tokens.user_id, user_id)
            else:
                await helix.ban_user(channel["id"], tokens.user_id, user_id,
                                     duration=action.duration, reason=action.reason)
        except Exception as exc:
            tab.twitch_note(f"Twitch {verb} failed: {exc}")
            return
        if action.kind == "unban":
            tab.twitch_note(f"You removed the ban/timeout on {action.user}.")

    async def twitch_helix_command(self, tab: Tab, cmd: HelixCommand) -> None:
        """Run one moderation/broadcaster command through Helix and show the
        confirmation, the name list, or why it failed."""
        win = self._win
        twitch = win.twitch
        helix = twitch.helix if twitch is not None else None
        tokens = twitch.tokens if twitch is not None else None
        if helix is None or tokens is None:
            tab.twitch_note("Connect a Twitch account to moderate.")
            return
        scope = COMMAND_SCOPES.get(cmd.name)
        if scope is not None and scope not in tokens.scopes:
            win.accounts.grant_note(tab, cmd.name, scope)
            return
        try:
            channel = await helix.user_by_login(tab.twitch_channel)
            if not channel or not channel.get("id"):
                tab.twitch_note(f"No Twitch channel named {tab.twitch_channel}.")
                return
            result = await run_helix_command(
                helix, cmd, channel=tab.twitch_channel, broadcaster_id=channel["id"],
                moderator_id=tokens.user_id, now=dt.datetime.now(dt.UTC))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            reason = (str(exc).splitlines() or [""])[0].strip() or type(exc).__name__
            tab.twitch_note(f"Twitch /{cmd.name} failed: {reason}")
            return
        if result.names is not None:
            self.show_user_list(tab, cmd.name, result.names)
        elif result.row:
            tab.twitch_note(result.row)

    def show_user_list(self, tab: Tab, name: str, names: list[str]) -> None:
        """/mods and /vips result: the filterable list popup at the cursor."""
        if name == "mods":
            title, empty = f"Moderators ({len(names)})", "No moderators."
        else:
            title, empty = f"VIPs ({len(names)})", "No VIPs."
        if self.user_list_popup is not None:
            self.user_list_popup.close()
        popup = UserListPopup(title, names, empty, parent=self._win)
        popup.user_clicked.connect(lambda login: self.open_usercard_by_login(tab, login))
        popup.closed.connect(self._on_user_list_closed)
        self.user_list_popup = popup
        popup.show_at_cursor()

    def _on_user_list_closed(self) -> None:
        self.user_list_popup = None

    def completion_source_for(self, tab: Tab):
        """Per-tab (text, cursor) -> CompletionResult, built from the chatter
        index (Twitch snapshot + YouTube chatters), the emote registry and the
        command tables. `:` degrades to emoji-only without a Twitch channel."""
        win = self._win

        def source(text: str, cursor: int):
            users = self.chatters_for(tab)
            emotes = (win.twitch.registry.all_emotes()
                      if win.twitch is not None and tab.twitch_channel else [])
            commands = []
            if win.commands is not None:
                commands = win.commands.builtin_names()
                commands += [f"/{cmd.name}" for cmd in win.commands.user_commands]
            return build_candidates(
                text, cursor, users=users, emotes=emotes, commands=commands,
                emojis=emoji_dataset(), reply_prefix=tab.reply_prefix())

        return source

    def chatters_for(self, tab: Tab) -> list[str]:
        """Current chatter names for the pair (Twitch + YouTube, deduped)."""
        win = self._win
        users: list[str] = []
        if win.chat_index is not None:
            users = win.chat_index.users(tab.twitch_channel)
            if tab.youtube_live_chat_id:
                seen = {name.lower() for name in users}
                for name in win.chat_index.users(tab.youtube_live_chat_id):
                    if name.lower() not in seen:
                        seen.add(name.lower())
                        users.append(name)
        return users

    def find_last_from(self, tab: Tab, login: str) -> Message | None:
        """The newest row in `tab` by `login`."""
        for msg in reversed(tab.view.message_model.all_messages()):
            if msg.author is not None and msg.author.login.lower() == login:
                return msg
        return None

    def open_usercard_by_login(self, tab: Tab, login: str, *,
                               platform: Platform | None = None, name: str = "",
                               user_id: str = "") -> None:
        """/usercard: open the card for a name, from their last message or a made-up
        author. `platform` YOUTUBE (an Activity feed entry) opens the YouTube card,
        with `name` and `user_id` for the made-up author."""
        win = self._win
        msg = self.find_last_from(tab, login)
        if msg is not None and platform is not None and msg.platform is not platform:
            msg = None
        if msg is None:
            if platform is Platform.YOUTUBE:
                msg = Message.text(Platform.YOUTUBE, tab.youtube_live_chat_id,
                                   Author(name=name or login, login=login, user_id=user_id),
                                   "")
            elif tab.youtube_live_chat_id and not tab.twitch_channel and platform is None:
                # YouTube-only tab: the card must take the YouTube branch
                # (Ban/Unban/Timeout/Delete) instead of a Twitch layout.
                msg = Message.text(Platform.YOUTUBE, tab.youtube_live_chat_id,
                                   Author(name=login, login=login), "")
            else:
                msg = Message.text(Platform.TWITCH, tab.twitch_channel,
                                   Author(name=login, login=login), "")
            msg.extra["synthetic"] = True  # no real row: no {msg.*} actions
        win.usercards.show_usercard(msg, login, from_row=False)

    def open_emote_picker_for_current(self) -> None:
        """The emote picker for the current tab (hotkey)."""
        win = self._win
        widget = win.notebook.currentWidget()
        if isinstance(widget, Tab):
            self.open_emote_picker(widget)

    def open_emote_picker(self, tab: Tab) -> None:
        """The emote picker above `tab`'s input."""
        win = self._win
        if win.twitch is None:
            return
        if self._emote_picker is not None:
            self._emote_picker.close()
        picker = EmotePickerPopup(
            win.settings, win.twitch.registry,
            default_tab="Subs" if tab.twitch_channel else "Emojis", parent=win)
        picker.insert_requested.connect(functools.partial(self._on_picker_insert, tab))
        picker.closed.connect(self._on_emote_picker_closed)
        self._emote_picker = picker
        picker.show_above(tab.input)

    def _on_picker_insert(self, tab: Tab, text: str) -> None:
        tab.input.insert_text(text)

    def _on_emote_picker_closed(self) -> None:
        self._emote_picker = None
