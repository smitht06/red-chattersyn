## Why

The macOS download is a zip of an app signed ad hoc and not notarized. macOS blocks
such an app when it comes from a browser: since macOS 15 the user has to find "Open
Anyway" in System Settings before it starts. The tap's README tells users to get past
Gatekeeper, and the README and site offer Mac users Homebrew only. An ad-hoc app also
gets a new code identity with every release, so macOS asks for Keychain access again
after each update. A download signed with ChatterSyn's Developer ID and notarized by
Apple opens like any other Mac app and keeps one identity across updates.

## What Changes

- Every release carries a DMG, chattersyn-X.Y.Z-macos-arm64.dmg, plus a fixed-name
  copy, ChatterSyn.dmg, instead of the macOS zip (D1, D7). Opening it shows
  chattersyn.app next to an Applications shortcut (D5); the app keeps its name and
  bundle ID (D6).
- On release tags (stable and rc) CI signs the app with the Developer ID Application
  certificate, the hardened runtime and a secure timestamp, smoke-tests the signed
  app, notarizes and staples it, then signs, notarizes and staples the DMG, and checks
  both with Gatekeeper (D3, D9–D11). Notarizing reuses the App Store Connect API key;
  the only new secrets are the certificate and its password (D2).
- A missing secret, a failed signing or notarization, or a failed Gatekeeper check
  fails the macOS build, so no GitHub release, APT or Homebrew update goes out for
  that tag (D4); the App Store job runs on its own as before (D17). Each notarization
  waits at most 30 minutes (D15). Pushes to main and runs started by hand still build
  the DMG, signed ad hoc and not notarized, and runs started by hand never publish
  (D12, D20).
- The Homebrew cask installs from the DMG; the tap's README says the app is signed
  and notarized (D1). Release verification expects both DMGs and no macOS zip.
- The README and the site offer the DMG first and Homebrew second; the site gets a
  "Download for Mac" button that links the latest stable release's ChatterSyn.dmg
  (D7). The bug form's install methods name the macOS DMG instead of the zip.
- New checklist docs/developer-id-setup.md, and scripts/appstore_check.py also checks
  the Developer ID certificate, alone or with the App Store files (D8).

## Capabilities

### New Capabilities

- `mac-download`: the signed, notarized macOS DMG, its CI steps and failure rules,
  the Homebrew cask's source, release verification, and the Developer ID setup.

### Modified Capabilities

- `distribution`: the licence notices sit in the app of the macOS DMG, not a zip.
- `public-docs`: the bug form names the macOS DMG; the README and site offer the DMG
  first.
- `app-store`: the text to paste after App Store approval also offers the DMG.

## Impact

- CI: build.yml's macOS build leg (signing, notarizing, DMG, Gatekeeper checks), the
  homebrew job (locates and hashes the DMG), the release job's assets.
- Scripts: scripts/gen_cask.py and packaging/homebrew/ (cask template, tap README),
  scripts/release_tools.py (expected assets), scripts/appstore_check.py and
  scripts/appstore_files.py (Developer ID certificate).
- Docs: README.md, site/index.html, .github/ISSUE_TEMPLATE/bug.yml, the new
  docs/developer-id-setup.md, docs/app-store-setup.md step 17.
- Rollout: the developer creates the certificate and adds the two secrets before the
  next release tag; until then every release tag fails (D4). The site's Download for
  Mac link answers "Not Found" until a stable release carries ChatterSyn.dmg, so the
  stable release follows a good rc soon (D13).
- At archive, hand-update stale wording the merge can't reach (Purpose/Terms): the
  app-store Terms ("Homebrew build … from the GitHub release zip") and the
  update-notice Terms ("macOS zip" as a download install) say DMG.
- Not in this change: Windows signing; the App Store build's YouTube changes
  (a separate change).
