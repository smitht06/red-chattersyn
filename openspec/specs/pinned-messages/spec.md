# pinned-messages Specification

## Purpose

Lets broadcasters and moderators pin a Twitch chat message for every viewer with one
click and see the channel's current pin above the chat; elsewhere a local pin keeps a
message in view for the user alone.

Terms:

- A **real pin** is Twitch's pinned chat message, seen by every viewer. A channel has
  at most one; pinning another replaces it.
- A **local pin** is shown only in ChatterSyn, in one tab, and is never sent anywhere.
- You **may pin** in a Twitch channel when you are signed in to Twitch as its
  broadcaster or one of its moderators and your sign-in has the chat-messages
  moderation permission (the same rights the moderation commands require).
- A **pinnable row** is a chat message from Twitch or YouTube that has its platform
  id; system rows and your own Twitch message before its real id arrives are not.
- The **banner** is the area above a tab's chat that shows pins.

## Requirements

### Requirement: Pin button on hover
While the mouse is over a pinnable row, the row SHALL show a pin icon at its right
end. On a Twitch row in a channel where you may pin, clicking it SHALL make that
message the channel's real pin until the stream ends, and its tooltip SHALL read
"Pin on Twitch (everyone sees it)". On any other pinnable row, clicking it SHALL make
the message the tab's local pin, and its tooltip SHALL read "Pin for me only (viewers
don't see it)" — this covers YouTube rows and Twitch rows where you may not pin for
any reason (not a moderator, not signed in, or a sign-in without the permission).
Rows that aren't pinnable SHALL show no pin icon; your own message SHALL show it once
its real id arrives.

#### Scenario: PIN-1 real pin in one click
- **WHEN** a moderator of #chan clicks the pin icon on bob's Twitch message "hi"
- **THEN** Twitch pins "hi" in #chan with no end time, and once Twitch accepts it the
  banner shows it "until the stream ends", before the next check

#### Scenario: PIN-2 YouTube row pins locally
- **WHEN** the user clicks the pin icon on a YouTube message
- **THEN** nothing is sent to YouTube and the banner shows the message as a local pin

#### Scenario: PIN-3 channel you don't moderate
- **WHEN** a user who is not a moderator of #chan clicks the pin icon on a Twitch
  message in #chan
- **THEN** nothing is sent to Twitch and the banner shows the message as a local pin

#### Scenario: PIN-4 no icon on system rows
- **WHEN** the mouse is over a system row ("Twitch connected") or over your own
  message still waiting for its real id
- **THEN** no pin icon is shown

#### Scenario: PIN-15 own message gets its icon
- **WHEN** Twitch gives your sent message its real id while the mouse is over it
- **THEN** the pin icon appears on it

### Requirement: Pin lengths
For a Twitch row in a channel where you may pin, right-click → Moderate SHALL offer
"Pin until the stream ends", "Pin for 1 minute", "Pin for 5 minutes", "Pin for 10
minutes" and "Pin for 30 minutes", making the message the real pin for that long
(no end time, 60, 300, 600 and 1800 seconds). For
any other pinnable row, Moderate SHALL offer "Pin for me only", the local pin.

#### Scenario: PIN-5 five minutes
- **WHEN** a moderator chooses Moderate → "Pin for 5 minutes" on a Twitch message
- **THEN** Twitch pins it for 300 seconds and the banner counts down from 5:00

### Requirement: Checking the current Twitch pin
For every open tab whose Twitch channel you may pin in, ChatterSyn SHALL ask Twitch
for the channel's current pin when the tab opens, every 30 seconds after that, and
right after a pin or unpin made from ChatterSyn; this includes the Stream tab, and
several tabs showing the same channel SHALL share one check. Tabs for channels where
you may not pin SHALL never ask Twitch and SHALL show no Twitch pin. A check that
fails for any reason SHALL leave the banner as it was and add nothing to the chat;
the next check tries again.

#### Scenario: PIN-6 pinned on Twitch's site
- **WHEN** a moderator pins a message on twitch.tv while ChatterSyn shows #chan
- **THEN** within 30 seconds the banner shows that message and who pinned it

#### Scenario: PIN-16 one check per channel
- **WHEN** the Stream tab and another tab both show #chan for 60 seconds
- **THEN** ChatterSyn asked Twitch for #chan's pin 3 times (on open, at 30 s, at
  60 s), not 6, and both tabs show the same pin

#### Scenario: PIN-17 check fails
- **WHEN** a check for #chan's pin fails (network error or Twitch error)
- **THEN** the banner keeps its current rows and no row is added to the chat

#### Scenario: PIN-8 not a moderator
- **WHEN** the user opens a tab for a channel where they may not pin
- **THEN** ChatterSyn sends no pin request for it and shows no Twitch pin

### Requirement: Twitch pin row
While the channel has a real pin, the banner SHALL show a row with the Twitch icon,
the author's name, the message (at most two lines, ending with "…" when cut), and a
grey line "pinned by <name> · <m:ss> left", counting down each second, or "pinned by
<name> · until the stream ends". When the countdown reaches 0:00 or Twitch reports no pin, the row SHALL go
away. After a pin or unpin from ChatterSyn that Twitch accepts, the banner SHALL
update at once, before the next check.

#### Scenario: PIN-18 countdown
- **WHEN** a pin made for 60 seconds has been showing for 15 seconds
- **THEN** its row reads "pinned by <name> · 0:45 left", and 60 seconds after the pin
  the row is gone

#### Scenario: PIN-19 long message
- **WHEN** the pinned message is longer than two lines of the banner
- **THEN** the row shows two lines, the second ending with "…"

#### Scenario: PIN-7 pin ends
- **WHEN** the pin expires or is removed on twitch.tv
- **THEN** within 30 seconds the Twitch pin row disappears

### Requirement: Pin row look
The name, message and "pinned by" SHALL come from Twitch's answer. When the pinned
message is in the tab's chat, the row SHALL use that message's name colour and emotes
(including third-party emotes) as images; otherwise the default name colour and
Twitch emotes only.

#### Scenario: PIN-21 looks like the chat row
- **WHEN** bob's message "hi Kappa 7tvEmote" is in the tab's chat and gets pinned
- **THEN** the pin row shows bob's name in his chat colour and both emotes as images

### Requirement: Real and local pins together
A tab SHALL show at most one Twitch pin row and at most one local pin row; when both
exist, the Twitch pin row SHALL come first. A new local pin SHALL replace the tab's
previous local pin.

#### Scenario: PIN-9 both pins
- **WHEN** #chan has a Twitch pin and the user local-pins a YouTube message
- **THEN** the banner shows two rows: the Twitch pin, then the local pin

### Requirement: Unpinning
Each banner row SHALL have a × button (a Twitch pin row only ever shows in channels
where you may pin). On the Twitch pin row, when you may pin in that
channel, × SHALL unpin the message on Twitch and remove the row. On a local pin row,
× SHALL only remove that row.

#### Scenario: PIN-10 unpin on Twitch
- **WHEN** a moderator clicks × on the Twitch pin row
- **THEN** Twitch unpins the message and, once Twitch accepts it, the row disappears

#### Scenario: PIN-11 close a local pin
- **WHEN** the user clicks × on the local pin row
- **THEN** the row disappears and nothing is sent anywhere

### Requirement: Pin failures
When Twitch refuses a pin or unpin, ChatterSyn SHALL add a failure row to that tab's
chat: "Couldn't pin the message: <reason>." or "Couldn't unpin the message:
<reason>.", where the reason is "you're not allowed to pin in this channel" (403),
"the message is gone" (404), "it's already pinned" (409), "too many pins, try again
in a moment" (429), or "Twitch said <status>" otherwise. A failed pin SHALL leave the
banner as it was.

#### Scenario: PIN-12 refused
- **WHEN** Twitch answers a pin with 403
- **THEN** the chat shows "Couldn't pin the message: you're not allowed to pin in
  this channel." and the banner is unchanged

### Requirement: Pin icon and banner timers on time
The pin icon of the user's own message SHALL appear as soon as its real id arrives while
the mouse is over it, without the mouse moving. A pin row's countdown SHALL stop when its
tab closes.

#### Scenario: AVF-102 own message under the mouse
- **WHEN** the mouse rests on the user's own new message and its real id arrives
- **THEN** the pin icon appears at once

#### Scenario: AVF-103 closed tab
- **WHEN** a tab whose banner counts down a Twitch pin is closed
- **THEN** that countdown stops
