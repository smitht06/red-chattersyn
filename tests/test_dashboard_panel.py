"""ui.dashboard: the panel, its sections and status lines, and the YouTube section."""

from datetime import UTC, datetime, timedelta

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QPushButton, QToolButton

from chattersyn.services.twitch.dashboard import Access
from chattersyn.ui.dashboard.panel import DashboardPanel
from chattersyn.ui.dashboard.section import FoldSection, StatusLine
from chattersyn.ui.dashboard.twitch_section import StreamInfoSection
from chattersyn.ui.dashboard.youtube_section import YouTubeSection

# -- twitch-dashboard-panel 2.1: panel frame, foldable sections, status lines ------------
# (TDB-17, 18, 20, 47, 48, 55).


def _shown(qtbot, channel="alice"):
    panel = DashboardPanel()
    qtbot.addWidget(panel)
    panel.resize(320, 700)
    panel.set_title(channel)
    panel.set_layout(twitch=True, youtube=True, twitch_connect=False)
    panel.show()
    return panel


def _visible_texts(panel):
    return [w.text() for kind in (QLabel, QPushButton, QToolButton)
            for w in panel.findChildren(kind) if w.isVisibleTo(panel) and w.text()]


def test_header_shows_title_detach_and_hide(qtbot):  # TDB-55
    panel = _shown(qtbot)
    assert panel.header_title.text() == "Dashboard — alice"
    assert panel.detach_button.text() == "Detach"
    assert panel.hide_button.text() == "✕"
    assert panel.hide_button.accessibleName() == "Hide"
    assert panel.hide_button.toolTip() == "Hide the dashboard"
    panel.set_detached(True)
    assert panel.detach_button.text() == "Attach"
    panel.set_title("")
    assert panel.header_title.text() == "Dashboard"
    with qtbot.waitSignal(panel.detach_clicked):
        panel.detach_button.click()
    with qtbot.waitSignal(panel.hide_clicked):
        panel.hide_button.click()


def test_folding_quick_actions_hides_body_and_grows_feed(qtbot):  # TDB-20
    panel = _shown(qtbot)
    assert [panel.stream_info.title, panel.quick_actions.title, panel.feed.title] == \
        ["Stream info", "Quick actions", "Activity feed"]
    panel.quick_actions.body.setMinimumHeight(120)
    qtbot.waitUntil(lambda: panel.quick_actions.height() >= 140)
    before = panel.feed.height()
    with qtbot.waitSignal(panel.folded_changed) as sig:
        panel.quick_actions.set_folded(True)
    assert sig.args == [["Quick actions"]]
    assert not panel.quick_actions.body.isVisibleTo(panel)
    qtbot.waitUntil(lambda: panel.feed.height() > before)
    panel.set_folded(["Stream info"])
    assert panel.stream_info.folded and not panel.quick_actions.folded


def test_section_fold_changed_signal(qtbot):
    section = FoldSection("X")
    qtbot.addWidget(section)
    with qtbot.waitSignal(section.fold_changed) as sig:
        section.header_button.click()
    assert sig.args == [True] and section.folded
    section.set_folded(True)  # no change, no signal


def test_status_success_fades_after_five_seconds(qtbot):  # TDB-47
    line = StatusLine()
    qtbot.addWidget(line)
    line.show()
    line.show_success("Done")
    assert line.isVisible() and line.text() == "Done"
    qtbot.wait(4500)
    assert line.isVisible()
    qtbot.waitUntil(lambda: not line.isVisible(), timeout=2000)


def test_status_error_stays_until_dismissed(qtbot):  # TDB-48
    line = StatusLine()
    qtbot.addWidget(line)
    line.show()
    line.show_success("ok")
    line.show_error("Ad failed: nope")
    qtbot.wait(5500)
    assert line.isVisible() and line.text() == "Ad failed: nope"
    assert line.dismiss_button.accessibleName() == "Dismiss"
    line.dismiss_button.click()
    assert not line.isVisible()


# -- 2.2 stream info section (TDB-22, 23, 26, 28, 29) ---------------------------------

START = "2026-12-01T10:00:00Z"
T0 = datetime(2026, 12, 1, 11, 2, 3, tzinfo=UTC)


def _info(qtbot):
    section = StreamInfoSection()
    qtbot.addWidget(section)
    section.resize(320, 400)
    section.show()
    section.set_channel_values("Hello world", "Just Chatting")
    return section


def _visible_texts(section):
    return [w.text() for kind in (QLabel, QPushButton)
            for w in section.findChildren(kind) if w.isVisibleTo(section) and w.text()]


def test_offline_shows_followers_title_category_no_viewers_or_uptime(qtbot):  # TDB-22
    section = _info(qtbot)
    section.set_live(None, None)
    section.set_followers(1234)
    texts = _visible_texts(section)
    assert "Offline" in texts and "Live" not in texts
    assert "1,234 followers" in texts
    assert section.title_edit.text() == "Hello world"
    assert section.category_edit.text() == "Just Chatting"
    assert not any("viewer" in t for t in texts)
    assert not section.uptime_label.isVisibleTo(section)
    assert not section._timer.isActive()


def test_live_viewers_singular_and_separator(qtbot):
    section = _info(qtbot)
    section.set_live(START, 1)
    assert "1 viewer" in _visible_texts(section) and "Live" in _visible_texts(section)
    section.set_live(START, 1234)
    assert "1,234 viewers" in _visible_texts(section)


def test_uptime_advances_with_clock(qtbot):  # TDB-23
    section = _info(qtbot)
    now = [T0]
    section.clock = lambda: now[0]
    section.set_live(START, 5)
    assert section.uptime_label.text() == "1:02:03"
    now[0] = T0 + timedelta(seconds=5)
    section._timer.timeout.emit()
    assert section.uptime_label.text() == "1:02:08"
    assert section._timer.isActive()


def test_stop_stops_uptime_timer(qtbot):
    section = _info(qtbot)
    section.set_live(START, 5)
    assert section._timer.isActive()
    section.stop()
    assert not section._timer.isActive()


def test_typing_category_emits_and_picking_fills(qtbot):  # TDB-26
    section = _info(qtbot)
    with qtbot.waitSignal(section.category_typed) as sig:
        section.category_edit.textEdited.emit("minec")
    assert sig.args == ["minec"]
    section.set_suggestions([{"id": "27471", "name": "Minecraft"}])
    assert section.suggestion_names() == ["Minecraft"]
    section._completer.activated.emit("Minecraft")
    assert section.category_edit.text() == "Minecraft"
    assert section.edits() == (None, "Minecraft", "27471")
    assert "Category (edited)" in _visible_texts(section)


def test_set_channel_values_keeps_edited_title(qtbot):  # TDB-28
    section = _info(qtbot)
    section.title_edit.setText("mine")
    section.title_edit.textEdited.emit("mine")
    section.set_channel_values("Server title", "Chess")
    assert section.title_edit.text() == "mine"
    assert section.category_edit.text() == "Chess"
    assert section.edited_fields() == {"title"}
    assert section.edits() == ("mine", None, None)


def test_revert_restores_and_clears_mark(qtbot):  # TDB-29
    section = _info(qtbot)
    section.title_edit.setText("mine")
    section.title_edit.textEdited.emit("mine")
    assert "Title (edited)" in _visible_texts(section)
    section.set_channel_values("Server title", "Chess")
    section.revert_button.click()
    assert section.title_edit.text() == "Server title"
    assert section.edited_fields() == set()
    assert "Title" in _visible_texts(section) and "Title (edited)" not in _visible_texts(section)


def test_save_button_and_enter_emit_save_requested(qtbot):
    section = _info(qtbot)
    with qtbot.waitSignal(section.save_requested):
        section.title_edit.returnPressed.emit()
    section.title_edit.textEdited.emit("x")
    with qtbot.waitSignal(section.save_requested):
        section.save_button.click()


def test_set_edits_and_clear_edits(qtbot):
    section = _info(qtbot)
    section.set_edits("t", "Chess", "33")
    assert section.edited_fields() == {"title", "category"}
    assert section.edits() == ("t", "Chess", "33")
    section.clear_edits()
    assert section.edits() == (None, None, None)
    assert section.title_edit.text() == "Hello world"


def test_greyed_field_and_grant_link(qtbot):
    section = _info(qtbot)
    section.set_access(Access(True), Access(False, "Grant permission to edit", "channel:manage:broadcast"))
    assert section.title_edit.isEnabled()
    assert not section.category_edit.isEnabled()
    assert section.category_edit.toolTip() == "Grant permission to edit"
    assert "Grant permission" in _visible_texts(section)
    with qtbot.waitSignal(section.grant_clicked) as sig:
        section.grant_button.click()
    assert sig.args == ["channel:manage:broadcast"]
    section.set_access(Access(True), Access(True))
    assert not section.grant_button.isVisibleTo(section)


def test_panel_uses_stream_info_section(qtbot):
    panel = _shown(qtbot)
    assert isinstance(panel.stream_info, StreamInfoSection)
    assert panel.stream_info.title == "Stream info"


# -- quick actions (2.3) -------------------------------------------------------------

from chattersyn.services.twitch.dashboard import Control  # noqa: E402
from chattersyn.ui.dashboard.twitch_section import QuickActionsSection  # noqa: E402


def _quick(qtbot):
    section = QuickActionsSection()
    qtbot.addWidget(section)
    section.resize(320, 500)
    section.show()
    return section


def _qtexts(section):
    return [w.text() for kind in (QLabel, QPushButton)
            for w in section.findChildren(kind) if w.isVisibleTo(section) and w.text()]


def _button(section, text):
    return [b for b in section.findChildren(QPushButton)
            if b.text() == text and b.isVisibleTo(section)][-1]


def test_panel_uses_quick_actions_section(qtbot):
    panel = _shown(qtbot)
    assert isinstance(panel.quick_actions, QuickActionsSection)
    assert panel.quick_actions.title == "Quick actions"


def test_run_ad_confirms_inline_and_cancel_emits_nothing(qtbot):  # TDB-31
    section = _quick(qtbot)
    section.ad_length.setCurrentIndex(section.ad_length.findData(60))
    fired = []
    section.run_ad.connect(fired.append)
    _button(section, "Run ad").click()
    assert "Run a 60 s ad now?" in _qtexts(section)
    _button(section, "Cancel").click()
    assert "Run a 60 s ad now?" not in _qtexts(section)
    assert fired == []
    _button(section, "Run ad").click()
    with qtbot.waitSignal(section.run_ad) as sig:
        _button(section, "Run").click()
    assert sig.args == [60]
    assert "Run a 60 s ad now?" not in _qtexts(section)


def test_ad_length_choices_and_change_signal(qtbot):
    section = _quick(qtbot)
    assert [section.ad_length.itemData(i) for i in range(section.ad_length.count())] == \
        [30, 60, 90, 120, 150, 180]
    with qtbot.waitSignal(section.ad_length_changed) as sig:
        section.ad_length.setCurrentIndex(section.ad_length.findData(90))
    assert sig.args == [90]
    with qtbot.assertNotEmitted(section.ad_length_changed):
        section.set_ad_length(120)
    assert section.ad_length.currentData() == 120


def test_add_marker_emits(qtbot):
    section = _quick(qtbot)
    with qtbot.waitSignal(section.add_marker):
        _button(section, "Add marker").click()


def test_raid_confirms_emits_and_pending_swaps_button(qtbot):
    section = _quick(qtbot)
    section.raid_target.setText("bob")
    _button(section, "Raid").click()
    assert "Raid bob?" in _qtexts(section)
    with qtbot.waitSignal(section.raid) as sig:
        _button(section, "Raid").click()
    assert sig.args == ["bob"]
    section.set_raid_pending(True)
    assert "Cancel raid" in _qtexts(section)
    with qtbot.waitSignal(section.cancel_raid):
        _button(section, "Cancel raid").click()
    section.set_raid_pending(False)
    assert "Cancel raid" not in _qtexts(section)
    assert "Raid" in _qtexts(section)


def test_raid_cancel_confirmation_emits_nothing(qtbot):
    section = _quick(qtbot)
    section.raid_target.setText("bob")
    _button(section, "Raid").click()
    with qtbot.assertNotEmitted(section.raid):
        _button(section, "Cancel").click()
    assert "Raid bob?" not in _qtexts(section)


def test_raid_target_suggests_names(qtbot):  # TDB-37
    section = _quick(qtbot)
    section.set_raid_suggestions(["alice", "bob"])
    assert section.raid_target.placeholderText() == "Channel to raid"
    completer = section.raid_target.completer()
    completer.setCompletionPrefix("b")
    names = [completer.completionModel().index(i, 0).data()
             for i in range(completer.completionModel().rowCount())]
    assert names == ["bob"]


def test_ad_and_marker_greyed_only_while_live(qtbot):  # TDB-59
    section = _quick(qtbot)
    off = Access(False, "Only while live")
    section.set_access({Control.AD: off, Control.MARKER: off})
    for widget in (section.ad_length, section.ad_button, section.marker_button):
        assert not widget.isEnabled()
        assert widget.toolTip() == "Only while live"
    assert section.raid_button.isEnabled()
    assert not section.grant_button.isVisibleTo(section)
    section.set_access({})
    assert section.ad_button.isEnabled() and section.marker_button.isEnabled()


def test_access_greys_raid_and_modes_with_grant_link(qtbot):
    section = _quick(qtbot)
    no = Access(False, "Only the broadcaster can raid", "channel:manage:raids")
    modes = Access(False, "nope", "moderator:manage:chat_settings")
    section.set_access({Control.RAID: no, Control.CHAT_MODES: modes})
    assert not section.raid_target.isEnabled() and not section.raid_button.isEnabled()
    assert not section.slow_toggle.isEnabled() and not section.slow_value.isEnabled()
    assert not section.followers_value.isEnabled() and not section.emote_toggle.isEnabled()
    assert "Grant permission" in _qtexts(section)
    with qtbot.waitSignal(section.grant_clicked) as sig:
        section.grant_button.click()
    assert sig.args == ["channel:manage:raids"]


def test_shield_none_shows_neither_state_and_click_emits_opposite(qtbot):
    section = _quick(qtbot)
    section.set_shield(None)
    assert section.shield_state() is None
    assert not section.shield_toggle.isChecked()
    assert section.shield_toggle.text() == "Shield mode: unknown"  # not "off"
    section.set_shield(False)
    with qtbot.waitSignal(section.shield) as sig:
        section.shield_toggle.click()
    assert sig.args == [True]
    assert section.shield_state() is False  # follows set_shield, not the click
    assert section.shield_toggle.text() == "Shield mode"
    section.set_shield(True)
    assert section.shield_toggle.isChecked()
    with qtbot.waitSignal(section.shield) as sig:
        section.shield_toggle.click()
    assert sig.args == [False]
    assert section.shield_toggle.isChecked()


def test_set_modes_drives_toggles_and_fields(qtbot):
    section = _quick(qtbot)
    section.set_mode_defaults(30, 10)
    section.set_modes({"slow": 0, "followers_only": -1})
    assert not section.slow_toggle.isChecked() and section.slow_value.value() == 30
    assert not section.followers_toggle.isChecked() and section.followers_value.value() == 10
    section.set_modes({"slow": 45, "followers_only": 0, "subs_only": True})
    assert section.slow_toggle.isChecked() and section.slow_value.value() == 45
    assert section.followers_toggle.isChecked() and section.followers_value.value() == 0
    assert section.subs_toggle.isChecked() and not section.emote_toggle.isChecked()


def test_toggle_click_emits_chat_mode_and_waits_for_state(qtbot):
    section = _quick(qtbot)
    section.set_mode_defaults(30, 10)
    section.set_modes({})
    with qtbot.waitSignal(section.chat_mode) as sig:
        section.slow_toggle.click()
    assert sig.args == ["slow", True, 30]
    assert not section.slow_toggle.isChecked()
    with qtbot.waitSignal(section.chat_mode) as sig:
        section.emote_toggle.click()
    assert sig.args == ["emote", True, 0]
    section.set_modes({"followers_only": 5, "subs_only": True})
    with qtbot.waitSignal(section.chat_mode) as sig:
        section.followers_toggle.click()
    assert sig.args == ["followers", False, 0]
    with qtbot.waitSignal(section.chat_mode) as sig:
        section.subs_toggle.click()
    assert sig.args == ["subs", False, 0]
    assert section.followers_toggle.isChecked()


def test_mode_field_enter_then_focus_out_emits_once(qtbot):
    section = _quick(qtbot)
    section.set_mode_defaults(30, 10)
    section.set_modes({"slow": 0})
    got = []
    section.mode_value.connect(lambda m, v: got.append((m, v)))
    section.slow_value.setValue(60)
    section.slow_value.editingFinished.emit()  # Enter
    section.slow_value.editingFinished.emit()  # focus-out
    assert got == [("slow", 60)]
    section.slow_value.setValue(70)
    section.slow_value.editingFinished.emit()
    assert got == [("slow", 60), ("slow", 70)]
    section.followers_value.setValue(10)
    section.followers_value.editingFinished.emit()  # unchanged from shown
    assert len(got) == 2


def test_field_ranges(qtbot):
    section = _quick(qtbot)
    assert (section.slow_value.minimum(), section.slow_value.maximum()) == (3, 120)
    assert (section.followers_value.minimum(), section.followers_value.maximum()) == (0, 129600)


def test_off_field_keeps_users_value_after_enter_and_unrelated_roomstate(qtbot):
    section = _quick(qtbot)
    section.set_mode_defaults(30, 10)
    section.set_modes({"slow": 0})
    section.slow_value.setValue(75)
    section.slow_value.editingFinished.emit()
    section.set_modes({"slow": 0, "emote_only": True})
    assert section.slow_value.value() == 75


def test_uncommitted_typing_survives_roomstate_for_other_mode(qtbot):
    section = _quick(qtbot)
    section.set_mode_defaults(30, 10)
    section.set_modes({"slow": 0})
    section.slow_value.lineEdit().selectAll()
    qtbot.keyClicks(section.slow_value.lineEdit(), "55")
    section.set_modes({"slow": 0, "subs_only": True})
    assert section.slow_value.lineEdit().text().startswith("55")
    section.set_modes({"slow": 40})  # still typing: not overwritten
    assert section.slow_value.lineEdit().text().startswith("55")


def test_on_field_follows_channel_value_when_not_edited(qtbot):
    section = _quick(qtbot)
    section.set_modes({"slow": 20})
    assert section.slow_value.value() == 20
    section.set_modes({"slow": 45})
    assert section.slow_value.value() == 45


def test_dismiss_confirm_hides_without_emitting(qtbot):
    section = _quick(qtbot)
    _button(section, "Run ad").click()
    with qtbot.assertNotEmitted(section.run_ad):
        section.dismiss_confirm()
    assert "Run a 60 s ad now?" not in _qtexts(section)


def test_set_access_dismisses_confirmation_of_unusable_control(qtbot):
    section = _quick(qtbot)
    _button(section, "Run ad").click()
    section.set_access({Control.RAID: Access(False, "x")})  # unrelated: stays
    assert "Run a 60 s ad now?" in _qtexts(section)
    section.set_access({Control.AD: Access(False, "Only while live")})
    assert "Run a 60 s ad now?" not in _qtexts(section)
    section.set_access({})
    section.raid_target.setText("bob")
    _button(section, "Raid").click()
    section.set_access({Control.RAID: Access(False, "x")})
    assert "Raid bob?" not in _qtexts(section)


# -- 2.4 activity feed (TDB-50) ---------------------------------------------------------

def _feed(qtbot):
    from chattersyn.ui.dashboard.panel import ActivityFeedSection
    section = ActivityFeedSection()
    qtbot.addWidget(section)
    section.resize(300, 300)
    section.show()
    return section


def _entries():
    from chattersyn.services.twitch.dashboard import FeedEntry
    ts = datetime(2026, 12, 1, 12, 34, 56, tzinfo=UTC)
    return [FeedEntry(ts, "carol", "carol", "raided with 120 viewers"),
            FeedEntry(ts, "", "Anonymous", "gifted 5 subs")]


def _row_pos(section, row):
    return section.list.visualItemRect(section.list.item(row)).center()


def test_feed_rows_read_time_name_text_in_given_order(qtbot):  # TDB-50
    section = _feed(qtbot)
    section.set_entries(_entries(), "HH:mm:ss")
    items = [section.list.item(i).text() for i in range(section.list.count())]
    assert items == ["12:34:56  carol raided with 120 viewers",
                     "12:34:56  Anonymous gifted 5 subs"]


def test_feed_row_without_a_user(qtbot):  # TES-22
    from chattersyn.services.twitch.dashboard import FeedEntry
    section = _feed(qtbot)
    ts = datetime(2026, 12, 1, 12, 34, 56, tzinfo=UTC)
    section.set_entries([FeedEntry(ts, "", "", "Hype train started")], "HH:mm:ss")
    assert section.list.item(0).text() == "12:34:56  Hype train started"


def test_feed_click_emits_login_but_not_for_anonymous(qtbot):  # TDB-50
    section = _feed(qtbot)
    section.set_entries(_entries(), "HH:mm:ss")
    with qtbot.waitSignal(section.entry_clicked) as blocker:
        qtbot.mouseClick(section.list.viewport(), Qt.MouseButton.LeftButton,
                         pos=_row_pos(section, 0))
    assert blocker.args[0].login == "carol"
    with qtbot.assertNotEmitted(section.entry_clicked):
        qtbot.mouseClick(section.list.viewport(), Qt.MouseButton.LeftButton,
                         pos=_row_pos(section, 1))


def test_feed_empty_state_line(qtbot):
    section = _feed(qtbot)
    section.set_entries([], "HH:mm:ss")
    assert section.list.count() == 1
    assert section.list.item(0).text() == "No activity yet."
    with qtbot.assertNotEmitted(section.entry_clicked):
        qtbot.mouseClick(section.list.viewport(), Qt.MouseButton.LeftButton,
                         pos=_row_pos(section, 0))


def test_panel_uses_activity_feed_and_folded_feed_gives_space_back(qtbot):
    from chattersyn.ui.dashboard.panel import ActivityFeedSection
    panel = _shown(qtbot)
    assert isinstance(panel.feed, ActivityFeedSection)
    assert panel.feed.title == "Activity feed"
    open_height = panel.feed.height()
    panel.feed.set_folded(True)
    qtbot.waitUntil(lambda: panel.feed.height() < open_height // 2)
    assert panel.feed.height() <= panel.feed.header_button.sizeHint().height() + 4
    panel.feed.set_folded(False)
    qtbot.waitUntil(lambda: panel.feed.height() >= open_height - 2)


# -- EventSub: Grant link and failure line in the Activity feed (twitch-eventsub-feed 3.3)

def test_feed_grant_link_and_status_line(qtbot):  # TES-24
    section = _feed(qtbot)
    assert section.grant_button.isHidden() and section.status.isHidden()
    section.set_grant("channel:read:redemptions")
    assert not section.grant_button.isHidden()
    assert section.grant_button.text() == "Grant permission"
    with qtbot.waitSignal(section.grant_clicked) as blocker:
        section.grant_button.click()
    assert blocker.args == ["channel:read:redemptions"]
    section.set_grant("")
    assert section.grant_button.isHidden()


def test_feed_failure_line_dismiss_signal(qtbot):  # TES-31
    section = _feed(qtbot)
    section.status.show_error("Follows unavailable: no connection to Twitch.")
    with qtbot.waitSignal(section.failure_dismissed):
        section.status.dismiss_button.click()
    assert section.status.isHidden()


# -- youtube-dashboard-section 3.3: sections per tab, logo rows --------------------------


def _visible_sections(panel):
    return [sec.title for sec in panel.sections() if sec.isVisibleTo(panel)]


def test_section_order(qtbot):
    panel = _shown(qtbot)
    assert [sec.title for sec in panel.sections()] == \
        ["Stream info", "Quick actions", "YouTube", "Activity feed"]


def test_layout_dual_tab(qtbot):
    panel = _shown(qtbot)
    panel.set_layout(twitch=True, youtube=True, twitch_connect=False)
    assert _visible_sections(panel) == ["Stream info", "Quick actions", "YouTube",
                                        "Activity feed"]
    assert not panel.twitch_connect.isVisibleTo(panel)


def test_layout_youtube_only(qtbot):
    panel = _shown(qtbot)
    panel.set_layout(twitch=False, youtube=True, twitch_connect=True)
    assert _visible_sections(panel) == ["YouTube", "Activity feed"]
    assert not panel.twitch_connect.isVisibleTo(panel)


def test_layout_twitch_only(qtbot):
    panel = _shown(qtbot)
    panel.set_layout(twitch=True, youtube=False, twitch_connect=False)
    assert _visible_sections(panel) == ["Stream info", "Quick actions", "Activity feed"]


def test_layout_twitch_connect_line(qtbot):
    panel = _shown(qtbot)
    panel.set_layout(twitch=True, youtube=True, twitch_connect=True)
    assert _visible_sections(panel) == ["YouTube", "Activity feed"]
    assert panel.twitch_connect.isVisibleTo(panel)
    texts = _visible_texts(panel)
    assert "Connect your Twitch account to use the Twitch sections." in texts
    assert "Connect Twitch" in texts
    link = next(b for b in panel.twitch_connect.findChildren(QPushButton)
                if b.text() == "Connect Twitch")
    with qtbot.waitSignal(panel.connect_clicked):
        link.click()


def test_folding_youtube_grows_feed(qtbot):
    """YDB-7."""
    panel = _shown(qtbot)
    panel.set_layout(twitch=False, youtube=True, twitch_connect=False)
    panel.youtube.body.setMinimumHeight(150)
    qtbot.waitUntil(lambda: panel.youtube.height() >= 150)
    before = panel.feed.height()
    with qtbot.waitSignal(panel.folded_changed) as sig:
        panel.youtube.set_folded(True)
    assert sig.args == [["YouTube"]]
    assert not panel.youtube.body.isVisibleTo(panel)
    qtbot.waitUntil(lambda: panel.feed.height() > before)


def test_feed_rows_have_platform_logo(qtbot):
    """YDB-8: each row starts with its platform's logo."""
    from chattersyn.models import Platform
    from chattersyn.services.twitch.dashboard import FeedEntry
    section = _feed(qtbot)
    ts = datetime(2026, 12, 4, 20, 0, 10, tzinfo=UTC)
    section.set_entries([
        FeedEntry(ts, "uce", "Erin", "sent a Super Chat: $5.00", Platform.YOUTUBE, "UCe"),
        FeedEntry(ts, "dave", "Dave", "cheered 100 bits")], "HH:mm:ss")
    yt, tw = section.list.item(0), section.list.item(1)
    assert not yt.icon().isNull() and not tw.icon().isNull()
    assert yt.icon().pixmap(16).toImage() != tw.icon().pixmap(16).toImage()


def test_entry_click_emits_entry(qtbot):
    from chattersyn.models import Platform
    from chattersyn.services.twitch.dashboard import FeedEntry
    section = _feed(qtbot)
    ts = datetime(2026, 12, 4, 20, 0, 10, tzinfo=UTC)
    entry = FeedEntry(ts, "uce", "Erin", "became a member", Platform.YOUTUBE, "UCe")
    section.set_entries([entry], "HH:mm:ss")
    with qtbot.waitSignal(section.entry_clicked) as blocker:
        qtbot.mouseClick(section.list.viewport(), Qt.MouseButton.LeftButton,
                         pos=_row_pos(section, 0))
    assert blocker.args == [entry]


# -- YouTube section widget (youtube-dashboard-section 3.2). -----------------------------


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
    """AVF-82: the same categories don't rebuild the list, so an open list keeps its choice."""
    section = _section(qtbot)
    section.category_combo.setCurrentIndex(section.category_combo.findData("20"))
    cleared = []
    monkeypatch.setattr(section.category_combo, "clear", lambda: cleared.append(True))
    section.set_categories(list(CATEGORIES))
    assert cleared == []
    assert section.category_combo.currentData() == "20"
    section.set_categories([("20", "Gaming")])  # a changed list is rebuilt
    assert cleared == [True]
