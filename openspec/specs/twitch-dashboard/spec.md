# twitch-dashboard Specification

## Purpose

Gives streamers and their moderators a dashboard inside ChatterSyn, beside the chat:
the Twitch channel's live state, its title and category, quick actions, and an activity
feed of Twitch and YouTube events, in a panel that can be hidden or detached into its
own window. The panel's YouTube section and YouTube feed events are specified in the
youtube-dashboard capability.

Terms:

- The **panel** is the dashboard panel ("Dashboard"). It is **docked** when it sits on the
  right side of the main window and **detached** when it is its own window.
- The **shown channel** is the Twitch channel of the current tab (a tab has at most
  one).
- The user is the **broadcaster** when the signed-in Twitch account is the shown
  channel, and a **moderator** when Twitch chat last reported the account as a
  moderator in that channel (Twitch sends this on joining and after each message the
  user sends).
- The **panel header** is the panel's top row (see "Panel header").
- The **sections**, top to bottom: **Stream info**, **Quick actions**, **YouTube**
  (see youtube-dashboard), **Activity feed**; a tab shows only the ones it has (see
  "The panel follows the current tab").
- A **status line** is the one-line result message inside a section (see "Action
  results").
- The **header button** is the dashboard button in a tab header.
- The Twitch **feed events** and the **feed text** of each, with the entry's user
  (YouTube's are in the youtube-dashboard spec):
  - new sub: "subscribed (Tier N)", or "subscribed with Prime"; the subscriber
  - resub: "resubscribed, M months"; the subscriber
  - single gift: "gifted a sub to <recipient>"; the gifter ("Anonymous" when
    anonymous)
  - gift bomb: "gifted N subs"; the gifter ("Anonymous" when anonymous)
  - any other subscription notice chat shows (gift upgrades, pay-it-forward, reward
    gifts): Twitch's own notice text; the user Twitch names
  - raid: "raided with N viewers"; the raider
  - cheer: "cheered N bits"; the cheerer
- The **status texts** of successful actions, the same as the slash commands give:
  "Title set to <title>.", "Category set to <name>.", "Commercial started (N s).",
  "Stream marker added.", "Raiding <channel>.", "Raid cancelled.", "Shield mode
  on." / "Shield mode off.", "Slow mode on (N s)." / "Slow mode off.",
  "Followers-only mode on (N min)." ("any follower" for 0) / "Followers-only mode
  off.", and "<Subscribers-only|Emote-only> mode on." / "… off."
- The Twitch **permission each control needs**: title, category and Add marker need
  channel:manage:broadcast; Run ad needs channel:edit:commercial; Raid needs
  channel:manage:raids; Shield mode needs moderator:manage:shield_mode; the chat modes
  need moderator:manage:chat_settings.

## Requirements

### Requirement: Showing and hiding the panel
The View menu item "Dashboard" (checkable), the hotkey (default Ctrl+D, named
"Dashboard" and rebindable in Settings like the other hotkeys) and the header button
SHALL each show the panel when it is hidden and hide it when it is shown. Hiding SHALL
remove the panel entirely, so the chat takes the full width. The menu item's check
mark and the header button's highlight SHALL show whether the panel is shown, docked or
detached.

#### Scenario: TDB-2 hotkey shows the panel docked
- **WHEN** the panel is hidden and the user presses Ctrl+D
- **THEN** the panel appears docked on the right of the main window, the menu item is
  checked and the header button is highlighted

#### Scenario: TDB-3 hiding gives the width back
- **WHEN** the panel is shown and the user clicks the header button
- **THEN** the panel disappears, the chat fills the full window width, the menu item
  is unchecked and the header button is not highlighted

#### Scenario: TDB-4 rebinding the hotkey
- **WHEN** the user binds Dashboard to Ctrl+Shift+D in Settings and presses it
- **THEN** the panel is shown or hidden, and Ctrl+D no longer does that

#### Scenario: YDB-56 binding kept after the rename
- **WHEN** the user had bound the hotkey to Ctrl+Shift+D under its old name "Twitch
  Dashboard" and updates ChatterSyn
- **THEN** Settings lists it as "Dashboard" with Ctrl+Shift+D, and Ctrl+Shift+D still
  shows or hides the panel

### Requirement: Hotkey in the detached window
The dashboard hotkey SHALL also work while the detached window has focus; the other
hotkeys SHALL NOT.

#### Scenario: TDB-67 hotkey in the detached window
- **WHEN** the detached window has focus and the user presses Ctrl+D
- **THEN** the detached window is hidden

#### Scenario: TDB-68 other hotkeys stay in the main window
- **WHEN** the detached window has focus and the user presses Ctrl+T
- **THEN** no new tab opens

### Requirement: Dashboard button in the tab header
Every tab header SHALL have a dashboard button at its right end, enabled on every tab,
whether the tab has a Twitch channel, a YouTube chat or both. Its tooltip SHALL be
"Dashboard" followed by the hotkey in brackets when one is bound, and its accessible
name SHALL be "Dashboard".

#### Scenario: TDB-5 YouTube-only tab
- **WHEN** the current tab has only a YouTube chat
- **THEN** its header button is enabled and shows or hides the panel like on any
  other tab

#### Scenario: TDB-6 screen reader name
- **WHEN** a screen reader reads the header button
- **THEN** it reads "Dashboard"

#### Scenario: YDB-1 tooltip
- **WHEN** the hotkey is Ctrl+D and the user hovers over the header button
- **THEN** the tooltip reads "Dashboard (Ctrl+D)"

### Requirement: Panel header
The panel header SHALL show "Dashboard — <name>", where the name is the tab's Twitch
channel, or on a tab without one the YouTube channel's name ("Dashboard" while no name
is known), a Detach button (Attach while detached) and a ✕ that hides the panel like
the toggle. The panel header SHALL stay visible in every state of the panel. The user
SHALL be able to change the docked width by dragging the panel's edge, down to a
minimum of 260 px.

#### Scenario: TDB-55 header contents
- **WHEN** the panel is docked and shows channel "alice"
- **THEN** its header shows "Dashboard — alice", Detach and ✕

#### Scenario: TDB-56 ✕ hides
- **WHEN** the user clicks the panel header's ✕
- **THEN** the panel is hidden exactly as with the hotkey, and the menu item is
  unchecked

#### Scenario: YDB-2 dual tab header
- **WHEN** the current tab has Twitch channel "alice" and a YouTube chat of the
  YouTube channel "Alice Live"
- **THEN** the panel header shows "Dashboard — alice"

#### Scenario: YDB-3 YouTube-only header
- **WHEN** the current tab has only a YouTube chat of the YouTube channel "Alice Live"
- **THEN** the panel header shows "Dashboard — Alice Live"

### Requirement: Detaching and attaching
Detach SHALL move the panel into its own window titled like the panel header. That
window SHALL be a top-level window not owned by the main window, not a tool window and
not kept on top, so the operating system lists it as a window of its own. Attach, and
closing that window with the window's close button, SHALL dock the panel back on the
right and keep it shown. Hiding the panel while it is detached SHALL hide its window;
showing it again SHALL bring the window back detached.

#### Scenario: TDB-7 detach
- **WHEN** the user clicks Detach in the docked panel
- **THEN** the panel leaves the main window and appears in a top-level window that has
  no owner window and no tool or stay-on-top flag, and the chat fills the full
  main-window width

#### Scenario: TDB-8 attach button
- **WHEN** the user clicks Attach in the detached window
- **THEN** the window closes and the panel is docked on the right and shown

#### Scenario: TDB-9 closing the window docks it
- **WHEN** the user closes the detached window with the window's close button
- **THEN** the panel is docked on the right and shown

#### Scenario: TDB-10 hotkey while detached
- **WHEN** the panel is detached and the user presses the hotkey twice
- **THEN** the first press hides the detached window and the second shows it again,
  still detached

#### Scenario: TDB-11 window title follows the tab
- **WHEN** the panel is detached and the user switches from a tab for channel "alice"
  to a tab for channel "bob"
- **THEN** the window title changes from "Dashboard — alice" to "Dashboard — bob"

### Requirement: Remembered layout
ChatterSyn SHALL remember across restarts whether the panel is shown, its docked
width, whether it is detached, the detached window's size and, where the operating
system lets applications place windows, its position, and which sections are folded.
The first time the panel is shown it SHALL be about 320 px wide.

#### Scenario: TDB-12 restart docked
- **WHEN** the user quits with the panel shown, docked and 400 px wide, and starts
  ChatterSyn again
- **THEN** the panel is shown docked and 400 px wide

#### Scenario: TDB-13 restart detached
- **WHEN** the user quits with the panel detached in a 500 × 700 window, and starts
  ChatterSyn again
- **THEN** the panel opens detached in a 500 × 700 window

#### Scenario: TDB-14 restart hidden
- **WHEN** the user quits with the panel hidden and starts ChatterSyn again
- **THEN** the panel stays hidden until the user shows it

#### Scenario: TDB-15 first show
- **WHEN** the panel is shown for the first time on this computer
- **THEN** it is docked and about 320 px wide

### Requirement: The panel follows the current tab
The panel SHALL show the current tab's information, controls and feed, and SHALL
switch to the new tab's when the user changes tabs. Stream info and Quick actions SHALL
appear only when the tab has a Twitch channel, the YouTube section only when it has a
YouTube chat, and the Activity feed on every tab. Tabs with the same Twitch channel
SHALL show the same Twitch information.

#### Scenario: TDB-16 switching tabs
- **WHEN** the panel is shown for channel "alice" and the user switches to a tab for
  channel "bob"
- **THEN** the panel shows bob's stream info, controls and feed

#### Scenario: TDB-17 tab without Twitch
- **WHEN** the user switches to a tab that has only a YouTube chat
- **THEN** the panel shows the YouTube section and the Activity feed, and no Stream
  info or Quick actions

#### Scenario: YDB-4 tab without YouTube
- **WHEN** the user switches to a tab that has only a Twitch channel
- **THEN** the panel shows Stream info, Quick actions and the Activity feed, and no
  YouTube section

#### Scenario: YDB-5 dual tab
- **WHEN** the user switches to a tab with a Twitch channel and a YouTube chat
- **THEN** the panel shows Stream info, Quick actions, the YouTube section and the
  Activity feed

### Requirement: Without a Twitch account
When no Twitch account is connected and the current tab has a Twitch channel, the
panel SHALL show, in place of Stream info and Quick actions, the message "Connect your
Twitch account to use the Twitch sections." with the link "Connect Twitch"; the
YouTube section and the Activity feed SHALL show as usual. Once an account is
connected the panel SHALL show Stream info and Quick actions without a restart.

#### Scenario: TDB-18 no account
- **WHEN** the panel is shown, no Twitch account is connected and the current tab has
  only a YouTube chat
- **THEN** it shows the YouTube section and the Activity feed, and no "Connect Twitch"
  message

#### Scenario: TDB-19 after connecting
- **WHEN** the user connects a Twitch account while the panel shows the "Connect
  Twitch" message
- **THEN** the panel shows Stream info and Quick actions in its place without a
  restart

#### Scenario: YDB-6 no account on a dual tab
- **WHEN** no Twitch account is connected and the current tab has Twitch channel
  "alice" and a YouTube chat
- **THEN** the panel shows the "Connect Twitch" message where Stream info and Quick
  actions would be, followed by the YouTube section and the Activity feed

### Requirement: Sections
The panel SHALL show its sections in the order Stream info, Quick actions, YouTube,
Activity feed, leaving out those the current tab does not have. Clicking a section's
header SHALL fold or unfold it. The Activity feed SHALL take all height the other
sections leave.

#### Scenario: TDB-20 folding a section
- **WHEN** the user clicks the Quick actions header
- **THEN** its controls are hidden, its header stays, and the Activity feed grows into
  the freed height

#### Scenario: YDB-7 folding the YouTube section
- **WHEN** the user clicks the YouTube section's header
- **THEN** its contents are hidden, its header stays, and the Activity feed grows into
  the freed height

### Requirement: Stream info
Stream info SHALL show whether the shown channel is live, and while it is live its
viewer count and its uptime; it SHALL also show the follower count, the title and the
category whether the channel is live or offline. Viewers and uptime SHALL use the tab
header's formats ("1,234 viewers", "1 viewer"; uptime H:MM:SS with uncapped hours).
Uptime SHALL count up every second between checks.

#### Scenario: TDB-21 live channel
- **WHEN** the shown channel is live with 1,234 viewers, up for 1 h 2 min 3 s
- **THEN** Stream info shows it as live, "1,234 viewers" and the uptime "1:02:03"

#### Scenario: TDB-22 offline channel
- **WHEN** the shown channel is offline
- **THEN** Stream info shows it as offline with its follower count, title and category,
  and shows no viewers or uptime

#### Scenario: TDB-69 long stream
- **WHEN** the shown channel has been live for 26 h 0 min 5 s
- **THEN** the uptime shows "26:00:05"

#### Scenario: TDB-23 uptime ticks
- **WHEN** 5 seconds pass between two stream checks while the channel is live
- **THEN** the uptime shown has advanced by 5 seconds

### Requirement: Stream info refresh
Live state and viewers SHALL come from the existing stream check that runs about every
60 seconds. The title, category and follower count SHALL be read from Twitch's channel
information when the panel is shown, when the user changes tabs and on each stream
check, only for the shown channel and only while the panel is shown.

#### Scenario: TDB-24 followers only for the shown channel
- **WHEN** three tabs with different Twitch channels are open and the stream check runs
- **THEN** the follower count and channel information are requested only for the
  shown channel

#### Scenario: TDB-70 nothing read while hidden
- **WHEN** the panel is hidden and stream checks run or the user changes tabs
- **THEN** no channel information, follower count or Shield Mode state is requested

#### Scenario: TDB-57 at once on tab switch
- **WHEN** the user switches to the tab of an offline channel
- **THEN** its title, category and follower count appear without waiting for the next
  stream check

### Requirement: Editing title and category
The title and category SHALL be editable fields. Typing in the category field SHALL
suggest matching Twitch categories. A field with unsaved edits SHALL be marked as
edited. Save, and Enter in the title field, SHALL save the edited fields to Twitch; a
field without edits SHALL NOT be sent.

#### Scenario: TDB-25 save with Enter
- **WHEN** the broadcaster changes the title to "Speedrun night" and presses Enter in
  the title field
- **THEN** the channel's title on Twitch becomes "Speedrun night" and the field is no
  longer marked as edited

#### Scenario: TDB-26 category suggestions
- **WHEN** the broadcaster types "minec" in the category field
- **THEN** a list of matching Twitch categories such as "Minecraft" appears, and
  picking one fills the field

#### Scenario: TDB-58 title-only save
- **WHEN** the broadcaster edits only the title and presses Enter
- **THEN** only the title is sent to Twitch and the category is unchanged

### Requirement: Category typed without picking
A typed category that was not picked from the suggestions SHALL be chosen like
/setgame: the category whose name matches exactly (any case), else Twitch's first
search result. The status line SHALL name the category set.

#### Scenario: TDB-27 category typed, not picked
- **WHEN** the broadcaster types "minecraft" in the category field without picking a
  suggestion and clicks Save
- **THEN** the channel's category becomes "Minecraft" and the status line says
  "Category set to Minecraft"

### Requirement: Unsaved edits
Revert SHALL drop the unsaved edits and show the channel's current values. A stream
check SHALL NOT overwrite a field that has unsaved edits. Unsaved edits SHALL be kept
per channel until ChatterSyn quits: hiding, detaching or attaching the panel keeps
them, and switching back to a channel's tab restores them.

#### Scenario: TDB-28 check keeps edits
- **WHEN** the title field has unsaved edits and a stream check reports a different
  title
- **THEN** the field keeps the user's edits

#### Scenario: TDB-71 edits survive a tab switch
- **WHEN** the broadcaster has typed an unsaved title on their tab, switches to
  another tab and back
- **THEN** the title field shows the unsaved title, still marked as edited

#### Scenario: TDB-29 revert
- **WHEN** the broadcaster has edited the title and clicks Revert
- **THEN** the field shows the channel's current title and is no longer marked as
  edited

### Requirement: Run an ad
Quick actions SHALL have a length drop-down with 30, 60, 90, 120, 150 and 180 seconds
and a Run ad button. The drop-down SHALL start at 60 seconds the first time and
remember the last length picked across restarts. Run ad SHALL first ask "Run a <n> s
ad now?" inside the panel with Run and Cancel; only Run SHALL start the ad.

#### Scenario: TDB-30 confirm runs the ad
- **WHEN** the broadcaster picks 90 s, clicks Run ad, then Run
- **THEN** a 90-second ad starts on the channel

#### Scenario: TDB-31 cancel runs nothing
- **WHEN** the broadcaster clicks Run ad, then Cancel
- **THEN** no ad starts and the confirmation disappears

#### Scenario: TDB-32 length remembered
- **WHEN** the broadcaster last picked 120 s and starts ChatterSyn again
- **THEN** the drop-down shows 120 s

### Requirement: Stream marker
An Add marker button SHALL add a stream marker at the current moment with one click,
with no description and no confirmation.

#### Scenario: TDB-33 marker
- **WHEN** the broadcaster clicks Add marker while live
- **THEN** a marker is added to the stream and the status line says so

### Requirement: Live-only actions
While the shown channel is offline, Run ad and Add marker SHALL be greyed out with the
tooltip "Only while live". Raid SHALL stay usable while offline.

#### Scenario: TDB-59 offline
- **WHEN** the broadcaster's channel is offline
- **THEN** Run ad and Add marker are greyed out with the tooltip "Only while live",
  and Raid is usable

### Requirement: Raid
Quick actions SHALL have a target channel field that suggests the Twitch channels of
the open tabs, and a Raid button. Raid SHALL first ask "Raid <channel>?" inside the
panel with Raid and Cancel; only Raid SHALL start the raid. While a raid started from
the panel counts down (90 seconds), the Raid button SHALL become Cancel raid, which
cancels it. A raid started anywhere else SHALL NOT show as pending.

#### Scenario: TDB-34 raid
- **WHEN** the broadcaster types "bob", clicks Raid, then Raid in the confirmation
- **THEN** a raid to bob starts and the button becomes Cancel raid

#### Scenario: TDB-35 cancel raid
- **WHEN** the broadcaster clicks Cancel raid during the countdown
- **THEN** the raid is cancelled and the button becomes Raid again

#### Scenario: TDB-36 countdown ends
- **WHEN** 90 seconds pass after a raid started from the panel
- **THEN** the button becomes Raid again

#### Scenario: TDB-37 target suggestions
- **WHEN** tabs for "alice" and "bob" are open and the user types "b" in the target
  field
- **THEN** "bob" is suggested

### Requirement: Shield mode
A Shield mode toggle SHALL show whether Shield Mode is on in the shown channel, read
from Twitch when the panel is shown, when the user changes tabs and after each click.
Clicking it SHALL turn Shield Mode on or off. When the user may not use Shield mode
(see "Who can use which control" and "Missing Twitch permission"), the toggle SHALL
show no state and Shield Mode SHALL NOT be read.

#### Scenario: TDB-38 toggle
- **WHEN** a moderator clicks the Shield mode toggle while Shield Mode is off
- **THEN** Shield Mode turns on in the channel and the toggle shows it on

#### Scenario: TDB-72 viewer
- **WHEN** a user who is neither broadcaster nor moderator opens the panel
- **THEN** the Shield mode toggle is greyed out showing neither on nor off, and
  Shield Mode is not requested from Twitch

#### Scenario: TDB-39 turned on elsewhere
- **WHEN** another moderator turned Shield Mode on on twitch.tv and the user switches
  to that channel's tab
- **THEN** the toggle shows Shield Mode on

### Requirement: Chat modes
Quick actions SHALL have four toggles, Slow mode, Followers-only, Subscribers-only and
Emote-only, each showing the shown channel's current state as chat reports it and
updating when anyone changes it. Clicking a toggle that is off SHALL turn the mode
on; clicking a toggle that is on SHALL turn it off.

#### Scenario: TDB-41 changed by someone else
- **WHEN** another moderator turns Emote-only on with /emoteonly
- **THEN** the Emote-only toggle shows it on without the user doing anything

#### Scenario: TDB-42 turning off
- **WHEN** Followers-only is on and a moderator clicks its toggle
- **THEN** Followers-only turns off in the channel

### Requirement: Chat-mode durations
Slow mode SHALL have a seconds field (3 to 120, default 30) and Followers-only a
minutes field (0 to 129,600, default 10; 0 means any follower). Turning the mode on
SHALL use the field's value. While the mode is on, its field SHALL show the channel's
current value, and a change SHALL be sent to the channel when the user presses Enter
or leaves the field.

#### Scenario: TDB-60 change while on
- **WHEN** slow mode is on at 30 seconds and a moderator changes the field to 60 and
  presses Enter
- **THEN** the channel's slow mode becomes 60 seconds, and no value between 30 and 60
  is sent

#### Scenario: TDB-61 field shows the channel's value
- **WHEN** another moderator sets /slow 15 while slow mode is on
- **THEN** the slow-mode field shows 15

#### Scenario: TDB-40 slow mode with a value
- **WHEN** a moderator sets the slow-mode field to 10 and turns Slow mode on
- **THEN** the channel's slow mode becomes 10 seconds and the toggle shows it on

### Requirement: Remembered chat-mode values
While a mode is off, its field SHALL show the user's remembered value: the last value
the user set, one per field for all channels, kept across restarts.

#### Scenario: TDB-62 values remembered
- **WHEN** the user last set followers-only to 30 minutes and starts ChatterSyn again
- **THEN** the followers-only field shows 30

### Requirement: Who can use which control
Stream info SHALL be visible to every signed-in user. Editing title and category, Run
ad, Add marker and Raid SHALL be usable only by the broadcaster. Shield mode and the
chat modes SHALL be usable by the broadcaster and moderators. A control the user may
not use SHALL be greyed out with a tooltip saying who can use it ("Only the
broadcaster can …" or "Only the broadcaster and moderators can …").

#### Scenario: TDB-43 moderator
- **WHEN** a moderator of channel "alice" opens the panel on alice's tab
- **THEN** Shield mode and the chat modes are usable, and the title, category, Run ad,
  Add marker and Raid controls are greyed out with "Only the broadcaster can …"
  tooltips

#### Scenario: TDB-44 viewer
- **WHEN** a user who is neither broadcaster nor moderator opens the panel on a tab
- **THEN** Stream info and the Activity feed show, and every Quick actions control and
  the title and category fields are greyed out with tooltips saying who can use them

### Requirement: Missing Twitch permission
When the user may use a control by role but the saved login lacks the permission that
control needs, the control SHALL be greyed out and its section SHALL show a "Grant
permission" link. The link SHALL start the same sign-in as a grant row's "Grant
permission" (accounts capability, "Granting a missing permission"). When that sign-in
succeeds, the controls SHALL become usable without anything being run and without a
chat row.

#### Scenario: TDB-45 broadcaster signed in at the moderate level
- **WHEN** the broadcaster signed in at the Chat + moderate level opens the panel on
  their own tab
- **THEN** title, category, Run ad, Add marker and Raid are greyed out, and a "Grant
  permission" link shows in Stream info and in Quick actions

#### Scenario: TDB-46 after granting
- **WHEN** the broadcaster clicks "Grant permission" and approves on Twitch's page
- **THEN** those controls become usable, no ad, marker or raid is started, and no
  row is added to the chat

### Requirement: Which reason a greyed control gives
When more than one reason keeps a control from being used, the panel SHALL give only
the first that applies, in this order: the user's role ("Only the broadcaster can …"
or "Only the broadcaster and moderators can …", with no "Grant permission" link), a
missing permission (the "Grant permission" link), then the channel being offline
("Only while live").

#### Scenario: TDB-73 viewer on an offline channel
- **WHEN** a user who is not the broadcaster opens the panel on an offline channel
- **THEN** Run ad's tooltip says "Only the broadcaster can …" and no "Grant permission"
  link shows for it

#### Scenario: TDB-74 offline broadcaster missing a permission
- **WHEN** the broadcaster signed in at the Chat + moderate level opens the panel while
  offline
- **THEN** Run ad is greyed out and Quick actions shows "Grant permission"

### Requirement: Action results
The result of every panel action SHALL show in the status line of the section where
the action was taken, using the status texts on success, and SHALL NOT add a row to
the chat. A success message SHALL
disappear after about five seconds. An error message SHALL stay until the user
dismisses it with its ✕, and SHALL give Twitch's reason when Twitch gives one.

#### Scenario: TDB-47 success
- **WHEN** the broadcaster confirms a 60-second ad and Twitch accepts it
- **THEN** the Quick actions status line shows that the ad started, and about five
  seconds later the message is gone

#### Scenario: TDB-48 error stays
- **WHEN** a raid is refused because the target channel does not exist
- **THEN** the Quick actions status line shows the error, and it stays until the user
  clicks its ✕

#### Scenario: TDB-49 chat stays clean
- **WHEN** any panel action succeeds or fails
- **THEN** no row is added to the tab's chat

### Requirement: Activity feed
The Activity feed SHALL list the current tab's feed events, from its Twitch channel and
its YouTube chat, ordered by each event's own time (the time Twitch or YouTube stamped
on it), newest at the top. Each entry SHALL
show the platform's logo (Twitch or YouTube), the event's time (in the chat's timestamp
format), the entry's user and the feed text. These events SHALL still appear in the
chat as before. Clicking an entry SHALL open its user's card; an anonymous entry SHALL
do nothing.

#### Scenario: TDB-50 sub arrives
- **WHEN** a user resubscribes for 12 months in the shown channel
- **THEN** a feed entry with the time, their name and "resubscribed, 12 months"
  appears at the top of the feed, and the resub row still appears in the chat

#### Scenario: TDB-63 single gift
- **WHEN** "dave" gifts one sub to "erin" outside a gift bomb
- **THEN** an entry for dave with "gifted a sub to erin" appears, and clicking it
  opens dave's card

#### Scenario: TDB-64 anonymous gift
- **WHEN** an anonymous user gifts a sub
- **THEN** an entry for "Anonymous" appears, and clicking it does nothing

#### Scenario: YDB-8 both platforms in one feed
- **WHEN** on a tab with Twitch channel "alice" and a YouTube chat, "dave" cheers 100
  bits and then "Erin" sends a $5.00 Super Chat
- **THEN** the feed shows Erin's entry with the YouTube logo above dave's entry with
  the Twitch logo

#### Scenario: YDB-43 late arrival keeps its time
- **WHEN** a Super Chat sent at 20:00:05 reaches ChatterSyn after a cheer sent at
  20:00:10
- **THEN** the cheer's entry is above the Super Chat's, and the Super Chat's entry
  shows 20:00:05

### Requirement: Gift bombs in the feed
A gift bomb SHALL appear as one entry, "<gifter> gifted <N> subs". The individual gifts
Twitch sends for that bomb SHALL NOT get entries of their own.

#### Scenario: TDB-65 gift bomb
- **WHEN** "dave" gifts 5 subs at once and chat reports the bomb plus 5 gifts
- **THEN** the feed gains exactly one entry, dave "gifted 5 subs"

#### Scenario: TDB-54 click opens the user card
- **WHEN** the user clicks a feed entry for a raid from "carol"
- **THEN** carol's user card opens, the same card as clicking carol's name in chat

### Requirement: Feed history
Each Twitch channel and each YouTube channel SHALL keep its own feed of its 200 newest
entries by own time while ChatterSyn runs, and SHALL record each event once, however many tabs show
it (a YouTube event by its YouTube message id). A tab's feed SHALL show the entries of
its Twitch channel and of its YouTube stream's channel together. Feeds SHALL NOT be
saved, so they start empty after a restart.

#### Scenario: TDB-66 two tabs, one channel
- **WHEN** two tabs show channel "alice" and a sub arrives there
- **THEN** alice's feed gains one entry, seen from either tab

#### Scenario: TDB-51 per channel
- **WHEN** a raid arrives in channel "bob" while the panel shows "alice"
- **THEN** alice's feed is unchanged, and switching to bob's tab shows the raid in
  bob's feed

#### Scenario: TDB-52 limit
- **WHEN** a channel's 201st event arrives
- **THEN** its oldest entry is dropped and the feed holds 200 entries

#### Scenario: TDB-53 restart
- **WHEN** ChatterSyn is restarted
- **THEN** every feed starts empty

#### Scenario: YDB-9 separate limits
- **WHEN** a dual tab's Twitch channel has 200 entries and its YouTube channel's 201st
  event arrives
- **THEN** the YouTube channel's oldest entry is dropped, the Twitch channel keeps its
  200 entries, and the tab's feed shows 400 entries

#### Scenario: YDB-44 two tabs, one YouTube chat
- **WHEN** two tabs follow the same YouTube stream and a Super Chat arrives there
- **THEN** the YouTube channel's feed gains one entry, seen from either tab

#### Scenario: YDB-45 next stream continues the feed
- **WHEN** a tab follows a YouTube channel whose stream ends and whose next stream
  starts
- **THEN** the feed keeps the first stream's entries and adds the next stream's

### Requirement: EventSub entries in the feed
The Activity feed SHALL also list the shown channel's EventSub events (twitch-eventsub
capability), newest at the top among all entries, whether or not their chat rows are
switched on. An entry's feed text SHALL be the event text, followed for a redemption
with typed text by ': "<text>"'. A hype train entry SHALL show no user and SHALL do
nothing when clicked. EventSub entries SHALL count toward the channel's 200 entries
like any other entry, one entry per event.

#### Scenario: TES-20 follow entry
- **WHEN** "alice" follows the shown channel
- **THEN** an entry with the time, alice and "followed" appears at the top of the feed,
  and clicking it opens alice's card

#### Scenario: TES-21 redemption with text
- **WHEN** alice redeems "Ask a question" (100 points) with the text "what's your
  setup?" in the shown channel
- **THEN** the feed entry reads alice and 'redeemed Ask a question (100 points):
  "what's your setup?"'

#### Scenario: TES-22 hype train entry
- **WHEN** a hype train starts in the shown channel and the user clicks its entry
- **THEN** the entry shows the time and "Hype train started" with no user, and the
  click does nothing

#### Scenario: TES-23 follow flood
- **WHEN** a sub arrives in the user's own channel and then 250 follows
- **THEN** the feed holds the 200 newest follows, one entry each, and no longer holds
  the sub

### Requirement: Missing permission for feed events
When the user's role lets them receive an EventSub event in the shown channel but the
saved login lacks its permission, ChatterSyn SHALL NOT ask Twitch for those events,
SHALL show no failure line for them, and the Activity feed section SHALL show a "Grant
permission" link.

#### Scenario: TES-24 broadcaster with an earlier my-channel login
- **WHEN** a broadcaster whose saved login has the Chat + moderate + my channel level's
  permissions from before this change opens the panel on their own tab
- **THEN** the Activity feed shows a "Grant permission" link and no failure line, and
  follows still arrive

#### Scenario: TES-26 moderator at the moderate level
- **WHEN** a moderator signed in at the Chat + moderate level shows "bob"
- **THEN** bob's Activity feed shows no "Grant permission" link, and follows in bob
  arrive

### Requirement: Granting feed permissions
The Activity feed's "Grant permission" link SHALL start the same sign-in as a grant
row's (accounts capability), asking for Chat + moderate + my channel when the
broadcaster lacks channel:read:redemptions or channel:read:hype_train, and for Chat +
moderate otherwise. When that sign-in succeeds, the events SHALL start arriving
without a restart and without a chat row, and the link SHALL disappear once the login
has every permission the Activity feed needs.

#### Scenario: TES-25 after granting
- **WHEN** the broadcaster of TES-24 clicks the link and approves on Twitch's page
- **THEN** redemptions and hype trains start arriving without a restart, the "Grant
  permission" link is gone, and no row is added to the chat

#### Scenario: TES-27 moderator at the Chat level
- **WHEN** a moderator signed in at the Chat level shows "bob" and clicks the Activity
  feed's "Grant permission"
- **THEN** the sign-in request asks for the Chat + moderate level's permissions

#### Scenario: TES-28 broadcaster at the Chat level
- **WHEN** a broadcaster signed in at the Chat level clicks the Activity feed's "Grant
  permission" on their own tab
- **THEN** the sign-in request asks for the Chat + moderate + my channel level's
  permissions

### Requirement: Feed event failure line
When the shown channel's EventSub events fail for a reason other than a missing
permission, the Activity feed's status line SHALL show "<What> unavailable: <reason>."
for that channel's latest failure. <What> SHALL name the events it affects that the
user's role allows and the login has permission for, in the order follows,
redemptions, hype trains ("Follows", "Follows and redemptions", …). With none of
those, no line SHALL show.

#### Scenario: TES-29 connection lost
- **WHEN** the network drops while the panel shows the user's own channel with every
  permission granted
- **THEN** the Activity feed's status line shows "Follows, redemptions and hype trains
  unavailable: no connection to Twitch."

#### Scenario: TES-39 fourth computer
- **WHEN** the same Twitch account already runs ChatterSyn on three other computers
  and Twitch refuses this computer's subscriptions
- **THEN** the Activity feed's status line shows the affected events and Twitch's
  message

### Requirement: Failure reasons
The failure line's <reason> SHALL be "no connection to Twitch" when the connection is
lost; "channel not found" when the channel's Twitch account cannot be looked up;
Twitch's own message when Twitch refuses a subscription; and, when Twitch ends a
subscription, "the channel no longer exists", "access was withdrawn" or "Twitch no
longer offers this event" for Twitch's reasons user_removed, authorization_revoked and
version_removed.

#### Scenario: TES-32 refused
- **WHEN** Twitch refuses the follow subscription for "bob" and gives a reason
- **THEN** bob's Activity feed status line shows "Follows unavailable: <Twitch's
  reason>."

#### Scenario: TES-40 subscription ended
- **WHEN** Twitch ends the follow subscription for "bob" with the reason user_removed
- **THEN** bob's Activity feed status line shows "Follows unavailable: the channel no
  longer exists."

### Requirement: Feed event retries
After a failure, ChatterSyn SHALL keep trying again in the background, first after
about 5 seconds and then waiting twice as long after each failed try, up to 5 minutes,
and SHALL remove the failure line once the events arrive again.
The user MAY dismiss the line with its ✕; dismissing SHALL NOT stop the retries. A new
failure, after the events arrived again or with a different reason, SHALL show the
line again.

#### Scenario: TES-30 connection back
- **WHEN** the network comes back after "no connection to Twitch" was shown
- **THEN** the line disappears and new follows appear again, with no action from the
  user

#### Scenario: TES-41 retry spacing
- **WHEN** the connection to Twitch keeps failing
- **THEN** ChatterSyn tries again after about 5, 10, 20, 40 … seconds, never more than
  5 minutes apart

#### Scenario: TES-42 new failure after dismissing
- **WHEN** the user dismissed a "no connection to Twitch" line, the connection came
  back, and later drops again
- **THEN** the line shows again

#### Scenario: TES-31 dismissed while down
- **WHEN** the user clicks the line's ✕ while the connection is still down, and the
  connection later returns
- **THEN** the line is gone at once, and follows arrive again once the connection
  returns
