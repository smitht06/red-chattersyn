"""UsercardPopup: rows, recent-message filter, moderation buttons, profile link."""

import datetime as dt

import pytest
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QLabel

from chattersyn.config.settings import Settings
from chattersyn.models.message import Author, Message, Platform
from chattersyn.ui.usercard import (
    UsercardPopup,
    UsercardTarget,
    _duration_text,
    recent_messages_for,
)


def _msg(text, msg_id, name="Bob", login="bob", platform=Platform.TWITCH,
         system=False):
    if system:
        return Message.system(platform, "forsen", text, id=msg_id)
    return Message(
        id=msg_id, platform=platform, channel_id="forsen",
        ts=dt.datetime(2026, 10, 16, 9, 5, 7),
        author=Author(name=name, login=login), plain=text,
    )


def _target(**overrides):
    kw = dict(platform=Platform.TWITCH, login="bob", display_name="Bob",
              user_id="123", avatar_url=None, color="#ff0000", is_self=False)
    kw.update(overrides)
    return UsercardTarget(**kw)


# -- recent_messages_for ------------------------------------------------------------------


def test_recent_matches_login_case_insensitive():
    msgs = [
        _msg("hi", "m1", login="Bob"),
        _msg("hello", "m2", login="bob2"),
        _msg("system", "m3", system=True),
        _msg("bob subscribed at tier 1!", "m4", system=True),
    ]
    found = [m.id for m in recent_messages_for(msgs, "BOB")]
    assert found == ["m1", "m4"]  # own messages + system rows naming them


def test_recent_excludes_other_users_and_plain_systems():
    msgs = [_msg("hi", "m1", login="alice"), _msg("system", "m2", system=True)]
    assert recent_messages_for(msgs, "bob") == []


# -- duration text ------------------------------------------------------------------------


def test_duration_text_units():
    now = dt.datetime.now(dt.UTC)
    assert _duration_text((now - dt.timedelta(days=10)).isoformat()) == "10 days"
    assert _duration_text((now - dt.timedelta(days=100)).isoformat()) == "3 months"
    assert _duration_text((now - dt.timedelta(days=800)).isoformat()) == "2 years"
    assert _duration_text("garbage") == ""


# -- rows ----------------------------------------------------------------------------------


@pytest.fixture
def popup(qapp):
    return UsercardPopup(Settings({}), _target(), [])


def test_identity_and_id_rows(popup):
    assert popup._name_label.text() == "Bob"
    assert popup._login_label.text() == "@bob"
    assert popup._id_value.text() == "123"
    assert not popup._id_row.isHidden()


def test_detail_rows_hidden_until_enriched(popup):
    assert popup._created_row.isHidden()
    assert popup._followers_row.isHidden()
    assert popup._followage_row.isHidden()


def test_set_details_fills_rows(popup):
    popup.set_details(created_at="2021-03-04T05:06:07Z", followers=12345,
                      followage="2022-01-01T00:00:00Z")
    assert not popup._created_row.isHidden()
    assert popup._created_value.text() == "2021-03-04"
    assert popup._created_value.toolTip().startswith("Channel created")
    assert not popup._followers_row.isHidden()
    assert popup._followers_value.text() == "12,345"
    assert not popup._followage_row.isHidden()
    assert popup._followage_value.text() == "2022-01-01"


def test_followage_label_names_the_channel(popup):
    """TUF-4: the follow row is about the card's channel, not "you"."""
    popup.set_details(followage="2024-03-05T10:00:00Z", followage_channel="alice")
    assert popup._followage_key.text() == "Followed alice since:"
    assert popup._followage_value.text() == "2024-03-05"
    assert not popup._followage_row.isHidden()


def test_long_channel_name_is_not_cut_off(qapp, popup):
    """A 25-character login (Twitch's maximum) still shows the whole label,
    also at the larger macOS system font (13 pt)."""
    font = popup._followage_key.font()
    font.setPointSizeF(13)
    popup._followage_key.setFont(font)
    popup.set_details(followage="2024-03-05T10:00:00Z", followage_channel="a" * 25)
    # Lay out the way a visible card would (conftest: widgets are never shown).
    popup.adjustSize()
    popup.layout().activate()
    row = popup._followage_row
    row.layout().setGeometry(row.rect())  # a hidden row's resize event is deferred
    key = popup._followage_key
    if key.wordWrap():
        assert key.heightForWidth(key.width()) <= key.height()
    else:
        assert key.fontMetrics().horizontalAdvance(key.text()) <= key.width()


def test_details_arrive_one_at_a_time(popup):
    """TUF-1: each lookup fills its own row; earlier rows stay."""
    popup.set_details(created_at="2021-03-04T05:06:07Z")
    popup.set_details(followers=7)
    assert not popup._created_row.isHidden()
    assert popup._followers_value.text() == "7"
    assert popup._followage_row.isHidden()


def test_youtube_uses_subscribers_label(qapp):
    popup = UsercardPopup(Settings({}), _target(platform=Platform.YOUTUBE), [])
    labels = [w.text() for w in popup._followers_row.findChildren(QLabel)]
    assert "Subscribers:" in labels


def test_twitch_uses_followers_label(qapp):
    popup = UsercardPopup(Settings({}), _target(platform=Platform.TWITCH), [])
    labels = [w.text() for w in popup._followers_row.findChildren(QLabel)]
    assert "Followers:" in labels


# -- avatar / profile link -------------------------------------------------------------------


def test_avatar_opens_twitch_profile(popup, monkeypatch):
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    popup._avatar.click()
    assert opened == ["https://www.twitch.tv/bob"]


def test_avatar_opens_youtube_handle(qapp, monkeypatch):
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    popup = UsercardPopup(Settings({}), _target(platform=Platform.YOUTUBE), [])
    popup._avatar.click()
    assert opened == ["https://www.youtube.com/@bob"]


# -- moderation buttons -----------------------------------------------------------------------


def test_mod_section_hidden_without_mod_rights(popup):
    assert popup._mod_frame.isHidden()


def test_mod_section_visible_with_mod_rights(qapp):
    popup = UsercardPopup(Settings({}), _target(), [], self_is_mod=True)
    assert not popup._mod_frame.isHidden()


def test_mod_section_hidden_for_self_even_as_mod(qapp):
    popup = UsercardPopup(Settings({}), _target(is_self=True), [], self_is_mod=True)
    assert popup._mod_frame.isHidden()


def test_mod_buttons_emit_command_text(qapp):
    popup = UsercardPopup(Settings({}), _target(), [], self_is_mod=True)
    got = []
    popup.action_requested.connect(got.append)
    labels = {button.text(): button for button in popup._mod_buttons}
    labels["Ban"].click()
    assert got[-1] == "/ban bob"
    labels["30s"].click()
    assert got[-1] == "/timeout bob 30s"
    labels["1w"].click()
    assert got[-1] == "/timeout bob 1w"
    labels["Unban"].click()
    assert got[-1] == "/unban bob"
    assert set(labels) >= {"Ban", "Unban", "1s", "30s", "1m", "5m", "30m", "1h", "1d", "1w"}


def test_youtube_mod_strip_is_fixed_set(qapp):
    popup = UsercardPopup(Settings({}), _target(platform=Platform.YOUTUBE), [],
                          self_is_mod=True)
    labels = {button.text() for button in popup._mod_buttons}
    # YouTube: server ban + local delete + fixed 300s timeout (docs/m4.md).
    assert labels == {"Ban", "Unban", "Timeout 5m", "Delete"}


def test_custom_mod_actions_expand_user_placeholders(qapp):
    popup = UsercardPopup(
        Settings({}), _target(), [], self_is_mod=True,
        custom_actions=[{"name": "Permaban", "template": "/ban {user.name}"},
                        {"name": "Shout", "template": "/shoutout {user.login}"}])
    got = []
    popup.action_requested.connect(got.append)
    labels = {button.text(): button for button in popup._mod_buttons}
    labels["Permaban"].click()
    assert got[-1] == "/ban Bob"
    labels["Shout"].click()
    assert got[-1] == "/shoutout bob"


def test_invalid_custom_actions_skipped(qapp):
    popup = UsercardPopup(Settings({}), _target(), [], self_is_mod=True,
                          custom_actions=[{"template": "/ban {user.name}"}, "junk"])
    labels = {button.text() for button in popup._mod_buttons}
    assert "junk" not in labels
    assert len(labels) == 10  # Ban + Unban + strip


# -- recent messages -------------------------------------------------------------------------


def test_recent_initial_and_count(qapp):
    entries = [("tag", _msg("hi", "m1")), ("tag", _msg("there", "m2"))]
    popup = UsercardPopup(Settings({}), _target(), entries)
    assert popup._recent.model().rowCount() == 2
    assert popup._recent_label.text() == "Recent messages (2)"


def test_recent_empty_state(popup):
    assert popup._recent.model().rowCount() == 0
    assert popup._recent_label.text() == "No recent messages"


def test_append_recent_grows_live(qapp):
    popup = UsercardPopup(Settings({}), _target(), [])
    popup.append_recent(("tag", _msg("fresh", "m9")))
    assert popup._recent.model().rowCount() == 1
    assert popup._recent_label.text() == "Recent messages (1)"


def test_mod_buttons_have_room_for_their_labels(qapp):
    """Regression: every action used to share one row of a 320px card and
    the labels were clipped ("Bar", "nba"). Each button must fit its text."""
    popup = UsercardPopup(
        Settings({}), _target(), [], self_is_mod=True,
        custom_actions=[{"name": "Permaban", "template": "/ban {user.name}"},
                        {"name": "Purge", "template": "/timeout {user.login} 1"}])
    popup.show()
    qapp.processEvents()
    try:
        for button in popup._mod_buttons:
            text_w = button.fontMetrics().horizontalAdvance(button.text())
            assert button.width() >= text_w + 8, button.text()
    finally:
        popup.close()


# -- delete message (THM-19, THM-21, Review Focus 5) ----------------------------------------


def _labels(popup):
    return {button.text(): button for button in popup._mod_buttons}


def test_delete_button_sends_delete(qapp):
    """THM-19: the button asks for /delete <message id>."""
    popup = UsercardPopup(Settings({}), _target(), [], self_is_mod=True,
                          delete_message_id="m-1")
    got = []
    popup.action_requested.connect(got.append)
    _labels(popup)["Delete message"].click()
    assert got == ["/delete m-1"]


def test_no_delete_button_without_message_id(qapp):
    popup = UsercardPopup(Settings({}), _target(), [], self_is_mod=True)
    assert "Delete message" not in _labels(popup)


def test_no_delete_button_without_mod_rights(qapp):
    """THM-21: the whole mod frame stays hidden."""
    popup = UsercardPopup(Settings({}), _target(), [], self_is_mod=False,
                          delete_message_id="m-1")
    assert popup._mod_frame.isHidden()


def test_no_delete_button_on_youtube_card(qapp):
    popup = UsercardPopup(Settings({}), _target(platform=Platform.YOUTUBE), [],
                          self_is_mod=True, delete_message_id="m-1")
    assert "Delete message" not in _labels(popup)


# -- chat safety: Ignore and Report ------------------------------------------------------


def _button(popup, *texts):
    from PySide6.QtWidgets import QPushButton
    return next((b for b in popup.findChildren(QPushButton) if b.text() in texts), None)


def test_ignore_button_toggles_and_signals(qapp):
    """AVF-1/AVF-2: "Ignore" asks to ignore and then reads "Unignore"; pressed again it
    asks to unignore."""
    popup = UsercardPopup(Settings({}), _target(), [])
    asked = []
    popup.ignore_toggled.connect(asked.append)
    _button(popup, "Ignore").click()
    assert asked == [True] and _button(popup, "Unignore") is not None
    _button(popup, "Unignore").click()
    assert asked == [True, False] and _button(popup, "Ignore") is not None


def test_card_of_ignored_person_says_unignore(qapp):
    popup = UsercardPopup(Settings({}), _target(), [], ignored=True)
    assert _button(popup, "Unignore") is not None
    popup.set_ignored(False)
    assert _button(popup, "Ignore") is not None


def test_ignore_waits_for_the_account_id(qapp):
    """Ignores go by account id: a card opened from an @mention has none until the
    Twitch lookup answers."""
    popup = UsercardPopup(Settings({}), _target(user_id=""), [])
    assert not _button(popup, "Ignore").isEnabled()
    popup.set_user_id("123")
    assert _button(popup, "Ignore").isEnabled() and popup.target.user_id == "123"


def test_report_twitch_AVF_23(qapp, monkeypatch):
    """AVF-23: Report… opens bob's Twitch page, and the card says how to report there."""
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    popup = UsercardPopup(Settings({}), _target(), [])
    _button(popup, "Report…").click()
    assert opened == ["https://www.twitch.tv/bob"]
    texts = [label.text() for label in popup.findChildren(QLabel) if label.isVisibleTo(popup)]
    assert "To report them, use the ⋮ menu on their Twitch channel page." in texts


def test_report_youtube_AVF_24(qapp, monkeypatch):
    """AVF-24: on a YouTube card Report… opens the channel page by its id."""
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    popup = UsercardPopup(Settings({}), _target(platform=Platform.YOUTUBE, user_id="UC123",
                                                login="uc123"), [])
    _button(popup, "Report…").click()
    assert opened == ["https://www.youtube.com/channel/UC123"]
    texts = [label.text() for label in popup.findChildren(QLabel) if label.isVisibleTo(popup)]
    assert ("To report them, open About on their YouTube channel page and use its flag."
            in texts)


def test_own_card_has_no_ignore_or_report(qapp):
    popup = UsercardPopup(Settings({}), _target(is_self=True), [])
    assert _button(popup, "Ignore", "Unignore", "Report…") is None

