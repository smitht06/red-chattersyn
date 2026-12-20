## MODIFIED Requirements

### Requirement: YouTube stream states
When the tab's YouTube state is not live, the YouTube section SHALL show it in place of
viewers, uptime and likes: "Checking…" (looking for the stream), "Scheduled for <start
date and time>", "Offline", "Stream ended", "Channel not found", "Chat unavailable", or
"Waiting for YouTube quota until <time>" ("Waiting for shared YouTube quota until
<time>" when the tab waits for a shared-pool run-out under ChatterSyn's built-in
Google client, as the youtube-quota capability defines it).
Times SHALL be local, in the system's short format.

#### Scenario: YDB-19 scheduled stream
- **WHEN** the tab's YouTube stream is scheduled to start tomorrow at 20:00 local time
- **THEN** the YouTube section shows "Scheduled for" with tomorrow's date and 20:00,
  and the stream's title

#### Scenario: YDB-20 offline
- **WHEN** the tab follows a YouTube channel that is not live and has no scheduled
  stream
- **THEN** the YouTube section shows "Offline" and no viewers, uptime or likes

#### Scenario: YDB-21 quota wait
- **WHEN** the tab waits for the key pool (the user's own API key) until 09:05 local
  time
- **THEN** the YouTube section shows "Waiting for YouTube quota until 09:05"

#### Scenario: GSI-17 shared quota wait
- **WHEN** the tab waits for the shared pool until 09:05 local time while the Google
  sign-in uses the built-in client
- **THEN** the YouTube section shows "Waiting for shared YouTube quota until 09:05"

### Requirement: YouTube save results
The result of a save SHALL show in the YouTube section's status line like other panel
actions: the status texts on success, gone after about five seconds; an error that
stays until dismissed, giving YouTube's reason when it gives one. Each call of a save
SHALL count in the shared pool when made (1 unit to read the video, 50 to update it),
whether YouTube accepts it or not. Only a used-up shared pool SHALL stop a save: it
then fails with "Shared YouTube quota used up until <time>." for a shared-pool
run-out under ChatterSyn's built-in Google client, and with "YouTube quota used up
until <time>." for one under the user's own Google client (as the youtube-quota
capability defines both).

#### Scenario: YDB-36 refused save
- **WHEN** YouTube refuses a title save and gives a reason
- **THEN** the status line shows that reason and stays until the user clicks its ✕

#### Scenario: YDB-37 cost of a save
- **WHEN** the user saves a new title and category together
- **THEN** the shared pool's estimate grows by 51 units

#### Scenario: YDB-38 quota used up
- **WHEN** the shared pool is used up until 09:05 local time, the Google sign-in uses
  the built-in client, and the user clicks Save
- **THEN** nothing is sent and the status line shows "Shared YouTube quota used up
  until 09:05."

#### Scenario: GSI-18 own client quota used up
- **WHEN** the shared pool is used up until 09:05 local time, the Google sign-in uses
  the user's own Google client, and the user clicks Save
- **THEN** nothing is sent and the status line shows "YouTube quota used up until
  09:05."
