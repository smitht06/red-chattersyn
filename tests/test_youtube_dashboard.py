"""Qt-free YouTube dashboard texts and rules (youtube-dashboard-section 1.2)."""

from __future__ import annotations

import pytest

from chattersyn.services.feed_text import feed_text
from chattersyn.services.youtube.dashboard import (
    likes_text,
    next_editable,
    region_and_language,
    state_text,
    subscribers_text,
)
from chattersyn.services.youtube.mapper import map_item
from chattersyn.services.youtube.service import WatchState


def _msg(event_type: str, **snippet):
    return map_item({
        "id": "m1",
        "snippet": {"type": event_type, "liveChatId": "Cg0", "displayMessage": "x",
                    "publishedAt": "2026-12-04T20:00:05Z", **snippet},
        "authorDetails": {"channelId": "UCerin", "displayName": "Erin"},
    })


def test_super_chat_text():
    """YDB-39: the amount, never the comment."""
    msg = _msg("superChatEvent", superChatDetails={
        "amountDisplayString": "$5.00", "userComment": "great stream!"})
    assert feed_text(msg) == "sent a Super Chat: $5.00"


def test_super_sticker_text():
    msg = _msg("superStickerEvent", superStickerDetails={"amountDisplayString": "$2.00"})
    assert feed_text(msg) == "sent a Super Sticker: $2.00"


def test_new_member_text():
    msg = _msg("newSponsorEvent", newSponsorDetails={"memberLevelName": "Gold"})
    assert feed_text(msg) == "became a member"


def test_upgrade_text():
    """YDB-55, and the no-level form."""
    msg = _msg("newSponsorEvent", newSponsorDetails={"memberLevelName": "Gold",
                                                     "isUpgrade": True})
    assert feed_text(msg) == "upgraded membership to Gold"
    bare = _msg("newSponsorEvent", newSponsorDetails={"isUpgrade": True})
    assert feed_text(bare) == "upgraded membership"


def test_milestone_text():
    """YDB-40."""
    six = _msg("memberMilestoneChatEvent", memberMilestoneChatDetails={"memberMonth": 6})
    one = _msg("memberMilestoneChatEvent", memberMilestoneChatDetails={"memberMonth": 1})
    assert feed_text(six) == "member for 6 months"
    assert feed_text(one) == "member for 1 month"


def test_gift_text():
    """YDB-42: one entry per purchase."""
    five = _msg("membershipGiftingEvent", membershipGiftingDetails={"giftMembershipsCount": 5})
    one = _msg("membershipGiftingEvent", membershipGiftingDetails={"giftMembershipsCount": 1})
    assert feed_text(five) == "gifted 5 memberships"
    assert feed_text(one) == "gifted 1 membership"


def test_received_gift_has_no_text():
    """YDB-42: the recipients' rows get no entry."""
    msg = _msg("giftMembershipReceivedEvent",
               giftMembershipReceivedDetails={"memberLevelName": "Gold"})
    assert feed_text(msg) is None


def test_plain_chat_has_no_text():
    msg = _msg("textMessageEvent", textMessageDetails={"messageText": "hi"})
    assert feed_text(msg) is None


def test_likes_and_subscribers_texts():
    """YDB-14, YDB-15 texts."""
    assert likes_text(None) == ""
    assert likes_text(1) == "1 like"
    assert likes_text(1234) == "1,234 likes"
    assert subscribers_text(None, False) == ""
    assert subscribers_text(1, False) == "1 subscriber"
    assert subscribers_text(12300, False) == "12,300 subscribers"
    assert subscribers_text(None, True) == "Subscribers hidden"
    assert subscribers_text(12300, True) == "Subscribers hidden"


@pytest.mark.parametrize("state,kwargs,text", [
    (WatchState.LIVE, {}, ""),
    (WatchState.RESOLVING, {}, "Checking…"),
    (WatchState.UPCOMING, {"scheduled": "05/12/2026 20:00"}, "Scheduled for 05/12/2026 20:00"),
    (WatchState.OFFLINE, {}, "Offline"),
    (WatchState.ENDED, {}, "Stream ended"),
    (WatchState.NOT_FOUND, {}, "Channel not found"),
    (WatchState.UNAVAILABLE, {}, "Chat unavailable"),
    (WatchState.QUOTA_EXHAUSTED, {"resume": "09:05"}, "Waiting for YouTube quota until 09:05"),
    (WatchState.QUOTA_EXHAUSTED, {"resume": "09:05", "shared": True},
     "Waiting for shared YouTube quota until 09:05"),
    (WatchState.AUTH_REQUIRED, {}, ""),
])
def test_state_texts(state, kwargs, text):
    """YDB-19, YDB-20, YDB-21, GSI-17 (AUTH_REQUIRED shows the Connect link instead)."""
    assert state_text(state, **kwargs) == text


@pytest.mark.parametrize("name,expected", [
    ("de_DE", ("DE", "de")),  # YDB-30
    ("en", ("US", "en")),  # YDB-31: no country
    ("C", ("US", "en")),
    ("pt_BR", ("BR", "pt")),
])
def test_region_and_language(name, expected):
    assert region_and_language(name) == expected


@pytest.mark.parametrize("own,state,was,expected", [
    (True, WatchState.LIVE, False, True),
    (True, WatchState.UPCOMING, False, True),
    (False, WatchState.LIVE, True, False),
    (True, WatchState.RESOLVING, True, True),
    (True, WatchState.RESOLVING, False, False),
    (True, WatchState.QUOTA_EXHAUSTED, True, True),
    (True, WatchState.UNAVAILABLE, True, True),
    (True, WatchState.ENDED, True, False),
    (True, WatchState.OFFLINE, True, False),
    (True, WatchState.NOT_FOUND, True, False),
    (True, WatchState.AUTH_REQUIRED, True, False),
])
def test_next_editable(own, state, was, expected):
    assert next_editable(own, state, was) is expected


def test_upcoming_without_time_reads_scheduled():
    """Final review: a broadcast with no scheduled start shows "Scheduled"."""
    assert state_text(WatchState.UPCOMING) == "Scheduled"
