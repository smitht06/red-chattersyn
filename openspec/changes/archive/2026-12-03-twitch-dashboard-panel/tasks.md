# twitch-dashboard-panel — plan

## Goal

A native Twitch dashboard panel (stream info and editing, quick actions, an activity
feed from chat) docked on the right of the main window, following the current tab's
channel, hideable with one key and detachable into its own window.

## Architecture

Qt-free logic lives in a new `services/twitch/dashboard.py` (feed entries, gift-bomb
grouping, per-channel feed store, who-may-use-what, formats, the /setgame category
rule); `Helix` gains two reads and the IRC mapper keeps a few more tags. The widgets
live in a new `ui/dashboard/` package (frame, three sections, the dock/detached-window
host). A thin `ui/dashboard_controller.py` (MainWindow delegates, like
`pin_controller.py`) connects them to tab switches, the 60-s stream poll, chat
messages, Helix calls and sign-in. Panel layout and preferences live in QSettings
under `dashboard/`; the hotkey lives in settings.json like the others.

**Spec:** openspec/changes/twitch-dashboard-panel/specs/twitch-dashboard/spec.md,
openspec/changes/twitch-dashboard-panel/specs/accounts/spec.md

## Global Constraints

- Hotkey name `toggle_dashboard`, default "Ctrl+D", label "Twitch Dashboard" (in
  `config/settings.py` defaults AND `ui/settings_dialog.py` HOTKEY_DEFAULTS/LABELS).
- Header button accessible name "Twitch Dashboard"; YouTube-only tooltip "This tab has
  no Twitch channel"; View menu item "Twitch Dashboard" (checkable).
- Texts verbatim: "This tab has no Twitch channel."; "Connect your Twitch account to use
  the dashboard."; link "Connect Twitch"; link "Grant permission"; "Only while live";
  "Only the broadcaster can <verb>" / "Only the broadcaster and moderators can <verb>";
  confirmations "Run a <n> s ad now?" and "Raid <channel>?" with buttons Run/Raid and
  Cancel; window title "Twitch Dashboard — <channel>" / "Twitch Dashboard".
- Status texts are the slash-command texts (spec Terms); failures read
  "<Action> failed: <reason>" with reason = first line of the error, as
  `ui/twitch_commands.py` does. Success fades after 5 s; errors stay until ✕.
- Numbers: first-show width 320 px, minimum 260 px; feed cap 200 per channel; raid
  countdown 90 s; ad lengths 30/60/90/120/150/180 (default 60); slow 3–120 s (default
  30); followers 0–129,600 min (default 10).
- Roles: broadcaster = `win._twitch.tokens.login == channel`; moderator =
  `win._moderation.has_twitch_rights(channel)`; live = `channel in win._twitch_live`.
  Reason order: role, then permission, then live.
- Reads (channel info, followers, shield) only for the shown channel and only while
  the panel is shown. No panel action ever adds a chat row. No new Twitch scope.
- QSettings keys: `dashboard/shown`, `dashboard/detached`, `dashboard/dock_width`,
  `dashboard/window_geometry`, `dashboard/folded` (list of section names),
  `dashboard/ad_length`, `dashboard/slow_seconds`, `dashboard/followers_minutes`.

## Review Focus

1. Twitch sends a partial ROOMSTATE when one mode changes; today's mapper fills the
   missing tags with "off", which would flip other toggles off → the mapper keeps only
   present tags and the main window merges them per channel (1.1 and 4.3 test it).
2. A Helix read for channel A finishing after the user switched to channel B must not
   paint A's values → every async result is dropped unless its channel is still the
   shown channel (4.1 tests it).
3. Enter followed by focus-out on a mode field must send once, not twice → a field
   sends only when its value differs from the last value sent (2.3 tests it).
4. The uptime ticker, status-fade timers and raid countdowns must stop when the window
   closes → no live QTimer after shutdown (2.2 and 4.3 test it).
5. Quitting while detached closes the detached window too; that close must not be
   taken as "Attach" → `dashboard/detached` stays true after quit (3.2 tests it).

## 1. Building blocks

- [x] 1.1 Helix reads and mapper tags — verify: uv run pytest tests/test_helix.py tests/test_twitch_mapper.py -q passes

Covers: — · Test: scenario-first

Files: modify src/chattersyn/services/twitch/helix.py,
src/chattersyn/services/twitch/mapper.py, src/chattersyn/ui/main_window.py;
test tests/test_helix.py, tests/test_twitch_mapper.py

Interfaces:
- Produces: `Helix.channel_info(broadcaster_id: str) -> dict | None` →
  `{title, game_id, game_name}` from GET /channels; `Helix.shield_mode(broadcaster_id:
  str, moderator_id: str) -> bool` from GET /moderation/shield_mode (`is_active`).
- Produces: USERNOTICE `extra["sender_login"]` (tag `login`) and
  `extra["community_gift_id"]` (tag `msg-param-community-gift-id`) on sub-kind
  notices; raid `extra["raider_login"]` (`msg-param-login`) and `extra["raider_name"]`
  (`msg-param-displayName`).
- Produces: `RoomState.state` holds only the tags present in the message (plus
  `room_id`); `MainWindow._roomstate: dict[str, dict]` is the merged state per channel
  and `_chat_mode_text` is computed from it.

1. Write `test_channel_info_offline`, `test_channel_info_missing` (empty data → None),
   `test_shield_mode_reads_is_active` with respx. Expected: FAIL (AttributeError).
2. Write mapper tests: a subgift USERNOTICE keeps sender login and community gift id;
   a raid keeps raider login/name; a ROOMSTATE `@emote-only=1;room-id=1` gives a state
   without `slow`/`subs_only` keys. Expected: FAIL.
3. Write `test_partial_roomstate_keeps_other_modes` (MainWindow demo: full ROOMSTATE
   with slow=30, then partial emote-only=1 → header shows both). Expected: FAIL.
4. Implement the two reads, the extra tags, partial ROOMSTATE and the merge.
5. Run `uv run pytest -q`. Expected: PASS (existing mapper/main-window tests too).

- [x] 1.2 Dashboard logic — verify: uv run pytest tests/test_dashboard.py -q passes

Covers: TDB-21, TDB-52, TDB-63, TDB-64, TDB-65, TDB-69, TDB-73 · Test: scenario-first

Files: create src/chattersyn/services/twitch/dashboard.py; modify
src/chattersyn/services/twitch/mod_commands.py; test tests/test_dashboard.py

Interfaces:
- Produces: `FeedEntry(ts: datetime, login: str, name: str, text: str)` (frozen;
  `login == ""` means anonymous, `name == "Anonymous"`).
- Produces: `class ActivityFeed`: `add(msg: Message) -> FeedEntry | None` (maps a chat
  Message to an entry, None for non-feed messages and gifts belonging to a bomb, stores
  it under `msg.channel_id`), `entries(channel: str) -> list[FeedEntry]` (newest
  first, at most 200).
- Produces: `class Control(Enum)`: TITLE, CATEGORY, AD, MARKER, RAID, SHIELD,
  CHAT_MODES; `REQUIRED_SCOPE: dict[Control, str]` (spec Terms);
  `Access(usable: bool, tooltip: str = "", grant_scope: str = "")`;
  `access(control: Control, *, broadcaster: bool, moderator: bool, scopes: list[str],
  live: bool) -> Access`.
- Produces: `format_uptime(started_at: str, now: datetime) -> str` ("H:MM:SS", hours
  uncapped); `pick_category(query: str, results: list[dict]) -> dict | None` (exact
  case-insensitive name, else first) — `mod_commands` /setgame uses it.

1. Write feed tests with mapped USERNOTICEs: new sub Tier 1 → "subscribed (Tier 1)",
   Prime → "subscribed with Prime", resub 12 → "resubscribed, 12 months", single gift
   (TDB-63) → dave "gifted a sub to erin", anonymous gift (TDB-64) → "Anonymous" with
   login "", bomb of 5 + 5 gifts with the same community gift id (TDB-65) → one entry
   "gifted 5 subs", raid → "raided with 120 viewers", cheer → "cheered 500 bits",
   giftpaidupgrade → Twitch's system-msg text. Expected: FAIL (ImportError).
2. Write `test_feed_cap_and_order` (TDB-52: 201 events → 200, newest first) and
   `test_bomb_gifts_without_gift_id` (gifts from the bomb's gifter, up to its count,
   are skipped when the tag is missing).
3. Write access tests: viewer on offline channel → AD tooltip "Only the broadcaster
   can run ads", no grant scope (TDB-73); broadcaster without commercial scope offline
   → grant scope `channel:edit:commercial`; broadcaster live with scope → usable;
   moderator → SHIELD usable, RAID "Only the broadcaster can raid".
4. Write `format_uptime` tests: 1:02:03 (TDB-21), 26:00:05 (TDB-69); and
   `pick_category` tests ("minecraft" → "Minecraft"; no exact → first).
5. Implement `dashboard.py`; switch /setgame to `pick_category`.
6. Run `uv run pytest -q`. Expected: PASS.

## 2. Panel widgets

- [x] 2.1 Panel frame, foldable sections and status lines — verify: uv run pytest tests/test_dashboard_panel.py -q passes

Covers: TDB-17, TDB-18, TDB-20, TDB-47, TDB-48, TDB-55 · Test: scenario-first

Files: create src/chattersyn/ui/dashboard/__init__.py, src/chattersyn/ui/dashboard/panel.py,
src/chattersyn/ui/dashboard/section.py; test tests/test_dashboard_panel.py

Interfaces:
- Produces: `FoldSection(title: str)` with `body: QWidget`, `folded: bool`,
  `set_folded(bool)`, signal `fold_changed(bool)`; `StatusLine` with
  `show_success(text)` (hides after 5000 ms) and `show_error(text)` (stays; ✕ hides).
- Produces: `DashboardPanel(QWidget)`: `header_title: QLabel`, `detach_button`
  (text "Detach"/"Attach" via `set_detached(bool)`), `hide_button` (✕, accessible
  name "Hide"), `set_page(page: str)` with "content" / "no_channel" / "no_account",
  `set_title(channel: str)`, sections `stream_info`, `quick_actions`, `feed` added
  later by 2.2–2.4; signals `detach_clicked`, `hide_clicked`, `connect_clicked`,
  `folded_changed(list[str])`; `set_folded(names: list[str])`.

1. Write tests: header shows "Twitch Dashboard — alice", Detach and ✕ (TDB-55);
   "no_channel" page shows only the header and "This tab has no Twitch channel."
   (TDB-17); "no_account" page shows the header, the message and a "Connect Twitch"
   link that emits `connect_clicked` (TDB-18); folding Quick actions hides its body
   and the feed's height grows (TDB-20); success text gone after 5 s with qtbot
   (TDB-47); error stays until ✕ (TDB-48). Expected: FAIL.
2. Implement `section.py` and `panel.py` (sections in a QVBoxLayout, feed stretch 1).
3. Run `uv run pytest -q`. Expected: PASS.

- [x] 2.2 Stream info section — verify: uv run pytest tests/test_dashboard_panel.py -q passes

Covers: TDB-22, TDB-23, TDB-26, TDB-28, TDB-29 · Test: scenario-first

Files: create src/chattersyn/ui/dashboard/stream_info.py; modify
src/chattersyn/ui/dashboard/panel.py; test tests/test_dashboard_panel.py

Interfaces:
- Produces: `StreamInfoSection(FoldSection)`: `set_live(started_at: str | None,
  viewers: int | None)`, `set_followers(count: int | None)`, `set_channel_values(title:
  str, category: str)` (skips a field that has unsaved edits), `edits() -> tuple[str |
  None, str | None, str | None]` (title, category text, picked category id; None =
  untouched), `set_edits(...)` (restore), `set_suggestions(list[dict])`,
  `set_access(title: Access, category: Access)`, `status: StatusLine`; signals
  `save_requested`, `category_typed(str)`, `grant_clicked(str)`; `stop()` stops the
  1-s uptime timer.

1. Write tests: offline shows "Offline", followers, title, category and no viewers or
   uptime (TDB-22); uptime advances 5 s with a fake clock (TDB-23); typing "minec"
   emits `category_typed`, suggestions list "Minecraft", picking fills the field
   (TDB-26); `set_channel_values` keeps an edited title (TDB-28); Revert restores the
   current title and clears the edited mark (TDB-29); Enter in title emits
   `save_requested`; "1 viewer"/"1,234 viewers". Expected: FAIL.
2. Implement; greyed fields take `Access.tooltip`; a grant scope shows the "Grant
   permission" link.
3. Run `uv run pytest -q`. Expected: PASS.

- [x] 2.3 Quick actions section — verify: uv run pytest tests/test_dashboard_panel.py -q passes

Covers: TDB-31, TDB-37, TDB-59 · Test: scenario-first

Files: create src/chattersyn/ui/dashboard/quick_actions.py; modify
src/chattersyn/ui/dashboard/panel.py; test tests/test_dashboard_panel.py

Interfaces:
- Produces: `QuickActionsSection(FoldSection)`: `ad_length: QComboBox`, signals
  `run_ad(int)`, `add_marker()`, `raid(str)`, `cancel_raid()`, `shield(bool)`,
  `chat_mode(str, bool, int)` (mode in "slow"/"followers"/"subs"/"emote", on, value),
  `mode_value(str, int)` (a changed field while on), `grant_clicked(str)`;
  `set_access(dict[Control, Access])`, `set_raid_pending(bool)`,
  `set_raid_suggestions(list[str])`, `set_shield(bool | None)` (None = no state),
  `set_modes(state: dict)` (merged ROOMSTATE), `set_mode_defaults(slow: int,
  followers: int)`, `status: StatusLine`.

1. Write tests: Run ad shows "Run a 60 s ad now?" and Cancel emits nothing (TDB-31);
   Run emits `run_ad(60)`; Raid shows "Raid bob?", Raid emits `raid("bob")`, pending
   swaps the button to "Cancel raid"; typing "b" with suggestions [alice, bob]
   offers "bob" (TDB-37); AD and MARKER greyed with "Only while live" (TDB-59);
   `set_shield(None)` shows neither on nor off; slow field Enter then focus-out emits
   `mode_value` once; while off the field shows the default. Expected: FAIL.
2. Implement (spin box ranges 3–120 and 0–129,600).
3. Run `uv run pytest -q`. Expected: PASS.

- [x] 2.4 Activity feed section — verify: uv run pytest tests/test_dashboard_panel.py -q passes

Covers: TDB-50 · Test: scenario-first

Files: create src/chattersyn/ui/dashboard/activity_feed.py; modify
src/chattersyn/ui/dashboard/panel.py; test tests/test_dashboard_panel.py

Interfaces:
- Consumes: `FeedEntry` (1.2).
- Produces: `ActivityFeedSection(FoldSection)`: `set_entries(list[FeedEntry],
  ts_format: str)`, signal `entry_clicked(str)` (login; never emitted for "").

1. Write tests: entries render newest first as "<time> <name> <text>" with the chat
   timestamp format "HH:mm:ss" (TDB-50); clicking an entry emits its login; clicking an
   anonymous entry emits nothing. Expected: FAIL.
2. Implement with a QListWidget.
3. Run `uv run pytest -q`. Expected: PASS.

## 3. Window integration

- [x] 3.1 Toggle: View menu, hotkey and header button — verify: uv run pytest tests/test_main_window_dashboard.py tests/test_settings_dialog.py tests/test_accessible_names.py -q passes

Covers: TDB-2, TDB-3, TDB-4, TDB-5, TDB-6, TDB-56 · Test: scenario-first

Files: create src/chattersyn/ui/dashboard/host.py; modify
src/chattersyn/ui/main_window.py, src/chattersyn/ui/tab_header.py,
src/chattersyn/config/settings.py, src/chattersyn/ui/settings_dialog.py; test
tests/test_main_window_dashboard.py, tests/test_settings_dialog.py,
tests/test_accessible_names.py

Interfaces:
- Produces: `DashboardHost(win: QMainWindow, panel: DashboardPanel, qsettings:
  QSettings)`: `shown: bool`, `toggle()`, `show_panel()`, `hide_panel()`, signal
  `shown_changed(bool)`; the dock is a QDockWidget (objectName
  "twitch_dashboard", right area only, no float/move/close features, empty title bar).
- Produces: `TabHeader.dashboard_button` (checkable), `set_dashboard_shown(bool)`,
  `set_dashboard_available(bool)`, signal `dashboard_clicked`.
- Produces: `MainWindow._dashboard_host`, `MainWindow._dashboard_action`.

1. Write tests on a demo MainWindow: Ctrl+D shows the panel in the right dock area,
   menu checked, header highlighted (TDB-2); the header button hides it and the dock
   is hidden (TDB-3); bound to Ctrl+Shift+D, that toggles and Ctrl+D does not (TDB-4);
   a YouTube-only tab's button is disabled with the tooltip while the menu toggles
   (TDB-5); accessible name "Twitch Dashboard" (TDB-6); ✕ hides and unchecks the menu
   (TDB-56); Settings lists "Twitch Dashboard" = "Ctrl+D". Expected: FAIL.
2. Add the hotkey default, label and handler; add the View menu item and header button.
3. Implement `host.py` docking only; keep every header button and the menu in sync on
   `shown_changed`.
4. Run `uv run pytest -q`. Expected: PASS.

- [x] 3.2 Detach, attach and remembered layout — verify: uv run pytest tests/test_main_window_dashboard.py -q passes

Covers: TDB-7, TDB-8, TDB-9, TDB-10, TDB-11, TDB-12, TDB-13, TDB-14, TDB-15, TDB-67, TDB-68 · Test: scenario-first

Files: modify src/chattersyn/ui/dashboard/host.py, src/chattersyn/ui/main_window.py;
test tests/test_main_window_dashboard.py

Interfaces:
- Produces: `DashboardHost.detached: bool`, `detach()`, `attach()`, `window:
  DetachedWindow` (QWidget, `Qt.Window`, no parent, no Tool/StaysOnTop flags; its
  close by the user calls `attach()`), `set_hotkey(sequence: str)` (a QShortcut on
  the detached window), `save()`, `restore()`, `quitting()` (makes the next close
  not count as Attach).

1. Write tests: Detach → panel parent is a top-level window with no parent and no
   Tool/StaysOnTop flag, dock hidden (TDB-7); Attach → docked and shown (TDB-8); the
   window's close → docked and shown (TDB-9); hotkey twice while detached hides then
   shows still detached (TDB-10); title follows the current tab (TDB-11); Ctrl+D in
   the focused detached window hides it (TDB-67) and Ctrl+T there opens no tab
   (TDB-68). Expected: FAIL.
2. Write restart tests with an ini QSettings: docked 400 px → 400 px (TDB-12);
   detached 500×700 → detached 500×700 (TDB-13); hidden → hidden (TDB-14); empty
   settings → docked 320 px on first show (TDB-15); minimum width 260; quitting while
   detached keeps `dashboard/detached` true. Expected: FAIL.
3. Implement detach/attach and save/restore (`closeEvent` saves; position restored
   with `restoreGeometry`, which the OS may ignore).
4. Run `uv run pytest -q`. Expected: PASS.

## 4. Twitch wiring

- [x] 4.1 Follow the tab, account states and stream info refresh — verify: uv run pytest tests/test_main_window_dashboard.py -q passes

Covers: TDB-1, TDB-16, TDB-19, TDB-24, TDB-57, TDB-70, TDB-71, PRF-1, PRF-2, PRF-3, PRF-4 · Test: scenario-first

Files: create src/chattersyn/ui/dashboard_controller.py; modify
src/chattersyn/ui/main_window.py, src/chattersyn/ui/pin_controller.py; test
tests/test_main_window_dashboard.py

Interfaces:
- Consumes: `Helix.channel_info`, `Helix.channel_followers`, `Helix.streams` (1.1),
  `DashboardPanel` (2.x), `DashboardHost` (3.x).
- Produces (module functions taking `win`): `on_current_tab(win)`,
  `on_stream(win, channel: str, stream: dict | None)`, `async refresh(win)` (channel
  info + followers for the shown channel if shown), `on_account_changed(win)`,
  `shown_channel(win) -> str`. `pin_controller._broadcaster_id` becomes public
  `broadcaster_id(win, channel)` and is shared.

1. Write tests with a FakeHelix (as in test_main_window_pins.py): switching tabs shows
   bob's values (TDB-16); one stream check with three channels asks channel info and
   followers only for the shown channel (TDB-24); switching to an offline channel
   shows title/category/followers before any check (TDB-57); hidden panel → no
   channel-info, follower or shield calls on checks and tab switches (TDB-70); an
   answer for alice arriving after a switch to bob is dropped. Expected: FAIL.
2. Write account tests: "Connect Twitch" opens the chooser (patch
   `twitch_permissions.choose_level`; TDB-1); after `on_account_changed` with tokens
   the content page shows without restart (TDB-19); unsaved title restored after a
   tab switch and back (TDB-71). PRF-1..4 (the chooser itself, unchanged) stay covered
   by tests/test_twitch_permissions.py. Expected: FAIL.
3. Implement the controller; call it from `currentChanged`, `_apply_twitch_stream`,
   the end of each `_poll_twitch_live` round and the Twitch auth-state handler.
4. Run `uv run pytest -q` (includes tests/test_twitch_permissions.py for PRF-1..4).
   Expected: PASS.

- [x] 4.2 Title and category saving, roles and Grant permission — verify: uv run pytest tests/test_main_window_dashboard.py -q passes

Covers: TDB-25, TDB-27, TDB-43, TDB-44, TDB-45, TDB-46, TDB-58, TDB-74 · Test: scenario-first

Files: modify src/chattersyn/ui/dashboard_controller.py,
src/chattersyn/ui/main_window.py; test tests/test_main_window_dashboard.py

Interfaces:
- Consumes: `access`, `pick_category` (1.2), `Helix.modify_channel`,
  `Helix.search_categories`.
- Produces: `MainWindow._run_twitch_auth(..., from_dashboard: bool = False)` — on
  decline returns silently; on success adds no chat row and calls
  `dashboard_controller.on_account_changed(win)`.

1. Write tests: Enter saves only the edited title "Speedrun night" (TDB-25, TDB-58:
   `modify_channel` called with title only); typed "minecraft" saves the "Minecraft"
   id and shows "Category set to Minecraft." (TDB-27); a moderator sees title,
   category, ad, marker and raid greyed with "Only the broadcaster can …" (TDB-43); a
   viewer sees every quick action and both fields greyed (TDB-44). Expected: FAIL.
2. Write grant tests: broadcaster at the moderate level sees "Grant permission" in
   Stream info and Quick actions (TDB-45), also while offline (TDB-74); clicking it
   asks for the channel level plus existing scopes; on success the controls become
   usable, no Helix action call and no chat row (TDB-46). Expected: FAIL.
3. Implement.
4. Run `uv run pytest -q`. Expected: PASS.

- [x] 4.3 Quick actions wiring — verify: uv run pytest tests/test_main_window_dashboard.py -q passes

Covers: TDB-30, TDB-32, TDB-33, TDB-34, TDB-35, TDB-36, TDB-38, TDB-39, TDB-40, TDB-41, TDB-42, TDB-49, TDB-60, TDB-61, TDB-62, TDB-72 · Test: scenario-first

Files: modify src/chattersyn/ui/dashboard_controller.py,
src/chattersyn/ui/main_window.py; test tests/test_main_window_dashboard.py

Interfaces:
- Consumes: `Helix.start_commercial`, `create_marker`, `start_raid`, `cancel_raid`,
  `shield_mode`, `set_shield_mode`, `update_chat_settings`; `MainWindow._roomstate`
  (1.1).
- Produces: `on_roomstate(win, channel: str)`; per-channel raid countdown QTimer
  (single-shot 90 000 ms), stopped in `shutdown(win)`.

1. Write tests: confirmed 90 s ad calls `start_commercial(b, 90)` and shows
   "Commercial started (90 s)." (TDB-30); ad length 120 remembered across a new
   MainWindow (TDB-32); marker shows "Stream marker added." (TDB-33); raid bob →
   "Raiding bob." and Cancel raid (TDB-34); cancel → `cancel_raid` and Raid again
   (TDB-35); 90 s later Raid again (TDB-36, fake timer). Expected: FAIL.
2. Write shield tests: click turns on and shows on (TDB-38); state read on tab switch
   shows on (TDB-39); viewer → no `shield_mode` call, no state (TDB-72).
3. Write chat-mode tests: slow 10 on → `update_chat_settings(slow_mode=True,
   slow_mode_wait_time=10)` (TDB-40); a ROOMSTATE emote-only=1 updates the toggle
   (TDB-41); followers on → click turns off (TDB-42); slow 30→60 + Enter sends 60
   once (TDB-60); `/slow 15` ROOMSTATE shows 15 (TDB-61); followers 30 remembered
   (TDB-62).
4. Write `test_no_chat_rows` — every action above, success and failure, leaves the
   tab's message count unchanged (TDB-49); `shutdown` leaves no active timer.
5. Implement.
6. Run `uv run pytest -q`. Expected: PASS.

- [x] 4.4 Activity feed wiring — verify: uv run pytest tests/test_main_window_dashboard.py -q passes

Covers: TDB-51, TDB-53, TDB-54, TDB-66 · Test: scenario-first

Files: modify src/chattersyn/ui/dashboard_controller.py,
src/chattersyn/ui/main_window.py; test tests/test_main_window_dashboard.py

Interfaces:
- Consumes: `ActivityFeed` (1.2), `ActivityFeedSection` (2.4),
  `MainWindow._open_usercard_by_login(tab, login)`.
- Produces: `note_message(win, msg: Message)`, called once per routed Twitch message
  in `_on_bridge_message`.

1. Write tests: a raid in bob while alice is shown leaves alice's feed unchanged and
   shows in bob's (TDB-51); a new MainWindow starts with empty feeds (TDB-53); clicking
   carol's raid entry opens carol's user card (TDB-54); two tabs on alice + one sub →
   one entry from either tab (TDB-66); the sub row still reaches the chat.
   Expected: FAIL.
2. Implement.
3. Run `uv run pytest -q` and `uv run ruff check src/ tests/`. Expected: PASS, no
   lint errors.
