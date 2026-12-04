"""EventSub notifications mapped to chat rows (twitch-eventsub capability)."""

from datetime import UTC, datetime

import pytest

from chattersyn.models.message import MessageFlags, Platform, TextRun
from chattersyn.services.twitch import auth
from chattersyn.services.twitch.eventsub import KIND_SCOPE, KINDS, event_message, kind_of

TS = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
FOLLOW = "channel.follow"
CUSTOM = "channel.channel_points_custom_reward_redemption.add"
AUTOMATIC = "channel.channel_points_automatic_reward_redemption.add"
HYPE_BEGIN = "channel.hype_train.begin"
HYPE_END = "channel.hype_train.end"


def _user(**extra):
    return {"user_id": "1234", "user_login": "alice", "user_name": "Alice",
            "broadcaster_user_id": "1337", "broadcaster_user_login": "streamer",
            "broadcaster_user_name": "Streamer", **extra}


def _custom(title, cost, user_input=""):
    return _user(id="r1", user_input=user_input, status="unfulfilled",
                 reward={"id": "w1", "title": title, "cost": cost, "prompt": ""},
                 redeemed_at="2026-12-04T12:00:00Z")


def _automatic(reward_type, cost, emote=None, text=None):
    return _user(id="a1", reward={"type": reward_type, "cost": cost, "unlocked_emote": emote},
                 message={"text": text or "", "emotes": []} if text is not None else None,
                 user_input=text, redeemed_at="2026-12-04T12:00:00Z")


def _hype(**extra):
    return {"id": "h1", "broadcaster_user_id": "1337", "broadcaster_user_login": "streamer",
            "broadcaster_user_name": "Streamer", **extra}


def row_text(msg):
    return "".join(run.text for run in msg.runs if isinstance(run, TextRun))


def test_kinds_and_scopes():
    assert KINDS == {
        "follow": [(FOLLOW, "2")],
        "redemption": [(CUSTOM, "1"), (AUTOMATIC, "1")],
        "hype_train": [(HYPE_BEGIN, "2"), (HYPE_END, "2")],
    }
    assert KIND_SCOPE == {"follow": auth.FOLLOWERS_SCOPE, "redemption": auth.REDEMPTIONS_SCOPE,
                          "hype_train": auth.HYPE_TRAIN_SCOPE}
    assert kind_of(AUTOMATIC) == "redemption" and kind_of("channel.raid") is None


def test_follow_row():
    """TES-9 text: 'alice followed' as a system row, the name a clickable mention."""
    msg = event_message(FOLLOW, _user(followed_at="x"), "m1", TS)
    assert row_text(msg) == "Alice followed" and msg.plain == "Alice followed"
    assert msg.runs[0] == TextRun("Alice", mention="alice")
    assert msg.platform is Platform.TWITCH and msg.channel_id == "streamer"
    assert msg.flags & MessageFlags.SYSTEM and msg.is_system
    assert msg.author.login == "alice" and msg.author.name == "Alice"
    assert msg.id == "eventsub-m1" and msg.ts == TS
    assert msg.extra["eventsub"] == "follow" and msg.extra["feed_text"] == "followed"
    assert "usernotice" not in msg.extra


def test_custom_redemption_cost():
    """TES-10."""
    msg = event_message(CUSTOM, _custom("Hydrate", 500), "m2", TS)
    assert row_text(msg) == "Alice redeemed Hydrate (500 points)"
    assert msg.extra["eventsub"] == "redemption"
    assert msg.extra["feed_text"] == "redeemed Hydrate (500 points)"


def test_custom_redemption_one_point():
    """TES-11."""
    msg = event_message(CUSTOM, _custom("Wave", 1), "m3", TS)
    assert row_text(msg) == "Alice redeemed Wave (1 point)"


def test_redemption_text_stays_out_of_the_row():
    """TES-15: the typed text is not in the row; the feed text quotes it."""
    msg = event_message(CUSTOM, _custom("Ask a question", 100, "what's your setup?"), "m4", TS)
    assert row_text(msg) == "Alice redeemed Ask a question (100 points)"
    assert "setup" not in msg.plain
    assert msg.extra["feed_text"] == 'redeemed Ask a question (100 points): "what\'s your setup?"'


@pytest.mark.parametrize("reward_type,cost,emote,expected", [
    ("send_highlighted_message", 100, None, "highlighted their message (100 points)"),
    ("single_message_bypass_sub_mode", 50, None, "sent a message in sub-only mode (50 points)"),
    ("random_sub_emote_unlock", 200, {"id": "e1", "name": "Kappa"},
     "unlocked a random sub emote Kappa (200 points)"),
    ("chosen_sub_emote_unlock", 300, {"id": "e1", "name": "Kappa"},
     "unlocked the emote Kappa (300 points)"),
    ("chosen_modified_sub_emote_unlock", 400, {"id": "e2", "name": "KappaHD"},
     "unlocked a modified emote KappaHD (400 points)"),
    ("message_effect", 0, None, "sent a message effect (Power-up)"),
    ("gigantify_an_emote", 0, None, "gigantified an emote (Power-up)"),
    ("celebration", 0, None, "sent a celebration (Power-up)"),
])
def test_automatic_rewards(reward_type, cost, emote, expected):
    """TES-12 (gigantify) and the other automatic reward texts."""
    msg = event_message(AUTOMATIC, _automatic(reward_type, cost, emote), "m5", TS)
    assert row_text(msg) == f"Alice {expected}"
    assert msg.extra["eventsub"] == "redemption"


def test_highlighted_message_text_only_in_the_feed():
    """TES-15 for an automatic reward with text."""
    msg = event_message(AUTOMATIC, _automatic("send_highlighted_message", 100, text="hi all"),
                        "m6", TS)
    assert row_text(msg) == "Alice highlighted their message (100 points)"
    assert msg.extra["feed_text"] == 'highlighted their message (100 points): "hi all"'


@pytest.mark.parametrize("train_type,expected", [
    ("regular", "Hype train started"),
    ("golden_kappa", "Golden Kappa Train started"),
    ("treasure", "Treasure Train started"),
])
def test_hype_train_start(train_type, expected):
    """TES-13: start texts by the kind of train; no user."""
    msg = event_message(HYPE_BEGIN, _hype(type=train_type, level=1), "m7", TS)
    assert row_text(msg) == expected and msg.author is None
    assert msg.extra["eventsub"] == "hype_train" and msg.extra["feed_text"] == expected
    assert msg.channel_id == "streamer"


def test_hype_train_end():
    """TES-13."""
    msg = event_message(HYPE_END, _hype(type="regular", level=4), "m8", TS)
    assert row_text(msg) == "Hype train ended at level 4" and msg.author is None


def test_unknown_type_or_reward_is_skipped():
    assert event_message("channel.raid", _user(), "m9", TS) is None
    assert event_message(AUTOMATIC, _automatic("brand_new_reward", 10), "m10", TS) is None


# -- failure texts and retries (twitch-dashboard: failure line / reasons / retries) ----

from chattersyn.services.twitch.eventsub import (  # noqa: E402
    failure_text,
    retry_delay,
    revocation_reason,
)


def test_failure_text_names_events_in_order():
    """TES-29 and the <What> rule."""
    assert failure_text({"hype_train", "follow", "redemption"}, "no connection to Twitch") == (
        "Follows, redemptions and hype trains unavailable: no connection to Twitch.")
    assert failure_text({"follow"}, "channel not found") == (
        "Follows unavailable: channel not found.")
    assert failure_text({"redemption", "follow"}, "x") == "Follows and redemptions unavailable: x."
    assert failure_text({"hype_train"}, "x") == "Hype trains unavailable: x."


def test_failure_text_keeps_one_full_stop():
    assert failure_text({"follow"}, "Subscription already exists.") == (
        "Follows unavailable: Subscription already exists.")


def test_revocation_reasons():
    """TES-40 and the other two Twitch reasons."""
    assert revocation_reason("user_removed") == "the channel no longer exists"
    assert revocation_reason("authorization_revoked") == "access was withdrawn"
    assert revocation_reason("version_removed") == "Twitch no longer offers this event"


def test_retry_delay_doubles_to_five_minutes():
    """TES-41."""
    assert [retry_delay(n) for n in range(1, 9)] == [5, 10, 20, 40, 80, 160, 300, 300]
