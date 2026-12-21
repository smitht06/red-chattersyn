"""twitch-dashboard-panel 3.1: showing and hiding the dashboard (TDB-2, 3, 4, 5, 6, 56)."""

import asyncio
import time
import types

import pytest
from PySide6.QtCore import QEvent, QSettings, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDockWidget, QPushButton

from chattersyn.config.settings import Settings
from chattersyn.core import tasks
from chattersyn.core.bus import bridge
from chattersyn.services.twitch import auth as twitch_auth
from chattersyn.ui import dashboard_controller as dc
from chattersyn.ui import twitch_permissions
from chattersyn.ui.main_window import MainWindow


def _make(tmp_path, tabs, hotkeys=None):
    data = {"tabs": tabs}
    if hotkeys:
        data["hotkeys"] = hotkeys
    w = MainWindow(Settings(data), demo=True,
                   qsettings=QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    for feed in list(w._feeds):
        feed.stop()
    w._feeds.clear()
    return w


@pytest.fixture
async def win(qapp, tmp_path):
    w = _make(tmp_path, [{"twitch_channel": "chan"}, {"youtube_target": "abc"}])
    yield w
    w.close()


def _press(w, seq):
    """Fire the registered shortcut whose key is `seq` (as the key press would)."""
    for shortcut in w._hotkey_shortcuts.values():
        if shortcut.key() == QKeySequence(seq):
            shortcut.activated.emit()
            return True
    return False


def _dock(w):
    return w.findChild(QDockWidget, "twitch_dashboard")


def test_hidden_by_default_and_docked_right(win):
    dock = _dock(win)
    assert dock is not None and dock.isHidden()
    assert not win._dashboard_action.isChecked()
    assert dock.allowedAreas() == Qt.DockWidgetArea.RightDockWidgetArea
    assert dock.features() == QDockWidget.DockWidgetFeature.NoDockWidgetFeatures
    assert win.dockWidgetArea(dock) == Qt.DockWidgetArea.RightDockWidgetArea


def test_hotkey_shows_panel_menu_checked_header_highlighted(win):
    """TDB-2."""
    assert _press(win, "Ctrl+D")
    assert win._dashboard_host.shown and not _dock(win).isHidden()
    assert win._dashboard_action.isChecked()
    assert all(t.header.dashboard_button.isChecked() for t in win._tabs)
    assert _press(win, "Ctrl+D")
    assert _dock(win).isHidden() and not win._dashboard_action.isChecked()


def test_header_button_hides_panel(win):
    """TDB-3."""
    win._dashboard_host.show_panel()
    button = win._tabs[0].header.dashboard_button
    button.click()
    assert _dock(win).isHidden()
    assert not button.isChecked() and not win._dashboard_action.isChecked()
    button.click()
    assert win._dashboard_host.shown and button.isChecked()


async def test_rebound_hotkey(qapp, tmp_path):
    """TDB-4."""
    w = _make(tmp_path, [{"twitch_channel": "chan"}], {"toggle_dashboard": "Ctrl+Shift+D"})
    try:
        assert not _press(w, "Ctrl+D")
        assert _press(w, "Ctrl+Shift+D")
        assert w._dashboard_host.shown
        assert w._tabs[0].header.dashboard_button.toolTip() == "Dashboard (Ctrl+Shift+D)"
    finally:
        w.close()


def test_rebinding_updates_tooltips(win):
    win._settings.set("hotkeys.toggle_dashboard", "")
    win._rebind_hotkeys()
    assert win._tabs[0].header.dashboard_button.toolTip() == "Dashboard"


def test_youtube_only_tab_button_enabled(win):
    """TDB-5: the header button works on a YouTube-only tab too."""
    twitch_tab, yt_tab = win._tabs
    assert twitch_tab.header.dashboard_button.isEnabled()
    button = yt_tab.header.dashboard_button
    assert button.isEnabled()
    assert button.toolTip() == "Dashboard (Ctrl+D)"
    win._notebook.setCurrentIndex(1)
    button.click()
    assert win._dashboard_host.shown and win._dashboard_action.isChecked()
    assert button.isChecked()


def test_tooltip_shows_hotkey(win):
    """YDB-1."""
    assert win._tabs[0].header.dashboard_button.toolTip() == "Dashboard (Ctrl+D)"


def test_accessible_name(win):
    """TDB-6."""
    assert win._tabs[0].header.dashboard_button.accessibleName() == "Dashboard"
    assert win._dashboard_action.text() == "Dashboard"


def test_close_button_hides_and_unchecks_menu(win):
    """TDB-56."""
    win._dashboard_action.trigger()
    panel = win._dashboard_host.dock.widget()
    panel.hide_button.click()
    assert _dock(win).isHidden()
    assert not win._dashboard_action.isChecked()


def test_tab_added_later_reflects_shown(win):
    win._dashboard_host.show_panel()
    tab = win.add_tab("late", None)
    assert tab.header.dashboard_button.isChecked()
    tab.header.dashboard_button.click()
    assert _dock(win).isHidden()
    assert not win._tabs[0].header.dashboard_button.isChecked()


async def test_relaunch_after_closing_while_shown_stays_consistent(qapp, tmp_path):
    """Saved window state must not leave the dock out of sync with menu/headers."""
    tabs = [{"twitch_channel": "chan"}]
    a = _make(tmp_path, tabs)
    a._dashboard_host.show_panel()
    a.close()
    b = _make(tmp_path, tabs)
    try:
        assert not _dock(b).isHidden()
        assert b._dashboard_host.shown
        assert b._dashboard_action.isChecked()
        assert b._tabs[0].header.dashboard_button.isChecked()
    finally:
        b.close()


# -- 3.2: detach, attach and remembered layout ------------------------------------------


def _host(w):
    return w._dashboard_host


def test_detach_makes_a_parentless_top_level_window(win):
    """TDB-7."""
    host = _host(win)
    host.show_panel()
    panel = host.dock.widget()
    host.detach()
    assert host.detached and host.shown
    assert _dock(win).isHidden()
    assert host.window.isVisible()
    assert panel.window() is host.window and host.window.parent() is None
    flags = host.window.windowFlags()
    assert (flags & Qt.WindowType.WindowType_Mask) == Qt.WindowType.Window  # not Tool
    assert not flags & Qt.WindowType.WindowStaysOnTopHint
    assert panel.detach_button.text() == "Attach"


def test_attach_button_docks_and_shows(win):
    """TDB-8."""
    host = _host(win)
    host.show_panel()
    panel = host.dock.widget()
    panel.detach_button.click()
    assert host.detached
    panel.detach_button.click()
    assert not host.detached and host.shown
    assert not _dock(win).isHidden() and not host.window.isVisible()
    assert panel.parent() is not host.window and _dock(win).widget() is panel
    assert panel.detach_button.text() == "Detach"


def test_closing_the_window_attaches(win):
    """TDB-9."""
    host = _host(win)
    host.show_panel()
    host.detach()
    host.window.close()
    assert not host.detached and host.shown
    assert not _dock(win).isHidden()


def test_hotkey_hides_then_shows_while_detached(win):
    """TDB-10."""
    host = _host(win)
    host.show_panel()
    host.detach()
    assert _press(win, "Ctrl+D")
    assert not host.shown and host.detached and not host.window.isVisible()
    assert _press(win, "Ctrl+D")
    assert host.shown and host.detached and host.window.isVisible()
    assert _dock(win).isHidden()


def test_title_follows_current_tab(win):
    """TDB-11."""
    host = _host(win)
    host.show_panel()
    host.detach()
    panel = host._panel
    win._notebook.setCurrentIndex(0)
    assert host.window.windowTitle() == "Dashboard — chan"
    assert panel.header_title.text() == "Dashboard — chan"
    win._notebook.setCurrentIndex(1)
    assert host.window.windowTitle() == "Dashboard"
    assert panel.header_title.text() == "Dashboard"
    win._notebook.setCurrentIndex(0)
    assert host.window.windowTitle() == "Dashboard — chan"


def test_ctrl_d_in_focused_detached_window_hides_it(win):
    """TDB-67: a real key event reaches the window's own shortcut."""
    host = _host(win)
    host.show_panel()
    host.detach()
    host.window.activateWindow()
    QTest.qWaitForWindowActive(host.window)
    QTest.keyClick(host.window, Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier)
    assert host.window.isHidden() and not host.shown
    shortcut = host._shortcut
    assert shortcut is not None and shortcut.parent() is host.window
    assert shortcut.key() == QKeySequence("Ctrl+D")
    shortcut.activated.emit()
    assert host.window.isVisible()


def test_ctrl_t_in_detached_window_opens_no_tab(win):
    """TDB-68: main-window shortcuts are window-scoped to the main window."""
    host = _host(win)
    host.show_panel()
    host.detach()
    before = len(win._tabs)
    QTest.keyClick(host.window, Qt.Key.Key_T, Qt.KeyboardModifier.ControlModifier)
    assert len(win._tabs) == before
    for shortcut in win._hotkey_shortcuts.values():
        assert shortcut.context() == Qt.ShortcutContext.WindowShortcut
        assert shortcut.parent() is win


def test_hotkey_cleared_removes_detached_shortcut(win):
    win._settings.set("hotkeys.toggle_dashboard", "")
    win._rebind_hotkeys()
    assert _host(win)._shortcut is None


def _ini(tmp_path):
    return QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat)


async def test_restart_docked_width_restored(qapp, tmp_path):
    """TDB-12."""
    tabs = [{"twitch_channel": "chan"}]
    a = _make(tmp_path, tabs)
    # Fits CI's offscreen screen (800x800): restoreGeometry shrinks a bigger
    # saved window to the screen, and the dock with it.
    a.resize(760, 600)
    a.show()
    a._dashboard_host.show_panel()
    a.resizeDocks([a._dashboard_host.dock], [300], Qt.Orientation.Horizontal)
    QTest.qWait(50)
    assert abs(a._dashboard_host.dock.width() - 300) <= 2
    a.close()
    assert _ini(tmp_path).value("dashboard/dock_width", type=int) == a._dashboard_host.dock.width()
    b = _make(tmp_path, tabs)
    try:
        b.show()
        QTest.qWait(50)
        assert b._dashboard_host.shown and not _dock(b).isHidden()
        assert abs(_dock(b).width() - 300) <= 2
        assert b._dashboard_action.isChecked()
    finally:
        b.close()


async def test_restart_detached_size_restored(qapp, tmp_path):
    """TDB-13."""
    tabs = [{"twitch_channel": "chan"}]
    a = _make(tmp_path, tabs)
    a._dashboard_host.show_panel()
    a._dashboard_host.detach()
    a._dashboard_host.window.resize(500, 700)
    a.close()
    b = _make(tmp_path, tabs)
    try:
        host = b._dashboard_host
        assert host.detached and host.shown and host.window.isVisible()
        assert _dock(b).isHidden()
        assert (host.window.width(), host.window.height()) == (500, 700)
        assert host.window.parent() is None
        assert host.window.windowTitle() == "Dashboard — chan"
        assert host._panel.detach_button.text() == "Attach"
    finally:
        b.close()


async def test_restart_hidden_stays_hidden(qapp, tmp_path):
    """TDB-14."""
    tabs = [{"twitch_channel": "chan"}]
    a = _make(tmp_path, tabs)
    a._dashboard_host.show_panel()
    a._dashboard_host.hide_panel()
    a.close()
    b = _make(tmp_path, tabs)
    try:
        assert not b._dashboard_host.shown and _dock(b).isHidden()
        assert not b._dashboard_action.isChecked()
    finally:
        b.close()


async def test_first_show_is_320_wide_with_260_minimum(qapp, tmp_path):
    """TDB-15."""
    w = _make(tmp_path, [{"twitch_channel": "chan"}])
    try:
        w.resize(1200, 800)
        w.show()
        w._dashboard_host.show_panel()
        QTest.qWait(50)
        assert abs(_dock(w).width() - 320) <= 2
        assert w._dashboard_host._panel.minimumWidth() == 260
    finally:
        w.close()


async def test_quitting_while_detached_keeps_detached_saved(qapp, tmp_path):
    """Review Focus 5: the close on quit is not an Attach."""
    tabs = [{"twitch_channel": "chan"}]
    a = _make(tmp_path, tabs)
    a._dashboard_host.show_panel()
    a._dashboard_host.detach()
    a.close()
    assert a._dashboard_host.detached and not a._dashboard_host.window.isVisible()
    s = _ini(tmp_path)
    assert s.value("dashboard/detached", type=bool) is True
    assert s.value("dashboard/shown", type=bool) is True


async def test_folded_sections_restored_as_final_list(qapp, tmp_path):
    tabs = [{"twitch_channel": "chan"}]
    a = _make(tmp_path, tabs)
    a._dashboard_host.show_panel()
    panel = a._dashboard_host._panel
    names = [s.title for s in panel.sections()][:2]
    panel.set_folded(names)
    a.close()
    assert _ini(tmp_path).value("dashboard/folded") == names
    b = _make(tmp_path, tabs)
    try:
        assert b._dashboard_host._panel.folded_titles() == names
    finally:
        b.close()


async def test_nothing_folded_restores_nothing_folded(qapp, tmp_path):
    tabs = [{"twitch_channel": "chan"}]
    a = _make(tmp_path, tabs)
    a._dashboard_host.show_panel()
    a._dashboard_host._panel.set_folded(["Activity feed"])
    a._dashboard_host._panel.set_folded([])
    a.close()
    b = _make(tmp_path, tabs)
    try:
        assert b._dashboard_host._panel.folded_titles() == []
    finally:
        b.close()


# -- 4.1: follow the tab, account states, stream info refresh ------------------------

class FakeHelix:
    def __init__(self):
        self.info = {
            "alice": {"title": "Alice title", "game_id": "1", "game_name": "Chess"},
            "bob": {"title": "Bob title", "game_id": "2", "game_name": "Go"},
            "carol": {"title": "Carol title", "game_id": "3", "game_name": "Art"},
        }
        self.follow = {"alice": 11, "bob": 22, "carol": 33}
        self.calls = []
        self.gates = {}  # login -> Event the channel_info answer waits for
        self.fail = ""
        self.unknown = set()
        self.shield = False
        self.acted = []  # quick-action calls, in order
        self.act_fail = ""
        self.categories = [{"id": "27471", "name": "Minecraft"},
                           {"id": "99", "name": "Minecraft Dungeons"}]

    async def user_by_login(self, login):
        if login in self.unknown:
            return None
        return {"id": login}

    async def channel_info(self, broadcaster_id):
        self.calls.append(("info", broadcaster_id))
        gate = self.gates.get(broadcaster_id)
        if gate is not None:
            await gate.wait()
        return self.info[broadcaster_id]

    async def channel_followers(self, broadcaster_id):
        self.calls.append(("followers", broadcaster_id))
        return self.follow[broadcaster_id]

    async def modify_channel(self, broadcaster_id, *, title=None, game_id=None):
        self.calls.append(("modify", broadcaster_id, title, game_id))
        if self.fail:
            raise RuntimeError(self.fail)

    async def search_categories(self, query):
        self.calls.append(("search", query))
        return [r for r in self.categories if query.casefold() in r["name"].casefold()]

    async def shield_mode(self, *args):
        self.calls.append(("shield",))
        return self.shield

    async def _act(self, *call):
        self.acted.append(call)
        if self.act_fail:
            raise RuntimeError(self.act_fail + "\nsecond line")

    async def start_commercial(self, b, length):
        await self._act("ad", b, length)

    async def create_marker(self, user_id):
        await self._act("marker", user_id)

    async def start_raid(self, b, to):
        await self._act("raid", b, to)

    async def cancel_raid(self, b):
        await self._act("cancel_raid", b)

    async def set_shield_mode(self, b, m, active):
        await self._act("set_shield", b, m, active)
        self.shield = active

    async def update_chat_settings(self, b, m, **fields):
        await self._act("chat", b, m, tuple(sorted(fields.items())))

    def count(self, kind):
        return sum(1 for c in self.calls if c[0] == kind)


@pytest.fixture
async def dwin(qapp, tmp_path):
    w = _make(tmp_path, [{"twitch_channel": "alice"}, {"twitch_channel": "bob"},
                         {"twitch_channel": "carol"}, {"youtube_target": "abc"}])
    helix = FakeHelix()
    w._twitch = types.SimpleNamespace(
        helix=helix, tokens=types.SimpleNamespace(login="me", user_id="1", scopes=[]))
    w.fake = helix
    w._notebook.setCurrentIndex(0)
    yield w
    w.close()


async def _settle():
    for _ in range(20):
        pending = tasks.running()
        if not pending:
            return
        await asyncio.gather(*pending, return_exceptions=True)
        await asyncio.sleep(0)


def _go(w, index):
    w._notebook.setCurrentIndex(index)


def _page(w):
    """What the panel shows for the Twitch side: the Connect Twitch line
    ("no_account"), the Twitch sections ("content"), or neither ("no_channel")."""
    panel = w._dashboard_host.panel
    if panel.twitch_connect.isVisibleTo(panel):
        return "no_account"
    return "content" if panel.stream_info.isVisibleTo(panel) else "no_channel"


def _info(w):
    return w._dashboard_host.panel.stream_info


async def test_switching_tabs_shows_bobs_values(dwin):
    """TDB-16."""
    dwin._dashboard_host.show_panel()
    await _settle()
    assert _info(dwin).title_edit.text() == "Alice title"
    _go(dwin, 1)
    await _settle()
    assert _info(dwin).title_edit.text() == "Bob title"
    assert _info(dwin).category_edit.text() == "Go"
    assert "22" in _info(dwin).followers_label.text()


async def test_poll_round_reads_only_the_shown_channel(dwin):
    """TDB-24."""
    dwin._dashboard_host.show_panel()
    await _settle()
    dwin.fake.calls.clear()
    for name in ("alice", "bob", "carol"):
        dwin._apply_twitch_stream(name, {"title": "t", "viewer_count": 5, "started_at": ""})
    dc.on_poll_round(dwin)
    await _settle()
    assert dwin.fake.calls == [("info", "alice"), ("followers", "alice")] or \
        sorted(dwin.fake.calls) == [("followers", "alice"), ("info", "alice")]


async def test_offline_channel_shows_values_before_any_check(dwin):
    """TDB-57."""
    dwin._dashboard_host.show_panel()
    _go(dwin, 2)
    await _settle()
    assert _info(dwin).title_edit.text() == "Carol title"
    assert "33" in _info(dwin).followers_label.text()
    assert _info(dwin).state_label.text() == "Offline"


async def test_live_state_follows_cached_stream_on_switch(dwin):
    dwin._dashboard_host.show_panel()
    dwin._apply_twitch_stream("bob", {"title": "t", "viewer_count": 7,
                                      "started_at": "2026-01-01T00:00:00Z"})
    assert _info(dwin).state_label.text() == "Offline"  # alice is shown
    _go(dwin, 1)
    assert _info(dwin).state_label.text() == "Live"
    assert "7" in _info(dwin).viewers_label.text()
    dwin._apply_twitch_stream("bob", None)
    assert _info(dwin).state_label.text() == "Offline"


async def test_hidden_panel_makes_no_reads(dwin):
    """TDB-70."""
    dc.on_current_tab(dwin)
    for name in ("alice", "bob"):
        dwin._apply_twitch_stream(name, {"title": "t", "viewer_count": 5, "started_at": ""})
    dc.on_poll_round(dwin)
    _go(dwin, 1)
    _go(dwin, 0)
    await _settle()
    assert dwin.fake.calls == []
    dwin._dashboard_host.show_panel()
    await _settle()
    assert dwin.fake.count("info") == 1


async def test_answer_for_previous_channel_is_dropped(dwin):
    dwin.fake.gates["alice"] = asyncio.Event()
    dwin._dashboard_host.show_panel()
    await asyncio.sleep(0.01)  # alice's read is waiting at its gate
    _go(dwin, 1)
    await asyncio.sleep(0.01)
    assert _info(dwin).title_edit.text() == "Bob title"
    dwin.fake.gates["alice"].set()
    await _settle()
    assert _info(dwin).title_edit.text() == "Bob title"
    assert "22" in _info(dwin).followers_label.text()


async def test_answer_after_hiding_is_dropped(dwin):
    dwin.fake.gates["alice"] = asyncio.Event()
    dwin._dashboard_host.show_panel()
    await asyncio.sleep(0.01)
    dwin._dashboard_host.hide_panel()
    dwin.fake.gates["alice"].set()
    await _settle()
    assert _info(dwin).title_edit.text() == ""


async def test_connect_twitch_link_opens_the_chooser(dwin, monkeypatch):
    """TDB-1."""
    dwin._twitch.tokens = None
    dc.on_account_changed(dwin)
    assert _page(dwin) == "no_account"
    asked = []
    monkeypatch.setattr(twitch_permissions, "choose_level",
                        lambda parent: asked.append(parent))
    button = next(b for b in dwin._dashboard_host.panel.findChildren(QPushButton)
                  if b.text() == "Connect Twitch")
    button.click()
    assert asked == [dwin]


async def test_account_change_swaps_page_without_restart(dwin):
    """TDB-19."""
    dwin._twitch.tokens = None
    dwin._dashboard_host.show_panel()
    dc.on_account_changed(dwin)
    await _settle()
    assert _page(dwin) == "no_account" and dwin.fake.calls == []
    dwin._twitch.tokens = types.SimpleNamespace(login="me", user_id="1", scopes=[])
    dc.on_account_changed(dwin)
    await _settle()
    assert _page(dwin) == "content"
    assert _info(dwin).title_edit.text() == "Alice title"
    _go(dwin, 3)
    assert _page(dwin) == "no_channel"
    dwin._twitch.tokens = None
    dc.on_account_changed(dwin)
    assert _page(dwin) == "no_channel"  # TDB-18: no Twitch channel, no Connect line


async def test_unsaved_title_restored_after_tab_round_trip(dwin):
    """TDB-71."""
    dwin._dashboard_host.show_panel()
    await _settle()
    _info(dwin).title_edit.setText("my edit")
    _info(dwin).title_edit.textEdited.emit("my edit")
    assert _info(dwin).edited_fields() == {"title"}
    _go(dwin, 1)
    await _settle()
    assert _info(dwin).title_edit.text() == "Bob title"
    assert _info(dwin).edited_fields() == set()
    _go(dwin, 0)
    await _settle()
    assert _info(dwin).title_edit.text() == "my edit"
    assert _info(dwin).edited_fields() == {"title"}


async def test_switching_tabs_dismisses_armed_confirmation(dwin):
    dwin._dashboard_host.show_panel()
    qa = dwin._dashboard_host.panel.quick_actions
    qa.confirm_row.show()
    _go(dwin, 1)
    assert qa.confirm_row.isHidden()


# -- 4.2: saving, roles, Grant permission --------------------------------------------

def _qa(w):
    return w._dashboard_host.panel.quick_actions


def _as_broadcaster(w, scopes=None, channel="alice"):
    w._twitch.tokens = types.SimpleNamespace(
        login=channel, user_id="1",
        scopes=list(twitch_auth.SCOPES if scopes is None else scopes))


def _type_title(w, text):
    _info(w).title_edit.setText(text)
    _info(w).title_edit.textEdited.emit(text)


def _type_category(w, text):
    _info(w).category_edit.setText(text)
    _info(w).category_edit.textEdited.emit(text)


async def _shown(w):
    w._dashboard_host.show_panel()
    await _settle()


def _rows(w):
    return w._tabs[0].message_model.rowCount()


async def test_enter_saves_only_the_edited_title(dwin):
    """TDB-25, TDB-58."""
    _as_broadcaster(dwin)
    await _shown(dwin)
    before = _rows(dwin)
    _type_title(dwin, "Speedrun night")
    _info(dwin).title_edit.returnPressed.emit()
    await _settle()
    assert [c for c in dwin.fake.calls if c[0] == "modify"] == [
        ("modify", "alice", "Speedrun night", None)]
    assert _info(dwin).status.text() == "Title set to Speedrun night."
    assert _info(dwin).edited_fields() == set()
    assert _info(dwin).title_edit.text() == "Speedrun night"
    assert _rows(dwin) == before


async def test_typed_category_resolves_and_saves_the_id(dwin):
    """TDB-27."""
    _as_broadcaster(dwin)
    await _shown(dwin)
    _type_category(dwin, "minecraft")
    _info(dwin).save_button.click()
    await _settle()
    assert ("modify", "alice", None, "27471") in dwin.fake.calls
    assert _info(dwin).status.text() == "Category set to Minecraft."
    assert _info(dwin).category_edit.text() == "Minecraft"
    assert _info(dwin).edited_fields() == set()


async def test_picked_suggestion_uses_its_id_without_a_search(dwin):
    _as_broadcaster(dwin)
    await _shown(dwin)
    _info(dwin).set_suggestions([{"id": "99", "name": "Minecraft Dungeons"}])
    _info(dwin)._picked("Minecraft Dungeons")
    dwin.fake.calls.clear()
    _info(dwin).save_button.click()
    await _settle()
    assert dwin.fake.calls == [("modify", "alice", None, "99")]
    assert _info(dwin).status.text() == "Category set to Minecraft Dungeons."


async def test_title_and_category_saved_together(dwin):
    _as_broadcaster(dwin)
    await _shown(dwin)
    _type_title(dwin, "New")
    _type_category(dwin, "minecraft")
    _info(dwin).save_button.click()
    await _settle()
    assert [c for c in dwin.fake.calls if c[0] == "modify"] == [
        ("modify", "alice", "New", "27471")]
    assert _info(dwin).status.text() == "Title set to New. Category set to Minecraft."


async def test_unknown_category_saves_nothing(dwin):
    _as_broadcaster(dwin)
    await _shown(dwin)
    _type_title(dwin, "New")
    _type_category(dwin, "zzzz")
    _info(dwin).save_button.click()
    await _settle()
    assert not [c for c in dwin.fake.calls if c[0] == "modify"]
    assert _info(dwin).status.text() == "No Twitch category matches zzzz."
    assert _info(dwin).edited_fields() == {"title", "category"}


async def test_save_failure_shows_first_line(dwin):
    _as_broadcaster(dwin)
    await _shown(dwin)
    dwin.fake.fail = "nope\nsecond line"
    _type_title(dwin, "New")
    _info(dwin).save_button.click()
    await _settle()
    assert _info(dwin).status.text() == "Save failed: nope"
    assert _info(dwin).edited_fields() == {"title"}


async def test_save_result_for_a_left_channel_paints_nothing(dwin):
    _as_broadcaster(dwin)
    await _shown(dwin)
    _type_title(dwin, "New")
    _info(dwin).save_button.click()
    _go(dwin, 1)
    await _settle()
    assert _info(dwin).title_edit.text() == "Bob title"
    assert _info(dwin).status.text() == ""


async def test_category_suggestions_are_debounced(dwin):
    _as_broadcaster(dwin)
    await _shown(dwin)
    _type_category(dwin, "mine")
    _type_category(dwin, "minec")
    assert dwin.fake.count("search") == 0
    timer = dc._state(dwin).suggest_timer
    assert timer.isActive()
    deadline = time.monotonic() + 5
    while timer.isActive() and time.monotonic() < deadline:
        QTest.qWait(10)  # the debounce timer itself, not a fixed wall-clock wait
    await _settle()
    assert [c for c in dwin.fake.calls if c[0] == "search"] == [("search", "minec")]
    assert _info(dwin).suggestion_names() == ["Minecraft", "Minecraft Dungeons"]


async def test_no_suggestions_when_category_not_usable(dwin):
    _as_broadcaster(dwin, scopes=[])
    await _shown(dwin)
    _type_category(dwin, "mine")
    QTest.qWait(450)
    await _settle()
    assert dwin.fake.count("search") == 0


async def test_moderator_sees_broadcaster_only_controls_greyed(dwin):
    """TDB-43."""
    dwin._moderation.set_twitch_mod("alice", True)
    await _shown(dwin)
    info, qa = _info(dwin), _qa(dwin)
    for widget in (info.title_edit, info.category_edit, qa.ad_button, qa.marker_button,
                   qa.raid_button):
        assert not widget.isEnabled()
    assert info.title_edit.toolTip() == "Only the broadcaster can change the title"
    assert info.category_edit.toolTip() == "Only the broadcaster can change the category"
    assert qa.ad_button.toolTip() == "Only the broadcaster can run ads"
    assert qa.marker_button.toolTip() == "Only the broadcaster can add stream markers"
    assert qa.raid_button.toolTip() == "Only the broadcaster can raid"
    assert not info.save_button.isEnabled() and not info.revert_button.isEnabled()


async def test_viewer_has_everything_greyed(dwin):
    """TDB-44."""
    await _shown(dwin)
    info, qa = _info(dwin), _qa(dwin)
    assert not info.title_edit.isEnabled() and not info.category_edit.isEnabled()
    for widget in (qa.ad_button, qa.marker_button, qa.raid_button, qa.shield_toggle,
                   qa.slow_toggle, qa.followers_toggle, qa.subs_toggle, qa.emote_toggle):
        assert not widget.isEnabled()
    assert qa.shield_toggle.toolTip() == (
        "Only the broadcaster and moderators can turn on Shield Mode")


async def test_roles_follow_userstate_and_live(dwin):
    _as_broadcaster(dwin)
    await _shown(dwin)
    assert _info(dwin).title_edit.isEnabled()
    assert not _qa(dwin).ad_button.isEnabled()
    assert _qa(dwin).ad_button.toolTip() == "Only while live"
    dwin._apply_twitch_stream("alice", {"title": "t", "viewer_count": 1,
                                        "started_at": "2026-01-01T00:00:00Z"})
    assert _qa(dwin).ad_button.isEnabled()
    dwin._apply_twitch_stream("alice", None)
    assert not _qa(dwin).ad_button.isEnabled()
    dwin._twitch.tokens.login = "me"
    dwin._twitch.tokens.scopes = list(twitch_auth.SCOPES)
    assert _info(dwin).title_edit.isEnabled()  # stale until an input changes
    dc.on_account_changed(dwin)
    assert not _info(dwin).title_edit.isEnabled()


async def test_grant_link_shown_at_moderate_level_and_offline(dwin):
    """TDB-45, TDB-74."""
    _as_broadcaster(dwin, scopes=twitch_auth.LEVELS["moderate"])
    await _shown(dwin)
    assert dwin.fake.count("modify") == 0
    assert not _info(dwin).grant_button.isHidden()
    assert not _qa(dwin).grant_button.isHidden()
    assert _info(dwin).grant_button.text() == "Grant permission"
    assert not _info(dwin).title_edit.isEnabled()


async def test_grant_click_asks_for_level_plus_existing_scopes(dwin, monkeypatch):
    """TDB-46."""
    existing = list(twitch_auth.LEVELS["moderate"]) + ["user:read:email"]
    _as_broadcaster(dwin, scopes=existing)
    requested, opened = [], []

    class Auth:
        async def begin_flow(self, scopes=None):
            requested.append(scopes)
            return "http://example"

        async def wait_for_code(self):
            dwin._twitch.tokens.scopes = list(twitch_auth.SCOPES)
            return dwin._twitch.tokens

    async def reconnect():
        return True

    dwin._twitch.auth = Auth()
    dwin._twitch.reconnect = reconnect
    monkeypatch.setattr("chattersyn.ui.account_controller.QDesktopServices",
                        types.SimpleNamespace(openUrl=opened.append))
    bridge.auth_state.connect(dwin._on_auth_state)  # demo windows skip it; production has it
    await _shown(dwin)
    before = _rows(dwin)
    try:
        _info(dwin).grant_button.click()
        await _settle()
    finally:
        bridge.auth_state.disconnect(dwin._on_auth_state)
    assert requested == [twitch_auth.grant_scopes(twitch_auth.BROADCAST_SCOPE, existing)]
    assert _info(dwin).title_edit.isEnabled()
    assert _info(dwin).grant_button.isHidden() and _qa(dwin).grant_button.isHidden()
    assert not [c for c in dwin.fake.calls if c[0] in ("modify", "search")]
    assert _rows(dwin) == before


async def test_quick_actions_grant_click_uses_its_scope(dwin, monkeypatch):
    _as_broadcaster(dwin, scopes=twitch_auth.LEVELS["moderate"])
    requested = []

    class Auth:
        async def begin_flow(self, scopes=None):
            requested.append(scopes)
            return "http://example"

        async def wait_for_code(self):
            return None  # declined

    dwin._twitch.auth = Auth()
    monkeypatch.setattr("chattersyn.ui.account_controller.QDesktopServices",
                        types.SimpleNamespace(openUrl=lambda url: None))
    await _shown(dwin)
    before = _rows(dwin)
    _qa(dwin).grant_button.click()
    await _settle()
    assert len(requested) == 1
    assert not _info(dwin).title_edit.isEnabled()  # declined: nothing changed
    assert _rows(dwin) == before


async def test_shutdown_stops_the_suggestion_timer(dwin):
    _as_broadcaster(dwin)
    await _shown(dwin)
    _type_category(dwin, "mine")
    timer = dc._state(dwin).suggest_timer
    assert timer.isActive()
    dwin.close()
    assert not timer.isActive()


# -- 4.3: quick actions ---------------------------------------------------------------

from chattersyn.services.twitch.mapper import RoomState  # noqa: E402
from chattersyn.ui import dashboard_actions as da  # noqa: E402

LIVE = {"title": "t", "viewer_count": 1, "started_at": "2026-01-01T00:00:00Z"}


async def _ready(w, live=True):
    _as_broadcaster(w)
    if live:
        w._apply_twitch_stream("alice", LIVE)
    await _shown(w)
    return _qa(w)


def _roomstate(w, channel, **state):
    w._on_bridge_event(RoomState(channel=channel, state=state))


async def _ask_and_confirm(w, qa, button):
    button.click()
    qa.confirm_yes.click()
    await _settle()


async def test_confirmed_ad_starts_a_commercial(dwin):
    """TDB-30."""
    qa = await _ready(dwin)
    qa.ad_length.setCurrentIndex(qa.ad_length.findData(90))
    await _ask_and_confirm(dwin, qa, qa.ad_button)
    assert dwin.fake.acted == [("ad", "alice", 90)]
    assert qa.status.text() == "Commercial started (90 s)."


async def test_ad_length_is_remembered_across_windows(qapp, tmp_path):
    """TDB-32."""
    a = _make(tmp_path, [{"twitch_channel": "alice"}])
    dc._state(a)
    _qa(a).ad_length.setCurrentIndex(_qa(a).ad_length.findData(120))
    a.close()
    b = _make(tmp_path, [{"twitch_channel": "alice"}])
    try:
        dc._state(b)
        assert _qa(b).ad_length.currentData() == 120
    finally:
        b.close()


async def test_marker(dwin):
    """TDB-33."""
    qa = await _ready(dwin)
    qa.marker_button.click()
    await _settle()
    assert dwin.fake.acted == [("marker", "alice")]
    assert qa.status.text() == "Stream marker added."


async def test_raid_then_cancel_then_raid_again(dwin):
    """TDB-34, TDB-35."""
    qa = await _ready(dwin)
    qa.raid_target.setText("#Bob")
    await _ask_and_confirm(dwin, qa, qa.raid_button)
    assert dwin.fake.acted == [("raid", "alice", "bob")]
    assert qa.status.text() == "Raiding bob."
    assert qa.raid_button.isHidden() and not qa.cancel_raid_button.isHidden()
    qa.cancel_raid_button.click()
    await _settle()
    assert dwin.fake.acted[-1] == ("cancel_raid", "alice")
    assert qa.status.text() == "Raid cancelled."
    assert not qa.raid_button.isHidden() and qa.cancel_raid_button.isHidden()
    assert not da._state(dwin).timers["alice"].isActive()


async def test_raid_countdown_ends_after_90_seconds(dwin):
    """TDB-36."""
    qa = await _ready(dwin)
    qa.raid_target.setText("bob")
    await _ask_and_confirm(dwin, qa, qa.raid_button)
    timer = da._state(dwin).timers["alice"]
    assert timer.isSingleShot() and timer.interval() == 90_000 == da.RAID_COUNTDOWN_MS
    assert timer.isActive()
    timer.timeout.emit()
    assert not qa.raid_button.isHidden() and qa.cancel_raid_button.isHidden()


async def test_raid_pending_is_per_channel(dwin):
    qa = await _ready(dwin)
    qa.raid_target.setText("bob")
    await _ask_and_confirm(dwin, qa, qa.raid_button)
    _go(dwin, 1)
    assert not qa.raid_button.isHidden()
    _go(dwin, 0)
    assert qa.raid_button.isHidden() and not qa.cancel_raid_button.isHidden()


async def test_unknown_raid_target(dwin):
    qa = await _ready(dwin)
    dwin.fake.unknown.add("nobody")
    qa.raid_target.setText("nobody")
    await _ask_and_confirm(dwin, qa, qa.raid_button)
    assert qa.status.text() == "Raid failed: no Twitch channel named nobody."
    assert dwin.fake.acted == [] and not qa.raid_button.isHidden()


async def test_raid_suggestions_are_the_open_twitch_tabs(dwin):
    await _ready(dwin)
    dwin._twitch.part = lambda channel: None
    assert set(_qa(dwin)._raid_model.stringList()) == {"alice", "bob", "carol"}
    dwin._close_tab(1)
    assert set(_qa(dwin)._raid_model.stringList()) == {"alice", "carol"}


async def test_failure_text_uses_first_line(dwin):
    qa = await _ready(dwin)
    dwin.fake.act_fail = "boom"
    qa.marker_button.click()
    await _settle()
    assert qa.status.text() == "Add marker failed: boom"
    await _ask_and_confirm(dwin, qa, qa.ad_button)
    assert qa.status.text() == "Run ad failed: boom"


async def test_shield_click_turns_it_on(dwin):
    """TDB-38."""
    qa = await _ready(dwin)
    assert qa.shield_state() is False
    qa.shield_toggle.click()
    await _settle()
    assert ("set_shield", "alice", "1", True) in dwin.fake.acted
    assert qa.shield_state() is True and qa.shield_toggle.isChecked()
    assert qa.status.text() == "Shield mode on."


async def test_shield_state_read_on_tab_switch(dwin):
    """TDB-39."""
    qa = await _ready(dwin)
    _as_broadcaster(dwin, channel="bob")
    dwin.fake.shield = True
    _go(dwin, 1)
    await _settle()
    assert qa.shield_state() is True


async def test_viewer_makes_no_shield_read(dwin):
    """TDB-72."""
    await _shown(dwin)
    assert dwin.fake.count("shield") == 0
    assert _qa(dwin).shield_state() is None


async def test_slow_mode_on_sends_the_field_value(dwin):
    """TDB-40."""
    qa = await _ready(dwin)
    qa.slow_value.setValue(10)
    qa.slow_value.editingFinished.emit()
    dwin.fake.acted.clear()
    qa.slow_toggle.click()
    await _settle()
    assert dwin.fake.acted == [
        ("chat", "alice", "1", (("slow_mode", True), ("slow_mode_wait_time", 10)))]
    assert qa.status.text() == "Slow mode on (10 s)."
    assert not qa.slow_toggle.isChecked()  # never flips locally: waits for ROOMSTATE


async def test_roomstate_updates_toggles_and_partial_keeps_others(dwin):
    """TDB-41, TDB-61."""
    qa = await _ready(dwin)
    _roomstate(dwin, "alice", slow=15, followers_only=-1, subs_only=False, emote_only=False)
    assert qa.slow_toggle.isChecked() and qa.slow_value.value() == 15
    _roomstate(dwin, "alice", emote_only=True)
    assert qa.emote_toggle.isChecked() and qa.slow_toggle.isChecked()
    _roomstate(dwin, "bob", subs_only=True)  # not the shown channel
    assert not qa.subs_toggle.isChecked()
    _go(dwin, 1)
    assert qa.subs_toggle.isChecked() and not qa.emote_toggle.isChecked()
    _go(dwin, 2)
    assert not qa.subs_toggle.isChecked()


async def test_followers_on_then_click_turns_off(dwin):
    """TDB-42."""
    qa = await _ready(dwin)
    _roomstate(dwin, "alice", followers_only=5)
    qa.followers_toggle.click()
    await _settle()
    assert dwin.fake.acted == [("chat", "alice", "1", (("follower_mode", False),))]
    assert qa.status.text() == "Followers-only mode off."


async def test_followers_zero_and_toggles_texts(dwin):
    qa = await _ready(dwin)
    qa.followers_value.setValue(0)
    qa.followers_toggle.click()
    await _settle()
    assert dwin.fake.acted[-1] == ("chat", "alice", "1", (
        ("follower_mode", True), ("follower_mode_duration", 0)))
    assert qa.status.text() == "Followers-only mode on (any follower)."
    qa.subs_toggle.click()
    await _settle()
    assert qa.status.text() == "Subscribers-only mode on."
    assert dwin.fake.acted[-1][3] == (("subscriber_mode", True),)
    qa.emote_toggle.click()
    await _settle()
    assert qa.status.text() == "Emote-only mode on."
    dwin.fake.act_fail = "nope"
    qa.emote_toggle.click()
    await _settle()
    assert qa.status.text() == "Emote-only mode failed: nope"


async def test_new_slow_value_while_on_is_sent_once(dwin):
    """TDB-60."""
    qa = await _ready(dwin)
    _roomstate(dwin, "alice", slow=30)
    qa.slow_value.setValue(60)
    qa.slow_value.editingFinished.emit()
    qa.slow_value.editingFinished.emit()  # Enter then focus-out
    await _settle()
    assert dwin.fake.acted == [
        ("chat", "alice", "1", (("slow_mode", True), ("slow_mode_wait_time", 60)))]
    assert qa.status.text() == "Slow mode on (60 s)."


async def test_value_while_off_is_remembered_not_sent(dwin):
    """TDB-62."""
    qa = await _ready(dwin)
    qa.followers_value.setValue(30)
    qa.followers_value.editingFinished.emit()
    await _settle()
    assert dwin.fake.acted == []
    assert dwin._qsettings.value("dashboard/followers_minutes", type=int) == 30
    dwin.close()


async def test_defaults_and_remembered_values_load_at_startup(qapp, tmp_path):
    a = _make(tmp_path, [{"twitch_channel": "alice"}])
    dc._state(a)
    assert _qa(a).slow_value.value() == 30 and _qa(a).followers_value.value() == 10
    _qa(a).followers_value.setValue(45)
    _qa(a).followers_value.editingFinished.emit()
    a.close()
    b = _make(tmp_path, [{"twitch_channel": "alice"}])
    try:
        dc._state(b)
        assert _qa(b).followers_value.value() == 45
    finally:
        b.close()


async def test_no_action_adds_a_chat_row(dwin):
    """TDB-49."""
    qa = await _ready(dwin)
    before = _rows(dwin)
    qa.marker_button.click()
    await _ask_and_confirm(dwin, qa, qa.ad_button)
    qa.raid_target.setText("bob")
    await _ask_and_confirm(dwin, qa, qa.raid_button)
    qa.cancel_raid_button.click()
    qa.shield_toggle.click()
    qa.slow_toggle.click()
    qa.subs_toggle.click()
    await _settle()
    dwin.fake.act_fail = "boom"
    qa.marker_button.click()
    qa.emote_toggle.click()
    qa.shield_toggle.click()
    await _settle()
    assert _rows(dwin) == before


async def test_shutdown_leaves_no_active_timer(dwin):
    qa = await _ready(dwin)
    qa.raid_target.setText("bob")
    await _ask_and_confirm(dwin, qa, qa.raid_button)
    timers = list(da._state(dwin).timers.values())
    assert any(t.isActive() for t in timers)
    dwin.close()
    assert not any(t.isActive() for t in timers)


async def test_followers_zero_is_remembered_across_windows(qapp, tmp_path):
    """TDB-62: 0 means "any follower" and must survive a restart."""
    a = _make(tmp_path, [{"twitch_channel": "alice"}])
    dc._state(a)
    _qa(a).followers_value.setValue(0)
    _qa(a).followers_value.editingFinished.emit()
    a.close()
    b = _make(tmp_path, [{"twitch_channel": "alice"}])
    try:
        dc._state(b)
        assert _qa(b).followers_value.value() == 0
    finally:
        b.close()


# -- 4.4: activity feed ---------------------------------------------------------------

from chattersyn.services.twitch import parse  # noqa: E402
from chattersyn.services.twitch.mapper import TwitchMapper  # noqa: E402


def _notice(channel, msg_id, login="carol", name="Carol", params="", text=""):
    tail = f" :{text}" if text else ""
    line = (f"@display-name={name};id=n-{login}-{msg_id};login={login};msg-id={msg_id};"
            f"room-id=1;tmi-sent-ts=1620000000000;system-msg=Twitch\\ssays\\shi;{params}"
            f"user-id=9 :tmi.twitch.tv USERNOTICE #{channel}{tail}")
    irc = parse.parse_irc_line(line)
    assert irc is not None
    return TwitchMapper().map(irc, channel)


def _raid(channel, login="carol", name="Carol"):
    return _notice(channel, "raid", login, name,
                   f"msg-param-viewerCount=12;msg-param-login={login};"
                   f"msg-param-displayName={name};")


def _sub(channel):
    return _notice(channel, "sub", "dave", "Dave",
                   "msg-param-sub-plan=1000;msg-param-cumulative-months=1;", "hi")


def _feed_texts(w):
    lst = w._dashboard_host.panel.feed.list
    return [lst.item(i).text() for i in range(lst.count())]


async def test_feed_is_per_channel(dwin):
    """TDB-51."""
    await _shown(dwin)
    dwin._on_bridge_message(_raid("bob"))
    assert _feed_texts(dwin) == ["No activity yet."]
    assert len(dc._state(dwin).feed.entries("alice")) == 0
    _go(dwin, 1)
    assert any("Carol raided with 12 viewers" in t for t in _feed_texts(dwin))
    _go(dwin, 0)
    assert _feed_texts(dwin) == ["No activity yet."]


async def test_event_in_shown_channel_paints_at_once(dwin):
    await _shown(dwin)
    dwin._on_bridge_message(_raid("alice"))
    assert len(_feed_texts(dwin)) == 1 and "raided" in _feed_texts(dwin)[0]


async def test_new_window_starts_with_empty_feeds(qapp, tmp_path):
    """TDB-53."""
    a = _make(tmp_path, [{"twitch_channel": "alice"}])
    a._on_bridge_message(_raid("alice"))
    assert len(dc._state(a).feed.entries("alice")) == 1
    a.close()
    b = _make(tmp_path, [{"twitch_channel": "alice"}])
    try:
        assert dc._state(b).feed.entries("alice") == []
        assert _feed_texts(b) == ["No activity yet."]
    finally:
        b.close()


async def test_clicking_an_entry_opens_the_user_card(dwin):
    """TDB-54."""
    await _shown(dwin)
    opened = []
    dwin._open_usercard_by_login = lambda tab, login: opened.append((tab, login))
    dwin._on_bridge_message(_raid("alice"))
    lst = dwin._dashboard_host.panel.feed.list
    lst.itemClicked.emit(lst.item(0))
    assert opened == [(dwin._tabs[0], "carol")]


async def test_two_tabs_one_channel_one_entry(dwin):
    """TDB-66."""
    await _shown(dwin)
    dwin.add_tab("alice again", None).twitch_channel = "alice"
    dwin._on_bridge_message(_sub("alice"))
    assert len(dc._state(dwin).feed.entries("alice")) == 1
    assert len(_feed_texts(dwin)) == 1


async def test_sub_row_still_reaches_chat_and_feed_adds_no_row(dwin):
    await _shown(dwin)
    before = _rows(dwin)
    dwin._on_bridge_message(_sub("alice"))
    dwin._tabs[0]._flush()
    assert _rows(dwin) == before + 1  # the chat row only, none from the feed
    assert len(_feed_texts(dwin)) == 1


# -- final review fixes -----------------------------------------------------------------

class _LateStartService:
    """Like TwitchService.start(): sets tokens, emits no auth_state."""

    helix = None
    unreachable = False

    def __init__(self):
        self.tokens = None

    async def start(self):
        self.tokens = types.SimpleNamespace(login="chan", user_id="1", scopes=[])


async def test_launch_with_saved_login_shows_content_not_connect_prompt(qapp, tmp_path):
    """TDB-12/13/19: tokens arrive after __init__ with no auth_state."""
    q = QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat)
    q.setValue("dashboard/shown", True)
    q.sync()
    w = _make(tmp_path, [{"twitch_channel": "chan"}])
    try:
        assert w._dashboard_host.shown
        assert _page(w) == "no_account"
        w._twitch = _LateStartService()
        await w._start_services()
        assert _page(w) == "content"
        assert w._dashboard_host.panel.header_title.text() == "Dashboard — chan"
    finally:
        w.close()


async def test_stream_tab_bound_at_sign_in_updates_dashboard(qapp, tmp_path):
    w = _make(tmp_path, [])
    try:
        tab = w._new_streamer_tab()
        for feed in w._feeds:
            feed.stop()
        w._notebook.setCurrentWidget(tab)
        w._dashboard_host.show_panel()
        assert _page(w) == "no_channel" and dc.shown_channel(w) == ""
        w._twitch = _LateStartService()
        await w._twitch.start()
        w._on_auth_state("twitch", True, "connected")
        await _settle()
        assert tab.twitch_channel == "chan"
        assert _page(w) == "content"
        assert dc._state(w).channel == "chan"
        assert w._dashboard_host.panel.header_title.text() == "Dashboard — chan"
    finally:
        w.close()


async def test_quit_while_detached_keeps_detached_and_size(qapp, tmp_path):
    """TDB-13: Ctrl+Q sends Quit to the app first, then closes every top-level
    window in no fixed order; the detached window may close before the main one."""
    tabs = [{"twitch_channel": "chan"}]
    a = _make(tmp_path, tabs)
    a._dashboard_host.show_panel()
    a._dashboard_host.detach()
    a._dashboard_host.window.resize(500, 700)
    a.show()
    a.eventFilter(qapp, QEvent(QEvent.Type.Quit))  # the filter is app-wide: quit() reaches it
    a._dashboard_host.window.close()  # the bad order: detached first
    a.close()
    b = _make(tmp_path, tabs)
    try:
        host = b._dashboard_host
        assert host.detached and host.shown
        assert (host.window.width(), host.window.height()) == (500, 700)
    finally:
        b.close()


async def test_attach_remembers_window_geometry(qapp, tmp_path):
    a = _make(tmp_path, [{"twitch_channel": "chan"}])
    a._dashboard_host.show_panel()
    a._dashboard_host.detach()
    a._dashboard_host.window.resize(510, 650)
    a._dashboard_host.attach()
    a.close()
    b = _make(tmp_path, [{"twitch_channel": "chan"}])
    try:
        b._dashboard_host.detach()
        assert (b._dashboard_host.window.width(), b._dashboard_host.window.height()) == (510, 650)
    finally:
        b.close()


async def test_shutdown_stops_the_uptime_ticker(dwin):
    await _ready(dwin)
    assert _info(dwin)._timer.isActive()
    dwin.close()
    assert not _info(dwin)._timer.isActive()


async def test_twitch_title_is_not_rendered_as_markup(dwin):
    _as_broadcaster(dwin)
    await _shown(dwin)
    info = _info(dwin)
    for label in (info.status._label, _qa(dwin).confirm_label,
                  dwin._dashboard_host.panel.header_title):
        assert label.textFormat() == Qt.TextFormat.PlainText
    _type_title(dwin, "Learning <b>Qt</b>")
    info.save_requested.emit()
    await _settle()
    assert info.status._label.text() == "Title set to Learning <b>Qt</b>."
    assert info.status._label.textFormat() == Qt.TextFormat.PlainText

