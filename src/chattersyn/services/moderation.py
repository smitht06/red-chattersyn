"""Moderation bookkeeping (who may moderate where, timed-out users, YouTube ban ids)
and chat safety (the ignore list and hidden words). Pure: no Qt, no I/O."""

from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass, field

from ..config import Settings
from ..models import Message, Platform

# Badge sets that carry moderator powers anywhere (own USERSTATE badges).
# staff/admin/global_mod hold platform-wide powers; twitchbot is a bot badge, not a mod right.
MOD_BADGE_SETS = {"moderator", "lead_moderator", "staff", "admin", "global_mod"}

# Fold repeated ClearChat rows for the same user within this window.
STACK_WINDOW = 5.0  # seconds
STACK_MAX_MESSAGES = 20  # messages since the previous row


@dataclass
class _DisabledUser:
    login: str
    until: float | None = None  # monotonic deadline; None = permanent
    stacked: list[float] = field(default_factory=list)  # ClearChat times in window


class ModerationState:
    """Per-channel mod rights (Twitch USERSTATE and badges, or owning the YouTube
    stream), timed-out and banned users whose rows turn gray, repeated timeouts
    folded into "(N times)", and YouTube ban ids for Unban."""

    def __init__(self) -> None:
        self._display_name: str | None = None
        self._twitch_mod: set[str] = set()  # channels with USERSTATE mod=1
        self._twitch_badge_mod: set[str] = set()  # channels with own mod badges
        self._youtube_owner: dict[str, bool] = {}  # live_chat_id -> is mine
        self._disabled: dict[str, dict[str, _DisabledUser]] = {}  # channel -> login
        self._youtube_bans: dict[tuple[str, str], str] = {}  # (live_chat_id, channel_id) -> ban id

    # -- identity ---------------------------------------------------------------

    def set_self_identity(self, display_name: str | None) -> None:
        """The connected account's display name (GLOBALUSERSTATE)."""
        self._display_name = display_name

    # -- Twitch ------------------------------------------------------------------

    def set_twitch_mod(self, channel: str, mod: bool) -> None:
        """USERSTATE mod flag for one joined channel."""
        channel = channel.lstrip("#").lower()
        if mod:
            self._twitch_mod.add(channel)
        else:
            self._twitch_mod.discard(channel)

    def note_twitch_self_badges(self, channel: str, badges: list) -> None:
        """Own USERSTATE/PRIVMSG badges — moderator-class sets grant rights."""
        channel = channel.lstrip("#").lower()
        if any(getattr(b, "set_id", "") in MOD_BADGE_SETS for b in badges):
            self._twitch_badge_mod.add(channel)
        else:
            self._twitch_badge_mod.discard(channel)

    def has_twitch_rights(self, channel: str) -> bool:
        """Mod rights in a Twitch channel (broadcaster or moderator)."""
        channel = channel.lstrip("#").lower()
        if self._display_name and self._display_name.lower() == channel:
            return True
        return channel in self._twitch_mod or channel in self._twitch_badge_mod

    def note_clearchat(self, channel: str, login: str, duration: int | None) -> int:
        """Register a timeout or ban; returns the stacked count (1 = first). Repeats for
        the same user within STACK_WINDOW seconds fold onto the previous row."""
        channel = channel.lstrip("#").lower()
        login = login.lower()
        users = self._disabled.setdefault(channel, {})
        entry = users.get(login)
        now = time.monotonic()
        # None = permanent; 0 = expired already (unban ClearChats never
        # register here — MainWindow routes those through clear_disabled).
        deadline = now + duration if duration is not None else None
        if entry is None:
            entry = _DisabledUser(login=login, until=deadline, stacked=[now])
            users[login] = entry
        else:
            entry.until = deadline
            entry.stacked.append(now)
        return len(entry.stacked)

    def last_clearchat(self, channel: str, login: str) -> float | None:
        """Monotonic time of the most recent ClearChat for (channel, login),
        or None when no stack is active."""
        channel = channel.lstrip("#").lower()
        entry = (self._disabled.get(channel) or {}).get(login.lower())
        if entry is None or not entry.stacked:
            return None
        return entry.stacked[-1]

    def clear_stack(self, channel: str, login: str) -> int:
        """Forget the stack (a new first row is being rendered). Returns 0."""
        channel = channel.lstrip("#").lower()
        entry = (self._disabled.get(channel) or {}).get(login.lower())
        if entry is not None:
            entry.stacked.clear()
        return 0

    def clear_disabled(self, channel: str, login: str) -> None:
        """Forget a timeout/ban entry (untimeout / ban-duration=0 ClearChat)."""
        channel = channel.lstrip("#").lower()
        users = self._disabled.get(channel)
        if users is not None:
            users.pop(login.lower(), None)

    def clear_stacks_for_channel(self, channel: str) -> None:
        """A full CLEARCHAT ends every "(N times)" stack in the channel, so a later timeout
        starts a fresh row below the clear marker. Active timeouts and bans stay."""
        channel = channel.lstrip("#").lower()
        for entry in (self._disabled.get(channel) or {}).values():
            entry.stacked.clear()

    def disabled_until(self, channel: str, login: str) -> float | None:
        """The stored expiry deadline (monotonic) for a disabled user, or
        None. A pure accessor: expiry pruning happens in disabled_logins."""
        channel = channel.lstrip("#").lower()
        entry = (self._disabled.get(channel) or {}).get(login.lower())
        return entry.until if entry is not None else None

    def disabled_logins(self, channel: str) -> set[str]:
        """Users currently timed out/banned in `channel` (rows to gray)."""
        channel = channel.lstrip("#").lower()
        now = time.monotonic()
        users = self._disabled.get(channel, {})
        expired = [login for login, e in users.items()
                   if e.until is not None and e.until < now]
        for login in expired:
            users.pop(login, None)
        return set(users)

    def is_disabled(self, channel: str, login: str) -> bool:
        return login.lower() in self.disabled_logins(channel)

    # -- YouTube ------------------------------------------------------------------

    def set_youtube_owner(self, live_chat_id: str, mine: bool) -> None:
        self._youtube_owner[live_chat_id] = mine

    def clear_youtube_ownership(self) -> None:
        """Drop every ownership entry (the connected account changed)."""
        self._youtube_owner.clear()

    def forget_youtube_chat(self, live_chat_id: str) -> None:
        """A stream's chat ended: drop its owner entry and ban-id memory."""
        self._youtube_owner.pop(live_chat_id, None)
        for key in [key for key in self._youtube_bans if key[0] == live_chat_id]:
            self._youtube_bans.pop(key, None)

    def youtube_owner_known(self, live_chat_id: str) -> bool:
        return live_chat_id in self._youtube_owner

    def has_youtube_rights(self, live_chat_id: str) -> bool:
        return self._youtube_owner.get(live_chat_id, False)

    def remember_youtube_ban(self, live_chat_id: str, channel_id: str, ban_id: str) -> None:
        self._youtube_bans[(live_chat_id, channel_id)] = ban_id

    def youtube_ban_id(self, live_chat_id: str, channel_id: str) -> str | None:
        return self._youtube_bans.get((live_chat_id, channel_id))

    def clear_youtube_ban(self, live_chat_id: str, channel_id: str) -> None:
        self._youtube_bans.pop((live_chat_id, channel_id), None)


IGNORED_KEY = "safety.ignored"
HIDDEN_WORDS_KEY = "safety.hidden_words"


@dataclass(frozen=True)
class IgnoredPerson:
    platform: Platform
    user_id: str
    name: str
    # The Twitch user id of the account this person is blocked for on Twitch;
    # "" when the ignore stays in ChatterSyn.
    blocked_for: str = ""


def actor_id(msg: Message) -> str:
    """Who a row is from: an event row's actor id (a gift row's author is its
    recipient, a raid row has none), else the author's id, else ""."""
    actor = msg.extra.get("actor_id")
    if actor:
        return str(actor)
    return msg.author.user_id if msg.author is not None else ""


def report_url(platform: Platform, login: str, user_id: str) -> str:
    """Where to report someone: their channel page, which has the platform's Report."""
    if platform is Platform.YOUTUBE:
        return f"https://www.youtube.com/channel/{user_id}"
    return f"https://www.twitch.tv/{login}"


def _person(entry: dict) -> IgnoredPerson | None:
    try:
        return IgnoredPerson(Platform(entry["platform"]), str(entry["user_id"]),
                             str(entry.get("name", "")), str(entry.get("blocked_for", "")))
    except (KeyError, TypeError, ValueError):
        return None  # a hand-edited or damaged entry


class ChatSafety:
    """The ignore list and hidden words, kept in settings.json. People are ignored by
    account id, so a renamed account stays ignored; rows without an actor id (system
    rows, an own row before its id arrives) are never hidden."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    # -- the ignore list -------------------------------------------------------------

    def people(self) -> list[IgnoredPerson]:
        entries = self._settings.get(IGNORED_KEY) or []
        people = [_person(e) for e in entries if isinstance(e, dict)]
        return [p for p in people if p is not None]

    def is_ignored(self, platform: Platform, user_id: str) -> bool:
        if not user_id:
            return False
        return any(p.platform is platform and p.user_id == user_id for p in self.people())

    def ignore(self, person: IgnoredPerson) -> None:
        """Add `person`, replacing an entry with the same platform and id."""
        people = [p for p in self.people()
                  if not (p.platform is person.platform and p.user_id == person.user_id)]
        self._save_people([*people, person])

    def unignore(self, platform: Platform, user_id: str) -> IgnoredPerson | None:
        """Remove and return the entry, or None when there was none."""
        people = self.people()
        found = next((p for p in people if p.platform is platform and p.user_id == user_id),
                     None)
        if found is not None:
            self._save_people([p for p in people if p is not found])
        return found

    def _save_people(self, people: list[IgnoredPerson]) -> None:
        self._settings.set_batch({IGNORED_KEY: [
            {**asdict(p), "platform": p.platform.value} for p in people]})

    # -- hidden words ----------------------------------------------------------------

    def hidden_words(self) -> list[str]:
        return [str(w) for w in self._settings.get(HIDDEN_WORDS_KEY) or [] if str(w).strip()]

    def set_hidden_words(self, words: list[str]) -> None:
        self._settings.set_batch({HIDDEN_WORDS_KEY: [w.strip() for w in words if w.strip()]})

    # -- matching --------------------------------------------------------------------

    def hides(self, msg: Message, *, own: bool = False) -> bool:
        """True when the row's actor is ignored, or its text holds a hidden word as a
        whole word in any case. Never for the user's own messages."""
        if own:
            return False
        if self.is_ignored(msg.platform, actor_id(msg)):
            return True
        text = msg.plain or ""
        return any(re.search(rf"(?<!\w){re.escape(word)}(?!\w)", text, re.IGNORECASE)
                   for word in self.hidden_words())
