# twitch-eventsub-feed — plan

## Goal

Follows, channel-point redemptions, automatic rewards, Power-ups and hype trains from
Twitch EventSub, shown as chat rows (with per-type switches) and in the dashboard's
Activity feed, with a Grant link for missing permissions and a self-clearing failure
line.

## Architecture

A new `services/twitch/eventsub.py` holds the Qt-free event mapping (EventSub
notification → a system `Message`) and an asyncio `EventSubClient` (one websocket,
subscriptions through two new `Helix` calls, dedup, server moves, retries), tested
against an in-process fake server like `tests/fakeirc.py`. A thin
`ui/eventsub_controller.py` (MainWindow delegates, like `pin_controller.py`) works out
the watched channels and kinds from tabs, roles and scopes, feeds the client, emits its
rows on `bridge.message`, keeps the per-channel failure state and owns the chat-row
switches. Rows reach tabs and the feed through the existing `_on_bridge_message` path;
the feed and the Activity feed section gain an EventSub branch, a Grant link and a
status line.

**Spec:** openspec/changes/twitch-eventsub-feed/specs/twitch-eventsub/spec.md,
openspec/changes/twitch-eventsub-feed/specs/twitch-dashboard/spec.md,
openspec/changes/twitch-eventsub-feed/specs/accounts/spec.md,
openspec/changes/twitch-eventsub-feed/specs/browser-source/spec.md

## Global Constraints

- Scopes: `REDEMPTIONS_SCOPE = "channel:read:redemptions"`, `HYPE_TRAIN_SCOPE =
  "channel:read:hype_train"`, both appended to `_CHANNEL_SCOPES` in
  `services/twitch/auth.py` (level "channel" only). Chooser line verbatim: "Also run
  your own channel: raids, ads, title, category, stream markers, moderators, VIPs,
  channel-point redemptions and hype trains."
- EventSub: `EVENTSUB_URL = "wss://eventsub.wss.twitch.tv/ws"`; user token only;
  subscribe within 10 s of `session_welcome`; on `session_reconnect` open the given
  `reconnect_url`, keep the old socket until the new welcome, never re-subscribe
  (subscriptions carry over).
- Kinds and their subscription types (type, version, condition):
  - `follow`: `channel.follow` v2, `{broadcaster_user_id, moderator_user_id: own id}`
  - `redemption`: `channel.channel_points_custom_reward_redemption.add` v1 and
    `channel.channel_points_automatic_reward_redemption.add` v1 (D4: v1 keeps
    Power-ups), `{broadcaster_user_id}`
  - `hype_train`: `channel.hype_train.begin` v2 and `channel.hype_train.end` v2,
    `{broadcaster_user_id}`
- Kind → scope: follow `moderator:read:followers` (`auth.FOLLOWERS_SCOPE`), redemption
  `REDEMPTIONS_SCOPE`, hype_train `HYPE_TRAIN_SCOPE`. Kinds per role: moderator →
  {follow}; broadcaster → {follow, redemption, hype_train}; anyone else → none.
- Roles as in the dashboard: broadcaster = `win._twitch.tokens.login == channel`;
  moderator = `win._moderation.has_twitch_rights(channel)`.
- Event texts verbatim from the twitch-eventsub spec Terms ("followed", "redeemed
  <title> (N points)", "1 point", the eight automatic-reward texts, "Hype train
  started" / "Golden Kappa Train started" / "Treasure Train started", "Hype train
  ended at level N"). Feed text adds `: "<typed text>"` when there is typed text; the
  chat row never does.
- Rows: `Message` with `MessageFlags.SYSTEM`, `channel_id` = broadcaster login,
  `author` = the user (None for hype trains), `extra["eventsub"]` = kind,
  `extra["feed_text"]`; never `extra["usernotice"]` (keeps the overlay and the IRC
  feed branch away).
- Switches: settings keys `eventsub.show_follows`, `eventsub.show_redemptions`,
  `eventsub.show_hype_trains`, default True (`config/settings.py` DEFAULTS), labels
  "Show follows in chat", "Show channel-point redemptions in chat", "Show hype trains
  in chat" on Settings → General. The redemptions switch covers kind `redemption`
  (custom, automatic, Power-ups).
- Failure line: "<What> unavailable: <reason>." What from kinds in the order follow,
  redemption, hype_train → "Follows", "redemptions", "hype trains" joined with ", "
  and " and ", first letter capital. Reasons verbatim: "no connection to Twitch",
  "channel not found", Twitch's message, "the channel no longer exists"
  (user_removed), "access was withdrawn" (authorization_revoked), "Twitch no longer
  offers this event" (version_removed).
- Retry delay: 5 s, doubling per failed try, capped at 300 s.
- Dedup by `metadata.message_id`, remembering the last 1,000 ids across reconnects.
- Grant: `auth.grant_scopes(REDEMPTIONS_SCOPE, current)` when the broadcaster lacks
  the redemption or hype train scope, else `auth.grant_scopes(FOLLOWERS_SCOPE,
  current)`; reuse `win._run_twitch_auth(..., from_dashboard=True)`.
- Tests: GUI windows fit 800×800 (CI's offscreen screen). Verify with
  `QT_QPA_PLATFORM=offscreen uv run pytest -q`. No new dependency; tokens never logged.

## Review Focus

1. A slow first Helix call must not let Twitch close the socket (10-s rule) → the
   client starts creating subscriptions as soon as the welcome arrives and creates
   own-channel ones first (2.1 pins: creation starts before any other awaited work).
2. Twitch stops sending keepalives on a dead socket → no frame for
   `keepalive_timeout_seconds` + 10 s closes it and the retry path runs (2.2 pins).
3. A grant that adds scopes on a live session → the newly allowed kinds are
   subscribed on the existing session, without a reconnect (3.3 pins via TES-25).
4. App quit or Disconnect while connecting or retrying → `stop()` returns within 1 s
   and no task survives (3.1 pins).
5. A tab of a channel whose id lookup failed is closed and reopened → the lookup is
   tried again, not cached as "not found" (3.1 pins).

## 1. Twitch building blocks

- [x] 1.1 Permissions and Helix EventSub calls — verify: QT_QPA_PLATFORM=offscreen uv run pytest tests/test_twitch_auth.py tests/test_twitch_permissions.py tests/test_helix.py -q passes

Covers: TES-33, TES-34, TES-35 · Test: scenario-first

Files: modify src/chattersyn/services/twitch/auth.py,
src/chattersyn/ui/twitch_permissions.py, src/chattersyn/services/twitch/helix.py;
tests in the existing test files for those modules

Interfaces:
- Produces: `auth.REDEMPTIONS_SCOPE`, `auth.HYPE_TRAIN_SCOPE`;
  `Helix.create_eventsub_subscription(type: str, version: str, condition: dict,
  session_id: str) -> dict` (POST /eventsub/subscriptions, transport
  `{"method": "websocket", "session_id": ...}`, returns the created row, raises
  `HelixError` with Twitch's message); `Helix.delete_eventsub_subscription(sub_id: str)
  -> None` (DELETE /eventsub/subscriptions?id=)

1. Tests: LEVELS["channel"] ends with the two new scopes and "moderate" lacks them
   (TES-33); the chooser's third line equals the constraint text (TES-34); a 15-scope
   earlier my-channel login passes `access()` for every control as before (TES-35);
   `grant_scopes(REDEMPTIONS_SCOPE, old15)` returns the 17 channel scopes; Helix
   create/delete send the right method, path, params and body and raise on 409/429
   with Twitch's message. Expected: FAIL.
2. Add the constants and chooser text; add the two Helix methods using `_send`.
3. Run the verify command. Expected: PASS.
4. Commit `feat(twitch): EventSub permissions and Helix subscription calls`.

- [x] 1.2 Event mapping — verify: QT_QPA_PLATFORM=offscreen uv run pytest tests/test_eventsub.py -q passes

Covers: TES-10, TES-11, TES-12, TES-13, TES-15 · Test: scenario-first

Files: create src/chattersyn/services/twitch/eventsub.py; test tests/test_eventsub.py

Interfaces:
- Produces: `KINDS: dict[str, list[tuple[str, str]]]` (kind → (type, version)),
  `KIND_SCOPE: dict[str, str]`, `kind_of(sub_type: str) -> str | None`,
  `event_message(sub_type: str, event: dict, message_id: str, ts: datetime) -> Message
  | None` (None for an unknown type)

1. Tests with Twitch's sample payload shapes: follow → author alice, row "alice
   followed"; custom 500 → "redeemed Hydrate (500 points)", cost 1 → "(1 point)"; each
   of the eight automatic `reward.type` values → its text (emote name from
   `unlocked_emote.name`); Power-up cost 0 → "(Power-up)"; hype begin types regular /
   golden_kappa / treasure → the three start texts, author None; end level 4 → "Hype
   train ended at level 4"; a redemption with `user_input` "what's your setup?" → the
   row text lacks it and `extra["feed_text"]` ends with `: "what's your setup?"`;
   `extra` has `eventsub` and no `usernotice`. Expected: FAIL.
2. Implement the constants and `event_message`, building the row like the IRC
   mapper's sub rows (SYSTEM flag, author set, name drawn by the delegate).
3. Run the verify command. Expected: PASS.
4. Commit `feat(twitch): map EventSub notifications to chat rows`.

- [x] 1.3 Feed and failure logic — verify: QT_QPA_PLATFORM=offscreen uv run pytest tests/test_dashboard.py tests/test_eventsub.py -q passes

Covers: TES-20, TES-21, TES-22, TES-23, TES-40, TES-41 · Test: scenario-first

Files: modify src/chattersyn/services/twitch/dashboard.py,
src/chattersyn/services/twitch/eventsub.py; tests in tests/test_dashboard.py and
tests/test_eventsub.py

Interfaces:
- Consumes: `event_message` (1.2)
- Produces: `ActivityFeed.add` accepts EventSub rows; `kinds_for(broadcaster: bool,
  moderator: bool) -> frozenset[str]`; `feed_grant_scope(broadcaster: bool, moderator:
  bool, scopes: list[str]) -> str` ("" when nothing is missing); `failure_text(kinds:
  set[str], reason: str) -> str`; `revocation_reason(status: str) -> str`;
  `retry_delay(attempt: int) -> float` (attempt 1 → 5.0) — the first three in
  dashboard.py, the last three in eventsub.py

1. Tests: follow row → entry (alice, "followed"); redemption with text → entry text
   with the quoted text (TES-21); hype entry → login "" and name "" (TES-22); a sub then
   250 follows → 200 newest follows, no sub (TES-23); `failure_text({"follow",
   "redemption", "hype_train"}, "no connection to Twitch")` → the TES-29 sentence;
   `revocation_reason("user_removed")` → "the channel no longer exists" (TES-40);
   `retry_delay` for 1..8 → 5, 10, 20, 40, 80, 160, 300, 300 (TES-41);
   `feed_grant_scope` for broadcaster-with-15, moderator-at-chat, moderator-at-moderate
   (TES-24, TES-26, TES-27 inputs). Expected: FAIL.
2. Implement; the feed section must render an entry without a name without a leading
   double space (`ActivityFeedSection.set_entries`, ui/dashboard/activity_feed.py).
3. Run the verify command. Expected: PASS.
4. Commit `feat(twitch): EventSub feed entries, grant scope, failure texts`.

## 2. EventSub client

- [x] 2.1 Connection, subscriptions and dedup — verify: QT_QPA_PLATFORM=offscreen uv run pytest tests/test_eventsub_client.py -q passes

Covers: TES-7, TES-38 · Test: scenario-first

Files: modify src/chattersyn/services/twitch/eventsub.py; create
tests/fakeeventsub.py (in-process `websockets` server sending welcome, keepalive,
notification, reconnect and revocation frames), tests/test_eventsub_client.py

Interfaces:
- Consumes: `Helix.create/delete_eventsub_subscription` (1.1), `event_message` (1.2)
- Produces: `EventSubClient(helix: Helix, user_id: str, on_message: Callable[[Message],
  None], on_status: Callable[[str, Failure | None], None], ws_url: str = EVENTSUB_URL)`
  with `start()`, `async stop()`, `set_wanted(wanted: dict[str, frozenset[str]])`
  (channel login → kinds); `Failure(kinds: frozenset[str], reason: str)` dataclass;
  `on_status(channel, None)` means "events arrive again"

1. Tests against the fake server with a fake Helix: after welcome, every wanted
   (channel, kind) gets its subscription types created with that session id, the own
   channel's first, the first create starting before any other awaited work; a
   notification calls `on_message` once; the same `message_id` twice → once (TES-7);
   two follows with different ids by alice → twice (TES-38); `set_wanted` removing a
   channel deletes its subscriptions; adding one creates them on the live session;
   broadcaster ids come from `helix.user_by_login`, and an unknown login reports
   `Failure(kinds, "channel not found")` without being cached. Expected: FAIL.
2. Implement the client loop (welcome, keepalive, notification), subscription
   bookkeeping and the 1,000-id dedup window.
3. Run the verify command. Expected: PASS.
4. Commit `feat(twitch): EventSub websocket client with subscriptions and dedup`.

- [x] 2.2 Server moves, failures and retries — verify: QT_QPA_PLATFORM=offscreen uv run pytest tests/test_eventsub_client.py -q passes

Covers: TES-8, TES-30, TES-32, TES-39, TES-40 · Test: scenario-first

Files: modify src/chattersyn/services/twitch/eventsub.py; tests in
tests/test_eventsub_client.py and tests/fakeeventsub.py

Interfaces:
- Consumes: `retry_delay`, `revocation_reason`, `Failure` (1.3, 2.1)

1. Tests: `session_reconnect` → a second socket to the reconnect URL, a follow on the
   old socket before the new welcome and one on the new socket each delivered once, no
   create call after the move (TES-8); server drop → `on_status(ch, Failure(all
   wanted kinds, "no connection to Twitch"))` for every channel, retries at
   `retry_delay` spacing (injected sleep), then `on_status(ch, None)` after the next
   welcome and creates (TES-30); a create refused with 409/429 → Failure with Twitch's
   message for that channel and kind only, other channels unaffected (TES-32,
   TES-39); a revocation frame with user_removed → Failure "the channel no longer
   exists" (TES-40); no frame for keepalive + 10 s → the socket closes and the retry
   path runs (Review Focus 2). Expected: FAIL.
2. Implement reconnect handling, failure reporting, retry scheduling and the keepalive
   watchdog.
3. Run the verify command. Expected: PASS.
4. Commit `feat(twitch): EventSub server moves, failures and retries`.

## 3. Wiring

- [x] 3.1 Watched channels and lifecycle — verify: QT_QPA_PLATFORM=offscreen uv run pytest tests/test_main_window_eventsub.py -q passes

Covers: TES-1, TES-2, TES-4, TES-5, TES-6, TES-37 · Test: scenario-first

Files: create src/chattersyn/ui/eventsub_controller.py; modify
src/chattersyn/ui/main_window.py; test tests/test_main_window_eventsub.py

Interfaces:
- Consumes: `EventSubClient`, `kinds_for`, `KIND_SCOPE` (1.2, 1.3, 2.1)
- Produces: `eventsub_controller.wanted(win) -> dict[str, frozenset[str]]`,
  `start(win)`, `async stop(win)`, `sync(win)`, `on_status(win, channel, failure)`;
  MainWindow calls `sync` after tab add/close, USERSTATE and account changes, `start`
  after `_start_services` when signed in, `stop` on Disconnect/sign-out and in
  `closeEvent`

1. Tests with a fake client recording `set_wanted`: moderator in bob → {bob:
   {follow}} (TES-1); viewer in carol → no carol (TES-2); last bob tab closed → bob
   gone, reopened → back with no replayed follow (TES-4); USERSTATE mod badge for bob →
   follow added without restart (TES-5); mod status lost → removed (TES-37);
   Disconnect → client stopped, no rows afterwards (TES-6); a kind whose scope is
   missing is not wanted; `stop` completes within 1 s while the client is retrying
   (Review Focus 4); a failed id lookup is retried after the tab is reopened (Review
   Focus 5). Expected: FAIL.
2. Implement the controller and the MainWindow hooks; client rows go out via
   `bridge.message.emit`.
3. Run the verify command. Expected: PASS.
4. Commit `feat(ui): EventSub watched channels follow tabs, roles and sign-in`.

- [x] 3.2 Chat rows, switches and the overlay — verify: QT_QPA_PLATFORM=offscreen uv run pytest tests/test_main_window_eventsub.py tests/test_settings_dialog.py tests/test_main_window_overlay.py -q passes

Covers: TES-3, TES-9, TES-14, TES-16, TES-17, TES-18, TES-19, TES-36 · Test: scenario-first

Files: modify src/chattersyn/ui/main_window.py (`_on_bridge_message`),
src/chattersyn/ui/eventsub_controller.py, src/chattersyn/config/settings.py,
src/chattersyn/ui/settings_dialog.py; tests in tests/test_main_window_eventsub.py,
tests/test_settings_dialog.py, tests/test_main_window_overlay.py

Interfaces:
- Produces: `eventsub_controller.shows_in_chat(settings, msg) -> bool`

1. Tests: a follow row reaches both tabs of the channel (TES-9) and the feed with the
   panel hidden (TES-3); clicking the name in the row opens the user card (TES-14,
   drawn through `MessageDelegate`); the three switches exist, labelled, on by default
   (TES-16); follows off → no chat row, feed entry (TES-17); redemptions off hides a
   Power-up row (TES-18); a switch survives a new MainWindow on the same settings
   (TES-19); a switch change applies to the next row without restart; follow and
   redemption rows never reach the overlay page while the redemption's IRC message
   does (TES-36). Expected: FAIL.
2. Add the defaults and checkboxes; in `_on_bridge_message` add the row to tabs only
   when `shows_in_chat`, call `note_message` either way, and skip the "(N times)"
   counter for hidden rows.
3. Run the verify command. Expected: PASS.
4. Commit `feat(ui): EventSub chat rows with per-type switches`.

- [x] 3.3 Activity feed Grant link and failure line — verify: QT_QPA_PLATFORM=offscreen uv run pytest tests/test_main_window_eventsub.py tests/test_dashboard_panel.py -q passes

Covers: TES-24, TES-25, TES-26, TES-27, TES-28, TES-29, TES-30, TES-31, TES-32, TES-39, TES-42 · Test: scenario-first

Files: modify src/chattersyn/ui/dashboard/activity_feed.py,
src/chattersyn/ui/dashboard_controller.py, src/chattersyn/ui/eventsub_controller.py;
tests in tests/test_dashboard_panel.py and tests/test_main_window_eventsub.py

Interfaces:
- Consumes: `feed_grant_scope`, `failure_text` (1.3), `on_status` (3.1)
- Produces: `ActivityFeedSection.grant_clicked = Signal(str)`, `set_grant(scope:
  str)`, `status: StatusLine`; per-channel failure state with a dismissed flag in the
  eventsub controller, painted for the shown channel

1. Tests: earlier 15-scope broadcaster → Grant link, no failure line, follows wanted
   (TES-24); granting → redemption and hype kinds subscribed on the live session, link
   gone, no chat row (TES-25, Review Focus 3); moderator at moderate → no link (TES-26);
   moderator at chat → request has the moderate scopes (TES-27); broadcaster at chat →
   the channel scopes (TES-28); `Failure(all, "no connection to Twitch")` → the TES-29
   line; `on_status(ch, None)` → line cleared (TES-30); ✕ while down → hidden, later
   recovery still clears state (TES-31); dismissed, recovered, failed again → line
   back (TES-42); refused follow for bob → "Follows unavailable: <message>." on bob
   only (TES-32, TES-39); a failure on another channel never shows on the shown one.
   Expected: FAIL.
2. Add the grant button and status line to the section (same look as Stream info's);
   paint grant and failure state in `on_current_tab`, on status changes and after
   sign-in.
3. Run the verify command. Expected: PASS.
4. Commit `feat(ui): Activity feed Grant link and EventSub failure line`.
