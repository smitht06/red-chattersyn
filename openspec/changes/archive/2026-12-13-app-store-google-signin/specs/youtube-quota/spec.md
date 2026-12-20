## ADDED Requirements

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
wait. An API key saved during the wait SHALL let public reads go on with the key at
once, while sends keep waiting.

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
HH:MM is the resume time in local time, the same as in the tabs' status.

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

## MODIFIED Requirements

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
