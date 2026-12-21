"""Dashboard logic: activity feed, access rules, uptime, category pick."""

import datetime as dt

from chattersyn.services.twitch import parse
from chattersyn.services.twitch.dashboard import (
    REQUIRED_SCOPE,
    ActivityFeed,
    Control,
    format_uptime,
    pick_category,
)
from chattersyn.services.twitch.dashboard import access as access_for
from chattersyn.services.twitch.mapper import TwitchMapper

CH = "#forsen"


def _un(msg_id, params="", login="alice", name="Alice", extra="", text=""):
    tail = f" :{text}" if text else ""
    return (
        f"@display-name={name};id=n-{login}-{msg_id};login={login};msg-id={msg_id};"
        f"room-id=1;tmi-sent-ts=1620000000000;system-msg=Twitch\\ssays\\shi;{params}"
        f"user-id=9 :tmi.twitch.tv USERNOTICE {CH}{tail}"
    )


def _map(line):
    irc = parse.parse_irc_line(line)
    assert irc is not None
    return TwitchMapper().map(irc, CH)


def _feed_one(line):
    feed = ActivityFeed()
    entry = feed.add(_map(line))
    return feed, entry


def test_new_sub_tier():
    _, e = _feed_one(_un("sub", "msg-param-sub-plan=1000;"))
    assert (e.login, e.name, e.text) == ("alice", "Alice", "subscribed (Tier 1)")


def test_new_sub_prime():
    _, e = _feed_one(_un("sub", "msg-param-sub-plan=Prime;"))
    assert e.text == "subscribed with Prime"


def test_resub_months():
    _, e = _feed_one(_un("resub", "msg-param-sub-plan=2000;msg-param-cumulative-months=12;"))
    assert e.text == "resubscribed, 12 months"


def _gift(gifter="dave", gid="", recipient="erin", login=None):
    p = (f"msg-param-recipient-display-name={recipient.title()};"
         f"msg-param-recipient-user-name={recipient};msg-param-recipient-id=5;"
         f"msg-param-sub-plan=1000;")
    if gid:
        p += f"msg-param-community-gift-id={gid};"
    return _un("subgift", p, login=login or gifter, name=gifter.title())


def _bomb(n, gid="g1", gifter="dave"):
    p = f"msg-param-mass-gift-count={n};msg-param-sub-plan=1000;"
    if gid:
        p += f"msg-param-community-gift-id={gid};"
    return _un("submysterygift", p, login=gifter, name=gifter.title())


def test_single_gift_names_gifter_and_recipient():
    _, e = _feed_one(_gift())
    assert (e.login, e.name, e.text) == ("dave", "Dave", "gifted a sub to Erin")


def test_anonymous_gift():
    _, e = _feed_one(_un(
        "anonsubgift",
        "msg-param-recipient-display-name=Erin;msg-param-recipient-user-name=erin;",
        login="ananonymousgifter", name="AnAnonymousGifter"))
    assert (e.login, e.name, e.text) == ("", "Anonymous", "gifted a sub to Erin")


def test_anonymous_gifter_login_on_subgift_is_anonymous():
    _, e = _feed_one(_gift(gifter="ananonymousgifter"))
    assert e.login == "" and e.name == "Anonymous"


def test_gift_bomb_one_entry():
    feed = ActivityFeed()
    first = feed.add(_map(_bomb(5)))
    assert first.text == "gifted 5 subs" and first.login == "dave"
    for i in range(5):
        assert feed.add(_map(_gift(gid="g1", recipient=f"r{i}"))) is None
    assert len(feed.entries(CH)) == 1


def test_two_bombs_same_gifter_with_ids():
    feed = ActivityFeed()
    feed.add(_map(_bomb(5, "g1")))
    feed.add(_map(_bomb(5, "g2")))
    for _ in range(5):
        assert feed.add(_map(_gift(gid="g2"))) is None
        assert feed.add(_map(_gift(gid="g1"))) is None
    assert len(feed.entries(CH)) == 2


def test_anonymous_bomb():
    feed = ActivityFeed()
    e = feed.add(_map(_bomb(3, gifter="ananonymousgifter")))
    assert (e.login, e.name, e.text) == ("", "Anonymous", "gifted 3 subs")


def test_bomb_gifts_without_gift_id():
    feed = ActivityFeed()
    feed.add(_map(_bomb(2, gid="")))
    assert feed.add(_map(_gift(gid=""))) is None
    assert feed.add(_map(_gift(gid=""))) is None
    # beyond the bomb's count, and from another gifter, a gift is its own entry
    assert feed.add(_map(_gift(gid=""))) is not None
    assert feed.add(_map(_gift(gifter="zed", gid=""))) is not None


def test_gift_not_in_bomb_is_listed():
    feed = ActivityFeed()
    feed.add(_map(_bomb(5, "g1")))
    assert feed.add(_map(_gift(gid="other"))) is not None


def test_raid():
    _, e = _feed_one(_un("raid", "msg-param-viewerCount=120;msg-param-login=rob;"
                                 "msg-param-displayName=Rob;"))
    assert (e.login, e.name, e.text) == ("rob", "Rob", "raided with 120 viewers")


def test_cheer():
    line = ("@display-name=Cheery;id=c1;room-id=1;tmi-sent-ts=1620000000000;"
            "user-id=7 :cheery!cheery@cheery.tmi.twitch.tv PRIVMSG #forsen :Cheer500 nice")
    _, e = _feed_one(line)
    assert (e.login, e.name, e.text) == ("cheery", "Cheery", "cheered 500 bits")


def test_plain_chat_is_not_a_feed_event():
    line = ("@display-name=Bob;id=c2;room-id=1;tmi-sent-ts=1620000000000;user-id=7 "
            ":bob!bob@bob.tmi.twitch.tv PRIVMSG #forsen :hello")
    feed, e = _feed_one(line)
    assert e is None and feed.entries(CH) == []


def test_other_usernotice_is_not_a_feed_event():
    _, e = _feed_one(_un("announcement", text="hi"))
    assert e is None


def test_giftpaidupgrade_uses_system_msg():
    _, e = _feed_one(_un("giftpaidupgrade"))
    assert (e.login, e.name, e.text) == ("alice", "Alice", "Twitch says hi")


def test_feed_cap_and_order():
    feed = ActivityFeed()
    for i in range(201):
        feed.add(_map(_un("raid", f"msg-param-viewerCount={i};msg-param-login=r;"
                                  "msg-param-displayName=R;")))
    entries = feed.entries(CH)
    assert len(entries) == 200
    assert entries[0].text == "raided with 200 viewers"
    assert entries[-1].text == "raided with 1 viewer"


def test_feed_is_per_channel():
    feed = ActivityFeed()
    feed.add(_map(_un("sub", "msg-param-sub-plan=1000;")))
    assert feed.entries("#other") == []


# -- access ---------------------------------------------------------------------


def _acc(control, *, b=False, m=False, scopes=(), live=True):
    return access_for(control, broadcaster=b, moderator=m, scopes=list(scopes), live=live)


def test_viewer_offline_ad_role_reason_first():
    a = _acc(Control.AD, live=False)
    assert not a.usable
    assert a.tooltip == "Only the broadcaster can run ads"
    assert a.grant_scope == ""


def test_broadcaster_missing_scope_offline_asks_for_grant():
    a = _acc(Control.AD, b=True, live=False)
    assert (a.usable, a.tooltip, a.grant_scope) == (False, "", "channel:edit:commercial")


def test_broadcaster_scope_offline_is_live_only():
    a = _acc(Control.AD, b=True, scopes=["channel:edit:commercial"], live=False)
    assert (a.usable, a.tooltip) == (False, "Only while live")


def test_broadcaster_live_with_scope_usable():
    a = _acc(Control.AD, b=True, scopes=[REQUIRED_SCOPE[Control.AD]])
    assert a.usable and a.tooltip == "" and a.grant_scope == ""


def test_moderator_shield_usable_raid_not():
    assert _acc(Control.SHIELD, m=True, scopes=[REQUIRED_SCOPE[Control.SHIELD]]).usable
    r = _acc(Control.RAID, m=True, scopes=[REQUIRED_SCOPE[Control.RAID]])
    assert not r.usable and r.tooltip == "Only the broadcaster can raid"


def test_viewer_chat_modes_tooltip():
    a = _acc(Control.CHAT_MODES)
    assert a.tooltip == "Only the broadcaster and moderators can change chat modes"


def test_broadcaster_counts_as_moderator():
    assert _acc(Control.CHAT_MODES, b=True,
                scopes=[REQUIRED_SCOPE[Control.CHAT_MODES]]).usable


def test_only_ad_and_marker_need_live():
    for c in Control:
        a = _acc(c, b=True, scopes=[REQUIRED_SCOPE[c]], live=False)
        assert a.usable == (c not in (Control.AD, Control.MARKER))


# -- uptime / category ----------------------------------------------------------


def test_format_uptime():
    now = dt.datetime(2026, 1, 1, 12, 0, 0, tzinfo=dt.UTC)
    assert format_uptime("2026-01-01T10:57:57Z", now) == "1:02:03"
    assert format_uptime("2025-12-31T09:59:55Z", now) == "26:00:05"
    assert format_uptime("garbage", now) == "0:00:00"
    assert format_uptime("2026-01-01T13:00:00Z", now) == "0:00:00"


def test_pick_category_exact_else_first():
    results = [{"id": "1", "name": "Minecraft Dungeons"}, {"id": "2", "name": "Minecraft"}]
    assert pick_category("minecraft", results)["id"] == "2"
    assert pick_category("mine", results)["id"] == "1"
    assert pick_category("x", []) is None


def test_singular_forms():
    _, e = _feed_one(_un("resub", "msg-param-sub-plan=1000;msg-param-cumulative-months=1;"))
    assert e.text == "resubscribed, 1 month"
    _, e = _feed_one(_bomb(1))
    assert e.text == "gifted 1 sub"
    _, e = _feed_one(_un("raid", "msg-param-viewerCount=1;msg-param-login=r;msg-param-displayName=R;"))
    assert e.text == "raided with 1 viewer"
    _, e = _feed_one("@display-name=C;id=c9;room-id=1;tmi-sent-ts=1620000000000;user-id=7 "
                     ":c!c@c.tmi.twitch.tv PRIVMSG #forsen :Cheer1 hi")
    assert e.text == "cheered 1 bit"


def test_plain_chat_creates_no_channel_entry():
    feed = ActivityFeed()
    feed.add(_map("@display-name=Bob;id=c2;room-id=1;tmi-sent-ts=1620000000000;user-id=7 "
                  ":bob!bob@bob.tmi.twitch.tv PRIVMSG #forsen :hello"))
    assert feed._channels == {}


# -- EventSub entries (twitch-eventsub-feed) -------------------------------------------

from chattersyn.services.twitch import auth  # noqa: E402
from chattersyn.services.twitch.dashboard import (  # noqa: E402
    FeedEntry,
    feed_grant_scope,
    kinds_for,
)
from chattersyn.services.twitch.eventsub import event_message  # noqa: E402

TS = dt.datetime(2026, 12, 4, 12, 0, tzinfo=dt.UTC)


def _es(sub_type, message_id="m1", channel="forsen", **event):
    base = {"user_id": "1234", "user_login": "alice", "user_name": "Alice",
            "broadcaster_user_id": "1", "broadcaster_user_login": channel}
    return event_message(sub_type, {**base, **event}, message_id, TS)


def test_follow_entry():
    """TES-20."""
    feed = ActivityFeed()
    entry = feed.add(_es("channel.follow"))
    # chat-safety AVF-117: the follower's id too, so an ignore can remove the entry
    assert entry == FeedEntry(TS, "alice", "Alice", "followed", user_id="1234")
    assert feed.entries("forsen") == [entry]


def test_redemption_entry_quotes_typed_text():
    """TES-21."""
    entry = ActivityFeed().add(_es(
        "channel.channel_points_custom_reward_redemption.add", user_input="what's your setup?",
        reward={"title": "Ask a question", "cost": 100}))
    assert entry.login == "alice"
    assert entry.text == 'redeemed Ask a question (100 points): "what\'s your setup?"'


def test_hype_train_entry_has_no_user():
    """TES-22."""
    entry = ActivityFeed().add(_es("channel.hype_train.begin", type="regular", level=1))
    assert (entry.login, entry.name, entry.text) == ("", "", "Hype train started")


def test_follow_flood_shares_the_200_cap():
    """TES-23: a sub, then 250 follows -> the 200 newest follows, no sub."""
    feed = ActivityFeed()
    sub = _map(_un("sub", "msg-param-sub-plan=1000;"))
    assert feed.add(sub) is not None
    for i in range(250):
        feed.add(_es("channel.follow", message_id=f"f{i}", channel=sub.channel_id,
                     user_login=f"bot{i}", user_name=f"bot{i}"))
    entries = feed.entries(sub.channel_id)
    assert len(entries) == 200
    assert all(e.text == "followed" for e in entries)
    assert entries[0].login == "bot249" and entries[-1].login == "bot50"


def test_kinds_for_roles():
    assert kinds_for(broadcaster=True, moderator=False) == {"follow", "redemption", "hype_train"}
    assert kinds_for(broadcaster=False, moderator=True) == {"follow"}
    assert kinds_for(broadcaster=False, moderator=False) == frozenset()


_MODERATE = auth.LEVELS["moderate"]
_EARLIER_CHANNEL = [s for s in auth.LEVELS["channel"]
                    if s not in (auth.REDEMPTIONS_SCOPE, auth.HYPE_TRAIN_SCOPE)]


def test_feed_grant_scope():
    """TES-24, TES-26, TES-27, TES-28 inputs: which permission the feed's link grants."""
    # TES-24: broadcaster with the earlier 15-scope my-channel login
    assert feed_grant_scope(True, False, _EARLIER_CHANNEL) == auth.REDEMPTIONS_SCOPE
    # TES-26: moderator at the moderate level -> nothing missing
    assert feed_grant_scope(False, True, _MODERATE) == ""
    # TES-27: moderator at the Chat level -> the follows permission
    assert feed_grant_scope(False, True, auth.LEVELS["chat"]) == auth.FOLLOWERS_SCOPE
    # TES-28: broadcaster at the Chat level -> the my-channel permissions
    assert feed_grant_scope(True, False, auth.LEVELS["chat"]) == auth.REDEMPTIONS_SCOPE
    # everything granted, or a viewer -> nothing
    assert feed_grant_scope(True, False, auth.LEVELS["channel"]) == ""
    assert feed_grant_scope(False, False, auth.LEVELS["chat"]) == ""


# -- youtube-dashboard-section 2.1: keyed sources, own-time order, YouTube dedup -------

from chattersyn.models.message import Platform  # noqa: E402
from chattersyn.services.twitch import dashboard as feed_mod  # noqa: E402
from chattersyn.services.youtube.mapper import map_item  # noqa: E402

YT = "yt:UCalice"


def _yt(msg_id, published, *, chat="Cg0", amount="$5.00", name="Erin"):
    return map_item({
        "id": msg_id,
        "snippet": {"type": "superChatEvent", "liveChatId": chat, "displayMessage": "x",
                    "publishedAt": published,
                    "superChatDetails": {"amountDisplayString": amount}},
        "authorDetails": {"channelId": "UC" + name.lower(), "displayName": name},
    })


def _cheer_at(ts: dt.datetime):
    msg = _map(f"@badges=;bits=100;display-name=Dave;id=c1;login=dave;tmi-sent-ts="
               f"{int(ts.timestamp() * 1000)};user-id=7 :dave!dave@dave PRIVMSG {CH} :Cheer100")
    return msg


def test_youtube_201st_drops_oldest_by_time():
    """YDB-9: each source keeps its own 200."""
    feed = ActivityFeed()
    feed.add(_map(_un("sub", "msg-param-sub-plan=1000;")))
    for i in range(201):
        feed.add(_yt(f"m{i}", f"2026-12-04T20:{i // 60:02d}:{i % 60:02d}Z"), key=YT)
    yt = feed.entries(YT)
    assert len(yt) == 200
    assert yt[-1].ts == dt.datetime(2026, 12, 4, 20, 0, 1, tzinfo=dt.UTC)
    assert len(feed.entries(CH)) == 1
    assert len(feed.merged([CH, YT])) == 201


def test_late_entry_sorted_by_own_time():
    """YDB-43: a Super Chat sent at 20:00:05 that arrives after a cheer sent at
    20:00:10 sits below it and keeps its own time."""
    feed = ActivityFeed()
    feed.add(_cheer_at(dt.datetime(2026, 12, 4, 20, 0, 10, tzinfo=dt.UTC)))
    feed.add(_yt("m1", "2026-12-04T20:00:05Z"), key=YT)
    merged = feed.merged([CH, YT])
    assert [e.platform for e in merged] == [Platform.TWITCH, Platform.YOUTUBE]
    assert merged[1].ts == dt.datetime(2026, 12, 4, 20, 0, 5, tzinfo=dt.UTC)
    assert merged[1].text == "sent a Super Chat: $5.00"
    assert merged[1].user_id == "UCerin"


def test_same_youtube_message_recorded_once():
    """YDB-44: two tabs on one chat, or a re-sent backlog, record it once."""
    feed = ActivityFeed()
    assert feed.add(_yt("m1", "2026-12-04T20:00:05Z"), key=YT) is not None
    assert feed.add(_yt("m1", "2026-12-04T20:00:05Z"), key=YT) is None
    assert len(feed.entries(YT)) == 1


def test_youtube_key_spans_live_chats():
    """YDB-45: the channel's next stream continues its feed."""
    feed = ActivityFeed()
    feed.add(_yt("m1", "2026-12-04T20:00:05Z", chat="chatA"), key=YT)
    feed.add(_yt("m2", "2026-12-05T20:00:05Z", chat="chatB"), key=YT)
    assert len(feed.entries(YT)) == 2


def test_backlog_entry_keeps_own_time():
    """YDB-54: a Super Chat from two minutes before joining keeps its time."""
    feed = ActivityFeed()
    feed.add(_yt("new", "2026-12-04T20:02:00Z"), key=YT)
    entry = feed.add(_yt("old", "2026-12-04T20:00:00Z"), key=YT)
    assert entry is not None
    assert entry.ts == dt.datetime(2026, 12, 4, 20, 0, 0, tzinfo=dt.UTC)
    assert [e.ts.minute for e in feed.entries(YT)] == [2, 0]


def test_merged_two_keys_newest_first():
    feed = ActivityFeed()
    feed.add(_yt("a", "2026-12-04T20:00:01Z"), key=YT)
    feed.add(_cheer_at(dt.datetime(2026, 12, 4, 20, 0, 3, tzinfo=dt.UTC)))
    feed.add(_yt("b", "2026-12-04T20:00:02Z"), key=YT)
    assert [e.ts.second for e in feed.merged([CH, YT])] == [3, 2, 1]


def test_cap_drops_oldest_by_own_time():
    """TDB-52 with own-time order: a 201st entry older than all is the one dropped."""
    feed = ActivityFeed()
    for i in range(200):
        feed.add(_yt(f"m{i}", f"2026-12-04T21:{i // 60:02d}:{i % 60:02d}Z"), key=YT)
    assert feed.add(_yt("old", "2026-12-04T19:00:00Z"), key=YT) is not None
    entries = feed.entries(YT)
    assert len(entries) == 200
    assert entries[-1].ts.hour == 21


def test_seen_ids_bounded():
    feed = ActivityFeed()
    for i in range(1500):
        feed.add(_yt(f"m{i}", "2026-12-04T20:00:00Z"), key=YT)
    assert len(feed._channels[YT].seen) <= feed_mod.SEEN_CAP == 1000


def test_youtube_message_without_key_is_ignored():
    assert ActivityFeed().add(_yt("m1", "2026-12-04T20:00:05Z")) is None


def test_twitch_feed_entries_carry_the_actor_id():
    """chat-safety AVF-117: Twitch feed entries carry who did it, so an ignore can
    remove them; ActivityFeed.forget drops them."""
    feed = ActivityFeed()
    sub = feed.add(_map(_un("sub", "msg-param-sub-plan=1000;")))
    assert sub.user_id == "9"
    gift = feed.add(_map(_gift()))
    assert gift.user_id == "9"  # the gifter (USERNOTICE user-id), not the recipient
    assert feed.forget(Platform.TWITCH, "9") == 2
    assert feed.entries("forsen") == []
    assert feed.forget(Platform.TWITCH, "9") == 0

