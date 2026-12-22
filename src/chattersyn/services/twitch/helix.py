"""Twitch Helix API client (badges, emotes, users, moderation, streams) and pinned chat
messages. Only the broadcaster or a moderator may read or set a pin, and no event
says it changed, so the app checks for it."""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal

import httpx

from ...models import Badge

log = logging.getLogger(__name__)

BASE = "https://api.twitch.tv/helix"

TokenProvider = Callable[[], Awaitable[str | None]]


class HelixError(Exception):
    def __init__(self, message: str = "", status: int | None = None):
        super().__init__(message)
        self.status = status  # the HTTP status, when Twitch answered


class Helix:
    """Helix client with the signed-in user's token, read through `get_token` on each
    call. A rejected token is pulled again once and the call retried; without a token
    no request is made."""

    def __init__(self, client_id: str, get_token: TokenProvider,
                 client: httpx.AsyncClient | None = None):
        self.client_id = client_id
        self._get_token = get_token
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(connect=10.0, read=20.0, write=20.0, pool=10.0))
        self._owns_client = client is None
        self._token: str | None = None

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    # -- auth ---------------------------------------------------------------------

    def invalidate_token(self) -> None:
        """Drop the cached token so the next call re-pulls the provider
        (used when the service swaps tokens on reconnect/disconnect)."""
        self._token = None

    async def _pull_token(self) -> str:
        token = await self._get_token()
        if not token:
            raise HelixError("no Twitch user token — connect an account")
        self._token = token
        return token

    async def _get(self, path: str, params: dict) -> dict:
        response = await self._call("GET", path, params)
        response.raise_for_status()
        return response.json()

    async def _send(self, method: str, path: str, params: dict,
                    body: dict | None = None) -> dict:
        """GET/POST/PUT/PATCH/DELETE; failures raise HelixError carrying Twitch's
        message (e.g. "The user specified in the user_id field is already
        banned."). Returns the JSON body ({} when there is none)."""
        response = await self._call(method, path, params, body)
        if response.is_error:
            try:
                message = response.json().get("message", "")
            except (ValueError, AttributeError):
                message = ""
            raise HelixError(message or f"HTTP {response.status_code}",
                             status=response.status_code)
        try:
            data = response.json()
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    async def _write(self, method: str, path: str, params: dict, body: dict | None = None) -> None:
        await self._send(method, path, params, body)

    async def _call(self, method: str, path: str, params: dict,
                    body: dict | None = None) -> httpx.Response:
        token = self._token or await self._pull_token()
        response = await self._request(path, params, token, method, body)
        if response.status_code == 401:
            # Token rejected (e.g. revoked): force one re-pull (the provider
            # may refresh) and retry.
            self._token = None
            token = await self._pull_token()
            response = await self._request(path, params, token, method, body)
        return response

    async def _request(self, path: str, params: dict, token: str, method: str = "GET",
                       body: dict | None = None) -> httpx.Response:
        return await self._client.request(
            method,
            f"{BASE}{path}",
            params=params,
            json=body,
            headers={"Client-Id": self.client_id, "Authorization": f"Bearer {token}"},
        )

    # -- badges ---------------------------------------------------------------------

    @staticmethod
    def _badges_from(data: dict) -> dict[str, dict[str, Badge]]:
        """{set_id: {version_id: Badge}} from a badges response."""
        result: dict[str, dict[str, Badge]] = {}
        for item in data.get("data", []):
            set_id = item.get("set_id", "")
            versions: dict[str, Badge] = {}
            for version in item.get("versions", []):
                v_id = version.get("id", "")
                urls = {
                    scale: version[f"image_url_{scale}"]
                    for scale in ("1x", "2x", "4x")
                    if version.get(f"image_url_{scale}")
                }
                versions[v_id] = Badge(
                    set_id=set_id,
                    version_id=v_id,
                    title=version.get("title", set_id),
                    tooltip=version.get("description", "") or version.get("title", ""),
                    urls=urls,
                )
            result[set_id] = versions
        return result

    async def global_badges(self) -> dict[str, dict[str, Badge]]:
        return self._badges_from(await self._get("/chat/badges/global", {}))

    async def channel_badges(self, broadcaster_id: str) -> dict[str, dict[str, Badge]]:
        return self._badges_from(
            await self._get("/chat/badges", {"broadcaster_id": broadcaster_id})
        )

    # -- emotes ----------------------------------------------------------------------

    async def channel_emotes(self, broadcaster_id: str) -> dict[str, str]:
        """Channel emotes: {emote_id: name} for resolving IRC emote tags."""
        data = await self._get("/chat/emotes", {"broadcaster_id": broadcaster_id})
        return {e.get("id"): e.get("name", "") for e in data.get("data", []) if e.get("id")}

    async def global_emotes(self) -> dict[str, str]:
        """Global Twitch emotes: {emote_id: name} for the picker's Global tab."""
        data = await self._get("/chat/emotes/global", {})
        return {e.get("id"): e.get("name", "") for e in data.get("data", []) if e.get("id")}

    # -- users -----------------------------------------------------------------------

    async def user_by_login(self, login: str) -> dict | None:
        """{id, login, display_name, profile_image_url, created_at} or None."""
        data = await self._get("/users", {"login": login})
        users = data.get("data", [])
        if not users:
            return None
        user = users[0]
        return {
            "id": user.get("id", ""),
            "login": user.get("login", ""),
            "display_name": user.get("display_name", ""),
            "profile_image_url": user.get("profile_image_url", ""),
            "created_at": user.get("created_at", ""),
        }

    async def channel_follower_since(self, broadcaster_id: str, user_id: str) -> str | None:
        """When user_id followed broadcaster_id (ISO), or None if they don't.
        Needs moderator:read:followers and a token user who is the
        broadcaster or one of their mods (/users/follows was removed)."""
        data = await self._get(
            "/channels/followers", {"broadcaster_id": broadcaster_id, "user_id": user_id})
        rows = data.get("data", [])
        if not rows:
            return None
        return rows[0].get("followed_at") or None

    async def channel_followers(self, broadcaster_id: str) -> int | None:
        """Total follower count for a channel, or None when unavailable."""
        data = await self._get("/channels/followers", {"broadcaster_id": broadcaster_id})
        total = data.get("total")
        return int(total) if isinstance(total, (int, str)) and str(total).isdigit() else None

    async def channel_info(self, broadcaster_id: str) -> dict | None:
        """Title and category of a channel (live or not), or None when absent."""
        data = await self._get("/channels", {"broadcaster_id": broadcaster_id})
        rows = data.get("data") or []
        if not rows or not isinstance(rows[0], dict):
            return None
        row = rows[0]
        return {"title": row.get("title", ""), "game_id": row.get("game_id", ""),
                "game_name": row.get("game_name", "")}

    async def shield_mode(self, broadcaster_id: str, moderator_id: str) -> bool:
        """Whether Shield Mode is on (broadcaster/moderator token only)."""
        data = await self._get("/moderation/shield_mode",
                               {"broadcaster_id": broadcaster_id, "moderator_id": moderator_id})
        rows = data.get("data") or []
        return bool(rows and isinstance(rows[0], dict) and rows[0].get("is_active"))

    # -- moderation ----------------------------------------------------------------------
    # Both need the moderator:manage:banned_users scope; moderator_id must be
    # the token's own user id.

    async def ban_user(self, broadcaster_id: str, moderator_id: str, user_id: str,
                       duration: int = 0, reason: str = "") -> None:
        """Ban (duration 0) or time out (1..1209600 s) a user."""
        data: dict = {"user_id": user_id}
        if duration:
            data["duration"] = duration
        if reason:
            data["reason"] = reason
        await self._write(
            "POST", "/moderation/bans",
            {"broadcaster_id": broadcaster_id, "moderator_id": moderator_id},
            {"data": data})

    async def unban_user(self, broadcaster_id: str, moderator_id: str, user_id: str) -> None:
        """Lift a ban or an active timeout."""
        await self._write(
            "DELETE", "/moderation/bans",
            {"broadcaster_id": broadcaster_id, "moderator_id": moderator_id,
             "user_id": user_id})

    # -- moderation commands (m = the token's own user id) -----------------------------

    async def warn_user(self, broadcaster_id: str, moderator_id: str, user_id: str,
                        reason: str) -> None:
        await self._write(
            "POST", "/moderation/warnings",
            {"broadcaster_id": broadcaster_id, "moderator_id": moderator_id},
            {"data": {"user_id": user_id, "reason": reason}})

    async def send_announcement(self, broadcaster_id: str, moderator_id: str,
                                message: str, color: str = "primary") -> None:
        await self._write(
            "POST", "/chat/announcements",
            {"broadcaster_id": broadcaster_id, "moderator_id": moderator_id},
            {"message": message, "color": color})

    async def update_chat_settings(self, broadcaster_id: str, moderator_id: str,
                                   **fields) -> None:
        """PATCH exactly the given fields; others stay as they are."""
        await self._write(
            "PATCH", "/chat/settings",
            {"broadcaster_id": broadcaster_id, "moderator_id": moderator_id}, dict(fields))

    async def send_shoutout(self, broadcaster_id: str, moderator_id: str, to_id: str) -> None:
        await self._write(
            "POST", "/chat/shoutouts",
            {"from_broadcaster_id": broadcaster_id, "to_broadcaster_id": to_id,
             "moderator_id": moderator_id})

    async def set_shield_mode(self, broadcaster_id: str, moderator_id: str,
                              active: bool) -> None:
        await self._write(
            "PUT", "/moderation/shield_mode",
            {"broadcaster_id": broadcaster_id, "moderator_id": moderator_id},
            {"is_active": active})

    async def delete_chat_messages(self, broadcaster_id: str, moderator_id: str,
                                   message_id: str | None = None) -> None:
        """Delete one message, or clear the whole chat when no id is given."""
        params = {"broadcaster_id": broadcaster_id, "moderator_id": moderator_id}
        if message_id:
            params["message_id"] = message_id
        await self._write("DELETE", "/moderation/chat", params)

    # -- pinned chat ----------------------------------------------------------------------

    async def get_chat_pin(self, broadcaster_id: str, moderator_id: str) -> dict | None:
        """The channel's current mod pin (broadcaster/moderator only), or None."""
        data = await self._send("GET", "/chat/pins",
                                {"broadcaster_id": broadcaster_id, "moderator_id": moderator_id})
        entries = data.get("data") or []
        return entries[0] if entries and isinstance(entries[0], dict) else None

    async def pin_chat_message(self, broadcaster_id: str, moderator_id: str, message_id: str,
                               duration_seconds: int | None) -> None:
        """Pin for 30-1800 s, or until the stream ends when no duration is given."""
        params = {"broadcaster_id": broadcaster_id, "moderator_id": moderator_id,
                  "message_id": message_id}
        if duration_seconds is not None:
            params["duration_seconds"] = str(duration_seconds)
        await self._write("PUT", "/chat/pins", params)

    async def unpin_chat_message(self, broadcaster_id: str, moderator_id: str,
                                 message_id: str) -> None:
        await self._write("DELETE", "/chat/pins", {
            "broadcaster_id": broadcaster_id, "moderator_id": moderator_id,
            "message_id": message_id})

    # -- broadcaster commands ----------------------------------------------------------

    async def add_moderator(self, broadcaster_id: str, user_id: str) -> None:
        await self._write("POST", "/moderation/moderators",
                          {"broadcaster_id": broadcaster_id, "user_id": user_id})

    async def remove_moderator(self, broadcaster_id: str, user_id: str) -> None:
        await self._write("DELETE", "/moderation/moderators",
                          {"broadcaster_id": broadcaster_id, "user_id": user_id})

    async def add_vip(self, broadcaster_id: str, user_id: str) -> None:
        await self._write("POST", "/channels/vips",
                          {"broadcaster_id": broadcaster_id, "user_id": user_id})

    async def remove_vip(self, broadcaster_id: str, user_id: str) -> None:
        await self._write("DELETE", "/channels/vips",
                          {"broadcaster_id": broadcaster_id, "user_id": user_id})

    async def _list_logins(self, path: str, broadcaster_id: str) -> list[str]:
        """user_login of every row, following pagination.cursor to the end."""
        logins: list[str] = []
        params: dict = {"broadcaster_id": broadcaster_id, "first": 100}
        while True:
            data = await self._send("GET", path, params)
            logins += [r["user_login"] for r in data.get("data", []) if r.get("user_login")]
            cursor = (data.get("pagination") or {}).get("cursor")
            if not cursor:
                return logins
            params = {**params, "after": cursor}

    # -- block list (chat safety; user:read/manage:blocked_users) -------------------------

    async def blocked_users(self, broadcaster_id: str) -> list[dict]:
        """Everyone `broadcaster_id` (the token's own user) has blocked, following
        pagination.cursor to the end: user_id, user_login and display_name each."""
        rows: list[dict] = []
        params: dict = {"broadcaster_id": broadcaster_id, "first": 100}
        while True:
            data = await self._send("GET", "/users/blocks", params)
            rows += [{key: str(row.get(key) or "") for key in
                      ("user_id", "user_login", "display_name")}
                     for row in data.get("data", []) if row.get("user_id")]
            cursor = (data.get("pagination") or {}).get("cursor")
            if not cursor:
                return rows
            params = {**params, "after": cursor}

    async def block_user(self, target_user_id: str) -> None:
        await self._write("PUT", "/users/blocks", {"target_user_id": target_user_id})

    async def unblock_user(self, target_user_id: str) -> None:
        await self._write("DELETE", "/users/blocks", {"target_user_id": target_user_id})

    async def list_moderators(self, broadcaster_id: str) -> list[str]:
        return await self._list_logins("/moderation/moderators", broadcaster_id)

    async def list_vips(self, broadcaster_id: str) -> list[str]:
        return await self._list_logins("/channels/vips", broadcaster_id)

    async def start_raid(self, broadcaster_id: str, to_id: str) -> None:
        await self._write("POST", "/raids",
                          {"from_broadcaster_id": broadcaster_id, "to_broadcaster_id": to_id})

    async def cancel_raid(self, broadcaster_id: str) -> None:
        await self._write("DELETE", "/raids", {"broadcaster_id": broadcaster_id})

    async def start_commercial(self, broadcaster_id: str, length: int) -> None:
        await self._write("POST", "/channels/commercial", {},
                          {"broadcaster_id": broadcaster_id, "length": length})

    async def create_marker(self, user_id: str) -> None:
        """Stream marker on the live stream of user_id (the broadcaster)."""
        await self._write("POST", "/streams/markers", {}, {"user_id": user_id})

    async def modify_channel(self, broadcaster_id: str, *, title: str | None = None,
                             game_id: str | None = None) -> None:
        body: dict = {}
        if title is not None:
            body["title"] = title
        if game_id is not None:
            body["game_id"] = game_id
        await self._write("PATCH", "/channels", {"broadcaster_id": broadcaster_id}, body)

    # -- EventSub (WebSocket transport) -------------------------------------------------

    async def create_eventsub_subscription(self, type_: str, version: str, condition: dict,
                                           session_id: str) -> dict:
        """Subscribe the WebSocket session `session_id` to one event type; returns
        Twitch's subscription row. Refusals raise HelixError with Twitch's message."""
        data = await self._send("POST", "/eventsub/subscriptions", {}, {
            "type": type_, "version": version, "condition": condition,
            "transport": {"method": "websocket", "session_id": session_id},
        })
        rows = data.get("data") or []
        return rows[0] if rows and isinstance(rows[0], dict) else {}

    async def delete_eventsub_subscription(self, sub_id: str) -> None:
        await self._write("DELETE", "/eventsub/subscriptions", {"id": sub_id})

    async def search_categories(self, query: str) -> list[dict]:
        """[{id, name}] in Twitch's order."""
        data = await self._send("GET", "/search/categories", {"query": query})
        return [{"id": r.get("id", ""), "name": r.get("name", "")}
                for r in data.get("data", []) if r.get("id")]

    # -- streams -----------------------------------------------------------------------

    async def streams(self, user_login: str) -> dict | None:
        """Live stream for a login: {title, viewer_count, started_at} or
        None when the channel is offline (user token)."""
        data = await self._get("/streams", {"user_login": user_login})
        rows = data.get("data", [])
        if not rows:
            return None
        row = rows[0]
        return {
            "title": row.get("title") or "",
            "viewer_count": int(row.get("viewer_count") or 0),
            "started_at": row.get("started_at") or "",
        }


# One-click pin = until the stream ends (None); right-click offers the rest.
PIN_LENGTHS: tuple[int | None, ...] = (None, 60, 300, 600, 1800)

_REASONS = {
    403: "you're not allowed to pin in this channel",
    404: "the message is gone",
    409: "it's already pinned",
    429: "too many pins, try again in a moment",
}


@dataclass
class ChatPin:
    message_id: str
    sender_login: str
    sender_name: str
    pinned_by_name: str
    text: str
    emote_ranges: list[tuple[str, int, int]] = field(default_factory=list)
    ends_at: dt.datetime | None = None  # None = until the stream ends


def _parse_time(value) -> dt.datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def pin_from_helix(entry: dict) -> ChatPin | None:
    """One `data[]` entry of Get Pinned Chat Message; None when unusable."""
    if not isinstance(entry, dict) or not entry.get("message_id"):
        return None
    message = entry.get("message")
    message = message if isinstance(message, dict) else {}
    text, ranges = "", []
    for fragment in message.get("fragments") or []:
        if not isinstance(fragment, dict):
            continue
        piece = str(fragment.get("text") or "")
        emote = fragment.get("emote")
        emote = emote if isinstance(emote, dict) else {}
        if fragment.get("type") == "emote" and emote.get("id"):
            ranges.append((str(emote["id"]), len(text), len(text) + len(piece)))
        text += piece
    if not text:
        text = str(message.get("text") or "")
    return ChatPin(
        message_id=str(entry["message_id"]),
        sender_login=str(entry.get("sender_user_login") or ""),
        sender_name=str(entry.get("sender_user_name") or entry.get("sender_user_login") or ""),
        pinned_by_name=str(entry.get("pinned_by_user_name")
                           or entry.get("pinned_by_user_login") or ""),
        text=text,
        emote_ranges=ranges,
        ends_at=_parse_time(entry.get("ends_at")),
    )


def failure_row(action: Literal["pin", "unpin"], status: int | None) -> str:
    reason = _REASONS.get(status) or f"Twitch said {status if status else 'no answer'}"
    return f"Couldn't {action} the message: {reason}."
