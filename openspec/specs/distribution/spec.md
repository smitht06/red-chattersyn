# distribution Specification

## Purpose

Defines what every ChatterSyn build carries besides the app itself: the licence
notices of everything bundled with it, Linux metadata that names the current
version, and a Homebrew uninstall that removes all of ChatterSyn's folders.

Terms:

- A **build** is a released package: the Windows zip, the macOS app, the App Store
  build, the .deb and the Flatpak.
- The **notices file** is THIRD-PARTY-NOTICES.txt: one entry per Python package in
  the build with its name, version, licence and full licence text; Qt for Python
  (PySide6, shiboken6) ships no licence text, so its entry carries the full LGPL-3.0
  and GPL-3.0 texts.
- **ChatterSyn's licence** is the repository's LICENSE (BSD 3-Clause).

## Requirements

### Requirement: Licence notices in every build
Every build SHALL contain the notices file and ChatterSyn's licence: next to
chattersyn.exe in the Windows zip; in Contents/Resources of chattersyn.app (macOS DMG
and Homebrew cask) and of ChatterSyn.app (App Store build); as
/usr/share/doc/chattersyn/THIRD-PARTY-NOTICES.txt and
/usr/share/doc/chattersyn/copyright in the .deb; and in
/app/share/licenses/net.redcyberdragon.ChatterSyn/ in the Flatpak. The notices
check SHALL fail, naming the package, when a bundled package has no licence text.

#### Scenario: PRF-50 Windows zip
- **WHEN** the Windows zip is unpacked
- **THEN** THIRD-PARTY-NOTICES.txt and LICENSE are next to chattersyn.exe, and the
  notices file has an entry for PySide6 with the LGPL-3.0 text

#### Scenario: PRF-51 .deb
- **WHEN** the .deb is installed
- **THEN** /usr/share/doc/chattersyn/copyright holds ChatterSyn's licence and
  /usr/share/doc/chattersyn/THIRD-PARTY-NOTICES.txt exists

#### Scenario: PRF-52 package without licence text
- **WHEN** a bundled package has no licence text
- **THEN** the notices check fails and names that package

#### Scenario: MAS-66 App Store build
- **WHEN** the App Store build is installed
- **THEN** ChatterSyn.app/Contents/Resources holds THIRD-PARTY-NOTICES.txt and
  LICENSE, and Settings → About's "Open-source licences" opens the notices file

### Requirement: Licences in Settings → About
In a build, Settings → About SHALL show "Open-source licences", which opens the
notices file in the system's text viewer. When ChatterSyn runs from source, the link
SHALL NOT be shown.

#### Scenario: PRF-53 build
- **WHEN** a user of the Windows build clicks "Open-source licences" in Settings →
  About
- **THEN** THIRD-PARTY-NOTICES.txt opens

#### Scenario: PRF-54 from source
- **WHEN** ChatterSyn runs from source
- **THEN** Settings → About shows no "Open-source licences" link

### Requirement: Linux metadata names the current version
The newest release in the AppStream metainfo SHALL be ChatterSyn's current version;
the release script SHALL add each new version with its release date.

#### Scenario: PRF-55 after a release
- **WHEN** version 0.10.13 is released with the release script
- **THEN** the metainfo's newest release entry is 0.10.13 with that day's date

### Requirement: Homebrew uninstall removes every folder
`brew uninstall --zap chattersyn` SHALL remove ChatterSyn's folders in
~/Library/Preferences, ~/Library/Application Support and ~/Library/Caches; the
sign-in entries in the macOS Keychain stay, as documented.

#### Scenario: PRF-56 zap
- **WHEN** the user runs `brew uninstall --zap chattersyn`
- **THEN** ~/Library/Preferences/ChatterSyn, ~/Library/Application Support/ChatterSyn
  and ~/Library/Caches/ChatterSyn no longer exist

### Requirement: Ko-fi link in Settings → About
Settings → About SHALL show the link "Support ChatterSyn on Ko-fi", which opens
https://ko-fi.com/redcyberdragon. It SHALL show in every build except the App Store
build (ChatterSyn.app from the Mac App Store, bundle ID
net.redcyberdragon.ChatterSyn), and when running from source.

#### Scenario: MAS-67 Windows build
- **WHEN** a user of the Windows build opens Settings → About
- **THEN** "Support ChatterSyn on Ko-fi" is shown and opens
  https://ko-fi.com/redcyberdragon in the browser

### Requirement: Ko-fi link in the App Store build
The App Store build SHALL read the Mac's App Store storefront each time Settings
opens. It SHALL show the Ko-fi link in Settings → About only while that storefront is
the United States. When the storefront is another country or can't be read, it SHALL
show no Ko-fi link anywhere.

#### Scenario: MAS-68 United States storefront
- **WHEN** the App Store build runs on a Mac whose App Store storefront is the United
  States and the user opens Settings → About
- **THEN** "Support ChatterSyn on Ko-fi" is shown

#### Scenario: MAS-69 another storefront
- **WHEN** the App Store build runs on a Mac whose App Store storefront is the United
  Kingdom
- **THEN** no Ko-fi link appears anywhere in the app

#### Scenario: MAS-70 storefront unknown
- **WHEN** the App Store build can't read the storefront
- **THEN** no Ko-fi link appears anywhere in the app
