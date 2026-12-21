"""The OBS browser source (browser-source capability): starts, stops, moves and
restyles the local server from the settings and feeds it the first Stream tab's
chat. Functions take the MainWindow; the state stays on it (`_overlay`,
`_overlay_bridge`, `_overlay_lock`, `_overlay_status`)."""

from __future__ import annotations

import logging

from ..services.overlay_server import OverlayServer, load_page
from .overlay_bridge import OverlayBridge

log = logging.getLogger(__name__)

OVERLAY_PAGE_KEYS = ("font_family", "font_size", "text_color", "background",
                     "background_fills_source", "outline",
                     "show_platform_icons", "show_badges", "show_emotes",
                     "show_timestamps", "fade_seconds", "max_messages")


async def apply_overlay(win) -> None:
    """Start, stop, move or restyle the browser source from the settings.
    Runs one at a time: startup and a Settings OK can overlap."""
    async with win._overlay_lock:
        await apply_overlay_locked(win)


async def apply_overlay_locked(win) -> None:
    conf = win._settings.get("browser_source") or {}
    if not conf.get("enabled"):
        await win._stop_overlay()
        win._overlay_status = "Off."
        return
    raw_port = conf.get("port", 17830)
    try:
        port = int(raw_port)
        if not 0 <= port <= 65535:
            raise ValueError(port)
    except (TypeError, ValueError):  # a hand-edited settings.json
        await win._stop_overlay()
        win._overlay_status = f"Port {raw_port} can't be used — choose another."
        return
    if win._overlay is not None and port not in (0, win._overlay.port):
        await win._stop_overlay()
    if win._overlay is None:
        try:
            server = OverlayServer(port=port, page=load_page())
            started = await server.start()
        except (OSError, OverflowError) as exc:
            log.warning("browser source could not start: %s", exc)
            started = False
        if not started:
            win._overlay_status = f"Port {port} is in use — choose another."
            return
        win._overlay = server
    win._overlay_status = "Running — add it in OBS as a Browser Source."
    win._overlay.set_limits(max_messages=int(conf.get("max_messages", 50)),
                             fade_seconds=float(conf.get("fade_seconds", 30)))
    win._overlay.set_config({key: conf.get(key) for key in OVERLAY_PAGE_KEYS})
    bind_overlay(win)


async def stop_overlay(win) -> None:
    if win._overlay_bridge is not None:
        win._overlay_bridge.detach()
        win._overlay_bridge = None
    server, win._overlay = win._overlay, None
    if server is not None:
        await server.stop()


def bind_overlay(win) -> None:
    """Feed the first Stream tab's chat to the running browser source."""
    model = win._streamer_tabs[0].view.message_model if win._streamer_tabs else None
    bridge_model = win._overlay_bridge.model if win._overlay_bridge is not None else None
    if win._overlay is None or model is None:
        if win._overlay_bridge is not None:
            win._overlay_bridge.detach()
            win._overlay_bridge = None
        return
    if bridge_model is model:
        return
    if win._overlay_bridge is not None:
        win._overlay_bridge.detach()
    win._overlay_bridge = OverlayBridge(
        model, win._overlay.publish_message, win._overlay.publish_remove)
