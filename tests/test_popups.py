"""ui.popups: the mentions, search and user-list popups."""

import pytest
from fakes import make_message
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton

from chattersyn.config import Settings
from chattersyn.models import Platform
from chattersyn.ui.chat_view import ChatView
from chattersyn.ui.message_model import MessageModel
from chattersyn.ui.popups import MentionsPopup, SearchPopup, UserListPopup

# -- MentionsPopup: newest-first rows, live append, go-to navigation, clear. -------------


@pytest.fixture
def entries(qapp):  # qapp: every popup test constructs widgets
    return [
        ("tag-a", make_message("hello world", msg_id="m1")),
        ("tag-a", make_message("kappa kappa", msg_id="m2")),
        ("tag-b", make_message("https://x.com link", msg_id="m3")),
    ]


def test_initial_entries_in_order(entries):
    popup = MentionsPopup(Settings({}), entries)
    model = popup._results.model()
    assert model.rowCount() == 3
    assert model.entry_at(0) == entries[0]  # caller passes newest first
    assert model.entry_at(2) == entries[2]
    assert model.entry_at(9) is None
    assert popup._label.text() == "Mentions (3)"


def test_empty_state_label(entries):
    popup = MentionsPopup(Settings({}), [])
    assert popup._results.model().rowCount() == 0
    assert popup._label.text() == "Mentions — nothing yet"


def test_append_inserts_front(entries):
    popup = MentionsPopup(Settings({}), entries)
    new_entry = ("tag-a", make_message("fresh hit", msg_id="m9"))
    popup.append(*new_entry)
    model = popup._results.model()
    assert model.rowCount() == 4
    assert model.entry_at(0) == new_entry
    assert popup._label.text() == "Mentions (4)"


def test_go_to_emits_tag_and_message(entries):
    popup = MentionsPopup(Settings({}), entries)
    got = []
    popup.go_to_requested.connect(lambda tag, msg: got.append((tag, msg.id)))
    popup._go_to(1)
    assert got == [("tag-a", "m2")]


def test_double_click_goes_to(entries):
    popup = MentionsPopup(Settings({}), entries)
    got = []
    popup.go_to_requested.connect(lambda tag, msg: got.append(msg.id))
    popup._on_double_clicked(popup._results.model().index(0))
    assert got == ["m1"]


def test_clear_button_emits_and_clears(entries):
    popup = MentionsPopup(Settings({}), entries)
    cleared = []
    popup.clear_requested.connect(lambda: cleared.append(1))
    button = popup.findChild(QPushButton)  # the only button in the popup
    assert button is not None
    button.click()
    assert cleared == [1]
    popup.clear()  # MainWindow clears both the store and the popup
    assert popup._results.model().rowCount() == 0
    assert popup._label.text() == "Mentions — nothing yet"


def test_escape_closes(entries):
    popup = MentionsPopup(Settings({}), entries)
    closed = []
    popup.closed.connect(lambda: closed.append(1))
    QTest.keyClick(popup, Qt.Key.Key_Escape)
    assert closed == [1]


# -- Search popup: snapshot isolation, results model, keys, go-to navigation. ------------


@pytest.fixture
def search_entries(qapp):  # qapp: every popup test constructs widgets
    return [
        ("tag-a", make_message("hello world", msg_id="m1")),
        ("tag-a", make_message("kappa kappa", msg_id="m2", name="Bob", login="bob")),
        ("tag-b", make_message("https://x.com link", msg_id="m3")),
    ]


# -- results model -------------------------------------------------------------------


def test_results_model_roles(search_entries):
    popup = SearchPopup(Settings({}), search_entries)
    model = popup._results.model()
    assert model.rowCount() == 0  # no initial text
    model.set_results(search_entries[:2])
    assert model.rowCount() == 2
    index = model.index(1)
    assert index.data(model.MessageRole) is search_entries[1][1]
    assert index.data(model.PlatformRole) is Platform.TWITCH
    assert index.data(model.PlainRole) == "kappa kappa"
    assert index.data(model.IdRole) == "m2"
    assert model.entry_at(1) == search_entries[1]
    assert model.entry_at(9) is None


# -- searching ------------------------------------------------------------------------


def test_initial_text_runs_search(search_entries):
    popup = SearchPopup(Settings({}), search_entries, initial_text="kappa")
    model = popup._results.model()
    assert model.rowCount() == 1
    assert model.entry_at(0)[1].id == "m2"


def test_keystroke_reruns(search_entries):
    popup = SearchPopup(Settings({}), search_entries)
    popup._input.setText("kappa")
    assert popup._results.model().rowCount() == 1
    popup._input.setText("hello")
    assert popup._results.model().rowCount() == 1
    assert popup._results.model().entry_at(0)[1].id == "m1"
    popup._input.setText("")
    assert popup._results.model().rowCount() == 0


def test_snapshot_is_immutable(search_entries):
    popup = SearchPopup(Settings({}), search_entries, initial_text="hello")
    snapshot_before = list(popup._entries)
    popup._input.setText("kappa")
    assert popup._entries == snapshot_before  # no live appends join the search


def test_predicates_work_end_to_end(search_entries):
    popup = SearchPopup(Settings({}), search_entries)
    popup._input.setText("has:link")
    assert [e[1].id for e in popup._entries
            if e[1].id in {m[1].id for m in _model_items(popup)}] == ["m3"]


def _model_items(popup):
    model = popup._results.model()
    return [model.entry_at(row) for row in range(model.rowCount())]


def test_result_cap(search_entries, monkeypatch):
    from chattersyn.ui import popups as mod

    monkeypatch.setattr(mod, "_SEARCH_LIMIT", 2)
    many = [(f"tag{i}", make_message(f"match {i}", msg_id=f"n{i}")) for i in range(5)]
    popup = SearchPopup(Settings({}), many, initial_text="match")
    assert popup._results.model().rowCount() == 2


# -- go-to ----------------------------------------------------------------------------


def test_search_go_to_emits_tag_and_message(search_entries):
    popup = SearchPopup(Settings({}), search_entries, initial_text="kappa")
    got = []
    popup.go_to_requested.connect(lambda tag, msg: got.append((tag, msg.id)))
    popup._go_to(0)
    assert got == [("tag-a", "m2")]


# -- keys -------------------------------------------------------------------------------


def test_search_escape_closes(qapp, search_entries):
    popup = SearchPopup(Settings({}), search_entries)
    closed = []
    popup.closed.connect(lambda: closed.append(1))
    QTest.keyClick(popup._input, Qt.Key.Key_Escape)
    assert closed == [1]


def test_ctrl_f_selects_all(search_entries):
    popup = SearchPopup(Settings({}), search_entries, initial_text="hello")
    popup._input.setCursorPosition(2)
    QTest.keyClick(popup._input, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert popup._input.selectedText() == "hello"


# -- ChatView integration ----------------------------------------------------------------


def test_message_model_row_of(qapp):
    model = MessageModel()
    for i in range(3):
        model.add(make_message(f"m{i}", msg_id=str(i)))
    model.flush()
    assert model.row_of("1") == 1
    assert model.row_of("missing") is None


def test_scroll_to_message_sets_current(qapp):
    view = ChatView(Settings({}))
    for i in range(5):
        view.message_model.add(make_message(f"m{i}", msg_id=str(i)))
    view.message_model.flush()
    view.scroll_to_message("3")
    assert view.currentIndex().row() == 3


def test_ctrl_f_emits_search_requested(qapp):
    view = ChatView(Settings({}))
    view.message_model.add(make_message("hello", msg_id="m1"))
    view.message_model.flush()
    got = []
    view.search_requested.connect(lambda text, all_tabs: got.append((text, all_tabs)))
    QTest.keyClick(view, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert got == [("", False)]


def test_ctrl_shift_f_marks_all_tabs(qapp):
    view = ChatView(Settings({}))
    got = []
    view.search_requested.connect(lambda text, all_tabs: got.append(all_tabs))
    QTest.keyClick(view, Qt.Key.Key_F,
                   Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert got == [True]


# -- THM-16, THM-17, THM-18: the mods/VIPs list popup. -----------------------------------


def _shown(popup):
    return popup.visible_names()


def test_title_and_sorted_names(qapp):
    """THM-16: titled, names sorted case-insensitively."""
    popup = UserListPopup("Moderators (2)", ["carol", "Bob"], "No moderators.")
    assert popup.title_text() == "Moderators (2)"
    assert _shown(popup) == ["Bob", "carol"]


def test_filter_box(qapp):
    """THM-17: case-insensitive substring filter."""
    popup = UserListPopup("Moderators (2)", ["bob", "carol"], "No moderators.")
    popup.filter_box.setText("CA")
    assert _shown(popup) == ["carol"]
    popup.filter_box.setText("")
    assert _shown(popup) == ["bob", "carol"]


def test_click_emits_user(qapp):
    """THM-18: clicking a name emits it."""
    popup = UserListPopup("VIPs (2)", ["bob", "carol"], "No VIPs.")
    got = []
    popup.user_clicked.connect(got.append)
    popup.list_widget.itemClicked.emit(popup.list_widget.item(0))
    assert got == ["bob"]


def test_empty_list_text(qapp):
    popup = UserListPopup("VIPs (0)", [], "No VIPs.")
    assert _shown(popup) == []
    assert popup.empty_label.text() == "No VIPs."
    assert not popup.empty_label.isHidden()
    full = UserListPopup("VIPs (1)", ["bob"], "No VIPs.")
    assert full.empty_label.isHidden()
