## MODIFIED Requirements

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
