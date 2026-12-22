"""Emotes by name across Twitch, 7TV, BTTV and FFZ for chat rows, the picker and
completion; and the YouTube copy of a message, which is plain text (emote names
dropped or turned into emoji)."""

from __future__ import annotations

import asyncio
import logging
import re

from ...config import Settings
from ...core.text import PUNCT_STRIP
from ...models import Emote, ImageRun, TextRun
from ..twitch.mapper import twitch_emote_urls
from .providers import BttvProvider, EmoteProvider, FfzProvider, SevenTvProvider

# Emote names are [A-Za-z0-9_]+; everything else in a message is a separator.
_WORD_RE = re.compile(r"[A-Za-z0-9_]+")

log = logging.getLogger(__name__)


class EmoteRegistry:
    """Emotes by name across providers, in priority order. Channel emotes are kept per
    channel, so parallel tabs resolve their own and a channel emote shadows a global
    one; without a channel, lookups use the last-loaded channel."""

    def __init__(self, settings: Settings, theme: str = "dark"):
        self._settings = settings
        self._theme = theme
        self._priority: list[str] = list(
            settings.get("emote_providers.emote_priority", ["twitch", "7tv", "bttv", "ffz"])
        )
        # Per-channel stores (channel names are normalized: lowercased, no #).
        self._channels: dict[str, dict[str, dict[str, Emote]]] = {}  # channel -> provider -> token -> Emote
        self._twitch_channels: dict[str, dict[str, Emote]] = {}      # channel -> name -> Emote (Helix chat/emotes)
        self._twitch_ids: dict[str, dict[str, str]] = {}             # channel -> emote id -> name
        # Shared stores.
        self._global: dict[str, dict[str, Emote]] = {}   # provider -> token -> Emote (scope None)
        self._twitch_global: dict[str, Emote] = {}       # Helix chat/emotes/global
        # Active-channel views (the picker/completer and channel-less lookups).
        self._channel: dict[str, dict[str, Emote]] = {}  # provider -> token -> Emote
        self._twitch_channel: dict[str, Emote] = {}      # name -> Emote (subscriber sets)
        self._twitch_names: dict[str, str] = {}          # emote id -> name
        self._providers: dict[str, EmoteProvider] = {
            "7tv": SevenTvProvider(),
            "bttv": BttvProvider(),
            "ffz": FfzProvider(),
        }
        self._loaded_channel: str | None = None
        self._global_loaded = False  # global sets are channel-independent: fetch once

    # -- loading ---------------------------------------------------------------------

    @staticmethod
    def _normalize_channel(channel: str) -> str:
        return channel.lstrip("#").lower()

    def _activate(self, channel: str) -> None:
        """Point the active-channel views (picker/completer and channel-less
        lookups) at `channel`'s per-channel maps."""
        self._loaded_channel = channel
        self._channels.setdefault(channel, {})
        self._twitch_channels.setdefault(channel, {})
        self._twitch_ids.setdefault(channel, {})
        self._channel = self._channels[channel]
        self._twitch_channel = self._twitch_channels[channel]
        self._twitch_names = self._twitch_ids[channel]

    def set_twitch_emotes(self, channel: str, id_to_name: dict[str, str]) -> None:
        """Twitch channel emotes for `channel` from Helix chat/emotes
        ({emote_id: name}); makes the channel active for the picker."""
        channel = self._normalize_channel(channel)
        self._twitch_channels[channel] = {
            name: Emote(
                id=eid,
                name=name,
                provider="twitch",
                urls=twitch_emote_urls(eid, self._theme),
                animated=False,
                scope=channel,
            )
            for eid, name in id_to_name.items()
            if name
        }
        self._twitch_ids[channel] = dict(id_to_name)
        self._activate(channel)

    def set_twitch_global_emotes(self, id_to_name: dict[str, str]) -> None:
        """Twitch global emotes from Helix chat/emotes/global (scope None)."""
        self._twitch_global = {
            name: Emote(
                id=eid,
                name=name,
                provider="twitch",
                urls=twitch_emote_urls(eid, self._theme),
                animated=False,
                scope=None,
            )
            for eid, name in id_to_name.items()
            if name
        }

    async def load_channel(self, channel_name: str, twitch_id: str) -> None:
        """Fetch the enabled providers' emotes for a channel (best effort) and make it the
        active channel. Global sets are fetched once, on the first load."""
        channel_name = self._normalize_channel(channel_name)
        tasks: list[tuple[str, str, object]] = []
        for name, provider in self._providers.items():
            if not self._settings.get(f"emote_providers.{name}", True):
                continue
            tasks.append((name, "channel", provider.fetch_for_channel(channel_name, twitch_id)))
            if not self._global_loaded:
                tasks.append((name, "global", provider.fetch_global()))
        results = await asyncio.gather(*[t for _, _, t in tasks], return_exceptions=True)
        scoped: dict[str, dict[str, Emote]] = {}
        for (name, kind, _), result in zip(tasks, results, strict=True):
            if isinstance(result, BaseException):
                log.warning("%s %s emote fetch raised: %s", name, kind, result)
                continue
            target = scoped if kind == "channel" else self._global
            target[name] = {e.name: e for e in result}
        self._channels[channel_name] = scoped
        self._activate(channel_name)
        self._global_loaded = True
        counts = {name: len(m) for name, m in {**scoped, **self._global}.items()}
        log.info("Emotes for %s: %s", channel_name, counts)

    def clear_channel(self) -> None:
        """Full reset: drop every channel's scoped maps and the globals."""
        self._loaded_channel = None
        self._channels.clear()
        self._twitch_channels.clear()
        self._twitch_ids.clear()
        self._channel = {}
        self._twitch_channel = {}
        self._twitch_names = {}
        self._global.clear()
        self._twitch_global.clear()
        self._global_loaded = False

    def forget_channel(self, channel: str) -> None:
        """Drop one channel's scoped emotes (channel PART/tab close)."""
        channel = self._normalize_channel(channel)
        self._channels.pop(channel, None)
        self._twitch_channels.pop(channel, None)
        self._twitch_ids.pop(channel, None)
        if channel == self._loaded_channel:
            self._loaded_channel = None
            self._channel = {}
            self._twitch_channel = {}
            self._twitch_names = {}

    async def close(self) -> None:
        for provider in self._providers.values():
            await provider.close()

    # -- lookups ----------------------------------------------------------------------

    def enabled(self, provider: str) -> bool:
        return bool(self._settings.get(f"emote_providers.{provider}", provider == "twitch"))

    def _scoped_maps(
        self, channel: str | None
    ) -> tuple[dict[str, dict[str, Emote]], dict[str, Emote]]:
        """(third-party provider->token->Emote, twitch name->Emote) scoped maps
        for `channel` — the active channel's when `channel` is None."""
        if channel is None:
            return self._channel, self._twitch_channel
        channel = self._normalize_channel(channel)
        return self._channels.get(channel, {}), self._twitch_channels.get(channel, {})

    def lookup(self, token: str, channel: str | None = None) -> Emote | None:
        """The third-party emote named `token`, first in priority order (IRC tags decide
        Twitch emotes). `channel` picks the channel maps (default: the active channel)."""
        scoped, _ = self._scoped_maps(channel)
        for provider in self._priority:
            if provider == "twitch" or not self.enabled(provider):
                continue
            emote = scoped.get(provider, {}).get(token)
            if emote is None:
                emote = self._global.get(provider, {}).get(token)
            if emote is not None:
                return emote
        return None

    def name_for_twitch_id(self, emote_id: str, channel: str | None = None) -> str | None:
        if channel is None:
            return self._twitch_names.get(emote_id)
        return self._twitch_ids.get(self._normalize_channel(channel), {}).get(emote_id)

    def lookup_by_name(self, token: str, channel: str | None = None) -> Emote | None:
        """The emote named `name` across every provider, Twitch included: for own rows,
        which carry no IRC emote tags. A channel map wins over the global one."""
        scoped, twitch_scoped = self._scoped_maps(channel)
        for provider in self._priority:
            if not self.enabled(provider):
                continue
            if provider == "twitch":
                emote = twitch_scoped.get(token) or self._twitch_global.get(token)
            else:
                emote = scoped.get(provider, {}).get(token) or self._global.get(provider, {}).get(token)
            if emote is not None:
                return emote
        return None

    def split_emote_text(
        self, text: str, channel: str | None = None
    ) -> list[tuple[str, Emote | None]]:
        """Split an own message into (text, emote) pieces the way Twitch does: a token
        matches a name whole (also without trailing punctuation, so `KEKW,` works);
        adjacent names (`KappaKappa`) stay text, as on twitch.tv."""
        pieces: list[tuple[str, Emote | None]] = []
        for token in re.split(r"(\s+)", text):
            if not token:
                continue
            if token.isspace():
                pieces.append((token, None))
                continue
            # Whole-token first: covers punctuation-named emotes (;P) and the
            # common `KEKW,` form in one piece.
            stripped = token.rstrip("".join(PUNCT_STRIP))
            if stripped != token:
                emote = self.lookup_by_name(stripped, channel)
                if emote is not None:
                    pieces.append((stripped, emote))
                    pieces.append((token[len(stripped):], None))
                    continue
            emote = self.lookup_by_name(token, channel)
            if emote is not None:
                pieces.append((token, emote))
                continue
            for seg in re.split(r"([A-Za-z0-9_]+)", token):
                if not seg:
                    continue
                if not _WORD_RE.fullmatch(seg):
                    pieces.append((seg, None))
                else:
                    emote = self.lookup_by_name(seg, channel)
                    pieces.append((seg, emote) if emote is not None else (seg, None))
        return pieces

    def space_twitch_emotes(self, text: str, channel: str | None = None) -> str:
        """Space out glued Twitch emote names (`KappaKappa`) so twitch.tv renders them.
        Only words made entirely of two or more Twitch names change; mixed words and
        third-party names, which twitch.tv never renders, stay as typed."""
        if not self.enabled("twitch"):
            return text
        _, twitch_scoped = self._scoped_maps(channel)
        names = set(self._twitch_global) | set(twitch_scoped)
        if not names:
            return text
        out: list[str] = []
        for token in re.split(r"(\s+)", text):
            if not token:
                continue
            if token.isspace():
                out.append(token)
                continue
            body, tail = token, ""
            stripped = token.rstrip("".join(PUNCT_STRIP))
            if stripped != token:
                body, tail = stripped, token[len(stripped):]
            parts: list[str] = []
            for seg in re.split(r"([A-Za-z0-9_]+)", body):
                if not seg:
                    continue
                if not _WORD_RE.fullmatch(seg):
                    parts.append(seg)
                    continue
                decomposed = self._decompose_twitch(seg, names)
                parts.append(" ".join(decomposed) if decomposed is not None else seg)
            out.append("".join(parts) + tail)
        return "".join(out)

    @staticmethod
    def _decompose_twitch(word: str, names: set[str]) -> list[str] | None:
        """Greedy longest-name decomposition of `word` into known names;
        None unless the WHOLE word decomposes into at least two names."""
        found: list[str] = []
        pos = 0
        while pos < len(word):
            matched = ""
            for end in range(len(word), pos, -1):
                if word[pos:end] in names:
                    matched = word[pos:end]
                    break
            if not matched:
                return None
            found.append(matched)
            pos += len(matched)
        return found if len(found) >= 2 else None

    # -- picker/completer queries -------------------------------------------------------

    def all_emotes(self) -> list[Emote]:
        """Every known emote for the completer/favourites, deduped by token in
        priority order (lower-priority duplicates of a token are dropped)."""
        seen: dict[str, Emote] = {}
        for provider in self._priority:
            if not self.enabled(provider):
                continue
            for source in (self._global.get(provider, {}), self._channel.get(provider, {})):
                for token, emote in source.items():
                    seen.setdefault(token.lower(), emote)
        for source in (self._twitch_global, self._twitch_channel):
            for token, emote in source.items():
                seen.setdefault(token.lower(), emote)
        return list(seen.values())

    def sub_emotes(self) -> list[Emote]:
        """Subs tab: Twitch subscriber/access sets (Helix chat/emotes)."""
        return list(self._twitch_channel.values())

    def channel_emotes(self) -> list[Emote]:
        """Channel tab: channel-scoped third-party emotes."""
        out: list[Emote] = []
        for provider in self._priority:
            if provider == "twitch":
                continue
            out.extend(self._channel.get(provider, {}).values())
        return out

    def global_emotes(self) -> list[Emote]:
        """Global tab: Twitch globals + third-party globals."""
        out = list(self._twitch_global.values())
        for provider in self._priority:
            if provider == "twitch":
                continue
            out.extend(self._global.get(provider, {}).values())
        return out


# Common global Twitch/BTTV/7TV names. Case-sensitive, matched as whole words.
DEFAULT_EMOJI: dict[str, str] = {
    "Kappa": "😏", "LUL": "😂", "KEKW": "🤣", "OMEGALUL": "🤣", "PogChamp": "😮",
    "Pog": "😮", "PogU": "😮", "POGGERS": "😮", "PepeHands": "😢", "BibleThump": "😢",
    "Sadge": "😔", "monkaS": "😰", "4Head": "😄", "EZ": "😎", "Clap": "👏",
    "<3": "❤️", "HeyGuys": "👋", "catJAM": "🐱", "PepeLaugh": "😆", "Kreygasm": "😩",
    "NotLikeThis": "🤦", "ResidentSleeper": "😴", "SeemsGood": "👍",
    "FeelsGoodMan": "😊", "FeelsBadMan": "😞", "WutFace": "😨", "Jebaited": "😜",
    "HYPERS": "🤩", "peepoHappy": "😊", "LULW": "😂",
}


def emoji_map(settings) -> dict[str, str]:
    """The user's table (a full replacement once edited), else the defaults."""
    custom = settings.get("youtube_emotes.map")
    if isinstance(custom, dict):
        return {str(k): str(v) for k, v in custom.items() if k and v}
    return dict(DEFAULT_EMOJI)


def youtube_emote_text(text: str, registry: EmoteRegistry | None, channel: str | None,
                       settings) -> str:
    """The YouTube copy of `text`: emote names removed, or turned into emoji when
    `youtube_emotes.emoji` is on. A gap a removal leaves is collapsed; without a
    registry only the emoji table applies."""
    mapping = emoji_map(settings) if settings.get("youtube_emotes.emoji", False) else {}
    if registry is not None:
        # Respace glued names as the Twitch copy is: three picker clicks insert one
        # word that Twitch renders as three emotes and YouTube must not get.
        text = registry.space_twitch_emotes(text, channel=channel)
    punct = "".join(PUNCT_STRIP)
    out: list[str] = []
    removed = False
    for token in re.split(r"(\s+)", text):
        if not token or token.isspace():
            out.append(token)
            continue
        # Whole word first: covers table names the registry splitter would
        # break up (`<3` splits into `<` + `3`) and works with no registry.
        if token in mapping:
            out.append(mapping[token])
            continue
        stripped = token.rstrip(punct)
        if stripped != token and stripped in mapping:
            out.append(mapping[stripped] + token[len(stripped):])
            continue
        if registry is None:
            out.append(token)
            continue
        for piece, emote in registry.split_emote_text(token, channel=channel):
            if piece in mapping:
                out.append(mapping[piece])
            elif emote is not None:
                removed = True  # emotes go to Twitch only
            else:
                out.append(piece)
    result = "".join(out)
    if removed:
        result = re.sub(r"\s{2,}", " ", result).strip()
    return result


def has_youtube_text(text: str, registry: EmoteRegistry | None, channel: str | None,
                     settings) -> bool:
    """False when the YouTube copy would be empty (an emote-only message):
    such a message goes to Twitch only."""
    return bool(youtube_emote_text(text, registry, channel, settings).strip())


def emote_runs(text: str, registry: EmoteRegistry | None, channel: str | None) -> list:
    """TextRun/ImageRun pieces for `text`, rendering every known emote name."""
    if registry is None:
        return [TextRun(text)]
    return [
        ImageRun(emote, emote.name) if emote is not None else TextRun(piece)
        for piece, emote in registry.split_emote_text(text, channel=channel)
    ]
