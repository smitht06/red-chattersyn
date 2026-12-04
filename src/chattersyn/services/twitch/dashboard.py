"""Qt-free logic of the Twitch dashboard panel: the activity feed, who may use
which control, uptime text and the /setgame category rule."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum

from chattersyn.models.message import Message
from chattersyn.services.twitch import auth

FEED_CAP = 200
ANONYMOUS_LOGIN = "ananonymousgifter"
_TIERS = {"1000": "Tier 1", "2000": "Tier 2", "3000": "Tier 3"}


@dataclass(frozen=True)
class FeedEntry:
    ts: datetime
    login: str  # "" means anonymous
    name: str
    text: str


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
    entries: deque[FeedEntry] = field(default_factory=lambda: deque(maxlen=FEED_CAP))
    bombs: list[_Bomb] = field(default_factory=list)


class ActivityFeed:
    """Per-channel list of feed events (subs, gifts, raids, cheers)."""

    def __init__(self) -> None:
        self._channels: dict[str, _Channel] = {}

    def entries(self, channel: str) -> list[FeedEntry]:
        """Newest first, at most FEED_CAP."""
        ch = self._channels.get(channel)
        return list(reversed(ch.entries)) if ch else []

    def add(self, msg: Message) -> FeedEntry | None:
        ch = self._channels.get(msg.channel_id) or _Channel()
        entry = self._entry(msg, ch)
        if entry is not None:
            self._channels.setdefault(msg.channel_id, ch).entries.append(entry)
        return entry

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
