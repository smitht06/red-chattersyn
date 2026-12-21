"""YouTube section widget (youtube-dashboard-section 3.2)."""

from datetime import UTC, datetime, timedelta

from PySide6.QtCore import Qt

from chattersyn.ui.dashboard.youtube_section import YouTubeSection

CATEGORIES = [("20", "Gaming"), ("24", "Entertainment")]


def _section(qtbot, *, editable=True, categories=CATEGORIES):
    section = YouTubeSection()
    qtbot.addWidget(section)
    section.resize(320, 500)
    section.set_channel("Alice Live")
    section.set_categories(categories)
    section.set_values("Cozy stream", "24")
    section.set_editable(editable)
    section.show()
    return section


def test_title_is_youtube():
    assert YouTubeSection().title == "YouTube"


def test_live_values_painted(qtbot):
    """YDB-10."""
    section = _section(qtbot, editable=False)
    start = datetime(2026, 12, 4, 20, 0, 0, tzinfo=UTC)
    section.clock = lambda: start + timedelta(minutes=12, seconds=34)
    section.set_live(True, start, 2345, 87)
    assert section.channel_label.text() == "Alice Live"
    assert section.state_label.text() == "Live"
    assert section.viewers_label.text() == "2,345 viewers"
    assert section.uptime_label.text() == "0:12:34"
    assert section.likes_label.text() == "87 likes"
    assert section.title_label.text() == "Cozy stream"
    section.stop()


def test_no_likes_hides_label(qtbot):
    section = _section(qtbot)
    section.set_live(True, datetime.now(UTC), 5, None)
    assert not section.likes_label.isVisibleTo(section)
    section.stop()


def test_not_live_shows_state_text(qtbot):
    section = _section(qtbot)
    section.set_live(False, None, None, None)
    section.set_state_text("Offline")
    assert section.state_label.text() == "Offline"
    for label in (section.viewers_label, section.uptime_label, section.likes_label):
        assert not label.isVisibleTo(section)


def test_uptime_ticks(qtbot):
    """YDB-11."""
    section = _section(qtbot)
    start = datetime(2026, 12, 4, 20, 0, 0, tzinfo=UTC)
    now = [start + timedelta(hours=1, minutes=2, seconds=3)]
    section.clock = lambda: now[0]
    section.set_live(True, start, 10, 1)
    assert section.uptime_label.text() == "1:02:03"
    now[0] += timedelta(seconds=5)
    qtbot.wait(1100)
    assert section.uptime_label.text() == "1:02:08"
    section.stop()


def test_revert_restores_current(qtbot):
    """YDB-35."""
    section = _section(qtbot)
    qtbot.keyClicks(section.title_edit, " night")
    assert section.edited_fields() == {"title"}
    section.revert_button.click()
    assert section.title_edit.text() == "Cozy stream"
    assert section.edited_fields() == set()
    assert section.title_caption.text() == "Title"


def test_edited_marks(qtbot):
    section = _section(qtbot)
    qtbot.keyClicks(section.title_edit, "!")
    assert section.title_caption.text() == "Title (edited)"
    section.category_combo.setCurrentIndex(0)
    section.category_combo.activated.emit(0)
    assert section.category_caption.text() == "Category (edited)"
    assert section.edits() == ("Cozy stream!", "20")


def test_category_shows_current(qtbot):
    section = _section(qtbot)
    assert section.category_combo.currentText() == "Entertainment"
    assert section.category_combo.isEnabled()


def test_category_disabled_without_list(qtbot):
    """YDB-60: no list -> empty, locked category; title still editable and saves."""
    section = _section(qtbot, categories=None)
    assert section.category_combo.currentText() == ""
    assert not section.category_combo.isEnabled()
    assert section.title_edit.isEnabled()
    with qtbot.waitSignal(section.save_requested):
        qtbot.keyClicks(section.title_edit, "!")
        qtbot.keyClick(section.title_edit, Qt.Key.Key_Return)
    assert section.edits() == ("Cozy stream!", None)


def test_category_not_in_list_is_locked(qtbot):
    section = _section(qtbot, categories=[("20", "Gaming")])
    assert section.category_combo.currentText() == ""
    assert not section.category_combo.isEnabled()


def test_not_editable_hides_fields(qtbot):
    section = _section(qtbot, editable=False)
    assert section.title_label.isVisibleTo(section)
    for widget in (section.title_edit, section.category_combo, section.category_caption,
                   section.save_button, section.revert_button):
        assert not widget.isVisibleTo(section)


def test_no_title_known_shows_none(qtbot):
    section = YouTubeSection()
    qtbot.addWidget(section)
    section.set_editable(False)
    section.show()
    assert not section.title_label.isVisibleTo(section)
    assert not section.title_caption.isVisibleTo(section)
    assert not section.channel_label.isVisibleTo(section)


def test_enter_requests_save(qtbot):
    section = _section(qtbot)
    with qtbot.waitSignal(section.save_requested):
        qtbot.keyClick(section.title_edit, Qt.Key.Key_Return)
    with qtbot.waitSignal(section.save_requested):
        section.save_button.click()


def test_set_edits_and_values_keep_edits(qtbot):
    """A new value from a check never overwrites an edited field (YDB-33 widget side)."""
    section = _section(qtbot)
    section.set_edits("Mine", "20")
    section.set_values("From check", "24")
    assert section.title_edit.text() == "Mine"
    assert section.category_combo.currentText() == "Gaming"
    assert section.values() == ("From check", "24")


def test_subscribers_and_connect(qtbot):
    section = _section(qtbot)
    section.set_subscribers("12,300 subscribers")
    assert section.subscribers_label.text() == "12,300 subscribers"
    section.set_subscribers("")
    assert not section.subscribers_label.isVisibleTo(section)
    section.set_connect(True)
    assert section.connect_button.isVisibleTo(section)
    assert section.connect_button.text() == "Connect YouTube"
    with qtbot.waitSignal(section.connect_clicked):
        section.connect_button.click()


def test_open_category_list_stays_AVF_82(qtbot, monkeypatch):
    """AVF-82: a stream check with the same categories doesn't rebuild the list, so an
    open list keeps its entries and highlighted choice."""
    section = _section(qtbot)
    section.category_combo.setCurrentIndex(section.category_combo.findData("20"))
    cleared = []
    monkeypatch.setattr(section.category_combo, "clear", lambda: cleared.append(True))
    section.set_categories(list(CATEGORIES))
    assert cleared == []
    assert section.category_combo.currentData() == "20"
    section.set_categories([("20", "Gaming")])  # a changed list is rebuilt
    assert cleared == [True]
