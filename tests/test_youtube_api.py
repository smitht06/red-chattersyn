"""services.youtube.api: YouTubeApi and YoutubeSender."""

import json

import httpx
import pytest

from chattersyn.services.youtube.api import (
    QUOTA,
    QuotaTracker,
    YouTubeApi,
    YoutubeApiError,
    YoutubeSender,
    YoutubeSendError,
    _map_error,
)
from chattersyn.services.youtube.quota import Pool

# -- YouTubeApi: quota accounting, error parsing, endpoint shapes (MockTransport). -------


def _client(handler):
    return httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://www.googleapis.com/youtube/v3")


def _api(handler, token="tok"):
    return YouTubeApi(lambda: _token(token), QuotaTracker(), client=_client(handler))


async def _token(value):
    return value


def _json_response(request, body, status=200):
    return httpx.Response(status, json=body, request=request)


# -- plumbing ---------------------------------------------------------------------------


async def test_successful_get_charges_quota():
    def handler(request):
        return _json_response(request, {"kind": "videoListResponse", "items": []})

    api = _api(handler)
    result = await api.videos("dQw4w9WgXcQ")
    assert result == {"kind": "videoListResponse", "items": []}
    assert api.quota.used == QUOTA["meta"]


async def test_quota_exceeded_marks_tracker_exhausted():
    def handler(request):
        return _json_response(request, {
            "error": {"code": 403, "message": "quota",
                      "errors": [{"reason": "quotaExceeded", "message": "quota"}]},
        }, status=403)

    api = _api(handler)
    with pytest.raises(YoutubeApiError) as exc_info:
        await api.videos("dQw4w9WgXcQ")
    assert exc_info.value.is_quota
    assert api.quota.exhausted() is True


async def test_error_reason_parsed_from_first_error():
    def handler(request):
        return _json_response(request, {
            "error": {"code": 400, "message": "bad",
                      "errors": [{"reason": "messageTextInvalid", "message": "no"}]},
        }, status=400)

    api = _api(handler)
    with pytest.raises(YoutubeApiError) as exc_info:
        await api.live_chat_insert("Cg0KC2Zvbw", "http://x")
    assert exc_info.value.reason == "messageTextInvalid"
    assert exc_info.value.http_status == 400


async def test_rate_limit_is_retryable():
    def handler(request):
        return _json_response(request, {
            "error": {"code": 429, "message": "slow down",
                      "errors": [{"reason": "rateLimitExceeded", "message": "slow"}]},
        }, status=429)

    api = _api(handler)
    with pytest.raises(YoutubeApiError) as exc_info:
        await api.videos("dQw4w9WgXcQ")
    assert exc_info.value.is_rate_limited
    assert exc_info.value.retryable


async def test_missing_token_is_unauthenticated():
    async def no_token():
        return None

    api = YouTubeApi(no_token, QuotaTracker(), client=_client(lambda r: _json_response(r, {})))
    with pytest.raises(YoutubeApiError) as exc_info:
        await api.videos("dQw4w9WgXcQ")
    assert exc_info.value.reason == "unauthenticated"


async def test_api_key_fallback_when_no_token():
    seen = {}

    def handler(request):
        seen["key"] = request.url.params.get("key")
        seen["auth"] = request.headers.get("Authorization")
        return _json_response(request, {"items": []})

    async def no_token():
        return None

    def key():
        return "APIKEY"

    api = YouTubeApi(no_token, QuotaTracker(), get_key=key, client=_client(handler))
    await api.videos("dQw4w9WgXcQ")
    assert seen["key"] == "APIKEY"
    assert seen["auth"] is None


async def test_5xx_is_retryable():
    def handler(request):
        return httpx.Response(503, request=request)

    api = _api(handler)
    with pytest.raises(YoutubeApiError) as exc_info:
        await api.videos("dQw4w9WgXcQ")
    assert exc_info.value.retryable


# -- endpoints ---------------------------------------------------------------------------


async def test_videos_404_is_none():
    def handler(request):
        return _json_response(request, {"error": {"errors": [{"reason": "notFound"}]}}, status=404)

    api = _api(handler)
    assert await api.videos("dQw4w9WgXcQ") is None


async def test_videos_batch_joins_ids():
    seen = {}

    def handler(request):
        seen["ids"] = request.url.params["id"]
        return _json_response(request, {"items": []})

    api = _api(handler)
    await api.videos_batch(["a" * 11, "b" * 11])
    assert seen["ids"] == f"{'a' * 11},{'b' * 11}"


async def test_channels_names_batch_and_quota():
    seen = {}

    def handler(request):
        seen["id"] = request.url.params["id"]
        seen["part"] = request.url.params["part"]
        return _json_response(request, {"items": [
            {"id": "UC1", "snippet": {"title": "Alice"}},
            {"id": "UC2", "snippet": {"title": "Bob"}},
        ]})

    api = _api(handler)
    names = await api.channels_names(["UC1", "UC2"])
    assert names == {"UC1": "Alice", "UC2": "Bob"}
    assert seen["id"] == "UC1,UC2"
    assert seen["part"] == "snippet"
    assert api.quota.used == QUOTA["meta"]


async def test_channel_by_handle_strips_at():
    seen = {}

    def handler(request):
        seen["handle"] = request.url.params["forHandle"]
        seen["part"] = request.url.params["part"]
        return _json_response(request, {"items": []})

    api = _api(handler)
    await api.channel_by_handle("@forsen")
    assert seen["handle"] == "forsen"
    assert "statistics" in seen["part"]  # usercard needs subscriber counts


async def test_live_chat_insert_shape():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        seen["part"] = request.url.params["part"]
        return _json_response(request, {"id": "inserted-1", "snippet": {}})

    api = _api(handler)
    result = await api.live_chat_insert("Cg0KC2Zvbw", "hello world")
    assert result["id"] == "inserted-1"
    assert seen["part"] == "snippet"
    assert seen["body"]["snippet"]["liveChatId"] == "Cg0KC2Zvbw"
    assert seen["body"]["snippet"]["type"] == "textMessageEvent"
    assert seen["body"]["snippet"]["textMessageDetails"]["messageText"] == "hello world"
    assert api.quota.used == QUOTA["insert"]


async def test_live_chat_list_shape():
    seen = {}

    def handler(request):
        seen["params"] = dict(request.url.params)
        return _json_response(request, {"items": [], "pollingIntervalMillis": 8000})

    api = _api(handler)
    await api.live_chat_list("Cg0KC2Zvbw", page_token="p1", max_results=200)
    assert seen["params"]["liveChatId"] == "Cg0KC2Zvbw"
    assert seen["params"]["pageToken"] == "p1"
    assert seen["params"]["maxResults"] == "200"
    assert api.quota.used == QUOTA["list"]


# -- live chat bans (moderation) -------------------------------------------------------


async def test_live_chat_ban_permanent_shape():
    seen = {}

    def handler(request):
        seen["method"] = request.method
        seen["params"] = dict(request.url.params)
        seen["body"] = json.loads(request.content)
        return _json_response(request, {"id": "ban-123"})

    api = _api(handler)
    resp = await api.live_chat_ban("lc1", "UCbad")
    assert resp == {"id": "ban-123"}
    assert api.quota.used == QUOTA["ban"]
    assert seen["method"] == "POST"
    assert seen["params"] == {"part": "snippet"}
    assert seen["body"] == {"snippet": {
        "liveChatId": "lc1", "type": "permanent",
        "bannedUserDetails": {"channelId": "UCbad"}}}


async def test_live_chat_ban_temporary_has_duration():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return _json_response(request, {"id": "ban-4"})

    api = _api(handler)
    resp = await api.live_chat_ban("lc1", "UCbad", duration=300)
    assert resp == {"id": "ban-4"}
    snippet = seen["body"]["snippet"]
    assert snippet["type"] == "temporary"
    assert snippet["banDurationSeconds"] == 300


async def test_live_chat_unban_delete_shape():
    seen = {}

    def handler(request):
        seen["method"] = request.method
        seen["params"] = dict(request.url.params)
        return httpx.Response(204, request=request)

    api = _api(handler)
    resp = await api.live_chat_unban("ban-123")
    assert resp == {}
    assert api.quota.used == QUOTA["ban"]
    assert seen["method"] == "DELETE"
    assert seen["params"] == {"id": "ban-123"}


# -- liveBroadcasts.list (Stream tab) --------------------------------------------------


async def test_live_broadcasts_mine_shape_and_quota():
    seen = {}

    def handler(request):
        seen["path"] = request.url.path
        seen["params"] = dict(request.url.params)
        return _json_response(request, {"items": []})

    api = _api(handler)
    assert await api.live_broadcasts_mine() == []
    assert seen["path"].endswith("/liveBroadcasts")
    assert seen["params"]["part"] == "snippet,contentDetails,status,statistics"
    assert seen["params"]["mine"] == "true"
    assert api.quota.used == QUOTA["meta"]


async def test_live_broadcasts_mine_omits_broadcast_status():
    # The live API rejects mine=true + broadcastStatus with a 400
    # (incompatibleParameters) despite the discovery doc allowing it —
    # the request must never carry the parameter.
    seen = {}

    def handler(request):
        seen["params"] = dict(request.url.params)
        return _json_response(request, {"items": []})

    api = _api(handler)
    await api.live_broadcasts_mine()
    assert "broadcastStatus" not in seen["params"]


async def test_unauthenticated_error_property():
    for status, reason in ((401, "unauthenticated"), (401, "authError")):
        assert YoutubeApiError(status, reason, "nope").is_unauthenticated
    assert not YoutubeApiError(403, "quotaExceeded", "quota").is_unauthenticated


def test_has_usable_key():
    key = {"value": ""}
    api = YouTubeApi(lambda: _token("tok"), QuotaTracker(),
                     get_key=lambda: key["value"] or None, client=_client(None))
    assert api.has_usable_key() is False  # no key set
    key["value"] = "K"
    assert api.has_usable_key() is True
    api.key_problem = "keyInvalid"
    assert api.has_usable_key() is False  # rejected key
    api.reset_key_problem()
    assert api.has_usable_key() is True
    assert YouTubeApi(lambda: _token("tok"), QuotaTracker(),
                      client=_client(None)).has_usable_key() is False  # no key source


# -- youtube-dashboard-section (task 1.1) ---------------------------------------------


async def test_videos_asks_statistics_at_one_unit():
    seen = {}

    def handler(request):
        seen["part"] = request.url.params["part"]
        return _json_response(request, {"items": []})

    api = _api(handler)
    await api.videos("vid1")
    assert seen["part"] == "liveStreamingDetails,snippet,statistics"
    assert api.quota.used == 1


async def test_video_categories_request():
    seen = {}

    def handler(request):
        seen.update(path=request.url.path, params=dict(request.url.params))
        return _json_response(request, {"items": [{"id": "20", "snippet": {
            "title": "Gaming", "assignable": True}}]})

    api = _api(handler)
    items = await api.video_categories("DE", "de")
    assert seen["path"].endswith("/videoCategories")
    assert seen["params"]["part"] == "snippet"
    assert seen["params"]["regionCode"] == "DE"
    assert seen["params"]["hl"] == "de"
    assert items[0]["id"] == "20"
    assert api.quota.used == 1


async def test_update_video_snippet_charges_50():
    seen = {}

    def handler(request):
        seen.update(method=request.method, path=request.url.path,
                    part=request.url.params["part"], body=json.loads(request.content))
        return _json_response(request, {"id": "vid1"})

    api = _api(handler)
    snippet = {"title": "Speedrun night", "categoryId": "20", "description": "d",
               "tags": ["a"]}
    await api.update_video_snippet("vid1", snippet)
    assert seen["method"] == "PUT"
    assert seen["path"].endswith("/videos")
    assert seen["part"] == "snippet"
    assert seen["body"] == {"id": "vid1", "snippet": snippet}
    assert QUOTA["update"] == 50
    assert api.quota.used == 50


# -- the App Store build's built-in key (AVF-62, AVF-27) ----------------------------


def _builtin_api(handler, *, token=None, key=None):
    return YouTubeApi(lambda: _token(token), QuotaTracker(), client=_client(handler),
                      get_key=lambda: key, get_builtin_key=lambda: "BUILTIN")


async def test_own_key_pays_in_app_store_build_AVF_62():
    """AVF-62: no sign-in or own key: the built-in key in the App Store pool; an own key pays."""
    seen = []

    def handler(request):
        seen.append(request)
        return _json_response(request, {"items": []})

    api = _builtin_api(handler)
    await api.channel_by_handle("@chan")
    assert seen[-1].url.params.get("key") == "BUILTIN"
    assert "authorization" not in seen[-1].headers
    assert api.quota.used_in(Pool.APP_STORE) == 1
    assert await api.read_pool() is Pool.APP_STORE

    own = _builtin_api(handler, key="MINE")
    await own.channel_by_handle("@chan")
    assert seen[-1].url.params.get("key") == "MINE"
    assert own.quota.used_in(Pool.KEY) == 1
    assert own.quota.used_in(Pool.APP_STORE) == 0


async def test_signin_pays_before_the_builtin_key_AVF_27():
    """AVF-27: a sign-in (own client) pays for public reads before the built-in key."""
    seen = []

    def handler(request):
        seen.append(request)
        return _json_response(request, {"items": []})

    api = _builtin_api(handler, token="tok")
    await api.channel_by_handle("@chan")
    assert seen[-1].headers.get("authorization") == "Bearer tok"
    assert "key" not in seen[-1].url.params
    assert api.quota.used_in(Pool.APP_STORE) == 0
    assert await api.read_pool() is Pool.SHARED


async def test_builtin_key_quota_marks_the_app_store_pool():
    """A quota error on a built-in-key read uses up the App Store pool only."""
    def handler(request):
        return _json_response(request, {"error": {"code": 403, "message": "q", "errors": [
            {"reason": "quotaExceeded", "message": "q"}]}}, 403)

    api = _builtin_api(handler)
    with pytest.raises(YoutubeApiError):
        await api.channel_by_handle("@chan")
    assert api.quota.exhausted(Pool.APP_STORE)
    assert not api.quota.exhausted(Pool.SHARED)
    with pytest.raises(YoutubeApiError) as caught:
        await api.channel_by_handle("@chan")  # no call while it waits
    assert caught.value.is_quota


# -- YoutubeSender: validation, bucket pacing, error mapping. ----------------------------


def _sender(handler, **kwargs):
    api = YouTubeApi(lambda: _fixed_token(), QuotaTracker(), client=_client(handler))
    kwargs.setdefault("capacity", 100)  # avoid waiting on the bucket in tests
    kwargs.setdefault("spacing", 0.0)
    return YoutubeSender(api, **kwargs)


async def _fixed_token():
    return "tok"


# -- validation -----------------------------------------------------------------------


def test_validate_ok():
    assert _sender(lambda r: None).validate("hello") is None


def test_validate_too_long():
    error = _sender(lambda r: None).validate("x" * 201)
    assert error is not None
    assert error.reason == "too_long"


def test_validate_url_blocked():
    error = _sender(lambda r: None).validate("check https://example.com")
    assert error is not None
    assert error.reason == "url_blocked"


def test_validate_url_allowed_when_configured_off():
    assert _sender(lambda r: None, block_urls=False).validate("check https://example.com") is None


def test_validate_exact_limit_ok():
    assert _sender(lambda r: None).validate("x" * 200) is None


# -- send + error mapping -------------------------------------------------------------


async def test_send_posts_and_returns_inserted_resource():
    async def handler(request):
        import httpx
        return httpx.Response(200, json={"id": "inserted-1"}, request=request)

    result = await _sender(handler).send("Cg0KC2Zvbw", "hello")
    assert result["id"] == "inserted-1"


async def test_send_validation_failure_raises_before_http():
    called = False

    async def handler(request):
        nonlocal called
        called = True
        import httpx
        return httpx.Response(200, json={"id": "x"}, request=request)

    with pytest.raises(YoutubeSendError) as exc_info:
        await _sender(handler).send("Cg0KC2Zvbw", "https://example.com")
    assert exc_info.value.reason == "url_blocked"
    assert not called


async def test_send_maps_message_invalid():
    async def handler(request):
        import httpx
        return httpx.Response(400, json={
            "error": {"code": 400, "message": "bad",
                      "errors": [{"reason": "messageTextInvalid", "message": "no"}]},
        }, request=request)

    with pytest.raises(YoutubeSendError) as exc_info:
        await _sender(handler).send("Cg0KC2Zvbw", "<b>hi</b>")
    assert exc_info.value.reason == "message_invalid"
    assert not exc_info.value.retryable


@pytest.mark.parametrize("reason,expected", [
    ("quotaExceeded", "quota_exhausted"),
    ("rateLimitExceeded", "rate_limited"),
    ("liveChatEnded", "chat_ended"),
    ("liveChatDisabled", "chat_disabled"),
    ("liveChatNotFound", "chat_not_found"),
    ("forbidden", "forbidden"),
    ("backendError", "transient"),
])
def test_error_mapping(reason, expected):
    error = _map_error(YoutubeApiError(
        403 if reason not in ("rateLimitExceeded", "backendError") else 429,
        reason, "detail", retryable=reason in ("rateLimitExceeded", "backendError")))
    assert error.reason == expected
    if reason == "rateLimitExceeded":
        assert error.retryable


def test_5xx_transient_is_not_retryable():
    # A 5xx may have committed the non-idempotent insert — retrying could
    # double-post, so only rateLimitExceeded gets retryable=True.
    error = _map_error(YoutubeApiError(503, "backendError", "boom", retryable=True))
    assert error.reason == "transient"
    assert not error.retryable


async def test_bucket_spacing_limits_pace():
    # 3 capacity with 1/s refill: sends must be spaced ~1s apart
    import time

    async def handler(request):
        import httpx
        return httpx.Response(200, json={"id": "x"}, request=request)

    sender = _sender(handler, capacity=3.0, window=3.0, spacing=0.0)
    start = time.monotonic()
    for i in range(4):
        await sender.send("Cg0KC2Zvbw", f"msg {i}")
    elapsed = time.monotonic() - start
    assert elapsed >= 0.9  # the 4th send waited for a token
