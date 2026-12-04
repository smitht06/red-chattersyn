"""In-process Twitch EventSub WebSocket server (plain ws://) for EventSubClient tests,
plus a fake Helix that records subscription calls."""

from __future__ import annotations

import asyncio
import itertools
import json

from websockets.asyncio.server import serve

from chattersyn.services.twitch.helix import HelixError

_ids = itertools.count(1)


def _meta(message_type: str, **extra) -> dict:
    return {"message_id": f"meta-{next(_ids)}", "message_type": message_type,
            "message_timestamp": "2026-12-04T12:00:00.123456789Z", **extra}


class FakeEventSubServer:
    def __init__(self):
        self.connections: list = []  # open sockets, oldest first
        self.paths: list[str] = []  # request path of every connection, in order
        self._server = None
        self.url = ""

    async def start(self) -> None:
        self._server = await serve(self._handle, "127.0.0.1", 0)
        port = self._server.sockets[0].getsockname()[1]
        self.url = f"ws://127.0.0.1:{port}/ws"

    async def stop(self) -> None:
        await self.close_all()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
        self._server = None

    async def _handle(self, ws) -> None:
        self.connections.append(ws)
        self.paths.append(ws.request.path)
        try:
            async for _ in ws:
                pass  # clients must not send anything
        except Exception:
            pass
        finally:
            if ws in self.connections:
                self.connections.remove(ws)

    async def wait_connections(self, n: int, timeout: float = 5.0) -> None:
        async with asyncio.timeout(timeout):
            while len(self.connections) < n:
                await asyncio.sleep(0.01)

    async def send(self, frame: dict, index: int = -1) -> None:
        await self.connections[index].send(json.dumps(frame))

    async def welcome(self, session_id: str, keepalive: int = 10, index: int = -1) -> None:
        await self.send({"metadata": _meta("session_welcome"), "payload": {"session": {
            "id": session_id, "status": "connected", "connected_at": "2026-12-04T12:00:00Z",
            "keepalive_timeout_seconds": keepalive, "reconnect_url": None}}}, index)

    async def keepalive(self, index: int = -1) -> None:
        await self.send({"metadata": _meta("session_keepalive"), "payload": {}}, index)

    async def notify(self, sub_type: str, event: dict, message_id: str, index: int = -1) -> None:
        meta = _meta("notification", subscription_type=sub_type, subscription_version="1")
        meta["message_id"] = message_id
        await self.send({"metadata": meta, "payload": {
            "subscription": {"id": "sub-x", "type": sub_type, "version": "1",
                             "status": "enabled", "condition": {}},
            "event": event}}, index)

    async def reconnect(self, url: str, index: int = -1) -> None:
        await self.send({"metadata": _meta("session_reconnect"), "payload": {"session": {
            "id": "old", "status": "reconnecting", "keepalive_timeout_seconds": None,
            "reconnect_url": url}}}, index)

    async def revoke(self, sub_type: str, status: str, sub_id: str, condition: dict,
                     index: int = -1) -> None:
        meta = _meta("revocation", subscription_type=sub_type, subscription_version="2")
        await self.send({"metadata": meta, "payload": {"subscription": {
            "id": sub_id, "status": status, "type": sub_type, "version": "2",
            "condition": condition}}}, index)

    async def close_all(self, code: int = 1000, reason: str = "") -> None:
        """Close every socket; code 4003 is Twitch's "connection unused" (no
        subscription within 10 s of the welcome)."""
        for ws in list(self.connections):
            await ws.close(code, reason)
        self.connections.clear()


class FakeHelix:
    """Records user lookups and subscription calls. `refuse` maps a subscription
    type to (message, status) to raise on create; `error` is raised by every call
    (a network failure); `closed` makes every call raise like a closed httpx
    client. A second create of the same type+condition on one session gets 409,
    as on Twitch."""

    def __init__(self, ids: dict[str, str] | None = None,
                 refuse: dict[str, tuple[str, int]] | None = None):
        self.ids = dict(ids or {})
        self.refuse = dict(refuse or {})
        self.error: Exception | None = None
        self.closed = False
        self.calls: list[tuple] = []
        self._n = 0
        self._active: dict[str, tuple] = {}  # sub id -> (type, condition, session)

    def _check(self) -> None:
        if self.closed:
            raise RuntimeError("Cannot send a request, as the client has been closed.")
        if self.error is not None:
            raise self.error

    async def user_by_login(self, login: str) -> dict | None:
        self.calls.append(("user", login))
        await asyncio.sleep(0)
        self._check()
        uid = self.ids.get(login)
        return {"id": uid, "login": login} if uid else None

    async def create_eventsub_subscription(self, type_: str, version: str, condition: dict,
                                           session_id: str) -> dict:
        self.calls.append(("create", type_, version, dict(condition), session_id))
        await asyncio.sleep(0)
        self._check()
        if type_ in self.refuse:
            message, status = self.refuse[type_]
            raise HelixError(message, status=status)
        key = (type_, tuple(sorted(condition.items())), session_id)
        if key in self._active.values():
            raise HelixError("subscription already exists", status=409)
        self._n += 1
        sub_id = f"sub-{self._n}"
        self._active[sub_id] = key
        return {"id": sub_id, "type": type_, "version": version}

    async def delete_eventsub_subscription(self, sub_id: str) -> None:
        self.calls.append(("delete", sub_id))
        self._check()
        self._active.pop(sub_id, None)

    def creates(self) -> list[tuple]:
        return [c for c in self.calls if c[0] == "create"]
