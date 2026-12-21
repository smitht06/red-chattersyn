# update-notice Specification

## Purpose

Tells users of every install method when a newer ChatterSyn has been released, with
one small request a day that can be turned off. The App Store build is the exception:
the App Store brings its updates.

Terms:

- The **release list** is GitHub's list of the project's published releases
  (`https://api.github.com/repos/smitht06/red-chattersyn/releases`); drafts are not
  in it.
- A **stable** version has no release-candidate suffix (0.10.13); a **release
  candidate** has one (0.10.13rc1). Versions compare by number, and a release
  candidate comes before its final version (0.10.13rc1 < 0.10.13rc2 < 0.10.13).
- The **install method**: **APT** when ChatterSyn runs from /opt/chattersyn (where
  the .deb installs it); **Homebrew** when, on macOS, the folder
  /opt/homebrew/Caskroom/chattersyn exists; anything else (Windows zip, macOS DMG,
  Flatpak, source) is a **download install**.
- The **setting** is "Check for new versions" in Settings → General.

## Requirements

### Requirement: Daily check
With the setting on (the default), ChatterSyn SHALL request the release list at
most once per 24 hours, counted across restarts: shortly after start when the last
check is at least 24 hours old, and every 24 hours while it runs, counted on the clock,
so a check that came due while the computer slept runs shortly after it wakes. The
request SHALL identify itself only as "ChatterSyn/<version>". A failed request SHALL
show nothing and change nothing; the next daily check tries again. With the setting
off, in demo mode (`--demo`) and in the App Store build, ChatterSyn SHALL send no update
request.

#### Scenario: PRF-23 first start
- **WHEN** ChatterSyn starts for the first time with the setting on
- **THEN** it requests the release list once, shortly after start

#### Scenario: PRF-24 restart the same day
- **WHEN** ChatterSyn restarts 2 hours after its last check
- **THEN** it sends no update request until 24 hours after that check

#### Scenario: PRF-25 setting off
- **WHEN** the setting is off
- **THEN** no update request is sent at start or later

#### Scenario: PRF-26 check fails
- **WHEN** the update request fails or gets no answer
- **THEN** no notice, row or dialog appears

#### Scenario: PRF-27 demo mode
- **WHEN** ChatterSyn runs with `--demo`
- **THEN** no update request is sent

#### Scenario: AVF-105 after sleep
- **WHEN** ChatterSyn keeps running, the computer sleeps for 30 hours starting 20 hours
  after the last check, and then wakes
- **THEN** the update request is sent shortly after it wakes

### Requirement: Which releases count
A stable build SHALL consider only stable releases newer than itself; a
release-candidate build SHALL consider newer stable releases and newer release
candidates. The newest release that counts is the one announced.

#### Scenario: PRF-28 stable build ignores release candidates
- **WHEN** version 0.10.12 finds 0.10.13rc1 as the newest release
- **THEN** no notice appears

#### Scenario: PRF-29 release candidate sees the next candidate
- **WHEN** version 0.10.13rc1 finds 0.10.13rc2
- **THEN** the notice names 0.10.13rc2

#### Scenario: PRF-30 release candidate sees the final release
- **WHEN** version 0.10.13rc2 finds 0.10.13
- **THEN** the notice names 0.10.13

#### Scenario: PRF-35 already updated
- **WHEN** ChatterSyn 0.10.13 finds 0.10.13 as the newest release
- **THEN** no notice appears

### Requirement: The notice
When a newer release counts, the status bar SHALL show a notice linking to that
release's GitHub page: "ChatterSyn <version> is available" for a download install,
"ChatterSyn <version> is available — sudo apt update && sudo apt upgrade" for APT,
and "ChatterSyn <version> is available — brew upgrade --cask chattersyn" for
Homebrew. Turning the setting off SHALL hide a notice that is showing.

#### Scenario: PRF-31 download install
- **WHEN** a Windows build of 0.10.12 finds 0.10.13
- **THEN** the status bar shows "ChatterSyn 0.10.13 is available", linking to the
  v0.10.13 release page

#### Scenario: PRF-32 APT install
- **WHEN** an APT install of 0.10.12 finds 0.10.13
- **THEN** the notice reads "ChatterSyn 0.10.13 is available — sudo apt update &&
  sudo apt upgrade"

#### Scenario: PRF-33 Homebrew install
- **WHEN** a Homebrew install of 0.10.12 finds 0.10.13
- **THEN** the notice reads "ChatterSyn 0.10.13 is available — brew upgrade --cask
  chattersyn"

#### Scenario: PRF-64 setting turned off
- **WHEN** the user turns the setting off while a notice shows
- **THEN** the notice disappears

### Requirement: Dismissing the notice
A ✕ next to the notice SHALL hide it for that version, remembered across restarts;
a newer release SHALL show it again.

#### Scenario: PRF-34 dismissed
- **WHEN** the user presses ✕ on the 0.10.13 notice and restarts ChatterSyn
- **THEN** no notice shows until a release newer than 0.10.13 is found

### Requirement: No update check in the App Store build
The App Store build (ChatterSyn.app from the Mac App Store, bundle ID
net.redcyberdragon.ChatterSyn) gets its updates from the App Store. It SHALL send no
update request even when the setting was saved as on, and Settings → General SHALL NOT
show the setting.

#### Scenario: MAS-63 no request
- **WHEN** the App Store build runs for more than 24 hours with "Check for new
  versions" saved as on
- **THEN** no update request is sent and no update notice appears

#### Scenario: MAS-64 setting hidden
- **WHEN** the user opens Settings → General in the App Store build
- **THEN** "Check for new versions" is not shown
