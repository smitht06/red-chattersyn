# app-store-google-signin — plan

## Goal

The Mac App Store build signs in to YouTube with ChatterSyn's built-in Google client.
The quota texts say when it is the shared built-in quota that ran out. The developer
gets the documents, App Store kit and listing push changes needed for Google's
verification, the quota extension and App Review.

## Architecture

`builtin_client_config()` loses its App Store gate. Every Connect YouTube in the App
Store build then signs in with the built-in client through the relay, and the App Store
YouTube message (ui/app_store_youtube.py) is deleted.

The YouTube service:
- records which Google client each shared-pool run-out belongs to;
- reports it on its quota events (`shared_limit`);
- ends a shared wait when a sign-in completes with a different client.

The main window owns every quota text and row (new ui/quota_texts.py), with one row per
tab per run-out. The shared-limit row links to Settings → Accounts through the existing
`chattersyn:` link path. The Dashboard takes its "shared" texts from the same flag.

The rest is:
- the documents;
- the App Store kit;
- two more private answers in the listing push;
- a 120×120 consent-screen logo rendered by replace_logo.py.

**Spec:** openspec/changes/app-store-google-signin/specs/ (app-store, first-run,
youtube-quota, youtube-dashboard, public-docs, google-verification); decisions in
openspec/changes/app-store-google-signin/design.md.

## Global Constraints

- All work happens on the branch `app-store-google-signin`. It reaches main only after
  v0.10.17 is tagged (D2), because a release squashes every local main commit and
  `scripts/release.sh` stages untracked files with `git add -A`.
- Execution commits each task locally on that branch, since review ranges are cut from
  commits. Never push. Never add a Co-Authored-By trailer (CLAUDE.md). Commits keep the
  configured git identity.
- No secret, password, API key, token or real email address goes in any committed file:
  the repository is public. Tests keep using example.com addresses. The public OAuth
  client ID may be written out.
- Texts are exactly the spec's: "·" (U+00B7) in tab statuses and chat rows, "—" (U+2014)
  in tooltips and refusals, "→" in "Settings → Accounts", "…" in menu names.
- A task is done only when `env -u VIRTUAL_ENV QT_QPA_PLATFORM=offscreen uv run pytest -q`
  and `env -u VIRTUAL_ENV uv run ruff check src/ tests/ scripts/` pass. CI runs Qt
  offscreen on an 800×800 screen.
- Each new test names the scenario it pins in its docstring (`"""GSI-11."""`). Tests
  that check a local resume time pin TZ as tests/test_main_window_quota.py does
  (`@in_berlin`, 09:05).
- Network and Keychain commands run unsandboxed. After any sandboxed session, run
  `chflags -R nohidden .venv` and then `uv run chattersyn --help` unsandboxed.
- No new dependency.

## Review Focus

1. Recording a run-out's client runs inside `QuotaTracker.mark_exhausted`, often inside
   `YouTubeApi._parse`, so it must never raise. When the client lookup fails, no client
   is recorded and the run-out counts as an own client's. Task 2.1 pins this with an
   `auth.client_id` that raises.
2. Ending a shared wait early must stop the shared pool's reset timer. Otherwise a
   stale timer could announce a second reset or end a later run-out. Task 2.1 pins
   that the timer is gone, that only one reset is announced, and that a later run-out
   keeps its own state.
3. A tab can learn of one run-out several times: from the pool state, from its own wait,
   or from a new watch after Change channel. It still gets one row, and a row is due
   again only after QuotaPoolState(pool, None). Task 3.1 pins both.
4. The shared-limit row's link must be drawn as a link, not only stored in the model
   (AGENTS.md: a model-only test once missed an undrawn link). Task 3.2 lays the row out
   through the chat view's delegate.
5. The listing push never writes review notes with a placeholder left in them: it fills
   all four notes answers or writes none. Task 5.2 pins this with three answers of four.

## 1. Built-in Google sign-in in the App Store build

- [x] 1.1 Every Connect YouTube signs in with the built-in client; the App Store YouTube message goes — verify: QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_youtube_auth.py tests/test_youtube_service.py tests/test_main_window_settings.py tests/test_welcome_panel.py tests/test_appstore_bundle.py tests/test_appstore_smoke.py passes

Covers: GSI-1, GSI-2, GSI-3, GSI-4, MAS-65, PRF-21, MAS-4, MAS-5, MAS-6 · Test: scenario-first

Files: modify src/chattersyn/services/youtube/auth.py, src/chattersyn/ui/main_window.py;
delete src/chattersyn/ui/app_store_youtube.py; tests tests/test_youtube_auth.py,
tests/test_youtube_service.py, tests/test_main_window_settings.py,
tests/test_welcome_panel.py

Interfaces:
- Produces: `builtin_client_config()` returns the built-in client (token_uri
  `RELAY_TOKEN_URI`) in every build. It returns None only while `BUILTIN_CLIENT_ID` is
  empty.

1. Set up the branch with `git switch -c app-store-google-signin`. Commit the change's
   artifacts there as `docs(grillspec): app-store-google-signin design, spec and plan`:
   openspec/changes/app-store-google-signin/,
   .grillspec/changes/app-store-google-signin.toml and AGENTS.md. A v0.10.17 release
   from main then can't sweep them in. Expected: `git status --short` prints nothing.
2. Write the tests.
   - tests/test_youtube_auth.py:
     - Replace `test_app_store_has_no_builtin_client` with
       `test_app_store_has_the_builtin_client` (GSI-4). With `app_store` and
       `builtin_client`, builtin_client_config() has token_uri RELAY_TOKEN_URI and
       client_secret RELAY_CLIENT_SECRET, and a new YouTubeAuth is configured() and
       uses_builtin_client().
     - Add `test_app_store_builtin_sign_in_uses_the_relay` (GSI-4). Run the loopback
       sign-in of test_app_store_own_client_skips_the_relay without an own client. The
       flow's config is the built-in client's, and the saved token's token_uri is
       RELAY_TOKEN_URI, which its renewals use.
     - Give `test_app_store_own_client_skips_the_relay` the docstring "GSI-2.". Assert
       that a second begin_flow (a later Connect YouTube) still uses CLIENT_SECRETS.
   - tests/test_youtube_service.py `test_app_store_reads_public_chats_with_the_key`
     (GSI-3): with `app_store` and service(api_key="K"), a channel watch's first REST
     check sends key=K and no authorization header. Use the pattern of
     test_key_entered_during_a_shared_wait_checks_with_it_at_once.
   - tests/test_main_window_settings.py:
     - Delete the App Store message tests: test_app_store_without_client_shows_message,
       test_app_store_every_entry_point_shows_message,
       test_app_store_closed_message_keeps_settings_status,
       test_app_store_message_button_opens_picker,
       test_app_store_with_saved_client_signs_in, test_app_store_message_box and
       test_app_store_message_answer. Also delete APP_STORE_MESSAGE and `_prepare`'s
       `answer` parameter.
     - Add `test_app_store_every_entry_point_signs_in` (GSI-1). Set up `app_store`,
       `win._youtube` holding a real `YouTubeAuth(None, _FakeSecrets())`,
       `_run_youtube_auth` faked to record its path, and `QMessageBox.exec` patched to
       record a box and return. Each of File → "Connect YouTube Account…", the
       Dashboard's connect_clicked and SettingsDialog._on_connect_youtube records
       ("sign in", None), and no box is recorded.
   - tests/test_welcome_panel.py: replace
     `test_app_store_welcome_connect_youtube_shows_message` with
     `test_app_store_welcome_connect_youtube_signs_in` (MAS-65), built the same way. The
     welcome panel's "Connect YouTube" records ("sign in", None) and no box.

   Run them. Expected:
   - FAIL: the GSI-1, MAS-65 and both GSI-4 tests. The App Store build has no built-in
     client yet, so a box is recorded instead of the sign-in.
   - PASS: the GSI-2 and GSI-3 tests, which already work.
3. In builtin_client_config(), drop the `edition.is_app_store()` condition and the
   docstring's App Store sentence. Remove auth.py's `edition` import, which is now
   unused.
4. In `MainWindow._connect_youtube()`, drop the App Store branch and its comment, so a
   missing client goes straight to `_use_own_youtube_client()`. Remove the
   `app_store_youtube` import and delete src/chattersyn/ui/app_store_youtube.py.
5. Run the verify command, the full suite and ruff. Expected: PASS, and
   `grep -rn app_store_youtube src tests` finds nothing. test_panel_buttons (PRF-21)
   and the App Store bundle and smoke tests (MAS-4, MAS-5, MAS-6) still pass.

## 2. Shared-quota run-outs in the YouTube service

- [x] 2.1 A run-out remembers its Google client; a sign-in with another client ends the wait — verify: QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_youtube_quota.py tests/test_youtube_auth.py tests/test_youtube_service.py tests/test_main_window_settings.py passes

Covers: GSI-32, GSI-28, GSI-31, GSI-29, GSI-10, YQB-28, YQB-27, YQB-46, YQB-56, YQB-47, YQB-30 · Test: scenario-first

Files: modify src/chattersyn/services/youtube/quota.py,
src/chattersyn/services/youtube/auth.py, src/chattersyn/services/youtube/service.py,
src/chattersyn/ui/main_window.py; tests tests/test_youtube_quota.py,
tests/test_youtube_auth.py, tests/test_youtube_service.py,
tests/test_main_window_settings.py

Interfaces:
- Consumes: builtin_client_config() (1.1).
- Produces in auth.py:
  - `YouTubeAuth.client_id(self) -> str | None`: the loaded client's client_id, own or
    built-in; None without a client.
  - `is_builtin_client_id(client_id: str | None) -> bool`: reads `BUILTIN_CLIENT_ID` at
    call time, and is False while it is empty.
- Produces in quota.py: `QuotaTracker.clear(self, pool: Pool) -> None`. The pool's
  estimate goes back to 0 and the pool is no longer used up. The next mark_exhausted
  calls on_exhausted again.
- Produces in service.py:
  - `YoutubeState.quota_pool: Pool | None = None` and
    `YoutubeState.shared_limit: bool = False`, set on QUOTA_EXHAUSTED states: the pool
    the tab waits for, and whether the wait is a shared-pool run-out under the
    built-in client;
  - `QuotaPoolState.shared_limit: bool = False`: True only on a shared-pool run-out
    under the built-in client;
  - `YouTubeService.shared_limit_reached(self) -> bool`: the shared pool is used up and
    its run-out belongs to the built-in client;
  - `YouTubeService.sign_in_completed(self) -> None`: called after every completed
    Google sign-in.
- The service no longer emits a chat row for a quota wait. The main window adds every
  quota row (3.1).

1. Write the tests.
   - tests/test_youtube_quota.py `test_clear_resets_the_pool`: after charges and
     mark_exhausted(SHARED), clear(SHARED) leaves the pool not exhausted, with used_in 0
     and resume_at None. The KEY pool is untouched, and a new mark_exhausted calls
     on_exhausted again.
   - tests/test_youtube_auth.py:
     - `test_client_id_names_the_loaded_client`: the built-in client gives the built-in
       id; after set_client_secrets(CLIENT_SECRETS) it gives that client's id; with no
       client it gives None.
     - `test_is_builtin_client_id`: True for BUILTIN_CLIENT_ID; False for another id,
       for None, and for any id while BUILTIN_CLIENT_ID is empty.
   - tests/test_youtube_service.py. The fixture's store has no own client, so a run-out
     belongs to the built-in client.
     - Extend test_yqb28_quota_used_up_during_a_check_waits_for_the_reset (YQB-28). The
       wait's state has quota_pool SHARED and shared_limit True, the pool state has
       shared_limit True, and no system row is emitted.
     - `test_gsi32_run_out_keeps_its_client`. After the run-out, call
       set_client_secrets(an own client) and complete no sign-in.
       shared_limit_reached() stays True, and a watch opened now gets a wait state with
       shared_limit True.
     - `test_own_client_run_out_is_not_the_shared_limit` (GSI-10). An own client is
       saved before the run-out. The wait and pool states have shared_limit False, and
       shared_limit_reached() is False.
     - `test_gsi28_sign_in_with_another_client_ends_the_wait`. A watch waits for the
       shared pool. Call set_client_secrets(an own client), then sign_in_completed().
       Assert:
       - exactly one QuotaPoolState(SHARED, None);
       - the pool is not used up and used_in(SHARED) is 0;
       - the watch checks before the old resume time;
       - Pool.SHARED is not in svc._pool_timers;
       - a run-out marked afterwards emits its own state, with shared_limit False.
     - `test_gsi31_sign_in_with_the_same_client_keeps_the_wait`. Call
       sign_in_completed() with the built-in client still loaded. The pool is still
       used up, no (SHARED, None) state is emitted, and the watch's next due time is
       still the resume time.
     - `test_run_out_with_a_failing_client_lookup` (Review Focus 1). With an
       auth.client_id that raises, mark_exhausted returns normally and the pool state
       has shared_limit False.
     - Add "GSI-29" to the docstring of
       test_key_entered_during_a_shared_wait_checks_with_it_at_once. Reads move to the
       key at once and no reset is announced, so the send toggles stay off.
   - tests/test_main_window_settings.py `test_completed_sign_in_tells_the_youtube_service`
     (GSI-28). Run `_run_youtube_auth(None)` with a fake auth and with
     `QDesktopServices.openUrl` patched, so no browser opens. A completed sign-in calls
     `sign_in_completed()` once, after auth_state "connected". A sign-in that fails or
     times out doesn't call it.

   Run them. Expected:
   - FAIL: AttributeError on clear, client_id, is_builtin_client_id, sign_in_completed
     and quota_pool; test_yqb28 still sees the service's row.
   - PASS: the GSI-29 test.
2. In quota.py, add `clear`. In auth.py, add `client_id` and `is_builtin_client_id`.
3. In service.py:
   - In `_on_pool_exhausted`, for the shared pool, record `auth.client_id()` as the
     run-out's client. If the lookup raises, log it and record None. Emit QuotaPoolState
     with `shared_limit=is_builtin_client_id(<recorded client>)`.
   - Add `shared_limit_reached()`.
   - In `_quota_wait`, emit the wait state with `quota_pool=pool` and
     `shared_limit=pool is Pool.SHARED and self.shared_limit_reached()`, and drop the
     `_system_row` call.
4. Add `sign_in_completed()`. When the shared pool is used up and `auth.client_id()`
   differs from the run-out's client, it ends the wait:
   - clear the pool in the tracker;
   - stop and drop its reset timer;
   - forget its announced resume time and its client;
   - wake every watch;
   - emit QuotaPoolState(SHARED, None).

   `_quota_wait` then resets the watch as after a reset, and its `_pool_resumed` call
   announces nothing more.
5. In main_window `_run_youtube_auth`, call `self._youtube.sign_in_completed()` right
   after emitting auth_state "connected".
6. Run the verify command, the full suite and ruff. Expected: PASS. The existing
   YQB-27, YQB-46, YQB-56, YQB-47 and YQB-30 tests pass unchanged.

## 3. Quota texts and rows in the main window

- [x] 3.1 "Shared" texts and one quota row per tab per run-out — verify: QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_main_window_quota.py tests/test_quota_texts.py passes

Covers: GSI-10, GSI-11, GSI-13, GSI-14, GSI-15, GSI-16, YQB-28, YQB-49, YQB-57, YQB-48 · Test: scenario-first

Files: create src/chattersyn/ui/quota_texts.py, tests/test_quota_texts.py; modify
src/chattersyn/ui/main_window.py; tests tests/test_main_window_quota.py

Interfaces:
- Consumes: YoutubeState.quota_pool, YoutubeState.shared_limit and
  QuotaPoolState.shared_limit (2.1).
- Produces in ui/quota_texts.py, where `when` is the local "HH:MM" from main_window's
  `_format_resume`:
  - `SETTINGS_ACCOUNTS_LINK = "chattersyn:settings-accounts"`;
  - `status_text(when: str, *, shared: bool) -> str`: "Shared YouTube quota used up ·
    resumes at {when}", or "YouTube quota used up · resumes at {when}" when not shared;
  - `block_reason(when: str, *, shared: bool) -> str`: the same texts with
    " — resumes at ";
  - `quota_row(channel: str, when: str, *, shared_limit: bool, watch_key: str) -> Message`:
    a YouTube system row with extra {"watch_key": watch_key}. With shared_limit, its
    text is the spec's shared-limit row, and its runs are that text up to and including
    "avoids it: ", then TextRun("Settings → Accounts", link=SETTINGS_ACCOUNTS_LINK).
    Without shared_limit, its text is status_text(when, shared=False), with no link.
- Produces in main_window:
  - `self._shared_pool_limit: bool`: the current shared-pool run-out belongs to the
    built-in client;
  - `_add_quota_row(self, tab: Tab, pool: Pool | None, resume_at: dt.datetime, shared_limit: bool) -> None`:
    adds at most one row per tab per pool until that pool's QuotaPoolState(pool, None).

1. Write the tests.
   - tests/test_quota_texts.py `test_texts` (GSI-11, GSI-10, GSI-16): the four strings
     with when="09:05", and both rows' plain text and runs, written out in full as the
     spec gives them.
   - tests/test_main_window_quota.py, with RESUME_LOCAL "09:05":
     - Update test_quota_exhausted_status_shows_resume_time (YQB-28). The state carries
       quota_pool SHARED and shared_limit True, and the status is "Shared YouTube quota
       used up · resumes at 09:05".
     - Update test_shared_pool_blocks_toggle_with_resume_tooltip (YQB-28) and
       test_youtube_only_send_while_waiting_is_refused (YQB-49) to use
       QuotaPoolState(SHARED, RESUME, shared_limit=True). The tooltip and the refusal
       read "Shared YouTube quota used up — resumes at 09:05".
     - `test_gsi10_own_client_texts`. Send QuotaPoolState(SHARED, RESUME) and a wait
       state with shared_limit False. Then:
       - the status is "YouTube quota used up · resumes at 09:05";
       - the tooltip and the refusal are "YouTube quota used up — resumes at 09:05";
       - the chat's only quota row is "YouTube quota used up · resumes at 09:05", with
         no link.
     - `test_gsi11_shared_limit_row`. Send the pool state, then the tab's wait state. The
       chat has one row: the shared-limit text with 09:05, ending in the
       "Settings → Accounts" link run.
     - `test_gsi13_one_row_per_run_out`. Two YouTube tabs get the pool state, then two
       wait states each: one row per tab. After QuotaPoolState(SHARED, None) and a new
       run-out, each tab gets a second row.
     - `test_gsi14_tab_opened_during_the_wait`. After the pool state,
       add_tab("late", "@late") shows the shared-limit row once, and
       add_tab("x", None) shows none.
     - `test_gsi15_key_reading_tab_gets_the_row`. A LIVE YouTube tab gets the pool
       state, then a LIVE state. It shows one shared-limit row, its status still starts
       "Chan · 7 viewers", and its tooltip is "Shared YouTube quota used up — resumes at
       09:05".
     - `test_gsi16_key_pool_row`. Send QuotaPoolState(KEY, RESUME) and a wait state for
       the KEY pool. The chat shows one row, "YouTube quota used up · resumes at 09:05",
       and no shared-limit row.

   Run them. Expected: FAIL (ModuleNotFoundError for quota_texts, and the old texts).
2. Create ui/quota_texts.py with those names and the spec's texts.
3. In main_window:
   - The QUOTA_EXHAUSTED branch sets the status from
     status_text(…, shared=event.shared_limit), and calls `_add_quota_row` when
     resume_at is set.
   - `_quota_block_reason()` uses block_reason(…, shared=self._shared_pool_limit).
   - `_on_quota_pool_state`:
     - on resume_at None, for either pool, forget that pool's rows in every tab;
     - for the shared pool, also store resume_at and shared_limit;
     - when a shared-limit run-out arrives, add the row to every tab with a
       youtube_target.
   - `add_tab`: while a shared-limit run-out waits, add the row to a new tab whose
     `youtube_target` argument is set.
4. Run the verify command, the full suite and ruff. Expected: PASS.
   test_live_event_keeps_toggle_blocked_while_shared_out (YQB-57) and
   test_dual_send_while_waiting_goes_to_twitch_only (YQB-48) pass unchanged.

- [x] 3.2 The row's Settings → Accounts link opens Settings on its Accounts page — verify: QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_main_window_quota.py tests/test_settings_dialog.py passes

Covers: GSI-12 · Test: scenario-first

Files: modify src/chattersyn/ui/settings_dialog.py, src/chattersyn/ui/main_window.py;
tests tests/test_main_window_quota.py

Interfaces:
- Consumes: SETTINGS_ACCOUNTS_LINK and quota_row (3.1).
- Produces:
  - `SettingsDialog.show_page(self, title: str) -> None`: selects the page with that
    title in the list; an unknown title changes nothing;
  - `MainWindow._open_settings(self, page: str | None = None) -> None`.

1. Write the tests in tests/test_main_window_quota.py.
   - `test_gsi12_link_opens_settings_on_accounts`. Patch SettingsDialog.exec to record
     the selected page's title and return Rejected. Then
     `win._on_internal_link(tab, SETTINGS_ACCOUNTS_LINK)` records "Accounts", and
     `win._open_settings()` records "General".
   - `test_gsi12_shared_limit_link_is_drawn`. Lay out quota_row(…, shared_limit=True)
     through ChatView's delegate, as test_grant_link_is_drawn_and_clickable does. It
     has exactly one anchor, ("Settings → Accounts", SETTINGS_ACCOUNTS_LINK), and its
     document text equals msg.plain.

   Run them. Expected: FAIL (the link is ignored, and there is no show_page).
2. Add show_page. `_open_settings(page)` calls it before exec(). `_on_internal_link`
   calls `self._open_settings("Accounts")` for SETTINGS_ACCOUNTS_LINK before it looks
   for a grant link. The click comes from a Qt signal, outside any asyncio task, so the
   qasync gotcha about exec() inside a task doesn't apply.
3. Run the verify command, the full suite and ruff. Expected: PASS.

## 4. Dashboard texts

- [x] 4.1 "Shared" in the Dashboard's YouTube section — verify: QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_youtube_dashboard.py tests/test_main_window_youtube_dashboard.py passes

Covers: GSI-17, GSI-18, YDB-21, YDB-38, YDB-19, YDB-20, YDB-36, YDB-37 · Test: scenario-first

Files: modify src/chattersyn/services/youtube/dashboard.py,
src/chattersyn/ui/youtube_dashboard_controller.py; tests tests/test_youtube_dashboard.py,
tests/test_main_window_youtube_dashboard.py

Interfaces:
- Consumes: YoutubeState.shared_limit and YouTubeService.shared_limit_reached() (2.1).
- Produces: `state_text(state, *, scheduled: str = "", resume: str = "", shared: bool = False) -> str`,
  which gives "Waiting for shared YouTube quota until {resume}" for QUOTA_EXHAUSTED
  when shared.

1. Write the tests.
   - tests/test_youtube_dashboard.py test_state_texts: add the row (QUOTA_EXHAUSTED,
     resume "09:05", shared True) → "Waiting for shared YouTube quota until 09:05"
     (GSI-17). The YDB-21 row stays.
   - tests/test_main_window_youtube_dashboard.py:
     - test_scheduled_offline_quota_texts sends its wait state for the KEY pool (YDB-21,
       text unchanged).
     - New `test_shared_quota_wait_text` (GSI-17): a wait state with quota_pool SHARED
       and shared_limit True shows `Waiting for shared YouTube quota until <local>`.
     - The fake YouTube service gets a `shared_builtin` attribute (default True) and
       `shared_limit_reached()`, which is True while Pool.SHARED is in used_up and
       shared_builtin is set.
     - test_quota_used_up_blocks_save (YDB-38) expects
       `Shared YouTube quota used up until <local>.`.
     - New `test_own_client_quota_used_up_blocks_save` (GSI-18): with shared_builtin
       False, nothing is sent and the status is `YouTube quota used up until <local>.`.

   Run them. Expected: FAIL.
2. In dashboard.py, add the `shared` parameter. In youtube_dashboard_controller.py:
   - the record keeps a `shared_limit` field from each QUOTA_EXHAUSTED state and passes
     it to state_text;
   - the save's used-up error is "Shared YouTube quota used up until {time}." when
     `youtube.shared_limit_reached()`, and "YouTube quota used up until {time}."
     otherwise.
3. Run the verify command, the full suite and ruff. Expected: PASS. The YDB-19, YDB-20,
   YDB-36 and YDB-37 tests pass unchanged.

## 5. App Store kit, listing push, checklist and privacy policy

- [x] 5.1 The listing's YouTube sentence and the review notes — verify: QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_appstore_listing.py passes

Covers: MAS-55, MAS-57, GSI-8, MAS-58, MAS-54, MAS-56 · Test: scenario-first

Files: modify packaging/appstore/listing.toml, packaging/appstore/review-notes.md,
packaging/appstore/README.md; tests tests/test_appstore_listing.py

Interfaces:
- Produces: review-notes.md with four placeholders, each alone on its line:
  `<screen recording link>`, `<Google account email>`, `<Google account password>` and
  `<YouTube API key>`. The key is on the last line. Task 5.2 fills them in.

1. Write the tests.
   - test_youtube_caveat (MAS-55): the description contains the spec's sentence
     ("YouTube features share one daily limit … in Settings → Accounts."). It contains
     none of "coming in an update", "isn't in the App Store version" or "later version".
   - test_review_notes_explain (MAS-57): drop "later version" from the phrase list and
     add "Google demo account".
   - `test_review_notes_youtube_section` (GSI-8): with whitespace collapsed, the notes
     contain the spec's YOUTUBE section word for word. The localhost bullet says
     "(Twitch or Google)", and the recording line says the recording shows the YouTube
     sign-in.
   - test_review_notes_hold_no_credentials (MAS-58): all four placeholders, each alone
     on its line, with `<YouTube API key>` last. The existing secret checks stay; the new
     block never writes "password:".

   Run them. Expected: FAIL.
2. In listing.toml, replace the "YOUTUBE IN THIS VERSION" heading and paragraph with the
   heading "YOUTUBE'S DAILY LIMIT" and the spec's sentence.
3. In review-notes.md:
   - put the spec's YOUTUBE section in place of the old one;
   - write "(Twitch or Google)" in the localhost bullet;
   - change the recording line to "It shows the Twitch sign-in, a message sent to
     Twitch, the YouTube sign-in and a YouTube chat read with the API key.";
   - add this block between SCREEN RECORDING and the key:

         GOOGLE DEMO ACCOUNT FOR REVIEW
         Email address on the first line, password on the second:
         <Google account email>
         <Google account password>

   In the kit README, the review-notes.md row names all four placeholders.
4. Run the verify command, the full suite and ruff. Expected: PASS. test_limits keeps the
   notes within 4,000 characters, and test_no_kofi_for_customers (MAS-54) and
   test_keywords_name_no_company (MAS-56) pass unchanged.

- [x] 5.2 The listing push asks for the Google review account — verify: QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_appstore_listing_push.py passes

Covers: GSI-9, ALP-7, ALP-8, ALP-20, ALP-11, ALP-12, ALP-21 · Test: scenario-first

Files: modify scripts/appstore_listing.py; tests tests/test_appstore_listing_push.py

Interfaces:
- Consumes: the four placeholders of review-notes.md (5.1).
- Produces:
  - PRIVATE, in asking order:
    - ("demoAccountName", "Twitch review account user name");
    - ("demoAccountPassword", "Twitch review account password");
    - the four contact fields, unchanged;
    - ("google_email", "Google review account email for the review notes");
    - ("google_password", "Google review account password for the review notes");
    - the youtube_key entry, unchanged;
    - the recording_link entry, unchanged.
  - `PLACEHOLDERS = ("<screen recording link>", "<Google account email>", "<Google account password>", "<YouTube API key>")`.
  - NOTES_WAITING = "review notes: differ from review-notes.md; answer the Google review
    account's email and password, the YouTube API key and the screen recording link to
    write them".

1. Write the tests. PROMPT_LABELS and ALL_ANSWERS follow PRIVATE, with the Google answers
   at an example.com address.
   - test_answers_are_hidden (ALP-7), test_sign_in_required (ALP-20),
     test_empty_keeps_current (ALP-8) and test_private_values_go_nowhere_else (ALP-9)
     use the new labels and answer tuples.
   - test_notes_filled_in (ALP-11): with all four notes answers, the written notes are
     the kit's notes with each value where its placeholder was. The key is still the
     last line.
   - test_notes_kept_without_key (ALP-12): the other three answers are given and the key
     is empty, so the notes are kept.
   - Rename test_changed_notes_need_both_answers to
     `test_changed_notes_need_all_four_answers` (ALP-21). Parametrize it over no
     answers, the key only, and everything but the Google password. Each gives
     NOTES_WAITING and no write.
   - `test_google_account_answers_are_hidden` (GSI-9): both Google prompts are hidden
     prompts, and neither value shows in the preview, the --apply output or a refusal.

   Run them. Expected: FAIL.
2. Change PRIVATE, PLACEHOLDERS and NOTES_WAITING as above.
   - `_review_changes` writes the notes only when all four notes answers are given, and
     fills in every placeholder.
   - `notes_waiting` is False only when all four are given.
   - The comments say "the first six" and "the last four".
3. Run the verify command, the full suite and ruff. Expected: PASS.

- [x] 5.3 Setup checklist: the Google review account, every answer, the first submission — verify: QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_appstore_docs.py passes

Covers: MAS-37, GSI-5, GSI-33, GSI-6, MAS-38, MAS-39, MAS-40, GSI-7 · Test: scenario-first

Files: modify docs/app-store-setup.md, packaging/appstore/README.md,
scripts/appstore_listing.py (a docstring), .claude/skills/release/SKILL.md; tests
tests/test_appstore_docs.py

1. Write the tests in tests/test_appstore_docs.py.
   - test_app_review_steps (MAS-37, GSI-5, GSI-33, GSI-6). There are six steps in this
     order: Twitch account, Google account, key, recording, App Review Information,
     Submit for Review.
     - The Google step's heading names a Google account. Its text names a YouTube
       channel and sending a message.
     - The key step calls the key App Review's fallback. It no longer says the App Store
       version lacks the YouTube sign-in.
     - The recording step names the YouTube sign-in.
     - The information step names the listing push and every answer: the Twitch
       account, the contact details, the Google review account's email and password,
       the key and the recording's link.
     - The submit step names chat-safety, docs/google-verification.md,
       docs/relay-rate-limit.md and a stable release with the built-in Google sign-in.
   - test_review_notes_values_stay_out_of_the_kit: the information step's index moves to
     4.
   - test_changed_review_notes_need_the_answers_again checks two sentences:
     - in the checklist: "after `packaging/appstore/review-notes.md` changes, answer the
       Google review account's email and password, the YouTube API key and the
       recording's link again";
     - in the kit's README: "After `review-notes.md` changes, answer the Google review
       account's email and password, the YouTube API key and the recording's link
       again".
   - test_after_approval_and_upkeep (MAS-38, MAS-39): a step keeps the review key and
     the Google review account for later reviews. "until the built-in YouTube sign-in
     ships" is gone, and renewal is unchanged.
   - test_install_text (MAS-40, GSI-7): neither block contains "comes in an update" or
     "For YouTube".

   Run them. Expected: FAIL.
2. Edit docs/app-store-setup.md.
   - Add a new step 12, "Create a Google account for App Review". It asks for a Google
     account with a YouTube channel, so App Review can sign in to YouTube and send a
     message. Its email and password go only in App Review Information, through the
     listing push (step 15). Old steps 12–18 become 13–19.
   - Step 13 (the key): the key is App Review's fallback for reading public chats, when
     Google asks the demo account for a code or the shared quota is used up.
   - Step 14 (the recording): add signing in to YouTube with the Google review account
     (File → Connect YouTube Account…) and sending a message there.
   - Step 15: list every answer the push asks for, and add the four-answers sentence
     from step 1.
   - Step 16: title it "Submit for Review, only after chat-safety and Google's
     verification". It waits for the spec's four conditions.
   - Step 17: the two blocks lose the YouTube sentence.
   - Step 18 becomes "Keep the review key and the Google review account", because App
     Review uses them for every update.
   - Cross-references: "step 14" becomes "step 15" (twice), and "steps 11 to 13" becomes
     "steps 11 to 14".
3. Update the other references.
   - Kit README: "step 14" becomes "step 15" (twice), and add the answer-again sentence.
   - scripts/appstore_listing.py: in the `notes_waiting` docstring, "setup step 14"
     becomes "setup step 15".
   - .claude/skills/release/SKILL.md: the first submission waits until the chat-safety
     change is released, Google has verified the app, the relay's rate-limit rule is
     applied and a stable release carries the built-in Google sign-in (step 16 of
     docs/app-store-setup.md).
4. Run the verify command, the full suite and ruff. Expected: PASS, and
   `grep -n "step 1[0-9]" docs/app-store-setup.md packaging/appstore/README.md` shows
   only the new numbers.

- [x] 5.4 Privacy policy: the App Store version uses the relay too — verify: QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_public_docs.py passes

Covers: MAS-71 · Test: scenario-first

Files: modify site/privacy.html; tests tests/test_public_docs.py

1. Update test_privacy_app_store_section (MAS-71):
   - "relay" no longer appears in the App Store section;
   - nowhere does the page say "No sign-in relay", or that the App Store version doesn't
     use the relay;
   - the "Last updated" date is none of 1 November, 30 November and 10 December 2026.

   Run it. Expected: FAIL.
2. Delete the "No sign-in relay" bullet. Set "Last updated" to the date of the edit, in
   the page's format (for example "13 December 2026").
3. Run the verify command, the full suite and ruff. Expected: PASS.

## 6. Google verification documents and the consent-screen logo

- [x] 6.1 The 120×120 consent-screen logo and its reminder — verify: QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_replace_logo.py passes

Covers: GSI-23, GSI-34 · Test: scenario-first

Files: modify scripts/replace_logo.py, .claude/skills/replace-logo/SKILL.md; create
packaging/google-consent-logo.png (rendered); tests tests/test_replace_logo.py

Interfaces:
- Produces:
  - OUTPUTS gains (ROOT / "packaging" / "google-consent-logo.png", 120);
  - `CONSENT_REMINDER = "reminder: upload packaging/google-consent-logo.png on Google's consent screen (Google Cloud console → Google Auth Platform → Branding); Google then checks the app again"`,
    which is the last line `apply` prints.

1. Write the tests.
   - `test_consent_logo_is_a_render` (GSI-23): (ROOT / "packaging" /
     "google-consent-logo.png", 120) is in OUTPUTS, so
     test_committed_renders_match_the_master_svg checks its size and fingerprint.
   - The scratch_outputs fixture adds a 120-pixel scratch path, so
     test_apply_installs_the_svg_and_renders_every_size covers it.
   - `test_apply_reminds_to_upload_the_consent_logo` (GSI-34): the last line
     `main(["apply", …])` prints is CONSENT_REMINDER.
   - `test_skill_report_repeats_the_reminder` (GSI-34): the skill's file table lists
     packaging/google-consent-logo.png, and its "## 6. Report" section names the file
     and the consent screen.

   Run them. Expected: FAIL.
2. In replace_logo.py:
   - add the OUTPUTS entry;
   - add the docstring line "packaging/google-consent-logo.png 120x120 logo for
     Google's consent screen, uploaded by hand";
   - print CONSENT_REMINDER after the "next:" line.

   In SKILL.md, add a table row, the file in step 4's list of written files, four logo
   files in step 5, and the reminder in step 6.
3. Render the logo with
   `env -u VIRTUAL_ENV uv run python scripts/replace_logo.py apply packaging/icon.svg`.
   Expected: "wrote …/google-consent-logo.png", with CONSENT_REMINDER as the last line.
   If `git status --short` lists packaging/icon.png or src/chattersyn/assets/icon.png as
   changed, restore them with `git checkout --`, since their fingerprint is unchanged.
4. Run the verify command, the full suite and ruff. Expected: PASS.

- [x] 6.2 docs/google-verification.md — verify: QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_google_docs.py passes

Covers: GSI-19, GSI-20, GSI-27, GSI-30, GSI-21, GSI-22, GSI-24 · Test: scenario-first

Files: create docs/google-verification.md, tests/test_google_docs.py

Interfaces:
- Consumes: packaging/google-consent-logo.png (6.1).

1. Write tests/test_google_docs.py. Split the document's steps on "### " headings, as
   tests/test_appstore_docs.py does.
   - `test_first_two_steps` (GSI-19). There are eight steps.
     - Step 1 is about the publishing status, and says what to do in Testing and in In
       production.
     - Step 2 names Search Console, a Domain property, redcyberdragon.net, a DNS TXT
       record and Cloudflare, and says what to do for both answers.
   - `test_publishing_status_meanings` (GSI-27): step 1 names test users, 7 days,
     "Google hasn't verified this app" and 100 users, and says verification needs In
     production.
   - `test_branding_step` (GSI-24). Step 3 names:
     - ChatterSyn and packaging/google-consent-logo.png;
     - `https://chattersyn.redcyberdragon.net`, `…/privacy` and `…/terms`;
     - the authorized domain redcyberdragon.net;
     - a support email and a developer contact email;
     - that a later logo change makes Google check the app again.
   - `test_scope_justification` (GSI-21): step 4 names youtube.force-ssl, reading live
     chats, sending messages, moderation, the user's own stream, title and category,
     and youtube.readonly.
   - `test_demo_video_script` (GSI-22). Step 5 names:
     - File → "Connect YouTube Account…";
     - English and ChatterSyn's name on the consent screen;
     - the client ID in the address bar;
     - each feature of the justification;
     - an unlisted YouTube video.
   - `test_end_of_checklist` (GSI-20):
     - step 6 submits the app and answers Google's emails;
     - step 7 names docs/youtube-quota-extension.md and not waiting;
     - step 8 names docs/app-store-setup.md and the App Review steps.
   - `test_no_secrets_or_emails` (GSI-30): no email address, "GOCSPX-", "AIza", "ya29."
     or "password:" in the document.

   Run them. Expected: FAIL (no such file).
2. Write docs/google-verification.md: an intro, then the eight steps as "### N. …"
   headings in the spec's order, each saying where to click and what to enter. Before
   writing, check the console's current page names (Google Auth Platform → Audience,
   Branding, Data Access, Verification Center) and the verification requirements
   against Google's help pages. Step 4 gives the justification as a block to paste.
   Step 5 gives the demo video as a numbered shot list.
3. Run the verify command, the full suite and ruff. Expected: PASS.

- [x] 6.3 docs/youtube-quota-extension.md — verify: QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_google_docs.py passes

Covers: GSI-25, GSI-26 · Test: scenario-first

Files: create docs/youtube-quota-extension.md; tests tests/test_google_docs.py

1. Write the tests.
   - `test_quota_request_counts_the_dashboard` (GSI-25):
     - the method list names videos.update at 50 units and the title-and-category save
       at 51, videoCategories.list, channels.list for the subscriber count every 10
       minutes, and the likes from the stream check;
     - both profiles (the typical streaming day, and 24 hours with the panel shown) have
       their per-user cost;
     - the quota asked for is a `[PLACEHOLDER: …]` with how to work it out.
   - `test_quota_request_placeholders_and_no_secrets` (GSI-26):
     - there is a `[PLACEHOLDER: …]` for each of the ten values: the project number,
       the developer or company name, the contact name, email and phone, the demo video
       link, the expected daily users, the quota asked for, the current peak daily
       usage and the streamList reconnect rate;
     - BUILTIN_CLIENT_ID is written out;
     - there is no email address, "GOCSPX-", "AIza" or "ya29.".

   Run them. Expected: FAIL.
2. Write the request from
   openspec/changes/archive/2026-11-09-youtube-quota-budget/quota-extension.md, with
   the same sections and the Dashboard's calls added.
   - Take costs from services/youtube/api.py.
   - Take frequencies from schedule.py, resolver.py, service.py and
     ui/youtube_dashboard_controller.py: SUBSCRIBER_INTERVAL_MS, the category list read
     while the own stream is editable, and a save = videos.list 1 + videos.update 50.
   - Recompute both profiles and show the arithmetic:
     - the typical day, with the panel shown during the 2-hour stream: 12 subscriber
       reads, one category-list read and one save;
     - 24 hours, with the panel shown the whole time and no save.
3. Run
   `git diff --exit-code openspec/changes/archive/2026-11-09-youtube-quota-budget/quota-extension.md`.
   Expected: no output, since the archived draft stays as it is. Then run the verify
   command, the full suite and ruff. Expected: PASS.

## 7. Follow-up from the final review

- [x] 7.1 Run-outs follow the sign-in in use — verify: QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_youtube_service.py tests/test_youtube_auth.py passes

Covers: GSI-35, GSI-36, GSI-32, GSI-10, GSI-28, GSI-31 · Test: scenario-first

Files: modify src/chattersyn/services/youtube/service.py,
src/chattersyn/services/youtube/auth.py; tests tests/test_youtube_service.py,
tests/test_youtube_auth.py

Interfaces:
- Consumes: `YouTubeService.tokens` (google-auth Credentials; `client_id` is the client
  the grant was issued to) and `is_builtin_client_id` (2.1).
- Produces: `YouTubeService._sign_in_client() -> str | None`, which never raises.
  `shared_limit_reached()` and `sign_in_completed()` keep their signatures.
  `YouTubeAuth.client_id()` is removed: nothing calls it any more.

1. Write the tests in tests/test_youtube_service.py. `_sign_in(svc, token="tok",
   client=BUILTIN_CLIENT_ID)` gives the fake grant a `client_id`.
   - `test_gsi35_saved_own_client_with_the_builtin_sign_in` (GSI-35): OWN_CLIENT is
     saved and the grant is the built-in client's; the shared pool runs out during a
     check. The wait and the pool's run-out carry shared_limit True, and
     shared_limit_reached() is True.
   - `test_gsi36_finishing_that_sign_in_ends_the_wait` (GSI-36): after that run-out the
     grant becomes the own client's and sign_in_completed() ends the wait:
     QuotaPoolState(SHARED, None) once, the pool usable, the tab checks again.
   - The GSI-10 and GSI-28 tests sign in with the own client's grant. The Review Focus
     1 test uses a grant whose `client_id` raises.

   Run them. Expected: the GSI-35 and GSI-36 tests FAIL, because the run-out follows
   the saved client.
2. In service.py, `_sign_in_client()` returns the client_id of `self.tokens`. It returns
   None without a sign-in, or when reading it raises (logged). `_on_pool_exhausted`
   records it. `sign_in_completed` compares it, and keeps the wait when it is None.
   Remove `YouTubeAuth.client_id()` and its test.
3. Run the verify command, the full suite and ruff. Expected: PASS.
