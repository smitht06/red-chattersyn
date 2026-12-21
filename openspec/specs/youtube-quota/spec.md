# youtube-quota Specification

## Purpose

Defines whose YouTube quota pays for which calls, how ChatterSyn estimates its
quota use, and how tabs behave when the quota runs out, so one user cannot drain
the daily quota that every user of the built-in Google sign-in shares.

Terms: the **shared pool** is the daily quota of ChatterSyn's built-in Google
project, spent by calls made with the Google sign-in; the **key pool** is the daily
quota of the user's own API key, when one is set.

## Requirements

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

### Requirement: Chats the key cannot read
When YouTube refuses the user's API key for one live chat (for example a
members-only stream) without naming the key itself as invalid, and the user is
signed in, ChatterSyn SHALL read that chat with the sign-in. Other reads SHALL keep
using the key, and the key SHALL NOT be marked as not working. Without a sign-in,
that chat SHALL show "chat unavailable".

#### Scenario: YQB-42 members-only chat
- **WHEN** a signed-in user who set an API key opens a members-only stream they can
  watch
- **THEN** its chat is read with the sign-in, messages arrive as without a key, and
  Settings shows no "API key not working" note

#### Scenario: YQB-55 members-only chat without a sign-in
- **WHEN** a user who set an API key but is not signed in opens a members-only stream
- **THEN** that tab shows "chat unavailable" and other tabs keep reading with the key

### Requirement: A failing API key
When Google rejects the API key as invalid, expired, restricted, or for an API that
is not enabled, ChatterSyn SHALL make those reads with the sign-in when signed in,
until the user changes the key in Settings or restarts the app. Settings → Accounts
SHALL show under the key field "API key not working — using your Google sign-in", or
"API key not working — YouTube reading paused" when not signed in.

#### Scenario: YQB-26 invalid key with a sign-in
- **WHEN** Google rejects a signed-in user's API key as invalid during a channel check
- **THEN** the check is repeated with the sign-in, the tab keeps working, and
  Settings → Accounts shows "API key not working — using your Google sign-in"

#### Scenario: YQB-43 invalid key without a sign-in
- **WHEN** Google rejects the API key of a user who is not signed in
- **THEN** YouTube reading stops, the tab shows that authorization is required, and
  Settings → Accounts shows "API key not working — YouTube reading paused"

#### Scenario: YQB-44 key changed in Settings
- **WHEN** the user enters a different API key in Settings after it was rejected
- **THEN** public reads use the new key and the "API key not working" note is gone

#### Scenario: YQB-45 rate limit is not an invalid key
- **WHEN** a read with the API key hits YouTube's short-term rate limit
- **THEN** the read is retried as usual and the key stays in use

### Requirement: Quota pools run out separately
Running out of quota SHALL apply to one pool across the whole app. When YouTube
reports the quota used up for any call of a pool (a check, chat reading, a send, a
ban), every tab's calls on that pool SHALL wait for the reset at once, and a tab
opened meanwhile SHALL wait without a call. Calls on the other pool SHALL continue.
A key pool that ran out SHALL NOT move its reads to the shared pool. The used-up
state is not kept across an app restart.

#### Scenario: YQB-27 key out of quota
- **WHEN** the user's API key has used up its daily quota
- **THEN** no read moves to the sign-in, the tabs whose reads use the key show
  "YouTube quota used up · resumes at HH:MM", and sending to YouTube keeps working

#### Scenario: YQB-46 shared pool out of quota
- **WHEN** YouTube reports the shared pool used up while one tab sends a message
- **THEN** every tab's sign-in calls wait for the reset, and reads made with the
  user's API key keep working

#### Scenario: YQB-56 tab opened while a pool is used up
- **WHEN** the user opens a new tab whose calls use a pool that is used up
- **THEN** the tab shows that pool's used-up status with the resume time (see "A tab
  waits when the quota runs out") without making a call

#### Scenario: YQB-47 other tabs follow at once
- **WHEN** one tab learns that a pool is used up
- **THEN** every other tab that uses that pool shows that pool's used-up status with
  the resume time without making a call of its own

### Requirement: A tab waits when the quota runs out
A tab whose reads wait SHALL keep its YouTube watch and SHALL show its pool's used-up
status in its YouTube status, with the resume time in local time: "Shared YouTube
quota used up · resumes at HH:MM" for a shared-pool run-out under the built-in client,
and "YouTube quota used up · resumes at HH:MM" for the key pool, or for a shared-pool
run-out under the user's own Google client. While the shared pool is out, its YouTube
send toggle SHALL be off and disabled, with "Shared YouTube quota used up — resumes at
HH:MM" (built-in client) or "YouTube quota used up — resumes at HH:MM" (own client) as
tooltip, and a YouTube-only send SHALL be refused with that same text; a tab whose
reads continue keeps its normal status. Other texts about a used-up pool (the error of
the call that finds it used up, and refused bans, timeouts, unbans or message deletes)
keep their own texts. This SHALL hold for all tab kinds, during a check or while
reading chat.

#### Scenario: YQB-28 quota runs out during a check
- **WHEN** YouTube reports the shared pool used up while a tab checks for a stream,
  and the Google sign-in uses the built-in client
- **THEN** the tab shows "Shared YouTube quota used up · resumes at HH:MM" and its
  YouTube send toggle is off and disabled

#### Scenario: YQB-30 quota runs out while reading chat
- **WHEN** YouTube reports the quota used up while a video tab is reading a live
  chat
- **THEN** the video tab does not stop watching and resumes after the next midnight
  Pacific Time

#### Scenario: YQB-57 reads continue, sends wait
- **WHEN** the shared pool is used up and a tab reads its chat with the user's API
  key
- **THEN** the tab keeps its normal YouTube status, chat keeps arriving, and its
  YouTube send toggle is off and disabled

#### Scenario: YQB-48 dual send while waiting
- **WHEN** the user sends a message in a tab with Twitch and YouTube while the shared
  pool is used up
- **THEN** the message goes to Twitch only

#### Scenario: YQB-49 YouTube-only send while waiting
- **WHEN** the user tries to send to YouTube only while the shared pool is used up,
  and the Google sign-in uses the built-in client
- **THEN** the send is refused with "Shared YouTube quota used up — resumes at HH:MM"

#### Scenario: GSI-10 own Google client
- **WHEN** the shared pool runs out while the Google sign-in uses the user's own
  Google client
- **THEN** the waiting tabs show "YouTube quota used up · resumes at HH:MM", their
  chats show that text as the quota row, the YouTube send toggle's tooltip and a
  refused YouTube-only send say "YouTube quota used up — resumes at HH:MM", and no
  shared-limit row appears

### Requirement: A tab resumes on its own after the reset
Waiting calls SHALL resume on their own at one random moment, per pool and reset,
between 1 and 10 minutes after the next midnight Pacific Time, so every tab shows the
same resume time. Each waiting watch SHALL start again as if its tab had just been
opened, without a restart or reopening the tab, and the YouTube send toggle SHALL be
enabled again in the on/off state it had before it was blocked.

#### Scenario: YQB-29 resuming after the reset
- **WHEN** the resume time shown by a tab has passed
- **THEN** the tab checks again without a restart or reopening, and reads the chat
  if the stream is live

#### Scenario: YQB-31 resume time is after midnight Pacific
- **WHEN** the quota runs out at 23:00 Pacific Time
- **THEN** the tab resumes between 00:01 and 00:10 Pacific Time, shown in the
  user's local time

#### Scenario: YQB-58 send toggle after the reset
- **WHEN** a tab's YouTube send toggle was on before the shared pool ran out, and the
  resume time passes
- **THEN** the toggle is enabled and on again

#### Scenario: YQB-50 same resume time in every tab
- **WHEN** three tabs wait for the same pool
- **THEN** all three show the same resume time

### Requirement: Quota estimate follows Google's rules
ChatterSyn SHALL keep a separate estimate of today's quota use for each pool. Each
estimate SHALL start a new day at midnight Pacific Time and SHALL count each ban,
timeout and unban at 200 units.

#### Scenario: YQB-32 local midnight is not the reset
- **WHEN** local midnight passes but it is not yet midnight Pacific Time
- **THEN** the estimate of today's use is not reset

#### Scenario: YQB-33 midnight Pacific is the reset
- **WHEN** midnight Pacific Time passes
- **THEN** the estimate of today's use starts again from zero

#### Scenario: YQB-34 cost of a ban, timeout or unban
- **WHEN** the user bans, times out or unbans someone in a YouTube chat
- **THEN** the shared pool's estimate grows by 200 units

#### Scenario: YQB-51 reads with the key
- **WHEN** a public read is made with the user's API key
- **THEN** it counts in the key pool's estimate, not the shared pool's

### Requirement: Which Google client a run-out belongs to
A run-out of the shared pool SHALL belong to the Google client of the sign-in in use
when it happened, the client that sign-in was granted to: ChatterSyn's built-in Google
client for a sign-in made with it, otherwise the user's own Google client. Saving an own
Google client doesn't change the sign-in in use until its sign-in completes. Until the
wait ends, its texts and quota rows SHALL follow that client, even if an own Google
client is saved or removed meanwhile.

#### Scenario: GSI-32 texts follow the run-out's client
- **WHEN** the shared pool ran out while the sign-in used the built-in client, and the
  user then saves an own Google client but cancels its sign-in in the browser
- **THEN** the waiting tabs keep showing "Shared YouTube quota used up · resumes at
  HH:MM"

#### Scenario: GSI-35 own client saved, built-in sign-in in use
- **WHEN** the user saved an own Google client but cancelled its sign-in in the browser,
  so the sign-in in use is still the built-in client's, and the shared pool then runs
  out
- **THEN** the waiting tabs show "Shared YouTube quota used up · resumes at HH:MM" and
  the shared-limit row

#### Scenario: GSI-36 finishing that sign-in ends the wait
- **WHEN** the shared pool ran out that way, and the user then completes the own Google
  client's sign-in
- **THEN** the waiting tabs check again at once without a restart, and the YouTube send
  toggles are enabled again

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

### Requirement: When a quota row appears
A tab SHALL get one quota row per run-out of a pool, however often it learns of that
run-out. A tab opened while the pool is still used up SHALL get the row as well.

#### Scenario: GSI-13 once per run-out
- **WHEN** a tab already shows the shared-limit row and another tab then reports the
  shared pool used up
- **THEN** no second row appears in the first tab

#### Scenario: GSI-14 tab opened during the wait
- **WHEN** the user opens a new YouTube tab while a shared-pool run-out under the
  built-in client is still waiting
- **THEN** the new tab's chat shows the shared-limit row once, without a call to
  YouTube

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
