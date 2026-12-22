"""The OBS browser source: OverlayController starts, stops, moves and restyles the
local server from the settings, and OverlayBridge feeds it the first Stream tab's
chat."""

from __future__ import annotations

import asyncio
import collections
import contextlib
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QModelIndex, QObject

from ..models import Message, MessageFlags
from ..services.overlay import OverlayServer, load_page, message_to_event
from .message_model import MessageModel

if TYPE_CHECKING:
    from .main_window import MainWindow

log = logging.getLogger(__name__)

PAGE_KEYS = ("font_family", "font_size", "text_color", "background",
             "background_fills_source", "outline",
             "show_platform_icons", "show_badges", "show_emotes",
             "show_timestamps", "fade_seconds", "max_messages")
REMEMBER = 400  # rows whose page id is kept (the page shows at most 200)


class OverlayController(QObject):
    """The browser source of Settings → Browser Sources. A child of the window."""

    def __init__(self, win: MainWindow):
        super().__init__(win)
        self._win = win
        self.server: OverlayServer | None = None
        self.bridge: OverlayBridge | None = None
        self.status = "Off."
        self.lock = asyncio.Lock()  # one start/stop/restyle at a time

    async def apply(self) -> None:
        """Start, stop, move or restyle the source from the settings. One at a time:
        startup and a Settings OK can overlap."""
        async with self.lock:
            await self._apply_locked()

    async def _apply_locked(self) -> None:
        conf = self._win.settings.get("browser_source") or {}
        if not conf.get("enabled"):
            await self._stop()
            self.status = "Off."
            return
        raw_port = conf.get("port", 17830)
        try:
            port = int(raw_port)
            if not 0 <= port <= 65535:
                raise ValueError(port)
        except (TypeError, ValueError):  # a hand-edited settings.json
            await self._stop()
            self.status = f"Port {raw_port} can't be used — choose another."
            return
        if self.server is not None and port not in (0, self.server.port):
            await self._stop()
        if self.server is None:
            try:
                server = OverlayServer(port=port, page=load_page())
                started = await server.start()
            except (OSError, OverflowError) as exc:
                log.warning("browser source could not start: %s", exc)
                started = False
            if not started:
                self.status = f"Port {port} is in use — choose another."
                return
            self.server = server
        self.status = "Running — add it in OBS as a Browser Source."
        self.server.set_limits(max_messages=int(conf.get("max_messages", 50)),
                               fade_seconds=float(conf.get("fade_seconds", 30)))
        self.server.set_config({key: conf.get(key) for key in PAGE_KEYS})
        self.bind()

    async def stop(self) -> None:
        """Stop the source at quit; waits for an apply still running, so it can't
        start the server again."""
        async with self.lock:
            await self._stop()

    async def _stop(self) -> None:
        if self.bridge is not None:
            self.bridge.detach()
            self.bridge = None
        server, self.server = self.server, None
        if server is not None:
            await server.stop()

    def bind(self) -> None:
        """Feed the first Stream tab's chat to the running source."""
        streamer_tabs = self._win.notebook.streamer_tabs
        model = streamer_tabs[0].view.message_model if streamer_tabs else None
        if self.server is None or model is None:
            if self.bridge is not None:
                self.bridge.detach()
                self.bridge = None
            return
        if self.bridge is not None and self.bridge.model is model:
            return
        if self.bridge is not None:
            self.bridge.detach()
        self.bridge = OverlayBridge(model, self.server.publish_message, self.server.publish_remove)


class OverlayBridge:
    """Publishes one tab's rows as the model inserts them, own rows included. A row
    turning DELETED or DISABLED leaves the page by the id the page knows (own rows get
    their real id later, so ids are kept per row object) and never comes back."""

    def __init__(self, model: MessageModel,
                 publish_message: Callable[[dict], None],
                 publish_remove: Callable[[list[str]], None]):
        self.model = model
        self._publish_message = publish_message
        self._publish_remove = publish_remove
        # id(Message) -> (the Message, its id on the page); the object is kept
        # so id() can't be reused while the entry lives.
        self._shown: collections.OrderedDict[int, tuple[Message, str]] = collections.OrderedDict()
        model.rowsInserted.connect(self._on_rows_inserted)
        model.dataChanged.connect(self._on_data_changed)

    def detach(self) -> None:
        """Stop following the model."""
        for signal, slot in ((self.model.rowsInserted, self._on_rows_inserted),
                             (self.model.dataChanged, self._on_data_changed)):
            with contextlib.suppress(RuntimeError, TypeError):
                signal.disconnect(slot)
        self._shown.clear()

    def forget(self, messages: list[Message]) -> None:
        """Take `messages` (an ignored person's rows, removed from the model) off
        the page."""
        gone = []
        for msg in messages:
            entry = self._shown.pop(id(msg), None)
            if entry is not None and entry[0] is msg:
                gone.append(entry[1])
        if gone:
            self._publish_remove(gone)

    def _on_rows_inserted(self, parent: QModelIndex, first: int, last: int) -> None:
        for row in range(first, last + 1):
            msg = self.model.message_at(row)
            if msg is None:
                continue
            event = message_to_event(msg)
            if event is None:
                continue
            self._shown[id(msg)] = (msg, event["id"])
            while len(self._shown) > REMEMBER:
                self._shown.popitem(last=False)
            self._publish_message(event)

    def _on_data_changed(self, top: QModelIndex, bottom: QModelIndex, roles=None) -> None:
        gone: list[str] = []
        for row in range(top.row(), bottom.row() + 1):
            msg = self.model.message_at(row)
            if msg is None or not msg.flags & (MessageFlags.DELETED | MessageFlags.DISABLED):
                continue
            entry = self._shown.pop(id(msg), None)
            if entry is not None and entry[0] is msg:
                gone.append(entry[1])
        if gone:
            self._publish_remove(gone)
