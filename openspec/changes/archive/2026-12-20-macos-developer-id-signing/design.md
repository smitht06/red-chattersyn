# Design: macos-developer-id-signing

## Decision log

<!-- grillspec: depth=standard council=no budget=15 asked=12 -->

### Open

> Facts (17 Dec): build job's macOS leg signs ad hoc (`codesign --force --deep --sign -`),
> zips with ditto as chattersyn-X.Y.Z-macos-arm64.zip; the release job uploads artifacts/*;
> the homebrew job hashes the REMOTE zip and gen_cask.py writes the cask (url = that zip,
> `app "chattersyn.app"`, bundle ID com.chattersyn.app); release_tools verify expects
> macos-arm64.zip. Tap README says "Ad-hoc signed, not notarized"; README/site offer only
> Homebrew for macOS. The App Store job already imports .p12s into a temporary keychain
> and holds the App Store Connect API key secrets (team key, App Manager access; notarytool
> accepts Developer, App Manager or Admin team keys). Update notice: "homebrew" only when
> /opt/homebrew/Caskroom/chattersyn exists, else "download" (no brew hint) — fine for DMG
> users. Ad-hoc builds change code identity every release (Keychain asks again each
> update); a Developer ID build keeps a stable identity, so after one "Always Allow" the
> prompts stop. Windows signing is not part of this change (user asked for Mac).

### Settled

- [x] D1 Mac download format — **a DMG replaces the zip**: one signed, notarized chattersyn-X.Y.Z-macos-arm64.dmg per release, and the Homebrew cask installs from that same DMG · accepted · alternatives: DMG plus zip (two files to build and check), notarized zip only (no DMG) · reversible: cheap
- [x] D2 Notarization credentials — **reuse the App Store Connect API key** already in the GitHub secrets (team key, App Manager access); the only new secrets are the Developer ID Application certificate and its password · accepted · alternatives: a separate API key or an Apple ID app-specific password (2–3 more secrets) · reversible: cheap
- [x] D3 When CI signs and notarizes — **release tags only**: rc tags are the test run; pushes to main keep building ad hoc · accepted · alternatives: every push to main (catches problems earlier, slower CI) · reversible: cheap
- [x] D4 Failure on a release tag — **fail the whole release**: missing secrets or a failed signing or notarization fails the macOS build, so nothing is published (an Apple outage delays Linux and Windows too) · accepted · alternatives: ship ad hoc with a warning; release without the Mac download (extra CI logic) · reversible: cheap
- [x] D5 DMG window — **plain**: chattersyn.app next to an Applications shortcut, built with hdiutil, no background art · accepted · alternatives: styled background with an arrow (art plus a fragile Finder/AppleScript layout step on CI) · reversible: cheap
- [x] D6 App bundle name — **keep chattersyn.app** (bundle ID com.chattersyn.app unchanged) · accepted · alternatives: rename to ChatterSyn.app (touches cask, CI, tests; still clashes with the App Store copy's file name) · reversible: cheap
- [x] D7 README and site — **DMG first, Homebrew second; the site gets a "Download for Mac" button** linking the newest DMG through a fixed-name copy, ChatterSyn.dmg, attached to each release (`/releases/latest/download/ChatterSyn.dmg`; rc pre-releases are never "latest") · accepted · alternatives: DMG first with a link to the release page (no extra file); Homebrew first, DMG second · reversible: cheap
- [x] D8 Setup help — **checklist doc plus the setup checker**: a short checklist (create the Developer ID Application certificate, export the .p12, add the 2 GitHub secrets), and scripts/appstore_check.py also validates that .p12 (certificate type, password, expiry) before upload · accepted · alternatives: checklist doc only (mistakes show on the first rc) · reversible: cheap
- [x] D9 Gatekeeper checks in CI — on a release tag, after notarizing, CI checks the app and the DMG with Gatekeeper (`spctl`) and the stapled tickets (`stapler validate`); any failure fails the build (D4) · agent's call · alternatives: trust notarytool's "Accepted" alone · reversible: cheap
- [x] D10 Notarize the app, then the DMG — notarize and staple chattersyn.app, then build, sign, notarize and staple the DMG, so the app also opens offline on first launch once copied out (Homebrew copies it out of the DMG too); a few extra CI minutes per release · agent's call · alternatives: notarize only the DMG (app checked online at first launch) · reversible: cheap
- [x] D11 Hardened runtime — every binary signed with the hardened runtime and a secure timestamp (notarization requires both), with the fewest entitlements that let the smoke test pass · agent's call · reversible: cheap
- [x] D12 Pushes to main — still package the DMG (ad hoc, not notarized), so the DMG step runs on every push and only signing and notarizing wait for tags (D3) · agent's call · reversible: cheap
- [x] D13 Download link before the first stable DMG release — **accept the gap**: until a stable release carries ChatterSyn.dmg, the site button and README link open GitHub's Not Found page; release the stable version soon after a good rc · accepted · alternatives: link the release page until then (a follow-up edit); hold the README and site edits for the stable release (a ~45-minute gap remains) · reversible: cheap
- [x] D14 Text to paste after App Store approval — **App Store, then the DMG, then Homebrew**: install either the App Store version or chattersyn.app, not both, with switching steps for each · accepted · alternatives: App Store and Homebrew only (the DMG stays on the release page) · reversible: cheap
- [x] D15 Notary wait — **30 minutes each** (the app, then the DMG); an upload network error is retried twice; a wait that runs out fails the release (D4); the macOS build's cap grows from 45 to 120 minutes on release tags · accepted · alternatives: 60 minutes each (cap 180) · reversible: cheap
- [x] D16 Setup checker — **the Developer ID certificate alone or with all the App Store files**: alone it checks only that certificate, without App Store Connect; App Store-only runs work as today · accepted · alternatives: only together with all the App Store files · reversible: cheap
- [x] D17 App Store job — **unchanged when the Mac signing fails**: it still runs on its own (MAS-20) and may upload to TestFlight; D4's "nothing is published" means the GitHub release, APT and Homebrew · agent's call · reversible: cheap
- [x] D18 Entitlements — the Developer ID signature **starts with none** and gains one only when the signed app fails the smoke test without it (rc tags show it, D3); pushes to main keep today's ad-hoc signature without the hardened runtime, whose library validation refuses libraries that have no team ID · agent's call · reversible: cheap
- [x] D19 Secret names — **DEVELOPER_ID_CERT_P12** (the .p12, base64, like the App Store .p12 secrets) and **DEVELOPER_ID_CERT_PASSWORD** · agent's call · reversible: cheap
- [x] D20 Runs started by hand **never publish release assets**, even on a tag: they build ad hoc (D3, D12), and an upload would replace the notarized DMGs · agent's call · reversible: cheap
- [x] D21 DMG volume name — **ChatterSyn** · agent's call · reversible: cheap
- [x] D22 The checker also **fails a Developer ID .p12 without its private key** (CI can't sign with it; the usual export mistake) · agent's call (part of D8) · reversible: cheap

## Goals / Non-Goals

Goals: every release's macOS download opens like any other Mac app (signed with the
Developer ID, notarized, stapled), from a browser or from Homebrew; one app identity
across updates; a failed signing never ships; the developer's setup is one checklist
and one checker run.

Non-goals: Windows signing; the App Store build's YouTube changes (their own change);
a styled DMG window; renaming chattersyn.app; notarizing pushes to main.

## Open questions

None deferred.
