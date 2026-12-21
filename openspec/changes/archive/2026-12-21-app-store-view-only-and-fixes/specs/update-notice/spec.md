## MODIFIED Requirements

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
