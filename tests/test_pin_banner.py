"""pinned-messages 1.2: the pin banner above a tab's chat (PIN-9, 11, 18, 19, 21)."""

import datetime as dt

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QWidget

from chattersyn.models.emote import Emote
from chattersyn.models.message import Author, ImageRun, Message, Platform, TextRun
from chattersyn.services.twitch.pins import ChatPin
from chattersyn.ui.pin_banner import PinBanner

T0 = dt.datetime(2026, 11, 25, 12, 0, tzinfo=dt.UTC)


class Clock:
    def __init__(self):
        self.now = T0

    def __call__(self):
        return self.now


def _pin(seconds=60, text="hi Kappa", ranges=(("25", 3, 8),), name="Bob"):
    return ChatPin(message_id="m1", sender_login=name.lower(), sender_name=name,
                   pinned_by_name="Mod", text=text, emote_ranges=list(ranges),
                   ends_at=None if seconds is None else T0 + dt.timedelta(seconds=seconds))


def _msg(platform=Platform.YOUTUBE, runs=None, color="#ff4500", name="Ann"):
    runs = runs if runs is not None else [TextRun("hello there")]
    return Message(id="y1", platform=platform, channel_id="c", ts=T0,
                   author=Author(name=name, login=name.lower(), color=color), runs=runs,
                   plain="".join(getattr(r, "text", r.alt if isinstance(r, ImageRun) else "")
                                 for r in runs))


_PARENTS = []


def _banner(qapp):
    """Inside a never-shown parent, so showing the banner opens no window."""
    clock = Clock()
    parent = QWidget()
    _PARENTS.append(parent)
    return PinBanner(parent, now=clock), clock


def test_hidden_without_pins(qapp):
    banner, _ = _banner(qapp)
    assert banner.isHidden() and banner.rows() == []


def test_twitch_row_then_local_row(qapp):
    """PIN-9."""
    banner, _ = _banner(qapp)
    banner.set_local_pin(_msg())
    banner.set_twitch_pin(_pin(), None)
    assert [row.kind for row in banner.rows()] == ["twitch", "local"]
    assert not banner.isHidden()


def test_new_local_pin_replaces_the_old(qapp):
    banner, _ = _banner(qapp)
    banner.set_local_pin(_msg(name="Ann"))
    banner.set_local_pin(_msg(name="Cid"))
    assert [row.name_text() for row in banner.rows()] == ["Cid"]


def test_local_close_removes_only_that_row(qapp):
    """PIN-11."""
    banner, _ = _banner(qapp)
    closed, unpins = [], []
    banner.local_closed.connect(lambda: closed.append(True))
    banner.twitch_unpin_requested.connect(unpins.append)
    banner.set_twitch_pin(_pin(), None)
    banner.set_local_pin(_msg())
    banner.rows()[1].close_button.click()
    assert [row.kind for row in banner.rows()] == ["twitch"]
    assert closed == [True] and unpins == []


def test_twitch_close_asks_to_unpin(qapp):
    banner, _ = _banner(qapp)
    unpins = []
    banner.twitch_unpin_requested.connect(unpins.append)
    banner.set_twitch_pin(_pin(), None)
    banner.rows()[0].close_button.click()
    assert unpins == ["m1"]  # the row stays until Twitch accepts (pin controller)


def test_countdown_and_expiry(qapp):
    """PIN-18."""
    banner, clock = _banner(qapp)
    banner.set_twitch_pin(_pin(seconds=60), None)
    assert banner.rows()[0].meta_text() == "pinned by Mod · 1:00 left"
    clock.now = T0 + dt.timedelta(seconds=15)
    banner.tick()
    assert banner.rows()[0].meta_text() == "pinned by Mod · 0:45 left"
    clock.now = T0 + dt.timedelta(seconds=60)
    banner.tick()
    assert banner.rows() == [] and banner.isHidden()
    assert not banner.timer_active()


def test_until_the_stream_ends(qapp):
    banner, _ = _banner(qapp)
    banner.set_twitch_pin(_pin(seconds=None), None)
    assert banner.rows()[0].meta_text() == "pinned by Mod · until the stream ends"
    assert not banner.timer_active()


def test_removing_the_pin_stops_the_timer(qapp):
    banner, _ = _banner(qapp)
    banner.set_twitch_pin(_pin(seconds=600), None)
    assert banner.timer_active()
    banner.set_twitch_pin(None, None)
    assert banner.rows() == [] and not banner.timer_active()


def test_long_message_two_lines_with_ellipsis(qapp):
    """PIN-19."""
    banner, _ = _banner(qapp)
    banner.set_twitch_pin(_pin(text="word " * 200, ranges=()), None)
    row = banner.rows()[0]
    row.relayout(300)
    assert row.line_count() == 2
    assert row.body_plain().endswith("…")


def test_short_message_not_cut(qapp):
    banner, _ = _banner(qapp)
    banner.set_twitch_pin(_pin(text="short", ranges=()), None)
    row = banner.rows()[0]
    row.relayout(300)
    assert row.line_count() == 1 and row.body_plain() == "short"


def test_pin_in_chat_uses_its_colour_and_emotes(qapp):
    """PIN-21: a 7TV emote from the chat row stays an image."""
    banner, _ = _banner(qapp)
    seven = Emote(id="7", name="7tvEmote", provider="7tv", urls={"1x": "https://7tv/1x"})
    chat = _msg(platform=Platform.TWITCH, name="Bob", color="#00ff7f",
                runs=[TextRun("hi "), ImageRun(seven, "7tvEmote")])
    banner.set_twitch_pin(_pin(text="hi 7tvEmote", ranges=()), chat)
    row = banner.rows()[0]
    assert row.name_color() == QColor("#00ff7f")
    assert row.image_count() == 1


def test_pin_not_in_chat_uses_twitch_emotes_and_default_colour(qapp):
    banner, _ = _banner(qapp)
    banner.set_twitch_pin(_pin(), None)
    row = banner.rows()[0]
    assert row.image_count() == 1  # Kappa from the emote range
    assert row.name_color().lightness() > 150  # default, readable on the banner


def test_emote_image_arriving_redraws_the_row(qapp, monkeypatch):
    """Final review I-3: a row built while its emote was loading is rebuilt when
    the image arrives."""
    from chattersyn.core.image_cache import image_cache

    banner, _ = _banner(qapp)
    banner.set_twitch_pin(_pin(), None)
    row = banner.rows()[0]
    url = row._body.doc.emotes[0][0]
    rebuilt = []
    monkeypatch.setattr(row, "relayout", lambda width: rebuilt.append(width))
    image_cache.image_ready.emit("https://unrelated.example/x.png")
    assert rebuilt == []
    image_cache.image_ready.emit(url)
    assert rebuilt


def test_uncoloured_names_are_readable_on_the_dark_banner(qapp):
    """Final review: the banner is always dark, so a name without a colour uses a
    light default, not the (possibly dark) theme text colour."""
    from PySide6.QtGui import QPalette

    banner, _ = _banner(qapp)
    palette = banner.palette()
    palette.setColor(QPalette.ColorRole.Text, QColor("#1e1e1e"))  # the light theme's text
    banner.setPalette(palette)
    banner.set_twitch_pin(_pin(), None)
    banner.set_local_pin(_msg(color=None))
    for row in banner.rows():
        assert row.name_color().lightness() > 150
