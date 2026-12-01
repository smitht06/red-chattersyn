## MODIFIED Requirements

### Requirement: Missing permission asks to reconnect
When the signed-in login lacks a command's permission, ChatterSyn SHALL send nothing
and add the row "ChatterSyn needs more Twitch permission for /<command>. Grant
permission", whose "Grant permission" link asks Twitch for it (accounts: "Granting a
missing permission"). Twitch sign-in SHALL request the permissions of the level the
user chooses; the "Chat + moderate + my channel" level includes every permission
listed under Terms.

#### Scenario: THM-6 old login
- **WHEN** a mod whose login lacks moderator:manage:chat_settings types "/slow"
- **THEN** no request is sent and the row says "ChatterSyn needs more Twitch
  permission for /slow. Grant permission"

#### Scenario: THM-7 sign-in asks for the new permissions
- **WHEN** the user connects Twitch at the "Chat + moderate + my channel" level
- **THEN** the sign-in request includes all eleven permissions listed under Terms

#### Scenario: THM-8 not signed in
- **WHEN** a command listed under Terms is typed while no Twitch account is connected
- **THEN** no request is sent and the row says "Connect a Twitch account to
  moderate."

#### Scenario: PRF-14 chat-level login
- **WHEN** a user signed in at the "Chat" level types "/announce hello"
- **THEN** nothing is sent and the row says "ChatterSyn needs more Twitch
  permission for /announce. Grant permission"

### Requirement: Pin and unpin commands
/unpin SHALL ask Twitch for the channel's current pin and unpin it, or add the row
"There's no pinned message." when there is none, with the same failure rows as the
pin banner's × (a user who is neither the channel's broadcaster nor one of its
moderators gets "Couldn't unpin the message: you're not allowed to pin in this
channel."). /pin SHALL send nothing and add the row
"To pin a message, click the pin icon on it."

#### Scenario: PIN-13 /unpin
- **WHEN** a moderator of #chan types "/unpin" while #chan has a pinned message
- **THEN** Twitch unpins it and the banner's Twitch pin row disappears

#### Scenario: PIN-14 /pin points to the button
- **WHEN** someone types "/pin hello"
- **THEN** nothing is sent and the row says "To pin a message, click the pin icon on it."

## ADDED Requirements

### Requirement: Bans and timeouts without the permission
/ban, /unban and /timeout, typed or sent by the user card's Ban, Unban and Timeout
buttons, need moderator:manage:banned_users. When the signed-in login lacks it,
ChatterSyn SHALL send nothing and add the row "ChatterSyn needs more Twitch
permission for /<command>. Grant permission".

#### Scenario: PRF-13 user card without the ban permission
- **WHEN** a moderator whose login lacks moderator:manage:banned_users presses Ban
  on a user card
- **THEN** no request is sent and the row says "ChatterSyn needs more Twitch
  permission for /ban. Grant permission"

### Requirement: /unpin without the permission
When the channel's broadcaster or one of its moderators types /unpin and the
signed-in login lacks moderator:manage:chat_messages, ChatterSyn SHALL send nothing
and add the row "ChatterSyn needs more Twitch permission for /unpin. Grant
permission".

#### Scenario: PRF-15 /unpin without the permission
- **WHEN** a moderator of #chan whose login lacks moderator:manage:chat_messages
  types "/unpin"
- **THEN** nothing is sent and the row says "ChatterSyn needs more Twitch
  permission for /unpin. Grant permission"
