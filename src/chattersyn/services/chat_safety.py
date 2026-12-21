"""Chat safety: the ignore list and hidden words (chat-safety capability).

People are ignored by account id (a Twitch user id, a YouTube channel id), never by
name, so a renamed account stays ignored. Rows without an actor id (system and
moderation rows, an own row before its real id arrives) are never hidden."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from ..config.settings import Settings
from ..models.message import Message, Platform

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
    """The ignore list and hidden words, kept in settings.json."""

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
