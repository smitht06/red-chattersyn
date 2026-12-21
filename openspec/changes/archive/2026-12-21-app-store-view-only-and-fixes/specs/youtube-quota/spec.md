## ADDED Requirements

### Requirement: The App Store pool
In the App Store build, reads made with the built-in key SHALL count in the App Store
pool: the daily quota of the App Store build's Google project, shared by everyone who uses
the App Store build. It SHALL run out and resume like the key pool (see "Quota pools run
out separately"), while calls made with an own Google client's sign-in go on.

#### Scenario: AVF-112 the pool runs out and resets
- **WHEN** YouTube reports the App Store pool used up while two tabs read with the
  built-in key
- **THEN** both tabs wait without further calls, and they read again after the next
  midnight Pacific Time without a restart

### Requirement: App Store pool texts
While the App Store pool is used up, the tabs whose reads wait SHALL show "Shared YouTube
quota used up · resumes at HH:MM", and each of them SHALL get one row per run-out (as "When
a quota row appears" says): "The App Store version's daily YouTube quota, shared by
everyone who uses it, is used up until HH:MM. Your own YouTube API key avoids it: Settings
→ Accounts", where "Settings → Accounts" is a link that opens Settings on its Accounts
page.

#### Scenario: AVF-59 App Store pool used up
- **WHEN** the App Store pool runs out while an App Store build user who isn't signed in
  reads two public chats
- **THEN** both tabs show "Shared YouTube quota used up · resumes at HH:MM" and get the
  row once each, with a working "Settings → Accounts" link

#### Scenario: AVF-60 own key during the wait
- **WHEN** the user saves their own API key during that wait
- **THEN** both chats are read again at once with the key

### Requirement: A failing built-in key
When Google rejects the built-in key as invalid, expired, restricted, or for an API that
is not enabled, the App Store build SHALL stop its reads with that key until it restarts,
the tabs whose reads used it SHALL show "YouTube reading paused · add your own API key in
Settings → Accounts", and Settings → Accounts SHALL show under the Data API key field
"ChatterSyn's YouTube key isn't working — add your own API key to read YouTube chats".

#### Scenario: AVF-61 key rejected
- **WHEN** Google rejects the built-in key during a channel check
- **THEN** YouTube reading stops, the tab shows "YouTube reading paused · add your own API
  key in Settings → Accounts", and Settings → Accounts shows "ChatterSyn's YouTube key
  isn't working — add your own API key to read YouTube chats"

### Requirement: Own credentials end the built-in key's pause
In the App Store build, saving an own API key, or completing a sign-in with an own Google
client, SHALL start the reads paused by a failing built-in key, or waiting for the App
Store pool, again at once, with the key or the sign-in.

#### Scenario: AVF-124 own key after the key failed
- **WHEN** the built-in key was rejected and the user saves their own API key
- **THEN** the paused tabs read again at once with the user's key

#### Scenario: AVF-125 own client during an App Store pool wait
- **WHEN** the App Store pool is used up and the user completes a sign-in with their own
  Google client
- **THEN** the waiting tabs read again at once with that sign-in

## MODIFIED Requirements

### Requirement: The user's own API key pays for public reads
When the user has set their own YouTube API key, ChatterSyn SHALL make public reads
with it: channel and video checks, viewer statistics, name lookups, user-card
lookups, and reading live chats through the streaming reader. Sending, bans and
unbans, everything the Stream tab does (checks, chat reading, viewer statistics)
and the REST chat reader SHALL use the Google sign-in. Without an API key, every
call SHALL use the sign-in, except that the App Store build makes public reads with
its built-in key while the user isn't signed in (see the app-store capability).

#### Scenario: YQB-21 channel checks with an API key
- **WHEN** a signed-in user who set an API key has a channel tab open
- **THEN** the channel tab's checks are made with the API key, not the sign-in

#### Scenario: YQB-22 reading a public chat with an API key
- **WHEN** a signed-in user who set an API key opens a public live stream
- **THEN** its chat is read with the API key

#### Scenario: YQB-23 sending still uses the sign-in
- **WHEN** a signed-in user who set an API key sends a message to YouTube chat
- **THEN** the message is sent with the sign-in

#### Scenario: YQB-24 Stream tab still uses the sign-in
- **WHEN** a signed-in user who set an API key has the Stream tab open while their
  own broadcast is live
- **THEN** the checks, the chat reading and the viewer statistics of the Stream tab
  use the sign-in

#### Scenario: YQB-25 no API key
- **WHEN** a signed-in user has not set an API key
- **THEN** all YouTube calls use the sign-in

#### Scenario: AVF-62 App Store build without a sign-in
- **WHEN** an App Store build user with no sign-in and no own API key has a channel tab
  open
- **THEN** the channel tab's checks are made with the built-in key

### Requirement: Own credentials during a shared wait
A sign-in completed with a different Google client than the one the shared pool ran
out under SHALL end the wait at once, because that used-up state belongs to the other
client's Google project: the waiting tabs start again as after a reset, the YouTube
send toggles are enabled again in the on/off state they had before, and the shared
pool's estimate starts again from zero. A sign-in with the same client SHALL keep the
wait, and the YouTube send toggles' tooltips SHALL show the wait's text again. An API
key saved during the wait SHALL let public reads go on with the key at once, while sends
keep waiting.

#### Scenario: GSI-28 own client ends the wait
- **WHEN** the shared pool ran out while the sign-in used the built-in client, and the
  user signs in with an own Google client
- **THEN** the waiting tabs check again at once without a restart, and the YouTube send
  toggles are enabled again

#### Scenario: GSI-31 same client keeps waiting
- **WHEN** the shared pool ran out while the sign-in used the built-in client, and the
  user disconnects YouTube and signs in again with the built-in client
- **THEN** the tabs keep waiting until the resume time they showed

#### Scenario: GSI-29 API key during the wait
- **WHEN** the shared pool ran out while the sign-in used the built-in client, and the
  user saves their own API key in Settings
- **THEN** public chats are read again at once with the key, and the YouTube send
  toggles stay off until the reset

#### Scenario: AVF-63 tooltip after signing in again
- **WHEN** the shared pool ran out while the sign-in used the built-in client, and the
  user disconnects YouTube and signs in again with the built-in client
- **THEN** the YouTube send toggle's tooltip reads "Shared YouTube quota used up —
  resumes at HH:MM", not that YouTube is signed out

### Requirement: Quota rows
When the shared pool runs out under the built-in client, every tab with a YouTube chat
SHALL get the shared-limit row: tabs whose reads wait, and tabs whose reads go on with
the user's API key while their sends wait. The shared-limit row reads:

"ChatterSyn's daily YouTube quota, shared by everyone who uses its built-in Google
sign-in, is used up until HH:MM. Your own YouTube API key (for public chats) or your
own Google client (for everything) avoids it: Settings → Accounts"

where "Settings → Accounts" is a link that opens Settings on its Accounts page. When
the key pool runs out, or the shared pool runs out under the user's own Google client,
the tabs whose reads wait SHALL get "YouTube quota used up · resumes at HH:MM" instead.
HH:MM is the resume time in local time, the same as in the tabs' status. Every quota row
SHALL also be written to its tab's chat log.

#### Scenario: GSI-11 the shared-limit row
- **WHEN** the shared pool runs out under the built-in client, and a tab reads its chat
  with the sign-in
- **THEN** that tab's chat shows the shared-limit row, with the resume time its status
  shows and a "Settings → Accounts" link

#### Scenario: GSI-12 the link
- **WHEN** the user clicks "Settings → Accounts" in the shared-limit row
- **THEN** Settings opens on its Accounts page

#### Scenario: GSI-15 reads with the key
- **WHEN** the shared pool runs out under the built-in client, and a tab reads its chat
  with the user's API key
- **THEN** that tab's chat shows the shared-limit row once and its chat keeps arriving,
  the tab keeps its normal status, and its YouTube send toggle's tooltip is "Shared
  YouTube quota used up — resumes at HH:MM"

#### Scenario: GSI-16 key pool runs out
- **WHEN** the user's API key uses up its daily quota
- **THEN** the chats of the tabs whose reads wait show "YouTube quota used up ·
  resumes at HH:MM", and no shared-limit row appears

#### Scenario: AVF-64 quota rows in the chat log
- **WHEN** the shared-limit row appears in a tab while chat logging is on
- **THEN** that channel's chat log has the row's text
