# macos-developer-id-signing — plan

## Goal

Every release tag ships a DMG signed with the Developer ID, notarized and stapled,
plus ChatterSyn.dmg, which Homebrew installs from; the developer's certificate is
checked by the setup checker and the setup is documented.

## Architecture

A new scripts/mac_download.py holds the testable pieces: the secrets check, inside-out
Developer ID signing with the hardened runtime, notarizing (retried upload, 30-minute
wait, log on rejection), the DMG and the Gatekeeper check. Each takes an injected
`run` like scripts/appstore_bundle.py. build.yml's macOS leg calls it on pushed v*
tags after a temporary-keychain step modelled on the App Store job's. Other runs keep
today's ad-hoc signature and still package the DMG. gen_cask, release_tools and the
setup checker move to the DMG or learn the Developer ID certificate, and the docs
follow.

**Spec:** openspec/changes/macos-developer-id-signing/specs/mac-download/spec.md (and
the distribution, public-docs and app-store deltas beside it)

## Global Constraints

- Commit messages follow the repository's style (`feat(ci): …`) with no
  Co-Authored-By trailer; commits keep the configured git identity.
- Never print, log, save or commit a secret. The Developer ID .p12, its password and
  the API key exist only in $RUNNER_TEMP during a tag run, and an `always()` step
  deletes them.
- Tests run on Linux without Apple tools: every codesign, xcrun, hdiutil, ditto and
  spctl call goes through an injected `run`; build.yml is checked as text (the lock
  has no YAML parser), with step scripts run under bash with fake tools where needed.
- The pushed-tag expression is exactly
  `github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')` (written TAG
  below), as in the app-store job.
- Test docstrings cite the scenario IDs they prove (DMG-n, PRF-n, MAS-n, GSI-n).
- Verify with `QT_QPA_PLATFORM=offscreen uv run pytest -q` and
  `uv run ruff check src/ tests/ scripts/`.

## Review Focus

1. The hardened runtime can break code paths the 12-second smoke test never reaches:
   Keychain access through ctypes, PCRE2's JIT in QRegularExpression, ctypes
   callbacks. On the first rc the developer tries the DMG's app by hand (Twitch and
   YouTube sign-in, sending, Ctrl+F). Any failure gets the one entitlement that fixes
   it (D18; task 2.1 signs with none).
2. With Gatekeeper assessments turned off on a runner, spctl can answer "accepted"
   with `override=security disabled`. `gatekeeper_problems` must require
   `source=Notarized Developer ID` in the output, not just exit 0 (task 2.3 pins it).
3. Stapling rewrites the DMG, so ChatterSyn.dmg must be copied after the DMG is
   stapled and checked, or the two assets differ (task 3.1 pins the step order).
4. After a D4 failure, "Re-run failed jobs" must see the Linux and Windows artifacts
   from the first attempt. Nothing in CI tests that: the checklist documents it, and
   the first real failure confirms it.
5. A Developer ID certificate from the "Previous Sub-CA" chains to a different
   intermediate than a G2 one. The keychain step imports both Developer ID
   intermediates (task 3.1), so codesign builds the chain either way.

## 1. Setup checker

- [x] 1.1 Checker checks the Developer ID certificate, alone or with the App Store files — verify: uv run pytest -q tests/test_appstore_check.py passes

Covers: DMG-18, DMG-19, DMG-20, DMG-21, DMG-25, DMG-29 · Test: scenario-first

Files: modify scripts/appstore_files.py, scripts/appstore_check.py; test
tests/test_appstore_check.py

Interfaces:
- Produces: `DEVELOPER_ID_APPLICATION = "Developer ID Application"` and
  `CertInfo.has_private_key: bool = True` (new last field) in appstore_files;
  `developer_id_checks(cert: CertInfo, now: dt.datetime) -> list[Check]` in
  appstore_check; option `--developer-id-p12 PATH`.

1. Write tests with a helper that saves a .p12 for CN
   `Developer ID Application: Red (TEAM123456)` (password `devid-pass-3`; `key=None`
   variant serialized without the key) and runs `appstore_check.main` with
   `AppStoreConnect` patched to a class whose constructor fails the test:
   `test_developer_id_alone` (DMG-21: one prompt naming "Developer ID Application",
   every line `ok:`, the expiry date YYYY-MM-DD printed, exit 0),
   `test_developer_id_wrong_type` (DMG-18: an `Apple Distribution: …` CN → a FAIL line
   naming "Apple Distribution", exit 1), `test_developer_id_wrong_password` (DMG-19:
   one FAIL line naming the file, the typed password absent, exit 1),
   `test_developer_id_expired` (DMG-20: `days=-1` → FAIL with the date, exit 1),
   `test_developer_id_without_private_key` (DMG-29: FAIL "holds no private key",
   exit 1), `test_some_app_store_files` (DMG-25: `--developer-id-p12` + `--profile`
   only → one FAIL line naming `--dist-p12`, `--installer-p12`, `--api-key-p8`,
   `--key-id`, `--issuer-id`, no password asked, exit 1) and
   `test_app_store_and_developer_id` (all files: three prompts, all `ok:`, four expiry
   dates, exit 0). Run them. Expected: FAIL (unrecognized arguments).
2. appstore_files: `load_p12` keeps the key from `pkcs12.load_key_and_certificates`
   and sets `has_private_key=key is not None`; add `DEVELOPER_ID_APPLICATION`.
3. appstore_check: the six App Store options lose `required=True`. Given some but not
   all, print `FAIL: the App Store check needs all its files; missing: <options>` and
   return 1 before any prompt. Given none and no `--developer-id-p12`, call
   `parser.error("give the App Store files, --developer-id-p12, or both")`. App
   Store-only runs keep today's output.
4. `--developer-id-p12`: prompt `Password of the Developer ID Application certificate
   (<file name>): `; on OSError/ValueError print the existing "can't open … wrong
   password, or not a .p12 file" line and return 1. `developer_id_checks` checks the
   type, the private key and expiry; print its lines and the expiry date in the
   format of the existing expiry lines. Add the alone example to the docstring.
5. Run `uv run pytest -q tests/test_appstore_check.py`. Expected: PASS (MAS-41..48
   tests unchanged).
6. Commit `feat(appstore-check): check the Developer ID certificate`.

## 2. The Mac download tool

- [x] 2.1 Secrets check and Developer ID signing — verify: uv run pytest -q tests/test_mac_download.py passes

Covers: DMG-6, DMG-7, DMG-8 · Test: scenario-first

Files: create scripts/mac_download.py; test tests/test_mac_download.py

Interfaces:
- Produces in scripts/mac_download.py: `REQUIRED_SECRETS = ("DEVELOPER_ID_CERT_P12",
  "DEVELOPER_ID_CERT_PASSWORD", "APPSTORE_API_KEY_P8", "APPSTORE_API_KEY_ID",
  "APPSTORE_API_ISSUER_ID")`; `missing_secrets(env: Mapping[str, str]) -> list[str]`;
  `sign_app(app: Path, identity: str, entitlements: Path | None = None,
  run=subprocess.run) -> None`; `sign_dmg(dmg: Path, identity: str,
  run=subprocess.run) -> None`; `main(argv: list[str] | None = None) -> int` with
  subcommands `check-secrets` and `sign PATH --identity CN [--entitlements PLIST]`.

1. Write `test_missing_secret_is_named` (DMG-8: env without
   DEVELOPER_ID_CERT_PASSWORD → `main(["check-secrets"])` returns 1 and prints
   `::error title=Signed Mac download::Missing secrets: DEVELOPER_ID_CERT_PASSWORD. See docs/developer-id-setup.md`),
   `test_all_secrets_set` (returns 0, prints no value),
   `test_sign_app_inside_out_with_hardened_runtime` (DMG-6, DMG-7: a fake app made
   like tests/test_appstore_bundle.py's, with two nested Mach-O files; every nested
   item gets `codesign --force --options runtime --timestamp --sign ID <item>`,
   deepest first, then the app; no `--entitlements` unless one is given, and then only
   on the app) and `test_sign_dmg` (`codesign --force --timestamp --sign ID <dmg>`).
   Run them. Expected: FAIL (ModuleNotFoundError: mac_download).
2. Implement. `sign_app` runs `xattr -cr` first (best effort) and uses
   `appstore_bundle.nested_code`; `sign` picks `sign_app` or `sign_dmg` by suffix.
   A CalledProcessError becomes `::error::codesign failed: <path>` and exit 1.
3. Run `uv run pytest -q tests/test_mac_download.py`. Expected: PASS.
4. Commit `feat(mac-download): secrets check and Developer ID signing`.

- [x] 2.2 Notarizing — verify: uv run pytest -q tests/test_mac_download.py passes

Covers: DMG-5, DMG-9, DMG-26, DMG-27 · Test: scenario-first

Files: modify scripts/mac_download.py; test tests/test_mac_download.py

Interfaces:
- Consumes: `main` (2.1).
- Produces: `class NotarizationError(Exception)`; `notarize(target: Path, key: Path,
  key_id: str, issuer: str, *, run=subprocess.run, out=print, timeout_minutes: int = 30,
  attempts: int = 3) -> None`; subcommand `notarize PATH --key P8 --key-id ID
  --issuer UUID`.

1. Write tests with a fake `run` scripted per `xcrun notarytool <verb>`:
   `test_app_zipped_submitted_waited_stapled` (DMG-5: `ditto -c -k --keepParent` zips
   the .app; `submit` gets the zip with `--key/--key-id/--issuer --output-format json`
   and no `--wait`; `wait <id> --timeout 30m`; `info <id>` says Accepted;
   `xcrun stapler staple` gets the .app), `test_dmg_submitted_as_is` (no ditto; the DMG
   is stapled), `test_upload_retried` (DMG-27: first `submit` exits 1, second succeeds →
   no error, two submits), `test_upload_gives_up` (three failed submits →
   NotarizationError naming the upload), `test_timeout` (DMG-26: `info` says In
   Progress → NotarizationError "notarization timed out after 30 minutes (submission
   <id>)", no staple) and `test_rejected_prints_the_log` (DMG-9: `info` says Invalid →
   `notarytool log <id>` output printed through `out`, NotarizationError names
   Invalid, no staple). Run them. Expected: FAIL (no `notarize`).
2. Implement: submit without `--wait`, read `id` from the JSON, up to `attempts`
   tries; then `wait`, whatever its exit code; then `info` decides (Accepted → staple;
   In Progress → timeout; anything else → log, then fail). The CLI turns
   NotarizationError into `::error::<message>` and exit 1.
3. Run `uv run pytest -q tests/test_mac_download.py`. Expected: PASS.
4. Commit `feat(mac-download): notarize with a retried upload and a 30-minute wait`.

- [x] 2.3 DMG and Gatekeeper check — verify: uv run pytest -q tests/test_mac_download.py passes

Covers: DMG-1, DMG-3, DMG-4, DMG-10, PRF-50, PRF-51, PRF-52, MAS-66 · Test: scenario-first

Files: modify scripts/mac_download.py; test tests/test_mac_download.py

Interfaces:
- Produces: `build_dmg(app: Path, out: Path, run=subprocess.run) -> None`;
  `gatekeeper_problems(app: Path, dmg: Path, run=subprocess.run) -> list[str]`;
  subcommands `dmg APP OUT` and `gatekeeper APP DMG`.

1. Write `test_dmg_holds_the_app_and_applications` (DMG-1, DMG-3: the fake `ditto`
   copies the tree; when `hdiutil create` runs, its `-srcfolder` holds exactly
   `chattersyn.app` and an `Applications` symlink to `/Applications`, with
   `-volname ChatterSyn -format UDZO -ov` and the out path),
   `test_dmg_keeps_the_notices` (PRF-50..52, MAS-66 stay as tested elsewhere: the
   staged app still has Contents/Resources/THIRD-PARTY-NOTICES.txt and LICENSE),
   `test_gatekeeper_accepts_notarized` (DMG-4: both spctl calls answer
   `accepted` + `source=Notarized Developer ID`, both `stapler validate` exit 0 → [])
   and `test_gatekeeper_problems` (DMG-10: `source=Unnotarized Developer ID`;
   `accepted` + `override=security disabled`; a failing `stapler validate` → one
   problem each, naming the file). Run them. Expected: FAIL.
2. Implement: staging in a temporary folder; spctl `--assess --type execute -vv` for
   the app and `--assess --type open --context context:primary-signature -vv` for the
   DMG (output read from stdout and stderr); the CLI prints each problem as
   `::error::` and exits 1.
3. Run `uv run pytest -q tests/test_mac_download.py`, then the notices tests
   (`uv run pytest -q tests/test_gen_notices.py tests/test_build_deb.py
   tests/test_appstore_bundle.py`). Expected: PASS.
4. Commit `feat(mac-download): build the DMG and check it with Gatekeeper`.

## 3. CI

- [x] 3.1 macOS leg: Developer ID on pushed tags, ad hoc otherwise, DMG always — verify: QT_QPA_PLATFORM=offscreen uv run pytest -q passes

Covers: DMG-1, DMG-2, DMG-6, DMG-7, DMG-8, DMG-11 · Test: scenario-first

Files: modify .github/workflows/build.yml; test create
tests/test_mac_download_workflow.py

Interfaces:
- Consumes: `mac_download.py check-secrets|sign|notarize|dmg|gatekeeper` (2.1–2.3);
  `appstore_ci.py cert-name` (existing); text helpers `_jobs`, `_job_header`,
  `_steps`, `_step_if`, `_run_script` imported from tests/test_appstore_workflow.py.

1. Write text tests on the build job: `test_tag_steps_only_on_pushed_tags`
   (DMG-11: every step running `mac_download.py check-secrets|sign|notarize|gatekeeper`
   or touching `DEVELOPER_ID_` has `if: runner.os == 'macOS' && TAG`; the cleanup
   step `always() && runner.os == 'macOS' && TAG`; `Sign (macOS ad-hoc)` keeps
   `codesign --force --deep --sign -` under `runner.os == 'macOS' && !(TAG)`; the
   `dmg` and fixed-name copy steps only `runner.os == 'macOS'`),
   `test_tag_step_order` (DMG-6, DMG-1: ad-hoc sign and Developer ID sign before the
   smoke test; then notarize app → dmg → sign DMG → notarize DMG → gatekeeper → copy to
   dist/ChatterSyn.dmg → upload), `test_only_these_secrets` (DMG-7: the build job reads
   exactly the five REQUIRED_SECRETS), `test_no_macos_zip_and_both_dmgs_uploaded`
   (DMG-1, DMG-2: no `ditto -c -k`; upload paths `dist/chattersyn-*` and
   `dist/ChatterSyn.dmg`), `test_macos_tag_timeout` (header
   `timeout-minutes: ${{ matrix.artifact == 'macos-arm64' && github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v') && 120 || 45 }}`)
   and `test_cleanup_removes_every_file` (every `$RUNNER_TEMP/<name>` written is
   removed). Run them. Expected: FAIL.
2. Write `test_keychain_step` (DMG-8 context): run the keychain step under
   `bash -e` with fake `security`, `curl`, `uv` and `openssl`. It imports
   developer-id.p12 with `-T /usr/bin/codesign` and both DeveloperIDG2CA.cer and
   DeveloperIDCA.cer; writes `DEVID_CN` and `DEVID_KEYCHAIN` to $GITHUB_ENV and the
   key to `$RUNNER_TEMP/notary_key.p8`; no secret appears in the output. Expected:
   FAIL.
3. Edit build.yml in this order after `Build`: `Sign (macOS ad-hoc)` (non-tag);
   `Developer ID secrets` (`mac_download.py check-secrets`, env: the five secrets);
   `Developer ID keychain` (base64-decode DEVELOPER_ID_CERT_P12, `printf '%s\n'` the
   API key, temporary keychain as in the app-store job, both intermediates from
   https://www.apple.com/certificateauthority/, `cert-name` → DEVID_CN);
   `Sign (Developer ID)`; the existing smoke test; `Notarize the app`; `Package
   (macOS DMG)` → `dist/chattersyn-${{ env.APP_VERSION }}-${{ matrix.artifact }}.dmg`;
   `Sign and notarize the DMG`; `Gatekeeper check`; `Fixed-name copy (macOS)` (`cp` to
   dist/ChatterSyn.dmg); upload; `Remove the Developer ID keychain and files`. Delete
   the zip step; set the job timeout.
4. Run `QT_QPA_PLATFORM=offscreen uv run pytest -q` and
   `uv run ruff check src/ tests/ scripts/`. Expected: PASS, no lint errors.
5. Commit `feat(ci): sign and notarize the macOS DMG on release tags`.

- [x] 3.2 Release only from pushed tags; Homebrew hashes the DMG — verify: uv run pytest -q tests/test_mac_download_workflow.py passes

Covers: DMG-12, DMG-28 · Test: scenario-first

Files: modify .github/workflows/build.yml; test tests/test_mac_download_workflow.py

Interfaces:
- Consumes: the text helpers (3.1).

1. Write `test_release_only_on_pushed_tags` (DMG-28: the release job's `if:` is TAG)
   and `test_homebrew_hashes_the_remote_dmg` (DMG-12: the homebrew job locates
   `chattersyn-*-macos-arm64.dmg`, and its probe and hash URLs end in
   `chattersyn-${ver}-macos-arm64.dmg`; no `.zip` left in the job). Run them.
   Expected: FAIL.
2. Edit the release job's `if:` and the homebrew job's locate, probe and hash steps
   (step name `Locate macOS DMG`, id `dmg`, download to `chattersyn.dmg`).
3. Run `uv run pytest -q tests/test_mac_download_workflow.py
   tests/test_appstore_workflow.py`. Expected: PASS.
4. Commit `fix(ci): only pushed tags publish; Homebrew hashes the DMG`.

## 4. Homebrew and release tools

- [x] 4.1 Cask from the DMG; tap README says notarized — verify: uv run pytest -q tests/test_gen_cask.py passes

Covers: DMG-12, DMG-13, DMG-14 · Test: scenario-first

Files: modify packaging/homebrew/Casks/chattersyn.rb, packaging/homebrew/README.md;
test tests/test_gen_cask.py

1. Change `test_generate_substitutes_and_copies_readme` to expect
   `chattersyn-#{version}-macos-arm64.dmg` and `app "chattersyn.app"` (DMG-12, DMG-13:
   the same app name lets `brew upgrade` replace a zip-installed copy), and add
   `test_tap_readme_says_notarized` (DMG-14: "signed with a Developer ID" and
   "notarized" present; "Ad-hoc", "right-click" and "Gatekeeper" absent). Run them.
   Expected: FAIL.
2. Template url → `.dmg`. README note: "Signed with a Developer ID and notarized by
   Apple: it opens normally, whether installed with brew or from the DMG."
3. Run `uv run pytest -q tests/test_gen_cask.py`. Expected: PASS.
4. Commit `feat(homebrew): install from the notarized DMG`.

- [x] 4.2 Verify expects both DMGs — verify: uv run pytest -q tests/test_release_tools.py passes

Covers: DMG-2, DMG-15, DMG-16 · Test: scenario-first

Files: modify scripts/release_tools.py; test tests/test_release_tools.py

Interfaces:
- Produces: `EXPECTED_ASSETS` with `"macos-arm64.dmg"` instead of the zip;
  `FIXED_ASSETS = ("ChatterSyn.dmg",)`; `missing_assets` also lists missing fixed
  names.

1. Update `test_missing_assets_lists_absent_builds` (DMG-15: a release without
   ChatterSyn.dmg names it), make `test_verify_all_published_and_stale_packages` use
   all versioned and fixed assets (DMG-16), and add `test_rc_expects_both_dmgs` (DMG-2:
   for 0.10.18rc1 the missing list is `chattersyn-0.10.18rc1-macos-arm64.dmg` and
   `ChatterSyn.dmg`). Run them. Expected: FAIL.
2. Implement; update the module docstring's asset wording.
3. Run `uv run pytest -q tests/test_release_tools.py`. Expected: PASS.
4. Commit `feat(release-tools): verify the DMGs`.

## 5. Docs

- [x] 5.1 README, site, bug form and advanced setup offer the DMG — verify: uv run pytest -q tests/test_public_docs.py passes

Covers: DMG-22, DMG-23, DMG-24, PRF-58, PRF-59 · Test: scenario-first

Files: modify README.md, site/index.html, site/style.css, .github/ISSUE_TEMPLATE/bug.yml,
docs/advanced-setup.md; test tests/test_public_docs.py

1. Write `test_mac_download_first` (DMG-22: in the README's macOS part, "Apple
   silicon, macOS 14.4 or later" comes before the
   `releases/latest/download/ChatterSyn.dmg` link, which comes before "drag
   chattersyn to Applications" and the brew commands; no "right-click"),
   `test_site_download_for_mac` (DMG-23: an `<a class="download">` with the text
   "Download for Mac" and exactly that href, before the brew commands; the link skips
   pre-releases because it uses /releases/latest/) and
   `test_bug_form_install_methods` (DMG-24: the options include "macOS DMG" and not
   "macOS zip"; PRF-58, PRF-59 stay pinned by the existing tests). Run them.
   Expected: FAIL.
2. Edit the README's macOS part: the requirement line, then "download
   [ChatterSyn.dmg](…/releases/latest/download/ChatterSyn.dmg), open it and drag
   chattersyn to Applications. Or install it with Homebrew:", then the brew block.
   Edit the site's install card the same way, with the button; add `.download`
   (inline-block, `var(--accent)` background, white bold text, 8px radius, no
   underline) to site/style.css; change the bug form option.
3. docs/advanced-setup.md: release downloads are signed with a Developer ID, so
   "Always Allow" sticks across updates; replace the zip paragraph with the DMG,
   which opens without a Gatekeeper step.
4. Run `uv run pytest -q tests/test_public_docs.py`. Expected: PASS.
5. Commit `docs: the signed DMG first for macOS`.

- [x] 5.2 Developer ID checklist, releasing notes and the after-approval text — verify: uv run pytest -q tests/test_developer_id_docs.py tests/test_appstore_docs.py passes

Covers: DMG-17, DMG-30, MAS-40, GSI-7 · Test: scenario-first

Files: create docs/developer-id-setup.md; modify docs/app-store-setup.md (step 17),
docs/releasing.md; test create tests/test_developer_id_docs.py, modify
tests/test_appstore_docs.py

1. Write `test_checklist_steps_in_order` (DMG-17: the headings create the
   certificate → export the .p12 → check it → add the GitHub secrets → try it with an
   rc; "Account Holder", "Developer ID Application", the command
   `uv run python scripts/appstore_check.py --developer-id-p12`, `base64 -i`,
   DEVELOPER_ID_CERT_P12, DEVELOPER_ID_CERT_PASSWORD and APPSTORE_API_KEY_P8 all
   appear), `test_checklist_warnings` (DMG-30: "every release tag fails", "Re-run
   failed jobs", "Download for Mac" with "stable release", "expires") and change
   `test_install_text` (MAS-40: Mac App Store, then the DMG link, then Homebrew in both
   blocks; "install either the Mac App Store version or chattersyn.app";
   `brew uninstall --cask chattersyn`; "chattersyn.app to the Trash"; GSI-7's absent
   phrases kept). Run them. Expected: FAIL.
2. Write docs/developer-id-setup.md (five numbered steps, then "If a release tag
   fails" and "Renewing the certificate"; the private files stay outside the
   repository). Update step 17's markdown and HTML blocks. In docs/releasing.md, name
   the DMGs instead of the macOS zip and link the checklist.
3. Run `uv run pytest -q tests/test_developer_id_docs.py tests/test_appstore_docs.py`.
   Expected: PASS.
4. Commit `docs: Developer ID setup checklist`.
