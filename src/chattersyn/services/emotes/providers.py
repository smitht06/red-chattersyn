"""Third-party emote providers: BetterTTV, FrankerFaceZ and 7TV, each fetching a
channel's and the global emote sets."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod

import httpx

from ...models import Emote

log = logging.getLogger(__name__)

TIMEOUT = httpx.Timeout(connect=10.0, read=20.0, write=20.0, pool=10.0)


class EmoteProvider(ABC):
    """Fetches the emote set for one channel from a third-party service."""

    name: str = ""

    def __init__(self, client: httpx.AsyncClient | None = None):
        self._client = client
        self._owns_client = client is None

    async def close(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=TIMEOUT)
        return self._client

    @abstractmethod
    async def fetch_for_channel(self, channel_name: str, twitch_id: str) -> list[Emote]:
        """Channel-scoped emotes for one channel; empty list on missing/error
        (providers are best-effort, never fatal)."""

    async def fetch_global(self) -> list[Emote]:
        """Global (scope=None) emotes. Default: none — providers that expose a
        global set (BTTV/FFZ/7TV) override this; fetched once, reused across
        channels."""
        return []



BTTV_API = "https://api.betterttv.net/3/cached"
BTTV_CDN = "https://cdn.betterttv.net/emote/{id}/{scale}"


class BttvProvider(EmoteProvider):
    name = "bttv"

    async def fetch_for_channel(self, channel_name: str, twitch_id: str) -> list[Emote]:
        """Channel + shared emotes only, tagged with the channel scope (the
        picker needs the channel/global distinction preserved)."""
        try:
            response = await self.client.get(f"{BTTV_API}/users/twitch/{twitch_id}")
            if response.status_code == 404:
                return []  # most channels have no BTTV account — normal
            response.raise_for_status()
            data = response.json()
        except Exception as exc:
            log.warning("BTTV user lookup failed for %s: %s", twitch_id, exc)
            return []
        return self._emotes_from(
            data.get("channelEmotes", []) + data.get("sharedEmotes", []),
            scope=channel_name,
        )

    async def fetch_global(self) -> list[Emote]:
        try:
            response = await self.client.get(f"{BTTV_API}/emotes/global")
            response.raise_for_status()
        except Exception as exc:
            log.warning("BTTV global emote fetch failed: %s", exc)
            return []
        return self._emotes_from(response.json())

    @staticmethod
    def _emotes_from(items: list[dict], scope: str | None = None) -> list[Emote]:
        emotes: list[Emote] = []
        for item in items:
            eid = str(item.get("id", ""))
            code = item.get("code", "")
            if not eid or not code:
                continue
            emotes.append(
                Emote(
                    id=eid,
                    name=code,
                    provider="bttv",
                    urls={scale: BTTV_CDN.format(id=eid, scale=scale) for scale in ("1x", "2x", "3x")},
                    animated=bool(item.get("animated", False)),
                    scope=scope,
                )
            )
        return emotes



FFZ_API = "https://api.frankerfacez.com/v1"

# FFZ modifier_flags: 1=hidden (zero-width) 2=flip 4=rainbow 8=hyper.
# Only plain (0) and zero-width (1) emotes participate in token matching.
_MATCHABLE = (0, 1)
_SCALE_KEYS = {"1": "1x", "2": "2x", "4": "4x"}


class FfzProvider(EmoteProvider):
    name = "ffz"

    async def fetch_for_channel(self, channel_name: str, twitch_id: str) -> list[Emote]:
        try:
            response = await self.client.get(f"{FFZ_API}/room/{channel_name}")
            if response.status_code == 404:
                return []  # channel has no FFZ set — normal
            response.raise_for_status()
            data = response.json()
        except Exception as exc:
            log.warning("FFZ room lookup failed for %s: %s", channel_name, exc)
            return []

        room = data.get("room") or {}
        default_set = room.get("set")
        if default_set is None:
            return []
        emoticons = (data.get("sets") or {}).get(str(default_set), {}).get("emoticons", [])
        emotes = self._emotes_from(emoticons, scope=channel_name)
        log.debug("FFZ: %d emotes for %s", len(emotes), channel_name)
        return emotes

    async def fetch_global(self) -> list[Emote]:
        """The global FFZ set (v1/set/global); emoticons sit directly under
        'set' there, unlike the room response's sets map."""
        try:
            response = await self.client.get(f"{FFZ_API}/set/global")
            response.raise_for_status()
            data = response.json()
        except Exception as exc:
            log.warning("FFZ global set fetch failed: %s", exc)
            return []
        top = data.get("set") or {}
        emoticons = top.get("emoticons") or []
        if not emoticons:  # tolerate the room-style shape too
            emoticons = (data.get("sets") or {}).get(str(top.get("id", "")), {}).get(
                "emoticons", [])
        return self._emotes_from(emoticons)

    @staticmethod
    def _emotes_from(emoticons: list[dict], scope: str | None = None) -> list[Emote]:
        emotes: list[Emote] = []
        for item in emoticons:
            eid = str(item.get("id", ""))
            name = item.get("name", "")
            flags = int(item.get("modifier_flags", 0))
            if not eid or not name or flags not in _MATCHABLE:
                continue
            urls: dict[str, str] = {}
            for key, value in (item.get("urls") or {}).items():
                scale = _SCALE_KEYS.get(str(key))
                if scale and isinstance(value, str):
                    urls[scale] = "https:" + value if value.startswith("//") else value
            if not urls:
                continue
            emotes.append(
                Emote(
                    id=eid,
                    name=name,
                    provider="ffz",
                    urls=urls,
                    animated=False,  # v1 is all static PNG
                    zero_width=flags == 1,
                    height_px=int(item.get("height", 28)),
                    scope=scope,
                    modifier_flags=flags,
                )
            )
        return emotes



SEVENTV_API = "https://7tv.io/v3"
SEVENTV_CDN = "https://cdn.7tv.app"


class SevenTvProvider(EmoteProvider):
    name = "7tv"

    async def fetch_for_channel(self, channel_name: str, twitch_id: str) -> list[Emote]:
        try:
            response = await self.client.get(f"{SEVENTV_API}/users/twitch/{twitch_id}")
            response.raise_for_status()
            user = response.json()
        except Exception as exc:  # best-effort provider
            log.warning("7TV user lookup failed for %s: %s", channel_name, exc)
            return []

        set_id = self._set_id(user)
        if not set_id:
            return []
        emotes = await self._fetch_set(set_id, channel_name)
        log.debug("7TV: %d emotes for %s", len(emotes), channel_name)
        return emotes

    async def fetch_global(self) -> list[Emote]:
        """The public global emote set (7tv.io/v3/emote-sets/global)."""
        return await self._fetch_set("global", None)

    async def _fetch_set(self, set_id: str, scope: str | None) -> list[Emote]:
        try:
            response = await self.client.get(f"{SEVENTV_API}/emote-sets/{set_id}")
            response.raise_for_status()
            data = response.json()
        except Exception as exc:
            log.warning("7TV emote-set %s fetch failed: %s", set_id, exc)
            return []

        emotes: list[Emote] = []
        for item in data.get("emotes", []):
            eid = str(item.get("id", ""))
            name = item.get("name", "")
            info = item.get("data") or {}
            if not eid or not name:
                continue
            host = info.get("host") or {}
            host_url = str(host.get("url", SEVENTV_CDN)).removeprefix("//")
            urls: dict[str, str] = {}
            for f in host.get("files", []):
                fname = str(f.get("name", ""))
                if fname.endswith(".webp") and fname[0].isdigit():
                    scale = fname.split(".")[0]
                    urls[scale] = f"https://{host_url}/{fname}"
            if not urls:
                urls = {"1x": f"https://{host_url}/emote/{eid}/1x.webp"}
            emotes.append(
                Emote(
                    id=eid,
                    name=name,
                    provider="7tv",
                    urls=urls,
                    animated=bool(info.get("animated", False)),
                    zero_width=bool(int(item.get("flags", 0)) & 1),
                    height_px=self._height(info),
                    scope=scope,
                )
            )
        return emotes

    @staticmethod
    def _set_id(user: dict) -> str:
        """The user's active emote set id, wherever v3 decides to put it."""
        active = user.get("emote_set") or {}
        if isinstance(active, dict) and active.get("id"):
            return str(active["id"])
        sets = user.get("emote_sets") or []
        if isinstance(sets, list) and sets and sets[0].get("id"):
            return str(sets[0]["id"])
        return str(user.get("emote_set_id", "") or "")

    @staticmethod
    def _height(info: dict) -> int:
        # Prefer the 1x file's height; the host may not include sizes.
        host = info.get("host") or {}
        files = host.get("files") or []
        for f in files:
            if f.get("name") == "1x.webp" and f.get("height"):
                return int(f["height"])
        return 28
