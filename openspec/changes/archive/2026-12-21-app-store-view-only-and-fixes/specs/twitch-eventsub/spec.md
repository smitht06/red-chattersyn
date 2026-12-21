## ADDED Requirements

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

## MODIFIED Requirements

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
