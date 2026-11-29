"""pinned-messages: Twitch pin answers -> ChatPin, and pin failure rows."""

import datetime as dt

from chattersyn.services.twitch.pins import PIN_LENGTHS, ChatPin, failure_row, pin_from_helix


def _entry(**over):
    entry = {
        "message_id": "m1", "broadcaster_id": "b1",
        "sender_user_id": "u1", "sender_user_login": "bob", "sender_user_name": "Bob",
        "pinned_by_user_id": "u2", "pinned_by_user_login": "mod", "pinned_by_user_name": "Mod",
        "message": {"text": "hi Kappa there", "fragments": [
            {"type": "text", "text": "hi ", "emote": None},
            {"type": "emote", "text": "Kappa", "emote": {"id": "25"}},
            {"type": "text", "text": " there", "emote": None},
        ]},
        "starts_at": "2026-11-25T12:00:00Z", "ends_at": "2026-11-25T12:05:00Z",
        "updated_at": "2026-11-25T12:00:00Z",
    }
    entry.update(over)
    return entry


def test_pin_from_helix_builds_text_and_emote_ranges():
    pin = pin_from_helix(_entry())
    assert pin == ChatPin(
        message_id="m1", sender_login="bob", sender_name="Bob", pinned_by_name="Mod",
        text="hi Kappa there", emote_ranges=[("25", 3, 8)],
        ends_at=dt.datetime(2026, 11, 25, 12, 5, tzinfo=dt.UTC))


def test_pin_until_stream_end_and_missing_message():
    pin = pin_from_helix(_entry(ends_at=None, message=None))
    assert pin is not None and pin.ends_at is None and pin.text == "" and pin.emote_ranges == []


def test_pin_from_helix_rejects_garbage():
    assert pin_from_helix({}) is None
    assert pin_from_helix({"message_id": ""}) is None


def test_failure_rows_name_the_reason():
    """PIN-12 wording, D15."""
    assert failure_row("pin", 403) == (
        "Couldn't pin the message: you're not allowed to pin in this channel.")
    assert failure_row("pin", 404) == "Couldn't pin the message: the message is gone."
    assert failure_row("pin", 409) == "Couldn't pin the message: it's already pinned."
    assert failure_row("pin", 429) == (
        "Couldn't pin the message: too many pins, try again in a moment.")
    assert failure_row("unpin", 500) == "Couldn't unpin the message: Twitch said 500."
    assert failure_row("unpin", None) == "Couldn't unpin the message: Twitch said no answer."


def test_pin_lengths():
    assert PIN_LENGTHS == (None, 60, 300, 600, 1800)
