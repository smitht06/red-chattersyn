# public-release-fixes — plan

## Goal

Make ChatterSyn ready for strangers: smaller Twitch consent with on-demand grants,
revoke on Disconnect, a welcome panel, a daily update notice, one running copy, one
error dialog per session, working links, licence notices in every build, and the
public documents a released project needs.

## Architecture

Qt-free logic goes in small new modules (`services/updates.py`, `core/errors.py`,
`core/tasks.py`, `core/single_instance.py`, `scripts/gen_notices.py`); widgets in
`ui/twitch_permissions.py`, `ui/welcome_panel.py`, `ui/update_notice.py`;
MainWindow keeps one-line delegates, as it does for `pin_controller.py`. Internal
row links use the scheme `chattersyn:`; ChatView emits them instead of opening a
browser.

**Spec:** openspec/changes/public-release-fixes/specs/

## Global Constraints

- Permission levels (exact order): Chat = chat:read, chat:edit; Chat + moderate =
  Chat + moderator:manage:banned_users, moderator:read:followers,
  moderator:manage:warnings, moderator:manage:announcements,
  moderator:manage:chat_settings, moderator:manage:shoutouts,
  moderator:manage:shield_mode, moderator:manage:chat_messages; Chat + moderate + my
  channel = that + channel:manage:moderators, channel:manage:vips,
  channel:manage:raids, channel:edit:commercial, channel:manage:broadcast.
- Chooser: title "Connect Twitch"; choices "Chat" / "Chat + moderate" / "Chat +
  moderate + my channel" with the accounts spec's lines verbatim; "Chat + moderate"
  preselected; buttons Continue and Cancel.
- Rows: "ChatterSyn needs more Twitch permission for /<command>. Grant permission"
  ("Grant permission" is the link); "Twitch permission granted — try /<command>
  again."; "Connect a Twitch account to moderate." stays.
- Settings note: "Disconnecting also signs ChatterSyn out of YouTube on your other
  computers."
- Welcome panel: "Welcome to ChatterSyn"; buttons "Connect Twitch", "Connect
  YouTube", "Open a channel…"; line "Twitch chat works without an account."
- YouTube hint: "Connect your Google account to see YouTube chat here."
- Updates: GET https://api.github.com/repos/smitht06/red-chattersyn/releases with
  User-Agent "ChatterSyn/<version>"; at most once per 24 h across restarts; setting
  "Check for new versions" (Settings → General, default on); never in --demo;
  notice texts per install method from the update-notice spec; APT = running from
  /opt/chattersyn; Homebrew = /opt/homebrew/Caskroom/chattersyn exists on macOS.
- Errors: one dialog per session; then status bar "More errors — see the
  diagnostic log".
- Notices file THIRD-PARTY-NOTICES.txt + LICENSE: next to chattersyn.exe (Windows
  zip, also the Linux tarball dir), chattersyn.app/Contents/Resources (macOS),
  /usr/share/doc/chattersyn/{THIRD-PARTY-NOTICES.txt,copyright} (.deb),
  /app/share/licenses/net.redcyberdragon.ChatterSyn/ (Flatpak).
- No new runtime dependency (version compare is our own code; `packaging` is only
  used by the build-time notices script, where PyInstaller/pytest provide it).
- Secrets never appear in settings.json, logs, crash.log or dialogs.

## Review Focus

1. A declined or timed-out grant must not emit auth_state("twitch", False) — that
   drops chat to read-only → 1.2's PRF-8 test asserts no such emit and no reconnect.
2. The single-instance lock must be taken before Settings.load/MainWindow, or the
   second launch still writes settings.json → 2.2 tests that run() returns 0 without
   constructing MainWindow when the lock is held.
3. A malformed release list (not a list, entries without tag_name, a tag like
   "nightly", drafts) must be skipped, never raise into the event loop → 3.1 tests.
4. The notices script must evaluate environment markers, so platform-only packages
   appear only on their platform → 5.1 tests a marker that is false here.
5. A YouTube row with an emote name and a link keeps the emote image and gets the
   link → 4.1 tests it.

## 1. Twitch permissions

- [x] 1.1 Permission levels and the chooser — verify: uv run pytest tests/test_twitch_permissions.py tests/test_twitch_auth.py tests/test_usercard.py tests/test_main_window_twitch_signin.py -q passes

Covers: PRF-1, PRF-2, PRF-3, PRF-4, PRF-5, THM-7, TUF-9, PRF-16 · Test: scenario-first

Files: modify src/chattersyn/services/twitch/auth.py, src/chattersyn/ui/main_window.py,
src/chattersyn/ui/settings_dialog.py; create src/chattersyn/ui/twitch_permissions.py;
test tests/test_twitch_permissions.py (new), tests/test_twitch_auth.py,
tests/test_main_window_twitch_signin.py

Interfaces:
- Produces (auth.py): `LEVELS: dict[str, list[str]]` with keys "chat", "moderate",
  "channel" (cumulative, Global Constraints order); `SCOPES = LEVELS["channel"]`
  (kept as the full list); `level_for_scope(scope: str) -> str` ("moderate" or
  "channel"); `grant_scopes(missing: str, current: list[str]) -> list[str]` (the
  level's scopes plus `current`, level order first, extras after, no duplicates);
  `TwitchAuth.begin_flow(scopes: list[str] | None = None) -> str` (None = SCOPES).
- Produces (twitch_permissions.py): `class PermissionChooser(QDialog)` with
  `selected_level() -> str`; `choose_level(parent) -> str | None` (None on Cancel).
- Produces (main_window.py): `_connect_twitch() -> bool` (False when cancelled);
  `async _run_twitch_auth(scopes: list[str], grant: tuple[Tab, str] | None = None)`.

1. Tests: chooser has title "Connect Twitch", the three choice labels and lines
   verbatim, "Chat + moderate" checked (PRF-1); `begin_flow(LEVELS["chat"])` URL
   scope is exactly "chat:read chat:edit" (PRF-2); LEVELS["channel"] has the 15
   scopes in order (PRF-3) and includes the eleven twitch-mod-commands permissions
   (THM-7); LEVELS["moderate"] includes moderator:read:followers, chat:read,
   chat:edit, moderator:manage:banned_users (TUF-9); `_connect_twitch` with
   `choose_level` patched to None opens no browser and returns False (PRF-4); a
   saved login with all 15 scopes runs "/slow 5" without any row asking to grant
   or reconnect (PRF-5); a chat-level login's user card shows no follow row and no
   prompt (PRF-16). Run them. Expected: FAIL (ImportError / old behaviour).
2. Add LEVELS, level_for_scope, grant_scopes and the `scopes` parameter.
3. Build PermissionChooser: three QRadioButtons with their lines as QLabels,
   Continue (default) and Cancel.
4. MainWindow: `_connect_twitch` → `choose_level(self)`; None → return False; else
   start `_run_twitch_auth(LEVELS[level])` with asyncio.ensure_future (2.3 later
   swaps such calls for `spawn`) and return True. The menu item and the
   welcome panel call it; SettingsDialog shows "Sign-in started…" only when the
   callback returns True.
5. Run `uv run pytest -q`; update tests that asserted the old SCOPES request.
   Expected: PASS.
6. Commit `feat(twitch): choose permissions at sign-in`.

- [x] 1.2 Grant rows and the grant flow — verify: uv run pytest tests/test_twitch_permissions.py tests/test_main_window_mod_commands.py tests/test_main_window_moderation.py tests/test_main_window_pins.py -q passes

Covers: THM-6, THM-8, PRF-6, PRF-7, PRF-8, PRF-13, PRF-14, PRF-15, PRF-63, PIN-13, PIN-14 · Test: scenario-first

Files: modify src/chattersyn/ui/twitch_permissions.py, src/chattersyn/ui/twitch_commands.py,
src/chattersyn/ui/main_window.py, src/chattersyn/ui/pin_controller.py,
src/chattersyn/ui/chat_view.py, src/chattersyn/ui/tab.py; test
tests/test_twitch_permissions.py, tests/test_main_window_mod_commands.py,
tests/test_main_window_moderation.py, tests/test_main_window_pins.py

Interfaces:
- Consumes: `grant_scopes`, `level_for_scope`, `_run_twitch_auth` (1.1).
- Produces: `grant_link(command: str, scope: str) -> str` →
  "chattersyn:grant-twitch?command=<command>&scope=<scope>";
  `parse_grant_link(url: str) -> tuple[str, str] | None`;
  `grant_row(platform: Platform, channel: str, command: str, scope: str) -> Message`
  (system row; runs = text run + `TextRun("Grant permission", link=grant_link(...))`;
  plain = the full row text); `ChatView.internal_link_activated = Signal(str)` and
  `Tab.internal_link_activated = Signal(str)`; `MainWindow._on_internal_link(tab, url)`.

1. Tests: a mod lacking moderator:manage:chat_settings types "/slow" → no request,
   row text "ChatterSyn needs more Twitch permission for /slow. Grant permission"
   with a "Grant permission" link run (THM-6); not signed in keeps "Connect a Twitch
   account to moderate." (THM-8); chat-level "/announce hello" → the /announce row
   (PRF-14); user card Ban without moderator:manage:banned_users → the /ban row
   (PRF-13); a moderator lacking moderator:manage:chat_messages types "/unpin" → the
   /unpin row, while a non-mod still gets "Couldn't unpin the message: you're not
   allowed to pin in this channel." (PRF-15); clicking the /slow link from a
   chat-level login calls begin_flow with LEVELS["moderate"] (PRF-6), the /raid link
   from a moderate-level login with LEVELS["channel"] (PRF-7); a declined grant
   (wait_for_code → None) emits no auth_state False, never calls reconnect, and
   leaves the saved tokens unchanged (PRF-8); an approved grant adds "Twitch
   permission granted — try /raid again." to that tab and starts no raid (PRF-63);
   the existing /unpin (PIN-13) and /pin (PIN-14) tests stay as they are. Run them.
   Expected: the new tests FAIL, PIN-13/PIN-14 PASS.
2. Add grant_link, parse_grant_link, grant_row.
3. twitch_commands: the missing-scope branch adds grant_row; the
   MODERATION_SCOPE branch in main_window (card/typed ban, unban, timeout) does the
   same with the action's command name; pin_controller.unpin_current adds the
   /unpin grant row when the user has mod rights but lacks the scope.
4. ChatView.mousePressEvent: a "chattersyn:" link emits internal_link_activated;
   http(s) behaviour unchanged. Tab relays it from all three views; MainWindow
   connects it in add_tab.
5. `_on_internal_link`: parse; ensure_future `_run_twitch_auth(grant_scopes(scope,
   tokens.scopes), grant=(tab, command))`. In grant mode a None result returns
   without emitting auth_state; success adds the "granted" row after reconnect.
6. Run `uv run pytest -q`; update tests asserting "Reconnect your Twitch account".
   Expected: PASS.
7. Commit `feat(twitch): grant a missing permission from the row`.

- [x] 1.3 Disconnect revokes access — verify: uv run pytest tests/test_twitch_auth.py tests/test_youtube_auth.py tests/test_twitch_service.py tests/test_settings_dialog.py -q passes

Covers: PRF-9, PRF-10, PRF-11, PRF-12 · Test: scenario-first

Files: modify src/chattersyn/services/twitch/auth.py,
src/chattersyn/services/twitch/service.py, src/chattersyn/services/youtube/auth.py,
src/chattersyn/ui/main_window.py, src/chattersyn/ui/settings_dialog.py; test
tests/test_twitch_auth.py, tests/test_youtube_auth.py, tests/test_twitch_service.py,
tests/test_settings_dialog.py

Interfaces:
- Produces: `TwitchAuth.revoke(access_token: str) -> Awaitable[bool]` (POST
  https://id.twitch.tv/oauth2/revoke, form client_id + token; False on any error);
  `YouTubeAuth.revoke() -> Awaitable[bool]` (POST https://oauth2.googleapis.com/revoke,
  form token = refresh token, else access token; False on any error, never raises).

1. Tests (httpx MockTransport / fakes): Twitch disconnect sends the revoke for the
   stored access token and the store no longer has twitch_token (PRF-9); YouTube
   disconnect sends Google's revoke with the stored refresh token and the stored
   youtube_token is gone (PRF-10); with both transports raising ConnectError the
   tokens are still deleted and both statuses read "Not connected" (PRF-11);
   Settings → Accounts shows the note text verbatim under the YouTube Disconnect
   button (PRF-12). Run them. Expected: FAIL.
2. Add both revoke methods.
3. TwitchService.disconnect: read the stored tokens, clear as today, then start the
   revoke with asyncio.ensure_future (the UI never waits).
   MainWindow._disconnect_youtube_account: take the token, clear_token, then start
   auth.revoke on the taken token the same way.
4. Add the note QLabel (word-wrapped, grey) under the YouTube Disconnect row.
5. Run `uv run pytest -q`. Expected: PASS.
6. Commit `feat(accounts): disconnect revokes at Twitch and Google`.

## 2. First launch and the app shell

- [x] 2.1 Welcome panel, YouTube hint, empty channel name — verify: uv run pytest tests/test_welcome_panel.py tests/test_youtube_service.py tests/test_main_window_tabs.py -q passes

Covers: PRF-18, PRF-19, PRF-20, PRF-21, PRF-22, PRF-65 · Test: scenario-first

Files: create src/chattersyn/ui/welcome_panel.py; modify src/chattersyn/ui/tab.py,
src/chattersyn/ui/main_window.py, src/chattersyn/services/youtube/service.py; test
tests/test_welcome_panel.py (new), tests/test_youtube_service.py,
tests/test_main_window_tabs.py

Interfaces:
- Consumes: `_connect_twitch()` (1.1).
- Produces: `WelcomePanel(QWidget)` with signals `connect_twitch`, `connect_youtube`,
  `open_channel`; `Tab.set_welcome(visible: bool)`, `Tab.has_chat() -> bool`
  (a non-system message arrived); `MainWindow._update_welcome()`.

1. Tests: a fresh non-demo window with no accounts shows the panel in the Your
   Stream tab with the four texts verbatim (PRF-18); auth_state("twitch", True)
   hides it in every tab (PRF-19); a Twitch tab whose first chat message arrives
   shows its chat while the Your Stream tab keeps the panel; system rows added
   meanwhile are in the model and don't hide it (PRF-20); the panel's Connect Twitch
   calls `_connect_twitch` (chooser opens) (PRF-21); the service's status with no
   token and no key is exactly the hint text (PRF-22); `_new_twitch_tab` with an
   empty name opens no tab (PRF-65). Run them. Expected: FAIL.
2. WelcomePanel: centered title, three buttons, the line; signals per button.
3. Tab: panel is stack page 2; `set_welcome(True)` shows it unless has_chat();
   `add_message` of a non-system message sets has_chat and returns to the merged or
   side-by-side page.
4. MainWindow: `_update_welcome()` = no Twitch tokens and no YouTube tokens → every
   tab `set_welcome(True)`, else False; call it from add_tab and the auth_state
   handler. Panel signals → `_connect_twitch`, `_connect_youtube`,
   `_new_twitch_tab`. `_new_twitch_tab` returns on an empty name.
5. Replace the "YouTube needs an API key…" text with the hint; update tests that
   asserted it. Run `uv run pytest -q`. Expected: PASS.
6. Commit `feat(ui): welcome panel for new users`.

- [x] 2.2 One running copy — verify: uv run pytest tests/test_single_instance.py tests/test_app.py -q passes

Covers: PRF-36, PRF-37, PRF-38 · Test: scenario-first

Files: create src/chattersyn/core/single_instance.py; modify src/chattersyn/app.py; test
tests/test_single_instance.py (new), tests/test_app.py

Interfaces:
- Produces: `class SingleInstance(QObject)`: `__init__(lock_path: Path,
  server_name: str)`, `acquire() -> bool` (QLockFile tryLock; QLocalServer listen
  after `removeServer`), `notify_running() -> bool` (QLocalSocket sends b"raise"),
  signal `activation_requested`; `server_name_for(config_dir: Path) -> str` =
  "chattersyn-" + first 12 hex of sha1(str(config_dir)).

1. Tests (temp dir, unique names): a second instance's acquire() is False and its
   notify_running() makes the first emit activation_requested (PRF-36); the raise
   handler restores a minimized window and activates it (PRF-37); a lock file left
   by a dead PID doesn't block acquire() (PRF-38); `run()` with the lock held
   returns 0 without constructing MainWindow or saving settings (Review Focus 2).
   Run them. Expected: FAIL.
2. Implement SingleInstance (stale lock: QLockFile's dead-process detection,
   staleLockTime 0).
3. app.run: after QApplication and before Settings.load, acquire on
   config_dir()/"chattersyn.lock"; on False notify_running() and return 0; connect
   activation_requested to show/showNormal/raise_/activateWindow of the window.
4. Run `uv run pytest -q`. Expected: PASS.
5. Commit `feat(app): one running copy`.

- [x] 2.3 Errors, crash redaction, background jobs — verify: uv run pytest tests/test_errors.py tests/test_tasks.py tests/test_app.py -q passes

Covers: PRF-17, PRF-39, PRF-40, PRF-41, PRF-42 · Test: scenario-first

Files: create src/chattersyn/core/errors.py, src/chattersyn/core/tasks.py; modify
src/chattersyn/app.py, src/chattersyn/ui/main_window.py, every module ruff RUF006
flags, pyproject.toml (ruff: extend-select RUF006); test tests/test_errors.py,
tests/test_tasks.py (new)

Interfaces:
- Produces: `class ErrorReporter`: `__init__(crash_path: Path, show_dialog:
  Callable[[str], None])`, `report(exc_type, exc, tb) -> None`, `status_callback:
  Callable[[str], None] | None`; `tasks.spawn(coro) -> asyncio.Task` (strong
  reference until done); `tasks.cancel_all() -> Awaitable[None]`.

1. Tests: report() with a message containing "refresh_token=abc123def456" writes
   "refresh_token=<redacted>" to crash.log and passes the redacted text to the
   dialog (PRF-17); the first report shows one dialog mentioning crash.log
   (PRF-39); 50 reports → one dialog, 50 entries in crash.log, status_callback got
   "More errors — see the diagnostic log", and a report raised while the dialog is
   open opens none (PRF-40); a spawned task that nothing else references survives
   gc.collect() and finishes (PRF-41); cancel_all() cancels a task awaiting a never
   set Event (PRF-42). Run them. Expected: FAIL.
2. Implement ErrorReporter with applog.redact; app.py installs it as sys.excepthook
   with a QMessageBox dialog; MainWindow sets status_callback to a status bar
   message.
3. Implement spawn/cancel_all; app._main awaits cancel_all() after window.shutdown().
4. Replace every fire-and-forget `asyncio.ensure_future(...)` that ruff RUF006
   reports with `spawn(...)`; add RUF006 to ruff's extend-select.
5. Run `uv run ruff check src/ tests/` and `uv run pytest -q`. Expected: both pass.
6. Commit `fix(app): one error dialog, redacted crash log, tracked jobs`.

## 3. Update notice

- [x] 3.1 Release rules and notice texts — verify: uv run pytest tests/test_updates.py -q passes

Covers: PRF-28, PRF-29, PRF-30, PRF-31, PRF-32, PRF-33, PRF-35 · Test: scenario-first

Files: create src/chattersyn/services/updates.py; test tests/test_updates.py (new)

Interfaces:
- Produces: `parse_version(text: str) -> tuple[int, int, int, int] | None` (accepts
  an optional "v"; a final version sorts after its release candidates);
  `@dataclass Release(version: str, url: str)`; `pick_release(releases: object,
  current: str) -> Release | None` (url = the entry's html_url; skips drafts and
  malformed entries); `install_method(*, executable: Path, is_macos: bool,
  caskroom: Path = Path("/opt/homebrew/Caskroom/chattersyn")) -> str` ("apt",
  "homebrew" or "download"); `notice_text(version: str, method: str) -> str`.

1. Tests: 0.10.12 ignores 0.10.13rc1 (PRF-28); 0.10.13rc1 picks 0.10.13rc2 (PRF-29);
   0.10.13rc2 picks 0.10.13 (PRF-30); 0.10.13 with newest 0.10.13 → None (PRF-35);
   the three notice texts verbatim (PRF-31, PRF-32, PRF-33); install_method for
   /opt/chattersyn/chattersyn → "apt", macOS with the caskroom dir → "homebrew",
   otherwise "download"; a dict instead of a list, entries without tag_name, tag
   "nightly" and drafts are skipped (Review Focus 3). Run them. Expected: FAIL.
2. Implement the module (no Qt, no network).
3. Run `uv run pytest -q`. Expected: PASS.
4. Commit `feat(updates): release rules`.

- [x] 3.2 Daily check and the status-bar notice — verify: uv run pytest tests/test_update_notice.py tests/test_settings_dialog.py -q passes

Covers: PRF-23, PRF-24, PRF-25, PRF-26, PRF-27, PRF-34, PRF-64 · Test: scenario-first

Files: modify src/chattersyn/services/updates.py, src/chattersyn/config/settings.py,
src/chattersyn/ui/main_window.py, src/chattersyn/ui/settings_dialog.py; create
src/chattersyn/ui/update_notice.py; test tests/test_update_notice.py (new),
tests/test_settings_dialog.py

Interfaces:
- Consumes: `pick_release`, `install_method`, `notice_text` (3.1); `spawn` (2.3).
- Produces: `fetch_releases(client: httpx.AsyncClient) -> Awaitable[object]`;
  `CHECK_INTERVAL = 24 * 3600`; `due(last_check: float, now: float) -> bool`;
  settings DEFAULTS `"updates": {"check": True, "last_check": 0.0,
  "dismissed": ""}`; `UpdateNotice(QWidget)` (link label + ✕ button) with
  `show_release(text: str, url: str, version: str)` and signal `dismissed(str)`.

1. Tests (fake fetch counting calls, injected clock): first start requests once
   after the start delay (PRF-23); last_check 2 h ago → no request until 24 h after
   it (PRF-24); check off → no request ever (PRF-25); a fetch raising or returning
   garbage shows nothing (PRF-26); demo mode never fetches (PRF-27); ✕ stores the
   version in updates.dismissed and a restart shows no notice until a newer release
   (PRF-34); unticking "Check for new versions" hides a showing notice (PRF-64).
   Run them. Expected: FAIL.
2. fetch_releases with the User-Agent and URL from Global Constraints and the
   existing timeout style; `due`.
3. UpdateNotice as a permanent status-bar widget, hidden by default.
4. MainWindow: unless demo, spawn a loop: wait 10 s, then while running: if the
   setting is on and due → fetch, store last_check, pick, show unless dismissed;
   sleep until next due. _apply_settings hides the notice when the setting is off.
5. Settings → General: "Check for new versions" checkbox saved in accept().
6. Run `uv run pytest -q`. Expected: PASS.
7. Commit `feat(updates): daily check and notice`.

## 4. Display fixes

- [x] 4.1 Links, titles and screen-reader names — verify: uv run pytest tests/test_text.py tests/test_twitch_mapper.py tests/test_accessible_names.py tests/test_main_window_streams.py -q passes

Covers: PRF-43, PRF-44, PRF-45, PRF-46, PRF-47, PRF-48, PRF-49 · Test: scenario-first

Files: modify src/chattersyn/core/text.py, src/chattersyn/services/twitch/mapper.py,
src/chattersyn/ui/main_window.py, src/chattersyn/ui/tab_header.py,
src/chattersyn/ui/input_widget.py, src/chattersyn/ui/chat_view.py,
src/chattersyn/ui/pin_banner.py, src/chattersyn/ui/notebook.py; test
tests/test_text.py, tests/test_twitch_mapper.py, tests/test_main_window_streams.py,
tests/test_accessible_names.py (new)

Interfaces:
- Produces: `link_runs(text: str) -> list[TextRun]` in core/text.py (link words get
  `link=` with https:// added for www.; trailing punctuation becomes a separate plain
  run).

1. Tests: "www.example.com" in a Twitch message has link https://www.example.com,
   and clicking it opens that URL (PRF-43); "see https://example.com/page, thanks"
   links https://example.com/page and keeps "," plain (PRF-44); a YouTube row
   "https://example.com" gets a link run, and a YouTube row with a known emote name
   and a link keeps its ImageRun (PRF-45, Review Focus 5); title "Q&A <3
   <b>tonight</b>" shows exactly that text in the header, not bold (PRF-46); emote
   button accessibleName "Emote picker" (PRF-47); pin banner ✕ "Unpin" on the Twitch
   row and "Close" on the local row (PRF-48); chat pin button "Pin on Twitch" in
   real mode (PRF-49); every QAbstractButton in a demo MainWindow whose text has no
   letters has a non-empty accessibleName. Run them. Expected: FAIL.
2. link_runs; Twitch `_gap_runs` uses it; MainWindow `_render_youtube_emotes`
   applies link_runs to the plain text runs after emote rendering (also when no
   emote matched).
3. tab_header: `html.escape` the channel name and title.
4. Accessible names: emote button, chat pin button (set with its tooltip on every
   mode change: "Pin on Twitch" / "Pin for me only"), pin banner ✕, notebook "+"
   ("New tab"), and any other button the walk test reports.
5. Run `uv run pytest -q`. Expected: PASS.
6. Commit `fix(ui): links, titles and accessible names`.

## 5. Distribution and documents

- [x] 5.1 Licence notices in every build — verify: uv run pytest tests/test_gen_notices.py tests/test_build_deb.py tests/test_settings_dialog.py -q passes

Covers: PRF-50, PRF-51, PRF-52, PRF-53, PRF-54 · Test: scenario-first

Files: create scripts/gen_notices.py, packaging/licenses/LGPL-3.0.txt,
packaging/licenses/GPL-3.0.txt; modify chattersyn.spec, scripts/build_deb.py,
.github/workflows/build.yml, packaging/flatpak/net.redcyberdragon.ChatterSyn.yml,
src/chattersyn/config/paths.py, src/chattersyn/ui/settings_dialog.py; test
tests/test_gen_notices.py (new), tests/test_build_deb.py, tests/test_settings_dialog.py

Interfaces:
- Produces: `runtime_distributions(root: str = "chattersyn") -> list[Distribution]`
  (requirements followed recursively, markers evaluated with packaging.markers,
  extras ignored); `render(dists) -> tuple[str, list[str]]` (text, names without
  licence text; PySide6*, shiboken6 use packaging/licenses/*.txt); `main(argv) ->
  int` (writes the file; 1 and the missing names on stderr when any is missing);
  `notices_path() -> Path | None` in config/paths.py (Windows/Linux frozen: next to
  sys.executable; macOS frozen: ../Resources; Flatpak:
  /app/share/licenses/$FLATPAK_ID/; else None).

1. Tests: the rendered text has a PySide6 entry with the LGPL-3.0 text and a
   chattersyn-free list of this env's runtime packages (PRF-50); a requirement whose
   marker is false here is left out (Review Focus 4); a fake distribution with no
   licence file and no License-Expression → main returns 1 and names it (PRF-52);
   build_staging puts LICENSE at usr/share/doc/chattersyn/copyright and the notices
   file next to it (PRF-51); About shows "Open-source licences" when notices_path()
   returns a file and opens it via QDesktopServices (PRF-53), and hides it when None
   (PRF-54). Run them. Expected: FAIL.
2. Copy the GPL-3.0 and LGPL-3.0 texts from /usr/share/common-licenses/{GPL-3,LGPL-3}
   into packaging/licenses/.
3. Implement gen_notices.py (licence text from dist-info license files, else the
   License-Expression/License metadata with the file content it names).
4. chattersyn.spec: after COLLECT/BUNDLE copy build/THIRD-PARTY-NOTICES.txt and
   LICENSE next to the exe (dist/chattersyn) or into Contents/Resources; build.yml
   runs `uv run python scripts/gen_notices.py build/THIRD-PARTY-NOTICES.txt` before
   PyInstaller; build_deb.py stages both files; the Flatpak chattersyn module runs
   the script with the /app site-packages on PYTHONPATH and installs both into
   ${FLATPAK_DEST}/share/licenses/${FLATPAK_ID}/.
5. notices_path() and the About link.
6. Run `uv run pytest -q`. Expected: PASS.
7. Commit `feat(build): licence notices in every build`.

- [x] 5.2 Linux metadata and Homebrew uninstall — verify: uv run pytest tests/test_release_tools.py tests/test_gen_cask.py -q passes

Covers: PRF-55, PRF-56 · Test: scenario-first

Files: modify scripts/release_tools.py, packaging/linux/net.redcyberdragon.ChatterSyn.metainfo.xml,
packaging/homebrew/Casks/chattersyn.rb; test tests/test_release_tools.py,
tests/test_gen_cask.py

Interfaces:
- Produces: `add_metainfo_release(path: Path, version: str, date: str) -> None`,
  called by `set-version`.

1. Tests: set-version 0.10.13 on a temp copy adds `<release version="0.10.13"
   date="<today>">` as the first entry (PRF-55); the repo's metainfo newest entry
   equals pyproject's version; the generated cask's zap trashes
   ~/Library/Application Support/ChatterSyn and ~/Library/Caches/ChatterSyn besides
   the existing entries (PRF-56). Run them. Expected: FAIL.
2. Implement add_metainfo_release; add the current version's entry to the metainfo.
3. Add the two zap paths to the cask template.
4. Run `uv run pytest -q`. Expected: PASS.
5. Commit `fix(packaging): current metainfo release, complete brew zap`.

- [x] 5.3 Public documents — verify: uv run pytest tests/test_public_docs.py -q passes

Covers: PRF-57, PRF-58, PRF-59, PRF-60, PRF-61, PRF-62 · Test: scenario-first

Files: create SECURITY.md, .github/ISSUE_TEMPLATE/bug.yml,
.github/ISSUE_TEMPLATE/feature.yml, .github/ISSUE_TEMPLATE/config.yml; modify
site/privacy.html, site/index.html, README.md, pyproject.toml; test
tests/test_public_docs.py (new)

1. Tests (text checks): SECURITY.md links the private report page and asks not to
   open a public issue (PRF-57); bug.yml has required fields version, operating
   system, install method (dropdown with Homebrew, APT, Flatpak, Windows zip, macOS
   zip, From source) and what happened, plus an optional diagnostic-log field
   (PRF-58); config.yml has `blank_issues_enabled: false` and a contact link to the
   private report page, feature.yml requires one field (PRF-59); privacy.html
   mentions the OBS browser source, the update check and Settings → General, revoke
   on Disconnect and the private report page, and its "Last updated" date is not
   1 November 2026 (PRF-60); README and site/index.html carry the YouTube daily
   limit note with the own-key/own-app pointer (PRF-61); README "Settings and
   files" names folders for macOS, Windows, Linux and the Flatpak (PRF-62). Run
   them. Expected: FAIL.
2. Write the documents; settings folders from QStandardPaths' AppConfigLocation per
   OS (org "ChatterSyn", app "chattersyn").
3. pyproject: `asyncio_default_fixture_loop_scope = "function"`.
4. Run `uv run pytest -q`; the deprecation warning is gone. Expected: PASS.
5. Commit `docs: security policy, issue forms, privacy and README updates`.
