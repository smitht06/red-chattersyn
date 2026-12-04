## ADDED Requirements

### Requirement: EventSub rows stay off the page
The page SHALL NOT show the follow, redemption and hype train rows (twitch-eventsub
capability). Chat messages that came with a redemption SHALL still show like any chat
message.

#### Scenario: TES-36 EventSub rows stay off the page
- **WHEN** "alice" follows your channel and redeems "Ask a question" with the text
  "what's your setup?" while the page is open
- **THEN** the page shows neither the follow row nor the redemption row, and shows
  alice's message "what's your setup?" like any chat message
