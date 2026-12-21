# mac-download Specification

## Purpose

Defines ChatterSyn's macOS download outside the Mac App Store: the DMG every release
carries, signed with the developer's Developer ID and notarized by Apple so that macOS
opens it without warnings, the Homebrew cask that installs from the same DMG, the
release checks, and the setup the developer needs for it.

Terms:

- A **release tag** is a pushed vX.Y.Z or vX.Y.ZrcN tag. A push to main and a run
  started by hand are not release tags, even when the run is started on a tag.
- The **DMG** is chattersyn-X.Y.Z-macos-arm64.dmg, X.Y.Z being the version (0.10.18
  or 0.10.18rc1); **ChatterSyn.dmg** is a copy of it under a fixed name.
- The **Developer ID secrets** are the GitHub Actions secrets DEVELOPER_ID_CERT_P12
  (the Developer ID Application certificate's .p12, base64-encoded) and
  DEVELOPER_ID_CERT_PASSWORD (its password).
- The **API key secrets** are the App Store Connect API key secrets the App Store job
  already uses: the key, its key ID and its issuer ID.
- **Notarized** means Apple's notary service accepted the file and its ticket is
  stapled to it, so Gatekeeper accepts it without asking Apple.

## Requirements

### Requirement: A DMG replaces the macOS zip
The macOS build SHALL package chattersyn.app (bundle ID com.chattersyn.app) in the
DMG. Every GitHub release, stable or pre-release, SHALL carry the DMG and
ChatterSyn.dmg with identical bytes, and no macOS zip. Opening the DMG SHALL show a
volume named ChatterSyn with chattersyn.app next to a shortcut to the Applications
folder.

#### Scenario: DMG-1 release assets
- **WHEN** the release v0.10.18 is published
- **THEN** it has chattersyn-0.10.18-macos-arm64.dmg and ChatterSyn.dmg with identical
  bytes, and no chattersyn-0.10.18-macos-arm64.zip

#### Scenario: DMG-2 pre-release assets
- **WHEN** the pre-release v0.10.18rc1 is published
- **THEN** it has chattersyn-0.10.18rc1-macos-arm64.dmg and ChatterSyn.dmg with
  identical bytes

#### Scenario: DMG-3 opening the DMG
- **WHEN** a user opens the DMG
- **THEN** Finder shows the ChatterSyn volume with chattersyn.app and an Applications
  shortcut, and dragging chattersyn.app onto the shortcut copies it to /Applications

### Requirement: Signed and notarized on release tags
On a release tag, CI SHALL sign all code in chattersyn.app with the Developer ID
Application certificate, the hardened runtime and a secure timestamp; smoke-test the
signed app; notarize and staple it; then build the DMG from it and sign, notarize and
staple the DMG. The signature SHALL carry no entitlements but those the signed app
needs to pass the smoke test. CI SHALL need no secrets but the Developer ID secrets
and the API key secrets.

#### Scenario: DMG-4 downloaded with a browser
- **WHEN** a user downloads a release's DMG with a browser, opens it and starts
  chattersyn.app, from the DMG or after copying it to /Applications
- **THEN** macOS starts it without saying that it can't check the app for malicious
  software, and without a trip to System Settings

#### Scenario: DMG-5 first launch offline
- **WHEN** chattersyn.app, copied out of the DMG, is first started on a Mac with no
  network
- **THEN** Gatekeeper accepts it, because its notarization ticket is stapled to it

#### Scenario: DMG-6 smoke test on the signed app
- **WHEN** a release tag's macOS build runs the smoke test
- **THEN** it runs the app signed with the Developer ID certificate and the hardened
  runtime, and an early exit fails the build

#### Scenario: DMG-7 no other secret
- **WHEN** the Developer ID secrets and the API key secrets are set
- **THEN** a release tag's macOS build signs and notarizes with them alone

### Requirement: Notary wait
Each notarization (the app, then the DMG) SHALL wait at most 30 minutes for Apple's
notary service; a wait that runs out SHALL fail the macOS build. An upload to the
notary service that fails with a network error SHALL be retried up to twice. On a
release tag, the macOS build SHALL be allowed 120 minutes.

#### Scenario: DMG-26 no answer in 30 minutes
- **WHEN** Apple's notary service hasn't answered 30 minutes after the app was
  uploaded
- **THEN** the macOS build fails, and its log says the notarization timed out

#### Scenario: DMG-27 upload network error
- **WHEN** the upload of the DMG to the notary service fails with a network error
  and the second attempt succeeds
- **THEN** notarizing goes on and the build doesn't fail for it

### Requirement: A failed signing fails the release
On a release tag, the macOS build SHALL fail when a Developer ID secret or an API key
secret is missing, when signing or notarizing fails, or when Gatekeeper doesn't
accept the app or the DMG as notarized Developer ID software or finds no stapled
ticket. A release tag SHALL never publish a DMG that is signed ad hoc or not
notarized: the GitHub release, APT and Homebrew SHALL stay on the previous version.
The App Store job SHALL go on as before: it runs on its own.

#### Scenario: DMG-8 missing secret
- **WHEN** a release tag is pushed and the Developer ID certificate's password secret
  is not set
- **THEN** the macOS build fails with an error naming DEVELOPER_ID_CERT_PASSWORD, and
  no GitHub release, APT index or Homebrew cask is published for the tag

#### Scenario: DMG-9 notarization rejected
- **WHEN** Apple's notary service rejects the app or the DMG
- **THEN** the macOS build fails and its log shows the notary service's reasons

#### Scenario: DMG-10 Gatekeeper check fails
- **WHEN** notarizing succeeded but Gatekeeper doesn't accept the app or the DMG as
  notarized Developer ID software, or one of them has no stapled ticket
- **THEN** the macOS build fails

### Requirement: Ad-hoc DMG on other runs
A push to main and a run started by hand SHALL build the DMG with the app signed ad
hoc, as before, and nothing notarized, and SHALL need neither the Developer ID secrets
nor the API key secrets. A run started by hand SHALL never publish release assets,
even when it runs on a tag.

#### Scenario: DMG-11 push to main
- **WHEN** a commit is pushed to main
- **THEN** the macOS build produces the DMG with chattersyn.app signed ad hoc, without
  notarizing and without reading an Apple secret

#### Scenario: DMG-28 run by hand on a tag
- **WHEN** the workflow is started by hand on the tag v0.10.18
- **THEN** the v0.10.18 release keeps its notarized DMGs: the run uploads nothing to
  it

### Requirement: Homebrew installs from the DMG
The cask the homebrew job publishes SHALL download the release's DMG
(chattersyn-X.Y.Z-macos-arm64.dmg) with the sha256 of that file on GitHub, and install
chattersyn.app from it. The tap's README SHALL say that the app is signed with a
Developer ID and notarized by Apple, and SHALL NOT tell users how to get past
Gatekeeper.

#### Scenario: DMG-12 cask
- **WHEN** the homebrew job publishes 0.10.18
- **THEN** the tap's cask downloads chattersyn-0.10.18-macos-arm64.dmg from the
  v0.10.18 release, with that file's sha256, and installs chattersyn.app

#### Scenario: DMG-13 upgrade from the zip
- **WHEN** a user who installed 0.10.17 with Homebrew runs
  `brew upgrade --cask chattersyn` after 0.10.18 is published
- **THEN** chattersyn.app 0.10.18 from the DMG replaces 0.10.17 in /Applications

#### Scenario: DMG-14 tap README
- **WHEN** someone reads the tap's README
- **THEN** it says the app is signed with a Developer ID and notarized, and gives no
  right-click → Open or similar Gatekeeper step

### Requirement: Release tools check the DMGs
`scripts/release_tools.py verify` SHALL report a release as incomplete when the DMG
or ChatterSyn.dmg is missing from it, and SHALL NOT expect a macOS zip.

#### Scenario: DMG-15 missing fixed-name copy
- **WHEN** verify runs for 0.10.18 and the release has no ChatterSyn.dmg
- **THEN** it names ChatterSyn.dmg as missing and exits non-zero

#### Scenario: DMG-16 complete release
- **WHEN** the v0.10.18 release has both DMGs and every other expected file, and no
  macOS zip
- **THEN** verify reports nothing missing from the release

### Requirement: Developer ID setup checklist
docs/developer-id-setup.md SHALL take the developer from creating the Developer ID
Application certificate (only the Account Holder can) through exporting it as a .p12
with a password and checking it with the setup checker to adding both Developer ID
secrets, by name. It SHALL say that notarizing reuses the App Store setup's API key
secrets.

#### Scenario: DMG-17 following the checklist
- **WHEN** the developer reads the checklist
- **THEN** it takes them from creating the certificate to DEVELOPER_ID_CERT_P12 and
  DEVELOPER_ID_CERT_PASSWORD set, with the setup checker run in between

### Requirement: What the checklist warns about
The checklist SHALL warn that every release tag fails until both Developer ID secrets
are set, and say that a failed release tag is recovered by fixing the cause and
choosing Re-run failed jobs on its CI run. It SHALL say that the site's Download for
Mac link works only once a stable release carries ChatterSyn.dmg, so the stable
release should follow a good rc soon, and that the certificate is replaced the same
way before it expires.

#### Scenario: DMG-30 warnings
- **WHEN** the developer reads the checklist before the first release tag
- **THEN** it warns that release tags fail without both secrets, says how to recover
  a failed one, says the Download for Mac link works from the first stable release
  with the DMG, and says how to replace the certificate

### Requirement: Setup checker checks the Developer ID certificate
`scripts/appstore_check.py` SHALL take the Developer ID certificate (.p12), ask for
its password without showing, printing or saving it, and print one line per check and
the certificate's expiry date. It SHALL exit non-zero when the password doesn't open
the file, when the file holds no private key, when the certificate isn't a Developer
ID Application certificate, or when it has expired.

#### Scenario: DMG-18 wrong certificate type
- **WHEN** an Apple Distribution certificate is given as the Developer ID certificate
- **THEN** it names that certificate's type and exits non-zero

#### Scenario: DMG-19 wrong password
- **WHEN** the password doesn't open the Developer ID .p12
- **THEN** it says the password doesn't open that file, without printing it, and exits
  non-zero

#### Scenario: DMG-20 expired certificate
- **WHEN** the Developer ID certificate has expired
- **THEN** it prints the certificate's expiry date and exits non-zero

#### Scenario: DMG-29 no private key
- **WHEN** the Developer ID .p12 holds the certificate but not its private key
- **THEN** it says the private key is missing and exits non-zero

### Requirement: Developer ID certificate checked alone
The setup checker SHALL take the Developer ID certificate alone or together with all
the App Store files (both certificates, the profile and the API key). Given the
Developer ID certificate alone, it SHALL check only that certificate and not contact
App Store Connect. Given only the App Store files, it SHALL check them as before.
Given only some of the App Store files, it SHALL name the missing ones and exit
non-zero without checking anything.

#### Scenario: DMG-21 certificate alone
- **WHEN** only a valid Developer ID Application certificate is given
- **THEN** it prints its checks as passed with the expiry date, checks no App Store
  file, doesn't contact App Store Connect, and exits 0

#### Scenario: DMG-25 only some App Store files
- **WHEN** the checker is given the Developer ID certificate and the profile, but
  neither App Store certificate nor the API key
- **THEN** it names the missing App Store files and exits non-zero without checking
  anything

### Requirement: Certificate downloads retry
CI SHALL try each download of an Apple intermediate certificate up to three times. When the
older Developer ID intermediate (the one before G2) still can't be downloaded, the macOS
build SHALL go on and leave a notice saying so; when the Developer ID G2 or the WWDR G3
intermediate can't be downloaded, the step SHALL fail.

#### Scenario: AVF-108 a failed try
- **WHEN** the first download of the Developer ID G2 intermediate fails and the second
  succeeds
- **THEN** the signing step goes on as usual

#### Scenario: AVF-109 the older intermediate is gone
- **WHEN** Apple no longer serves the older Developer ID intermediate
- **THEN** the macOS build goes on and leaves a notice saying it couldn't be downloaded

### Requirement: Temporary keychains are always deleted
The temporary keychain a CI job creates for signing SHALL be deleted at the job's end,
even when the step that fills it fails partway.

#### Scenario: AVF-110 keychain step fails
- **WHEN** the keychain step fails after creating the keychain and before importing every
  certificate
- **THEN** the job's cleanup still deletes that keychain
