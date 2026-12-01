# Design: public-release-fixes

## Decision log

<!-- grillspec: depth=standard council=no budget=15 asked=20 -->

### Open


### Settled

- [x] D0 Scope — **audit items A1, B3, C3, C4, D1, D2 + A2, A3, A4, A5, B4, B5, C5, C6, D4, D5, D7**; signing (C1 macOS notarization, C2 Windows signing) is a separate change after this one; B1/B2 submissions, D3 live tests and C8 install tests are the developer's own tasks · user · alternatives: before-release items only; only choice-free fixes · reversible: cheap
  > audit report: audit/2026-11-29-public-release.md (local, git-ignored)
- [x] D0a Mechanical fixes with one obvious remedy — A2 redact crash.log and its dialog text with applog.redact; A3 escape stream titles/channel names in the header's rich text; C5 brew zap also trashes ~/Library/Application Support/ChatterSyn and ~/Library/Caches/ChatterSyn; D4 accessible names on icon-only buttons (from their tooltips); D5 keep a reference to every background task and cancel them at shutdown; D7 set asyncio_default_fixture_loop_scope · agent's call · reversible: cheap
- [x] D1 A1 Twitch permissions — **choose at sign-in + upgrade on demand**: Connect Twitch offers three levels — Chat (chat:read, chat:edit) / Chat + moderate (adds the 8 moderator:* scopes) / Chat + moderate + my channel (adds the 5 channel:* scopes); a command that needs a missing scope shows a one-click "Grant permission" that re-runs sign-in for the current scopes plus the missing set; existing sign-ins keep what they granted (no forced reconnect) · accepted · alternatives: chat only + upgrade (one extra trip for every mod); keep all 15 (status quo) · reversible: cheap
- [x] D2 D1 First launch — **welcome panel in the chat**: while no account is connected, the empty chat area shows "Welcome to ChatterSyn" with Connect Twitch / Connect YouTube / Open a channel… and "Twitch chat works without an account"; the YouTube row says "Connect your Google account…" instead of mentioning an API key; the panel goes once an account connects or chat arrives · accepted · alternatives: one-time welcome dialog; wording only · reversible: cheap
- [x] D3 C3 Update notice — **on by default, once a day, quiet**: ask GitHub for the latest release once a day (GitHub sees the IP and app version); if newer, a small "ChatterSyn X.Y.Z is available" link in the status bar — APT and Homebrew installs see the upgrade command instead of a download link; off switch in Settings → General; the privacy policy gets a line about it · accepted · alternatives: off by default (opt-in); Help menu check only · reversible: cheap
- [x] D4 Permission chooser — **a dialog when Connect Twitch Account… is pressed**, three levels each listing what it allows, **"Chat + moderate" preselected** (mods are a main audience) · accepted · alternatives: "Chat" preselected; radio buttons on Settings → Accounts · reversible: cheap
- [x] D5 B4 Disconnect — **revoke both**: Twitch (POST id.twitch.tv/oauth2/revoke — ends this sign-in only) and Google (oauth2.googleapis.com/revoke — Google: "removes all OAuth 2.0 scopes previously granted to a project, invalidating any issued access or refresh tokens", i.e. every computer); a line under the YouTube Disconnect button says it also signs ChatterSyn out on the user's other computers; local tokens are deleted even if a revoke fails · accepted · alternatives: revoke Twitch only; keep local-only delete · reversible: cheap
- [x] D6 A5 Second launch — **bring the running window forward**: a second launch hands over to the running copy and quits; the existing window comes to the front · accepted · alternatives: "already running" message; allow several copies (today) · reversible: cheap
- [x] D7 D2 Unhandled errors — **one dialog per session, then quiet**: the first unhandled error shows one dialog (details in crash.log); later ones go to the log plus a status-bar note "More errors — see the diagnostic log"; never a dialog while one is open · accepted · alternatives: never a dialog (status bar only) · reversible: cheap
- [x] D8 B3 Licence notices — **own build-time script, no new dependency**: lists every bundled package with its licence text into THIRD-PARTY-NOTICES.txt (Qt/PySide6 wheels ship no licence text, so the LGPL-3.0 and GPL-3.0 texts are kept in the repo); shipped with ChatterSyn's LICENSE in every build (Windows, macOS, .deb under /usr/share/doc/chattersyn/, Flatpak); Settings → About → "Open-source licences" opens it; a test fails when a bundled package has no licence text · accepted · alternatives: pip-licenses dev dependency · reversible: cheap
- [x] D9 C4 Security reports — **GitHub private vulnerability reporting + issue forms**: SECURITY.md points to the repo's private "Report a vulnerability" button (the developer switches it on in GitHub Settings → Code security); issue forms Bug (OS, version, install method, steps, diagnostic log) and Feature request; blank issues off · accepted · alternatives: an email address for security reports · reversible: cheap
- [x] D10 B5 Privacy contact — **GitHub only**: keep "open an issue", add "security or private matters: report privately (SECURITY.md)"; the policy also gains the OBS local page (v0.10.10), the update check (D3) and revoke-on-Disconnect (D5), with a new date · accepted · alternatives: list a public email address · reversible: cheap
- [x] D11 A4 Links — **YouTube messages get clickable links like Twitch**: http(s):// and www. links open in the browser (www. gets https://), trailing punctuation is not part of the link, for both platforms · accepted · alternatives: fix Twitch links only · reversible: cheap
- [x] D12 C6 Metadata — **the release script adds each version to the AppStream metainfo, and a test checks it matches the app version; docs/m4.md stays** (docs/ already holds developer notes); README "Settings and files" gains the Windows and Linux paths · accepted · alternatives: also move m4.md to docs/history/; drop the release list · reversible: cheap
- [x] D13 D7 Coverage — **not now**: no new dev package; only the pytest-asyncio loop-scope warning is fixed (D0a) · accepted · alternatives: add pytest-cov (dev only) · reversible: cheap
- [x] D14 B2 docs — **add a short note** to README and the site: YouTube features share a daily Google limit while the increase is pending; heavy users can add their own API key or Google app (Settings → Accounts, Advanced setup) · accepted · alternatives: no note · reversible: cheap
- [x] D15 Update notice for release candidates — **a stable build hears only about newer stable releases; a release-candidate build also hears about newer release candidates** · accepted · alternatives: stable releases only · reversible: cheap
- [x] D16 Update check in demo mode — **no check in `--demo`**: demo runs send nothing to GitHub and never show the notice · accepted · alternatives: check in demo too · reversible: cheap
- [x] D17 Licences link when running from source — **hidden**: Settings → About shows "Open-source licences" only in builds, where THIRD-PARTY-NOTICES.txt exists · accepted · alternatives: link to the project's LICENSE on GitHub · reversible: cheap
- [x] D18 Dismissing the update notice — **a ✕ hides it until the next version**, remembered across restarts; a newer release shows it again · accepted · alternatives: the notice stays until updated · reversible: cheap
- [x] D19 After "Grant permission" succeeds — **the command is not run again**: a row says "Twitch permission granted — try /<command> again." and the user retypes it · accepted · alternatives: re-run the command automatically (a raid or ban could fire minutes later) · reversible: cheap
- [x] D20 Empty channel name in "New Twitch Tab" — **opens no tab** (it opened the leftover default channel redcyberdragon29); found while planning, spec PRF-65 · accepted · alternatives: keep the default · reversible: cheap

## Goals / Non-Goals

Goals:
- A stranger's first contact is clear and safe: a short Twitch consent screen, a
  welcome panel instead of an error, licence notices in every build, a private
  way to report security problems.
- Users of every install method learn about new versions.
- One repeating error, a second launch or a dropped background job can no longer
  harm the session.

Non-Goals:
- Code signing and notarization (C1, C2): a separate change once the developer's
  Apple Developer and Azure accounts exist.
- Google verification (B1), the YouTube quota extension (B2 submission), live
  tests (D3) and clean-machine installs (C8): the developer's own tasks.
- Version 1.0.0 (C7), coverage measurement (D13), moving docs/m4.md (D12).

## Open questions

None.
