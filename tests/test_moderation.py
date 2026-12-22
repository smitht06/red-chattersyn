"""services.moderation: ModerationState and chat safety (ignores, hidden words)."""

import datetime as dt
from functools import partial

from fakes import make_message

from chattersyn.config import Settings
from chattersyn.models import Badge, Platform
from chattersyn.services.moderation import (
    MOD_BADGE_SETS,
    ChatSafety,
    IgnoredPerson,
    ModerationState,
    actor_id,
    report_url,
)

# -- ModerationState: mod-rights bookkeeping, ClearChat stacking, YouTube bans. ----------


def test_twitch_rights_via_userstate_mod():
    s = ModerationState()
    assert not s.has_twitch_rights("forsen")
    s.set_twitch_mod("#forsen", True)
    assert s.has_twitch_rights("forsen")
    s.set_twitch_mod("forsen", False)
    assert not s.has_twitch_rights("forsen")


def test_twitch_rights_via_self_badges():
    s = ModerationState()
    s.note_twitch_self_badges("forsen", [Badge("moderator", "1")])
    assert s.has_twitch_rights("forsen")
    s.note_twitch_self_badges("forsen", [Badge("vip", "1")])
    assert not s.has_twitch_rights("forsen")


def test_twitch_rights_as_broadcaster_by_name():
    s = ModerationState()
    s.set_self_identity("Forsen")
    assert s.has_twitch_rights("forsen")
    s.set_self_identity("someoneelse")
    assert not s.has_twitch_rights("forsen")


def test_clearchat_stack_counts_and_clears():
    s = ModerationState()
    assert s.note_clearchat("forsen", "Bob", 600) == 1
    assert s.last_clearchat("forsen", "bob") is not None
    assert s.note_clearchat("forsen", "bob", 600) == 2
    s.clear_stack("forsen", "bob")
    assert s.last_clearchat("forsen", "bob") is None
    assert s.note_clearchat("forsen", "bob", None) == 1  # permanent ban restarts


def test_disabled_logins_expire(monkeypatch):
    clock = {"t": 100.0}
    monkeypatch.setattr("chattersyn.services.moderation.time.monotonic", lambda: clock["t"])
    s = ModerationState()
    s.note_clearchat("forsen", "Bob", 600)
    assert s.is_disabled("forsen", "bob")
    assert s.disabled_logins("forsen") == {"bob"}
    clock["t"] = 700.1
    assert not s.is_disabled("forsen", "bob")


def test_permanent_ban_never_expires(monkeypatch):
    clock = {"t": 100.0}
    monkeypatch.setattr("chattersyn.services.moderation.time.monotonic", lambda: clock["t"])
    s = ModerationState()
    s.note_clearchat("forsen", "Bob", None)
    clock["t"] = 1e9
    assert s.is_disabled("forsen", "bob")


def test_clearchat_zero_duration_expires_immediately(monkeypatch):
    """Duration 0 is not a permanent ban: the entry expires as soon as time moves on."""
    clock = {"t": 100.0}
    monkeypatch.setattr("chattersyn.services.moderation.time.monotonic", lambda: clock["t"])
    s = ModerationState()
    s.note_clearchat("forsen", "Bob", 0)
    assert s.is_disabled("forsen", "bob")  # deadline == now: still active
    clock["t"] = 100.0001
    assert not s.is_disabled("forsen", "bob")


def test_clear_disabled_pops_entry():
    s = ModerationState()
    s.note_clearchat("forsen", "Bob", None)
    assert s.is_disabled("forsen", "bob")
    s.clear_disabled("forsen", "BOB")
    assert not s.is_disabled("forsen", "bob")


def test_disabled_until_accessor(monkeypatch):
    """The armed-deadline accessor reads without pruning expired entries."""
    clock = {"t": 100.0}
    monkeypatch.setattr("chattersyn.services.moderation.time.monotonic", lambda: clock["t"])
    s = ModerationState()
    assert s.disabled_until("forsen", "bob") is None
    s.note_clearchat("forsen", "Bob", 600)
    assert s.disabled_until("forsen", "bob") == 700.0
    s.note_clearchat("forsen", "Bob", None)
    assert s.disabled_until("forsen", "bob") is None  # permanent: no deadline
    s.clear_disabled("forsen", "bob")
    assert s.disabled_until("forsen", "bob") is None


def test_clear_stacks_for_channel_keeps_bans():
    """A full clear breaks every stack; active timeouts/bans stay registered."""
    s = ModerationState()
    s.note_clearchat("forsen", "Bob", 600)
    s.note_clearchat("forsen", "Alice", None)
    s.clear_stacks_for_channel("forsen")
    assert s.last_clearchat("forsen", "bob") is None
    assert s.last_clearchat("forsen", "alice") is None
    assert s.is_disabled("forsen", "bob")
    assert s.is_disabled("forsen", "alice")
    assert s.note_clearchat("forsen", "bob", 600) == 1  # a fresh stack


def test_mod_badge_sets_match_spec():
    """moderator, lead_moderator and mod=1 carry rights; twitchbot is a bot badge only."""
    assert {"moderator", "lead_moderator", "staff", "admin", "global_mod"} <= MOD_BADGE_SETS
    assert "twitchbot" not in MOD_BADGE_SETS


def test_youtube_owner_gating():
    s = ModerationState()
    assert not s.youtube_owner_known("lc1")
    assert not s.has_youtube_rights("lc1")
    s.set_youtube_owner("lc1", True)
    assert s.youtube_owner_known("lc1") and s.has_youtube_rights("lc1")
    s.set_youtube_owner("lc1", False)
    assert s.youtube_owner_known("lc1") and not s.has_youtube_rights("lc1")


def test_youtube_ban_id_memory():
    s = ModerationState()
    assert s.youtube_ban_id("lc1", "UCx") is None
    s.remember_youtube_ban("lc1", "UCx", "ban-9")
    assert s.youtube_ban_id("lc1", "UCx") == "ban-9"
    s.clear_youtube_ban("lc1", "UCx")
    assert s.youtube_ban_id("lc1", "UCx") is None


# -- The ignore list and hidden words (chat-safety): AVF-3, AVF-4, AVF-16, AVF-18. -------


_msg = partial(make_message, msg_id="m1", channel="chan", ts=dt.datetime(2026, 12, 21, 9, 0, 0),
               name="bob", user_id="123")


def test_renamed_account_stays_ignored_AVF_3():
    """AVF-3: ignoring goes by the account id, so a renamed account stays ignored."""
    safety = ChatSafety(Settings({}))
    safety.ignore(IgnoredPerson(Platform.TWITCH, "123", "bob"))
    assert safety.hides(_msg(user_id="123", name="robert"))
    assert not safety.hides(_msg(user_id="456", name="bob"))  # someone else now named bob


def test_ignore_list_remembered_AVF_4(tmp_path):
    """AVF-4: the ignore list is saved and read back at the next start."""
    settings = Settings({}, path=tmp_path / "settings.json")
    safety = ChatSafety(settings)
    safety.ignore(IgnoredPerson(Platform.TWITCH, "123", "bob", blocked_for="7"))
    safety.ignore(IgnoredPerson(Platform.YOUTUBE, "UCabc", "Ann"))
    reloaded = ChatSafety(Settings.load(tmp_path))
    assert reloaded.people() == [IgnoredPerson(Platform.TWITCH, "123", "bob", blocked_for="7"),
                                 IgnoredPerson(Platform.YOUTUBE, "UCabc", "Ann")]
    assert reloaded.is_ignored(Platform.TWITCH, "123")
    assert not reloaded.is_ignored(Platform.YOUTUBE, "123")  # ids are per platform


def test_ignore_replaces_and_unignore_returns_the_entry():
    safety = ChatSafety(Settings({}))
    safety.ignore(IgnoredPerson(Platform.TWITCH, "123", "bob"))
    safety.ignore(IgnoredPerson(Platform.TWITCH, "123", "robert", blocked_for="7"))
    assert safety.people() == [IgnoredPerson(Platform.TWITCH, "123", "robert", "7")]
    assert safety.unignore(Platform.TWITCH, "123") == IgnoredPerson(
        Platform.TWITCH, "123", "robert", "7")
    assert safety.unignore(Platform.TWITCH, "123") is None
    assert not safety.is_ignored(Platform.TWITCH, "123")


def test_hidden_word_whole_word_any_case_AVF_16():
    """AVF-16: a hidden word matches as a whole word, in any case."""
    safety = ChatSafety(Settings({}))
    safety.set_hidden_words(["darn"])
    assert safety.hidden_words() == ["darn"]
    assert safety.hides(_msg("DARN it"))
    assert safety.hides(_msg("oh darn."))
    assert not safety.hides(_msg("darning socks"))


def test_hidden_words_remembered(tmp_path):
    settings = Settings({}, path=tmp_path / "settings.json")
    ChatSafety(settings).set_hidden_words(["darn", "heck"])
    assert ChatSafety(Settings.load(tmp_path)).hidden_words() == ["darn", "heck"]


def test_hidden_words_start_empty():
    safety = ChatSafety(Settings({}))
    assert safety.hidden_words() == [] and safety.people() == []
    assert not safety.hides(_msg("anything at all"))


def test_own_message_not_hidden_AVF_18():
    """AVF-18: the user's own message shows even with a hidden word in it."""
    safety = ChatSafety(Settings({}))
    safety.set_hidden_words(["darn"])
    assert not safety.hides(_msg("darn"), own=True)


def test_row_without_actor_never_hidden():
    """Rows with no actor id (system, moderation, own before their id) are never hidden."""
    safety = ChatSafety(Settings({}))
    safety.ignore(IgnoredPerson(Platform.TWITCH, "", "nobody"))  # a bad entry
    assert not safety.hides(_msg(user_id=""))
    assert not safety.hides(_msg(name=None, platform=Platform.SYSTEM))


def test_actor_id_from_author_or_event_extra():
    assert actor_id(_msg(user_id="123")) == "123"
    assert actor_id(_msg(user_id="", extra={"actor_id": "77"})) == "77"
    assert actor_id(_msg(name=None, extra={"actor_id": "77"})) == "77"
    assert actor_id(_msg(name=None)) == ""
    safety = ChatSafety(Settings({}))
    safety.ignore(IgnoredPerson(Platform.TWITCH, "77", "gifter"))
    assert safety.hides(_msg(name=None, extra={"actor_id": "77"}))


def test_report_urls():
    assert report_url(Platform.TWITCH, "bob", "123") == "https://www.twitch.tv/bob"
    assert report_url(Platform.YOUTUBE, "", "UCabc") == "https://www.youtube.com/channel/UCabc"
