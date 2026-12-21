# twitch-eventsub Specification

## Purpose

Shows the Twitch events that chat never reports (follows, channel-point redemptions,
automatic rewards and Power-ups, hype trains) by listening to Twitch's EventSub
service, as chat rows and as entries in the dashboard's Activity feed.

Terms:

- **EventSub** is Twitch's event service. ChatterSyn keeps one connection to it while
  a Twitch account is signed in.
- A **watched channel** is the Twitch channel of an open tab where the user is the
  broadcaster or a moderator, as the twitch-dashboard capability defines those roles
  (Twitch chat reports moderator status on joining and after each message the user
  sends; until it does, another broadcaster's channel is not watched).
  The user's **own channel** is the channel of the signed-in account.
- The **EventSub events**, where ChatterSyn receives them, the Twitch permission each
  needs, its **event text** and its user. "N points" reads "1 point" for one.
  - follow: every watched channel; moderator:read:followers; "followed"; the follower
  - custom reward redemption: own channel only; channel:read:redemptions;
    "redeemed <reward title> (N points)"; the redeemer
  - automatic reward: own channel only; channel:read:redemptions; the redeemer:
    - highlight a message: "highlighted their message (N points)"
    - message in sub-only mode: "sent a message in sub-only mode (N points)"
    - random sub emote: "unlocked a random sub emote <emote> (N points)"
    - chosen sub emote: "unlocked the emote <emote> (N points)"
    - modified sub emote: "unlocked a modified emote <emote> (N points)"
    - message effect Power-up: "sent a message effect (Power-up)"
    - gigantify Power-up: "gigantified an emote (Power-up)"
    - celebration Power-up: "sent a celebration (Power-up)"
  - hype train start: own channel only; channel:read:hype_train; "Hype train
    started", or "Golden Kappa Train started" / "Treasure Train started" for those
    kinds of train; no user
  - hype train end: own channel only; channel:read:hype_train; "Hype train ended at
    level N"; no user

## Requirements

### Requirement: Watched channels
While a Twitch account is signed in, ChatterSyn SHALL receive EventSub events for
every watched channel, whether the dashboard panel is shown, hidden or detached: follows
on every watched channel, and the other EventSub events on the user's own channel only.

#### Scenario: TES-1 moderator's channel
- **WHEN** the user is a moderator in "bob", and in bob's channel someone follows and
  someone redeems a custom reward
- **THEN** bob's tab gets the follow row and no redemption row

#### Scenario: TES-2 viewer only
- **WHEN** the user is neither broadcaster nor moderator in "carol" and someone follows
  carol
- **THEN** no follow row appears and carol's feed gains no entry

#### Scenario: TES-3 panel hidden
- **WHEN** the panel is hidden and someone follows the user's own channel
- **THEN** the follow row appears in the chat, and showing the panel later shows the
  follow in the feed

### Requirement: Starting and stopping
ChatterSyn SHALL start receiving a channel's EventSub events when a tab with that
channel opens or Twitch chat first reports the user as its moderator, and SHALL stop
when the last tab with that channel closes or Twitch chat reports the user as no longer
its moderator. Sign-out and Disconnect SHALL stop all of them.

#### Scenario: TES-4 last tab closed
- **WHEN** the user closes the last tab with "bob", someone follows bob, and the user
  then opens a tab with bob again
- **THEN** bob's tab and feed show no row or entry for that follow

#### Scenario: TES-5 becoming a moderator
- **WHEN** bob's tab is open and Twitch chat reports the user as bob's moderator for the
  first time
- **THEN** follows in bob appear from then on, without a restart

#### Scenario: TES-37 no longer a moderator
- **WHEN** Twitch chat reports the user without moderator status in "bob", whose tab
  stays open, and someone then follows bob
- **THEN** no follow row appears

#### Scenario: TES-6 Disconnect
- **WHEN** the user disconnects their Twitch account in Settings → Accounts
- **THEN** no more follow, redemption or hype train rows appear

### Requirement: Each event once
Each EventSub event SHALL appear once in every tab that shows its channel and once in
that channel's feed, even when Twitch sends it twice; Twitch's message id identifies
an event. When Twitch moves the connection to another server, events SHALL keep
arriving without user action, none lost or doubled.

#### Scenario: TES-7 sent twice
- **WHEN** Twitch delivers the same follow twice
- **THEN** the tab shows one follow row and the feed one entry

#### Scenario: TES-8 server move
- **WHEN** Twitch asks ChatterSyn to move to another server, one follow arrives on the
  old connection before the new one is ready and another arrives on the new connection
- **THEN** both follows appear, each exactly once, with no action from the user

#### Scenario: TES-38 following again
- **WHEN** alice follows, unfollows and follows the user's own channel again
- **THEN** two "alice followed" rows appear

### Requirement: Chat rows
Each EventSub event SHALL appear as a row in every tab that shows its channel, styled
like the chat's sub and raid rows. The row SHALL read "<user> <event text>", or the
event text alone for a hype train. Clicking the user's name in a row SHALL open their
user card, as on a sub row.

#### Scenario: TES-9 follow row
- **WHEN** "alice" follows the user's own channel, which two tabs show
- **THEN** both tabs get the row "alice followed"

#### Scenario: TES-10 redemption cost
- **WHEN** alice redeems the custom reward "Hydrate", which costs 500 points
- **THEN** the row reads "alice redeemed Hydrate (500 points)"

#### Scenario: TES-11 one point
- **WHEN** alice redeems the custom reward "Wave", which costs 1 point
- **THEN** the row reads "alice redeemed Wave (1 point)"

#### Scenario: TES-12 Power-up
- **WHEN** alice uses the gigantify Power-up
- **THEN** the row reads "alice gigantified an emote (Power-up)"

#### Scenario: TES-13 hype train
- **WHEN** a Golden Kappa Train starts in the user's own channel and later ends at
  level 4
- **THEN** the rows "Golden Kappa Train started" and "Hype train ended at level 4"
  appear

#### Scenario: TES-14 name opens the card
- **WHEN** the user clicks "alice" in the row "alice followed"
- **THEN** alice's user card opens

### Requirement: Redemption text stays in the message
A redemption row SHALL NOT include the text the user typed with the redemption; that
text SHALL keep appearing as the user's own chat message, as before.

#### Scenario: TES-15 question reward
- **WHEN** alice redeems "Ask a question" (100 points) with the text "what's your
  setup?"
- **THEN** the chat shows the row "alice redeemed Ask a question (100 points)" without
  the question, and alice's message "what's your setup?" as before

### Requirement: Chat-row switches
Settings → General SHALL have three switches, each on by default: "Show follows in
chat", "Show channel-point redemptions in chat" (which also covers automatic rewards
and Power-ups) and "Show hype trains in chat". While a switch is off, events of its
types SHALL get no chat row and SHALL NOT trigger a highlight or its sound, but SHALL
still get feed entries. A switch SHALL apply at once, without a restart, to events that
arrive after it changes, and ChatterSyn SHALL remember it across restarts.

#### Scenario: TES-16 defaults
- **WHEN** the user opens Settings → General for the first time after this change
- **THEN** all three switches are on

#### Scenario: TES-17 follows off
- **WHEN** "Show follows in chat" is off and alice follows the user's own channel
- **THEN** no row appears in the chat, and the feed gains alice's follow

#### Scenario: TES-18 Power-up under the redemptions switch
- **WHEN** "Show channel-point redemptions in chat" is off and alice uses a Power-up
- **THEN** no row appears in the chat, and the feed gains the Power-up

#### Scenario: TES-19 remembered
- **WHEN** the user turns "Show hype trains in chat" off and restarts ChatterSyn
- **THEN** the switch is still off

#### Scenario: AVF-101 no highlight while off
- **WHEN** "Show follows in chat" is off and a follow by a name on the highlight list
  arrives
- **THEN** no highlight or sound happens

### Requirement: EventSub connections close cleanly
When Twitch moves the EventSub session to another server, ChatterSyn SHALL close the old
connection once the new one's welcome arrives, so one connection stays open. Stopping a
connection that Twitch no longer answers SHALL drop it at once, without waiting 10
seconds for Twitch's goodbye.

#### Scenario: AVF-97 server move
- **WHEN** Twitch sends a session_reconnect and the new connection's welcome arrives
- **THEN** the old connection is closed, and one EventSub connection remains open

#### Scenario: AVF-98 a connection that doesn't answer
- **WHEN** ChatterSyn stops an EventSub connection that Twitch no longer answers, for
  example at quit
- **THEN** the connection is dropped at once, not after 10 seconds

### Requirement: Retries start over with each session
Each new EventSub session SHALL start its subscription retries at the first retry's wait
(about 5 seconds), whatever the earlier sessions' retries reached.

#### Scenario: AVF-99 a new session after failures
- **WHEN** a session's subscription tries failed until the wait reached 5 minutes, and a
  new session then starts and its first try fails
- **THEN** the new session tries again after about 5 seconds

### Requirement: EventSub rows don't break stacking
An EventSub row arriving between two moderation rows that stack (such as two timeouts of
the same user, shown as "(2 times)") SHALL NOT stop them from stacking.

#### Scenario: AVF-100 a follow between two timeouts
- **WHEN** bob is timed out, a follow row arrives, and bob is timed out again
- **THEN** the second timeout stacks onto the first timeout's row as "(2 times)"
