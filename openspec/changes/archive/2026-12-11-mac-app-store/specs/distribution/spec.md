## MODIFIED Requirements

### Requirement: Licence notices in every build
Every build SHALL contain the notices file and ChatterSyn's licence: next to
chattersyn.exe in the Windows zip; in Contents/Resources of chattersyn.app (macOS zip)
and of ChatterSyn.app (App Store build); as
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

## ADDED Requirements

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
