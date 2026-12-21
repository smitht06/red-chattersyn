"""YouTubeAuth: loopback capture flow, exchange/persist, expiry clearing."""

import asyncio
import json
import time
import urllib.parse
from types import SimpleNamespace

import pytest
from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials

from chattersyn.services.youtube import auth as auth_module
from chattersyn.services.youtube.auth import TOKEN_KEY, YouTubeAuth, YouTubeAuthError


class DictStore:
    def __init__(self, data=None):
        self.data = dict(data or {})

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value):
        self.data[key] = value

    def delete(self, key):
        self.data.pop(key, None)


CLIENT_SECRETS = {
    "installed": {
        "client_id": "cid.apps.googleusercontent.com",
        "project_id": "p",
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
        "auth_provider_x509_cert_url": "https://www.googleapis.com/oauth2/v1/certs",
        "client_secret": "sekrit",
        "redirect_uris": ["http://localhost"],
    }
}


class FakeFlow:
    """Stand-in for google_auth_oauthlib.flow.InstalledAppFlow."""

    last_config: dict = {}
    fetch_calls: list[dict] = []

    @classmethod
    def from_client_config(cls, config, scopes, redirect_uri=None):
        cls.last_config = {"config": config, "scopes": scopes, "redirect_uri": redirect_uri}
        return cls()

    def authorization_url(self, prompt=None, access_type=None):
        assert prompt == "consent"  # forces a refresh token every time
        assert access_type == "offline"
        return "https://accounts.example/authorize?x=1", "state-abc"

    def fetch_token(self, code=None):
        FakeFlow.fetch_calls.append({"code": code})
        self.credentials = _creds("acc-1")


def _creds(access_token, refresh_token="ref-1"):
    return Credentials(
        token=access_token,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id="cid",
        client_secret="sekrit",
    )


def _token_blob(access_token="acc-old", refresh_token="ref-old",
                expiry="2020-01-01T00:00:00Z"):
    # from_authorized_user_info treats a missing expiry as expired.
    return json.dumps({
        "token": access_token, "refresh_token": refresh_token,
        "token_uri": "https://oauth2.googleapis.com/token",
        "client_id": "cid", "client_secret": "sekrit",
        "expiry": expiry,
    })


@pytest.fixture
def fake_flow(monkeypatch):
    import google_auth_oauthlib.flow as flow_module

    FakeFlow.last_config = {}
    FakeFlow.fetch_calls = []
    monkeypatch.setattr(flow_module, "InstalledAppFlow", FakeFlow)
    yield FakeFlow


async def browser_get(url: str) -> str:
    """Simulate the browser redirect over a raw socket (respx-free)."""
    parsed = urllib.parse.urlparse(url)
    reader, writer = await asyncio.open_connection(parsed.hostname, parsed.port)
    writer.write(
        f"GET {parsed.path}?{parsed.query} HTTP/1.1\r\n"
        f"Host: {parsed.hostname}\r\nConnection: close\r\n\r\n".encode()
    )
    await writer.drain()
    data = await reader.read()
    writer.close()
    return data.decode("latin-1", "replace")


# -- client secrets -------------------------------------------------------------------


def test_set_client_secrets_validates_shape():
    auth = YouTubeAuth(None, DictStore())
    auth.set_client_secrets(CLIENT_SECRETS)
    assert auth.configured()


def test_set_client_secrets_rejects_garbage():
    auth = YouTubeAuth(None, DictStore())
    with pytest.raises(YouTubeAuthError):
        auth.set_client_secrets({"hello": "world"})
    with pytest.raises(YouTubeAuthError):
        auth.set_client_secrets({"installed": {"client_id": "x"}})  # no secret


def test_configured_loads_stored_blob():
    store = DictStore({"youtube_client_secrets": json.dumps(CLIENT_SECRETS)})
    assert YouTubeAuth(None, store).configured()


@pytest.fixture
def builtin_client(monkeypatch):
    monkeypatch.setattr(auth_module, "BUILTIN_CLIENT_ID", "builtin.apps.googleusercontent.com")


@pytest.fixture
def no_builtin_client(monkeypatch):
    monkeypatch.setattr(auth_module, "BUILTIN_CLIENT_ID", "")


async def test_builtin_client_needs_no_setup(fake_flow, builtin_client):
    auth = YouTubeAuth(None, DictStore())
    assert auth.configured() and auth.uses_builtin_client()
    await auth.begin_flow()
    installed = fake_flow.last_config["config"]["installed"]
    assert installed["client_id"] == "builtin.apps.googleusercontent.com"
    # No secret ships in the app: token requests go to the sign-in relay,
    # which adds it (site/functions/api/google/token.js).
    assert installed["token_uri"] == auth_module.RELAY_TOKEN_URI
    assert installed["client_secret"] == auth_module.RELAY_CLIENT_SECRET
    await auth.close()


async def test_own_client_secrets_win_over_the_builtin_client(fake_flow, builtin_client):
    auth = YouTubeAuth(None, DictStore())
    auth.set_client_secrets(CLIENT_SECRETS)
    assert not auth.uses_builtin_client()
    await auth.begin_flow()
    assert fake_flow.last_config["config"] == CLIENT_SECRETS
    await auth.close()


def test_stored_own_client_wins_after_restart(builtin_client):
    store = DictStore({"youtube_client_secrets": json.dumps(CLIENT_SECRETS)})
    auth = YouTubeAuth(None, store)
    assert auth.configured() and not auth.uses_builtin_client()


def test_nothing_configured_without_any_client(no_builtin_client):
    auth = YouTubeAuth(None, DictStore())
    assert not auth.configured()
    assert not auth.uses_builtin_client()


def test_app_store_has_no_builtin_client(app_store, builtin_client):
    """AVF-29/D2, GSI-4 (no longer): the App Store build signs in only with an own client:
    no built-in client, so Connect YouTube can't reach ChatterSyn's sign-in."""
    assert auth_module.builtin_client_config() is None
    auth = YouTubeAuth(None, DictStore())
    assert not auth.configured()
    assert not auth.uses_builtin_client()
    assert not auth.has_own_client()


def _grant(client_id, expiry="2099-01-01T00:00:00Z"):
    return json.dumps({
        "token": "acc", "refresh_token": "ref", "token_uri": auth_module.RELAY_TOKEN_URI,
        "client_id": client_id, "client_secret": auth_module.RELAY_CLIENT_SECRET,
        "expiry": expiry})


def test_forget_builtin_grant_deletes_only_the_builtin_one(builtin_client):
    """AVF-32/33: a stored grant of the built-in client is deleted on this Mac (no
    request to Google); an own client's grant is kept."""
    store = DictStore()
    store.data[TOKEN_KEY] = _grant("builtin.apps.googleusercontent.com")
    auth = YouTubeAuth(None, store)
    assert auth.forget_builtin_grant() is True
    assert TOKEN_KEY not in store.data
    assert auth.forget_builtin_grant() is False  # nothing left
    store.data[TOKEN_KEY] = _grant("own.apps.googleusercontent.com")
    assert auth.forget_builtin_grant() is False
    assert TOKEN_KEY in store.data
    store.data[TOKEN_KEY] = "not json"
    assert auth.forget_builtin_grant() is False


async def test_app_store_own_client_skips_the_relay(fake_flow, app_store, builtin_client):
    """GSI-2: in the App Store build, an own client signs in with Google's token URI,
    and a later Connect YouTube signs in with that client again."""
    store = DictStore()
    auth = YouTubeAuth(None, store)
    auth.set_client_secrets(CLIENT_SECRETS)
    await auth.begin_flow()
    port = int(FakeFlow.last_config["redirect_uri"].rsplit(":", 1)[1])
    await browser_get(f"http://localhost:{port}/?code=code-123&state=state-abc")
    assert await auth.wait_for_code(timeout=2.0)
    assert "chattersyn.redcyberdragon.net" not in json.dumps(FakeFlow.last_config["config"])
    assert json.loads(store.data[TOKEN_KEY])["token_uri"] == "https://oauth2.googleapis.com/token"
    FakeFlow.last_config = {}
    await auth.begin_flow()  # a later Connect YouTube
    assert FakeFlow.last_config["config"] == CLIENT_SECRETS
    await auth.close()


def test_is_builtin_client_id(monkeypatch, builtin_client):
    """GSI-10: only the built-in client's id is the built-in client, and nothing is
    while a build has no built-in client."""
    assert auth_module.is_builtin_client_id("builtin.apps.googleusercontent.com")
    assert not auth_module.is_builtin_client_id("cid.apps.googleusercontent.com")
    assert not auth_module.is_builtin_client_id(None)
    monkeypatch.setattr(auth_module, "BUILTIN_CLIENT_ID", "")
    assert not auth_module.is_builtin_client_id("")
    assert not auth_module.is_builtin_client_id("builtin.apps.googleusercontent.com")


# -- loopback flow ----------------------------------------------------------------------


async def test_begin_flow_binds_loopback_port(fake_flow):
    auth = YouTubeAuth(None, DictStore())
    auth.set_client_secrets(CLIENT_SECRETS)
    url = await auth.begin_flow()
    assert url.startswith("https://accounts.example/")
    redirect = FakeFlow.last_config["redirect_uri"]
    assert redirect.startswith("http://localhost:")
    port = int(redirect.rsplit(":", 1)[1])
    assert port > 0
    assert FakeFlow.last_config["scopes"] == ["https://www.googleapis.com/auth/youtube.force-ssl"]
    await auth.close()


async def test_full_flow_exchanges_and_persists(fake_flow):
    store = DictStore()
    auth = YouTubeAuth(None, store)
    auth.set_client_secrets(CLIENT_SECRETS)
    await auth.begin_flow()
    port = int(FakeFlow.last_config["redirect_uri"].rsplit(":", 1)[1])

    body = await browser_get(f"http://localhost:{port}/?code=code-123&state=state-abc")
    assert "connected" in body  # OK_PAGE

    ok = await auth.wait_for_code(timeout=2.0)
    assert ok
    assert FakeFlow.fetch_calls == [{"code": "code-123"}]
    assert TOKEN_KEY in store.data
    assert auth.token_info()["valid"]


async def test_wrong_state_rejected(fake_flow):
    store = DictStore()
    auth = YouTubeAuth(None, store)
    auth.set_client_secrets(CLIENT_SECRETS)
    await auth.begin_flow()
    port = int(FakeFlow.last_config["redirect_uri"].rsplit(":", 1)[1])

    body = await browser_get(f"http://localhost:{port}/?code=code-123&state=WRONG")
    assert "failed" in body.lower()

    assert not await auth.wait_for_code(timeout=2.0)
    assert TOKEN_KEY not in store.data
    assert not FakeFlow.fetch_calls


async def test_wait_for_code_times_out(fake_flow):
    auth = YouTubeAuth(None, DictStore())
    auth.set_client_secrets(CLIENT_SECRETS)
    await auth.begin_flow()
    assert not await auth.wait_for_code(timeout=0.1)
    assert auth._server is None  # server closed in finally


async def test_begin_flow_without_secrets_raises(no_builtin_client):
    with pytest.raises(YouTubeAuthError):
        await YouTubeAuth(None, DictStore()).begin_flow()


# -- token lifecycle ---------------------------------------------------------------------


async def test_builtin_sign_in_renews_through_the_relay(monkeypatch, builtin_client):
    """The built-in sign-in, and its renewal after a restart, both go through the
    sign-in relay: google-auth points a grant loaded from storage at Google's token
    endpoint, which refuses the relay's placeholder secret and signs the user out. The
    real OAuth flow runs; only its network calls are faked."""
    from requests_oauthlib import OAuth2Session

    exchanged = []

    def fetch_token(session, token_url, **kwargs):
        exchanged.append(token_url)
        session.token = {"access_token": "acc-1", "refresh_token": "ref-1", "token_type": "Bearer",
                         "expires_in": 3600, "expires_at": time.time() + 3600}
        return session.token

    monkeypatch.setattr(OAuth2Session, "fetch_token", fetch_token)
    store = DictStore()
    auth = YouTubeAuth(None, store)
    url = await auth.begin_flow()
    state = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["state"][0]
    await browser_get(f"http://localhost:{auth._port}/?code=code-123&state={state}")
    assert await auth.wait_for_code(timeout=2.0)
    assert exchanged == [auth_module.RELAY_TOKEN_URI]
    saved = json.loads(store.data[TOKEN_KEY])
    assert saved["token_uri"] == auth_module.RELAY_TOKEN_URI
    await auth.close()

    # After a restart the grant has expired; renewing it goes to the relay too.
    saved["expiry"] = "2020-01-01T00:00:00Z"
    store.data[TOKEN_KEY] = json.dumps(saved)
    renewed = []

    def request(url, method="GET", body=None, headers=None, **kwargs):
        renewed.append(url)
        data = json.dumps({"access_token": "acc-2", "expires_in": 3600}).encode()
        return SimpleNamespace(status=200, headers={}, data=data)

    later = YouTubeAuth(None, store)
    monkeypatch.setattr(later, "_request", lambda: request)
    creds = await later.ensure_valid()
    assert creds is not None and creds.token == "acc-2"
    assert renewed == [auth_module.RELAY_TOKEN_URI]


async def test_ensure_valid_refreshes_expired(monkeypatch):
    store = DictStore({TOKEN_KEY: _token_blob()})
    auth = YouTubeAuth(None, store)
    creds = Credentials.from_authorized_user_info(json.loads(store.data[TOKEN_KEY]))
    refreshed = []

    def fake_refresh(request):
        refreshed.append(request)
        creds.token = "acc-new"

    monkeypatch.setattr(creds, "refresh", fake_refresh)
    monkeypatch.setattr(Credentials, "from_authorized_user_info",
                        staticmethod(lambda info: creds))
    result = await auth.ensure_valid()
    assert result is creds
    assert refreshed  # a refresh attempt was made
    assert json.loads(store.data[TOKEN_KEY])["token"] == "acc-new"


async def test_ensure_valid_clears_on_invalid_grant(monkeypatch):
    store = DictStore({TOKEN_KEY: _token_blob()})
    auth = YouTubeAuth(None, store)
    creds = Credentials.from_authorized_user_info(json.loads(store.data[TOKEN_KEY]))

    def fake_refresh(request):
        raise RefreshError("invalid_grant: Token has been expired or revoked.")

    monkeypatch.setattr(creds, "refresh", fake_refresh)
    monkeypatch.setattr(Credentials, "from_authorized_user_info",
                        staticmethod(lambda info: creds))

    notices = []
    from chattersyn.core.bus import bridge
    connection = bridge.auth_state.connect(
        lambda p, ok, detail: notices.append((p, ok, detail)))
    try:
        result = await auth.ensure_valid()
    finally:
        bridge.auth_state.disconnect(connection)
    assert result is None
    assert TOKEN_KEY not in store.data  # cleared: 7-day testing expiry path
    assert notices and notices[0][0] == "youtube" and not notices[0][1]
    assert "7 days" in notices[0][2]


async def test_ensure_valid_skips_refresh_when_token_is_fresh(monkeypatch):
    store = DictStore({TOKEN_KEY: _token_blob(expiry="2030-01-01T00:00:00Z")})
    auth = YouTubeAuth(None, store)
    creds = Credentials.from_authorized_user_info(json.loads(store.data[TOKEN_KEY]))
    refreshed = []

    def fake_refresh(request):
        refreshed.append(request)

    monkeypatch.setattr(creds, "refresh", fake_refresh)
    monkeypatch.setattr(Credentials, "from_authorized_user_info",
                        staticmethod(lambda info: creds))
    result = await auth.ensure_valid()
    assert result is creds
    assert not refreshed  # no refresh churn on every call


async def test_ensure_valid_keeps_grant_on_retryable_refresh_error(monkeypatch):
    store = DictStore({TOKEN_KEY: _token_blob()})
    auth = YouTubeAuth(None, store)
    creds = Credentials.from_authorized_user_info(json.loads(store.data[TOKEN_KEY]))

    def fake_refresh(request):
        raise RefreshError("Connection error.", retryable=True)

    monkeypatch.setattr(creds, "refresh", fake_refresh)
    monkeypatch.setattr(Credentials, "from_authorized_user_info",
                        staticmethod(lambda info: creds))
    result = await auth.ensure_valid()
    assert result is None
    assert TOKEN_KEY in store.data  # a valid grant survives a transient error


async def test_begin_flow_twice_raises(fake_flow):
    auth = YouTubeAuth(None, DictStore())
    auth.set_client_secrets(CLIENT_SECRETS)
    await auth.begin_flow()
    try:
        with pytest.raises(YouTubeAuthError):
            await auth.begin_flow()
    finally:
        await auth.close()


async def test_wait_for_code_exchange_failure_reports(fake_flow, monkeypatch):
    from chattersyn.core.bus import bridge

    store = DictStore()
    auth = YouTubeAuth(None, store)
    auth.set_client_secrets(CLIENT_SECRETS)
    await auth.begin_flow()
    port = int(FakeFlow.last_config["redirect_uri"].rsplit(":", 1)[1])

    def boom(code=None):
        raise RuntimeError("fetch exploded")

    monkeypatch.setattr(auth._flow, "fetch_token", boom)
    notices = []
    connection = bridge.auth_state.connect(
        lambda p, ok, detail: notices.append((p, ok, detail)))
    try:
        await browser_get(f"http://localhost:{port}/?code=code-123&state=state-abc")
        ok = await auth.wait_for_code(timeout=2.0)
    finally:
        bridge.auth_state.disconnect(connection)
    assert not ok
    assert TOKEN_KEY not in store.data
    assert notices and notices[0][0] == "youtube" and not notices[0][1]


async def test_clear_token():
    store = DictStore({TOKEN_KEY: _token_blob()})
    auth = YouTubeAuth(None, store)
    auth.clear_token()
    assert TOKEN_KEY not in store.data


def test_clear_client_secrets_drops_client_and_its_grant(builtin_client):
    """AVF-67: stopping the own client deletes it and the sign-in made with it, here
    only; the built-in client is used again."""
    store = DictStore()
    auth = YouTubeAuth(None, store)
    auth.set_client_secrets(CLIENT_SECRETS)
    store.data[TOKEN_KEY] = _grant(CLIENT_SECRETS["installed"]["client_id"])
    assert auth.has_own_client()
    assert auth.clear_client_secrets() is True  # the sign-in in use went with it
    assert auth_module.CLIENT_SECRETS_KEY not in store.data
    assert TOKEN_KEY not in store.data
    assert not auth.has_own_client()
    assert auth.configured() and auth.uses_builtin_client()


def test_clear_client_secrets_keeps_another_clients_grant(builtin_client):
    store = DictStore()
    auth = YouTubeAuth(None, store)
    auth.set_client_secrets(CLIENT_SECRETS)
    store.data[TOKEN_KEY] = _grant("builtin.apps.googleusercontent.com")
    assert auth.clear_client_secrets() is False
    assert TOKEN_KEY in store.data


@pytest.mark.parametrize("data, text", [
    ({"foo": 1}, "This file isn't a Google client_secrets.json file."),
    ([1, 2], "This file isn't a Google client_secrets.json file."),
    ({"installed": "x"}, "This file isn't a Google client_secrets.json file."),
    ({"installed": {"client_id": "a"}},
     "This client_secrets.json file has no client ID or client secret."),
])
def test_bad_client_file_messages_AVF_70(data, text):
    """AVF-70: a picked file that isn't a client_secrets.json says why; nothing saved."""
    store = DictStore()
    auth = YouTubeAuth(None, store)
    with pytest.raises(YouTubeAuthError) as caught:
        auth.set_client_secrets(data)
    assert str(caught.value) == text
    assert auth_module.CLIENT_SECRETS_KEY not in store.data


async def test_reloaded_own_client_grant_renews_at_google(monkeypatch):
    """An own client's stored grant, reloaded after a restart and expired, renews at
    Google's token endpoint, never the sign-in relay."""
    store = DictStore({TOKEN_KEY: _token_blob(expiry="2020-01-01T00:00:00Z")})
    renewed = []

    def request(url, method="GET", body=None, headers=None, **kwargs):
        renewed.append(url)
        data = json.dumps({"access_token": "acc-2", "expires_in": 3600}).encode()
        return SimpleNamespace(status=200, headers={}, data=data)

    auth = YouTubeAuth(None, store)
    monkeypatch.setattr(auth, "_request", lambda: request)
    creds = await auth.ensure_valid()
    assert creds is not None and creds.token == "acc-2"
    assert renewed == ["https://oauth2.googleapis.com/token"]
