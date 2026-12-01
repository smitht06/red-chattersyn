"""Links in messages and titles as written (chat-display): PRF-43..46."""

import datetime as dt
import types

import pytest
from PySide6.QtCore import QSettings

from chattersyn.config.settings import Settings
from chattersyn.core.text import link_runs
from chattersyn.models.emote import Emote
from chattersyn.models.message import Author, ImageRun, Message, Platform, TextRun
from chattersyn.ui import chat_view as chat_view_module
from chattersyn.ui.chat_view import ChatView
from chattersyn.ui.main_window import MainWindow
from chattersyn.ui.tab_header import TabHeader


def _links(runs):
    return [(run.text, run.link) for run in runs if isinstance(run, TextRun) and run.link]


def _text(runs):
    return "".join(run.text if isinstance(run, TextRun) else run.alt for run in runs)


def test_www_link_gets_https():
    """PRF-43 (the link run)."""
    runs = link_runs("go www.example.com now")
    assert _links(runs) == [("www.example.com", "https://www.example.com")]
    assert _text(runs) == "go www.example.com now"


def test_trailing_punctuation_is_plain_text():
    """PRF-44."""
    runs = link_runs("see https://example.com/page, thanks")
    assert _links(runs) == [("https://example.com/page", "https://example.com/page")]
    assert _text(runs) == "see https://example.com/page, thanks"
    for text in ("https://example.com/a?b=1!", "www.example.com.", "https://example.com/x)."):
        (_, link), = _links(link_runs(text))
        assert link[-1] not in ".,!?;:)]}>\"'"


def test_plain_text_has_no_links():
    assert _links(link_runs("no links here, just www and http")) == []


def test_clicking_a_www_link_opens_https(qapp, monkeypatch):
    """PRF-43 (the click)."""
    opened = []
    monkeypatch.setattr(chat_view_module, "QDesktopServices",
                        types.SimpleNamespace(openUrl=lambda url: opened.append(url.toString())))
    view = ChatView(Settings({}))
    (_, link), = _links(link_runs("www.example.com"))
    view._activate_link(link)
    view._activate_link("javascript:alert(1)")
    view._activate_link("file:///etc/passwd")
    assert opened == ["https://www.example.com"]
    view.deleteLater()


@pytest.fixture
async def win(qapp, tmp_path):
    w = MainWindow(Settings({}), demo=True,
                   qsettings=QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    for feed in list(w._feeds):
        feed.stop()
    w._feeds.clear()
    yield w
    w.close()


def _youtube(text):
    return Message(id="y1", platform=Platform.YOUTUBE, channel_id="lc", ts=dt.datetime.now(),
                   author=Author("Ann", login="ann"), runs=[TextRun(text)], plain=text)


async def test_youtube_link_is_clickable(win):
    """PRF-45."""
    msg = _youtube("look https://example.com")
    win._render_youtube_emotes(msg, "")
    assert _links(msg.runs) == [("https://example.com", "https://example.com")]


async def test_youtube_emote_and_link_both_render(win):
    """Review Focus 5: the emote stays an image and the link becomes a link."""
    kappa = Emote("k1", "Kappa", "twitch", {"1x": "https://x/k.png"})

    class Registry:
        def split_emote_text(self, text, channel=None):
            return [("Kappa", kappa), (" https://example.com", None)]

    win._twitch = types.SimpleNamespace(registry=Registry())
    msg = _youtube("Kappa https://example.com")
    win._render_youtube_emotes(msg, "")
    assert any(isinstance(run, ImageRun) for run in msg.runs)
    assert _links(msg.runs) == [("https://example.com", "https://example.com")]


def test_title_shows_as_written(qapp):
    """PRF-46."""
    header = TabHeader(Settings({}), "chan", "")
    header.set_youtube("Q&A <3 <b>tonight</b>")
    text = header._youtube_label.text()
    assert "Q&amp;A &lt;3 &lt;b&gt;tonight&lt;/b&gt;" in text
    assert "<b>tonight</b>" not in text
    header.set_twitch("a<b>c")
    assert "a&lt;b&gt;c" in header._twitch_label.text()
    header.deleteLater()
