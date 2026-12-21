"""What the dashboard controllers share (twitch-dashboard and youtube-dashboard
capabilities): the panel, the shown channel and the Helix client. Its own module
so dashboard_controller, dashboard_actions and youtube_dashboard_controller can
all use it without importing each other."""

from __future__ import annotations

from .tab import Tab


def panel(win):
    return win._dashboard_host.panel


def helix(win):
    twitch = getattr(win, "_twitch", None)
    return getattr(twitch, "helix", None) if twitch is not None else None


def has_account(win) -> bool:
    return getattr(getattr(win, "_twitch", None), "tokens", None) is not None


def shown_channel(win) -> str:
    """The Twitch channel of the current tab ("" for none)."""
    widget = win._notebook.currentWidget()
    return (widget.twitch_channel or "") if isinstance(widget, Tab) else ""


def current(win, channel: str) -> bool:
    """True while `channel` is still what the panel shows, panel visible."""
    return (bool(channel) and win._dashboard_host.shown and shown_channel(win) == channel
            and has_account(win))


def reason(exc: BaseException) -> str:
    return (str(exc).splitlines() or [""])[0].strip() or type(exc).__name__


def access(win) -> dict:
    """What the account may do with each control in the shown channel ({} before
    the dashboard has state)."""
    state = getattr(win, "_dashboard", None)
    return state.access if state is not None else {}
