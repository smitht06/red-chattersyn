"""ui.input_widget: the autocomplete popup and completion in the input."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from chattersyn.config import Settings
from chattersyn.models import Emote
from chattersyn.services.autocomplete import CompletionCandidate, build_candidates
from chattersyn.services.emojis import EmojiEntry
from chattersyn.ui.input_widget import MAX_VISIBLE_ROWS, ROW_HEIGHT, AutoCompletePopup, InputWidget

# -- AutoCompletePopup: candidate model, selection reset/wrap, height cap and ------------
# Escape. (Visibility-gated keyboard flows are covered with InputWidget.)


def _candidates(n):
    return [CompletionCandidate(name=f"c{i}", insert=f"c{i} ") for i in range(n)]


def test_set_candidates_resets_selection_and_range(qapp):
    popup = AutoCompletePopup()
    popup.set_candidates(_candidates(3), 0, 4)
    assert popup.replace_range() == (0, 4)
    assert popup.current().name == "c0"
    popup.move_selection(2)
    assert popup.current().name == "c2"
    popup.set_candidates(_candidates(2), 2, 5)  # every keystroke resets to row 0
    assert popup.replace_range() == (2, 5)
    assert popup.current().name == "c0"


def test_move_selection_wraps_around(qapp):
    popup = AutoCompletePopup()
    popup.set_candidates(_candidates(3), 0, 1)
    popup.move_selection(-1)
    assert popup.current().name == "c2"
    popup.move_selection(1)
    assert popup.current().name == "c0"
    popup.move_selection(2)
    assert popup.current().name == "c2"


def test_empty_popup_has_no_current(qapp):
    popup = AutoCompletePopup()
    popup.set_candidates([], 0, 0)
    assert popup.current() is None
    popup.move_selection(1)  # no-op, must not raise


def test_height_caps_at_max_visible_rows(qapp):
    popup = AutoCompletePopup()
    popup.set_candidates(_candidates(25), 0, 3)
    assert popup._view.height() == MAX_VISIBLE_ROWS * ROW_HEIGHT + 4
    popup.set_candidates(_candidates(3), 0, 3)
    assert popup._view.height() == 3 * ROW_HEIGHT + 4


def test_escape_closes_and_emits_closed(qapp):
    popup = AutoCompletePopup()
    closed = []
    popup.closed.connect(lambda: closed.append(True))
    QTest.keyClick(popup, Qt.Key.Key_Escape)
    assert closed == [True]


# -- InputWidget completion: emote button, cursor insertion, Tab cycling and -------------
# the popup flows (appear, accept on Enter/Tab, Up/Down, Escape, auto-close).
#
# The popup never actually shows here — a test double with fake visibility
# stands in for AutoCompletePopup (the suite never opens real windows), so the
# visibility-gated eventFilter paths run exactly as in production.


class _FakePopup(AutoCompletePopup):
    """Same widget, but visibility is a flag instead of a real window."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._shown = False

    def show_above(self, anchor):
        self._shown = True

    def isVisible(self):
        return self._shown

    def close(self):
        self._shown = False
        super().close()


def _emote(name):
    return Emote(id=name, name=name, provider="7tv")


def _make_input(monkeypatch, *, users=("forsen",), emotes=(), commands=("/ban",), emojis=()):
    monkeypatch.setattr("chattersyn.ui.input_widget.AutoCompletePopup", _FakePopup)
    widget = InputWidget(Settings())

    def source(text, cursor):
        return build_candidates(
            text, cursor, users=list(users), emotes=list(emotes),
            commands=list(commands), emojis=emojis)

    widget.set_completion_source(source)
    return widget


def _send_spy(widget):
    sent = []
    widget.send_clicked.connect(sent.append)
    return sent


# -- emote button + insertion -------------------------------------------------------------


def test_emote_button_emits_signal(qapp):
    widget = InputWidget(Settings())
    requests = []
    widget.emote_picker_requested.connect(lambda: requests.append(True))
    widget._emote_button.click()
    assert requests == [True]


def test_emote_button_is_a_colourless_icon(qapp):
    """User request: no colour emoji on the emote button, just a plain icon."""
    from PySide6.QtGui import QColor

    widget = InputWidget(Settings())
    button = widget._emote_button
    assert button.text() == "" and not button.icon().isNull()
    image = button.icon().pixmap(32, 32).toImage()
    for x in range(image.width()):
        for y in range(image.height()):
            colour = QColor(image.pixel(x, y))
            if image.pixelColor(x, y).alpha():
                assert colour.red() == colour.green() == colour.blue(), (x, y)


def test_insert_text_at_cursor(qapp):
    widget = InputWidget(Settings())
    widget.set_text("ab")
    widget.set_cursor_position(1)
    widget.insert_text("X")
    assert widget.text() == "aXb"
    assert widget._edit.cursorPosition() == 2


def test_insert_mention_at_cursor(qapp):
    widget = InputWidget(Settings())
    widget.set_text("")
    widget.insert_mention("Forsen")
    assert widget.text() == "@Forsen "


# -- Tab cycling -------------------------------------------------------------------------


def test_tab_completes_word_of_two_plus_chars(qapp, monkeypatch):
    widget = _make_input(monkeypatch, emotes=[_emote("KEKW"), _emote("KEKWait")])
    widget.set_text("ke")
    QTest.keyClick(widget._edit, Qt.Key.Key_Tab)
    assert widget.text() == "KEKW "
    assert widget._edit.cursorPosition() == 5


def test_tab_cycles_on_repeat_without_text_change(qapp, monkeypatch):
    widget = _make_input(monkeypatch, emotes=[_emote("KEKW"), _emote("KEKWait")])
    widget.set_text("ke")
    assert widget._cycle_tab()          # -> "KEKW ", cursor after it
    widget.set_cursor_position(2)       # back inside the completed word, no text change
    assert widget._cycle_tab()          # next candidate
    assert widget.text() == "KEKWait "


def test_tab_needs_two_char_word(qapp, monkeypatch):
    widget = _make_input(monkeypatch, emotes=[_emote("KEKW")])
    widget.set_text("k")
    QTest.keyClick(widget._edit, Qt.Key.Key_Tab)
    assert widget.text() == "k"


def test_no_source_completion_inert(qapp):
    widget = InputWidget(Settings())
    widget.set_text("@fo")
    assert widget._completion_popup is None
    QTest.keyClick(widget._edit, Qt.Key.Key_Tab)
    assert widget.text() == "@fo"


# -- popup flows ---------------------------------------------------------------------------


def test_popup_appears_for_at_mention(qapp, monkeypatch):
    widget = _make_input(monkeypatch, users=("forsen",))
    widget.set_text("@fo")
    popup = widget._completion_popup
    assert isinstance(popup, _FakePopup) and popup._shown
    assert popup.replace_range() == (0, 3)
    assert popup.current().name == "forsen"


def test_enter_accepts_popup_without_submitting(qapp, monkeypatch):
    widget = _make_input(monkeypatch, users=("forsen",))
    sent = _send_spy(widget)
    widget.set_text("@fo")
    QTest.keyClick(widget._edit, Qt.Key.Key_Return)
    assert widget.text() == "@forsen "
    assert widget._edit.cursorPosition() == 8
    assert sent == []
    assert widget._completion_popup is None  # accepted -> closed


def test_tab_accepts_popup(qapp, monkeypatch):
    widget = _make_input(monkeypatch, users=("forsen",))
    widget.set_text("@fo")
    QTest.keyClick(widget._edit, Qt.Key.Key_Tab)
    assert widget.text() == "@forsen "


def test_up_down_move_popup_selection(qapp, monkeypatch):
    widget = _make_input(monkeypatch, users=("forsen", "foobar"))
    widget.set_text("@fo")
    QTest.keyClick(widget._edit, Qt.Key.Key_Down)
    assert widget._completion_popup.current().name == "foobar"
    QTest.keyClick(widget._edit, Qt.Key.Key_Up)
    assert widget._completion_popup.current().name == "forsen"


def test_escape_closes_popup_without_change(qapp, monkeypatch):
    widget = _make_input(monkeypatch, users=("forsen",))
    widget.set_text("@fo")
    QTest.keyClick(widget._edit, Qt.Key.Key_Escape)
    assert widget._completion_popup is None
    assert widget.text() == "@fo"


def test_popup_auto_closes_when_context_ends(qapp, monkeypatch):
    widget = _make_input(monkeypatch, users=("forsen",))
    widget.set_text("@fo")
    assert widget._completion_popup is not None
    widget.set_text("")
    assert widget._completion_popup is None


def test_colon_popup_serves_emojis_without_emotes(qapp, monkeypatch):
    widget = _make_input(monkeypatch, emojis=(EmojiEntry("joy", "😂", "Smileys & Emotion"),))
    widget.set_text(":jo")
    popup = widget._completion_popup
    assert popup is not None
    assert popup.current().name == "joy"
    assert popup.current().insert == ":joy: "


def test_history_up_still_works_after_completion(qapp, monkeypatch):
    widget = _make_input(monkeypatch)
    widget.set_text("hello")
    widget._submit()
    QTest.keyClick(widget._edit, Qt.Key.Key_Up)
    assert widget.text() == "hello"


# -- command dropdown -------------------------------------------------------------------


def test_slash_letter_opens_command_popup(qapp, monkeypatch):
    widget = _make_input(monkeypatch, commands=("/slow", "/slowoff", "/ban"))
    widget.set_text("/s")
    assert widget._popup_visible()
    assert [c.name for c in widget._completion.candidates] == ["/slow", "/slowoff"]


def test_dot_letter_opens_command_popup(qapp, monkeypatch):
    widget = _make_input(monkeypatch, commands=("/ban",))
    widget.set_text(".b")
    assert widget._popup_visible()


def test_enter_inserts_partial_command(qapp, monkeypatch):
    widget = _make_input(monkeypatch, commands=("/slowoff",))
    sent = _send_spy(widget)
    widget.set_text("/slowo")
    QTest.keyClick(widget._edit, Qt.Key.Key_Return)
    assert widget.text() == "/slowoff "
    assert sent == []


@pytest.mark.parametrize("typed", ["/slowoff", "/slow"])
def test_enter_sends_typed_command(qapp, monkeypatch, typed):
    """A command typed in full is sent by Enter as typed, even when longer ones match."""
    widget = _make_input(monkeypatch, commands=("/slow", "/slowoff"))
    sent = _send_spy(widget)
    widget.set_text(typed)
    QTest.keyClick(widget._edit, Qt.Key.Key_Return)
    assert sent == [typed]


def test_tab_still_inserts_fully_typed_command(qapp, monkeypatch):
    widget = _make_input(monkeypatch, commands=("/slowoff",))
    sent = _send_spy(widget)
    widget.set_text("/slowoff")
    QTest.keyClick(widget._edit, Qt.Key.Key_Tab)
    assert widget.text() == "/slowoff "
    assert sent == []


# -- keys that reach the popup itself -------------------------------------------------


def test_keys_sent_to_the_popup_reach_the_input(qapp, monkeypatch):
    """Keys Qt delivers to the open completion popup are handed on to the input."""
    widget = _make_input(monkeypatch, commands=("/ban", "/banner", "/slow"))
    widget.set_text("/b")
    popup = widget._completion_popup
    assert popup is not None and popup.isVisible()
    QTest.keyClicks(popup, "a")
    assert widget.text() == "/ba"  # typing keeps going into the input
    popup = widget._completion_popup
    QTest.keyClick(popup, Qt.Key.Key_Down)
    assert popup.current().name == "/banner"
    QTest.keyClick(popup, Qt.Key.Key_Return)
    assert widget.text() == "/banner "  # Enter picks the highlighted command
    assert widget._completion_popup is None


def test_tab_and_escape_sent_to_the_popup(qapp, monkeypatch):
    widget = _make_input(monkeypatch, users=("forsen",))
    widget.set_text("@fo")
    QTest.keyClick(widget._completion_popup, Qt.Key.Key_Tab)
    assert widget.text() == "@forsen "
    widget.set_text("@fo")
    QTest.keyClick(widget._completion_popup, Qt.Key.Key_Escape)
    assert widget._completion_popup is None and widget.text() == "@fo"
