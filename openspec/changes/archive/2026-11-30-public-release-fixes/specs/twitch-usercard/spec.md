## MODIFIED Requirements

### Requirement: Sign-in asks for the follow permission
Twitch sign-in at the "Chat + moderate" and "Chat + moderate + my channel" levels
SHALL request the follow permission together with the level's other permissions;
sign-in at the "Chat" level SHALL NOT. ChatterSyn SHALL NOT prompt users whose
saved login lacks it; their cards show no follow row until the login gains it.

#### Scenario: TUF-9 new sign-in requests the permission
- **WHEN** the user connects Twitch at the "Chat + moderate" level
- **THEN** the sign-in request asks for `moderator:read:followers` along with
  chat:read, chat:edit and moderator:manage:banned_users

#### Scenario: PRF-16 chat-level login
- **WHEN** a user signed in at the "Chat" level opens a user card in a channel they
  moderate
- **THEN** the card shows no follow row, and no row or dialog asks for the permission
