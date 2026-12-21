## MODIFIED Requirements

### Requirement: Pin and unpin commands
/unpin SHALL ask Twitch for the channel's current pin and unpin it, or add the row
"There's no pinned message." when there is none, with the same failure rows as the
pin banner's × (a user who is neither the channel's broadcaster nor one of its
moderators gets "Couldn't unpin the message: you're not allowed to pin in this
channel."). When ChatterSyn can't find out the channel's current pin, /unpin SHALL add an
unpin failure row, not "There's no pinned message.". /pin SHALL send nothing and add the
row "To pin a message, click the pin icon on it."

#### Scenario: PIN-13 /unpin
- **WHEN** a moderator of #chan types "/unpin" while #chan has a pinned message
- **THEN** Twitch unpins it and the banner's Twitch pin row disappears

#### Scenario: PIN-14 /pin points to the button
- **WHEN** someone types "/pin hello"
- **THEN** nothing is sent and the row says "To pin a message, click the pin icon on it."

#### Scenario: AVF-104 lookup fails
- **WHEN** a moderator types "/unpin" and ChatterSyn can't look up #chan on Twitch
- **THEN** the row starts with "Couldn't unpin the message:", and no row says "There's no
  pinned message."
