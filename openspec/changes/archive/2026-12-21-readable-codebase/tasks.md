# readable-codebase — plan

## Goal

Make ChatterSyn readable by a human developer: fewer modules, none over about 600
lines, a short main window whose helpers are classes, short comments, shared test
fixtures and a one-page ARCHITECTURE.md. Nothing a user sees changes.

## Architecture

Five stage groups on the branch `readable-codebase` (D13, D15). Every task moves or
rewrites code that the existing suite already pins (characterization), so each task
ends with the whole suite green. The last task of each group runs the stage gate
(`check.py gate`) against the baseline that task 1.1 records. Window helpers become
QObject children of MainWindow, held in public attributes. Shared parts (settings,
services) become public window attributes that helpers read on every use.

**Spec:** openspec/changes/readable-codebase/design.md (decision log and Goals;
`skip_specs: true`, so there are no scenarios and every task covers `—`)

## Global Constraints

- No feature, text, setting, file format or network request a user sees or sends
  changes (D2); settings migrations and old-file cleanups stay.
- No change to the openspec specs and archive, `.grillspec/`, or AGENTS.md beyond
  D14 (D5).
- The setup checklists in `docs/` keep their steps (D12); CI workflows, the release
  skills and the scripts' command lines keep working, with at most one-line updates
  (D11).
- No feature folders: the config/core/models/services/ui layers stay (D6).
- No dependency changes other than adding pytest-cov as a dev dependency (D10).
- Gates after every stage group (D10): the whole suite passes offscreen and ruff is
  clean; `src` line coverage is not lower than the baseline; the demo app starts and
  is still running after 10 seconds; no test is deleted unless another test covers
  the same behaviour; tests keep their scenario IDs.
- Comments (D8): a 1–3 line docstring on each module, class and public function;
  comments only for a non-obvious why; no scenario IDs, release history or comments
  that repeat the code in `src`. Every task applies this to the files it creates or
  merges.
- A merge leaves no shim: importers change to the new path, and the old file is
  deleted with `git rm`. Private names that clash in a merge are renamed.
- Test command: `env -u VIRTUAL_ENV QT_QPA_PLATFORM=offscreen uv run pytest -q`.
  Lint: `env -u VIRTUAL_ENV uv run ruff check src/ tests/ scripts/`. Gate:
  `env -u VIRTUAL_ENV uv run python openspec/changes/readable-codebase/check.py gate`.
- Commits go on `readable-codebase` only, with the configured identity and no
  `Co-Authored-By` trailer; nothing is pushed. Network commands run unsandboxed.

## Review Focus

1. A helper connected to the app-wide `bridge` keeps receiving signals after its
   window is deleted, and then touches deleted widgets. Helpers are QObject children
   of the window, so Qt disconnects them; task 3.3 pins this with a test.
2. Modules that find assets relative to their own file (`emoji.json`,
   `overlay/chat.html`, `ping.wav`, `icon.png`) break when moved. Only the overlay
   page's module moves; task 2.3 pins it with a test that loads the page from the
   new module.
3. A helper that keeps its own copy of `win.twitch`, `win.youtube` or the Helix
   client goes stale after Settings OK (`rebuild_helix`) or a test swap. Helpers
   read shared parts through the window on every use; the existing tests that swap
   `win.twitch` after construction pin this.
4. `chattersyn.edition` (imported by the App Store runtime hook) and
   `chattersyn.core.sandbox_fix` (imported by the dev launchers before Qt) must stay
   free of Qt imports. Task 2.2 pins this with a test.
5. `services.twitch.dashboard` must not reach `services.youtube.service` after the
   feed texts move (`tests/test_import_cycles.py` pins it). The `_expire_disable`
   timer keeps today's behaviour; its known bug (todo #268) is not part of this
   change.

## 1. Baseline

- [x] 1.1 Coverage and size baseline — verify: check.py baseline writes baseline.json and the suite passes under coverage

Covers: — · Test: none: a measuring tool and a dev dependency; no product code changes

Files: modify pyproject.toml, uv.lock; create openspec/changes/readable-codebase/check.py,
openspec/changes/readable-codebase/baseline.json

Interfaces:
- Produces: `check.py sizes | coverage | ids | launch | baseline | gate`, run with
  `env -u VIRTUAL_ENV uv run python openspec/changes/readable-codebase/check.py <cmd>`

1. Create the branch: `git switch -c readable-codebase` from main.
2. Run `uv add --dev pytest-cov`. Run `git diff uv.lock`. Expected: only pytest-cov
   and coverage are added; no other version changes (importlib-metadata stays 10.1.0).
3. Write `check.py` (stdlib only), with these commands:
   - `sizes`: the number of src files; src code lines (lines that are not blank,
     not `#` comments and not docstrings, counted with `ast`); the largest src file;
     src files under 60 lines, not counting `__init__.py`, `__main__.py` and
     `*_pb2*.py`; test lines; scenario IDs in `src`, using the tags of every
     `Scenario: TAG-n` heading in `openspec/specs/` and `openspec/changes/archive/`;
     and window reach-ins, meaning `win._name` and `_win._name` in
     `src/chattersyn/ui` outside `main_window.py`.
   - `coverage`: runs the suite offscreen with
     `--cov=chattersyn --cov-report=json:<tmp>`. Prints the pytest exit code and the
     total line coverage.
   - `ids`: the set of scenario IDs that appear in `tests/`, using the same tags.
   - `launch`: starts `chattersyn.app.run(["--demo"])` from `src` with the venv's
     Python. It runs with `QT_QPA_PLATFORM=offscreen`, with
     `PYTHON_KEYRING_BACKEND=keyring.backends.null.Keyring`, and with
     `QStandardPaths.setTestModeEnabled(True)` set before the run, so it never
     touches the developer's real settings, keychain or screen (test mode writes
     only under `~/.qttest`). It passes when the process is still running after 10
     s and its stderr holds no `Traceback`, then it terminates the process.
   - `baseline`: runs all four and writes `baseline.json`.
   - `gate`: runs ruff over `src/ tests/ scripts/`, `coverage`, `launch` and `ids`.
     It fails on a lint error, a failing suite, coverage below the baseline, a failed
     launch, or a baseline ID missing from `tests/`. It prints `gate: PASS` or the
     reasons, then the `sizes` table beside the baseline and the D3 guides.
4. Run `check.py baseline`. Expected: the suite passes (about 2,482 tests), a
   coverage percentage, `launch: running after 10 s`, and `baseline.json` written.
5. Commit `chore: pytest-cov and the readable-codebase baseline`.

## 2. Core, config, models and services

- [x] 2.1 Config and models become one module each — verify: the suite passes offscreen and ruff is clean

Covers: — · Test: characterization

Files: create src/chattersyn/config.py (from config/__init__.py, settings.py,
secrets.py, paths.py, links.py) and src/chattersyn/models.py (from
models/__init__.py, message.py, channel.py, emote.py); delete the `config/` and
`models/` packages; modify their importers in src/, tests/ and scripts/screenshot.py

Interfaces:
- Produces: `chattersyn.config`: Settings, DEFAULTS, SecretsStore, SERVICE,
  service_name, config_dir, cache_dir, diagnostics_dir, notices_path and the link
  constants (SITE, PRIVACY_POLICY, TERMS, SOURCE, YOUTUBE_TERMS, GOOGLE_PRIVACY,
  GOOGLE_CONNECTIONS, TWITCH_CONNECTIONS); `links.X` becomes `config.X`
- Produces: `chattersyn.models`: Message, Author, Badge, ImageRun, TextRun, Run,
  MessageFlags, Platform, ChannelRef, Emote

1. Merge the files in the order paths, links, secrets, settings into `config.py`,
   and message, channel, emote into `models.py`.
2. Point every importer at the new modules, including monkeypatch targets such as
   `config.keyring`. Check with `git grep -nE "config\.(settings|secrets|paths|links)|models\.(message|channel|emote)" -- src tests scripts`.
   Expected: no matches.
3. Run the test command and the lint. Expected: PASS, the same test count as the
   baseline.
4. Commit `refactor: config and models as single modules`.

- [x] 2.2 Core helpers merge; startup pieces join their users — verify: the suite passes offscreen and ruff is clean

Covers: — · Test: characterization

Files: create src/chattersyn/core/async_tools.py (from core/bus.py, core/tasks.py,
core/ratelimit.py); merge core/errors.py into core/applog.py, core/disk_cache.py into
core/image_cache.py, core/single_instance.py into app.py, storefront.py into
edition.py; delete the merged files; core/sandbox_fix.py stays (the dev launchers
import it before Qt); test tests/test_edition.py

Interfaces:
- Produces: `chattersyn.core.async_tools`: Bridge, bridge, spawn, running,
  cancel_all, TokenBucket, MinInterval
- Produces: `chattersyn.core.applog`: everything applog and errors had
  (ErrorReporter, MORE_ERRORS, redact, setup_logging, …)
- Produces: `chattersyn.edition`: everything edition and storefront had (APP_STORE,
  BUNDLE_ID, is_app_store, app_store_youtube_key, UNITED_STATES, the storefront
  check)

1. Write `test_light_modules_import_no_qt`: in a fresh interpreter (subprocess),
   `import chattersyn.edition, chattersyn.core.sandbox_fix` leaves no `PySide6`
   module in `sys.modules`. Run it. Expected: PASS (it pins today's behaviour).
2. Do the merges and point every importer at the new modules
   (`from chattersyn.core.bus import bridge` becomes
   `from chattersyn.core.async_tools import bridge`).
3. Run the test command and the lint. Expected: PASS.
4. Commit `refactor: merge small core helpers`.

- [x] 2.3 Service modules merge — verify: the suite passes offscreen and ruff is clean

Covers: — · Test: characterization

Files: merge services/chat_index.py into services/autocomplete.py,
services/chat_safety.py into services/moderation.py, and
services/emotes/youtube_emoji.py into services/emotes/emote_registry.py; create
services/overlay.py (from overlay_server.py, overlay_feed.py) and
services/emotes/providers.py (from provider.py, bttv.py, ffz.py, seventv.py); delete
the merged files; test tests/test_overlay_page.py

Interfaces:
- Produces: `services.overlay`: OverlayServer, load_page, PAGE_PATH,
  message_to_event and the rest of overlay_feed
- Produces: `services.emotes.providers`: EmoteProvider, BttvProvider, FfzProvider,
  SevenTvProvider

1. Do the merges. `PAGE_PATH` must still point at
   `src/chattersyn/assets/overlay/chat.html` from the new module.
2. Add `test_page_path_is_the_bundled_page` (PAGE_PATH exists and is
   `src/chattersyn/assets/overlay/chat.html`) next to the overlay page tests. Run it.
   Expected: PASS.
3. Point every importer at the new modules.
4. Run the test command and the lint. Expected: PASS.
5. Commit `refactor: merge small service modules`.

- [x] 2.4 Small Twitch and YouTube modules merge — verify: the suite passes offscreen and ruff is clean

Covers: — · Test: characterization

Files: merge services/twitch/parse.py into services/twitch/irc.py,
services/twitch/pins.py into services/twitch/helix.py,
services/youtube/sender.py into services/youtube/api.py, and services/feed_text.py
into services/youtube/mapper.py; delete the merged files

Interfaces:
- Produces: `services.twitch.irc` also holds the IRC line parser (`parse_line`,
  `IrcLine`, …); `services.twitch.helix` also holds ChatPin, pin_from_helix and
  failure_row; `services.youtube.api` also holds YoutubeSender and
  YoutubeSendError; `services.youtube.mapper` also holds count_text and feed_text

1. Do the merges and point every importer at the new modules.
2. Run `tests/test_import_cycles.py`. Expected: PASS, so the Twitch dashboard still
   doesn't reach the YouTube service.
3. Run the test command and the lint. Expected: PASS.
4. Commit `refactor: merge small Twitch and YouTube modules`.

- [x] 2.5 The YouTube service splits into service, watch and quota — verify: the suite passes offscreen and ruff is clean

Covers: — · Test: characterization

Files: create services/youtube/watch.py; modify services/youtube/service.py and
services/youtube/quota.py; merge services/youtube/schedule.py into watch.py and
services/youtube/dashboard.py into service.py; delete those two; modify
tests/test_youtube_service.py and the other importers

Interfaces:
- Produces: `services.youtube.watch`: `Watch` (the old `_Watch` dataclass),
  WatchState, YoutubeState, WatchKind, next_check_at, and
  `WatchRunner(service: YouTubeService)`, which runs one watch's loops: the
  service's `_watch_loop`, `_watch_iteration`, `_read_until_end`, `_stats_loop`,
  `_read_loop`, `_reset_watch`, `_stable_reset`, `_grpc_metadata`, `_on_item`,
  `_emit_resolution`, `_emit`, `_system_row`, `_checked`, `_wait_seconds`,
  `_wait_until`, `_nap`, `_sleep` and `_backoff_sleep`.
  WatchRunner reads the service's public parts (api, auth, resolver, names, pools,
  settings, now) on every use.
- Produces: `services.youtube.quota.QuotaPools`: the service's `_on_pool_exhausted`,
  `_stop_pool_timer`, `_arm_pool_timer`, `_pool_timer`, `_pool_resumed`,
  `_blocked_pool` and `_quota_wait`, plus QuotaPoolState, `_QuotaWait` and
  `_PoolTimer`. The service holds
  `self.pools = QuotaPools(...)`.
- YouTubeService keeps its public API unchanged (start, stop, watch, unwatch,
  set_on_screen, send, owns_channel, can_read, set_api_key, sign_in_completed,
  public_pool, pool_resume_at, shared_limit_reached, …). Tests that used
  `svc._nap` or `svc._stats_loop` now use `svc.runner.nap` and `svc.runner.stats_loop`.

1. Move the code as listed; the service creates `self.runner = WatchRunner(self)`
   and spawns `self.runner.run(watch)` per target.
2. Check the sizes: `wc -l` of service.py, watch.py and quota.py. Expected: each
   under 600 lines.
3. Run the test command and the lint. Expected: PASS, with no test removed from
   test_youtube_service.py.
4. Commit `refactor: split the YouTube service into service, watch and quota`.

- [x] 2.6 Comment rule over the non-UI code, and the stage gate — verify: check.py gate prints gate: PASS

Covers: — · Test: characterization

Files: modify every file under src/chattersyn except ui/ (app.py, edition.py,
config.py, models.py, core/, services/)

1. Apply D8 to every non-UI file the earlier tasks didn't touch. Remove every
   scenario ID and release note in these files, and rewrite comments that point at
   docs/m4.md so they stand alone.
2. Run `check.py sizes`. Expected: 0 scenario IDs outside ui/, no non-UI file over
   600 lines.
3. Run `check.py gate`. Expected: `gate: PASS`. If coverage dropped: add a test for
   the newly uncovered lines, or ledger a ruling that lists them and says why they
   need none (design.md, Open questions).
4. Commit `refactor: short comments in the non-UI code`.

## 3. User interface

Each helper below becomes a class `XController(QObject)` created in
`MainWindow.__init__` as `self.<attribute> = XController(self)`, with the window as
its Qt parent. It holds the state listed for it, reads shared parts through
`self._win.<public name>` on every use, and replaces the window's one-line forwarding
methods. Signal connections go straight to the controller's methods, and tests call
`win.<attribute>.<method>` instead of `win._<method>`.

- [x] 3.1 The window's shared parts get public names — verify: the suite passes offscreen and ruff is clean

Covers: — · Test: characterization

Files: modify src/chattersyn/ui/*.py, src/chattersyn/ui/dashboard/*.py, tests/, scripts/screenshot.py

Interfaces:
- Produces these MainWindow attributes: `settings`, `qsettings`, `secrets`, `twitch`,
  `youtube`, `send` (SendCoordinator), `logger`, `commands` (CommandController),
  `highlights`, `chat_index`, `feeds`, `demo`; and the method `warn(title, text)`
  (was `_warn`)

1. Rename them in src and tests: `git grep -l` for each old name, and a scripted
   whole-word replace of `._settings`, `._twitch` and the others.
2. Run the test command and the lint. Expected: PASS.
3. Commit `refactor: public names for the window's shared parts`.

- [x] 3.2 The notebook becomes the tab manager — verify: the suite passes offscreen and ruff is clean

Covers: — · Test: characterization

Files: modify src/chattersyn/ui/notebook.py, ui/tab.py, ui/main_window.py, tests/

Interfaces:
- Produces: `win.notebook` (Notebook), which owns `tabs`, `streamer_tabs` and the
  Twitch live/offline times, plus add_tab, close_tab, tab_by_key, new_twitch_tab,
  new_youtube_tab, new_streamer_tab, bind_streamer_tabs, rewatch_streamer_tabs,
  retitle_tab, save_tabs, sync_empty_state, report_visibility, join_twitch,
  on_send_toggle, sync_send_limits, poll_twitch_live, apply_twitch_stream and
  format_stream_status
- Produces: `Tab.twitch_note(text)`, `Tab.grant_note(command, scope)` and
  `Tab.system_channel(platform)` (were window methods)
- `MainWindow.add_tab` stays as the public entry point that app.py and the tests
  use; it calls `self.notebook.add_tab`

1. Move the code, then replace `win._tabs` with `win.notebook.tabs` in src and tests.
2. Run the test command and the lint. Expected: PASS.
3. Commit `refactor: the notebook manages the tabs`.

- [x] 3.3 The bridge router becomes a class — verify: the suite passes offscreen and ruff is clean

Covers: — · Test: characterization

Files: modify src/chattersyn/ui/bridge_router.py, ui/main_window.py, tests/; test
tests/test_main_window_quit.py

Interfaces:
- Produces: `win.router` (BridgeRouter), which owns the messages since the last
  CLEARCHAT, the clear-chat rows, ROOMSTATE and its text, the shared-pool resume
  time and limit, and the quota rows. Methods: on_bridge_message,
  render_youtube_emotes, on_bridge_event, expire_disable, restack_clearchat,
  on_user_state, on_youtube_state, on_connection_state, on_auth_state

1. Write `test_deleted_window_gets_no_bridge_signals`: build a demo window, close it,
   `deleteLater()`, process events, then emit `bridge.message` and `bridge.event`.
   Expected: no exception and no row anywhere. Run it before the change. Expected:
   PASS (it pins today's behaviour).
2. Convert the module's functions into BridgeRouter methods, connect the bridge
   signals to them, and delete the window's forwarders.
3. Run the test command and the lint. Expected: PASS, the new test included.
4. Commit `refactor: BridgeRouter class`.

- [x] 3.4 Accounts become a class — verify: the suite passes offscreen and ruff is clean

Covers: — · Test: characterization

Files: modify src/chattersyn/ui/account_controller.py (twitch_permissions.py merges
into it), ui/main_window.py, ui/settings_dialog.py, tests/; delete
ui/twitch_permissions.py

Interfaces:
- Produces: `win.accounts` (AccountController), which owns the Twitch retry and
  auth-problem state, plus the window's account methods: twitch_account_status,
  youtube_account_status, update_settings_account_row, disconnect_twitch_account,
  disconnect_youtube_account, connect_twitch, connect_youtube,
  use_own_youtube_client, stop_using_own_client, run_twitch_auth, run_youtube_auth,
  on_internal_link, and the permission chooser (grant_row, parse_grant_link,
  grant_target, the chooser dialog)

1. Move the code and delete the forwarders.
2. Run the test command and the lint. Expected: PASS.
3. Commit `refactor: AccountController class`.

- [x] 3.5 Moderation and chat safety become one class — verify: the suite passes offscreen and ruff is clean

Covers: — · Test: characterization

Files: modify src/chattersyn/ui/moderation_controller.py (chat_safety_controller.py
merges into it), ui/main_window.py, tests/; delete ui/chat_safety_controller.py

Interfaces:
- Produces: `win.moderation` (ModerationController), which owns `state` (the old
  `win._moderation` ModerationState), `safety` (the old `win._safety` ChatSafety),
  the identity retry and the block-list reads and changes. Methods:
  refresh_youtube_ownership, retry_identity, on_delete_requested, and the
  ignore/block, hidden-word and report functions of chat_safety_controller

1. Move the code, delete the forwarders, and replace `win._moderation` with
   `win.moderation.state` and `win._safety` with `win.moderation.safety`.
2. Run the test command and the lint. Expected: PASS.
3. Commit `refactor: ModerationController class`.

- [x] 3.6 The chat input's actions become one class — verify: the suite passes offscreen and ruff is clean

Covers: — · Test: characterization

Files: create src/chattersyn/ui/input_controller.py (from ui/twitch_commands.py and
the window's send, command, reply, completion, emote-picker and user-list code);
modify ui/main_window.py, tests/; delete ui/twitch_commands.py

Interfaces:
- Produces: `win.input` (InputController), which owns the waiting offers, the emote
  picker and the user-list popup. Methods: queue_send, send_text, on_send_result,
  accept_offer, on_reply_requested, find_last_from, completion_source_for,
  open_emote_picker, open_emote_picker_for_current, run_command, twitch_mod,
  twitch_helix_command, show_user_list, command_context, chatters_for,
  open_usercard_by_login

1. Move the code and delete the forwarders.
2. Run the test command and the lint. Expected: PASS.
3. Commit `refactor: InputController class`.

- [x] 3.7 Pins, user cards and the browser source become classes — verify: the suite passes offscreen and ruff is clean

Covers: — · Test: characterization

Files: modify src/chattersyn/ui/pin_controller.py, ui/usercard_controller.py,
ui/overlay_controller.py (overlay_bridge.py merges into it), ui/main_window.py,
tests/; delete ui/overlay_bridge.py

Interfaces:
- Produces: `win.pins` (PinController), which owns the check task and the chat pins:
  pin, unpin, check_loop, start_checks, stop_checks
- Produces: `win.usercards` (UsercardController), which owns the open card and
  takes the window's `_show_usercard`, `_is_own_message`, `_usercard_custom_actions`,
  `_on_usercard_action`, `_on_usercard_live`, `_on_usercard_closed`,
  `_enrich_usercard`, `_enrich_twitch_usercard`, `_enrich_youtube_usercard`,
  `_usercard_follower_total` and `_usercard_follow_date` (without the leading `_`)
- Produces: `win.overlay` (OverlayController), which owns `server`, `bridge`, the
  lock and `status`: apply, stop, bind

1. Move the code and delete the forwarders.
2. Run the test command and the lint. Expected: PASS.
3. Commit `refactor: pin, user card and browser source controllers`.

- [x] 3.8 The dashboard controllers become classes; the dashboard widgets merge — verify: the suite passes offscreen and ruff is clean

Covers: — · Test: characterization

Files: modify src/chattersyn/ui/dashboard_controller.py (dashboard_shared.py merges
into it), ui/dashboard_actions.py, ui/youtube_dashboard_controller.py,
ui/eventsub_controller.py, ui/main_window.py, tests/; create ui/dashboard/panel.py
(from panel.py, section.py, activity_feed.py, host.py) and
ui/dashboard/twitch_section.py (from stream_info.py, quick_actions.py); delete the
merged files

Interfaces:
- Produces: `win.dashboard` (DashboardController, which owns its state and `host`,
  the old `win._dashboard_host`), `win.quick_actions` (QuickActionsController in
  dashboard_actions.py), `win.youtube_dashboard` (YouTubeDashboardController) and
  `win.eventsub` (EventSubController). Their methods are the modules' current public
  functions, minus the `win` argument.

1. Convert the four modules and merge the widget files.
2. Run `tests/test_import_cycles.py` and update its trio of module names if a
   module was renamed. Expected: PASS.
3. Run the test command and the lint. Expected: PASS.
4. Commit `refactor: dashboard controllers as classes, fewer dashboard files`.

- [x] 3.9 Popups, menus, notices and small widgets merge; the main window gets short — verify: the suite passes offscreen and ruff is clean

Covers: — · Test: characterization

Files: create ui/popups.py (from popup.py, mentions_popup.py, search_popup.py,
user_list_popup.py, plus PopupController), ui/menus.py (MenuController: the
window's menus and hotkeys) and ui/notices.py (from welcome_panel.py,
empty_tab_page.py, update_notice.py, app_store_youtube_box.py, quota_texts.py,
terms_window.py, plus UpdateChecker); merge ui/platform_logos.py into ui/theme.py and
ui/completer.py into ui/input_widget.py; modify ui/main_window.py, app.py, tests/;
delete the merged files

Interfaces:
- Produces: `win.popups` (PopupController: the search and mentions popups and their
  handlers), `win.menus` (MenuController: build, hotkey handlers, rebind),
  `win.updates` (UpdateChecker: loop, check, fetch, dismissed; it owns the old
  `_update_*` attributes and the notice)
- `terms_window.needs_agreement` and `terms_window.ask` become
  `notices.needs_agreement` and `notices.ask_terms` (app.py's two call sites change)

1. Do the merges, move the code and delete the forwarders.
2. Run `wc -l src/chattersyn/ui/main_window.py`. Expected: under 600.
3. Run the test command and the lint. Expected: PASS.
4. Commit `refactor: popups, menus and notices; a short main window`.

- [x] 3.10 The settings dialog splits into pages; comment rule over the UI; stage gate — verify: check.py gate prints gate: PASS

Covers: — · Test: characterization

Files: create ui/settings_pages.py (pages: Emotes, Chat safety, Browser Sources) and
ui/settings_lists.py (the three editor dialogs and the list pages: Commands,
Highlights, Moderation actions, Hotkeys); modify ui/settings_dialog.py (shell,
General, Accounts, Notifications, About, accept) and every file under ui/

Interfaces:
- Produces: one QWidget class per page, each owning its widgets and tables, with
  `values()` (or the current accessors, such as `removed_people`, `hidden_words` and
  the browser-source values) that `SettingsDialog.accept` reads. `SettingsDialog`'s
  public methods stay: show_page, set_twitch_status, set_youtube_status,
  removed_people, hidden_words, accept.

1. Split the dialog and update the tests that reach into page widgets.
2. Apply D8 to every file under ui/ that the earlier tasks didn't touch, and remove
   scenario IDs and release notes.
3. Run `check.py sizes`. Expected: 0 scenario IDs in src, no src file over 600
   lines, 0 window reach-ins.
4. Run `check.py gate`. Expected: `gate: PASS` (a coverage drop is handled as in
   2.6).
5. Commit `refactor: settings pages; short comments in the UI`.

## 4. Tests

- [x] 4.1 Shared fixtures and fakes — verify: check.py ids shows no baseline ID missing and the suite passes

Covers: — · Test: characterization

Files: modify tests/conftest.py; create tests/fakes.py (from tests/fakeirc.py,
tests/fakeeventsub.py and the shared helpers); delete fakeirc.py and fakeeventsub.py;
modify every test file that defines its own copy

Interfaces:
- Produces in conftest: `make_window(tabs=…, settings=…)`, a factory for a demo
  MainWindow with temp-file QSettings, its demo feeds stopped and closed at teardown;
  `win` (make_window with one Twitch tab); `qsettings`
- Produces in fakes.py: FakeIrc, the EventSub fakes, FakeHelix, DictStore,
  `wait_until`, `settle`, `make_message(...)` (the 18 `_msg` builders),
  `texts(model)`, `rows(tab)`

1. Move the shared pieces and delete the per-file copies: 19 `win` fixtures, 10
   `qsettings`, 18 `_msg`, 5 `wait_until`, 4 `_settle`, 3 `DictStore`, 3
   `FakeHelix`, 3 `_texts`, 3 `_rows`. A file keeps its own variant only when it
   differs in behaviour, under a name that says how.
2. Run the test command. Expected: PASS. Run `check.py ids`. Expected: no baseline
   ID missing.
3. Commit `test: shared fixtures and fakes`.

- [x] 4.2 Test files follow the modules — verify: the suite passes and the collected test count equals the count before the task

Covers: — · Test: characterization

Files: rename and merge test files as in the table below (`git mv` for the largest
source of each target)

| Target | Sources |
|---|---|
| test_config.py | test_settings, test_secrets |
| test_app.py | test_app, test_single_instance |
| test_edition.py | test_edition, test_storefront |
| test_applog.py | test_applog, test_errors |
| test_async_tools.py | test_tasks, test_ratelimit |
| test_image_cache.py | test_image_cache, test_disk_cache |
| test_autocomplete.py | test_autocomplete, test_chat_index |
| test_moderation.py | test_moderation, test_chat_safety |
| test_overlay.py | test_overlay_server, test_overlay_feed, test_overlay_page |
| test_emote_registry.py | test_youtube_emoji |
| test_irc.py | test_irc, test_twitch_parse |
| test_helix.py | test_helix, test_pins |
| test_youtube_api.py | test_youtube_api, test_youtube_sender |
| test_youtube_watch.py | test_youtube_schedule |
| test_youtube_service.py | test_youtube_service, test_youtube_dashboard |
| test_send.py | test_send_coordinator |
| test_main_window.py | test_main_window_quit, test_main_window_timers, test_main_window_visibility, test_main_window_youtube_appstore |
| test_notebook.py | test_main_window_tabs, test_main_window_streams |
| test_bridge_router.py | test_main_window_quota |
| test_account_controller.py | test_main_window_twitch_signin, test_disconnect, test_twitch_permissions |
| test_moderation_controller.py | test_main_window_moderation, test_main_window_chat_safety |
| test_input_controller.py | test_main_window_mod_commands, test_reply |
| test_pin_controller.py | test_main_window_pins |
| test_usercard_controller.py | test_main_window_usercard_enrich |
| test_overlay_controller.py | test_main_window_overlay |
| test_eventsub_controller.py | test_main_window_eventsub, test_eventsub |
| test_dashboard_controller.py | test_main_window_dashboard |
| test_youtube_dashboard_controller.py | test_main_window_youtube_dashboard |
| test_dashboard_panel.py | test_dashboard_panel, test_youtube_section |
| test_settings_dialog.py | test_settings_dialog, test_main_window_settings |
| test_popups.py | test_mentions_popup, test_search_popup, test_user_list_popup |
| test_input_widget.py | test_completer, test_input_completion |
| test_notices.py | test_welcome_panel, test_update_notice, test_terms_window, test_quota_texts |
| test_chat_view.py | test_chat_view_pin, test_chat_view_scroll |
| test_message_delegate.py | test_delegate |
| test_docs.py | test_appstore_docs, test_developer_id_docs, test_google_docs, test_public_docs |
| test_mac_download.py | test_mac_download, test_mac_download_workflow |

1. Record `pytest --collect-only -q | tail -1`. Merge the files as in the table: one
   import block, one module docstring that names the module under test, and test
   names that clash renamed.
2. Run the test command. Expected: PASS, with the same collected count as step 1.
3. Commit `test: test files follow the modules`.

- [x] 4.3 Near-identical tests parametrized; stage gate — verify: check.py gate prints gate: PASS

Covers: — · Test: characterization

Files: modify tests/*.py

1. Turn tests whose bodies differ only in literal values into one
   `@pytest.mark.parametrize` test whose ids keep their scenario IDs. Shorten test
   docstrings to one line that keeps every scenario ID. Delete a test only when
   another test covers the same behaviour, and ledger each deletion with the test
   that covers it.
2. Run `check.py gate`. Expected: `gate: PASS` with no baseline ID missing. Test
   lines are reported beside the guide (about 25,800).
3. Commit `test: parametrize near-identical tests`.

## 5. Scripts, docs and memory

- [x] 5.1 Scripts trimmed — verify: the suite passes offscreen and ruff is clean

Covers: — · Test: characterization

Files: delete scripts/spike_webp.py; merge scripts/appstore_files.py into
scripts/appstore_check.py; modify scripts/appstore_ci.py (one import line), the
tests that import appstore_files, and every script under scripts/ (D8)

1. Merge appstore_files into appstore_check and point appstore_ci and the tests at
   it. Check that no workflow, skill or doc names appstore_files:
   `git grep -n appstore_files`. Expected: no matches outside the change folder.
2. Apply D8 to the scripts.
3. Run the test command and the lint. Expected: PASS.
4. Commit `refactor: trim the scripts`.

- [x] 5.2 ARCHITECTURE.md, m4.md folded in, memory names; final gate — verify: check.py gate prints gate: PASS

Covers: — · Test: none: docs and memory lines; the gate checks that nothing else changed

Files: create ARCHITECTURE.md; delete docs/m4.md; modify README.md (one line in
Development), AGENTS.md memory lines through `grillspec memory`, and
docs/grillspec/memory/twitch-api.md if it names moved code

1. Write ARCHITECTURE.md (one page): what the app is; the layers (config.py,
   models.py, core/, services/, ui/) in one line each; the startup path (app.run, the
   terms window, MainWindow, the services); the data flow (services, bridge signals,
   BridgeRouter, tabs); a table of the window's controllers (attribute, class, file,
   what it owns); where each feature lives (Twitch, YouTube, Dashboard, browser
   source, moderation and chat safety, pins, chat logs, updates, App Store
   edition); the tests (conftest, fakes, one test file per module, scenario IDs);
   and the facts from docs/m4.md that are still true.
2. Delete docs/m4.md. Run `git grep -n "m4.md"`. Expected: no matches outside
   openspec/.
3. Add one line in README's Development section: "How the code is organized:
   ARCHITECTURE.md".
4. Check each AGENTS.md memory line and twitch-api.md for code names (such as
   `win._twitch.helix` or `MainWindow._warn`) with `git grep`. For each stale line,
   run `grillspec memory retire <n>`, then `grillspec memory add` with the new names,
   the same category and the same change id.
5. Run `check.py gate`. Expected: `gate: PASS`, the final sizes beside the baseline.
6. Commit `docs: ARCHITECTURE.md; memory names follow the refactor`.
