"""Tab: one merged chat feed (Twitch channel + YouTube stream pair) with a
shared input bar whose messages post to both chats."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..config import Settings
from ..models import Message, Platform
from .chat_view import ChatView
from .input_widget import InputWidget
from .message_model import MessageModel, PlatformProxyModel
from .notices import WelcomePanel
from .pin_banner import PinBanner
from .tab_header import TabHeader


def format_stream_status(title: str, viewers: int, started_at: str) -> str:
    """'Title · 1,234 viewers · up 1:02:03' (missing parts are dropped)."""
    parts: list[str] = []
    if title:
        parts.append(title)
    if viewers:
        parts.append(f"{viewers:,} viewers")
    if started_at:
        try:
            started = dt.datetime.fromisoformat(started_at.replace("Z", "+00:00"))
            total = int((dt.datetime.now(dt.UTC) - started).total_seconds())
            if total >= 0:
                hours, rem = divmod(total, 3600)
                minutes, seconds = divmod(rem, 60)
                parts.append(f"up {hours}:{minutes:02d}:{seconds:02d}")
        except ValueError:
            pass  # malformed started_at: no uptime part
    return " · ".join(parts) or "live"


class Tab(QWidget):
    """One chat tab: a Twitch channel and/or a YouTube stream, its header, views and banners."""
    usercard_requested = Signal(object, str)  # Message, login
    reply_requested = Signal(object)          # Message
    search_requested = Signal(str, bool)      # selection, all_tabs
    reply_cancelled = Signal()
    offer_accept = Signal()  # user clicked "Send to X only"
    offer_edit = Signal()    # user clicked "Edit" on a blocked send
    delete_requested = Signal(object)           # Message
    pin_requested = Signal(object, object)      # Message, duration (see ChatView)
    twitch_unpin_requested = Signal(str)        # pinned message id (banner ×)
    internal_link_activated = Signal(str)       # chattersyn: link in a chat row

    def __init__(self, settings: Settings, twitch_channel: str = "", youtube_title: str = "", parent=None):
        super().__init__(parent)
        self._settings = settings
        self.tab_key = uuid.uuid4().hex  # watch/send routing key
        self.twitch_channel = twitch_channel
        self.youtube_title = youtube_title
        self.youtube_target = ""        # video URL/id or @handle being watched
        self.youtube_live_chat_id = ""  # set once resolution succeeds
        self.youtube_video_id = ""
        self.youtube_channel_id = ""    # the stream's channel (moderation owner check)
        self.send_handler: Callable[[str], None] | None = None
        # Per-platform streamer-bar parts; the header status label shows
        # both joined with " · " (see set_*_status).
        self._twitch_status = ""
        self._youtube_status = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.header = TabHeader(settings, twitch_channel, youtube_title)
        self.input = InputWidget(settings)

        # One canonical model feeds every view: the merged view reads it
        # directly, the side-by-side panes read platform-filtered proxies over
        # it, so mutations (delete/flag/clear) reflect in all three at once.
        self._model = MessageModel(settings.get("scrollback", 1000), self)
        self.view = ChatView(settings, model=self._model)
        self._twitch_view = ChatView(
            settings, model=PlatformProxyModel(Platform.TWITCH, self._model))
        self._youtube_view = ChatView(
            settings, model=PlatformProxyModel(Platform.YOUTUBE, self._model))

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self._twitch_view)
        splitter.addWidget(self._youtube_view)
        splitter.setSizes([1, 1])

        self._stack = QStackedWidget(self)
        self._stack.addWidget(self.view)      # index 0 — merged
        self._stack.addWidget(splitter)       # index 1 — side by side
        # index 2 — the welcome panel (no account connected, no chat yet)
        self.welcome = WelcomePanel(self)
        self._stack.addWidget(self.welcome)
        self._welcome_wanted = False
        self._has_chat = False
        self._side_by_side = False

        self._flush_timer = QTimer(self)
        self._flush_timer.setInterval(100)
        self._flush_timer.timeout.connect(self._flush)

        self._offer_banner = QFrame(self)
        self._offer_banner.setStyleSheet(
            "QFrame { background: #3a2a1e; border-top: 1px solid #5a4030; }"
            "QLabel { color: #e8c9a0; font-size: 9pt; }")
        offer_layout = QHBoxLayout(self._offer_banner)
        offer_layout.setContentsMargins(10, 4, 10, 4)
        self._offer_label = QLabel("", self._offer_banner)
        accept = QPushButton("Send", self._offer_banner)  # show_offer sets the real label
        accept.clicked.connect(self.offer_accept)
        edit = QPushButton("Edit", self._offer_banner)
        edit.clicked.connect(self.offer_edit)
        offer_layout.addWidget(self._offer_label, 1)
        offer_layout.addWidget(accept)
        offer_layout.addWidget(edit)
        self._offer_button = accept
        self._offer_banner.hide()

        self._reply_banner = QFrame(self)
        self._reply_banner.setStyleSheet(
            "QFrame { background: #23233a; border-top: 1px solid #3a3a5a; }"
            "QLabel { color: #b0a8e8; font-size: 9pt; }")
        reply_layout = QHBoxLayout(self._reply_banner)
        reply_layout.setContentsMargins(10, 4, 10, 4)
        self._reply_label = QLabel("", self._reply_banner)
        cancel_reply = QPushButton("✕", self._reply_banner)
        cancel_reply.setToolTip("Cancel reply")
        cancel_reply.setAccessibleName("Cancel reply")
        cancel_reply.setStyleSheet(
            "QPushButton { background: transparent; color: #b0a8e8; border: none;"
            " font-size: 9pt; }")
        cancel_reply.clicked.connect(self._on_reply_cancelled)
        reply_layout.addWidget(self._reply_label, 1)
        reply_layout.addWidget(cancel_reply)
        self._reply_banner.hide()
        self._reply_parent: tuple[str, str] | None = None  # (msg id, lowercase login)
        self._reply_prefix = ""  # "@Name " currently in the input, if any

        # Pins above the chat: the channel's Twitch pin, then a local pin.
        self.pin_banner = PinBanner(self)
        self.pin_banner.twitch_unpin_requested.connect(self.twitch_unpin_requested)

        layout.addWidget(self.header)
        layout.addWidget(self.pin_banner)
        layout.addWidget(self._stack, 1)
        layout.addWidget(self._offer_banner)
        layout.addWidget(self._reply_banner)
        layout.addWidget(self.input)

        self.input.send_clicked.connect(self._on_send)
        for view in self._all_views():
            self._connect_view(view)

    # -- API ----------------------------------------------------------------------

    def set_send_handler(self, handler: Callable[[str], None]) -> None:
        """Set the function that sends what the user types in this tab."""
        self.send_handler = handler

    def add_message(self, msg: Message) -> None:
        """Queue a message; the rows appear at the next batch."""
        if not self._has_chat and not msg.is_system:
            self._has_chat = True  # the first chat message replaces the welcome panel
            self._show_page()
        self._model.add(msg)
        if not self._flush_timer.isActive():
            self._flush_timer.start()

    def system_channel(self, platform: Platform) -> str:
        """The channel this tab's system rows for `platform` belong to."""
        if platform is Platform.TWITCH:
            return self.twitch_channel
        return self.youtube_live_chat_id or self.youtube_video_id or ""

    def twitch_note(self, text: str) -> None:
        """A Twitch system row in this tab."""
        self.add_message(Message.system(
            Platform.TWITCH, self.system_channel(Platform.TWITCH), text))


    @property
    def message_model(self) -> MessageModel:
        """The tab's model, shared by its views."""
        return self._model

    def set_side_by_side(self, enabled: bool) -> None:
        """Swap between the merged view and the Twitch | YouTube splitter."""
        self._side_by_side = bool(enabled)
        self._show_page()
        self.header.set_side_by_side(enabled)

    def side_by_side(self) -> bool:
        """Whether Twitch and YouTube show in two panes."""
        return self._side_by_side

    def set_welcome(self, visible: bool) -> None:
        """Show the welcome panel instead of the rows (until chat arrives)."""
        self._welcome_wanted = bool(visible)
        self._show_page()

    def welcome_visible(self) -> bool:
        """Whether the welcome panel shows instead of the chat."""
        return self._stack.currentWidget() is self.welcome

    def has_chat(self) -> bool:
        """Whether a chat message (not a system row) has arrived."""
        return self._has_chat

    def _show_page(self) -> None:
        if self._welcome_wanted and not self._has_chat:
            self._stack.setCurrentWidget(self.welcome)
        else:
            self._stack.setCurrentIndex(1 if self._side_by_side else 0)

    def set_twitch(self, channel: str, live: bool = False) -> None:
        """Set the Twitch channel and its live state."""
        self.twitch_channel = channel
        self.header.set_twitch(channel, live)

    def set_youtube(self, title: str, live: bool = False) -> None:
        """Set the YouTube stream title and its live state."""
        self.youtube_title = title
        self.header.set_youtube(title, live)

    def show_local_pin(self, msg: Message | None) -> None:
        """A pin only this user sees (None removes it)."""
        self.pin_banner.set_local_pin(msg)

    def set_twitch_status(self, text: str) -> None:
        """Live-poll status ("Title · 1,234 viewers · up 1:02:03" / offline)."""
        self._twitch_status = text
        self._compose_status()

    def set_youtube_status(self, text: str) -> None:
        """Watch-state status (live stats, upcoming/offline/ended, quota…)."""
        self._youtube_status = text
        self._compose_status()

    def _compose_status(self) -> None:
        parts = [part for part in (self._twitch_status, self._youtube_status) if part]
        self.header.set_status(" · ".join(parts))

    def refresh_visuals(self) -> None:
        """Redraw every view (theme, scale or settings changed)."""
        for view in self._all_views():
            view.refresh_visuals()

    def scroll_to_message(self, msg_id: str) -> None:
        """Center a message in whichever pane holds it (search "Go to message")."""
        for view in self._all_views():
            view.scroll_to_message(msg_id)

    # -- internal ------------------------------------------------------------------

    def set_chat_pin_mode(self, fn) -> None:
        """`fn(msg)` -> "real" / "local" / None, for every pane's pin button."""
        for view in self._all_views():
            view.set_chat_pin_mode(fn)

    def _all_views(self) -> list[ChatView]:
        return [self.view, self._twitch_view, self._youtube_view]

    def _connect_view(self, view: ChatView) -> None:
        view.usercard_requested.connect(self.usercard_requested)
        view.reply_requested.connect(self.reply_requested)
        view.search_requested.connect(self.search_requested)
        view.delete_requested.connect(self.delete_requested)
        view.pin_requested.connect(self.pin_requested)
        view.internal_link_activated.connect(self.internal_link_activated)

    def _flush(self) -> None:
        self._model.flush()
        for view in self._all_views():
            view.scroll_to_bottom_if_pinned()
        if not self._model._pending:
            self._flush_timer.stop()

    def show_offer(self, detail: str, accept_label: str) -> None:
        """Blocked-send banner: '… — [Send to Twitch only] [Edit]'."""
        self._offer_label.setText(detail)
        self._offer_button.setText(accept_label)
        self._offer_banner.show()

    def hide_offer(self) -> None:
        """Hide the "Send to X only" banner."""
        self._offer_banner.hide()

    def show_reply(self, parent_id: str, parent_login: str, display_name: str) -> None:
        """Twitch reply banner: stores the parent and puts '@Name ' into the
        input (replacing a previous mention if one is still there)."""
        prefix = f"@{display_name} "
        text = self.input.text()
        if self._reply_prefix and text.startswith(self._reply_prefix):
            self.input.set_text(prefix + text[len(self._reply_prefix):])
            self.input.set_cursor_position(len(prefix))
        else:
            self.input.insert_mention(display_name)
        self._reply_parent = (parent_id, parent_login)
        self._reply_prefix = prefix
        self._reply_label.setText(f"Replying to {prefix.strip()}")
        self._reply_banner.show()

    def hide_reply(self, *, remove_prefix: bool = False) -> None:
        """Clear reply state; cancel also strips the mention from the input."""
        if remove_prefix and self._reply_prefix:
            text = self.input.text()
            if text.startswith(self._reply_prefix):
                self.input.set_text(text[len(self._reply_prefix):])
        self._reply_parent = None
        self._reply_prefix = ""
        self._reply_banner.hide()

    def reply_prefix(self) -> str:
        """The '@Name ' prefix currently in the input ("" when not replying) —
        autocomplete ignores it for first-word detection."""
        return self._reply_prefix

    def consume_reply_prefix(self, text: str) -> tuple[str, str, str] | None:
        """If the banner is up and `text` still carries its '@Name ' prefix,
        strip it and return (rest, parent_id, parent_login) — the send goes
        out as a reply. The user editing the prefix away means a plain send."""
        if self._reply_parent is None or not self._reply_prefix:
            return None
        if not text.startswith(self._reply_prefix):
            return None
        rest = text[len(self._reply_prefix):]
        parent_id, parent_login = self._reply_parent
        self._reply_parent = None
        self._reply_prefix = ""
        self._reply_banner.hide()
        return rest, parent_id, parent_login

    def _on_reply_cancelled(self) -> None:
        self.hide_reply(remove_prefix=True)
        self.reply_cancelled.emit()

    def _on_send(self, text: str) -> None:
        if self.send_handler is not None:
            self.send_handler(text)
