# mac-app-store — plan

## Goal

Every ChatterSyn release reaches App Store Connect as a sandboxed Mac App Store build.
The developer gets the setup checklist, checker, listing kit and release-tool reports
needed to submit it.

## Architecture

One build-time switch drives every in-app difference: `chattersyn.edition.APP_STORE`,
set only by a PyInstaller runtime hook inside the App Store bundle. The App Store
bundle is the existing PyInstaller build with:
- its own name, bundle ID and Info.plist;
- an arm64-only main executable;
- sandbox entitlements;
- inside-out signing (scripts/appstore_bundle.py).

A new `app-store` CI job builds the bundle and smoke-tests it under the sandbox on every
run (scripts/appstore_smoke.py). On pushed v* tags it also signs, packages, validates
and uploads the build, then prepares the App Store version through the App Store Connect
API (scripts/appstore_ci.py). App Store Connect itself is first exercised by the first
rc and stable tags, through /prerelease, /release and `release_tools.py verify`.

**Spec:** openspec/changes/mac-app-store/specs/ (app-store, update-notice, first-run,
distribution, public-docs); decisions in openspec/changes/mac-app-store/design.md.

## Global Constraints

- The Homebrew build stays as it is: chattersyn.app, com.chattersyn.app, Keychain
  service red-chattersyn, universal main executable, update check on.
- The App Store switch is set only inside the App Store bundle. Nothing at run time
  (environment, settings) turns it on or off (D30(a)).
- No password, API key or token SHALL be stored in the repository. Apple secrets live
  only in GitHub Actions secrets, and App Review credentials only in App Store Connect.
  Never print any of them.
- Commit or push only when the user explicitly asks. Never add a Co-Authored-By
  trailer (CLAUDE.md).
- A task is done only when `QT_QPA_PLATFORM=offscreen env -u VIRTUAL_ENV uv run pytest -q`
  and `env -u VIRTUAL_ENV uv run ruff check src/ tests/ scripts/` pass. CI runs the
  tests on Linux, with Qt offscreen on an 800×800 screen, so a test never calls a
  macOS-only tool (`security`, `codesign`, `lipo`); fake the `run` callable instead.
- Each new test names the scenario it pins in its docstring (`"""MAS-15."""`).
- Network and Keychain commands run unsandboxed. After any sandboxed session, run
  `chflags -R nohidden .venv` and then `uv run chattersyn --help` unsandboxed.
- No new dependency. JWTs and certificates use `cryptography`, already locked through
  google-auth; HTTP uses `httpx`.

## Review Focus

1. `prepare_version` never writes to a version that is waiting for review, in review,
   approved, or in a state it doesn't know. In task 3.1, the fake store fails any such
   write.
2. Distribution signing, the upload and version preparation run only on pushed v* tags
   with every Apple secret set, and no other job needs `app-store`. Task 3.3's workflow
   test pins both.
3. The App Store main executable is arm64-only, while PyInstaller's bootloader is
   universal. Task 2.1's `check` test pins it, and CI runs `check` on every build.
4. Saving Settings in the App Store build must leave a stored `updates.check` value
   untouched, since the checkbox is absent. Task 1.2 pins it.
5. What's New's 4,000-character limit counts the newlines between lines. Task 3.1 pins
   it with a line that ends exactly at the limit.

## 1. App Store edition in the app

- [x] 1.1 Edition switch, own Keychain service, fixed chat-log folder, no built-in Google client — verify: QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_edition.py tests/test_secrets.py tests/test_logger.py tests/test_youtube_auth.py tests/test_youtube_service.py passes

Covers: MAS-8, MAS-9, MAS-10, MAS-11, MAS-13, MAS-14 · Test: scenario-first

Files: create src/chattersyn/edition.py, tests/test_edition.py; modify
src/chattersyn/config/secrets.py, src/chattersyn/config/__init__.py,
src/chattersyn/services/logger.py, src/chattersyn/services/youtube/auth.py,
tests/conftest.py, tests/test_secrets.py, tests/test_logger.py,
tests/test_youtube_auth.py, tests/test_youtube_service.py

Interfaces:
- Produces: `chattersyn.edition` with:
  - `APP_STORE: bool = False`;
  - `BUNDLE_ID = "net.redcyberdragon.ChatterSyn"`;
  - `is_app_store() -> bool`, which reads `APP_STORE` at call time.

  App code calls `edition.is_app_store()` where it needs the answer and never does
  `from chattersyn.edition import APP_STORE`: a copied value would ignore the
  `app_store` fixture.
- Produces: `config.secrets.APP_STORE_SERVICE = "net.redcyberdragon.ChatterSyn"` and
  `config.secrets.service_name() -> str`; `SERVICE` stays "red-chattersyn". secrets.py
  is the only module that names the service.
- Produces: fixture `app_store` in tests/conftest.py, which runs
  `monkeypatch.setattr(edition, "APP_STORE", True)`. Every later app task uses it.

1. Write the tests:
   - `test_edition_defaults`: is_app_store() is False in a source run; BUNDLE_ID value.
   - test_secrets.py, with a fake keyring module that records (service, key):
     - `test_app_store_uses_its_own_keychain_service` (MAS-9): set, get and delete use
       "net.redcyberdragon.ChatterSyn".
     - `test_app_store_never_touches_red_chattersyn` (MAS-8): the fake keyring holds a
       "red-chattersyn" token; in the App Store build get() returns None and no call
       names "red-chattersyn".
     - `test_other_builds_keep_red_chattersyn`.
   - test_logger.py:
     - `test_app_store_ignores_logging_path` (MAS-10): with logging.path set to
       tmp/Documents, logs_root is config_dir()/"logs"; after two calls, caplog holds
       exactly one record that names logging.path.
     - `test_other_builds_use_logging_path` (MAS-11).
   - test_youtube_auth.py:
     - `test_app_store_has_no_builtin_client` (MAS-14): builtin_client_config() is
       None, and configured() is False with no own client.
     - `test_app_store_own_client_skips_the_relay` (MAS-14): after
       set_client_secrets() with a Google token_uri, the flow's client config and the
       credentials' token_uri never contain "chattersyn.redcyberdragon.net".
   - test_youtube_service.py `test_app_store_api_key_from_its_store` (MAS-13): an API
     key saved in the App Store build is the key the service reads (mirror
     test_api_key_reads_from_secrets_store).

   Run them. Expected: FAIL (ModuleNotFoundError: chattersyn.edition).
2. Create edition.py. Use service_name() in every keyring call of SecretsStore (get,
   set, delete, migrate_file_to_keyring), and export it from config/__init__.py.
3. `logs_root`: in the App Store build, return `config_dir() / "logs"`. When
   `logging.path` is set, log at INFO once per process: "logging.path is ignored in the
   App Store version; chat logs go to <path>". Tests reset the module's once-flag.
4. `builtin_client_config()` returns None when is_app_store().
5. Add the `app_store` fixture to tests/conftest.py.
6. Run the verify command, then the full suite and ruff. Expected: PASS.

- [x] 1.2 No update check in the App Store build — verify: QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_update_notice.py passes

Covers: PRF-23, PRF-24, PRF-25, PRF-26, PRF-27, MAS-63, MAS-64 · Test: scenario-first

Files: modify src/chattersyn/ui/main_window.py, src/chattersyn/ui/settings_dialog.py,
tests/test_update_notice.py

Interfaces:
- Consumes: `edition.is_app_store()`, fixture `app_store` (1.1).

1. Write the tests:
   - `test_app_store_never_checks` (MAS-63), mirroring test_demo_never_checks:
     updates.check True, last_check 0, the clock more than 24 h on; neither the start-up
     loop nor `_check_for_update` calls the fake fetch, and no notice shows.
   - `test_app_store_hides_the_switch` (MAS-64): the General page has no QCheckBox
     reading "Check for new versions".
   - `test_app_store_save_keeps_updates_check`: a stored False is still False after OK.

   Run them. Expected: FAIL.
2. main_window.py: don't spawn `_update_loop` when is_app_store(), and make
   `_check_for_update` return at once when is_app_store().
3. settings_dialog.py: create and add `_check_updates` only outside the App Store
   build. The save dict holds "updates.check" only when the checkbox exists.
4. Run the verify command. Expected: PASS. The PRF-23..27 tests are unchanged.

- [x] 1.3 App Store YouTube message on Connect YouTube — verify: QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_main_window_settings.py tests/test_welcome_panel.py passes

Covers: MAS-12, MAS-15, MAS-16, MAS-17, MAS-65, PRF-21 · Test: scenario-first

Files: create src/chattersyn/ui/app_store_youtube.py; modify
src/chattersyn/ui/main_window.py, tests/test_main_window_settings.py,
tests/test_welcome_panel.py

Interfaces:
- Consumes: `edition.is_app_store()`, fixture `app_store` (1.1).
- Produces in ui/app_store_youtube.py:
  - `MESSAGE: str`: the spec's App Store YouTube message, word for word;
  - `message_box(parent: QWidget) -> QMessageBox`: buttons "Use Own Google Client…"
    (AcceptRole) and "Close" (RejectRole);
  - `ask_use_own_client(parent: QWidget) -> bool`: True when the first button is
    pressed.

  main_window imports the module (`from . import app_store_youtube`) and calls
  `app_store_youtube.ask_use_own_client(self)`, so tests patch the module attribute.

1. Write the tests. Extend `_route` in test_main_window_settings.py with an App Store
   flag and a fake `ask_use_own_client` that records calls and returns a chosen value.
   - `test_app_store_without_client_shows_message` (MAS-15): File → "Connect YouTube
     Account…" shows the message; no picker opens and no sign-in starts.
   - `test_app_store_every_entry_point_shows_message` (MAS-15): the Dashboard YouTube
     section's `connect_clicked`, and Settings → Accounts' "Connect Account…" (a
     SettingsDialog built with `connect_youtube=win._connect_youtube`), each call the
     fake once.
   - `test_app_store_message_button_opens_picker` (MAS-16): the fake returns True, and
     the calls are ["file dialog"].
   - `test_app_store_with_saved_client_signs_in` (MAS-17): with configured=True, the
     calls are [("sign in", None)] and no message shows.
   - `test_app_store_message_box` (MAS-15): MESSAGE is the spec's text, and the two
     buttons read "Use Own Google Client…" and "Close".
   - `test_app_store_own_client_button_signs_in_with_picked_file` (MAS-12):
     QFileDialog.getOpenFileName returns a path, and `_use_own_youtube_client` calls
     `_run_youtube_auth` with that path.
   - test_welcome_panel.py `test_app_store_welcome_connect_youtube_shows_message`
     (MAS-65): the panel's "Connect YouTube", with no client saved, calls the fake.

   Run them. Expected: FAIL.
2. Create app_store_youtube.py.
3. In `MainWindow._connect_youtube`, the not-configured branch changes in the App
   Store build only: call `app_store_youtube.ask_use_own_client(self)`, and on True
   call `_use_own_youtube_client()`. Other builds still open the picker directly.
4. Run the verify command. Expected: PASS. The PRF-21 test is unchanged.

- [x] 1.4 Ko-fi links: Settings → About with the storefront check, README, site, FUNDING.yml — verify: QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_storefront.py tests/test_settings_dialog.py tests/test_public_docs.py passes

Covers: MAS-67, MAS-68, MAS-69, MAS-70, MAS-72, MAS-73 · Test: scenario-first

Files: create src/chattersyn/storefront.py, tests/test_storefront.py,
.github/FUNDING.yml; modify src/chattersyn/config/links.py,
src/chattersyn/ui/settings_dialog.py, README.md, site/index.html,
tests/test_settings_dialog.py, tests/test_public_docs.py

Interfaces:
- Consumes: `edition.is_app_store()`, fixture `app_store` (1.1).
- Produces: `links.KOFI = "https://ko-fi.com/redcyberdragon"`.
- Produces in storefront.py:
  - `country_code() -> str | None`: ISO 3166-1 alpha-3, such as "USA"; None off macOS
    or on any failure;
  - `kofi_allowed() -> bool`: True outside the App Store build without reading the
    storefront; inside it, `country_code() == "USA"`.

1. Write the tests:
   - test_storefront.py:
     - `test_not_macos_is_unknown`: sys.platform "linux" gives None.
     - `test_failure_is_unknown`: `_storekit_country` raises, and country_code() is
       None.
     - `test_kofi_allowed_outside_app_store`: True, and the storefront is never read.
     - `test_kofi_app_store_usa`, `test_kofi_app_store_gbr`,
       `test_kofi_app_store_unknown`.
   - test_settings_dialog.py:
     - `test_about_kofi_in_other_builds` (MAS-67): "Support ChatterSyn on Ko-fi" with
       href links.KOFI.
     - `test_about_kofi_app_store_us` (MAS-68): storefront "USA".
     - `test_about_no_kofi_app_store_other` (MAS-69): with "GBR", no text or href in
       the dialog contains "ko-fi", case-insensitive.
     - `test_about_no_kofi_app_store_unknown` (MAS-70): storefront None.
     - `test_storefront_read_each_open`: in the App Store build, two dialogs give two
       country_code() calls.
   - test_public_docs.py:
     - `test_kofi_in_readme_and_site` (MAS-72): README.md and site/index.html link
       https://ko-fi.com/redcyberdragon.
     - `test_funding_yml` (MAS-73): `ko_fi: redcyberdragon`.

   Run them. Expected: FAIL.
2. storefront.py: `_storekit_country() -> str | None` via ctypes:
   - load libobjc and /System/Library/Frameworks/StoreKit.framework/StoreKit;
   - call SKPaymentQueue's `defaultQueue`, then `storefront`, `countryCode` and
     `UTF8String`, and read the result with `ctypes.string_at`;
   - on each call, set `objc_msgSend`'s restype to c_void_p and its argtypes to
     [c_void_p, c_void_p];
   - a nil anywhere returns None.

   `country_code()` returns None off darwin and on any exception, logging at DEBUG.
3. `_build_about`: when `storefront.kofi_allowed()`, add a label after the links label
   that links "Support ChatterSyn on Ko-fi" to links.KOFI (open external links).
   `_build_about` runs once per SettingsDialog, and each open builds a new dialog.
4. README.md gets a "## Support ChatterSyn" section with the Ko-fi link, before
   "## Development". The footer paragraph in site/index.html gets "Support ChatterSyn
   on Ko-fi". .github/FUNDING.yml holds `ko_fi: redcyberdragon`.
5. Run the verify command. Expected: PASS.

- [x] 1.5 Quit waits for the shutdown — verify: QT_QPA_PLATFORM=offscreen uv run pytest -q tests/test_main_window_quit.py tests/test_main_window_dashboard.py passes

Covers: MAS-74 · Test: reproduce-first

Files: create tests/test_main_window_quit.py; modify src/chattersyn/ui/main_window.py

Interfaces:
- Consumes: app._main's quit protocol (quitOnLastWindowClosed off; the async shutdown
  starts on lastWindowClosed, and its end stops the event loop).
- Produces: nothing new.

1. Write `test_quit_request_waits_for_the_shutdown` (MAS-74) in
   tests/test_main_window_quit.py: a shown demo MainWindow, quitOnLastWindowClosed off
   as in app._main; inside `qapp.exec()`, one timer sends QEvent.Quit to the
   application and a second one, 500 ms later, calls `qapp.exit(42)`. Assert that
   exec() returns 42, lastWindowClosed fired once, and the window is hidden.
2. Run it. Expected: FAIL, exec() returns 0: Qt's own Quit handling stops the loop at
   once, which in the app aborts app._main's shutdown.
3. In `MainWindow.eventFilter`, after `self._dashboard_host.quitting()`, call
   `QApplication.closeAllWindows()` and return True, so Qt's own handling (close every
   window, then exit(0)) never runs.
4. Run the verify command. Expected: PASS, TDB-13 included.

## 2. Sandboxed bundle

- [x] 2.1 App Store bundle: Info.plist, versions, entitlements, signing, checks and the local test build — verify: uv run pytest -q tests/test_appstore_bundle.py tests/test_gen_notices.py passes, and `uv run --group build python scripts/build.py --app-store` gives a sandboxed dist/appstore/ChatterSyn.app on this Mac

Covers: MAS-1, MAS-2, MAS-3, MAS-34, MAS-66, PRF-50, PRF-51, PRF-52 · Test: scenario-first

Files: create scripts/appstore_bundle.py, packaging/appstore/ChatterSyn.entitlements,
packaging/appstore/rthook_app_store.py, tests/test_appstore_bundle.py; modify
chattersyn.spec, scripts/build.py

Interfaces:
- Consumes: `chattersyn.edition.APP_STORE`, `BUNDLE_ID` (1.1).
- Produces in scripts/appstore_bundle.py:
  - constants: `APP_NAME = "ChatterSyn.app"`, `BUNDLE_ID` (equal to edition's),
    `ENTITLEMENTS: Path`, `RUNTIME_HOOK: Path`;
  - `bundle_version(version: str) -> str`;
  - `ci_build_number(run_number: str, run_attempt: str) -> str`;
  - `info_plist(version: str, build_number: str) -> dict`, including
    CFBundleIdentifier;
  - `distribution_entitlements(profile: dict) -> dict`;
  - `nested_code(app: Path) -> list[Path]`;
  - `sign(app: Path, identity: str, entitlements: Path, run=subprocess.run) -> None`;
  - `check(app: Path, run=subprocess.run) -> list[str]`, which returns problems;
  - CLI: `sign-adhoc APP`, `sign-distribution APP --identity NAME --profile FILE`,
    `check APP` (prints the problems and exits 1 when there are any).
- Produces: the build-time environment `CHATTERSYN_APP_STORE=1` and
  `CHATTERSYN_BUILD_NUMBER`, read by chattersyn.spec. The bundle goes to
  dist/appstore/ChatterSyn.app (`--distpath dist/appstore --workpath build/appstore`).

1. Write the tests:
   - `test_info_plist_declarations` (MAS-1): CFBundleIdentifier
     net.redcyberdragon.ChatterSyn, CFBundleName and CFBundleDisplayName ChatterSyn,
     LSApplicationCategoryType public.app-category.social-networking,
     ITSAppUsesNonExemptEncryption False, LSMinimumSystemVersion "14.4".
   - `test_check_flags_universal_and_unsandboxed` (MAS-1): in a tmp bundle with the
     right Info.plist and notices, a fake `run` answers `lipo -archs` with "x86_64 arm64"
     and `codesign -d --entitlements - --xml` with a plist that lacks app-sandbox.
     check() names both. With "arm64" and app-sandbox true, it returns [].
   - `test_rc_versions` (MAS-2): bundle_version("0.10.17rc2") is "0.10.17", and
     ci_build_number("512", "1") is "512.1".
   - `test_rerun_build_number` (MAS-3): ("512", "2") gives "512.2".
   - `test_entitlements_file`: exactly app-sandbox, network.client, network.server and
     files.user-selected.read-only, all True.
   - `test_distribution_entitlements_add_identity`: a profile whose application-identifier
     is "TEAM123456.net.redcyberdragon.ChatterSyn" and team-identifier "TEAM123456"
     gives both plus the four sandbox keys.
   - `test_sign_inside_out`: a tmp bundle holding a .so, a .dylib, a .framework, a
     symlink to the .dylib and the main executable. The fake `run` records the codesign
     calls:
     - nested code comes first, deepest first, without --entitlements;
     - the symlink is never signed;
     - the app comes last, with --entitlements.
   - `test_check_reports_missing_notices` (MAS-66): check() names
     THIRD-PARTY-NOTICES.txt for a bundle without it.
   - `test_build_script_app_store` (MAS-34): `build.main(["--app-store"])` with a fake
     `_run`. The pyinstaller call gets CHATTERSYN_APP_STORE=1,
     CHATTERSYN_BUILD_NUMBER=0 and --distpath dist/appstore; signing uses identity "-"
     with ENTITLEMENTS; no command contains "altool".

   Run them. Expected: FAIL.
2. Write ChatterSyn.entitlements (the four keys) and rthook_app_store.py
   (`import chattersyn.edition as e; e.APP_STORE = True`). The ad-hoc signature
   leaves out application-identifier and team-identifier: they need the provisioning
   profile (discovery #182; step 7 confirms the app launches without them).
3. Implement appstore_bundle.py:
   - `nested_code`: every Mach-O file under Contents/ (magic numbers
     0xfeedfacf/0xcffaedfe/0xcafebabe/0xbebafeca) except
     Contents/MacOS/<CFBundleExecutable>, plus every *.framework directory. Symlinks
     are skipped. Deepest path first.
   - `sign`: run `xattr -cr`, then `codesign --force --sign ID` on each nested item,
     then `codesign --force --sign ID --entitlements FILE` on the app.
   - `sign-distribution`: copy the profile to Contents/embedded.provisionprofile,
     decode it with `security cms -D -i`, write `distribution_entitlements` to a temp
     plist, then sign.
   - `check`:
     - the info_plist values, except the two version keys;
     - `lipo -archs` on the main executable gives exactly "arm64";
     - the signature's entitlements (`codesign -d --entitlements - --xml APP`) have
       app-sandbox true;
     - THIRD-PARTY-NOTICES.txt and LICENSE are in Contents/Resources.
4. chattersyn.spec: when CHATTERSYN_APP_STORE is "1":
   - `runtime_hooks=[RUNTIME_HOOK]`;
   - EXE gets `target_arch="arm64"`. PyInstaller 6.22.3's bootloader is universal
     (x86_64 + arm64). Its SDK, 26.2, meets Apple's minimum, so it isn't rebuilt;
   - BUNDLE named APP_NAME with bundle_identifier BUNDLE_ID and
     `info_plist(VERSION, os.environ["CHATTERSYN_BUILD_NUMBER"])`; a missing build
     number stops the build with a message;
   - the notices are copied into ChatterSyn.app/Contents/Resources.

   Other builds are unchanged.
5. scripts/build.py: `main(argv)` takes a `--app-store` flag. It sets
   CHATTERSYN_APP_STORE=1 and CHATTERSYN_BUILD_NUMBER=0, runs pyinstaller with
   --distpath dist/appstore --workpath build/appstore, then
   `appstore_bundle.sign(app, "-", ENTITLEMENTS)`. It never uploads.
6. Run the verify tests. Expected: PASS. PRF-50..52 in test_gen_notices.py are
   unchanged.
7. Unsandboxed, on this Mac:
   - run `uv run --group build python scripts/build.py --app-store`;
   - run `uv run python scripts/appstore_bundle.py check dist/appstore/ChatterSyn.app`;
   - run `open dist/appstore/ChatterSyn.app`.

   Expected: check prints no problems; the app opens;
   ~/Library/Containers/net.redcyberdragon.ChatterSyn exists. If the ad-hoc app won't
   launch, record it with `grillspec note blocker` and stop; don't work around it.

## 3. Apple pipeline

- [x] 3.1 What's New text and App Store version preparation — verify: uv run pytest -q tests/test_appstore_ci.py passes

Covers: MAS-22, MAS-23, MAS-24, MAS-25, MAS-26, MAS-27, MAS-28, MAS-29, MAS-30, MAS-31 · Test: scenario-first

Files: create scripts/appstore_ci.py, tests/test_appstore_ci.py

Interfaces:
- Consumes: `update_readme_release.START` and `END` (existing).
- Produces in scripts/appstore_ci.py:
  - `whats_new(readme: str) -> str`, which raises ValueError when the markers are
    missing;
  - `Version(id, version_string, state)`;
  - App Store Connect `appVersionState` sets:
    - `EDITABLE = {PREPARE_FOR_SUBMISSION, DEVELOPER_REJECTED, REJECTED, METADATA_REJECTED, INVALID_BINARY}`;
    - `RELEASED = {READY_FOR_DISTRIBUTION, REPLACED_WITH_NEW_VERSION}`;
    - every other state counts as in flight: WAITING_FOR_REVIEW, IN_REVIEW,
      READY_FOR_REVIEW, ACCEPTED, PENDING_DEVELOPER_RELEASE, PENDING_APPLE_RELEASE,
      PROCESSING_FOR_DISTRIBUTION, WAITING_FOR_EXPORT_COMPLIANCE, and any state Apple
      adds later;
  - a `Store` protocol:
    - `app_id(bundle_id) -> str | None`;
    - `build(app_id, version, build_number) -> tuple[str, str] | None` (id, processingState);
    - `versions(app_id) -> list[Version]`;
    - `create_version(app_id, version) -> str`;
    - `rename_version(version_id, version)`;
    - `attach_build(version_id, build_id)`;
    - `set_whats_new(version_id, text)`;
  - `AppStoreConnect(key_id: str, issuer_id: str, private_key: bytes, *, client: httpx.Client | None = None, clock=time.time)`:
    implements Store, adds `token() -> str`, and raises `AppStoreConnectError(status, detail)`;
  - `prepare_version(store, *, bundle_id, version, build_number, notes, sleep=time.sleep, clock=time.monotonic, timeout=3600.0, poll=60.0) -> list[tuple[str, str]]`
    returns (title, message) notices;
  - `notice(title, message) -> str` returns "::notice title=T::M";
  - CLI: `whats-new README` and
    `prepare-version --version X.Y.Z --build-number N --readme README.md`. The key comes
    from env APPSTORE_API_KEY_P8 (the .p8 text), APPSTORE_API_KEY_ID and
    APPSTORE_API_ISSUER_ID.
- Produces the notices that 5.1 reads:
  - "App Store version" / "Prepared X.Y.Z" or "Not prepared: <reason>";
  - "What's New" / "Left empty: no version has been released on the App Store yet".

1. Write the What's New tests:
   - `test_plain_text` (MAS-28): the block holds "## Latest release: v0.10.17 (…)",
     "### New", "- **Edit your YouTube stream:** change the title", a nested
     "  - item", a `code` span and a [link](https://x). The result has the lines
     "New", "• Edit your YouTube stream: change the title" and "  • item"; the code
     keeps its text without backticks and the link its text without the URL. No
     "Latest release" heading and no "Older releases and downloads" line remain.
   - `test_kofi_lines_dropped` (MAS-29): lines matching `ko-?fi`, case-insensitive
     ("Ko-fi", "ko-fi.com/…", "KO-FI", "Kofi"), are gone.
   - `test_long_notes_cut_on_whole_lines` (MAS-30): 5,000 characters of notes give at
     most 4,000, newlines counted, ending with a complete source line. A line that ends
     exactly at 4,000 is kept.
   - `test_missing_markers`: ValueError.

   Run them. Expected: FAIL.
2. Implement `whats_new`: only the text between START and END; three or more blank
   lines collapse to one; the result is stripped.
3. Write the `prepare_version` tests, using an in-memory `FakeStore` that raises
   AssertionError on any write to a version that isn't in EDITABLE:
   - `test_first_release_renames_open_1_0` (MAS-22): versions [1.0
     PREPARE_FOR_SUBMISSION] and a VALID build → renamed to 0.10.17, build attached,
     notice "Prepared 0.10.17".
   - `test_unsent_version_renamed` (MAS-23): 0.10.17 PREPARE_FOR_SUBMISSION → 0.10.18.
   - `test_rejected_version_reused` (MAS-24): 0.10.18 REJECTED → 0.10.19.
   - `test_new_version_after_release` (MAS-25): [0.10.17 READY_FOR_DISTRIBUTION] →
     0.10.18 created, with What's New set to the notes.
   - `test_in_review_leaves_notice` (MAS-26): [0.10.17 WAITING_FOR_REVIEW] → no
     writes; notice "Not prepared: 0.10.17 is waiting for review".
   - `test_unknown_state_leaves_notice`: [0.10.17 SOME_NEW_STATE] → no writes; notice
     "Not prepared: 0.10.17 is some new state".
   - `test_slow_processing` (MAS-27): the build is first None, then stays PROCESSING
     past the timeout (fake clock and sleep) → notice "Not prepared: Apple hasn't
     processed build 512.1 after 60 minutes"; no writes.
   - `test_whats_new_empty_before_first_release` (MAS-31): no RELEASED version →
     set_whats_new is never called, and the "What's New" notice appears.

   Run them. Expected: FAIL.
4. Implement `prepare_version`:
   - Poll `store.build` every `poll` seconds while it is None or PROCESSING, until
     VALID. FAILED or INVALID raises. Past `timeout`, return the notice.
   - Then read the versions. The open version is the one whose state isn't in
     RELEASED.
   - An open version that isn't in EDITABLE → notice "Not prepared: <version> is
     <state in lower-case words>", and no writes.
   - An EDITABLE open version → rename it when its number differs. No open version →
     create one.
   - Attach the build. Set What's New only when some version is in RELEASED.
5. Write the AppStoreConnect tests with httpx.MockTransport:
   - `test_token_is_es256`: header kid and alg; payload iss, aud "appstoreconnect-v1"
     and exp ≤ iat + 1200; the signature verifies with a generated P-256 key's public
     key.
   - `test_rename_patches_version_string`: PATCH /v1/appStoreVersions/{id} with
     attributes.versionString.
   - `test_create_version_body`: POST /v1/appStoreVersions with platform MAC_OS,
     versionString and the app relationship.
   - `test_attach_build`: PATCH /v1/appStoreVersions/{id}/relationships/build.
   - `test_set_whats_new_en_us`: GET /v1/appStoreVersions/{id}/appStoreVersionLocalizations,
     then PATCH the en-US entry's whatsNew.

   Run them. Expected: FAIL.
6. Implement AppStoreConnect against https://api.appstoreconnect.apple.com:
   - `app_id`: GET /v1/apps?filter[bundleId]=…;
   - `build`: GET /v1/builds?filter[app]=…&filter[version]=N&filter[preReleaseVersion.version]=X.Y.Z;
   - `versions`: GET /v1/apps/{id}/appStoreVersions?filter[platform]=MAC_OS&limit=200;
   - the JWT is signed with cryptography's ECDSA P-256/SHA-256, and the DER signature
     is converted to raw r‖s; the token is renewed after 15 minutes;
   - HTTP errors raise AppStoreConnectError.
7. The `prepare-version` CLI prints one notice line each, exits 0 when there are only
   notices and 1 on AppStoreConnectError. Run the verify command. Expected: PASS.

- [x] 3.2 Setup checker for the Apple files — verify: uv run pytest -q tests/test_appstore_check.py passes

Covers: MAS-41, MAS-42, MAS-43, MAS-44, MAS-45, MAS-46, MAS-47, MAS-48 · Test: scenario-first

Files: create scripts/appstore_files.py, scripts/appstore_check.py,
tests/test_appstore_check.py

Interfaces:
- Consumes: `AppStoreConnect` and `AppStoreConnectError` (3.1); `BUNDLE_ID` from
  appstore_bundle (2.1).
- Produces in scripts/appstore_files.py:
  - `CertInfo(common_name, kind, team_id, not_after, sha1)` and
    `load_p12(data: bytes, password: str) -> CertInfo`. `kind` is:
    - "Apple Distribution" for a CN starting "Apple Distribution:" or
      "3rd Party Mac Developer Application:";
    - "Mac Installer Distribution" for "3rd Party Mac Developer Installer:" or
      "Mac Installer Distribution:";
    - otherwise, the CN's text before ":".
  - `ProfileInfo(bundle_id, team_id, mac_app_store, expires, cert_sha1s)`,
    `decode_profile(path: Path, run=subprocess.run) -> dict` and
    `profile_info(plist: dict) -> ProfileInfo`.
- Produces in scripts/appstore_check.py:
  - `Check(ok: bool, text: str)`;
  - `run_checks(dist, installer, profile, app_lookup: Callable[[], str | None], now: datetime) -> list[Check]`;
  - `main(argv=None, getpass=getpass.getpass, out=print) -> int`, with options
    `--dist-p12 --installer-p12 --profile --api-key-p8 --key-id --issuer-id`.

1. Write the tests. Fixtures generate self-signed certificates with cryptography
   (subject CN plus OU=TEAM123456, chosen expiry), saved as password-protected .p12
   files. Profiles are plist dicts passed to `profile_info`, holding:
   - Entitlements application-identifier "TEAM123456.<bundle id>";
   - TeamIdentifier ["TEAM123456"] and Platform ["OSX"];
   - ExpirationDate and DeveloperCertificates [DER].

   `main` tests monkeypatch `appstore_check.decode_profile` and
   `appstore_check.AppStoreConnect`.

   Tests:
   - `test_wrong_bundle_id` (MAS-41): "com.chattersyn.app, not
     net.redcyberdragon.ChatterSyn", exit 1.
   - `test_not_a_mac_app_store_profile` (MAS-41): ProvisionsAllDevices (Developer ID)
     or ProvisionedDevices (development) → "not a Mac App Store profile", exit 1.
   - `test_profile_without_certificate` (MAS-42): the profile lacks the given Apple
     Distribution certificate, exit 1.
   - `test_wrong_certificate_type` (MAS-43): a Developer ID Application certificate
     names "Developer ID Application", exit 1.
   - `test_expired_profile` (MAS-44): prints the expiry date, exit 1.
   - `test_api_key_refused` (MAS-45): app_lookup raises AppStoreConnectError with 401
     or 403 → "API key was refused", exit 1.
   - `test_no_app_record` (MAS-46): app_lookup returns None → "create the app record
     first", exit 1.
   - `test_everything_matches` (MAS-47): every check ok, three expiry dates printed,
     exit 0.
   - `test_passwords_stay_private` (MAS-48): `main` calls a fake getpass twice, each
     prompt naming its certificate; the output holds neither password, nor the .p8
     text, nor a token.

   Run them. Expected: FAIL.
2. Implement appstore_files.py:
   - `pkcs12.load_key_and_certificates`; the team ID comes from the subject OU; the
     SHA-1 is taken over the DER;
   - `mac_app_store`: "OSX" in Platform, no ProvisionedDevices and no true
     ProvisionsAllDevices;
   - `bundle_id`: the application-identifier minus "<team>.".
3. Implement `run_checks` and `main`:
   - `main` asks for both passwords with getpass and reads the .p8 bytes;
   - `app_lookup = lambda: AppStoreConnect(...).app_id(BUNDLE_ID)`; any other
     AppStoreConnectError gives "FAIL: App Store Connect answered HTTP <status>";
   - output lines are "ok: …" or "FAIL: …", plus "expires: <name> <YYYY-MM-DD>" three
     times.
4. Run the verify command. Expected: PASS.

- [x] 3.3 Sandbox smoke test and the App Store job in CI — verify: uv run pytest -q tests/test_appstore_ci.py tests/test_appstore_smoke.py tests/test_appstore_workflow.py passes, and a manual run of build.yml on a pushed branch shows app-store green with "smoke OK" and its tag-only steps skipped

Covers: MAS-4, MAS-5, MAS-6, MAS-7, MAS-18, MAS-19, MAS-20, MAS-21, MAS-32, MAS-33 · Test: scenario-first

Files: create scripts/appstore_smoke.py, tests/test_appstore_smoke.py,
tests/test_appstore_workflow.py; modify .github/workflows/build.yml,
scripts/appstore_ci.py, tests/test_appstore_ci.py

Interfaces:
- Consumes: the appstore_bundle CLI (2.1), the prepare-version CLI (3.1),
  `appstore_files.load_p12` (3.2).
- Produces in scripts/appstore_smoke.py:
  - `CONTAINER_ID = "net.redcyberdragon.ChatterSyn"`;
  - `stays_up(cmd: list[str], seconds: float, env: dict) -> subprocess.Popen | None`:
    the process when it still runs after `seconds`, else None;
  - `container_problems(home: Path) -> list[str]`;
  - `second_copy_exits(cmd: list[str], env: dict, timeout: float = 15.0) -> bool`:
    True when a second copy exits with status 0 within `timeout`; otherwise it is
    killed;
  - `enable_overlay(settings_path: Path) -> None`;
  - `overlay_answers(url: str, timeout: float = 20.0) -> bool`;
  - `main(argv=None, *, seconds: float = 12.0, home: Path | None = None) -> int`
    (CLI: `appstore_smoke.py APP`).
- Produces in scripts/appstore_ci.py:
  - `APPLE_SECRETS = ("APPSTORE_DIST_CERT_P12", "APPSTORE_DIST_CERT_PASSWORD", "APPSTORE_INSTALLER_CERT_P12", "APPSTORE_INSTALLER_CERT_PASSWORD", "APPSTORE_PROFILE", "APPSTORE_API_KEY_P8", "APPSTORE_API_KEY_ID", "APPSTORE_API_ISSUER_ID")`.
    The .p12 files and the profile are base64-encoded; APPSTORE_API_KEY_P8 holds the
    .p8 file's text.
  - `missing_secrets(env) -> list[str]`.
  - CLI `check-secrets`: appends ready=true or ready=false to $GITHUB_OUTPUT; when
    false, prints the notice "App Store skipped" / "Missing Apple secrets: A, B".
  - CLI `cert-name P12` (password in env P12_PASSWORD): prints the CN.
- Produces: job `app-store` and the notice "App Store upload" / "Uploaded X.Y.Z build
  N (TestFlight)", both read by 5.1. X.Y.Z is the bundle's CFBundleShortVersionString.

1. Write the smoke tests in test_appstore_smoke.py. Fake apps are `/bin/sh` scripts at
   APP/Contents/MacOS/chattersyn, so the tests also run on Linux.
   - `test_early_exit_fails` (MAS-32): a fake that runs `exit 3` →
     `main([app], seconds=0.5, home=tmp)` returns 1 and prints "app exited early".
   - `test_container_problems` (MAS-7):
     - a chattersyn.lock and a diagnostics folder under
       home/Library/Containers/net.redcyberdragon.ChatterSyn → [];
     - also home/Library/Preferences/chattersyn, home/Library/Application
       Support/ChatterSyn or home/Library/Caches/ChatterSyn → a problem naming it;
     - no lock in the container → a problem.
   - `test_second_copy_that_stays_fails` (MAS-6): a fake that sleeps →
     second_copy_exits(..., timeout=0.5) is False; one that runs `exit 0` → True.
   - `test_enable_overlay_keeps_other_settings` (MAS-5): {"theme": "light",
     "browser_source": {"port": 17830}} gains browser_source.enabled true and keeps
     the rest; a missing file is created.
   - `test_overlay_answers` (MAS-5): an http.server thread on a free port answering
     /chat with 200 → True; a closed port with timeout 0.5 → False.

   Then, in test_appstore_ci.py:
   - `test_missing_secrets_named` (MAS-21): 3 of 8 set → the other 5, in
     APPLE_SECRETS order.
   - `test_check_secrets_output` (MAS-21): GITHUB_OUTPUT gets "ready=false", stdout
     has the notice, exit 0.
   - `test_all_secrets_ready`.

   And text checks on build.yml in test_appstore_workflow.py (no PyYAML in the lock):
   - `test_app_store_job_runs_on_every_ci_run` (MAS-33): job `app-store` exists on
     macos-15 with no job-level `if:`.
   - `test_upload_only_on_pushed_tags` (MAS-18, MAS-19): every step that runs
     check-secrets, the keychain, cert-name, sign-distribution, productbuild, altool
     or prepare-version carries `github.event_name == 'push' && startsWith(github.ref,
     'refs/tags/v')`. prepare-version also carries `!contains(github.ref_name, 'rc')`.
   - `test_no_job_needs_app_store` (MAS-20).
   - `test_smoke_runs_after_adhoc_signing` (MAS-32): sign-adhoc, then
     `appstore_bundle.py check`, then `scripts/appstore_smoke.py`, in that order.

   Run them. Expected: FAIL.
2. Implement appstore_smoke.py. Every app run uses
   `cmd = [APP/Contents/MacOS/chattersyn, "--demo"]` and the environment plus
   QT_QPA_PLATFORM=offscreen and HOME=home. `main`:
   1. `stays_up(cmd, seconds)` is None → print "app exited early", return 1 (MAS-32).
   2. Print each of `container_problems(home)` and return 1 if there are any (MAS-7).
   3. `second_copy_exits(cmd)` is False, or the first copy has stopped → print "a
      second copy kept running", return 1. The app's own lock lives in the container,
      so this runs it under the sandbox (MAS-6).
   4. Stop the first copy. `enable_overlay(<folder holding chattersyn.lock>/settings.json)`.
      Start the app again. `overlay_answers("http://localhost:17830/chat")` is False →
      print "OBS browser source didn't answer", return 1. This proves loopback
      listeners work under the sandbox, which covers MAS-5 and the 127.0.0.1 redirect
      listener behind MAS-4.
   5. Stop it, print "smoke OK", return 0.
3. Implement `missing_secrets`, `check-secrets` and `cert-name`.
4. build.yml gets job `app-store`: macos-15, timeout-minutes 100, no `needs`. TAG below
   means `github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')`.

   On every run:
   - checkout, setup-python 3.13, setup-uv, `uv sync --group build --locked`, Stamp
     version and Generate icons, as in the build job;
   - set BUILD_NUMBER=${{ github.run_number }}.${{ github.run_attempt }};
   - pyinstaller with CHATTERSYN_APP_STORE=1, CHATTERSYN_BUILD_NUMBER=$BUILD_NUMBER,
     --distpath dist/appstore and --workpath build/appstore;
   - `appstore_bundle.py sign-adhoc`, then `check`, then
     `uv run python scripts/appstore_smoke.py dist/appstore/ChatterSyn.app`.

   On TAG, with `if: TAG && steps.secrets.outputs.ready == 'true'` except where noted:
   - `check-secrets` (id `secrets`, `if: TAG`, with the 8 secrets in env);
   - decode the secrets into $RUNNER_TEMP;
   - create a temporary keychain with a random password. `security import` both .p12
     files (-T /usr/bin/codesign -T /usr/bin/productbuild), run
     `security set-key-partition-list -S apple-tool:,apple: -s`, and add the keychain
     to the user search list;
   - get DIST_CN and INSTALLER_CN from `cert-name`;
   - run `sign-distribution`, then `check` again;
   - `productbuild --component dist/appstore/ChatterSyn.app /Applications --sign "$INSTALLER_CN" dist/appstore/ChatterSyn-$APP_VERSION.pkg`;
   - write the key to ~/.appstoreconnect/private_keys/AuthKey_$APPSTORE_API_KEY_ID.p8;
   - `xcrun altool --validate-app -f PKG -t macos --apiKey "$APPSTORE_API_KEY_ID" --apiIssuer "$APPSTORE_API_ISSUER_ID"`,
     then `xcrun altool --upload-app` with the same arguments. This form parses on
     Xcode 27.2's altool and is the one older Xcode versions document;
   - the "App Store upload" notice, with X.Y.Z read by PlistBuddy from the bundle's
     Info.plist;
   - on stable tags (`… && !contains(github.ref_name, 'rc')`):
     `prepare-version --version $APP_VERSION --build-number $BUILD_NUMBER --readme README.md`;
   - always (`if: always() && TAG`): delete the keychain, the key and the decoded files.

   If codesign can't build the certificate chain on the runner, import Apple's WWDR G3
   intermediate (https://www.apple.com/certificateauthority/AppleWWDRCAG3.cer) into
   the temporary keychain.
5. Run the tests and ruff. Expected: PASS.
6. Ask the user to push a branch (for example `mac-app-store`), then start build.yml on
   it from the Actions page (Run workflow → that branch). This session has no GitHub
   token, so it can't do either; follow the run with the public API. Expected:
   app-store is green and prints "smoke OK"; the tag-only steps are skipped.

## 4. Paperwork

- [x] 4.1 Setup checklist and the privacy policy's App Store section — verify: uv run pytest -q tests/test_appstore_docs.py tests/test_public_docs.py passes

Covers: MAS-35, MAS-36, MAS-37, MAS-38, MAS-39, MAS-40, MAS-71 · Test: scenario-first

Files: create docs/app-store-setup.md, tests/test_appstore_docs.py; modify
site/privacy.html, tests/test_public_docs.py

Interfaces:
- Consumes: `APPLE_SECRETS` (3.3), the appstore_check.py CLI (3.2).

1. Write the tests. In test_appstore_docs.py:
   - `test_steps_at_apple_in_order` (MAS-35): in order, App ID, Apple Distribution, Mac
     Installer Distribution, provisioning profile, app record ("English (U.S.)",
     "SKU"), API key ("App Manager"). Each step links developer.apple.com or
     appstoreconnect.apple.com.
   - `test_github_to_testflight` (MAS-36): after those, appstore_check.py, every
     APPLE_SECRETS name, packaging/appstore/, and internal TestFlight testing.
   - `test_app_review_steps` (MAS-37):
     - a Twitch account;
     - a key in its own Google Cloud project, restricted to the YouTube Data API;
     - App Review Information;
     - "chat-safety" before the first Submit for Review.
   - `test_after_approval_and_upkeep` (MAS-38, MAS-39): the README/site text block;
     keeping the review key until the built-in YouTube sign-in ships; renewal steps
     naming the secrets to replace; ITSAppUsesNonExemptEncryption with the
     self-classification link.
   - `test_install_text` (MAS-40): the text lists the Mac App Store before Homebrew,
     says "either", gives `brew uninstall --cask chattersyn`, and says to sign in
     again in the App Store version.

   In test_public_docs.py, `test_privacy_app_store_section` (MAS-71):
   - an App Store heading, the update check,
     ~/Library/Containers/net.redcyberdragon.ChatterSyn, the Keychain name and the
     relay;
   - "Last updated" is no longer 30 November 2026.

   Run them. Expected: FAIL.
2. Write docs/app-store-setup.md in the spec's four parts and order. Each step says
   where to click and what to enter. The post-approval README/site text goes in a
   fenced block. The encryption note links BIS's page on the annual
   self-classification report; look up its current URL.
3. site/privacy.html: an "App Store version" section with the four points, and
   "Last updated" set to the day this task is done.
4. Run the verify command. Expected: PASS.

- [x] 4.2 Listing kit, review notes and screenshots — verify: uv run pytest -q tests/test_appstore_listing.py passes

Covers: MAS-49, MAS-50, MAS-51, MAS-52, MAS-53, MAS-54, MAS-55, MAS-56, MAS-57, MAS-58 · Test: scenario-first

Files: create packaging/appstore/listing.toml, packaging/appstore/review-notes.md,
packaging/appstore/README.md, packaging/appstore/screenshots/,
tests/test_appstore_listing.py; modify scripts/screenshot.py

Interfaces:
- Produces listing.toml keys:
  - primary_language, name, subtitle, description, keywords;
  - primary_category, secondary_category, price;
  - support_url, marketing_url, privacy_policy_url, copyright;
  - app_privacy, content_rights, availability, trader;
  - an [age_rating] table.

1. Write the tests:
   - `test_listing_text` (MAS-49):
     - primary_language "English (U.S.)", name "ChatterSyn", subtitle "Twitch and
       YouTube chat in one";
     - description and keywords non-empty;
     - primary_category "Social Networking", secondary_category "Entertainment",
       price "Free".
   - `test_links_and_declarations` (MAS-50):
     - support_url and marketing_url https://chattersyn.redcyberdragon.net;
     - privacy_policy_url …/privacy;
     - copyright "2026 RedCyberDragon";
     - app_privacy "Data Not Collected";
     - content_rights starts with "Yes" and contains "third-party content";
     - availability "All storefronts except China mainland";
     - trader "Non-trader".
   - `test_screenshots` (MAS-51): 3 to 10 PNGs, each with IHDR 2880×1800.
   - `test_limits` (MAS-52): name and subtitle ≤ 30, keywords ≤ 100, description and
     review-notes.md ≤ 4,000 characters.
   - `test_age_rating` (MAS-53): [age_rating] is exactly:
     - user_generated_content and messaging_and_chat: "Yes";
     - social_media, unrestricted_web_access and advertising: "No";
     - profanity_or_crude_humor, mature_or_suggestive_themes,
       alcohol_tobacco_or_drug_references, cartoon_or_fantasy_violence and
       realistic_violence: "Infrequent/Mild" (D23's "violence", answered like Twitch's
       app);
     - every_other_content_question: "None";
     - expected_rating: "13+".
   - `test_no_kofi_for_customers` (MAS-54): name, subtitle, description, keywords and
     screenshot file names never match `ko-?fi`, case-insensitive.
   - `test_youtube_caveat` (MAS-55): the description mentions "API key" and "Google
     Cloud project".
   - `test_keywords_name_no_company` (MAS-56): none of Twitch, YouTube, Google, BTTV,
     BetterTTV, FrankerFaceZ, FFZ, 7TV, OBS, Chatterino or Streamlabs,
     case-insensitive.
   - `test_american_spelling`: the customer text contains none of "colour",
     "favourite", "licence", "customis", "organis", "behaviour" or "centre".
   - `test_review_notes_explain` (MAS-57): the notes contain "without signing in",
     "App Review Information", "later version", "localhost" and "3.1.1(a)".
   - `test_review_notes_hold_no_credentials` (MAS-58): a "<screen recording link>"
     placeholder, and no match for `AIza[0-9A-Za-z_-]{35}`, "password:", "oauth:" or
     "-----BEGIN".

   Run them. Expected: FAIL.
2. scripts/screenshot.py: add `--size WxH`, which resizes the window before the grab.
   Running with QT_SCALE_FACTOR=2 and `--size 1440x900` gives 2880×1800.
3. Write the kit:
   - listing.toml, in American spelling. Its description says YouTube needs the
     user's own API key or Google Cloud project until the built-in sign-in arrives.
     content_rights reads "Yes: it contains, shows or accesses third-party content
     (Twitch and YouTube chats; Twitch, BTTV, FFZ and 7TV emotes)".
   - review-notes.md: the five points, plus the recording placeholder; it points to App
     Review Information.
   - packaging/appstore/README.md: which App Store Connect field each value goes into.
4. Make three demo-feed screenshots: the merged Twitch + YouTube chat, the Dashboard
   beside the chat, and several tabs open. None shows Settings → About.
5. Run the verify command. Expected: PASS.

## 5. Release tools

- [x] 5.1 watch and verify report the App Store job; the release skills name it — verify: uv run pytest -q tests/test_release_tools.py passes

Covers: MAS-59, MAS-60, MAS-61, MAS-62 · Test: scenario-first

Files: modify scripts/release_tools.py, tests/test_release_tools.py,
.claude/skills/release/SKILL.md, .claude/skills/prerelease/SKILL.md

Interfaces:
- Consumes: job `app-store`, and the notices "App Store upload", "App Store skipped",
  "App Store version" and "What's New" (3.1, 3.3).
- Produces:
  - `annotations_url(job: dict) -> str`, giving `job["check_run_url"] + "/annotations"`;
  - `appstore_report(version: str, *, fetch_json=get_json) -> tuple[list[str], list[str]]`,
    returning (info lines, problems);
  - `SUBMIT_REMINDER = "Next: press Submit for Review in App Store Connect — https://appstoreconnect.apple.com/apps"`.

1. Write the tests, with a fake fetch_json serving runs, jobs and annotations:
   - `test_watch_lists_app_store_job` (MAS-59): "  app-store: in_progress" next to the
     other jobs, then its notices as "    <title>: <message>" once they exist.
   - `test_verify_stable_done` (MAS-60): the job succeeded with "App Store upload:
     Uploaded 0.10.17 build 530.1 (TestFlight)" and "App Store version: Prepared
     0.10.17" → both lines print, and the output ends with SUBMIT_REMINDER.
   - `test_verify_rc` (MAS-61): the TestFlight upload line prints, and there is no
     reminder.
   - `test_verify_app_store_failed` (MAS-62): the problem "App Store job failed"; the
     GitHub release, APT and Homebrew are still checked; exit 1.
   - `test_verify_skipped_secrets`: the "App Store skipped" line prints; exit 0.
   - `test_verify_job_running_or_missing`: "App Store job still running" or "No App
     Store job in this run" prints as information; exit 0.

   Run them. Expected: FAIL.
2. Implement:
   - `appstore_report` finds the tag run (`find_tag_run`), its `app-store` job, and the
     job's notices;
   - `watch` prints the job's notices under its line;
   - `verify` prints the info lines, adds the problems, and prints SUBMIT_REMINDER last
     on a stable tag whose "App Store version" notice starts with "Prepared".
3. In release/SKILL.md, the CI-tracking step names the app-store job and the Submit
   reminder, and says that on stable tags the job can run about 80 minutes while
   Apple processes the build (watch waits for it). In prerelease/SKILL.md, it names
   the TestFlight upload.
4. Run the verify command. Expected: PASS.

## 6. Live check

- [x] 6.1 Live check of the local sandboxed build — verify: every step below passes on the developer's Mac

Covers: — · Test: none: needs the developer's Mac, real Twitch and Google sign-ins and Keychain prompts; tasks 1.1–3.3 pin the automated parts

Files: modify CLAUDE.md (handoff section only)

1. Run `uv run --group build python scripts/build.py --app-store`. With the Homebrew
   build installed and signed in, open dist/appstore/ChatterSyn.app. Expected: the
   welcome panel shows, Twitch is not connected, and no Keychain prompt appears
   (MAS-8).
2. Connect Twitch, approve, and send a message (MAS-4). Expected: Keychain Access
   lists the login under net.redcyberdragon.ChatterSyn, and the Homebrew build's login
   still works (MAS-9).
3. Turn on the browser source and open http://localhost:17830/chat in a browser
   (MAS-5). Open the app again from Finder (MAS-6). Check that the data is in the
   container (MAS-7). Set logging.path in the container's settings.json. Expected: the
   logs stay in the container, and the diagnostic log has one line about it (MAS-10).
4. Press Connect YouTube with no client saved. Expected: the App Store message
   (MAS-15).
5. Use Own Google Client… with a real client_secrets.json signs in (MAS-12, MAS-16),
   and after that Connect YouTube signs in directly (MAS-17). An own API key reads a
   public live chat (MAS-13). Expected: the diagnostic log shows no request to
   chattersyn.redcyberdragon.net (MAS-14).
6. Settings → General has no update switch (MAS-64). Settings → About shows the Ko-fi
   link only when the Mac's App Store country is the US (MAS-68, MAS-69).
7. Record the results in the CLAUDE.md handoff. A failed check goes back to the task
   that owns it.
