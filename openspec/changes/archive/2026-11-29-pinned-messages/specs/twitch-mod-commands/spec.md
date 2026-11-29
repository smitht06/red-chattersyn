## MODIFIED Requirements

### Requirement: Command arguments and unchanged commands
Argument checks and usage rows SHALL stay as today, plus "Usage: /settitle <title>",
"Usage: /setgame <category>" and "Usage: /delete <message-id>". The other "not
implemented yet" commands except /pin and /unpin, /help and /disconnect SHALL stay
as they are.

#### Scenario: THM-26 settitle without text
- **WHEN** the broadcaster types "/settitle"
- **THEN** nothing is sent and the row says "Usage: /settitle <title>"

#### Scenario: THM-27 other stubs unchanged
- **WHEN** someone types "/poll"
- **THEN** the row still says "The /poll command is not implemented yet."

## ADDED Requirements

### Requirement: Pin and unpin commands
/unpin SHALL ask Twitch for the channel's current pin and unpin it, or add the row
"There's no pinned message." when there is none, with the same failure rows as the
pin banner's × (a user who may not pin gets "Couldn't unpin the message: you're not
allowed to pin in this channel."). /pin SHALL send nothing and add the row "To pin a
message, click the pin icon on it."

#### Scenario: PIN-13 /unpin
- **WHEN** a moderator of #chan types "/unpin" while #chan has a pinned message
- **THEN** Twitch unpins it and the banner's Twitch pin row disappears

#### Scenario: PIN-14 /pin points to the button
- **WHEN** someone types "/pin hello"
- **THEN** nothing is sent and the row says "To pin a message, click the pin icon on it."
