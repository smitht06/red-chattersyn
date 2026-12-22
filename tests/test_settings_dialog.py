"""ui.settings_dialog: the pages, accept, and the window's settings wiring."""

import asyncio
import json
import types

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QAction, QDesktopServices, QKeyEvent
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidgetItem,
    QWidget,
)

from chattersyn import config, version
from chattersyn.config import Settings
from chattersyn.core.async_tools import bridge
from chattersyn.models import Platform
from chattersyn.services.twitch.service import REJECTED_MESSAGE
from chattersyn.ui import account_controller
from chattersyn.ui.main_window import MainWindow
from chattersyn.ui.settings_dialog import SettingsDialog
from chattersyn.ui.settings_lists import HOTKEY_DEFAULTS, _KeyCaptureDialog, _TextPairEditor

# -- Settings dialog: pages, snapshots, apply-on-accept persistence, key capture. --------


@pytest.fixture
def settings_path(tmp_path):
    return tmp_path / "settings.json"


def _dialog(settings, tmp_path):
    return SettingsDialog(settings, tmp_path)


# -- structure ------------------------------------------------------------------------


def test_dialog_builds_all_pages(qapp, tmp_path):
    dialog = _dialog(Settings({}), tmp_path)
    assert dialog._nav.count() == 11
    assert dialog._stack.count() == 11
    assert dialog._nav.item(0).text() == "General"
    assert dialog._nav.item(3).text() == "Emotes"
    assert dialog._nav.item(5).text() == "Moderation"
    assert dialog._nav.item(6).text() == "Safety"  # chat safety, after Moderation
    assert dialog._nav.item(9).text() == "Browser Sources"
    assert dialog._nav.item(10).text() == "About"


def test_about_page_shows_the_running_version_and_required_links(qapp, tmp_path):
    dialog = _dialog(Settings({}), tmp_path)
    page = dialog._stack.widget(10)
    text = " ".join(label.text() for label in page.findChildren(QLabel))
    assert f"ChatterSyn {version()}" in text  # was a stale hard-coded 0.1.0
    for url in (config.PRIVACY_POLICY, config.TERMS, config.YOUTUBE_TERMS,
                config.GOOGLE_PRIVACY, config.GOOGLE_CONNECTIONS):
        assert url in text
    assert "Open Diagnostic Log Folder" in [b.text() for b in page.findChildren(QPushButton)]


KOFI_LINK = '<a href="https://ko-fi.com/redcyberdragon">Support ChatterSyn on Ko-fi</a>'


def _about_html(dialog):
    page = dialog._stack.widget(10)
    return " ".join(label.text() for label in page.findChildren(QLabel))


def _all_text(dialog):
    widgets = dialog.findChildren(QLabel) + dialog.findChildren(QPushButton)
    return " ".join(w.text() + " " + w.toolTip() for w in widgets)


def test_about_kofi_in_other_builds(qapp, tmp_path):
    """MAS-67."""
    assert KOFI_LINK in _about_html(_dialog(Settings({}), tmp_path))


def test_about_kofi_app_store_us(qapp, tmp_path, monkeypatch, app_store):
    """MAS-68."""
    from chattersyn import edition as storefront

    monkeypatch.setattr(storefront, "country_code", lambda: "USA")
    assert KOFI_LINK in _about_html(_dialog(Settings({}), tmp_path))


@pytest.mark.parametrize("country", ["GBR", None], ids=["MAS-69-gbr", "MAS-70-unknown"])
def test_about_no_kofi_app_store_elsewhere(qapp, tmp_path, monkeypatch, app_store, country):
    """MAS-69, MAS-70: no text or link in the dialog mentions Ko-fi."""
    from chattersyn import edition as storefront

    monkeypatch.setattr(storefront, "country_code", lambda: country)
    assert "ko-fi" not in _all_text(_dialog(Settings({}), tmp_path)).lower()


def test_storefront_read_each_open(qapp, tmp_path, monkeypatch, app_store):
    """MAS-68: the App Store build reads the storefront each time Settings opens."""
    from chattersyn import edition as storefront

    reads = []
    monkeypatch.setattr(storefront, "country_code", lambda: reads.append("read") or "USA")
    _dialog(Settings({}), tmp_path)
    _dialog(Settings({}), tmp_path)
    assert reads == ["read", "read"]


def test_nav_row_switches_stack_page(qapp, tmp_path):
    dialog = _dialog(Settings({}), tmp_path)
    dialog._nav.setCurrentRow(2)
    assert dialog._stack.currentIndex() == 2
    dialog._nav.setCurrentRow(0)
    assert dialog._stack.currentIndex() == 0


# -- hotkey snapshot semantics ---------------------------------------------------------


def test_hotkeys_absent_defaults_cleared_stays_cleared(qapp, tmp_path):
    settings = Settings(
        {"hotkeys": {"open_settings": "", "new_tab": "Ctrl+K"}})
    dialog = _dialog(settings, tmp_path)
    assert dialog.hotkeys_page.bindings["open_settings"] == ""       # cleared stays cleared
    assert dialog.hotkeys_page.bindings["new_tab"] == "Ctrl+K"       # custom binding
    assert dialog.hotkeys_page.bindings["close_tab"] == HOTKEY_DEFAULTS["close_tab"]  # default
    assert dialog.hotkeys_page.bindings["toggle_theme"] == ""        # default is empty


# -- key capture ------------------------------------------------------------------------


def _press(dialog, key, modifiers=Qt.KeyboardModifier.NoModifier):
    event = QKeyEvent(QEvent.Type.KeyPress, key, modifiers)
    dialog.keyPressEvent(event)


def test_key_capture_records_combination(qapp):
    capture = _KeyCaptureDialog("")
    _press(capture, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    assert capture.sequence() == "Ctrl+K"


def test_key_capture_ignores_bare_modifiers(qapp):
    capture = _KeyCaptureDialog("")
    _press(capture, Qt.Key.Key_Control)
    assert not capture._done
    assert capture.sequence() == ""


def test_key_capture_backspace_clears(qapp):
    capture = _KeyCaptureDialog("Ctrl+K")
    _press(capture, Qt.Key.Key_Backspace)
    assert capture.sequence() == ""
    assert capture._done  # cleared counts as a chosen result


def test_key_capture_escape_rejects(qapp):
    capture = _KeyCaptureDialog("")
    _press(capture, Qt.Key.Key_Escape)
    assert capture.result() == QDialog.DialogCode.Rejected  # rejected, not accepted


# -- text pair editor -------------------------------------------------------------------


def test_text_pair_editor_values(qapp):
    editor = _TextPairEditor("Add", "Trigger", "Output")
    editor._name.setText("hello")
    editor._value.setText("HeyGuys {1+}")
    assert editor.values() == ("hello", "HeyGuys {1+}")


# -- commands.json roundtrip --------------------------------------------------------------


def test_commands_load_from_commands_json_and_save_edits(qapp, tmp_path, settings_path):
    (tmp_path / "commands.json").write_text(json.dumps({
        "commands": [
            {"name": "hello", "func": "HeyGuys {1+}", "showInMsgContextMenu": True},
        ],
    }), encoding="utf-8")
    dialog = _dialog(Settings({}, settings_path), tmp_path)
    assert dialog.commands_page.table.rowCount() == 1
    assert dialog.commands_page.table.item(0, 0).text() == "hello"
    # Edit the func in place, uncheck the context-menu flag, and accept.
    dialog.commands_page.table.setItem(0, 1, QTableWidgetItem("New text {1}"))
    dialog.commands_page.table.item(0, 2).setCheckState(Qt.CheckState.Unchecked)
    dialog.accept()
    data = json.loads((tmp_path / "commands.json").read_text(encoding="utf-8"))
    assert data["commands"] == [
        {"name": "hello", "func": "New text {1}", "showInMsgContextMenu": False}]


def test_commands_snapshot_skips_blank_rows(qapp, tmp_path, settings_path):
    dialog = _dialog(Settings({}, settings_path), tmp_path)
    dialog.commands_page.table.setRowCount(2)
    dialog.commands_page.table.setItem(0, 0, QTableWidgetItem("ok"))
    dialog.commands_page.table.setItem(0, 1, QTableWidgetItem("fine"))
    dialog.commands_page.table.setItem(1, 1, QTableWidgetItem("no name"))
    dialog.accept()
    data = json.loads((tmp_path / "commands.json").read_text(encoding="utf-8"))
    assert data["commands"] == [{"name": "ok", "func": "fine",
                                 "showInMsgContextMenu": False}]


# -- accept persistence ------------------------------------------------------------------


def test_accept_writes_general_and_accounts(qapp, tmp_path, settings_path):
    api_keys: list[str] = []
    dialog = SettingsDialog(Settings({}, settings_path), tmp_path,
                            youtube_api_key="stored-key",
                            on_youtube_api_key=api_keys.append)
    dialog._theme.setCurrentText("light")
    dialog._scale.setValue(1.25)
    dialog._scrollback.setValue(500)
    dialog._restore_tabs.setChecked(False)
    assert dialog._idle_jump.isChecked()  # idle jump-to-latest default on
    dialog._idle_jump.setChecked(False)
    assert dialog._badges.isChecked()  # badges default on
    dialog._badges.setChecked(False)
    assert dialog._chat_logs.isChecked()  # chat logs default on
    dialog._chat_logs.setChecked(False)
    dialog._api_key.setText("new-key")
    dialog.accept()
    data = json.loads(settings_path.read_text(encoding="utf-8"))
    assert data["theme"] == "light"
    assert data["ui_scale"] == 1.25
    assert data["scrollback"] == 500
    assert data["general"]["restore_tabs"] is False
    assert data["general"]["jump_to_latest_when_idle"] is False
    assert data["badges"]["enabled"] is False
    assert data["logging"]["enabled"] is False
    # Twitch has no credential fields anymore: sign-in is the browser flow
    # with the baked-in client ID, so the dialog writes nothing for Twitch
    # (the file only carries the default, an advanced manual override slot).
    assert data["twitch"]["client_id"] == ""
    # The API key never lands in settings.json — it goes to the keyring via
    # the callback (SecretsStore in MainWindow).
    assert "api_key" not in data.get("youtube", {})
    assert api_keys == ["new-key"]


def test_accounts_twitch_section_has_no_credential_fields(qapp, tmp_path, settings_path):
    dialog = SettingsDialog(Settings({}, settings_path), tmp_path,
                            twitch_status="Connected as testuser")
    assert not hasattr(dialog, "_client_id")
    assert not hasattr(dialog, "_client_secret")
    assert dialog._twitch_status_label.text() == "Connected as testuser"


def test_api_key_field_is_masked_and_prefilled(qapp, tmp_path, settings_path):
    dialog = SettingsDialog(Settings({}, settings_path), tmp_path,
                            youtube_api_key="stored-key")
    assert dialog._api_key.text() == "stored-key"
    assert dialog._api_key.echoMode() == QLineEdit.EchoMode.Password


def test_accept_cleared_api_key_reaches_callback_as_empty(qapp, tmp_path, settings_path):
    captured: list[str] = []
    dialog = SettingsDialog(Settings({}, settings_path), tmp_path,
                            youtube_api_key="stored-key",
                            on_youtube_api_key=captured.append)
    dialog._api_key.setText("")
    dialog.accept()
    assert captured == [""]  # MainWindow deletes the keyring entry


def test_accept_roundtrips_highlights_and_moderation_actions(
        qapp, tmp_path, settings_path):
    settings = Settings({
        "highlights": [
            {"text": "kappa", "regex": False, "case_sensitive": False,
             "color": "#ff0000", "alert": True, "sound": False}],
        "moderation_actions": [{"name": "Ban", "template": "/ban {user.name}"}],
    }, settings_path)
    dialog = _dialog(settings, tmp_path)
    dialog.accept()  # untouched -> written back verbatim
    data = json.loads(settings_path.read_text(encoding="utf-8"))
    assert data["highlights"] == settings.get("highlights")
    assert data["moderation_actions"] == settings.get("moderation_actions")


def test_accept_saves_hotkey_rebind(qapp, tmp_path, settings_path):
    dialog = _dialog(Settings({}, settings_path), tmp_path)
    dialog.hotkeys_page.bindings["new_tab"] = "Ctrl+N"
    dialog.accept()
    data = json.loads(settings_path.read_text(encoding="utf-8"))
    assert data["hotkeys"]["new_tab"] == "Ctrl+N"


# -- highlight test preview ---------------------------------------------------------------


def _highlight_dialog(tmp_path, settings_path):
    return _dialog(Settings({
        "highlights": [
            {"text": "kappa", "regex": False, "case_sensitive": False,
             "color": "#ff0000", "alert": True, "sound": False}],
    }, settings_path), tmp_path)


def test_highlight_preview_match_and_miss(qapp, tmp_path, settings_path):
    dialog = _highlight_dialog(tmp_path, settings_path)
    dialog.highlights_page.test.setText("Kappa is here")
    assert "matches" in dialog.highlights_page.preview.text()
    dialog.highlights_page.test.setText("nothing to see")
    assert dialog.highlights_page.preview.text() == "no match"


def test_highlight_preview_blank_text_is_empty(qapp, tmp_path, settings_path):
    dialog = _highlight_dialog(tmp_path, settings_path)
    dialog.highlights_page.test.setText("   ")
    assert dialog.highlights_page.preview.text() == ""


# -- highlight table editing ---------------------------------------------------------------


def test_highlight_remove_selected(qapp, tmp_path, settings_path):
    dialog = _highlight_dialog(tmp_path, settings_path)
    assert dialog.highlights_page.table.rowCount() == 1
    dialog.highlights_page.table.setCurrentCell(0, 0)
    dialog.highlights_page.remove_selected()
    assert dialog.highlights_page.items == []
    assert dialog.highlights_page.table.rowCount() == 0


def test_highlight_add_roundtrip(qapp, tmp_path, settings_path):
    dialog = _highlight_dialog(tmp_path, settings_path)
    dialog.highlights_page.items.append({
        "text": "new", "regex": True, "case_sensitive": True,
        "color": "#00ff00", "alert": False, "sound": True})
    dialog.highlights_page.reload()
    assert dialog.highlights_page.table.rowCount() == 2
    dialog.accept()
    data = json.loads(settings_path.read_text(encoding="utf-8"))
    assert len(data["highlights"]) == 2


# -- status labels / account callbacks ------------------------------------------------------


def test_account_status_labels_and_callbacks(qapp, tmp_path):
    called = []
    dialog = SettingsDialog(Settings({}), tmp_path,
                            connect_twitch=lambda: called.append("tw") or True,
                            disconnect_youtube=lambda: called.append("yt-off"))
    dialog.set_twitch_status("Connected as forsen")
    assert dialog._twitch_status_label.text() == "Connected as forsen"
    dialog._on_connect_twitch()
    assert called == ["tw"]
    assert "Sign-in started" in dialog._twitch_status_label.text()
    dialog.set_twitch_status("Not connected")
    dialog._connect_twitch = lambda: called.append("tw-cancel") and False
    dialog._on_connect_twitch()  # chooser cancelled: status unchanged
    assert dialog._twitch_status_label.text() == "Not connected"
    called.remove("tw-cancel")
    dialog._on_disconnect_youtube()
    assert called == ["tw", "yt-off"]
    assert dialog._youtube_status_label.text() == "Not connected"


# -- Emotes page ------------------------------------------------------------------------


def test_emotes_page_defaults_and_persists_edits(qapp, tmp_path):
    from chattersyn.services.emotes.emote_registry import DEFAULT_EMOJI

    settings = Settings({})
    dialog = _dialog(settings, tmp_path)
    assert not dialog.emotes_page.use_emoji.isChecked()  # emotes are removed by default
    assert dialog.emotes_page.table.isHidden()  # table only shown with emoji on
    assert dialog.emotes_page.rows() == DEFAULT_EMOJI
    dialog.accept()
    assert settings.get("youtube_emotes.map") is None  # untouched table: follow defaults

    dialog = _dialog(settings, tmp_path)
    dialog.emotes_page.use_emoji.setChecked(True)
    assert not dialog.emotes_page.table.isHidden()
    dialog.emotes_page.table.setRowCount(0)
    row = dialog.emotes_page.append_row("forsenE", "🙃")
    dialog.emotes_page.append_row("", "ignored")  # blank names are skipped
    assert row == 0
    dialog.accept()
    assert settings.get("youtube_emotes.emoji") is True
    assert settings.get("youtube_emotes.map") == {"forsenE": "🙃"}
    dialog = _dialog(settings, tmp_path)
    assert dialog.emotes_page.rows() == {"forsenE": "🙃"}
    dialog.emotes_page.reset_rows()
    assert dialog.emotes_page.rows() == DEFAULT_EMOJI


def test_emotes_page_has_one_option(qapp, tmp_path):
    """One checkbox: whether YouTube gets an emoji in place of a removed emote."""
    from PySide6.QtWidgets import QCheckBox

    dialog = _dialog(Settings({}), tmp_path)
    page = dialog._stack.widget(3)
    assert [box.text() for box in page.findChildren(QCheckBox)] == [
        "On YouTube, replace emotes with a matching emoji"]


# -- API key note (YQB-26, YQB-43, YQB-44) -----------------------------------------------


@pytest.mark.parametrize("text", [
    pytest.param("API key not working — using your Google sign-in", id="YQB-26-signed-in"),
    pytest.param("API key not working — YouTube reading paused", id="YQB-43-signed-out"),
])
def test_api_key_note_shown_when_key_rejected(qapp, tmp_path, text):
    dialog = SettingsDialog(Settings({}), tmp_path, youtube_api_key_note=text)
    assert not dialog._api_key_note.isHidden()
    assert dialog._api_key_note.text() == text


def test_api_key_note_hidden_when_key_is_fine(qapp, tmp_path):
    # YQB-44: once the key works (or was replaced) there is no note.
    dialog = SettingsDialog(Settings({}), tmp_path, youtube_api_key_note="")
    assert dialog._api_key_note.isHidden()
    dialog = _dialog(Settings({}), tmp_path)
    assert dialog._api_key_note.isHidden()


# -- Browser Sources (OBS-1, OBS-3, OBS-4) -------------------------------------------------


def test_browser_sources_defaults(qapp, tmp_path):
    """OBS-1: off by default, port 17830, the spec's default look."""
    dialog = _dialog(Settings({}), tmp_path)
    assert not dialog.browser_source_page.enabled.isChecked()
    assert dialog.browser_source_page.enabled.text() == "Show chat as a browser source for OBS"
    assert dialog.browser_source_page.port.value() == 17830
    assert dialog.browser_source_page.url.text() == "http://localhost:17830/chat"
    assert dialog.browser_source_page.font_size.value() == 20
    assert dialog.browser_source_page.outline.isChecked()
    assert dialog.browser_source_page.icons.isChecked() and dialog.browser_source_page.badges.isChecked()
    assert dialog.browser_source_page.emotes.isChecked() and not dialog.browser_source_page.timestamps.isChecked()
    assert dialog.browser_source_page.fade.value() == 30 and dialog.browser_source_page.limit.value() == 50
    assert dialog.browser_source_page.status.text() == "Off."


def test_browser_sources_ranges(qapp, tmp_path):
    dialog = _dialog(Settings({}), tmp_path)
    assert (dialog.browser_source_page.port.minimum(), dialog.browser_source_page.port.maximum()) == (1024, 65535)
    assert (dialog.browser_source_page.font_size.minimum(), dialog.browser_source_page.font_size.maximum()) == (10, 72)
    assert (dialog.browser_source_page.fade.minimum(), dialog.browser_source_page.fade.maximum()) == (1, 600)
    assert (dialog.browser_source_page.limit.minimum(), dialog.browser_source_page.limit.maximum()) == (5, 200)


def test_browser_sources_url_follows_port_and_copies(qapp, tmp_path):
    """OBS-3."""
    from PySide6.QtGui import QGuiApplication
    dialog = _dialog(Settings({}), tmp_path)
    dialog.browser_source_page.port.setValue(17900)
    assert dialog.browser_source_page.url.text() == "http://localhost:17900/chat"
    dialog.browser_source_page.copy.click()
    assert QGuiApplication.clipboard().text() == "http://localhost:17900/chat"


def test_browser_sources_status_passed_in(qapp, tmp_path):
    """OBS-4: the window's status text is shown."""
    dialog = SettingsDialog(Settings({}), tmp_path,
                            browser_source_status="Port 17830 is in use — choose another.")
    assert dialog.browser_source_page.status.text() == "Port 17830 is in use — choose another."


def test_browser_sources_saved_on_accept(qapp, tmp_path, settings_path):
    settings = Settings({}, settings_path)
    dialog = SettingsDialog(settings, tmp_path)
    dialog.browser_source_page.enabled.setChecked(True)
    dialog.browser_source_page.port.setValue(18000)
    dialog.browser_source_page.font_size.setValue(28)
    dialog.browser_source_page.text_color = "#ffcc00"
    dialog.browser_source_page.background = "#80000000"
    dialog.browser_source_page.outline.setChecked(False)
    dialog.browser_source_page.icons.setChecked(False)
    dialog.browser_source_page.badges.setChecked(False)
    dialog.browser_source_page.emotes.setChecked(False)
    dialog.browser_source_page.timestamps.setChecked(True)
    dialog.browser_source_page.keep.setChecked(True)
    dialog.browser_source_page.limit.setValue(20)
    dialog.accept()
    saved = json.loads(settings_path.read_text(encoding="utf-8"))["browser_source"]
    assert saved["enabled"] is True and saved["port"] == 18000
    assert saved["font_size"] == 28 and saved["text_color"] == "#ffcc00"
    assert saved["background"] == "#80000000" and saved["outline"] is False
    assert saved["show_platform_icons"] is False and saved["show_badges"] is False
    assert saved["show_emotes"] is False and saved["show_timestamps"] is True
    assert saved["fade_seconds"] == 0 and saved["max_messages"] == 20
    assert isinstance(saved["font_family"], str)


def test_background_fills_source_checkbox(qapp, tmp_path, settings_path):
    """The background fills the whole source, or sits behind each message only."""
    settings = Settings({}, settings_path)
    dialog = SettingsDialog(settings, tmp_path)
    box = dialog.browser_source_page.bg_fill
    assert box.text() == "Background fills the whole source (not just behind messages)"
    assert box.isChecked()
    box.setChecked(False)
    dialog.accept()
    saved = json.loads(settings_path.read_text(encoding="utf-8"))["browser_source"]
    assert saved["background_fills_source"] is False


def test_keep_messages_checkbox(qapp, tmp_path, settings_path):
    """User request: 'never disappear until the limit is reached' as its own switch."""
    settings = Settings({}, settings_path)
    dialog = SettingsDialog(settings, tmp_path)
    assert dialog.browser_source_page.keep.text() == "Keep messages until the limit is reached"
    assert not dialog.browser_source_page.keep.isChecked() and dialog.browser_source_page.fade.isEnabled()
    dialog.browser_source_page.keep.setChecked(True)
    assert not dialog.browser_source_page.fade.isEnabled()
    dialog.accept()
    saved = json.loads(settings_path.read_text(encoding="utf-8"))["browser_source"]
    assert saved["fade_seconds"] == 0


def test_keep_messages_reflects_saved_zero_and_restores_a_time(qapp, tmp_path):
    dialog = SettingsDialog(Settings({"browser_source": {"fade_seconds": 0}}), tmp_path)
    assert dialog.browser_source_page.keep.isChecked() and not dialog.browser_source_page.fade.isEnabled()
    dialog.browser_source_page.keep.setChecked(False)
    assert dialog.browser_source_page.fade.isEnabled() and dialog.browser_source_page.fade.value() == 30


def test_untouched_font_stays_default(qapp, tmp_path, settings_path):
    """Final review #12: OK without touching the font keeps "" (the page default)."""
    settings = Settings({}, settings_path)
    SettingsDialog(settings, tmp_path).accept()
    saved = json.loads(settings_path.read_text(encoding="utf-8"))["browser_source"]
    assert saved["font_family"] == ""


def test_colour_buttons_show_the_colour(qapp, tmp_path):
    """Final review #13."""
    dialog = SettingsDialog(Settings({"browser_source": {"text_color": "#ffcc00"}}), tmp_path)
    assert "#ffcc00" in dialog.browser_source_page.text_button.styleSheet().lower()


def test_hint_mentions_starting_chattersyn_first(qapp, tmp_path):
    """Final review #4: OBS doesn't retry a page that failed to load."""
    dialog = _dialog(Settings({}), tmp_path)
    page = dialog._stack.widget(9)
    text = " ".join(label.text() for label in page.findChildren(QLabel))
    assert "Refresh" in text


# -- Open-source licences link (PRF-53, PRF-54) ---------------------------------------------


def test_licences_link_opens_the_notices(qapp, tmp_path, monkeypatch):
    """PRF-53: in a build, About shows the link and it opens the notices file."""
    from PySide6.QtWidgets import QPushButton

    from chattersyn.ui import settings_dialog as module

    notices = tmp_path / "THIRD-PARTY-NOTICES.txt"
    notices.write_text("notices")
    monkeypatch.setattr(module, "notices_path", lambda: notices)
    opened = []
    monkeypatch.setattr(module.QDesktopServices, "openUrl",
                        lambda url: opened.append(url.toLocalFile()))
    dialog = SettingsDialog(Settings({}), tmp_path)
    button = next(b for b in dialog.findChildren(QPushButton)
                  if b.text() == "Open-source licences")
    button.click()
    assert opened == [str(notices)]
    dialog.deleteLater()


def test_no_licences_link_from_source(qapp, tmp_path, monkeypatch):
    """PRF-54."""
    from PySide6.QtWidgets import QPushButton

    from chattersyn.ui import settings_dialog as module

    monkeypatch.setattr(module, "notices_path", lambda: None)
    dialog = SettingsDialog(Settings({}), tmp_path)
    assert not [b for b in dialog.findChildren(QPushButton) if b.text() == "Open-source licences"]
    dialog.deleteLater()


def test_notices_path_candidates(tmp_path, monkeypatch):
    import sys

    from chattersyn import config as paths

    exe = tmp_path / "chattersyn" / "chattersyn"
    exe.parent.mkdir()
    exe.write_text("")
    monkeypatch.setattr(sys, "executable", str(exe))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("FLATPAK_ID", raising=False)
    assert paths.notices_path() is None
    (exe.parent / "THIRD-PARTY-NOTICES.txt").write_text("n")
    assert paths.notices_path() == exe.parent / "THIRD-PARTY-NOTICES.txt"
    monkeypatch.setattr(sys, "frozen", False)
    assert paths.notices_path() is None  # from source: no link


def test_hotkeys_table_lists_dashboard(qapp, tmp_path):
    """TDB-4: Settings lists the dashboard hotkey with its default."""
    dialog = _dialog(Settings({}), tmp_path)
    table = dialog.hotkeys_page.table
    rows = {table.item(r, 0).text(): table.item(r, 1).text() for r in range(table.rowCount())}
    assert rows["Dashboard"] == "Ctrl+D"


def test_saved_binding_kept_after_rename(qapp, tmp_path):
    """YDB-56: a binding saved under the old name keeps its key, shown as Dashboard."""
    dialog = _dialog(Settings({"hotkeys": {"toggle_dashboard": "Ctrl+Shift+D"}}), tmp_path)
    table = dialog.hotkeys_page.table
    rows = {table.item(r, 0).text(): table.item(r, 1).text() for r in range(table.rowCount())}
    assert rows["Dashboard"] == "Ctrl+Shift+D"
    assert "Twitch Dashboard" not in rows


# -- Safety (chat-safety) -------------------------------------------------------------


def _safety_dialog(tmp_path, settings=None):
    from chattersyn.services.moderation import ChatSafety
    settings = settings or Settings({})
    return SettingsDialog(settings, tmp_path, chat_safety=ChatSafety(settings)), settings


def test_safety_lists_people_AVF_5(qapp, tmp_path):
    """AVF-5: Settings → Safety lists every ignored person with their platform."""
    from chattersyn.services.moderation import ChatSafety, IgnoredPerson
    settings = Settings({})
    safety = ChatSafety(settings)
    safety.ignore(IgnoredPerson(Platform.TWITCH, "123", "bob"))
    safety.ignore(IgnoredPerson(Platform.YOUTUBE, "UCspam", "Spam Bot"))
    dialog, _ = _safety_dialog(tmp_path, settings)
    rows = [dialog.safety_page.ignored_list.item(i).text() for i in range(dialog.safety_page.ignored_list.count())]
    assert rows == ["bob · Twitch", "Spam Bot · YouTube"]


def test_removed_people_come_back_from_the_dialog(qapp, tmp_path):
    from chattersyn.services.moderation import ChatSafety, IgnoredPerson
    settings = Settings({})
    ChatSafety(settings).ignore(IgnoredPerson(Platform.TWITCH, "123", "bob"))
    dialog, _ = _safety_dialog(tmp_path, settings)
    dialog.safety_page.ignored_list.setCurrentRow(0)
    dialog.safety_page.remove_ignored_button.click()
    assert dialog.safety_page.ignored_list.count() == 0
    assert dialog.removed_people() == [IgnoredPerson(Platform.TWITCH, "123", "bob")]


def test_hidden_words_empty_at_first_AVF_17(qapp, tmp_path):
    """AVF-17: "Hidden words" is empty the first time."""
    dialog, _ = _safety_dialog(tmp_path)
    assert dialog.safety_page.hidden_list.count() == 0
    assert dialog.hidden_words() == []


def test_hidden_words_add_and_remove(qapp, tmp_path):
    dialog, _ = _safety_dialog(tmp_path)
    for word in ("darn", "  heck ", "", "darn"):
        dialog.safety_page.hidden_entry.setText(word)
        dialog.safety_page.add_hidden_button.click()
    assert dialog.hidden_words() == ["darn", "heck"]  # trimmed, no blanks or doubles
    dialog.safety_page.hidden_list.setCurrentRow(0)
    dialog.safety_page.remove_hidden_button.click()
    assert dialog.hidden_words() == ["heck"]


def test_about_shows_contact_AVF_25(qapp, tmp_path):
    """AVF-25: Settings → About shows "Contact:" with the support email and a GitHub Issues link."""
    assert config.SUPPORT_EMAIL == "support@redcyberdragon.net"
    assert config.ISSUES == "https://github.com/smitht06/red-chattersyn/issues"
    html = _about_html(_dialog(Settings({}), tmp_path))
    assert ('Contact: <a href="mailto:support@redcyberdragon.net">support@redcyberdragon.net'
            '</a> · <a href="https://github.com/smitht06/red-chattersyn/issues">GitHub '
            'Issues</a>') in html


def test_about_shows_contact_in_app_store_build(qapp, tmp_path, app_store):
    assert "mailto:support@redcyberdragon.net" in _about_html(_dialog(Settings({}), tmp_path))


def _stop_button(dialog):
    from PySide6.QtWidgets import QPushButton

    found = [b for b in dialog.findChildren(QPushButton) if b.text() == "Stop Using Own Client"]
    return found[0] if found else None


def test_no_stop_button_without_client_AVF_69(qapp, tmp_path):
    """AVF-69: no own Google client saved → no "Stop Using Own Client"."""
    from chattersyn.ui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(Settings({}), tmp_path, has_own_client=False,
                            stop_using_own_client=lambda: None)
    button = _stop_button(dialog)
    assert button is None or button.isHidden()
    dialog.deleteLater()


def test_stop_button_next_to_own_client_AVF_67(qapp, tmp_path):
    """AVF-67: the stop button shows with an own client; pressing it says "Not connected"."""
    from chattersyn.ui.settings_dialog import SettingsDialog

    stopped = []
    dialog = SettingsDialog(Settings({}), tmp_path, youtube_status="Connected",
                            has_own_client=True,
                            stop_using_own_client=lambda: stopped.append(True))
    button = _stop_button(dialog)
    assert button is not None and not button.isHidden()
    button.click()
    assert stopped == [True]
    assert button.isHidden()
    assert dialog._youtube_status_label.text() == "Not connected"
    dialog.deleteLater()


# -- MainWindow settings wiring: hotkey registry, geometry persistence, ------------------
# restore-tabs gate, apply-on-accept plumbing, account disconnect helpers.


@pytest.fixture
async def win(make_window):
    """The first-run demo window: one Stream tab."""
    return make_window()


# -- hotkey registry -----------------------------------------------------------------


async def test_hotkeys_registered_from_defaults(win):
    assert "new_tab" in win.menus.shortcuts
    assert "close_tab" in win.menus.shortcuts
    assert win.menus.shortcuts["new_tab"].key().toString() == "Ctrl+T"
    assert "toggle_theme" not in win.menus.shortcuts  # default binding is empty


async def test_hotkeys_respect_custom_bindings_and_empty(qapp, qsettings, tmp_path):
    # Overrides deep-merge with the defaults (Settings semantics): custom
    # bindings win for the edited keys, the rest stay default.
    w = MainWindow(Settings({"hotkeys": {"new_tab": "Ctrl+N", "toggle_theme": "F8"}}),
                   demo=True, qsettings=qsettings)
    try:
        assert w.menus.shortcuts["new_tab"].key().toString() == "Ctrl+N"
        assert w.menus.shortcuts["toggle_theme"].key().toString() == "F8"
        assert w.menus.shortcuts["open_settings"].key().toString() == "Ctrl+,"
    finally:
        w.close()


async def test_rebind_hotkeys_after_settings_change(win):
    win.settings.set("hotkeys.new_tab", "Ctrl+Shift+N")
    win.menus.rebind()
    assert win.menus.shortcuts["new_tab"].key().toString() == "Ctrl+Shift+N"
    win.settings.set("hotkeys.new_tab", "")
    win.menus.rebind()
    assert "new_tab" not in win.menus.shortcuts


async def test_hotkey_handlers_cover_all_actions(win):
    assert set(win.menus.hotkey_handlers()) == {
        "open_settings", "new_tab", "close_tab", "next_tab", "prev_tab",
        "focus_input", "toggle_search", "toggle_theme", "emote_picker",
        "zoom_in", "zoom_out", "zoom_reset", "toggle_dashboard"}


# -- tab cycling / focus / search ------------------------------------------------------


async def test_notebook_next_prev_wrap(win):
    win.notebook.addTab(QWidget(), "extra")
    assert win.notebook.currentIndex() == 0
    win.menus.next_tab()
    assert win.notebook.currentIndex() == 1
    win.menus.next_tab()
    assert win.notebook.currentIndex() == 0
    win.menus.prev_tab()
    assert win.notebook.currentIndex() == 1


async def test_toggle_search_opens_popup_for_current_tab(win):
    win.menus.toggle_search()
    assert win.popups.search is not None
    win.popups.search.close()


async def test_focus_input_no_crash(win):
    win.menus.focus_input()  # window never shown — just must not raise


# -- geometry persistence ---------------------------------------------------------------


async def test_close_saves_geometry_and_second_window_restores(qapp, qsettings):
    w1 = MainWindow(Settings({}), demo=True, qsettings=qsettings)
    # Smaller than Qt's offscreen screen (800x600 on Linux): restoreGeometry
    # shrinks a window that doesn't fit, which made CI see 798 wide.
    w1.resize(712, 508)
    assert w1.qsettings.value("main_window/geometry") is None  # not saved yet
    w1.close()
    assert w1.qsettings.value("main_window/geometry") is not None

    w2 = MainWindow(Settings({}), demo=True, qsettings=qsettings)
    try:
        assert (w2.width(), w2.height()) == (712, 508)
    finally:
        w2.close()


# -- restore-tabs gate -------------------------------------------------------------------


async def test_saved_tabs_restored_by_default(qapp, qsettings):
    w = MainWindow(Settings({"tabs": [{"twitch_channel": "xqc"}]}),
                   demo=True, qsettings=qsettings)
    try:
        assert [tab.twitch_channel for tab in w.notebook.tabs] == ["xqc"]
    finally:
        w.close()


async def test_saved_tabs_skipped_when_restore_disabled(qapp, qsettings):
    w = MainWindow(Settings({"tabs": [{"twitch_channel": "xqc"}],
                            "general": {"restore_tabs": False}}),
                   demo=True, qsettings=qsettings)
    try:
        assert len(w.notebook.tabs) == 1
        assert w.notebook.tabs[0] in w.notebook.streamer_tabs  # first-run default: the Stream tab
    finally:
        w.close()


# -- apply settings -----------------------------------------------------------------------


async def test_apply_settings_propagates_scrollback_and_scale(win):
    win.settings.set("scrollback", 500)
    win.settings.set("ui_scale", 1.2)
    win._apply_settings()
    assert win.notebook.tabs[0].view.message_model.max_messages == 500


# -- open settings dialog plumbing ---------------------------------------------------------


class _FakeSettingsDialog:
    captured: list[dict] = []

    def __init__(self, *args, **kwargs):
        _FakeSettingsDialog.captured.append(kwargs)

    def exec(self):
        return QDialog.DialogCode.Accepted

    def deleteLater(self):  # noqa: N802 - Qt's name
        pass

    def removed_people(self):
        return []

    def hidden_words(self):
        return []


async def test_open_settings_builds_dialog_and_applies(win, monkeypatch):
    applied = []
    monkeypatch.setattr(win, "_apply_settings", lambda: applied.append(1))
    monkeypatch.setattr("chattersyn.ui.main_window.SettingsDialog", _FakeSettingsDialog)
    _FakeSettingsDialog.captured.clear()

    win.open_settings()

    assert applied == [1]
    kwargs = _FakeSettingsDialog.captured[0]
    assert kwargs["twitch_status"] == "Not connected"
    assert kwargs["youtube_status"] == "Not connected"
    assert "on_twitch_secret" not in kwargs  # Twitch has no secret anymore
    assert "twitch_client_secret" not in kwargs
    assert kwargs["on_youtube_api_key"] is None
    assert kwargs["connect_twitch"] is None


class _FakeSecrets:
    def __init__(self):
        self.data = {}

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value):
        self.data[key] = value

    def delete(self, key):
        self.data.pop(key, None)


async def test_save_youtube_api_key_routes_to_secrets_store(win):
    win.secrets = _FakeSecrets()
    win._save_youtube_api_key("AIza-key")
    assert win.secrets.data == {"youtube_api_key": "AIza-key"}
    win._save_youtube_api_key("")
    assert win.secrets.data == {}


async def test_disconnect_helpers_noop_in_demo(win):
    win.accounts.disconnect_twitch_account()  # no services: must not raise
    win.accounts.disconnect_youtube_account()


# -- YouTube connect routing ---------------------------------------------------------------


class _FakeYouTubeAuth:
    def __init__(self, configured: bool):
        self._configured = configured

    def configured(self):
        return self._configured


def _prepare(win, monkeypatch, configured: bool) -> list:
    """Fake YouTube account state; records the file dialog and each sign-in."""
    calls: list = []
    win.youtube = types.SimpleNamespace(auth=_FakeYouTubeAuth(configured))
    monkeypatch.setattr(win.accounts, "use_own_youtube_client", lambda: calls.append("file dialog"))

    async def fake_run(path):
        calls.append(("sign in", path))

    monkeypatch.setattr(win.accounts, "run_youtube_auth", fake_run)
    return calls


def _route(win, monkeypatch, configured: bool) -> list:
    calls = _prepare(win, monkeypatch, configured)
    win.accounts.connect_youtube()
    return calls


async def test_connect_youtube_signs_in_straight_away_with_a_client(win, monkeypatch):
    calls = _route(win, monkeypatch, configured=True)
    await asyncio.sleep(0)
    assert calls == [("sign in", None)]  # no client_secrets.json picker


async def test_connect_youtube_without_any_client_asks_for_client_secrets(win, monkeypatch):
    calls = _route(win, monkeypatch, configured=False)
    await asyncio.sleep(0)
    assert calls == ["file dialog"]


# -- App Store build: the built-in Google sign-in ------------------------------------------


async def test_app_store_every_entry_point_opens_the_box_AVF_29(win, monkeypatch, tmp_path,
                                                               app_store):
    """AVF-29 (was GSI-1): in the App Store build every Connect YouTube opens the box; no sign-in."""
    from chattersyn.services.youtube.auth import YouTubeAuth
    from chattersyn.ui import notices

    calls: list = []
    boxes: list = []
    win.youtube = types.SimpleNamespace(auth=YouTubeAuth(None, _FakeSecrets()))

    async def fake_run(path):
        calls.append(("sign in", path))

    monkeypatch.setattr(win.accounts, "run_youtube_auth", fake_run)
    monkeypatch.setattr(notices, "open_youtube_box",
                        lambda parent, use_own: boxes.append(parent))
    action = next(a for a in win.findChildren(QAction) if a.text() == "Connect YouTube Account…")
    action.trigger()
    win.dashboard.host.panel.youtube.connect_clicked.emit()
    dialog = SettingsDialog(Settings({}), tmp_path, connect_youtube=win.accounts.connect_youtube)
    try:
        dialog._on_connect_youtube()  # Settings → Accounts → YouTube "Connect Account…"
        await asyncio.sleep(0)
        assert calls == []
        assert len(boxes) == 3
    finally:
        dialog.deleteLater()
        win.youtube = None


async def test_app_store_own_client_button_signs_in_with_picked_file(win, monkeypatch,
                                                                     app_store):
    """MAS-12: Use Own Google Client… → the picked client_secrets.json → Google sign-in."""
    calls = []
    win.youtube = types.SimpleNamespace(auth=_FakeYouTubeAuth(False))
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        lambda *args, **kwargs: ("/x/client_secrets.json", "JSON files (*.json)"))

    async def fake_run(path):
        calls.append(("sign in", path))

    monkeypatch.setattr(win.accounts, "run_youtube_auth", fake_run)
    win.accounts.use_own_youtube_client()
    await asyncio.sleep(0)
    assert calls == [("sign in", "/x/client_secrets.json")]


async def test_app_store_reads_picked_client_file_through_qt(win, monkeypatch, tmp_path,
                                                             app_store):
    """MAS-12: the sandbox's picked client_secrets.json is read through Qt; sign-in opens."""
    client = {"installed": {"client_id": "1-abc.apps.googleusercontent.com",
                            "client_secret": "test-secret",
                            "token_uri": "https://oauth2.googleapis.com/token",
                            "redirect_uris": ["http://localhost"]}}
    picked = tmp_path / "client_secret_1-abc.apps.googleusercontent.com.json"
    picked.write_text(json.dumps(client), encoding="utf-8")

    def sandboxed_open(file, *args, **kwargs):
        raise PermissionError(1, "Operation not permitted", str(file))

    monkeypatch.setattr(account_controller, "open", sandboxed_open, raising=False)
    loaded, opened = [], []

    class _Auth:
        def set_client_secrets(self, data):
            loaded.append(data)

        async def begin_flow(self):
            return "https://accounts.google.com/o/oauth2/auth?client_id=1-abc"

        async def wait_for_code(self):
            return False

        async def ensure_valid(self):
            return None

    win.youtube = types.SimpleNamespace(auth=_Auth(), tokens=None)
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    await win.accounts.run_youtube_auth(str(picked))
    assert [box for box in win.findChildren(QMessageBox) if box.isVisible()] == []
    assert loaded == [client]
    assert opened == ["https://accounts.google.com/o/oauth2/auth?client_id=1-abc"]


@pytest.mark.parametrize("completed", [True, False])
async def test_completed_sign_in_tells_the_youtube_service(win, monkeypatch, completed):
    """GSI-28: a completed Google sign-in tells the YouTube service; a failed one doesn't."""
    calls = []

    class _Auth:
        async def begin_flow(self):
            return "https://accounts.google.com/o/oauth2/auth?client_id=1-abc"

        async def wait_for_code(self):
            return completed

        async def ensure_valid(self):
            return types.SimpleNamespace(token="tok") if completed else None

    async def load_identity():
        calls.append("identity")

    win.youtube = types.SimpleNamespace(
        auth=_Auth(), tokens=None, load_identity=load_identity,
        self_channel_id=lambda: "",
        sign_in_completed=lambda: calls.append("sign_in_completed"))
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: True)

    def on_auth_state(platform, ok, detail):
        calls.append((platform, ok, detail))

    bridge.auth_state.connect(on_auth_state)
    try:
        await win.accounts.run_youtube_auth(None)
    finally:
        bridge.auth_state.disconnect(on_auth_state)
    if completed:
        assert calls == [("youtube", True, "connected"), "sign_in_completed", "identity"]
    else:
        assert calls == [("youtube", False, "sign-in failed or timed out")]


async def test_open_settings_shows_youtube_connected_after_sign_in(win, monkeypatch):
    """MAS-12: an open Settings shows YouTube connected when its sign-in finishes."""
    win.youtube = types.SimpleNamespace(
        tokens=None,
        auth=types.SimpleNamespace(configured=lambda: True, uses_builtin_client=lambda: False),
        watch=lambda target, tab_key: None, unwatch=lambda tab_key: None,  # the Stream tab
        owns_channel=lambda channel_id: False)
    rows = []

    def sign_in_while_open(dialog):
        rows.append(dialog._youtube_status_label.text())
        win.youtube.tokens = object()  # Google approved the sign-in
        win.router.on_auth_state("youtube", True, "connected")
        rows.append(dialog._youtube_status_label.text())
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(SettingsDialog, "exec", sign_in_while_open)
    win.open_settings()
    assert rows == ["Not connected", "Connected"]


async def test_settings_opened_five_times_leaves_none_AVF_89(win, monkeypatch):
    """AVF-89: opening and closing Settings five times leaves no Settings window in memory."""
    monkeypatch.setattr(SettingsDialog, "exec", lambda dialog: QDialog.DialogCode.Rejected)
    for _ in range(5):
        win.open_settings()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert win.findChildren(SettingsDialog) == []


async def test_open_settings_shows_twitch_sign_in_problem(win, monkeypatch):
    """MAS-12: an open Settings' Twitch row follows sign-in results, here a refusal."""
    rows = []

    def refused_while_open(dialog):
        win.router.on_auth_state("twitch", False, REJECTED_MESSAGE)
        rows.append(dialog._twitch_status_label.text())
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(SettingsDialog, "exec", refused_while_open)
    win.open_settings()
    assert rows == [f"Not connected — {REJECTED_MESSAGE}"]


async def test_load_problem_shown_at_start(qapp, qsettings):
    """LD-2: a recovered settings file is announced once at start."""
    from chattersyn.config import RESTORED_MESSAGE
    settings = Settings({"tabs": [{"twitch_channel": "chan"}]})
    settings.load_problem = RESTORED_MESSAGE
    w = MainWindow(settings, demo=True, qsettings=qsettings)
    try:
        for feed in list(w.feeds):
            feed.stop()
        assert w.statusBar().currentMessage() == RESTORED_MESSAGE
        tab = w.notebook.tabs[0]
        tab._flush()
        rows = [m.plain for m in tab.view.message_model.all_messages() if m.is_system]
        assert rows.count(RESTORED_MESSAGE) == 1
    finally:
        w.close()


async def test_no_load_problem_no_row(qapp, qsettings):
    w = MainWindow(Settings({"tabs": [{"twitch_channel": "chan"}]}), demo=True,
                   qsettings=qsettings)
    try:
        for feed in list(w.feeds):
            feed.stop()
        tab = w.notebook.tabs[0]
        tab._flush()
        assert not [m for m in tab.view.message_model.all_messages()
                    if m.is_system and "settings file" in m.plain]
    finally:
        w.close()


async def test_version_in_the_title_bar_not_the_status_bar(win):
    """User request: the app version sits at the top, next to "ChatterSyn"."""
    from PySide6.QtWidgets import QLabel

    from chattersyn import version

    assert win.windowTitle() == f"ChatterSyn {version()}"
    labels = [w.text() for w in win.statusBar().findChildren(QLabel)]
    assert f"v{version()}" not in labels


# -- warnings ------------------------------------------------------------------------


def _shown_boxes(text: str) -> list[QMessageBox]:
    return [w for w in QApplication.topLevelWidgets()
            if isinstance(w, QMessageBox) and w.isVisible() and w.text() == text]


async def test_warning_survives_file_picker_AVF_88(win):
    """AVF-88: an error box opened during a file picker stays after the picker closes."""
    picker = QFileDialog(win)
    picker.setOption(QFileDialog.Option.DontUseNativeDialog)
    picker.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)  # like the static pickers
    picker.open()
    win.warn("YouTube", "AVF-88 sign-in error")
    picker.close()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    boxes = _shown_boxes("AVF-88 sign-in error")
    try:
        assert len(boxes) == 1
    finally:
        for box in boxes:
            box.close()


# -- stop using an own Google client; a bad client file (AVF-67, 68, 70) --------------

OWN = {"installed": {"client_id": "own.apps.googleusercontent.com",
                     "client_secret": "test-secret",
                     "token_uri": "https://oauth2.googleapis.com/token",
                     "redirect_uris": ["http://localhost"]}}


def _own_grant():
    return json.dumps({"token": "acc", "refresh_token": "ref",
                       "token_uri": "https://oauth2.googleapis.com/token",
                       "client_id": OWN["installed"]["client_id"], "client_secret": "s",
                       "expiry": "2099-01-01T00:00:00Z"})


async def test_stop_using_own_client_AVF_67(win, monkeypatch):
    """AVF-67: Stop Using Own Client deletes it and its sign-in; Connect then uses the built-in."""
    from chattersyn.services.youtube.auth import CLIENT_SECRETS_KEY, TOKEN_KEY, YouTubeAuth

    revoked, calls = [], []

    async def fake_revoke(self, token):
        revoked.append(token)
        return True

    monkeypatch.setattr(YouTubeAuth, "revoke", fake_revoke)
    secrets = _FakeSecrets()
    secrets.set(CLIENT_SECRETS_KEY, json.dumps(OWN))
    secrets.set(TOKEN_KEY, _own_grant())
    win.youtube = types.SimpleNamespace(
        auth=YouTubeAuth(None, secrets),
        tokens=types.SimpleNamespace(token="acc", client_id=OWN["installed"]["client_id"]))

    async def fake_run(path):
        calls.append(("sign in", path))

    monkeypatch.setattr(win.accounts, "run_youtube_auth", fake_run)
    try:
        win.accounts.stop_using_own_client()
        await asyncio.sleep(0)
        assert secrets.get(CLIENT_SECRETS_KEY) is None
        assert secrets.get(TOKEN_KEY) is None
        assert win.youtube.tokens is None
        assert revoked == []
        assert win.accounts.youtube_account_status() == "Not connected"
        assert win.accounts.connect_youtube() is True
        await asyncio.sleep(0)
        assert calls == [("sign in", None)]
    finally:
        win.youtube = None


async def test_stop_own_client_keeps_builtin_sign_in(win, bridge_slot):
    """Stop Using Own Client keeps a built-in sign-in in use and says nothing about signing out."""
    from chattersyn.services.youtube.auth import CLIENT_SECRETS_KEY, TOKEN_KEY, YouTubeAuth

    builtin_grant = json.dumps({"token": "acc", "refresh_token": "r",
                                "token_uri": "https://oauth2.googleapis.com/token",
                                "client_id": "builtin.apps.googleusercontent.com",
                                "client_secret": "s", "expiry": "2099-01-01T00:00:00Z"})
    secrets = _FakeSecrets()
    secrets.set(CLIENT_SECRETS_KEY, json.dumps(OWN))
    secrets.set(TOKEN_KEY, builtin_grant)
    tokens = types.SimpleNamespace(token="acc", client_id="builtin.apps.googleusercontent.com")
    win.youtube = types.SimpleNamespace(auth=YouTubeAuth(None, secrets), tokens=tokens)
    states = []
    bridge_slot(bridge.auth_state, lambda platform, ok, detail: states.append(detail))
    try:
        win.accounts.stop_using_own_client()
        assert secrets.get(CLIENT_SECRETS_KEY) is None
        assert secrets.get(TOKEN_KEY) == builtin_grant
        assert win.youtube.tokens is tokens
        assert "signed out" not in states
    finally:
        win.youtube = None


async def test_stop_in_app_store_reads_with_key_AVF_68(win, monkeypatch, app_store):
    """AVF-68: in the App Store build, stopping the own client reads with the built-in key again."""
    from chattersyn import edition
    from chattersyn.services.youtube.auth import CLIENT_SECRETS_KEY, TOKEN_KEY
    from chattersyn.services.youtube.quota import Pool
    from chattersyn.services.youtube.service import YouTubeService

    monkeypatch.setattr(edition, "APP_STORE_YOUTUBE_KEY", "BUILTIN")
    secrets = _FakeSecrets()
    secrets.set(CLIENT_SECRETS_KEY, json.dumps(OWN))
    secrets.set(TOKEN_KEY, _own_grant())
    svc = YouTubeService(Settings({}), secrets)
    svc.tokens = types.SimpleNamespace(token="acc", client_id=OWN["installed"]["client_id"])
    win.youtube = svc
    try:
        assert svc.public_pool() is Pool.SHARED
        win.accounts.stop_using_own_client()
        assert svc.tokens is None
        assert svc.can_read() and svc.public_pool() is Pool.APP_STORE
        assert await svc.api.read_pool() is Pool.APP_STORE
    finally:
        win.youtube = None
        await svc.stop()


async def test_bad_client_file_box_AVF_70(win, monkeypatch, tmp_path):
    """AVF-70: a JSON file that isn't a client_secrets.json: a box, the client unchanged, no sign-in."""
    from chattersyn.services.youtube.auth import CLIENT_SECRETS_KEY, YouTubeAuth

    secrets = _FakeSecrets()
    secrets.set(CLIENT_SECRETS_KEY, json.dumps(OWN))
    win.youtube = types.SimpleNamespace(auth=YouTubeAuth(None, secrets), tokens=None)
    picked = tmp_path / "other.json"
    picked.write_text(json.dumps({"type": "service_account"}), encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        lambda *a, **k: (str(picked), "JSON files (*.json)"))
    warned, opened = [], []
    monkeypatch.setattr(win, "warn", lambda title, text: warned.append(text))
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url))
    try:
        win.accounts.use_own_youtube_client()
        for _ in range(5):
            await asyncio.sleep(0)
        assert warned == ["This file isn't a Google client_secrets.json file."]
        assert json.loads(secrets.get(CLIENT_SECRETS_KEY)) == OWN
        assert opened == []
    finally:
        win.youtube = None
