"""YouTube OAuth: desktop installed-app flow on a loopback port.

Uses google-auth-oauthlib's InstalledAppFlow but never its blocking
run_local_server — we bind our own asyncio loopback server on an ephemeral
port, set flow.redirect_uri to match, open the browser ourselves, then
exchange the code with flow.fetch_token (in a worker thread).

Scope youtube.force-ssl authorizes BOTH liveChatMessages.insert and
liveChatMessages.list (verified against the discovery document), so a single
scope covers read + send. REST live chat endpoints do NOT accept API keys.

Google Cloud projects in "Testing" publishing status issue refresh tokens
that expire after 7 days -> RefreshError (invalid_grant) means the user must
re-consent; we clear the stored token and surface an auth_state event.

The client is ChatterSyn's own built-in one unless the user loaded their own
client_secrets.json (Settings → Accounts → Use Own Google Client…), which wins.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import urllib.parse

import httpx
from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials

from ...config.settings import Settings
from ...core.bus import bridge
from ...edition import is_app_store

log = logging.getLogger(__name__)

SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"
CLIENT_SECRETS_KEY = "youtube_client_secrets"  # dict(installed: {...}) JSON
TOKEN_KEY = "youtube_token"  # Credentials.to_json() blob

# ChatterSyn's own Google OAuth client ("Desktop app" type, Google Cloud project
# "ChatterSyn"), the counterpart of DEFAULT_TWITCH_CLIENT_ID. The client ID is
# public: it's in every sign-in URL. The client secret is NOT in this repository
# (GitHub push protection blocks it and Google says to keep it out of public
# source): token requests go to ChatterSyn's sign-in relay, which adds the
# secret. The relay is site/functions/api/google/token.js on Cloudflare Pages;
# the secret is the chattersyn-site project's GOOGLE_CLIENT_SECRET.
BUILTIN_CLIENT_ID = "449926753228-i28f73kahf4hv37vg3th7oep7fsn7l02.apps.googleusercontent.com"
RELAY_TOKEN_URI = "https://chattersyn.redcyberdragon.net/api/google/token"
# The relay replaces this; google-auth won't refresh without some secret.
RELAY_CLIENT_SECRET = "added-by-relay"
# Google's revoke ends ChatterSyn's access to the account on every computer.
REVOKE_URL = "https://oauth2.googleapis.com/revoke"


def builtin_client_config() -> dict | None:
    """The built-in client in client_secrets.json shape, or None if unset. None in
    the App Store build: it signs in only with an own client until Google verifies
    ChatterSyn's sign-in (it reads public YouTube with its built-in key)."""
    if not BUILTIN_CLIENT_ID or is_app_store():
        return None
    return {"installed": {
        "client_id": BUILTIN_CLIENT_ID,
        "client_secret": RELAY_CLIENT_SECRET,
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": RELAY_TOKEN_URI,
        "redirect_uris": ["http://localhost"],
    }}


def is_builtin_client_id(client_id: str | None) -> bool:
    """True for the built-in client's id; never while a build has no built-in client."""
    return bool(BUILTIN_CLIENT_ID) and client_id == BUILTIN_CLIENT_ID

# Shown in the browser after a successful exchange.
OK_PAGE = (
    "<html><body style='font-family:sans-serif;background:#1e1e1e;color:#eee;"
    "padding:40px;text-align:center'><h2>ChatterSyn is connected to YouTube</h2>"
    "<p>You can close this tab and return to the app.</p></body></html>"
)


# A picked file that isn't a usable client_secrets.json (shown as-is in a box).
NOT_A_CLIENT_FILE = "This file isn't a Google client_secrets.json file."
NO_CLIENT_ID = "This client_secrets.json file has no client ID or client secret."


class YouTubeAuthError(Exception):
    """Fatal setup problem (missing/refused client secrets)."""


class YouTubeAuth:
    def __init__(self, settings: Settings, secrets, *, client=None) -> None:
        self._settings = settings
        self._secrets = secrets
        self._client = client
        self._client_secrets: dict | None = None
        self._creds: Credentials | None = None
        self._server: asyncio.AbstractServer | None = None
        self._port = 0
        self._code_future: asyncio.Future[str | None] | None = None
        self._state = ""
        self._flow = None  # InstalledAppFlow, built lazily

    # -- setup ----------------------------------------------------------------------

    def configured(self) -> bool:
        """A client is available: the user's own, or the built-in one."""
        return self._load_client_secrets()

    def uses_builtin_client(self) -> bool:
        # Compares the already-loaded client: no second keyring read (on an
        # ad-hoc-signed macOS build each read can mean a Keychain prompt).
        builtin = builtin_client_config()
        return builtin is not None and self._load_client_secrets() and self._client_secrets == builtin

    def has_own_client(self) -> bool:
        """True when the user's own Google client (client_secrets.json) is saved."""
        return self._load_client_secrets() and not self.uses_builtin_client()

    def set_client_secrets(self, client_secrets: dict) -> None:
        """Persist a client_secrets.json dict (from the GCloud console download)."""
        installed = None
        if isinstance(client_secrets, dict):
            installed = client_secrets.get("installed") or client_secrets.get("web")
        if not isinstance(installed, dict):
            raise YouTubeAuthError(NOT_A_CLIENT_FILE)
        if not installed.get("client_id") or not installed.get("client_secret"):
            raise YouTubeAuthError(NO_CLIENT_ID)
        self._secrets.set(CLIENT_SECRETS_KEY, json.dumps(client_secrets))
        self._client_secrets = client_secrets
        self._flow = None  # rebuild with new config
        log.info("YouTube client secrets stored")

    def _load_client_secrets(self) -> bool:
        if self._client_secrets is None:
            self._client_secrets = self._own_client_secrets() or builtin_client_config()
        return self._client_secrets is not None

    def _own_client_secrets(self) -> dict | None:
        """The user's stored client_secrets.json, if any (and valid)."""
        blob = self._secrets.get(CLIENT_SECRETS_KEY)
        if not blob:
            return None
        try:
            data = json.loads(blob)
            if "installed" not in data and "web" not in data:
                raise ValueError("missing installed/web section")
        except (json.JSONDecodeError, ValueError) as exc:
            log.warning("stored client_secrets invalid: %s", exc)
            return None
        return data

    # -- token lifecycle --------------------------------------------------------------

    def token_info(self) -> dict | None:
        """For the Accounts settings page (M5): scopes + expiry, no refresh."""
        if self._creds is None:
            return None
        return {
            "valid": self._creds.valid,
            "expiry": self._creds.expiry.isoformat() if self._creds.expiry else None,
            "scopes": list(self._creds.scopes or []),
        }

    def _load_token(self) -> bool:
        if self._creds is not None:
            return True
        blob = self._secrets.get(TOKEN_KEY)
        if not blob:
            return False
        try:
            info = json.loads(blob)
            creds = Credentials.from_authorized_user_info(info)
        except (json.JSONDecodeError, ValueError, KeyError) as exc:
            log.warning("stored token invalid: %s", exc)
            return False
        if info.get("client_secret") == RELAY_CLIENT_SECRET:
            # google-auth points every loaded grant at Google's token endpoint, but
            # only the sign-in relay can renew the built-in client's grant: it adds
            # the real client secret. with_token_uri's copy drops the expiry.
            relayed = creds.with_token_uri(RELAY_TOKEN_URI)
            relayed.expiry = creds.expiry
            creds = relayed
        self._creds = creds
        return True

    def _save_token(self) -> None:
        assert self._creds is not None
        self._secrets.set(TOKEN_KEY, self._creds.to_json())

    def clear_token(self) -> None:
        self._creds = None
        self._secrets.delete(TOKEN_KEY)

    def clear_client_secrets(self) -> bool:
        """Stop using the own client: delete it and the sign-in made with it, on this
        computer only (nothing goes to Google). The built-in client, if this build has
        one, is used from now on. True when the stored sign-in was the own client's
        and went with it; a built-in sign-in stays."""
        own = self._own_client_secrets() or {}
        own_id = (own.get("installed") or own.get("web") or {}).get("client_id")
        blob = self._secrets.get(TOKEN_KEY)
        dropped = False
        if blob and own_id:
            try:
                grant_client = json.loads(blob).get("client_id")
            except (json.JSONDecodeError, AttributeError):
                grant_client = None
            if grant_client == own_id:
                self.clear_token()
                dropped = True
        self._secrets.delete(CLIENT_SECRETS_KEY)
        self._client_secrets = None
        self._flow = None
        log.info("YouTube own client removed")
        return dropped

    def forget_builtin_grant(self) -> bool:
        """Delete a stored grant of the built-in client on this computer, without
        asking Google to revoke it (the App Store build at start). True when one was
        deleted; an own client's grant, or none, stays as it is."""
        blob = self._secrets.get(TOKEN_KEY)
        if not blob:
            return False
        try:
            client_id = json.loads(blob).get("client_id")
        except (json.JSONDecodeError, AttributeError):
            return False
        if not is_builtin_client_id(client_id):
            return False
        self.clear_token()
        log.info("YouTube: forgot the built-in client's sign-in (App Store build)")
        return True

    def revocable_token(self) -> str | None:
        """The stored grant's refresh token (else its access token), for revoke."""
        if not self._load_token() or self._creds is None:
            return None
        return self._creds.refresh_token or self._creds.token or None

    async def revoke(self, token: str) -> bool:
        """Ask Google to revoke `token` (Disconnect). True when Google accepted;
        failures are logged and reported as False, never raised."""
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.post(REVOKE_URL, data={"token": token})
        except Exception as exc:
            log.warning("Google revoke failed: %r", exc)
            return False
        if response.status_code != 200:
            log.warning("Google revoke answered %s", response.status_code)
            return False
        return True

    async def ensure_valid(self) -> Credentials | None:
        """Load -> refresh if expired -> re-validate. None + auth_state on failure."""
        if not self._load_token():
            return None
        if self._creds.valid:
            return self._creds  # fresh token — never refresh a working grant
        try:
            await asyncio.to_thread(self._creds.refresh, self._request())
        except RefreshError as exc:
            if getattr(exc, "retryable", False):
                # Transient (network/5xx): keep the stored grant for next time —
                # clearing here would destroy a valid refresh token.
                log.warning("YouTube token refresh transiently failed: %s", exc)
                return None
            detail = "youtube re-authorization required — token expired"
            if "invalid_grant" in str(exc):
                detail += " (testing-mode refresh tokens expire after 7 days)"
            log.warning("YouTube token refresh failed: %s", exc)
            self.clear_token()
            bridge.auth_state.emit("youtube", False, detail)
            return None
        except Exception as exc:  # network hiccup: keep token, report
            log.warning("YouTube token refresh error: %s", exc)
            return None
        self._save_token()
        return self._creds

    async def access_token(self) -> str | None:
        """Fresh access token for API calls, refreshing when needed."""
        creds = await self.ensure_valid()
        return creds.token if creds else None

    def _request(self):
        # google-auth needs a Request for refresh; httpx-based wrapper.
        from google.auth.transport.requests import Request

        return Request()

    # -- interactive flow --------------------------------------------------------------

    async def begin_flow(self) -> str:
        """Bind the loopback server, return the authorize URL to open in a browser."""
        from google_auth_oauthlib.flow import InstalledAppFlow

        if self._server is not None:
            raise YouTubeAuthError("authorization flow already in progress")
        if not self._load_client_secrets():
            raise YouTubeAuthError("no client secrets — load client_secrets.json first")
        self._server = await asyncio.start_server(self._handle_request, "127.0.0.1", 0)
        self._port = self._server.sockets[0].getsockname()[1]
        # Registered desktop redirect URIs are portless ("http://localhost");
        # RFC 8252 §8.4 matches any port, so the bound port is fine.
        self._flow = InstalledAppFlow.from_client_config(
            self._client_secrets,
            scopes=[SCOPE],
            redirect_uri=f"http://localhost:{self._port}",
        )
        self._code_future = asyncio.get_running_loop().create_future()
        auth_url, state = self._flow.authorization_url(prompt="consent", access_type="offline")
        self._state = state
        return auth_url

    async def wait_for_code(self, timeout: float = 300.0) -> bool:
        """Wait for the browser callback, exchange, persist. False = timeout."""
        if self._code_future is None:
            raise YouTubeAuthError("begin_flow() first")
        try:
            code = await asyncio.wait_for(self._code_future, timeout)
        except TimeoutError:
            return False
        finally:
            self._stop_server()
        if code is None:
            return False
        try:
            await asyncio.to_thread(self._exchange, code)
        except Exception as exc:
            log.warning("YouTube token exchange failed: %s", exc)
            bridge.auth_state.emit("youtube", False, f"authorization failed: {exc}")
            return False
        return self._creds is not None

    def _exchange(self, code: str) -> None:
        try:
            self._flow.fetch_token(code=code)
        except Exception as exc:
            log.warning("YouTube token exchange failed: %s", exc)
            raise
        self._creds = self._flow.credentials
        self._save_token()
        log.info("YouTube account connected")

    def _stop_server(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server = None
        self._code_future = None

    async def _handle_request(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            request_line = await reader.readline()
            parts = request_line.decode("latin-1", "replace").split()
            if len(parts) < 2 or parts[0] != "GET":
                raise ValueError("unexpected request line")
            parsed = urllib.parse.urlparse(parts[1])
            query = urllib.parse.parse_qs(parsed.query)
            code = (query.get("code") or [None])[0]
            state = (query.get("state") or [""])[0]
            ok = code is not None and state == self._state
            body = OK_PAGE if ok else "Authorization failed. You can close this tab."
            if self._code_future is not None and not self._code_future.done():
                self._code_future.set_result(code if ok else None)
            response = (
                "HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n"
                f"Content-Length: {len(body.encode())}\r\nConnection: close\r\n\r\n{body}"
            )
            writer.write(response.encode())
            await writer.drain()
        except Exception:
            pass  # best-effort page; the future timeout is the real failure path
        finally:
            with contextlib.suppress(Exception):
                writer.close()

    async def close(self) -> None:
        self._stop_server()
        if self._client is not None:
            await self._client.aclose()
