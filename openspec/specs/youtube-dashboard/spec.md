# youtube-dashboard Specification

## Purpose

Shows the current tab's YouTube stream in the dashboard panel (its live state, numbers
and title), lets the user fix the title and category of their own YouTube stream, and
adds YouTube's paid and membership events to the Activity feed.

Terms:

- The **YouTube section** is the dashboard panel section titled "YouTube".
- The tab's **YouTube stream** is the stream its YouTube chat follows: a video, a
  channel's live stream, or the Stream tab's own stream. Its **channel** is the YouTube
  channel that streams it.
- The user's **own stream** is a YouTube stream whose channel is the YouTube channel of
  the signed-in Google account. It is **editable** while it is live or scheduled, and
  stays editable while ChatterSyn checks it again, waits for quota or reports its chat
  unavailable, as long as its last known state was live or scheduled.
- The tab's **YouTube state** is the state the tab's YouTube chat shows (see the
  youtube-live-detection and youtube-quota capabilities): looking for the stream, live,
  scheduled, offline, ended, channel not found, chat unavailable, waiting for quota, or
  sign-in needed.
- The **stream check** is the tab's existing YouTube check of a live stream's numbers,
  about every 2 minutes.
- The **shared pool** and the **key pool** are the YouTube quota pools of the
  youtube-quota capability: a public read uses the key pool when the user has their
  own API key and the shared pool otherwise; a save always uses the shared pool.
- The **YouTube feed events** and the feed text of each, with the entry's user:
  - Super Chat: "sent a Super Chat: <amount>"; the sender
  - Super Sticker: "sent a Super Sticker: <amount>"; the sender
  - new member: "became a member"; the member
  - membership upgrade: "upgraded membership to <level>" ("upgraded membership" when
    YouTube names no level); the member
  - member milestone: "member for N months" ("1 month" for one); the member
  - gifted memberships: "gifted N memberships" ("1 membership" for one); the gifter
  - <amount> is YouTube's own text for the amount, such as "$5.00" or "€2,00".
- The **status texts** of a save: "Title set to <title>." and "Category set to
  <name>.", as on Twitch; a save of both shows both on one line, title first.
- An event's **own time** is the time YouTube stamped on the message.

## Requirements

### Requirement: Channel and title
The YouTube section SHALL show its stream's channel name and title in every state,
once ChatterSyn knows them; the title SHALL be the last one known. Before a title is
known the section SHALL show no title.

#### Scenario: YDB-46 channel in every state
- **WHEN** the tab's YouTube stream on channel "Alice Live", titled "Cozy stream", ends
- **THEN** the YouTube section still shows "Alice Live" and "Cozy stream"

#### Scenario: YDB-47 nothing known yet
- **WHEN** ChatterSyn is still looking for the tab's YouTube stream for the first time
- **THEN** the YouTube section shows "Checking…" and no channel name or title

### Requirement: Live YouTube stream
While the tab's YouTube stream is live, the YouTube section SHALL show that it is live,
its viewers and its uptime in the tab header's formats, and its likes ("1,234 likes",
"1 like") when YouTube reports them. Uptime SHALL count up every second between stream
checks.

#### Scenario: YDB-10 live stream
- **WHEN** the tab's YouTube stream on channel "Alice Live" is live with 2,345 viewers,
  up for 0 h 12 min 34 s, titled "Cozy stream", with 87 likes
- **THEN** the YouTube section shows "Alice Live", that it is live, "2,345 viewers",
  "0:12:34", "Cozy stream" and "87 likes"

#### Scenario: YDB-11 uptime ticks
- **WHEN** 5 seconds pass between two stream checks while the stream is live
- **THEN** the uptime shown has advanced by 5 seconds

#### Scenario: YDB-12 likes not reported
- **WHEN** YouTube reports no like count for the live stream
- **THEN** the YouTube section shows no likes

### Requirement: YouTube section reads
Live state, viewers, uptime, title, likes and the video's category SHALL come from the
tab's existing reads of its YouTube stream; the YouTube section SHALL NOT read the
video itself, apart from the one read a save makes. Likes SHALL be read by the same stream check that reads viewers, at no
extra quota cost.

#### Scenario: YDB-13 no extra stream reads
- **WHEN** the panel shows a tab with a live YouTube stream for 10 minutes
- **THEN** the only reads of that video are the tab's stream checks

### Requirement: Subscriber count
The YouTube section SHALL show the stream channel's subscriber count as YouTube
reports it ("12,300 subscribers", "1 subscriber"), or "Subscribers hidden" when the
channel hides it. It SHALL show a channel's last read count at once when the panel
shows that channel again; before a channel's first successful read it SHALL show no
count, and a failed read SHALL keep the last count.

#### Scenario: YDB-14 count shown
- **WHEN** the panel is shown on a tab whose YouTube channel has 12,300 subscribers
- **THEN** the YouTube section shows "12,300 subscribers"

#### Scenario: YDB-15 hidden count
- **WHEN** the tab's YouTube channel hides its subscriber count
- **THEN** the YouTube section shows "Subscribers hidden"

#### Scenario: YDB-48 failed read
- **WHEN** the section shows "12,300 subscribers" and the next read fails
- **THEN** it keeps showing "12,300 subscribers"

#### Scenario: YDB-57 back to a tab
- **WHEN** the user returns to a YouTube tab whose channel last read 12,300 subscribers
- **THEN** "12,300 subscribers" shows at once, and a new read follows

### Requirement: Subscriber count reads
The count SHALL be read when the panel shows a tab whose YouTube stream's channel is
known (the panel is shown, the user switches to the tab, or the channel becomes known),
then every 10 minutes while the panel stays shown on that tab, folded section or not;
only for the shown tab, only while the panel is shown. A read SHALL count in its pool
and SHALL be skipped while that pool is used up.

#### Scenario: YDB-16 every 10 minutes
- **WHEN** the panel stays shown on one YouTube tab for 25 minutes
- **THEN** the subscriber count is read 3 times: when shown, after 10 and after 20
  minutes

#### Scenario: YDB-17 only the shown tab
- **WHEN** three tabs with different YouTube channels are open and the panel shows one
- **THEN** only the shown tab's channel has its subscriber count read

#### Scenario: YDB-18 nothing read while hidden
- **WHEN** the panel is hidden and 30 minutes pass or the user changes tabs
- **THEN** no subscriber count is read

#### Scenario: YDB-49 waits for the channel
- **WHEN** the panel shows a YouTube tab whose stream is still being looked for, and
  the stream's channel then becomes known
- **THEN** no subscriber count is read before that, and one is read right after

#### Scenario: YDB-50 pool used up
- **WHEN** the pool a subscriber read would use is used up and 10 minutes pass
- **THEN** no subscriber read is made and the last count stays shown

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

### Requirement: Connect YouTube
When the tab's YouTube state is sign-in needed, or ChatterSyn has neither a YouTube
sign-in nor a YouTube API key (the App Store build's built-in key counts as one), the
YouTube section SHALL show "Connect YouTube" as a link that starts the YouTube sign-in. Once
connected the section SHALL show the stream without a restart. In the App Store build
without a saved own Google client, the link SHALL open the box the app-store capability
describes.

#### Scenario: YDB-22 nothing to read with
- **WHEN** the panel shows a YouTube tab and ChatterSyn has no YouTube sign-in and no
  API key
- **THEN** the YouTube section shows the "Connect YouTube" link

#### Scenario: YDB-23 after connecting
- **WHEN** the user signs in to YouTube through that link
- **THEN** the YouTube section shows the tab's YouTube stream without a restart

#### Scenario: AVF-85 App Store build
- **WHEN** no own Google client is saved and the user clicks "Connect YouTube" in the
  YouTube section of the App Store build
- **THEN** the box explaining the App Store version's YouTube opens, and no browser opens

#### Scenario: AVF-123 App Store build reading with its key
- **WHEN** the panel shows a public channel's live stream in the App Store build, with no
  sign-in and no own key
- **THEN** the YouTube section shows that stream, and no "Connect YouTube" link

### Requirement: Editing the YouTube title and category
On the user's editable own stream, the title and the video's current category SHALL be
editable fields; the category SHALL be picked from a list of
YouTube's video categories. A field with unsaved edits SHALL be marked as edited. Save,
and Enter in the title field, SHALL save the edited fields to YouTube; a field without
edits SHALL NOT change. A save SHALL keep the video's description and tags.

#### Scenario: YDB-24 save title with Enter
- **WHEN** the user's own stream is live, they change the title to "Speedrun night"
  and press Enter in the title field
- **THEN** the video's title on YouTube becomes "Speedrun night", the field is no
  longer marked as edited, and the status line shows "Title set to Speedrun night."

#### Scenario: YDB-25 pick a category
- **WHEN** the user's own stream is in Entertainment and they pick "Gaming" in the
  category list and click Save
- **THEN** the video's category on YouTube becomes Gaming and the status line shows
  "Category set to Gaming."

#### Scenario: YDB-26 title-only save
- **WHEN** the user edits only the title on their own stream and saves
- **THEN** the video's category, description and tags on YouTube are unchanged

#### Scenario: YDB-27 scheduled stream
- **WHEN** the user's own stream is scheduled and not yet live
- **THEN** its title and category are editable

#### Scenario: YDB-51 current category shown
- **WHEN** the user's own live stream is in the Gaming category
- **THEN** the category field shows "Gaming" before the user touches it

#### Scenario: YDB-58 editable during a quota wait
- **WHEN** the user's own live stream's tab starts waiting for quota while the title
  field has unsaved edits
- **THEN** the title and category stay editable and the edits stay

#### Scenario: YDB-59 both saved
- **WHEN** the user saves the title "Speedrun night" and the category Gaming together
- **THEN** the status line shows "Title set to Speedrun night. Category set to Gaming."

### Requirement: Category field without the list
Until the category list has been read, and when the video's category is not in the
list, the category field SHALL be empty and SHALL NOT be changeable; the title SHALL
stay editable and Save SHALL save it, leaving the category unchanged.

#### Scenario: YDB-60 list not read yet
- **WHEN** the category list could not be read and the user edits the title of their
  own stream and saves
- **THEN** the category field is empty and cannot be changed, and the title is saved
  with the category unchanged

### Requirement: Streams the user cannot edit
On a YouTube stream that is not the user's own, and on the user's own stream when it is
not editable, the YouTube section SHALL show the title as plain text,
SHALL NOT show the category, and SHALL offer no Save or Revert.

#### Scenario: YDB-28 someone else's stream
- **WHEN** the tab's YouTube stream belongs to another channel, even one the user
  moderates
- **THEN** the title is plain text and there is no category field, Save or Revert

#### Scenario: YDB-29 own stream ended
- **WHEN** the user's own stream has ended
- **THEN** its last title is plain text and there is no category field, Save or Revert

### Requirement: YouTube category list
The category list SHALL hold the categories YouTube lets videos use, for the system
locale's country (else the United States), named in the system's language as YouTube
gives them (English when it lacks that language). It SHALL be read when the section
first shows an editable own stream, and after a failed read again the next time it
does; a successful read SHALL last the session. The read SHALL count in its pool and be
skipped while that pool is used up.

#### Scenario: YDB-30 the computer's country
- **WHEN** the system locale is German (Germany) and the user opens the category list
- **THEN** it holds YouTube's assignable categories for Germany, named in German

#### Scenario: YDB-31 no country in the locale
- **WHEN** the system locale names no country
- **THEN** the category list holds YouTube's assignable categories for the United
  States

#### Scenario: YDB-32 read once
- **WHEN** the section shows two own streams as editable in one session
- **THEN** the list is read from YouTube only once

#### Scenario: YDB-52 failed read tried again
- **WHEN** reading the list failed and the user later switches back to the tab of
  their own editable stream
- **THEN** the list is read again

### Requirement: Unsaved YouTube edits
Revert SHALL drop the unsaved edits and show the stream's current values. A stream
check SHALL NOT overwrite a field that has unsaved edits. Unsaved edits SHALL belong to
the tab and its video until ChatterSyn quits: hiding, detaching or attaching the panel,
switching tabs, "Checking…" and quota waits keep them; they SHALL be dropped when the
tab moves to another video or the stream ends.

#### Scenario: YDB-33 check keeps edits
- **WHEN** the title field has unsaved edits and a stream check reports a different
  title
- **THEN** the field keeps the user's edits

#### Scenario: YDB-34 edits survive a tab switch
- **WHEN** the user has typed an unsaved title on their YouTube tab, switches to
  another tab and back
- **THEN** the title field shows the unsaved title, still marked as edited

#### Scenario: YDB-35 revert
- **WHEN** the user has edited the title and clicks Revert
- **THEN** the field shows the stream's current title and is no longer marked as
  edited

#### Scenario: YDB-53 next video drops edits
- **WHEN** the user has an unsaved title on their own stream, that stream ends and the
  tab moves to their next scheduled stream
- **THEN** the title field shows the next stream's title, not marked as edited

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

### Requirement: YouTube events in the Activity feed
The Activity feed SHALL list the YouTube feed events of the tab's YouTube chat with
their feed texts, including those among the recent messages YouTube sends when
ChatterSyn joins the chat. A Super Chat's comment SHALL stay in the chat only.
Clicking a YouTube entry SHALL open that user's YouTube user card.

#### Scenario: YDB-39 Super Chat
- **WHEN** "Erin" sends a $5.00 Super Chat saying "great stream!"
- **THEN** the feed gains an entry for Erin with "sent a Super Chat: $5.00", and the
  Super Chat with its comment still appears in the chat

#### Scenario: YDB-40 milestone
- **WHEN** "Frank" posts a 6-month member milestone message
- **THEN** the feed gains an entry for Frank with "member for 6 months"

#### Scenario: YDB-41 click opens the YouTube card
- **WHEN** the user clicks Erin's Super Chat entry
- **THEN** Erin's YouTube user card opens, the same card as clicking her name in chat

#### Scenario: YDB-54 events from before joining
- **WHEN** ChatterSyn joins a YouTube chat and YouTube's recent messages include a
  Super Chat from two minutes earlier
- **THEN** the feed gains an entry for it with its own time

#### Scenario: YDB-55 upgrade
- **WHEN** "Hana" upgrades her membership to the level "Gold"
- **THEN** the feed gains an entry for Hana with "upgraded membership to Gold"

### Requirement: Gifted memberships in the feed
A purchase of gifted memberships SHALL appear as one entry, "<gifter> gifted N
memberships". The rows YouTube sends for each member who received one SHALL NOT get
entries of their own.

#### Scenario: YDB-42 gifted memberships
- **WHEN** "Gina" gifts 5 memberships and chat reports the gift plus 5 received
  memberships
- **THEN** the feed gains exactly one entry, Gina "gifted 5 memberships"

### Requirement: Saves while hidden or signed out
A save that finishes while the panel is hidden SHALL leave the fields as a save that
finishes while it shows: the saved values, not marked as edited. A save that fails because
YouTube needs the user to sign in again SHALL keep the user's edits, still marked as
edited.

#### Scenario: AVF-76 save finishes while hidden
- **WHEN** the user saves a new title, hides the panel before the save finishes, and shows
  it again after the save succeeded
- **THEN** the title field shows the saved title and isn't marked as edited

#### Scenario: AVF-77 save needs a sign-in
- **WHEN** a save fails because YouTube asks the user to sign in again
- **THEN** the title and category fields keep the user's edits, still marked as edited

### Requirement: Save results follow their tab and stream
A save's error line SHALL belong to the tab whose stream it was saving: other tabs SHALL
NOT show it, and it SHALL show again on its tab until dismissed. After a save, every tab
whose YouTube stream is the saved video SHALL show the saved title and category at once.

#### Scenario: AVF-78 the error stays with its tab
- **WHEN** a save failed on tab A and the user switches to tab B
- **THEN** tab B's YouTube section shows no error line, and switching back to tab A shows
  the error again until its ✕ is clicked

#### Scenario: AVF-79 a second tab on the same stream
- **WHEN** the user saves a new title on one tab, and a second tab follows the same stream
- **THEN** the second tab's YouTube section shows the new title at once, not about 2
  minutes later

### Requirement: Current values without a wait
When the Stream tab moves to a new broadcast, the YouTube section SHALL NOT show the
previous broadcast's category; it SHALL show the new broadcast's once known. When a channel
or video tab finds its live stream, its likes SHALL show with the stream's first numbers.

#### Scenario: AVF-80 a new broadcast
- **WHEN** the Stream tab moves from a finished broadcast in "Gaming" to a new broadcast
- **THEN** the YouTube section doesn't show "Gaming" unless the new broadcast has it

#### Scenario: AVF-81 likes at once
- **WHEN** a channel tab finds its live stream with 87 likes
- **THEN** the YouTube section shows "87 likes" together with its first viewer count

### Requirement: No needless work in the YouTube section
A stream check SHALL NOT rebuild the category list when its categories haven't changed,
so an open list stays open with the same choice. The uptime SHALL stop counting when the
panel closes and SHALL NOT start again until the panel shows a live stream. A closed tab
SHALL leave nothing of its own behind in the panel.

#### Scenario: AVF-82 open category list
- **WHEN** a stream check arrives while the user has the category list open
- **THEN** the list stays open, with the same entries and the same highlighted choice

#### Scenario: AVF-83 uptime after closing
- **WHEN** the panel showing a live stream is closed
- **THEN** its uptime stops counting, and no later repaint starts it again

#### Scenario: AVF-84 closed tab
- **WHEN** a YouTube tab that the panel showed is closed
- **THEN** the panel keeps no record of that tab
