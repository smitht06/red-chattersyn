## ADDED Requirements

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
