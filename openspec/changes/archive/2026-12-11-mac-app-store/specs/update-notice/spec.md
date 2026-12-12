## MODIFIED Requirements

### Requirement: Daily check
With the setting on (the default), ChatterSyn SHALL request the release list at
most once per 24 hours, counted across restarts: shortly after start when the last
check is at least 24 hours old, and every 24 hours while it runs. The request SHALL
identify itself only as "ChatterSyn/<version>". A failed request SHALL show nothing
and change nothing; the next daily check tries again. With the setting off, in demo
mode (`--demo`) and in the App Store build, ChatterSyn SHALL send no update request.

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

## ADDED Requirements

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
