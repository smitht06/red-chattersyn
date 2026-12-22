"""Shared test fakes and helpers: in-process IRC and EventSub servers, a fake Helix for
EventSub, a dict secrets store, message builders and waits for asyncio work."""

from __future__ import annotations

import asyncio
import datetime as dt
import itertools
import json

from websockets.asyncio.server import serve

from chattersyn.core import async_tools
from chattersyn.models import Author, Message, Platform, TextRun
from chattersyn.services.twitch.helix import HelixError

# -- waiting for asyncio work ----------------------------------------------------------


async def wait_until(predicate, timeout: float = 2.0) -> bool:
    """Poll `predicate` until it's true (then True); AssertionError after `timeout` s."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.005)
    return True


async def settle(rounds: int = 20) -> None:
    """Yield to the event loop `rounds` times, so ready tasks run until they block."""
    for _ in range(rounds):
        await asyncio.sleep(0)


async def run_tasks(rounds: int = 20) -> None:
    """Wait for every task the app spawned (and the ones those spawn) to finish."""
    for _ in range(rounds):
        pending = async_tools.running()
        if not pending:
            return
        await asyncio.gather(*pending, return_exceptions=True)
        await asyncio.sleep(0)


# -- messages ------------------------------------------------------------------------

T0 = dt.datetime(2026, 10, 16, 9, 5, 7)
_ids = itertools.count(1)


def make_message(text: str = "hello", *, msg_id: str | None = None,
                 platform: Platform = Platform.TWITCH, channel: str = "forsen",
                 name: str | None = "Alice", login: str | None = None, user_id: str = "",
                 color: str | None = None, badges: list | None = None,
                 ts: dt.datetime | None = T0, system: bool = False, **fields) -> Message:
    """A chat message: `name` None leaves out the author, `ts` None means now, `msg_id`
    None a fresh id; `fields` (runs, flags, extra…) go to Message as they are."""
    msg_id = msg_id if msg_id is not None else f"t{next(_ids)}"
    if system:
        return Message.system(platform, channel, text, id=msg_id)
    author = None if name is None else Author(
        name=name, login=name.lower() if login is None else login, user_id=user_id,
        color=color, badges=list(badges or []))
    fields.setdefault("runs", [TextRun(text)])
    return Message(id=msg_id, platform=platform, channel_id=channel,
                   ts=ts or dt.datetime.now(), author=author, plain=text, **fields)


def rows(tab) -> list[Message]:
    """The tab's messages, after adding the queued ones."""
    tab.message_model.flush()
    return tab.message_model.all_messages()


def texts(tab, *, system: bool = False) -> list[str]:
    """The tab's message texts; with `system`, only the system rows'."""
    return [m.plain for m in rows(tab) if m.is_system or not system]


# -- secrets ---------------------------------------------------------------------------


class DictStore:
    """A SecretsStore stand-in on a dict; `deleted` lists the deleted keys in order."""

    def __init__(self, data=None):
        self.data = dict(data or {})
        self.deleted = []

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value):
        self.data[key] = value

    def delete(self, key):
        self.data.pop(key, None)
        self.deleted.append(key)


# -- Twitch IRC --------------------------------------------------------------------------


class FakeIrcServer:
    """An in-process IRC server (plain ws://) that records what clients send."""

    def __init__(self):
        self.received: list[str] = []
        self.connections: list = []
        self.connected = asyncio.Event()
        self._server = None
        self.port: int = 0
        self.url: str = ""

    async def start(self) -> None:
        self._server = await serve(self._handle, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]
        self.url = f"ws://127.0.0.1:{self.port}"

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
        self._server = None

    async def _handle(self, ws) -> None:
        self.connections.append(ws)
        self.connected.set()
        try:
            async for raw in ws:
                self.received.append(str(raw))
        except Exception:
            pass
        finally:
            if ws in self.connections:
                self.connections.remove(ws)

    async def wait_for(self, predicate, timeout: float = 5.0) -> str:
        """First received line matching `predicate`, else TimeoutError."""
        async with asyncio.timeout(timeout):
            while True:
                for line in list(self.received):
                    if predicate(line):
                        return line
                await asyncio.sleep(0.01)

    def count(self, predicate) -> int:
        return sum(1 for line in self.received if predicate(line))

    async def feed(self, line: str) -> None:
        """Send one raw line to every connected client (closed sockets ignored)."""
        await asyncio.gather(
            *(ws.send(line) for ws in list(self.connections)), return_exceptions=True
        )

    async def close_all(self) -> None:
        for ws in list(self.connections):
            await ws.close()
        self.connections.clear()


# -- Twitch EventSub -------------------------------------------------------------------

_meta_ids = itertools.count(1)


def _meta(message_type: str, **extra) -> dict:
    return {"message_id": f"meta-{next(_meta_ids)}", "message_type": message_type,
            "message_timestamp": "2026-12-04T12:00:00.123456789Z", **extra}


class FakeEventSubServer:
    """An in-process EventSub WebSocket server (plain ws://) that sends Twitch's frames."""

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
