## MODIFIED Requirements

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
