# windows-signpath-signing — plan

## Goal

chattersyn.exe carries version data in every build, and pushed v* tags send it to
SignPath Foundation for signing once the developer has set the token and three IDs,
with a 60-minute approval wait, a signature check and a notice; plus the Code signing
policy page, a setup doc and the release skills' reminder.

## Architecture

One new script, scripts/windows_signing.py, holds every testable piece (version
resource text, the settings check, the signature check, the before/after file hashes)
behind a small CLI, like scripts/mac_download.py does for the macOS leg. The Windows leg
of .github/workflows/build.yml calls it around the pinned SignPath action, on pushed v*
tags only; chattersyn.spec writes the version resource on Windows. release_tools reads
the Windows leg's notices as it already reads the app-store job's.

**Spec:** openspec/changes/windows-signpath-signing/specs/windows-signing/spec.md, openspec/changes/windows-signpath-signing/specs/public-docs/spec.md

## Global Constraints

- Commits keep the configured identity and get NO Co-Authored-By trailer.
- Never commit a token, key or certificate; the SignPath token lives only in the GitHub secret SIGNPATH_API_TOKEN.
- CI test jobs start from a fresh checkout without the build group: tests must not need git-ignored build outputs, Pillow or PyInstaller (skip a check that needs them when they are missing).
- Every action is pinned to a full commit SHA with its tag in a comment.
- Run tests as `env -u VIRTUAL_ENV QT_QPA_PLATFORM=offscreen uv run pytest -q`, lint as `env -u VIRTUAL_ENV uv run ruff check src/ tests/ scripts/`, both unsandboxed.
- src/scripts comments short and present-tense; scenario IDs only in test names or docstrings.

## Review Focus

1. A repository variable that isn't set reaches the step as an empty string, not a missing one → "" counts as unset, so one empty value with the rest set is "partial" (2.1 pins it).
2. A signer subject such as "CN=SignPath Foundation Ltd, O=…" or one with CN later in the list → only a CN exactly "SignPath Foundation", wherever it sits, passes (2.2 pins it).
3. The action unpacks the signed artifact into its output directory; if signed/chattersyn.exe isn't there, the copy step fails with a clear message instead of zipping the unsigned exe (3.1 pins the `test -f` guard in the step).
4. Versions like 1.0, 0.10.23rc1, 0.10.23.dev4 → file versions (1,0,0,0), (0,10,23,0), (0,10,23,0) (1.1 pins them).
5. The "unsigned" notice must not appear on pushes to main or manual runs (WSP-5) → the settings step runs only on pushed v* tags (3.1 pins its `if:`).

## 1. Version data

- [x] 1.1 Version resource for chattersyn.exe — verify: uv run pytest tests/test_windows_signing.py passes

Covers: WSP-1, WSP-2 · Test: scenario-first

Files: create scripts/windows_signing.py; modify chattersyn.spec; test tests/test_windows_signing.py

Interfaces:
- Produces: `file_version(version: str) -> tuple[int, int, int, int]`, `version_resource(version: str) -> str` (PyInstaller version-file text), CLI `version-file VERSION --out FILE` in scripts/windows_signing.py

1. Write `test_file_properties_WSP_1` (version_resource("0.10.23") holds StringStruct entries ProductName and FileDescription "ChatterSyn", CompanyName "RedCyberDragon", LegalCopyright "Copyright (c) 2026, RedCyberDragon", ProductVersion "0.10.23", FileVersion "0.10.23.0", and filevers=(0, 10, 23, 0)), `test_release_candidate_WSP_2` (0.10.23rc1 → ProductVersion "0.10.23rc1", filevers (0, 10, 23, 0)), `test_file_version_forms` (1.0 → (1,0,0,0); 0.10.23.dev4 → (0,10,23,0)), `test_resource_parses` (skipped when PyInstaller isn't importable; else PyInstaller.utils.win32.versioninfo loads the text) and `test_spec_passes_the_version_on_windows` (chattersyn.spec runs `windows_signing.py`'s version_resource only when sys.platform == "win32" and passes the written file to EXE(version=...)). Run them. Expected: FAIL (ModuleNotFoundError).
2. Implement both functions and the `version-file` command; the module docstring is a ≤3-line summary plus usage lines.
3. In chattersyn.spec, on win32 only: import windows_signing from ROOT / "scripts", write version_resource(VERSION) to ROOT / "build" / "version_info.txt" and pass that path as `version=` to EXE.
4. Run the full suite and lint. Expected: PASS.
5. Commit `feat(windows): version data in chattersyn.exe`.

## 2. Signing helpers

- [x] 2.1 Settings check — verify: uv run pytest tests/test_windows_signing.py passes

Covers: WSP-6, WSP-7 · Test: scenario-first

Files: modify scripts/windows_signing.py; test tests/test_windows_signing.py

Interfaces:
- Produces: `SETTINGS = ("SIGNPATH_API_TOKEN", "SIGNPATH_ORGANIZATION_ID", "SIGNPATH_PROJECT_SLUG", "SIGNPATH_SIGNING_POLICY_SLUG")`, `signing_state(env: Mapping[str, str]) -> tuple[str, list[str]]` ("on" | "off" | "partial", the missing names in SETTINGS order), CLI `check-config` (reads os.environ; appends `sign=true` or `sign=false` to the file named by $GITHUB_OUTPUT)

1. Write `test_nothing_set_WSP_6` (all four "" → "off"; main prints `::notice title=Windows signing::unsigned (SignPath not set up)`, writes `sign=false`, returns 0), `test_partly_set_WSP_7` (token and org set, two "" → "partial" with the two names; main prints `::error title=Windows signing::` naming both, returns 1, writes nothing), `test_all_set` (→ "on", `sign=true`, no notice) and `test_empty_counts_as_unset`. Run them. Expected: FAIL.
2. Implement; a value that is missing or "" counts as unset.
3. Run the full suite and lint. Expected: PASS.
4. Commit `feat(windows): SignPath settings check`.

- [x] 2.2 Signature check — verify: uv run pytest tests/test_windows_signing.py passes

Covers: WSP-11, WSP-12 · Test: scenario-first

Files: modify scripts/windows_signing.py; test tests/test_windows_signing.py

Interfaces:
- Produces: `SIGNER = "SignPath Foundation"`, `signature_problem(status: str, subject: str) -> str | None`, CLI `check-signature --status STATUS --subject SUBJECT` (the values of PowerShell's Get-AuthenticodeSignature .Status and .SignerCertificate.Subject)

1. Write `test_valid_signature_WSP_11` (status "Valid", subject "CN=SignPath Foundation, O=SignPath Foundation, L=Lewes, S=Delaware, C=US" → None; main prints `::notice title=Windows signing::signed by SignPath Foundation`, returns 0) and `test_bad_signature_WSP_12` (status "NotSigned", "HashMismatch", "UnknownError" with that subject; status "Valid" with "CN=SignPath Foundation Ltd" and with "CN=Someone Else"; each → a problem naming the status or the CN found; main prints `::error title=Windows signing::…`, returns 1). Run them. Expected: FAIL.
2. Implement: split the subject on commas outside quotes, take the CN value, compare exactly.
3. Run the full suite and lint. Expected: PASS.
4. Commit `feat(windows): signature check`.

- [x] 2.3 Unchanged files around signing — verify: uv run pytest tests/test_windows_signing.py passes

Covers: WSP-4 · Test: scenario-first

Files: modify scripts/windows_signing.py; test tests/test_windows_signing.py

Interfaces:
- Produces: `tree_hashes(folder: Path, skip: str = "chattersyn.exe") -> dict[str, str]` (relative POSIX path → SHA-256 hex), CLI `hash-tree FOLDER --out FILE` (JSON) and `same-tree FOLDER FILE` (0 when equal; else `::error::` naming the changed, added or removed paths, 1)

1. Write `test_only_the_exe_changes_WSP_4` (tmp folder with chattersyn.exe, a.dll, sub/b.pyd: hash-tree, rewrite chattersyn.exe → same-tree returns 0; rewrite a.dll → 1 naming a.dll; add c.dll → 1 naming it; delete sub/b.pyd → 1 naming it). Run it. Expected: FAIL.
2. Implement.
3. Run the full suite and lint. Expected: PASS.
4. Commit `feat(windows): unchanged-files check around signing`.

## 3. Workflow

- [x] 3.1 The Windows leg signs on configured tags — verify: uv run pytest tests/test_windows_signing.py tests/test_mac_download.py passes

Covers: WSP-3, WSP-5, WSP-8, WSP-9, WSP-10, WSP-21 · Test: scenario-first

Files: modify .github/workflows/build.yml, tests/test_mac_download.py; test tests/test_windows_signing.py

Interfaces:
- Consumes: the `check-config`, `hash-tree`, `same-tree`, `check-signature` commands (2.1–2.3)

1. Write workflow text tests in tests/test_windows_signing.py, reusing test_mac_download's `_jobs`/`_steps` helpers by import:
   - `test_signing_steps_only_on_pushed_tags_WSP_5` (every SignPath step's `if:` is `runner.os == 'Windows' && github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')`, plus `&& steps.signpath.outputs.sign == 'true'` after the settings step);
   - `test_signing_order_WSP_3` (smoke test < "SignPath settings" (id signpath) < "Hash the unsigned files" < upload of dist/chattersyn/chattersyn.exe (id unsigned-exe) < the SignPath action < "Use the signed exe" < "Package (Windows)");
   - `test_action_inputs_WSP_8` (organization-id `${{ vars.SIGNPATH_ORGANIZATION_ID }}`, project-slug and signing-policy-slug from their vars, api-token `${{ secrets.SIGNPATH_API_TOKEN }}`, github-artifact-id `${{ steps.unsigned-exe.outputs.artifact-id }}`, wait-for-completion "true", wait-for-completion-timeout-in-seconds "3600", output-artifact-directory signed);
   - `test_pinned_action_WSP_21` (`signpath/github-action-submit-signing-request@` followed by 40 hex characters and `# v3.3`);
   - `test_unapproved_fails_the_release_WSP_9` (no SignPath step has continue-on-error; the release job still needs build; apt-repo and homebrew still need release);
   - `test_rerun_signs_again_WSP_10` (the action has no fixed signing-request id input, so a re-run submits a new request);
   - `test_use_signed_exe_step` ("Use the signed exe" runs `test -f signed/chattersyn.exe` before copying it over dist/chattersyn/chattersyn.exe, then `same-tree` and `check-signature` with Get-AuthenticodeSignature's Status and SignerCertificate.Subject);
   - `test_build_job_reads_actions` (build job permissions `contents: read` and `actions: read`).
   Change test_mac_download's `test_only_these_secrets` to allow SIGNPATH_API_TOKEN in the Windows steps, and `test_macos_tag_timeout` to the new expression (macOS or Windows tag: 120, else 45). Run them. Expected: FAIL.
2. Add the five steps to the build job's Windows leg as the tests say (SignPath action `signpath/github-action-submit-signing-request@f6fab66967157cd0cb21458b70a4dcf0d0c273eb # v3.3`), job-level permissions `contents: read` + `actions: read`, and the timeout `${{ (matrix.artifact == 'macos-arm64' || matrix.artifact == 'windows-x86_64') && github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v') && 120 || 45 }}`.
3. Run the full suite and lint. Expected: PASS.
4. Commit `feat(ci): sign chattersyn.exe with SignPath on configured tags`.

## 4. Release tools and skills

- [x] 4.1 watch and verify print the Windows signing notice — verify: uv run pytest tests/test_release_tools.py passes

Covers: WSP-13, WSP-22 · Test: scenario-first

Files: modify scripts/release_tools.py; test tests/test_release_tools.py

Interfaces:
- Produces: `WINDOWS_JOB_PREFIX = "build (windows"`; `job_lines(jobs, notices: Mapping[str, Sequence[str]])` keyed by job name (the app-store and the Windows build job)

1. Write `test_watch_prints_the_windows_notice_WSP_13` (a run whose "build (windows-latest, windows-x86_64)" job has the notice "Windows signing: signed by SignPath Foundation" → watch prints it indented under that job's line), `test_verify_prints_the_windows_notice_WSP_13` (verify_report prints the line) and `test_no_windows_notice_WSP_22` (no notice → no signing line, nothing else changes). Update the existing job_lines/watch tests for the mapping. Run them. Expected: FAIL.
2. Implement: read the Windows build job's annotations whenever its progress changes, like the app-store job's; verify prints the Windows job's notices before the App Store information.
3. Run the full suite and lint. Expected: PASS.
4. Commit `feat(release): Windows signing notice in watch and verify`.

- [x] 4.2 Release skills remind about the approval — verify: uv run pytest tests/test_release_tools.py passes

Covers: WSP-15 · Test: scenario-first

Files: modify .claude/skills/release/SKILL.md, .claude/skills/prerelease/SKILL.md; test tests/test_release_tools.py

1. Write `test_skills_remind_about_signpath_WSP_15` (both SKILL.md files' "Track CI" steps say: "If Windows signing is set up, approve the SignPath signing request within 60 minutes", next to where watch is started). Run it. Expected: FAIL.
2. Add the sentence to both skills, and to their failure guidance: a Windows build that timed out waiting for approval is fixed by approving and Re-run failed jobs.
3. Run the full suite and lint. Expected: PASS.
4. Commit `docs(release): SignPath approval reminder`.

## 5. Docs

- [x] 5.1 Code signing policy page and links — verify: uv run pytest tests/test_docs.py passes

Covers: WSP-17, WSP-18, WSP-19, WSP-20 · Test: scenario-first

Files: create site/code-signing.html; modify site/index.html, README.md; test tests/test_docs.py

1. Write `test_policy_page_WSP_17` (site/code-signing.html has the title and h1 "Code signing policy", the sentence "Free code signing provided by SignPath.io, certificate by SignPath Foundation" with links to signpath.io and signpath.org, and says only chattersyn.exe in the Windows download is signed, only for releases built by GitHub Actions from the public repository), `test_policy_roles_and_privacy_WSP_20` (names authors, reviewer and approver; says the code is written with an AI coding assistant; has "ChatterSyn sends data only as its privacy policy describes" linking privacy), `test_footer_link_WSP_18` (index.html's footer has `<a href="code-signing">Code signing policy</a>` between the Terms of use link and the Contact text) and `test_readme_link_WSP_19` (README links https://chattersyn.redcyberdragon.net/code-signing with the text "Code signing policy"). Run them. Expected: FAIL.
2. Write the page in the style of site/privacy.html (same head, stylesheet and footer), add the footer link and one README line near the licence.
3. Run the full suite and lint. Expected: PASS.
4. Commit `docs(site): code signing policy`.

- [x] 5.2 Setup document; install notes unchanged — verify: uv run pytest tests/test_docs.py passes

Covers: WSP-14, WSP-16 · Test: scenario-first

Files: create docs/windows-signing-setup.md; test tests/test_docs.py

1. Write `test_setup_steps_in_order_WSP_14` (numbered headings in this order: multi-factor authentication for GitHub and SignPath, apply to SignPath Foundation, set up the SignPath project (artifact configuration signing chattersyn.exe), the secret SIGNPATH_API_TOKEN and the variables SIGNPATH_ORGANIZATION_ID, SIGNPATH_PROJECT_SLUG, SIGNPATH_SIGNING_POLICY_SLUG, approve each release within 60 minutes, update the README's and site's Windows install notes after the first signed release; no token-like value in the file) and `test_install_notes_unchanged_WSP_16` (README's and site/index.html's Windows install text still mention SmartScreen as today). Run them. Expected: the first FAILS, the second PASSES (characterization).
2. Write the document: what each step is for, where to click, what a timed-out or denied request means (approve, then Re-run failed jobs, never Re-run all jobs), and how partly set settings fail a tag.
3. Run the full suite and lint. Expected: PASS.
4. Commit `docs: Windows signing setup`.
