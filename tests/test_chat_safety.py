"""The ignore list and hidden words (chat-safety): AVF-3, AVF-4, AVF-16, AVF-18."""

import datetime as dt

from chattersyn.config.settings import Settings
from chattersyn.models.message import Author, Message, Platform
from chattersyn.services.chat_safety import ChatSafety, IgnoredPerson, actor_id, report_url


def _msg(plain="hello", *, user_id="123", login="bob", platform=Platform.TWITCH,
         extra=None, author=True):
    return Message(id="m1", platform=platform, channel_id="chan",
                   ts=dt.datetime(2026, 12, 21, 9, 0, 0),
                   author=Author(name=login, login=login, user_id=user_id) if author else None,
                   plain=plain, extra=extra or {})


def test_renamed_account_stays_ignored_AVF_3():
    """AVF-3: ignoring goes by the account id, so a renamed account stays ignored."""
    safety = ChatSafety(Settings({}))
    safety.ignore(IgnoredPerson(Platform.TWITCH, "123", "bob"))
    assert safety.hides(_msg(user_id="123", login="robert"))
    assert not safety.hides(_msg(user_id="456", login="bob"))  # someone else now named bob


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
    """System and moderation rows, and own rows before their real id, have no actor id:
    an ignore never hides them (Review Focus 2)."""
    safety = ChatSafety(Settings({}))
    safety.ignore(IgnoredPerson(Platform.TWITCH, "", "nobody"))  # a bad entry
    assert not safety.hides(_msg(user_id=""))
    assert not safety.hides(_msg(author=False, platform=Platform.SYSTEM))


def test_actor_id_from_author_or_event_extra():
    assert actor_id(_msg(user_id="123")) == "123"
    assert actor_id(_msg(user_id="", extra={"actor_id": "77"})) == "77"
    assert actor_id(_msg(author=False, extra={"actor_id": "77"})) == "77"
    assert actor_id(_msg(author=False)) == ""
    safety = ChatSafety(Settings({}))
    safety.ignore(IgnoredPerson(Platform.TWITCH, "77", "gifter"))
    assert safety.hides(_msg(author=False, extra={"actor_id": "77"}))


def test_report_urls():
    assert report_url(Platform.TWITCH, "bob", "123") == "https://www.twitch.tv/bob"
    assert report_url(Platform.YOUTUBE, "", "UCabc") == "https://www.youtube.com/channel/UCabc"
