"""services.twitch.helix: the Helix client and Twitch pins."""

import datetime as dt

import httpx
import respx

from chattersyn.models import Badge
from chattersyn.services.twitch.helix import (
    BASE,
    PIN_LENGTHS,
    ChatPin,
    Helix,
    HelixError,
    failure_row,
    pin_from_helix,
)

# -- Helix client: user-token provider, 401 repull, badges, emotes, users. ---------------


class FakeTokenProvider:
    """Returns the queued tokens one by one, then None; counts pulls."""

    def __init__(self, tokens):
        self.tokens = list(tokens)
        self.calls = 0

    async def __call__(self):
        self.calls += 1
        return self.tokens.pop(0) if self.tokens else None


def make_helix(tokens):
    provider = FakeTokenProvider(tokens)
    return provider, Helix("cid", provider)


@respx.mock
async def test_token_pulled_once_and_reused():
    provider, helix = make_helix(["tok-1"])
    api_route = respx.get(f"{BASE}/chat/badges/global").mock(
        return_value=httpx.Response(200, json={"data": []})
    )
    try:
        await helix.global_badges()
        await helix.global_badges()
    finally:
        await helix.close()
    assert provider.calls == 1
    assert api_route.call_count == 2
    assert api_route.calls[0].request.headers["Authorization"] == "Bearer tok-1"


@respx.mock
async def test_401_forces_repull_then_retry():
    provider, helix = make_helix(["tok-stale", "tok-new"])
    api_route = respx.get(f"{BASE}/chat/badges/global").mock(
        side_effect=[
            httpx.Response(401, json={"error": "Unauthorized"}),
            httpx.Response(200, json={"data": []}),
        ]
    )
    try:
        await helix.global_badges()
    finally:
        await helix.close()
    assert provider.calls == 2
    assert api_route.call_count == 2
    assert api_route.calls[1].request.headers["Authorization"] == "Bearer tok-new"


@respx.mock
async def test_401_with_no_replacement_token_raises():
    provider, helix = make_helix(["tok-stale"])
    api_route = respx.get(f"{BASE}/chat/badges/global").mock(
        return_value=httpx.Response(401, json={"error": "Unauthorized"})
    )
    try:
        try:
            await helix.global_badges()
            raise AssertionError("expected HelixError")
        except HelixError:
            pass
    finally:
        await helix.close()
    assert provider.calls == 2
    assert api_route.call_count == 1  # no second attempt without a token


@respx.mock
async def test_no_token_raises_without_api_call():
    provider, helix = make_helix([])
    api_route = respx.get(f"{BASE}/chat/badges/global").mock(
        return_value=httpx.Response(200, json={"data": []})
    )
    try:
        try:
            await helix.global_badges()
            raise AssertionError("expected HelixError")
        except HelixError:
            pass
    finally:
        await helix.close()
    assert provider.calls == 1
    assert api_route.call_count == 0


@respx.mock
async def test_second_401_propagates_http_error():
    provider, helix = make_helix(["tok-stale", "tok-new"])
    respx.get(f"{BASE}/chat/badges/global").mock(
        return_value=httpx.Response(401, json={"error": "Unauthorized"})
    )
    try:
        try:
            await helix.global_badges()
            raise AssertionError("expected HTTPStatusError")
        except httpx.HTTPStatusError:
            pass
    finally:
        await helix.close()
    assert provider.calls == 2


@respx.mock
async def test_invalidate_token_forces_repull():
    provider, helix = make_helix(["tok-1", "tok-2"])
    respx.get(f"{BASE}/chat/badges/global").mock(
        return_value=httpx.Response(200, json={"data": []})
    )
    try:
        await helix.global_badges()
        helix.invalidate_token()
        await helix.global_badges()
    finally:
        await helix.close()
    assert provider.calls == 2


@respx.mock
async def test_badges_parsed_into_lookup():
    respx.get(f"{BASE}/chat/badges/global").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": [
                    {
                        "set_id": "moderator",
                        "versions": [
                            {
                                "id": "1",
                                "image_url_1x": "https://x/m1.png",
                                "image_url_2x": "https://x/m2.png",
                                "image_url_4x": "https://x/m4.png",
                                "title": "Moderator",
                                "click_action": None,
                                "description": "Chat moderator",
                            }
                        ],
                    }
                ]
            },
        )
    )
    _, helix = make_helix(["tok-1"])
    try:
        badges = await helix.global_badges()
    finally:
        await helix.close()
    assert isinstance(badges["moderator"]["1"], Badge)
    assert badges["moderator"]["1"].title == "Moderator"
    assert badges["moderator"]["1"].urls["4x"] == "https://x/m4.png"


@respx.mock
async def test_channel_emotes_and_user():
    respx.get(f"{BASE}/chat/emotes", params={"broadcaster_id": "1"}).mock(
        return_value=httpx.Response(
            200, json={"data": [{"id": "25", "name": "Kappa"}, {"id": "1902", "name": "Keepo"}]}
        )
    )
    respx.get(f"{BASE}/users", params={"login": "forsen"}).mock(
        return_value=httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "22484632",
                        "login": "forsen",
                        "display_name": "Forsen",
                        "profile_image_url": "https://x/p.png",
                        "created_at": "2013-11-25T00:00:00Z",
                    }
                ]
            },
        )
    )
    respx.get(f"{BASE}/users", params={"login": "nobody_zzz"}).mock(
        return_value=httpx.Response(200, json={"data": []})
    )
    _, helix = make_helix(["tok-1"])
    try:
        assert await helix.channel_emotes("1") == {"25": "Kappa", "1902": "Keepo"}
        user = await helix.user_by_login("forsen")
        assert user and user["id"] == "22484632" and user["display_name"] == "Forsen"
        assert user["created_at"] == "2013-11-25T00:00:00Z"  # usercard Created row
        assert await helix.user_by_login("nobody_zzz") is None
    finally:
        await helix.close()


@respx.mock
async def test_global_emotes():
    respx.get(f"{BASE}/chat/emotes/global").mock(
        return_value=httpx.Response(
            200, json={"data": [{"id": "1", "name": "BibleThump"}, {"id": "25", "name": "Kappa"}]}
        )
    )
    _, helix = make_helix(["tok-1"])
    try:
        assert await helix.global_emotes() == {"1": "BibleThump", "25": "Kappa"}
    finally:
        await helix.close()


@respx.mock
async def test_channel_follower_since():
    """TUF-4/5: /channels/followers?user_id= gives when a user followed a channel."""
    respx.get(f"{BASE}/channels/followers", params={"broadcaster_id": "2", "user_id": "1"}).mock(
        return_value=httpx.Response(200, json={"total": 50, "data": [
            {"user_id": "1", "user_login": "bob", "followed_at": "2024-03-05T10:00:00Z"}]}))
    respx.get(f"{BASE}/channels/followers", params={"broadcaster_id": "2", "user_id": "9"}).mock(
        return_value=httpx.Response(200, json={"total": 50, "data": []}))
    _, helix = make_helix(["tok-1"])
    try:
        assert await helix.channel_follower_since("2", "1") == "2024-03-05T10:00:00Z"
        assert await helix.channel_follower_since("2", "9") is None
    finally:
        await helix.close()


@respx.mock
async def test_channel_followers_total():
    respx.get(f"{BASE}/channels/followers", params={"broadcaster_id": "2"}).mock(
        return_value=httpx.Response(200, json={"total": 12345})
    )
    respx.get(f"{BASE}/channels/followers", params={"broadcaster_id": "9"}).mock(
        return_value=httpx.Response(200, json={"total": "not-a-number"})
    )
    _, helix = make_helix(["tok-1"])
    try:
        assert await helix.channel_followers("2") == 12345
        assert await helix.channel_followers("9") is None
    finally:
        await helix.close()


# -- moderation -----------------------------------------------------------------------


@respx.mock
async def test_ban_and_timeout_post_moderation_bans():
    import json
    route = respx.post(f"{BASE}/moderation/bans").mock(
        return_value=httpx.Response(200, json={"data": [{}]}))
    _, helix = make_helix(["tok-1"])
    try:
        await helix.ban_user("10", "20", "30", reason="spam")
        await helix.ban_user("10", "20", "30", duration=600)
    finally:
        await helix.close()
    first, second = (call.request for call in route.calls)
    assert dict(first.url.params) == {"broadcaster_id": "10", "moderator_id": "20"}
    assert json.loads(first.content) == {"data": {"user_id": "30", "reason": "spam"}}
    assert json.loads(second.content) == {"data": {"user_id": "30", "duration": 600}}


@respx.mock
async def test_unban_deletes_moderation_bans():
    route = respx.delete(f"{BASE}/moderation/bans").mock(return_value=httpx.Response(204))
    _, helix = make_helix(["tok-1"])
    try:
        await helix.unban_user("10", "20", "30")
    finally:
        await helix.close()
    assert dict(route.calls[0].request.url.params) == {
        "broadcaster_id": "10", "moderator_id": "20", "user_id": "30"}


@respx.mock
async def test_moderation_error_carries_twitch_message():
    respx.post(f"{BASE}/moderation/bans").mock(return_value=httpx.Response(
        400, json={"error": "Bad Request", "status": 400,
                   "message": "The user specified in the user_id field is already banned."}))
    _, helix = make_helix(["tok-1"])
    try:
        await helix.ban_user("10", "20", "30")
        raise AssertionError("expected HelixError")
    except HelixError as exc:
        assert "already banned" in str(exc)
    finally:
        await helix.close()


# -- moderation / broadcaster command endpoints (THM-7) ---------------------------------

import json  # noqa: E402

import pytest  # noqa: E402


async def _call_once(method, path, response, invoke):
    route = respx.route(method=method, url=f"{BASE}{path}").mock(return_value=response)
    _, helix = make_helix(["tok-1"])
    try:
        result = await invoke(helix)
    finally:
        await helix.close()
    request = route.calls[0].request
    body = json.loads(request.content) if request.content else None
    return result, dict(request.url.params), body


OK = httpx.Response(200, json={"data": [{}]})
NO_CONTENT = httpx.Response(204)


@respx.mock
async def test_warn_user_posts_moderation_warnings():
    _, params, body = await _call_once(
        "POST", "/moderation/warnings", OK, lambda h: h.warn_user("10", "20", "30", "be nice"))
    assert params == {"broadcaster_id": "10", "moderator_id": "20"}
    assert body == {"data": {"user_id": "30", "reason": "be nice"}}


@respx.mock
@pytest.mark.parametrize("method_name,http,path", [
    ("add_moderator", "POST", "/moderation/moderators"),
    ("remove_moderator", "DELETE", "/moderation/moderators"),
    ("add_vip", "POST", "/channels/vips"),
    ("remove_vip", "DELETE", "/channels/vips"),
])
async def test_role_endpoints(method_name, http, path):
    _, params, body = await _call_once(
        http, path, NO_CONTENT, lambda h: getattr(h, method_name)("10", "30"))
    assert params == {"broadcaster_id": "10", "user_id": "30"}
    assert body is None


@respx.mock
async def test_send_announcement_posts_message_and_color():
    _, params, body = await _call_once(
        "POST", "/chat/announcements", NO_CONTENT,
        lambda h: h.send_announcement("10", "20", "hello", "green"))
    assert params == {"broadcaster_id": "10", "moderator_id": "20"}
    assert body == {"message": "hello", "color": "green"}


@respx.mock
async def test_chat_settings_sends_only_given_fields():
    _, params, body = await _call_once(
        "PATCH", "/chat/settings", OK,
        lambda h: h.update_chat_settings("10", "20", slow_mode=True, slow_mode_wait_time=10))
    assert params == {"broadcaster_id": "10", "moderator_id": "20"}
    assert body == {"slow_mode": True, "slow_mode_wait_time": 10}


@respx.mock
async def test_send_shoutout_posts_ids_as_query():
    _, params, body = await _call_once(
        "POST", "/chat/shoutouts", NO_CONTENT, lambda h: h.send_shoutout("10", "20", "40"))
    assert params == {"from_broadcaster_id": "10", "to_broadcaster_id": "40",
                      "moderator_id": "20"}
    assert body is None


@respx.mock
async def test_set_shield_mode_puts_is_active():
    _, params, body = await _call_once(
        "PUT", "/moderation/shield_mode", OK, lambda h: h.set_shield_mode("10", "20", True))
    assert params == {"broadcaster_id": "10", "moderator_id": "20"}
    assert body == {"is_active": True}


@respx.mock
async def test_delete_chat_messages_with_and_without_id():
    _, params, _ = await _call_once(
        "DELETE", "/moderation/chat", NO_CONTENT,
        lambda h: h.delete_chat_messages("10", "20", "abc-123"))
    assert params == {"broadcaster_id": "10", "moderator_id": "20", "message_id": "abc-123"}
    respx.reset()
    _, params, _ = await _call_once(
        "DELETE", "/moderation/chat", NO_CONTENT, lambda h: h.delete_chat_messages("10", "20"))
    assert params == {"broadcaster_id": "10", "moderator_id": "20"}


@respx.mock
async def test_start_and_cancel_raid():
    _, params, _ = await _call_once("POST", "/raids", OK, lambda h: h.start_raid("10", "40"))
    assert params == {"from_broadcaster_id": "10", "to_broadcaster_id": "40"}
    respx.reset()
    _, params, _ = await _call_once("DELETE", "/raids", NO_CONTENT, lambda h: h.cancel_raid("10"))
    assert params == {"broadcaster_id": "10"}


@respx.mock
async def test_start_commercial_posts_length():
    _, _, body = await _call_once(
        "POST", "/channels/commercial", OK, lambda h: h.start_commercial("10", 60))
    assert body == {"broadcaster_id": "10", "length": 60}


@respx.mock
async def test_create_marker_posts_user_id():
    _, _, body = await _call_once(
        "POST", "/streams/markers", OK, lambda h: h.create_marker("10"))
    assert body == {"user_id": "10"}


@respx.mock
async def test_modify_channel_sends_only_given_field():
    _, params, body = await _call_once(
        "PATCH", "/channels", NO_CONTENT, lambda h: h.modify_channel("10", title="New title"))
    assert params == {"broadcaster_id": "10"}
    assert body == {"title": "New title"}
    respx.reset()
    _, _, body = await _call_once(
        "PATCH", "/channels", NO_CONTENT, lambda h: h.modify_channel("10", game_id="509658"))
    assert body == {"game_id": "509658"}


@respx.mock
async def test_search_categories_returns_id_and_name_in_order():
    result, params, _ = await _call_once(
        "GET", "/search/categories",
        httpx.Response(200, json={"data": [
            {"id": "1", "name": "Just Chatting", "box_art_url": "x"},
            {"id": "2", "name": "Chatting Sims", "box_art_url": "y"}]}),
        lambda h: h.search_categories("chat"))
    assert params == {"query": "chat"}
    assert result == [{"id": "1", "name": "Just Chatting"}, {"id": "2", "name": "Chatting Sims"}]


@respx.mock
async def test_list_moderators_follows_pages():
    def page(request):
        after = request.url.params.get("after")
        if after is None:
            return httpx.Response(200, json={
                "data": [{"user_login": "a"}, {"user_login": "b"}],
                "pagination": {"cursor": "c1"}})
        return httpx.Response(200, json={"data": [{"user_login": "c"}], "pagination": {}})
    route = respx.get(f"{BASE}/moderation/moderators").mock(side_effect=page)
    _, helix = make_helix(["tok-1"])
    try:
        names = await helix.list_moderators("10")
    finally:
        await helix.close()
    assert names == ["a", "b", "c"]
    assert dict(route.calls[0].request.url.params) == {"broadcaster_id": "10", "first": "100"}
    assert route.calls[1].request.url.params["after"] == "c1"


@respx.mock
async def test_list_vips_returns_logins():
    respx.get(f"{BASE}/channels/vips").mock(return_value=httpx.Response(
        200, json={"data": [{"user_login": "v1"}], "pagination": {}}))
    _, helix = make_helix(["tok-1"])
    try:
        assert await helix.list_vips("10") == ["v1"]
    finally:
        await helix.close()


@respx.mock
@pytest.mark.parametrize("http,path,invoke", [
    ("PATCH", "/chat/settings", lambda h: h.update_chat_settings("1", "2", emote_mode=True)),
    ("PUT", "/moderation/shield_mode", lambda h: h.set_shield_mode("1", "2", True)),
    ("POST", "/raids", lambda h: h.start_raid("1", "3")),
])
async def test_helix_error_carries_twitch_message(http, path, invoke):
    respx.route(method=http, url=f"{BASE}{path}").mock(return_value=httpx.Response(
        400, json={"error": "Bad Request", "status": 400, "message": "Twitch says no."}))
    _, helix = make_helix(["tok-1"])
    with pytest.raises(HelixError, match="Twitch says no."):
        try:
            await invoke(helix)
        finally:
            await helix.close()


# -- pinned chat (pinned-messages) ----------------------------------------------------------


@respx.mock
async def test_get_chat_pin_returns_first_entry_or_none():
    _, helix = make_helix(["tok"])
    route = respx.get(f"{BASE}/chat/pins").mock(side_effect=[
        httpx.Response(200, json={"data": [{"message_id": "m1"}]}),
        httpx.Response(200, json={"data": []}),
    ])
    try:
        assert await helix.get_chat_pin("b1", "u1") == {"message_id": "m1"}
        assert await helix.get_chat_pin("b1", "u1") is None
    finally:
        await helix.close()
    assert dict(route.calls[0].request.url.params) == {"broadcaster_id": "b1", "moderator_id": "u1"}


@respx.mock
async def test_pin_chat_message_with_and_without_duration():
    _, helix = make_helix(["tok"])
    route = respx.put(f"{BASE}/chat/pins").mock(return_value=httpx.Response(204))
    try:
        await helix.pin_chat_message("b1", "u1", "m1", None)
        await helix.pin_chat_message("b1", "u1", "m1", 300)
    finally:
        await helix.close()
    assert dict(route.calls[0].request.url.params) == {
        "broadcaster_id": "b1", "moderator_id": "u1", "message_id": "m1"}
    assert route.calls[1].request.url.params["duration_seconds"] == "300"


@respx.mock
async def test_unpin_and_error_status():
    _, helix = make_helix(["tok"])
    respx.delete(f"{BASE}/chat/pins").mock(return_value=httpx.Response(204))
    respx.put(f"{BASE}/chat/pins").mock(
        return_value=httpx.Response(409, json={"message": "already pinned"}))
    try:
        await helix.unpin_chat_message("b1", "u1", "m1")
        try:
            await helix.pin_chat_message("b1", "u1", "m1", None)
        except HelixError as exc:
            assert exc.status == 409
        else:
            raise AssertionError("no HelixError")
    finally:
        await helix.close()


# -- dashboard reads --------------------------------------------------------------------


@respx.mock
async def test_channel_info_offline():
    respx.get(f"{BASE}/channels", params={"broadcaster_id": "2"}).mock(
        return_value=httpx.Response(200, json={"data": [
            {"title": "Hello", "game_id": "509658", "game_name": "Just Chatting"}]}))
    _, helix = make_helix(["tok-1"])
    try:
        assert await helix.channel_info("2") == {
            "title": "Hello", "game_id": "509658", "game_name": "Just Chatting"}
    finally:
        await helix.close()


@respx.mock
async def test_channel_info_missing():
    respx.get(f"{BASE}/channels").mock(return_value=httpx.Response(200, json={"data": []}))
    _, helix = make_helix(["tok-1"])
    try:
        assert await helix.channel_info("2") is None
    finally:
        await helix.close()


@respx.mock
async def test_shield_mode_reads_is_active():
    route = respx.get(f"{BASE}/moderation/shield_mode").mock(
        return_value=httpx.Response(200, json={"data": [{"is_active": True}]}))
    _, helix = make_helix(["tok-1"])
    try:
        assert await helix.shield_mode("2", "5") is True
    finally:
        await helix.close()
    params = route.calls[0].request.url.params
    assert params["broadcaster_id"] == "2" and params["moderator_id"] == "5"


# -- EventSub subscriptions (twitch-eventsub-feed) -------------------------------------

@respx.mock
async def test_create_eventsub_subscription_uses_websocket_session():
    created = {"id": "sub-1", "type": "channel.follow", "version": "2", "status": "enabled"}
    result, params, body = await _call_once(
        "POST", "/eventsub/subscriptions",
        httpx.Response(202, json={"data": [created], "total": 1}),
        lambda h: h.create_eventsub_subscription(
            "channel.follow", "2", {"broadcaster_user_id": "10", "moderator_user_id": "20"},
            "session-1"))
    assert params == {}
    assert body == {"type": "channel.follow", "version": "2",
                    "condition": {"broadcaster_user_id": "10", "moderator_user_id": "20"},
                    "transport": {"method": "websocket", "session_id": "session-1"}}
    assert result == created


@respx.mock
async def test_create_eventsub_subscription_refusal_carries_twitch_message():
    respx.post(f"{BASE}/eventsub/subscriptions").mock(return_value=httpx.Response(
        429, json={"error": "Too Many Requests", "status": 429,
                   "message": "websocket transports limit exceeded"}))
    _, helix = make_helix(["tok-1"])
    try:
        with pytest.raises(HelixError) as info:
            await helix.create_eventsub_subscription("channel.follow", "2", {}, "s")
    finally:
        await helix.close()
    assert str(info.value) == "websocket transports limit exceeded"
    assert info.value.status == 429


@respx.mock
async def test_delete_eventsub_subscription():
    result, params, body = await _call_once(
        "DELETE", "/eventsub/subscriptions", NO_CONTENT,
        lambda h: h.delete_eventsub_subscription("sub-1"))
    assert params == {"id": "sub-1"}
    assert body is None and result is None


# -- block list (chat safety) ------------------------------------------------------------


@respx.mock
async def test_blocked_users_follows_pagination():
    _, helix = make_helix(["tok"])
    route = respx.get(f"{BASE}/users/blocks").mock(side_effect=[
        httpx.Response(200, json={"data": [{"user_id": "1", "user_login": "carol",
                                            "display_name": "Carol"}],
                                  "pagination": {"cursor": "next"}}),
        httpx.Response(200, json={"data": [{"user_id": "2", "user_login": "dan",
                                            "display_name": "Dan"}],
                                  "pagination": {}}),
    ])
    rows = await helix.blocked_users("7")
    assert rows == [{"user_id": "1", "user_login": "carol", "display_name": "Carol"},
                    {"user_id": "2", "user_login": "dan", "display_name": "Dan"}]
    first, second = (call.request.url.params for call in route.calls)
    assert dict(first) == {"broadcaster_id": "7", "first": "100"}
    assert dict(second) == {"broadcaster_id": "7", "first": "100", "after": "next"}


@respx.mock
async def test_block_and_unblock_user():
    _, helix = make_helix(["tok"])
    put = respx.put(f"{BASE}/users/blocks", params={"target_user_id": "123"}).mock(
        return_value=httpx.Response(204))
    delete = respx.delete(f"{BASE}/users/blocks", params={"target_user_id": "123"}).mock(
        return_value=httpx.Response(204))
    await helix.block_user("123")
    await helix.unblock_user("123")
    assert put.called and delete.called


@respx.mock
async def test_block_failure_raises_helix_error():
    _, helix = make_helix(["tok"])
    respx.put(f"{BASE}/users/blocks").mock(return_value=httpx.Response(
        400, json={"message": "Invalid target_user_id"}))
    try:
        await helix.block_user("x")
    except HelixError as exc:
        assert str(exc) == "Invalid target_user_id"
    else:
        raise AssertionError("no HelixError")


# -- pinned-messages: Twitch pin answers -> ChatPin, and pin failure rows. ---------------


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
