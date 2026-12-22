---
name: prerelease
description: Cut a ChatterSyn release candidate (vX.Y.ZrcN, default the next patch rc after the last stable release). It's published as a GitHub pre-release AND to the APT repo and Homebrew tap, so testers on apt/brew get it. Asks the developer clarifying questions throughout, writes rc release notes, bumps the version, gets explicit final confirmation, runs scripts/release.sh, then tracks CI and checks every channel. Use when asked for a pre-release, release candidate, rc, beta or test build.
argument-hint: "[vX.Y.ZrcN | patch | minor | major]"
---

# Pre-release (release candidate)

Ship one release candidate. **Nothing leaves the machine until the developer
confirms in step 8.** Up to then every step is local and reversible.

How an rc reaches people:
- **GitHub:** marked as a *pre-release*, so the repo's "Latest" stays on the
  last stable release. This happens in CI because the tag contains `rc`.
- **APT and Homebrew:** published like a normal release, so **everyone who
  installed via apt or brew gets it on their next upgrade.** Say this
  plainly in step 8.
- **Moving to the final release:** the APT package is versioned
  `X.Y.Z~rcN` (`scripts/build_deb.py: debian_version`), which sorts before
  `X.Y.Z`, so the final release upgrades rc users. Homebrew treats any
  version change as an upgrade.

Ask questions with the AskUserQuestion tool: short questions, 2–4 concrete
options, recommended option first. If an answer is "Other", act on its text.
If the developer says stop at any point, stop and summarize what changed
locally.

Repo rules: commit messages get **no `Co-Authored-By` trailer** and keep the
configured git identity. Secrets are never committed. Network commands run
unsandboxed.

## 1. Preflight (no questions yet)

Same as the release skill. Stop with a clear explanation on any failure:
- `git branch --show-current` is `main`.
- `git fetch -q origin main` and `git merge-base --is-ancestor origin/main HEAD`.
  If GitHub is ahead, ask before `git pull --no-rebase origin main`.
- `uv run ruff check src/ tests/ scripts/` and
  `QT_QPA_PLATFORM=offscreen uv run pytest -q` both pass. Offscreen, like
  CI: its 800×800 screen catches tests that only pass on a big real display
  (v0.10.14's test jobs failed on one). Never
  ship on red.

## 2. Pick the version

- Default: `uv run python scripts/release_tools.py next-prerelease`. That's
  the last stable tag + 0.0.1 with `rc1`, or the next rc number if that
  version already has rcs (v0.7.1rc1, then v0.7.1rc2, …).
- An argument of `patch`, `minor` or `major` becomes
  `next-prerelease <part>`. A full `vX.Y.ZrcN` is used as given, unless
  it's already tagged. Skip the question in both cases.
- Otherwise ask "Which release candidate?" with:
  - the patch rc (Recommended);
  - the minor rc (`next-prerelease minor`);
  - "Other" for major or a custom rc.
- If an rc for a *different* upcoming version already exists (for example
  `v0.8.0rc1` while the default is `v0.7.1rc1`), offer continuing that one
  (`v0.8.0rc2`) as the first option instead.

## 3. Review what goes in

`scripts/release.sh` commits **everything** (`git add -A`). Show
`git status --short` (with untracked files) and
`git diff --stat <last-stable-tag>`, grouped as source / tests / docs /
packaging / other.

Flag scratch files (`todo.md`), build output, large binaries and anything
that could hold secrets. Then ask "Include all of these changes?" with:
- "Include everything" (Recommended unless something was flagged);
- "Exclude some files": park them OUTSIDE the repo: copy each one to a
  scratch folder (your scratchpad, or `mktemp -d`) keeping its relative
  path, check the copy matches (`cmp`), then remove the original. Don't use
  `git stash` for this: on 2026-11-10 `git stash push --include-untracked --
  <path>` said "No local changes to save" and the untracked file was gone.
  Restore them in step 10.

Dependencies stay as they are. Don't offer upgrades for an rc: testers
should be testing the same dependencies the final release will ship.

## 4. What should testers focus on?

Ask "Anything specific testers should try?" with:
- "No, just the release notes" (Recommended);
- "Yes", with what to test given in their own text.

Their answer becomes a `### Please test` section at the top of the notes.

## 5. Release notes

Run the release-notes skill with the rc version (Skill tool,
`release-notes`, args `vX.Y.ZrcN`). For an rc it covers everything since
the last **stable** release, gets the notes approved, and **doesn't touch
the README**, which keeps showing the latest stable release. Put the
step 4 section first. Keep the approved notes for steps 8 and 12.

## 6. Bump the version

`uv run python scripts/release_tools.py set-version X.Y.ZrcN` (PEP 440
form, no dash). `release.sh` then syncs `__version__` and runs `uv lock`
before committing. Check with `git diff pyproject.toml`.

## 7. Commit message

Propose `pre-release vX.Y.ZrcN: <a few words from the notes>` (single
line, no trailers). Ask "Commit message?" with the options
"Use: <proposed>" (Recommended) and "Edit it".

## 8. Final confirmation

Show one summary:
- **Version:** `vX.Y.ZrcN` (last stable `vA.B.C`).
- **Commit:** the message, the files (`git status --short`) and any parked
  files. The pre-release is ONE commit: list the unpushed commits
  (`git log --oneline origin/main..HEAD`) that step 9 squashes into it.
- **Release notes:** the approved notes.
- **Who gets it:**
  - a GitHub **pre-release** (not "Latest");
  - **every APT and Homebrew user on their next upgrade** (APT as
    `X.Y.Z~rcN`);
  - the final `vX.Y.Z` later upgrades them all;
  - **not** the website's **Download for Mac** button or the README's DMG
    link: they follow GitHub's latest *stable* release (which skips
    pre-releases), so they keep serving the last stable DMG, or nothing if
    no stable release carries `ChatterSyn.dmg` yet.
- **What happens next:** push `main`, then push tag `vX.Y.ZrcN`. CI runs
  `build` on 3 OSes (Linux and Windows up to ~45 min; macOS up to ~2 h,
  because it signs the app and the DMG with the Developer ID and waits for
  Apple to notarize both), then `release`, `apt-repo` and `homebrew`. A
  pushed tag can't be quietly taken back.

Ask "Publish pre-release vX.Y.ZrcN now?" with the options "Yes, publish it"
and "No, stop here", with neither marked as recommended. Only "Yes"
continues. On "No", leave the version bump in place and say how to resume
(`/prerelease` again).

## 9. Publish

First squash, as in `/release`: `git fetch -q origin main`, note
`git rev-parse HEAD` as the undo point and tell the developer it, then
`git reset --soft origin/main` so the unpushed commits fold into the commit
`release.sh` makes. Never squash anything already on `origin/main`. If
publishing is abandoned or fails before committing,
`git reset --soft <undo point>` restores them.

Then run `scripts/release.sh "<commit message>"` unsandboxed. It tags
`v<pyproject version>`, which is `vX.Y.ZrcN`.
- If the tool call is denied (permissions or auto mode), don't retry or
  work around it. Ask the developer to type
  `! scripts/release.sh "<commit message>"` and continue from step 10 when
  it's done.
- If `release.sh` fails, show the error and fix the cause only with the
  developer's OK. If it failed after committing, resume with
  `scripts/release.sh` (no message).

## 10. Restore parked files

If step 3 parked files, move each one back to its original path, then
confirm it's there and unchanged (`cmp` against the parked copy before you
delete it) and that `git status --short` lists it again.

## 11. Track CI/CD and verify

1. Start `uv run python scripts/release_tools.py watch vX.Y.ZrcN` unsandboxed
   with `run_in_background`. Tell the developer it's running (up to ~2 hours:
   the macOS build waits for Apple's notary service, for the app and then
   the DMG) and wait for the notification instead of polling. The run includes the
   **app-store job**: for an rc it uploads the build to App Store Connect for
   TestFlight (internal testers get it once Apple has processed it) and never
   prepares an App Store version. Its notices print under its line.
   Also tell the developer: "If Windows signing is set up, approve the SignPath
   signing request within 60 minutes" (SignPath emails the request; approve it at
   app.signpath.io). Until then the Windows build waits, and `release`, `apt-repo`
   and `homebrew` wait for it. watch prints the Windows build's "Windows signing"
   notice under its line: signed by SignPath Foundation, or unsigned (SignPath not
   set up).
2. **Success:** run `uv run python scripts/release_tools.py verify X.Y.ZrcN`.
   For an rc it checks four things:
   - every release asset: the Windows zip, the .deb, the Linux tarball, the
     Flatpak and both Mac DMGs (`chattersyn-X.Y.ZrcN-macos-arm64.dmg` and
     `ChatterSyn.dmg`);
   - that the GitHub release **is marked pre-release**;
   - APT at `X.Y.Z~rcN`;
   - the cask at `X.Y.ZrcN`.
   APT and the tap can lag a few minutes. If only they lag, re-check in the
   background
   (`for i in 1 2 3 4 5; do uv run python scripts/release_tools.py verify X.Y.ZrcN && break; sleep 120; done`).
   verify also prints the app-store job's notices: "App Store upload" means
   the rc is on TestFlight; "App Store skipped" (Apple secrets missing) is
   information; "App Store YouTube key" means the APPSTORE_YOUTUBE_API_KEY
   secret is missing (setup step 9 of docs/app-store-setup.md), which fails
   the app-store job before uploading when the Apple secrets are set. An rc never gets the Submit for Review reminder. A failed
   app-store job makes verify exit 1 while it still reports the checks above.
3. **Failure:** name the failed job(s) from the run URL, check the README's
   "Releasing" section for known causes, and **ask before** rewriting a
   published tag or re-running CI. If the macOS build failed at a Developer
   ID, signing, notarization or Gatekeeper step, follow "If a release tag
   fails" in docs/developer-id-setup.md: nothing was published; a secret,
   the certificate or an Apple outage is fixed by **Re-run failed jobs**
   (never "Re-run all jobs"), but a fix in the code or the workflow needs
   the next rc.
   If the Windows build timed out waiting for the SignPath approval (or the
   request was denied), nothing was published: approve the new request after
   **Re-run failed jobs** (each re-run submits a fresh signing request); see
   docs/windows-signing-setup.md.

## 12. Wrap up

Report the version, the commit, CI per job, and where it landed (including
the TestFlight upload). Paste the
approved notes for its GitHub release page (Releases → `vX.Y.ZrcN` → Edit).
Ask the developer to try the Mac DMG: download
`chattersyn-X.Y.ZrcN-macos-arm64.dmg` from the pre-release page in a browser,
drag chattersyn to Applications and start it. It should open without any
warning. After a change to signing or entitlements, also try Twitch and
YouTube sign-in, sending a message and Ctrl+F search (step 5 of
docs/developer-id-setup.md).
Then explain the next step:
- **Another rc:** run `/prerelease` again (defaults to `rcN+1`).
- **Final release:** run `/release`. It defaults to the last stable tag +
  0.0.1, which is this rc's `X.Y.Z`. Its notes and README block then cover
  the whole release. Don't wait long after a good rc: the website's
  Download for Mac button only serves a stable release's DMG.

If the local `CLAUDE.md` exists, add the pre-release to its "Session handoff"
section.
