"""Qt-free logic of the Twitch dashboard panel: the activity feed, who may use
which control, uptime text and the /setgame category rule."""

from __future__ import annotations

from bisect import insort
from collections import deque
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import Enum

from chattersyn.models.message import Message, Platform
from chattersyn.services.chat_safety import actor_id
from chattersyn.services.feed_text import feed_text as youtube_feed_text
from chattersyn.services.twitch import auth

FEED_CAP = 200
SEEN_CAP = 1000  # YouTube message ids remembered per source, for dedup
ANONYMOUS_LOGIN = "ananonymousgifter"
_TIERS = {"1000": "Tier 1", "2000": "Tier 2", "3000": "Tier 3"}


@dataclass(frozen=True)
class FeedEntry:
    ts: datetime
    login: str  # "" means anonymous
    name: str
    text: str
    platform: Platform = Platform.TWITCH
    user_id: str = ""  # YouTube: the author's channel id (opens their card)


def _order(entry: FeedEntry) -> float:
    """Sort key: the event's own time. Naive stamps (a missing tmi-sent-ts) are
    local time, so mixed naive/aware stamps still compare."""
    return entry.ts.timestamp()


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


@dataclass
class _Bomb:
    gift_id: str
    login: str
    remaining: int


@dataclass
class _Channel:
    entries: list[FeedEntry] = field(default_factory=list)  # oldest first, by own time
    bombs: list[_Bomb] = field(default_factory=list)
    seen: set[str] = field(default_factory=set)  # YouTube message ids
    seen_order: deque[str] = field(default_factory=deque)


class ActivityFeed:
    """Feed events per source: a Twitch channel (key = its login) or a YouTube
    channel (key = "yt:<channel id>"). Each keeps its FEED_CAP newest entries
    by the event's own time."""

    def __init__(self) -> None:
        self._channels: dict[str, _Channel] = {}

    def entries(self, channel: str) -> list[FeedEntry]:
        """Newest first, at most FEED_CAP."""
        return self.merged([channel])

    def merged(self, keys: list[str]) -> list[FeedEntry]:
        """The entries of every key in `keys`, newest first."""
        combined = [e for key in dict.fromkeys(k for k in keys if k)
                    for e in (self._channels[key].entries if key in self._channels else [])]
        # Ascending (stable: equal times keep arrival order), then newest first.
        return sorted(combined, key=_order)[::-1]

    def forget(self, platform: Platform, user_id: str) -> int:
        """Drop every entry by `user_id` on `platform` (an ignored person). Returns
        how many went."""
        if not user_id:
            return 0
        dropped = 0
        for ch in self._channels.values():
            kept = [e for e in ch.entries
                    if not (e.platform is platform and e.user_id == user_id)]
            dropped += len(ch.entries) - len(kept)
            ch.entries = kept
        return dropped

    def add(self, msg: Message, key: str | None = None) -> FeedEntry | None:
        """Record `msg` if it is a feed event. A YouTube message needs `key`
        (its channel's source) and is recorded once per message id."""
        if msg.platform is Platform.YOUTUBE:
            return self._add_youtube(msg, key) if key else None
        key = key or msg.channel_id
        ch = self._channels.get(key) or _Channel()
        entry = self._entry(msg, ch)
        if entry is not None:
            entry = replace(entry, user_id=actor_id(msg))  # who did it, for an ignore
            self._insert(self._channels.setdefault(key, ch), entry)
        return entry

    def _add_youtube(self, msg: Message, key: str) -> FeedEntry | None:
        text = youtube_feed_text(msg)
        ch = self._channels.get(key)
        if text is None or (ch is not None and msg.id and msg.id in ch.seen):
            return None
        author = msg.author
        entry = FeedEntry(msg.ts, author.login if author else "", author.name if author else "",
                          text, Platform.YOUTUBE, author.user_id if author else "")
        ch = self._channels.setdefault(key, _Channel())
        if msg.id:
            ch.seen.add(msg.id)
            ch.seen_order.append(msg.id)
            while len(ch.seen_order) > SEEN_CAP:
                ch.seen.discard(ch.seen_order.popleft())
        self._insert(ch, entry)
        return entry

    @staticmethod
    def _insert(ch: _Channel, entry: FeedEntry) -> None:
        insort(ch.entries, entry, key=_order)  # after equal times: arrival order
        if len(ch.entries) > FEED_CAP:
            del ch.entries[0]  # the oldest by own time (maybe the new one)

    def _entry(self, msg: Message, ch: _Channel) -> FeedEntry | None:
        extra = msg.extra
        author = msg.author
        if extra.get("eventsub"):
            # Follows, redemptions, hype trains (twitch-eventsub); a hype train
            # entry has no user.
            login = author.login if author is not None else ""
            name = author.name if author is not None else ""
            return FeedEntry(msg.ts, login, name, extra.get("feed_text", ""))
        if not extra.get("usernotice"):
            bits = extra.get("bits")
            if isinstance(bits, int) and author is not None:
                return FeedEntry(msg.ts, author.login, author.name, f"cheered {_plural(bits, 'bit')}")
            return None
        msg_id = extra.get("msg_id", "")
        if msg_id == "raid":
            return FeedEntry(msg.ts, extra.get("raider_login", ""),
                             extra.get("raider_name", ""),
                             f"raided with {_plural(_int(extra.get('viewers')), 'viewer')}")
        if msg_id in ("subgift", "anonsubgift", "submysterygift"):
            return self._gift(msg, ch, msg_id)
        if "plan" not in extra:  # not a subscription notice
            return None
        if author is None:
            return None
        if msg_id == "sub":
            plan = extra.get("plan", "")
            text = ("subscribed with Prime" if plan == "Prime"
                    else f"subscribed ({_TIERS.get(plan, 'Tier 1')})")
        elif msg_id == "resub":
            text = f"resubscribed, {_plural(_int(extra.get('months')), 'month')}"
        else:
            text = extra.get("system_msg") or msg.plain
        return FeedEntry(msg.ts, author.login, author.name, text)

    def _gift(self, msg: Message, ch: _Channel, msg_id: str) -> FeedEntry | None:
        extra = msg.extra
        if msg_id == "submysterygift":
            gifter_login = msg.author.login if msg.author else extra.get("sender_login", "")
            gifter_name = msg.author.name if msg.author else ""
        else:  # the author of a subgift is the recipient
            gifter_login = extra.get("sender_login", "")
            gifter_name = extra.get("sender", "")
        anonymous = (msg_id == "anonsubgift" or gifter_login == ANONYMOUS_LOGIN
                     or not gifter_login)
        login, name = ("", "Anonymous") if anonymous else (gifter_login, gifter_name)
        gift_id = extra.get("community_gift_id", "")
        if msg_id == "submysterygift":
            count = _int(extra.get("gift_count"))
            ch.bombs.append(_Bomb(gift_id, gifter_login, count))
            del ch.bombs[:-20]
            return FeedEntry(msg.ts, login, name, f"gifted {_plural(count, 'sub')}")
        for bomb in ch.bombs:
            if bomb.remaining <= 0:
                continue
            if gift_id and gift_id == bomb.gift_id or (
                    not gift_id and bomb.login == gifter_login):
                bomb.remaining -= 1
                return None
        recipient = extra.get("recipient") or (msg.author.name if msg.author else "")
        return FeedEntry(msg.ts, login, name, f"gifted a sub to {recipient}")


class Control(Enum):
    TITLE = "title"
    CATEGORY = "category"
    AD = "ad"
    MARKER = "marker"
    RAID = "raid"
    SHIELD = "shield"
    CHAT_MODES = "chat_modes"


REQUIRED_SCOPE: dict[Control, str] = {
    Control.TITLE: auth.BROADCAST_SCOPE,
    Control.CATEGORY: auth.BROADCAST_SCOPE,
    Control.AD: auth.COMMERCIAL_SCOPE,
    Control.MARKER: auth.BROADCAST_SCOPE,
    Control.RAID: auth.RAIDS_SCOPE,
    Control.SHIELD: auth.SHIELD_SCOPE,
    Control.CHAT_MODES: auth.CHAT_SETTINGS_SCOPE,
}
_VERB: dict[Control, str] = {
    Control.TITLE: "change the title",
    Control.CATEGORY: "change the category",
    Control.AD: "run ads",
    Control.MARKER: "add stream markers",
    Control.RAID: "raid",
    Control.SHIELD: "turn on Shield Mode",
    Control.CHAT_MODES: "change chat modes",
}
_MODERATOR_CONTROLS = {Control.SHIELD, Control.CHAT_MODES}
_LIVE_ONLY = {Control.AD, Control.MARKER}


@dataclass(frozen=True)
class Access:
    usable: bool
    tooltip: str = ""
    grant_scope: str = ""


def access(control: Control, *, broadcaster: bool, moderator: bool,
           scopes: list[str], live: bool) -> Access:
    """Role first, then the missing scope, then live."""
    if control in _MODERATOR_CONTROLS:
        if not (broadcaster or moderator):
            return Access(False, f"Only the broadcaster and moderators can {_VERB[control]}")
    elif not broadcaster:
        return Access(False, f"Only the broadcaster can {_VERB[control]}")
    scope = REQUIRED_SCOPE[control]
    if scope not in scopes:
        return Access(False, "", scope)
    if control in _LIVE_ONLY and not live:
        return Access(False, "Only while live")
    return Access(True)


# -- EventSub events in the feed -------------------------------------------------------

def kinds_for(*, broadcaster: bool, moderator: bool) -> frozenset[str]:
    """EventSub kinds a role may receive: follows where the user moderates, and
    everything on their own channel."""
    if broadcaster:
        return frozenset({"follow", "redemption", "hype_train"})
    if moderator:
        return frozenset({"follow"})
    return frozenset()


def feed_grant_scope(broadcaster: bool, moderator: bool, scopes: list[str]) -> str:
    """The permission the Activity feed's "Grant permission" asks for ("" when
    nothing the role allows is missing). auth.grant_scopes turns it into a level:
    redemptions -> Chat + moderate + my channel, followers -> Chat + moderate."""
    if broadcaster and not {auth.REDEMPTIONS_SCOPE, auth.HYPE_TRAIN_SCOPE} <= set(scopes):
        return auth.REDEMPTIONS_SCOPE
    if (broadcaster or moderator) and auth.FOLLOWERS_SCOPE not in scopes:
        return auth.FOLLOWERS_SCOPE
    return ""


def format_uptime(started_at: str, now: datetime) -> str:
    """H:MM:SS since started_at (hours uncapped); 0:00:00 if unparseable."""
    try:
        started = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
    except ValueError:
        return "0:00:00"
    if started.tzinfo is None:
        started = started.replace(tzinfo=UTC)
    total = max(0, int((now - started).total_seconds()))
    hours, rest = divmod(total, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}"


def pick_category(query: str, results: list[dict]) -> dict | None:
    """The exact (case-insensitive) name match, else the first result."""
    wanted = query.casefold()
    return next((r for r in results if r["name"].casefold() == wanted),
                results[0] if results else None)
