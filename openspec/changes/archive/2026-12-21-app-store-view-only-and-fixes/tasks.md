# app-store-view-only-and-fixes — plan

## Goal

One release that lets the App Store build go to App Review now: public YouTube chats read
with a built-in API key instead of ChatterSyn's Google sign-in, chat safety (ignore and
block, hidden words, report, contact, terms window), the two window timers, and the
deferred minors D17 lists.

## Architecture

The App Store build gets a third YouTube credential, a built-in Data API key with its own
quota pool (`Pool.APP_STORE`), used for public reads only when there is no own key and no
sign-in; CI writes it into the App Store bundle from a secret. Chat safety is one service
(`services/chat_safety.py`: the ignore list, hidden words, matching by account id) and one
controller (`ui/chat_safety_controller.py`: hiding rows, Twitch blocks, the block-list
mirror, grant rows), called from the existing routing in `MainWindow`. The minors are
fixed where they live, each with a test that fails first; the code-structure work comes
last and moves code without changing behaviour.

**Spec:** openspec/changes/app-store-view-only-and-fixes/specs/

## Global Constraints

- Every test that covers a scenario names its ID (AVF-n, or the carried ID such as
  MAS-28) in the test name or docstring.
- Tests run like CI: `env QT_QPA_PLATFORM=offscreen uv run pytest -q`; lint with
  `uv run ruff check src/ tests/ scripts/`. Both are green before each commit.
- App Store-only behaviour asks `edition.is_app_store()` where it is needed; never
  `from chattersyn.edition import APP_STORE`.
- No API key, token, password or certificate in the repository. The App Store YouTube key
  reaches the App Store build only from the APPSTORE_YOUTUBE_API_KEY secret, at build
  time, into git-ignored build output.
- Under qasync, no `exec()` or QMessageBox static inside an asyncio task: use
  `MainWindow._warn` or `open()`/`show()` and await a future.
- Long-lived code reads `win._twitch.helix` when it needs it (Settings OK rebuilds it).
- New UI behaviour goes into controller modules (`ui/*_controller.py`, functions taking
  `win`), not into `main_window.py`.
- The App Store build has no remote feature switch and never says a feature comes later.
- Work happens on the branch `app-store-view-only-and-fixes`; each task ends with its own
  commit; commit messages carry no Co-Authored-By trailer; nothing is pushed.

## Review Focus

1. A local build with CHATTERSYN_APPSTORE_YOUTUBE_KEY set but CHATTERSYN_APP_STORE unset
   must not embed the key (task 7.1 pins it: the hook writer returns None outside the App
   Store build).
2. Rows with no actor id (system rows, moderation rows, an own row before its real id)
   must never be hidden or removed by an ignore; YouTube actor ids are channel ids
   (task 2.3 pins it).
3. A block-list read still in flight when the user ignores or unignores someone must not
   undo that newer action (task 2.7 pins it with a generation check).
4. The quit watchdog thread flushing the chat log while the writer task runs must not
   write a line twice or crash (task 1.5 pins it: `flush_now` is idempotent and takes
   the logger's lock).
5. The terms window is awaited without `exec()`, and Quit returns before any `MainWindow`
   exists (task 4.1 pins it).

## 1. Windows, warnings and quitting

- [x] 1.1 Delayed actions end with the main window — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_main_window_timers.py passes

Covers: AVF-86, AVF-87 · Test: reproduce-first

Files: modify src/chattersyn/ui/main_window.py; test tests/test_main_window_timers.py (new)

Interfaces:
- Produces: both one-shot timers (the timeout expiry near main_window.py:1003 and the
  keyring warning near :2353) use `QTimer.singleShot(msec, self, callable)`, with the
  window as context object.

1. Write `test_timeout_expiry_after_window_gone_AVF_86` (route a 1-second ClearChat
   timeout, delete the window, `QTest.qWait(1200)`; assert no RuntimeError reaches
   `sys.excepthook` or the log) and `test_keyring_warning_after_window_gone_AVF_87` (call
   `_warn_secrets_fallback`, delete the window, process events; assert no QMessageBox
   among the top-level widgets and no error). Run them. Expected: FAIL (RuntimeError:
   Internal C++ object already deleted; a box appears).
2. Pass `self` as the context object in both `singleShot` calls.
3. Run the file, then the whole suite. Expected: PASS.
4. Commit `fix(window): delayed actions end with the main window`.

- [x] 1.2 Warnings outlive short dialogs — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_main_window_settings.py passes

Covers: AVF-88 · Test: reproduce-first

Files: modify src/chattersyn/ui/main_window.py; test tests/test_main_window_settings.py

Interfaces:
- Produces: `MainWindow._warn(title, text)` parents its box to `self._settings_dialog`
  when Settings is open and visible, otherwise to the main window; never to another
  modal such as a file picker.

1. Write `test_warning_survives_file_picker_AVF_88`: open a non-native QFileDialog with
   `open()`, call `win._warn("YouTube", "x")`, close the picker, process events; assert
   the QMessageBox is still visible. Run it. Expected: FAIL (the box went with the picker).
2. Change the parent choice in `_warn` as above; keep `WA_DeleteOnClose` and `open()`.
3. Run the file. Expected: PASS, including the existing test that a box over Settings
   isn't hidden behind it.
4. Commit `fix(window): warnings outlive file pickers`.

- [x] 1.3 Settings is freed when it closes — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_main_window_settings.py passes

Covers: AVF-89 · Test: reproduce-first

Files: modify src/chattersyn/ui/main_window.py; test tests/test_main_window_settings.py

Interfaces:
- Produces: `_open_settings` calls `dialog.deleteLater()` after `exec()` returns.

1. Write `test_settings_opened_five_times_leaves_none_AVF_89`: five times, schedule a
   reject of the active modal widget and call `_open_settings()`; then
   `QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)`; assert
   `win.findChildren(SettingsDialog) == []`. Run it. Expected: FAIL (5 found).
2. Add `dialog.deleteLater()` in `_open_settings`'s `finally`, after
   `self._settings_dialog = None`.
3. Run the file. Expected: PASS.
4. Commit `fix(settings): free the Settings window when it closes`.

- [x] 1.4 A Twitch sign-in renewal finishes at quit — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_main_window_quit.py tests/test_tasks.py tests/test_twitch_auth.py passes

Covers: PRF-41, PRF-42, AVF-90 · Test: reproduce-first

Files: modify src/chattersyn/services/twitch/auth.py, src/chattersyn/ui/main_window.py, src/chattersyn/app.py; test tests/test_main_window_quit.py

Interfaces:
- Produces: `TwitchAuth.pending_refresh() -> asyncio.Future | None` (the shielded
  `_refresh_task` while it runs); `MainWindow.pending_renewals() -> list[asyncio.Future]`.
- Produces: `app._shut_down(window)` collects `window.pending_renewals()` before
  `window.shutdown()`, awaits them after it, and excludes them from the final
  cancel-everything pass.

1. Write `test_quit_during_twitch_renewal_saves_it_AVF_90`: a fake token endpoint that
   answers 2 s after the request; start a renewal, run `_shut_down`; assert the new
   tokens are in the secrets store when it returns. Keep PRF-41/PRF-42 tests. Run.
   Expected: FAIL (the renewal is cancelled; the old token stays).
2. Implement `pending_refresh`, `pending_renewals` and the `_shut_down` change.
3. Run the three files. Expected: PASS.
4. Commit `fix(quit): let a running Twitch renewal finish`.

- [x] 1.5 Quitting within 15 seconds, with the chat log's tail and every step — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_main_window_quit.py tests/test_app.py tests/test_logger.py passes

Covers: MAS-74, AVF-91, AVF-92 · Test: reproduce-first

Files: modify src/chattersyn/app.py, src/chattersyn/ui/main_window.py, src/chattersyn/services/logger.py; test tests/test_main_window_quit.py, tests/test_app.py, tests/test_logger.py

Interfaces:
- Produces: `ChatLogger.flush_now() -> None`: writes every queued line and closes the
  files; safe to call twice and from another thread (a `threading.Lock` around writing).
- Produces: `app._QuitWatchdog(deadline_s: float, before_exit: Callable[[], None])` with
  `start()` and `cancel()`: a `threading.Timer` started when quitting begins and
  cancelled after `asyncio.run` returns; on firing it calls `before_exit` (the window's
  `flush_logs_now`), `logging.shutdown()` and `os._exit(0)`. It replaces the `call_later`
  deadline, which can't fire while `asyncio.run` joins the executor.
- Produces: `MainWindow.flush_logs_now() -> None`; `MainWindow.shutdown()` runs each step
  in its own `try/except Exception` (logged), and stops the logger in a `finally`.

1. Write `test_hung_step_exits_with_log_tail_AVF_91` (a shutdown step that awaits forever,
   the deadline patched to 0.5 s and `os._exit` patched; assert the chat log file holds
   the last message received before quitting) and `test_failing_step_runs_the_rest_AVF_92`
   (the YouTube stop raises; assert Twitch stop and logger stop still ran and no crash box
   opened). Add `test_flush_now_twice_writes_once`. Run. Expected: FAIL.
2. Implement `flush_now`, `_QuitWatchdog`, `flush_logs_now` and the isolated steps.
3. Run the three files, then the whole suite. Expected: PASS (MAS-74 still passes).
4. Commit `fix(quit): exit within 15 s with the chat log written; isolate shutdown steps`.

## 2. Chat safety

- [x] 2.1 Block permissions in the Chat level — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_twitch_auth.py tests/test_twitch_permissions.py tests/test_main_window_twitch_signin.py tests/test_main_window_dashboard.py passes

Covers: AVF-65, AVF-66, PRF-1, PRF-2, PRF-3, PRF-4, TDB-1 · Test: scenario-first

Files: modify src/chattersyn/services/twitch/auth.py, src/chattersyn/ui/twitch_permissions.py; test tests/test_twitch_auth.py, tests/test_twitch_permissions.py, tests/test_main_window_twitch_signin.py

Interfaces:
- Produces: `BLOCKS_READ_SCOPE = "user:read:blocked_users"` and
  `BLOCKS_MANAGE_SCOPE = "user:manage:blocked_users"` in services/twitch/auth.py, both in
  `_CHAT_SCOPES` and so in every level; `level_for_scope(scope) -> str` returns "chat",
  "moderate" or "channel": the lowest level that holds the scope.

1. Write `test_chat_level_has_block_scopes_AVF_65` (LEVELS["chat"] is chat:read,
   chat:edit and both block scopes; the chooser's Chat line is "Read and send chat
   messages, and block people."), `test_level_for_block_scope_is_chat` and
   `test_old_login_keeps_working_AVF_66` (a saved login with only chat:read and chat:edit
   starts, connects and adds no row or dialog asking to reconnect). Update the PRF-2 and
   PRF-3 expected scope lists. Run. Expected: FAIL.
2. Add the two scopes, change `level_for_scope` and the Chat line.
3. Run the four files. Expected: PASS.
4. Commit `feat(twitch): block permissions in the Chat level`.

- [x] 2.2 The ignore list and hidden words — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_chat_safety.py tests/test_settings.py passes

Covers: AVF-3, AVF-4, AVF-16, AVF-18 · Test: scenario-first

Files: create src/chattersyn/services/chat_safety.py; modify src/chattersyn/config/settings.py; test tests/test_chat_safety.py (new)

Interfaces:
- Produces in services/chat_safety.py:
  - `IgnoredPerson` (frozen dataclass): `platform: Platform`, `user_id: str`,
    `name: str`, `blocked_for: str = ""` (the Twitch user id of the account the person
    is blocked for; "" when ChatterSyn-only).
  - `actor_id(msg: Message) -> str`: `msg.author.user_id`, else `msg.extra["actor_id"]`,
    else "".
  - `ChatSafety(settings: Settings)` with `is_ignored(platform, user_id) -> bool`,
    `ignore(person: IgnoredPerson) -> None` (replaces an entry with the same platform and
    id), `unignore(platform, user_id) -> IgnoredPerson | None`,
    `people() -> list[IgnoredPerson]`, `hidden_words() -> list[str]`,
    `set_hidden_words(words: list[str]) -> None`, and
    `hides(msg: Message, *, own: bool = False) -> bool`: True when the actor is ignored
    or the plain text matches a hidden word as a whole word in any case; never when
    `own`; an empty actor id is never ignored.
  - `report_url(platform: Platform, login: str, user_id: str) -> str`:
    `https://www.twitch.tv/<login>` or `https://www.youtube.com/channel/<user_id>`.
- Produces: settings defaults `"safety.ignored": []` (list of
  `{"platform", "user_id", "name", "blocked_for"}`) and `"safety.hidden_words": []`.

1. Write `test_renamed_account_stays_ignored_AVF_3` (ignore user id "123" named bob; a
   message from id "123" with login robert is hidden), `test_ignore_list_remembered_AVF_4`
   (a second ChatSafety over a reloaded Settings), `test_hidden_word_whole_word_any_case_AVF_16`
   ("DARN it" and "oh darn." hidden, "darning socks" shown), `test_own_message_not_hidden_AVF_18`,
   `test_row_without_actor_never_hidden` and `test_report_urls`. Run. Expected: FAIL
   (ImportError).
2. Implement the module and the defaults.
3. Run both files. Expected: PASS.
4. Commit `feat(safety): ignore list and hidden words`.

- [x] 2.3 Hidden messages stay off chat, the OBS page, the feed and highlights — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_main_window_chat_safety.py tests/test_highlights.py tests/test_message_model.py tests/test_main_window_overlay.py tests/test_dashboard.py tests/test_logger.py passes

Covers: AVF-1, AVF-116, AVF-117, AVF-118, AVF-19, AVF-20, AVF-21, AVF-22 · Test: scenario-first

Files: create src/chattersyn/ui/chat_safety_controller.py; modify src/chattersyn/ui/main_window.py, src/chattersyn/ui/message_model.py, src/chattersyn/ui/overlay_bridge.py, src/chattersyn/services/highlights.py, src/chattersyn/ui/dashboard_controller.py, src/chattersyn/services/twitch/dashboard.py, src/chattersyn/services/twitch/mapper.py, src/chattersyn/ui/eventsub_controller.py, src/chattersyn/services/youtube/mapper.py; test tests/test_main_window_chat_safety.py (new), tests/test_highlights.py, tests/test_message_model.py

Interfaces:
- Consumes: `ChatSafety`, `IgnoredPerson`, `actor_id` (2.2)
- Produces: `MainWindow._safety: ChatSafety` (built in `__init__`);
  `chat_safety_controller.allows(win, msg: Message) -> bool`;
  `chat_safety_controller.apply_ignore(win, person: IgnoredPerson) -> None` (removes the
  person's chat and event rows from every tab, their messages from the OBS page and their
  Activity feed entries).
- Produces: `MessageModel.remove_where(predicate: Callable[[Message], bool]) -> list[Message]`;
  `OverlayBridge.forget(messages: list[Message]) -> None` (publishes removal for those
  shown); `HighlightController.set_skip(predicate: Callable[[Message], bool]) -> None`.
- Produces: event rows without an author carry `extra["actor_id"]` (Twitch USERNOTICE
  user-id, EventSub user ids, YouTube Super Chat and membership channel ids); Twitch
  `FeedEntry.user_id` is set. Moderation rows carry no actor id.

1. Write in tests/test_main_window_chat_safety.py: `test_ignore_hides_in_every_tab_AVF_1`,
   `test_ignore_removes_from_obs_page_AVF_116`, `test_ignore_removes_feed_entry_AVF_117`,
   `test_moderation_row_stays_AVF_118`, `test_ignored_message_not_on_obs_page_AVF_19`,
   `test_ignored_mention_no_highlight_AVF_20` (no HIGHLIGHTED flag, no sound call),
   `test_ignored_message_still_logged_AVF_21` (a real ChatLogger on a temporary logs
   folder) and `test_ignored_redemption_nowhere_AVF_22`. Run. Expected: FAIL.
2. Implement the model, bridge and highlight hooks and the controller; in
   `_on_bridge_message` ask `allows` before `tab.add_message` and before the dashboard
   notes (YouTube and Twitch branches); set the highlight skip predicate at start.
3. Add the actor ids and the Twitch `FeedEntry.user_id`.
4. Run the six files, then the whole suite. Expected: PASS.
5. Commit `feat(safety): hide ignored people and hidden words everywhere but the log`.

- [x] 2.4 Ignore, Unignore and Report on the user card — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_usercard.py tests/test_main_window_chat_safety.py passes

Covers: AVF-2, AVF-23, AVF-24 · Test: scenario-first

Files: modify src/chattersyn/ui/usercard.py, src/chattersyn/ui/chat_safety_controller.py, src/chattersyn/ui/main_window.py; test tests/test_usercard.py, tests/test_main_window_chat_safety.py

Interfaces:
- Consumes: `apply_ignore` (2.3), `report_url` (2.2)
- Produces: `UsercardPopup.ignore_toggled = Signal(bool)` (True to ignore),
  `UsercardPopup.set_ignored(ignored: bool) -> None` (button text "Ignore" or
  "Unignore"); a "Report…" button that opens `report_url(...)` with
  `QDesktopServices.openUrl` and shows the platform's hint under it; neither button on
  a card whose `target.is_self` is True.
- Produces: `chat_safety_controller.ignore(win, target: UsercardTarget) -> None` and
  `chat_safety_controller.unignore(win, platform: Platform, user_id: str) -> None`.

1. Write `test_unignore_shows_only_new_messages_AVF_2`, `test_report_twitch_AVF_23` (URL
   and the hint "To report them, use the ⋮ menu on their Twitch channel page."),
   `test_report_youtube_AVF_24` and `test_own_card_has_no_ignore_or_report`. Run.
   Expected: FAIL.
2. Implement the buttons, signals and controller functions; wire them where the card is
   built in `main_window.py`.
3. Run both files. Expected: PASS.
4. Commit `feat(safety): ignore, unignore and report from the user card`.

- [x] 2.5 The Safety page in Settings — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_settings_dialog.py tests/test_main_window_chat_safety.py passes

Covers: AVF-5, AVF-6, AVF-17 · Test: scenario-first

Files: modify src/chattersyn/ui/settings_dialog.py, src/chattersyn/ui/main_window.py; test tests/test_settings_dialog.py, tests/test_main_window_chat_safety.py

Interfaces:
- Consumes: `ChatSafety` (2.2), `chat_safety_controller.unignore` (2.4)
- Produces: a "Safety" page after "Moderation" with "Ignored people" (one row per person,
  "<name> · Twitch" or "<name> · YouTube", and a Remove button) and "Hidden words" (a
  list, an entry field with Add, and Remove); `SettingsDialog(..., chat_safety:
  ChatSafety | None = None)`; `SettingsDialog.removed_people() -> list[IgnoredPerson]`
  and `SettingsDialog.hidden_words() -> list[str]`, which `_open_settings` applies on OK.

1. Write `test_safety_lists_people_AVF_5`, `test_remove_from_list_is_unignore_AVF_6`
   (after OK the person isn't ignored and the unblock path ran as for Unignore) and
   `test_hidden_words_empty_at_first_AVF_17`, plus a test that added words are saved.
   Run. Expected: FAIL.
2. Implement the page and the apply-on-OK.
3. Run both files. Expected: PASS.
4. Commit `feat(safety): Settings → Safety`.

- [x] 2.6 Ignoring blocks on Twitch — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_helix.py tests/test_main_window_chat_safety.py passes

Covers: AVF-7, AVF-8, AVF-10, AVF-9, AVF-119 · Test: scenario-first

Files: modify src/chattersyn/services/twitch/helix.py, src/chattersyn/ui/chat_safety_controller.py; test tests/test_helix.py, tests/test_main_window_chat_safety.py

Interfaces:
- Produces in helix.py: `blocked_users(self, broadcaster_id: str) -> list[dict]` (GET
  /users/blocks with `first=100`, following `pagination.cursor`; rows keep `user_id`,
  `user_login`, `display_name`), `block_user(self, target_user_id: str) -> None` (PUT
  /users/blocks) and `unblock_user(self, target_user_id: str) -> None` (DELETE
  /users/blocks).
- Produces in the controller: `can_block(win) -> bool` (signed in to Twitch with both
  block scopes); `ignore` blocks when `can_block` and stores `blocked_for` = the
  signed-in user id; `unignore` unblocks a person blocked for the signed-in account;
  failure rows go to the current tab with the exact texts of AVF-9 and AVF-119.

1. Write helix tests for the three calls (method, path, params, pagination) and
   `test_ignore_blocks_AVF_7`, `test_unignore_unblocks_AVF_8`,
   `test_youtube_ignore_sends_nothing_AVF_10`, `test_block_failure_row_AVF_9` and
   `test_unignore_signed_out_row_AVF_119`. Run. Expected: FAIL.
2. Implement the Helix calls and the controller behaviour.
3. Run both files. Expected: PASS.
4. Commit `feat(safety): ignoring blocks on Twitch`.

- [x] 2.7 Twitch's block list in ChatterSyn — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_main_window_chat_safety.py passes

Covers: AVF-11, AVF-12, AVF-121, AVF-13, AVF-120 · Test: scenario-first

Files: modify src/chattersyn/ui/chat_safety_controller.py, src/chattersyn/ui/main_window.py; test tests/test_main_window_chat_safety.py

Interfaces:
- Consumes: `blocked_users` (2.6)
- Produces: `async def sync_block_list(win) -> None`: only when signed in with
  BLOCKS_READ_SCOPE; reads the signed-in account's list; ignores everyone on it with
  `blocked_for` = that account; unignores people with that `blocked_for` who are gone;
  leaves every other entry; an error changes nothing; a user ignore or unignore made
  while the read runs wins (a generation counter in the controller's state).
- `main_window` calls it after `_start_services` and after each Twitch sign-in or grant.

1. Write `test_blocked_on_twitch_tv_ignored_AVF_11`, `test_unblocked_on_twitch_tv_AVF_12`,
   `test_failed_read_changes_nothing_AVF_121`, `test_earlier_ignore_stays_local_AVF_13`
   (no `block_user` call), `test_other_account_stays_AVF_120` and
   `test_ignore_during_read_wins`. Run. Expected: FAIL.
2. Implement `sync_block_list` and the three call sites.
3. Run the file. Expected: PASS.
4. Commit `feat(safety): mirror Twitch's block list`.

- [x] 2.8 Asking for and granting the block permissions — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_main_window_chat_safety.py tests/test_main_window_twitch_signin.py tests/test_twitch_permissions.py passes

Covers: AVF-14, AVF-15, AVF-71, AVF-72, AVF-73, AVF-122, PRF-6, PRF-7, PRF-8, PRF-63 · Test: scenario-first

Files: modify src/chattersyn/ui/twitch_permissions.py, src/chattersyn/ui/chat_safety_controller.py, src/chattersyn/ui/main_window.py; test tests/test_main_window_chat_safety.py, tests/test_main_window_twitch_signin.py, tests/test_twitch_permissions.py

Interfaces:
- Consumes: `level_for_scope` (2.1), `block_user` (2.6), `sync_block_list` (2.7)
- Produces in twitch_permissions.py: `block_grant_row(platform, channel, user_id: str,
  name: str) -> Message` (text "Blocking <name> on Twitch too needs a new Twitch
  permission. " and the link "Grant permission", whose URL is the grant link for command
  "block" and BLOCKS_MANAGE_SCOPE plus `user_id` and `name` fields) and
  `grant_target(url: str) -> tuple[str, str] | None` (user id and name of a block grant).
- Produces: `_run_twitch_auth(..., block_target: tuple[str, str] | None = None)`; after a
  successful block grant it blocks that person and adds the AVF-73 row, or the AVF-122
  row when the block fails, then runs `sync_block_list`; a declined or timed-out sign-in
  clears the status bar.

1. Write `test_ignore_without_permission_adds_grant_row_AVF_14`,
   `test_nobody_else_is_asked_AVF_15`, `test_signed_out_ignore_adds_no_row`,
   `test_declined_grant_clears_status_AVF_71`, `test_block_grant_asks_chat_level_AVF_72`,
   `test_grant_blocks_and_says_so_AVF_73` and `test_grant_then_block_fails_AVF_122`. Keep
   PRF-6, PRF-7, PRF-8 and PRF-63 passing. Run. Expected: FAIL.
2. Implement the row, the link parsing, the post-grant block and the status reset.
3. Run the three files. Expected: PASS.
4. Commit `feat(safety): grant the block permission from the ignore row`.

- [x] 2.9 Contact in Settings → About — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_settings_dialog.py tests/test_links.py passes

Covers: AVF-25 · Test: scenario-first

Files: modify src/chattersyn/config/links.py, src/chattersyn/ui/settings_dialog.py; test tests/test_settings_dialog.py

Interfaces:
- Produces: `links.SUPPORT_EMAIL = "support@redcyberdragon.net"` and
  `links.ISSUES = "https://github.com/smitht06/red-chattersyn/issues"`; the About page
  shows "Contact:" with a mailto link and "GitHub Issues".

1. Write `test_about_shows_contact_AVF_25`. Run. Expected: FAIL.
2. Add the constants and the line.
3. Run both files. Expected: PASS.
4. Commit `feat(about): contact details`.

## 3. YouTube in the App Store build

- [x] 3.1 The built-in key and the App Store pool — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_youtube_api.py tests/test_youtube_service.py tests/test_youtube_credentials.py tests/test_youtube_quota.py tests/test_edition.py passes

Covers: AVF-26, AVF-27, AVF-28, AVF-112, AVF-62, YQB-21, YQB-22, YQB-23, YQB-24, YQB-25 · Test: scenario-first

Files: modify src/chattersyn/edition.py, src/chattersyn/services/youtube/quota.py, src/chattersyn/services/youtube/api.py, src/chattersyn/services/youtube/service.py; test tests/test_youtube_api.py, tests/test_youtube_service.py, tests/test_edition.py

Interfaces:
- Produces: `edition.APP_STORE_YOUTUBE_KEY = ""` (set only by the App Store build's
  generated hook, task 7.1) and `edition.app_store_youtube_key() -> str` ("" unless
  `is_app_store()`); `Pool.APP_STORE = "app_store"`.
- Produces: `YouTubeApi(..., get_builtin_key: Callable[[], str | None] | None = None)`
  and `YouTubeApi.builtin_key_problem: str`; public REST reads try the own key (KEY),
  then the sign-in (SHARED), then the built-in key (APP_STORE); `read_pool()` follows the
  same order; `YouTubeService._grpc_metadata` keeps sign-in then own key, then the
  built-in key with Pool.APP_STORE; `can_read()` is true with a working built-in key.

1. Write `test_public_chat_with_builtin_key_AVF_26`, `test_own_client_signin_pays_AVF_27`,
   `test_other_builds_have_no_key_AVF_28` (the tab still says "Connect your Google account
   to see YouTube chat here."), `test_app_store_pool_runs_out_and_resets_AVF_112` and
   `test_own_key_pays_in_app_store_build_AVF_62`. Run. Expected: FAIL.
2. Implement the edition key, the pool and the credential order.
3. Run the five files. Expected: PASS (YQB-21 to YQB-25 unchanged).
4. Commit `feat(youtube): built-in key and App Store pool in the App Store build`.

- [x] 3.2 App Store pool texts, a failing built-in key, and own credentials ending the pause — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_quota_texts.py tests/test_main_window_quota.py tests/test_youtube_service.py tests/test_main_window_settings.py passes

Covers: AVF-59, AVF-60, AVF-61, AVF-124, AVF-125 · Test: scenario-first

Files: modify src/chattersyn/ui/quota_texts.py, src/chattersyn/services/youtube/service.py, src/chattersyn/ui/main_window.py; test tests/test_quota_texts.py, tests/test_main_window_quota.py, tests/test_youtube_service.py

Interfaces:
- Consumes: `Pool.APP_STORE`, `builtin_key_problem` (3.1)
- Produces: `quota_texts.app_store_row(resume_at: datetime) -> str` (the AVF-59 text with
  local HH:MM); the paused tab text "YouTube reading paused · add your own API key in
  Settings → Accounts"; `YouTubeService.api_key_problem()` returns "ChatterSyn's YouTube
  key isn't working — add your own API key to read YouTube chats" in the App Store build
  when the built-in key was rejected and there is no own key; `set_api_key()` and
  `sign_in_completed()` wake the paused or waiting watches at once.

1. Write `test_app_store_pool_row_AVF_59`, `test_own_key_during_pool_wait_AVF_60`,
   `test_builtin_key_rejected_AVF_61`, `test_own_key_after_key_failed_AVF_124` and
   `test_own_client_during_pool_wait_AVF_125`. Run. Expected: FAIL.
2. Implement the texts, the key-failure state and the wake-ups.
3. Run the four files. Expected: PASS.
4. Commit `feat(youtube): App Store pool texts and a failing built-in key`.

- [x] 3.3 Connect YouTube in the App Store build — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_main_window_youtube_appstore.py tests/test_welcome_panel.py tests/test_main_window_youtube_dashboard.py passes

Covers: AVF-29, AVF-30, AVF-31, AVF-74, MAS-65, AVF-75, PRF-21, PRF-22, AVF-85, AVF-123, YDB-22, YDB-23 · Test: scenario-first

Files: create src/chattersyn/ui/app_store_youtube_box.py; modify src/chattersyn/ui/main_window.py, src/chattersyn/ui/welcome_panel.py, src/chattersyn/ui/youtube_dashboard_controller.py; test tests/test_main_window_youtube_appstore.py (new), tests/test_welcome_panel.py, tests/test_main_window_youtube_dashboard.py

Interfaces:
- Consumes: `app_store_youtube_key()`, `can_read()` (3.1)
- Produces: `app_store_youtube_box.open_box(parent: QWidget, use_own_client:
  Callable[[], object]) -> QMessageBox` (opened with `open()`; the spec's text; buttons
  "Use Own Google Client…" and "Close"); in the App Store build with no own client,
  `MainWindow._connect_youtube()` opens it and returns False without opening a browser;
  `youtube_dashboard_controller._needs_connect` counts the built-in key as a key.

1. Write `test_connect_youtube_opens_box_AVF_29` (no `QDesktopServices.openUrl`; the box
   text has no "later" or "version"), `test_box_own_client_signs_in_AVF_30`,
   `test_saved_own_client_signs_in_AVF_31`, `test_welcome_connect_youtube_box_AVF_74`,
   `test_no_connect_google_status_AVF_75`, `test_dashboard_connect_opens_box_AVF_85` and
   `test_dashboard_reads_with_key_AVF_123`; keep PRF-21, PRF-22, YDB-22 and YDB-23 passing
   in the other builds. Run. Expected: FAIL.
2. Implement the box and route every Connect YouTube path through `_connect_youtube`.
3. Run the three files. Expected: PASS.
4. Commit `feat(youtube): the App Store YouTube box`.

- [x] 3.4 A built-in sign-in is forgotten in the App Store build — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_youtube_auth.py tests/test_youtube_service.py passes

Covers: AVF-32, AVF-33 · Test: scenario-first

Files: modify src/chattersyn/services/youtube/auth.py, src/chattersyn/services/youtube/service.py; test tests/test_youtube_auth.py, tests/test_youtube_service.py

Interfaces:
- Produces: `YouTubeAuth.forget_builtin_grant() -> bool` (deletes the stored token when
  its client id is the built-in client's; never contacts Google; True when it deleted
  one); `YouTubeService.start()` calls it first in the App Store build;
  `builtin_client_config()` returns None in the App Store build.

1. Write `test_builtin_grant_forgotten_quietly_AVF_32` (token gone, no request to
   REVOKE_URL, no row or dialog, public chat read with the built-in key) and
   `test_own_client_grant_kept_AVF_33`. Run. Expected: FAIL.
2. Implement.
3. Run both files. Expected: PASS.
4. Commit `feat(youtube): forget built-in sign-ins in the App Store build`.

- [x] 3.5 Own Google client: stop using it, a bad file, the App Store build — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_settings_dialog.py tests/test_youtube_auth.py tests/test_main_window_settings.py tests/test_youtube_credentials.py passes

Covers: AVF-67, AVF-68, AVF-69, AVF-70, GSI-2, GSI-3, AVF-58, GSI-4 · Test: scenario-first

Files: modify src/chattersyn/services/youtube/auth.py, src/chattersyn/ui/settings_dialog.py, src/chattersyn/ui/main_window.py; test tests/test_settings_dialog.py, tests/test_youtube_auth.py, tests/test_main_window_settings.py

Interfaces:
- Produces: `YouTubeAuth.has_own_client() -> bool`; `YouTubeAuth.clear_client_secrets()
  -> None` (deletes CLIENT_SECRETS_KEY and the token made with that client; nothing sent
  to Google); `set_client_secrets` raises YouTubeAuthError with "This file isn't a Google
  client_secrets.json file." or "This client_secrets.json file has no client ID or client
  secret.", shown in a `_warn` box; `SettingsDialog(..., has_own_client: bool,
  stop_using_own_client: Callable[[], None] | None)` shows "Stop Using Own Client" next
  to "Use Own Google Client…" only when `has_own_client`;
  `MainWindow._stop_using_own_client() -> None`.

1. Write `test_stop_using_own_client_AVF_67`, `test_stop_in_app_store_reads_with_key_AVF_68`,
   `test_no_stop_button_without_client_AVF_69` and `test_bad_client_file_box_AVF_70`; keep
   GSI-2, GSI-3 and AVF-58 (`test_own_key_replaces_builtin_key_AVF_58`) passing. Run.
   Expected: FAIL.
2. Implement.
3. Run the four files. Expected: PASS.
4. Commit `feat(youtube): stop using an own Google client; explain a bad client file`.

- [x] 3.6 Quota rows in the chat log and the send tooltip after signing in again — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_logger.py tests/test_main_window_quota.py passes

Covers: AVF-63, AVF-64, GSI-28, GSI-31, GSI-29, GSI-11, GSI-12, GSI-15, GSI-16 · Test: reproduce-first

Files: modify src/chattersyn/services/logger.py, src/chattersyn/ui/main_window.py; test tests/test_logger.py, tests/test_main_window_quota.py

Interfaces:
- Produces: `ChatLogger.log_row(msg: Message) -> None`: queues a message that never
  passed `bridge.message`, with the same file rules and the `logging.enabled` switch.

1. Write `test_quota_row_logged_AVF_64` and `test_tooltip_after_signing_in_again_AVF_63`
   (the tooltip reads "Shared YouTube quota used up — resumes at HH:MM"). Run.
   Expected: FAIL.
2. Log quota rows with `log_row` where they are added; recompute the send toggle's
   tooltip when a sign-in completes during a wait.
3. Run both files. Expected: PASS (the GSI scenarios unchanged).
4. Commit `fix(youtube): quota rows in chat logs; tooltip after signing in again`.

## 4. Terms agreement

- [x] 4.1 The terms window in the App Store build — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_terms_window.py tests/test_app.py passes

Covers: AVF-34, AVF-35, AVF-36, AVF-37, AVF-38, AVF-111 · Test: scenario-first

Files: create src/chattersyn/ui/terms_window.py; modify src/chattersyn/app.py; test tests/test_terms_window.py (new), tests/test_app.py

Interfaces:
- Produces: `TermsWindow(QDialog)` titled "Before you start", with the spec's text, the
  two Community Guidelines links and the buttons "Agree" and "Quit";
  `needs_agreement(settings: Settings) -> bool` (App Store build and `terms.agreed` not
  true); `async def ask(settings: Settings) -> bool` (shows the window with `show()`,
  awaits a future; Agree saves `"terms.agreed": True` and returns True; Quit or closing
  returns False); `app._main` awaits `ask` before creating `MainWindow` and returns
  without a window on False.

1. Write `test_window_text_AVF_111`, `test_first_start_shows_before_main_window_AVF_34`
   (a patched MainWindow records when it is built), `test_existing_tester_sees_it_AVF_35`,
   `test_quit_exits_without_window_AVF_36`, `test_agreed_once_AVF_37` and
   `test_other_builds_never_AVF_38`. Run. Expected: FAIL (ImportError).
2. Implement the window, `needs_agreement`, `ask` and the `_main` change.
3. Run both files. Expected: PASS.
4. Commit `feat(app-store): terms agreement before the main window`.

## 5. YouTube Dashboard

- [x] 5.1 Saves while hidden or signed out; save results follow their tab and stream — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_main_window_youtube_dashboard.py tests/test_youtube_section.py passes

Covers: AVF-76, AVF-77, AVF-78, AVF-79 · Test: reproduce-first

Files: modify src/chattersyn/ui/youtube_dashboard_controller.py, src/chattersyn/ui/dashboard/youtube_section.py; test tests/test_main_window_youtube_dashboard.py

Interfaces:
- Produces: `TabYouTube.save_error: str` (the error line belongs to its tab's record and
  shows when that tab is current, until its ✕); a finished save writes the saved title
  and category into every record whose video id is the saved one and clears their
  edited marks, whether or not the panel shows; a save refused for sign-in keeps the
  edits marked as edited.

1. Write `test_save_finishes_while_hidden_AVF_76`, `test_save_needs_signin_keeps_edits_AVF_77`,
   `test_error_stays_with_its_tab_AVF_78` and `test_second_tab_gets_new_title_AVF_79`. Run.
   Expected: FAIL.
2. Implement.
3. Run both files. Expected: PASS.
4. Commit `fix(dashboard): YouTube saves follow their tab and survive hiding`.

- [x] 5.2 Current values without a wait; no needless work — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_main_window_youtube_dashboard.py tests/test_youtube_section.py passes

Covers: AVF-80, AVF-81, AVF-82, AVF-83, AVF-84 · Test: reproduce-first

Files: modify src/chattersyn/ui/youtube_dashboard_controller.py, src/chattersyn/ui/dashboard/youtube_section.py; test tests/test_main_window_youtube_dashboard.py, tests/test_youtube_section.py

Interfaces:
- Produces: the record's category is cleared when the Stream tab's broadcast id changes;
  likes come with the first stats of a found stream; `YouTubeSection.set_categories`
  does nothing when the list is equal; the uptime timer stops when the panel hides and
  only a paint of a live stream while shown starts it;
  `youtube_dashboard_controller.on_tab_closed(win, tab_key: str) -> None` drops that
  tab's record (called where tabs close).

1. Write `test_new_broadcast_drops_old_category_AVF_80`, `test_likes_with_first_viewers_AVF_81`,
   `test_open_category_list_stays_AVF_82`, `test_uptime_stops_after_close_AVF_83` and
   `test_closed_tab_leaves_no_record_AVF_84`. Run. Expected: FAIL.
2. Implement.
3. Run both files. Expected: PASS.
4. Commit `fix(dashboard): current YouTube values and no needless rebuilds`.

## 6. EventSub, pins, the update check and local data

- [x] 6.1 EventSub connections close cleanly; retries start over — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_eventsub_client.py passes

Covers: AVF-97, AVF-98, AVF-99 · Test: reproduce-first

Files: modify src/chattersyn/services/twitch/eventsub.py; test tests/test_eventsub_client.py

Interfaces:
- Produces: after a session_reconnect, the old socket is closed once the new welcome
  arrives (and when the move fails); sockets open with `close_timeout=0` so stopping
  a silent connection drops it at once; `_reset_session` sets `_sync_attempt = 0`.

1. Write `test_server_move_closes_old_socket_AVF_97`, `test_stop_silent_socket_at_once_AVF_98`
   (stop returns within 1 s against a fake server that never answers the close) and
   `test_new_session_retries_after_5s_AVF_99`. Run. Expected: FAIL.
2. Implement.
3. Run the file. Expected: PASS.
4. Commit `fix(eventsub): close moved and silent sockets; reset retries per session`.

- [x] 6.2 EventSub rows don't break stacking or highlight while switched off — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_main_window_eventsub.py tests/test_main_window_moderation.py passes

Covers: AVF-100, AVF-101, TES-16, TES-17, TES-18, TES-19 · Test: reproduce-first

Files: modify src/chattersyn/ui/main_window.py, src/chattersyn/ui/eventsub_controller.py; test tests/test_main_window_eventsub.py

Interfaces:
- Consumes: `HighlightController.set_skip` (2.3)
- Produces: the "(N times)" window doesn't count EventSub rows; the highlight skip
  predicate also skips messages `eventsub_controller.shows_in_chat` turns off.

1. Write `test_follow_between_timeouts_stacks_AVF_100` and
   `test_switched_off_follow_no_highlight_AVF_101`; keep TES-16 to TES-19 passing. Run.
   Expected: FAIL.
2. Implement.
3. Run both files. Expected: PASS.
4. Commit `fix(eventsub): rows keep stacking; no highlights while switched off`.

- [x] 6.3 Pins on time; /unpin after a failed lookup; pin clicks stop at quit — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_main_window_pins.py tests/test_pin_banner.py tests/test_commands.py passes

Covers: AVF-102, AVF-103, AVF-104, PIN-13, PIN-14 · Test: reproduce-first

Files: modify src/chattersyn/ui/pin_controller.py, src/chattersyn/ui/pin_banner.py, src/chattersyn/ui/chat_view.py; test tests/test_main_window_pins.py, tests/test_pin_banner.py

Interfaces:
- Produces: the hovered row's pin icon is recomputed when its id changes; a tab's banner
  countdown stops when the tab closes; `/unpin` with no broadcaster id adds
  `failure_row("unpin", None)` instead of "There's no pinned message."; pin clicks run
  through `spawn`, so quitting stops them (PRF-42).

1. Write `test_own_message_pin_icon_at_once_AVF_102`, `test_closed_tab_countdown_stops_AVF_103`,
   `test_unpin_failed_lookup_AVF_104` and `test_pin_click_stopped_at_quit`; keep PIN-13
   and PIN-14 passing. Run. Expected: FAIL.
2. Implement.
3. Run the three files. Expected: PASS.
4. Commit `fix(pins): icon, countdown and /unpin lookups`.

- [x] 6.4 The daily update check after sleep — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_update_notice.py tests/test_updates.py passes

Covers: AVF-105, PRF-23, PRF-24, PRF-25, PRF-26, PRF-27 · Test: reproduce-first

Files: modify src/chattersyn/services/updates.py, src/chattersyn/ui/main_window.py; test tests/test_update_notice.py

Interfaces:
- Produces: `updates.WAKE_CHECK_SECONDS = 900`; `_update_loop` sleeps at most that long
  at a time and checks `updates.due` on the wall clock after each sleep.

1. Write `test_check_after_sleep_AVF_105` (a fake wall clock jumps 30 hours during one
   sleep that began 20 hours after the last check; assert a request within one wake
   interval). Run. Expected: FAIL (the loop waits about 4 more hours).
2. Implement.
3. Run both files. Expected: PASS (PRF-23 to PRF-27 unchanged).
4. Commit `fix(updates): run a check that came due during sleep`.

- [x] 6.5 Own messages in the chat log; an empty secrets.json — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_logger.py tests/test_secrets.py tests/test_send_coordinator.py passes

Covers: AVF-106, AVF-107, LD-5, LD-6 · Test: reproduce-first

Files: modify src/chattersyn/ui/main_window.py, src/chattersyn/config/secrets.py; test tests/test_logger.py, tests/test_secrets.py

Interfaces:
- Consumes: `ChatLogger.log_row` (3.6)
- Produces: each optimistic own row returned by `self._send.send(...)` is logged once with
  `log_row`, and a YouTube echo isn't logged again; `migrate_file_to_keyring` deletes a
  secrets.json that parses to an empty object.

1. Write `test_own_message_logged_once_AVF_106` and `test_empty_secrets_file_deleted_AVF_107`;
   keep LD-5 and LD-6 passing. Run. Expected: FAIL.
2. Implement.
3. Run the three files. Expected: PASS.
4. Commit `fix(local-data): log own messages; delete an empty secrets.json`.

## 7. CI and release scripts

- [x] 7.1 The built-in key comes from the GitHub secret — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_appstore_workflow.py tests/test_appstore_ci.py tests/test_appstore_bundle.py passes

Covers: AVF-39, AVF-40, AVF-41 · Test: scenario-first

Files: modify chattersyn.spec, scripts/appstore_bundle.py, scripts/appstore_ci.py, .github/workflows/build.yml; test tests/test_appstore_workflow.py, tests/test_appstore_ci.py, tests/test_appstore_bundle.py

Interfaces:
- Consumes: `edition.APP_STORE_YOUTUBE_KEY` (3.1)
- Produces: `appstore_bundle.youtube_key_hook(workpath: Path, key: str, *, app_store: bool)
  -> Path | None`: writes `<workpath>/rthook_appstore_youtube_key.py`, which sets
  `chattersyn.edition.APP_STORE_YOUTUBE_KEY`, and returns its path; None when not
  `app_store` or the key is empty. chattersyn.spec appends that path to `runtime_hooks`.
- Produces: `appstore_ci.py youtube-key --would-upload {yes,no}`: with
  APPSTORE_YOUTUBE_API_KEY empty it prints a `::notice` naming the secret, and exits 1 for
  `yes`, 0 for `no`; with it set, exits 0 without printing it.
- Produces in build.yml: "Build (App Store)" gets
  `CHATTERSYN_APPSTORE_YOUTUBE_KEY: ${{ secrets.APPSTORE_YOUTUBE_API_KEY }}`; a "Built-in
  YouTube key" step runs on every event after "Apple secrets" and before upload, with
  `--would-upload yes` only on a pushed tag whose Apple secrets are ready; no other job
  names the secret.

1. Write `test_hook_only_for_app_store` (Review Focus 1), `test_hook_sets_key`,
   `test_tag_without_key_fails_AVF_39`, `test_push_without_key_notice_AVF_40` and
   `test_only_app_store_job_has_key_AVF_41` (parses build.yml). Run. Expected: FAIL.
2. Implement the hook writer, the spec change, the command and the workflow steps.
3. Run the three files. Expected: PASS.
4. Commit `ci(app-store): add the built-in YouTube key from its secret`.

- [x] 7.2 Certificate retries, keychain cleanup, whole error lines, ignored signing files — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_mac_download_workflow.py tests/test_appstore_workflow.py tests/test_appstore_ci.py tests/test_sandbox_fix.py passes

Covers: AVF-108, AVF-109, AVF-110, AVF-42, AVF-43 · Test: scenario-first

Files: modify .github/workflows/build.yml, scripts/appstore_ci.py, .gitignore; test tests/test_mac_download_workflow.py, tests/test_appstore_workflow.py, tests/test_appstore_ci.py

Interfaces:
- Produces: every download of an Apple intermediate uses `curl -fsSL --retry 2
  --retry-all-errors`; a failed download of the older Developer ID intermediate prints a
  `::notice` and the step goes on; the G2 and WWDR G3 downloads still fail the step; each
  cleanup step (`if: always()`) deletes its keychain by its fixed `$RUNNER_TEMP` path;
  appstore_ci.py's `::error` line goes through the same escaping as `notice()`;
  .gitignore has `*.p12` and `*.provisionprofile`.

1. Write `test_intermediate_downloads_retry_AVF_108`, `test_older_intermediate_optional_AVF_109`,
   `test_cleanup_deletes_keychain_by_path_AVF_110`, `test_error_line_whole_AVF_42` and
   `test_signing_files_ignored_AVF_43` (`git check-ignore` on dist.p12 and
   ChatterSyn.provisionprofile in the repository root). Make
   `test_no_job_needs_app_store` read block-list `needs:` too. Run. Expected: FAIL.
2. Implement the workflow, script and .gitignore changes.
3. Run the four files. Expected: PASS.
4. Commit `ci: retry certificate downloads, always delete keychains, escape errors`.

- [x] 7.3 What's New leaves out other platforms — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_appstore_ci.py passes

Covers: AVF-57, AVF-126, MAS-28, MAS-29, MAS-30 · Test: scenario-first

Files: modify scripts/appstore_ci.py; test tests/test_appstore_ci.py

Interfaces:
- Produces: `whats_new(readme)` drops a line with a whole word written exactly
  "Homebrew", "Flatpak", "APT", "DMG", "Windows" or "Linux", or a word ending in ".deb".

1. Write `test_other_platforms_left_out_AVF_57` and `test_platform_words_only_as_written_AVF_126`.
   Run. Expected: FAIL.
2. Implement.
3. Run the file. Expected: PASS (MAS-28 to MAS-30 unchanged).
4. Commit `fix(app-store): What's New leaves out other platforms`.

- [x] 7.4 Listing push: answers as typed, progress, reasons, hiding first — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_appstore_listing_push.py passes

Covers: AVF-44, AVF-45, AVF-54, GSI-9, AVF-55, AVF-56, ALP-7, ALP-8, ALP-20, ALP-9, ALP-10 · Test: scenario-first

Files: modify scripts/appstore_listing.py; test tests/test_appstore_listing_push.py

Interfaces:
- Produces: `ask_private` asks only for the review account's user name and password and
  the screen-recording link, and keeps the password as typed; uploads and Apple's
  processing print a waiting line at least every 30 seconds; a FAILED screenshot with no
  errors prints "Apple couldn't process <name> and gave no reason."; error text goes
  through `hide()` before the 300-character cut; one table of placeholders replaces
  PLACEHOLDERS and NOTES_ANSWERS.

1. Write `test_waiting_line_every_30s_AVF_44`, `test_failed_without_reason_AVF_45`,
   `test_no_google_questions_AVF_54`, `test_password_as_typed_AVF_55` and
   `test_hidden_before_shortening_AVF_56`, plus the missing tests the review named: an
   upload refused with an HTTP error, and a FAILED screenshot found at preview time.
   Run. Expected: FAIL.
2. Implement.
3. Run the file. Expected: PASS (ALP-7 to ALP-10 and ALP-20 unchanged).
4. Commit `fix(listing-push): answers as typed, progress lines and reasons`.

## 8. App Store kit, docs and website

- [x] 8.1 The setup checklist — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_appstore_docs.py passes

Covers: MAS-36, ALP-19, AVF-46, MAS-37, GSI-33, AVF-47, GSI-5, AVF-48, GSI-6, MAS-38, MAS-39, AVF-49 · Test: scenario-first

Files: modify docs/app-store-setup.md; test tests/test_appstore_docs.py

Interfaces:
- Produces: a step after the Apple secrets for the App Store build's Google Cloud
  project, an API key restricted to the YouTube Data API and the secret
  APPSTORE_YOUTUBE_API_KEY; App Review steps with no Google account or review key and
  "the Twitch review account"; the first-submission step waits for a stable release with
  chat safety and the built-in key, not for Google or the relay; an upkeep step on asking
  Google for more quota for that project.

1. Write `test_builtin_key_step_AVF_46`, `test_no_google_account_for_review_AVF_47`,
   `test_first_submission_no_google_wait_AVF_48` and `test_more_quota_step_AVF_49`; update
   MAS-36, ALP-19, MAS-37, MAS-38 and MAS-39 to the modified texts. Run. Expected: FAIL.
2. Edit docs/app-store-setup.md.
3. Run the file. Expected: PASS.
4. Commit `docs(app-store): setup checklist for the view-only build`.

- [x] 8.2 The listing text and review notes — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_appstore_listing.py tests/test_appstore_listing_push.py passes

Covers: MAS-52, MAS-54, MAS-55, MAS-56, AVF-51, MAS-57, AVF-52, GSI-8, AVF-53, MAS-58, ALP-11, ALP-12, ALP-21 · Test: scenario-first

Files: modify packaging/appstore/listing.toml, packaging/appstore/review-notes.md, scripts/appstore_listing.py; test tests/test_appstore_listing.py, tests/test_appstore_listing_push.py

Interfaces:
- Produces: the description's YouTube lines as the spec words them (no shared-limit
  paragraph about ChatterSyn's sign-in); review notes with the YOUTUBE section, the
  chat-safety locations, the read-write reason, and only the "<screen recording link>"
  placeholder; the 24/7 live stream they name (OQ2) is chosen with the developer and
  checked live before the listing push.

1. Write `test_youtube_lines_need_own_client_AVF_51`, `test_review_notes_youtube_AVF_52` and
   `test_review_notes_chat_safety_AVF_53`; update MAS-52 and MAS-54 to MAS-58, ALP-11,
   ALP-12 and ALP-21 to the modified texts. Run. Expected: FAIL.
2. Edit the kit and the script's placeholder handling.
3. Run both files. Expected: PASS (both texts under 4,000 characters).
4. Commit `docs(app-store): listing and review notes for the view-only build`.

- [x] 8.3 Screenshots without a YouTube sign-in or an in-window menu bar — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_appstore_listing.py tests/test_screenshot_script.py passes

Covers: MAS-51, AVF-50 · Test: scenario-first

Files: modify scripts/screenshot.py, packaging/appstore/screenshots/1-chat.png, packaging/appstore/screenshots/2-dashboard.png, packaging/appstore/screenshots/3-tabs.png; test tests/test_screenshot_script.py (new)

Interfaces:
- Produces: `screenshot.py --app-store` turns the App Store edition on with a dummy
  built-in key (so no YouTube sign-in prompt shows) and hides the in-window menu bar;
  the docstring's store-shot loop passes `--app-store`.

1. Write `test_store_scene_hides_menu_bar_AVF_50` (the scene setup function leaves
   `window.menuBar().isVisible()` False and no tab shows "Connect your Google account")
   and keep MAS-51. Run. Expected: FAIL.
2. Implement the flag; re-shoot the three PNGs with the docstring's loop.
3. Run both files. Expected: PASS (three 2880×1800 files). Look at each PNG.
4. Commit `docs(app-store): re-shot screenshots`.

- [x] 8.4 Website, privacy policy and issue forms — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_public_docs.py passes

Covers: AVF-93, AVF-94, MAS-71, AVF-95, PRF-58, PRF-59, DMG-24, AVF-96 · Test: scenario-first

Files: modify site/index.html, site/privacy.html, .github/ISSUE_TEMPLATE/ (the bug form); test tests/test_public_docs.py

Interfaces:
- Produces: support@redcyberdragon.net and a GitHub Issues link on the home and privacy
  pages; a chat-safety section in the privacy policy; its App Store section says the
  App Store version reads public YouTube with its own API key and uses neither the
  sign-in nor the relay; a new "Last updated" date; "Mac App Store" among the bug form's
  install methods.

1. Write `test_contact_on_site_AVF_93`, `test_policy_chat_safety_AVF_94`,
   `test_policy_app_store_youtube_AVF_95` and `test_bug_form_mac_app_store_AVF_96`; update
   MAS-71, PRF-58, PRF-59 and DMG-24 where their texts changed. Run. Expected: FAIL.
2. Edit the pages and the form.
3. Run the file. Expected: PASS.
4. Commit `docs(site): contact, chat safety and the App Store version`.

- [x] 8.5 Release skills and a stale docstring — verify: uv run ruff check src/ tests/ scripts/ passes

Covers: — · Test: none: prose in two skills and a docstring; no behaviour to test

Files: modify .claude/skills/release/SKILL.md, .claude/skills/prerelease/SKILL.md, src/chattersyn/ui/dashboard_controller.py

Interfaces:
- Produces: the release skill's Submit for Review paragraph waits for this release (chat
  safety and the built-in key) and the setup checklist, not for Google's verification or
  the relay (D2); the dashboard_controller module docstring describes what it does now.

1. Edit the two skills and the docstring.
2. Run `uv run ruff check src/ tests/ scripts/`. Expected: PASS.
3. Commit `docs: release skills' Submit for Review reminder; dashboard docstring`.

## 9. Test debt and code structure

- [x] 9.1 Tests the reviews found missing — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_youtube_service.py tests/test_youtube_quota.py tests/test_youtube_credentials.py passes

Covers: — · Test: characterization

Files: test tests/test_youtube_service.py, tests/test_youtube_quota.py, tests/test_youtube_credentials.py

Interfaces:
- Produces: tests only.

1. Write `test_unreadable_grant_at_sign_in_completed`, `test_no_runout_time_then_signin`,
   `test_signin_when_pool_not_used_up_changes_nothing` and
   `test_reloaded_own_client_grant_renews_at_google`, pinning what the code does today.
   Run. Expected: PASS (a failure is a bug: rule on it in the ledger, then fix it
   reproduce-first).
2. Commit `test(youtube): cover the gaps the sign-in review found`.

- [x] 9.2 Flaky tests and test noise — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q passes

Covers: — · Test: reproduce-first

Files: test tests/test_twitch_service.py, tests/test_main_window_streams.py, tests/conftest.py and the tests found in step 1

Interfaces:
- Produces: a conftest fixture that disconnects `bridge` slots a test connects.

1. Run `tests/test_twitch_service.py -k TSR` and `tests/test_main_window_streams.py -k
   helix_streams_live` 30 times each; grep the suite's output for "Task exception was
   never retrieved"; grep tests for `bridge.` signals connected to a lambda without a
   disconnect. Expected: the failing runs and the noisy tests are named.
2. Fix each cause in the test (shared state, unawaited tasks, the never-disconnected
   lambda through the new fixture). A flake that doesn't reproduce in 30 runs gets a
   ledger ruling and stays.
3. Run the whole suite twice. Expected: PASS, no "Task exception was never retrieved".
4. Commit `test: fix flaky tests and leaked tasks`.

- [x] 9.3 Untangle the three import cycles — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q passes

Covers: — · Test: characterization

Files: create src/chattersyn/services/feed_text.py; modify src/chattersyn/services/twitch/dashboard.py, src/chattersyn/ui/dashboard_controller.py, src/chattersyn/ui/youtube_dashboard_controller.py, src/chattersyn/ui/dashboard_actions.py; test tests/test_import_cycles.py (new)

Interfaces:
- Produces: `feed_text` moves from services/youtube/dashboard.py to
  services/feed_text.py (which imports only models), so services/twitch/dashboard.py no
  longer pulls in the YouTube service; the three dashboard controllers stop importing
  each other in a circle: what they share moves into a module they all import, and no
  function-level import remains to dodge a cycle.
- Produces: `test_no_import_cycles` (reads imports with `ast`, top level and inside
  functions): services.twitch.dashboard doesn't reach services.youtube.service, and
  ui.dashboard_controller, ui.youtube_dashboard_controller and ui.dashboard_actions form
  no cycle.

1. Write `test_no_import_cycles`. Run it. Expected: FAIL naming the three problems.
2. Run the whole suite. Expected: PASS (the characterization baseline).
3. Move the code as above.
4. Run the whole suite and the new test. Expected: PASS.
5. Commit `refactor: untangle the dashboard import cycles`.

- [x] 9.4 Split main_window.py — verify: env QT_QPA_PLATFORM=offscreen uv run pytest -q passes

Covers: — · Test: characterization

Files: create src/chattersyn/ui/bridge_router.py, src/chattersyn/ui/moderation_controller.py, src/chattersyn/ui/account_controller.py, src/chattersyn/ui/overlay_controller.py; modify src/chattersyn/ui/main_window.py

Interfaces:
- Produces: main_window.py's "bridge routing", "moderation rights", "YouTube account" plus
  "Twitch account", and "OBS browser source" sections move to those four modules as
  functions taking `win`; MainWindow keeps one-line methods only where tests or Qt
  connections call them by name.

1. Run the whole suite. Expected: PASS (the characterization baseline).
2. Move one section at a time, running the suite after each move. Expected: PASS each time.
3. Commit `refactor: split main_window.py into controllers`.
