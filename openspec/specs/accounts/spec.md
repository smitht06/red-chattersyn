# accounts Specification

## Purpose

Defines how users connect and disconnect their Twitch and Google accounts: which
Twitch permissions sign-in asks for, how a missing permission is granted later, and
what Disconnect revokes.

Terms:

- The **permission levels** for Twitch sign-in:
  - **Chat**: chat:read, chat:edit.
  - **Chat + moderate**: Chat plus moderator:manage:banned_users,
    moderator:read:followers, moderator:manage:warnings,
    moderator:manage:announcements, moderator:manage:chat_settings,
    moderator:manage:shoutouts, moderator:manage:shield_mode,
    moderator:manage:chat_messages.
  - **Chat + moderate + my channel**: Chat + moderate plus
    channel:manage:moderators, channel:manage:vips, channel:manage:raids,
    channel:edit:commercial, channel:manage:broadcast.
- The **chooser** is the "Connect Twitch" dialog. Its choices, each with the line
  that says what it allows:
  - Chat: "Read and send chat messages."
  - Chat + moderate: "Also moderate where you're a moderator: bans, timeouts,
    deleting and pinning messages, announcements, chat modes, warnings, shoutouts,
    shield mode and follow dates."
  - Chat + moderate + my channel: "Also run your own channel: raids, ads, title,
    category, stream markers, moderators and VIPs."
- A **grant row** is a system row ending in the link "Grant permission"
  (its texts are set by the twitch-mod-commands capability).
- The **saved login** is the Twitch sign-in stored in the OS keyring.

## Requirements

### Requirement: Choosing Twitch permissions at sign-in
Every way to connect Twitch (Settings → Accounts → Twitch → "Connect Account…", the
"Connect Twitch Account…" menu item, the welcome panel's "Connect Twitch" and the
Twitch dashboard panel's "Connect Twitch" link) SHALL first open the chooser with
"Chat + moderate" selected and the buttons Continue and Cancel. Continue SHALL start
Twitch sign-in in the browser asking for exactly the chosen level's permissions.
Cancel SHALL open no browser and change nothing.

#### Scenario: PRF-1 chooser opens with the moderate level
- **WHEN** the user picks "Connect Twitch Account…"
- **THEN** the chooser opens with its three choices and "Chat + moderate" selected

#### Scenario: PRF-2 chat level
- **WHEN** the user picks "Chat" and presses Continue
- **THEN** the sign-in request asks for chat:read and chat:edit and nothing else

#### Scenario: PRF-3 full level
- **WHEN** the user picks "Chat + moderate + my channel" and presses Continue
- **THEN** the sign-in request asks for all 15 permissions listed under Terms

#### Scenario: PRF-4 cancel
- **WHEN** the user presses Cancel in the chooser
- **THEN** no browser opens and the saved login, if any, is unchanged

#### Scenario: TDB-1 dashboard panel link
- **WHEN** no Twitch account is connected and the user clicks "Connect Twitch" in the
  Twitch dashboard panel
- **THEN** the chooser opens with its three choices and "Chat + moderate" selected

### Requirement: Earlier sign-ins keep their permissions
A saved login made before this change SHALL keep every permission it has, and
ChatterSyn SHALL NOT ask its user to reconnect.

#### Scenario: PRF-5 existing sign-in
- **WHEN** ChatterSyn starts with a saved login that was granted all 15 permissions
  before this change
- **THEN** every command works as before and no row or dialog asks the user to
  reconnect

### Requirement: Granting a missing permission
Clicking "Grant permission" in a grant row SHALL start Twitch sign-in in the browser
without the chooser, asking for the permissions of the lowest level that includes
the missing permission plus every permission the saved login already has. When that
sign-in is declined, cancelled or times out, the saved login and the chat connection
SHALL stay as they were.

#### Scenario: PRF-6 moderator permission
- **WHEN** a user signed in at the Chat level clicks "Grant permission" in the row
  for /slow
- **THEN** the sign-in request asks for the Chat + moderate level's permissions

#### Scenario: PRF-7 channel permission
- **WHEN** a user signed in at the Chat + moderate level clicks "Grant permission" in
  the row for /raid
- **THEN** the sign-in request asks for the Chat + moderate + my channel level's
  permissions

#### Scenario: PRF-8 declined on Twitch
- **WHEN** the user declines on Twitch's sign-in page after clicking "Grant
  permission"
- **THEN** the saved login keeps its permissions and chat stays connected as the
  same user

### Requirement: After granting
When the sign-in started by "Grant permission" succeeds, ChatterSyn SHALL NOT run the
command again; it SHALL add the row "Twitch permission granted — try /<command>
again." in the tab where the grant row was.

#### Scenario: PRF-63 granted
- **WHEN** the user approves on Twitch's page after clicking "Grant permission" in
  the row for /raid
- **THEN** the row "Twitch permission granted — try /raid again." appears, and no raid
  is started

### Requirement: Disconnect revokes access
Disconnect in Settings → Accounts SHALL delete the account's stored sign-in and ask
the platform to revoke it: Twitch's revoke request for the stored Twitch token, and
Google's revoke request for the stored Google token, which ends ChatterSyn's access
to that Google account on every computer. The account's status SHALL read "Not
connected" without waiting for the revoke, and the stored sign-in SHALL be deleted
even when the revoke request fails or gets no answer.

#### Scenario: PRF-9 Twitch disconnect
- **WHEN** the user presses Disconnect under Twitch
- **THEN** ChatterSyn sends Twitch's revoke request for the stored token, the stored
  Twitch sign-in is gone and the status reads "Not connected"

#### Scenario: PRF-10 YouTube disconnect
- **WHEN** the user presses Disconnect under YouTube
- **THEN** ChatterSyn sends Google's revoke request for the stored token and the
  stored Google sign-in is gone

#### Scenario: PRF-11 revoke fails
- **WHEN** the user disconnects while the network is down
- **THEN** the stored sign-in is still deleted and the status reads "Not connected"

### Requirement: YouTube Disconnect explains its reach
Under the YouTube Disconnect button, Settings → Accounts SHALL show "Disconnecting
also signs ChatterSyn out of YouTube on your other computers."

#### Scenario: PRF-12 note under YouTube Disconnect
- **WHEN** the user opens Settings → Accounts
- **THEN** "Disconnecting also signs ChatterSyn out of YouTube on your other
  computers." is shown under the YouTube Disconnect button

### Requirement: Channel-point redemption and hype train permissions
The Chat + moderate + my channel level SHALL also include channel:read:redemptions and
channel:read:hype_train, and its chooser line SHALL read "Also run your own channel:
raids, ads, title, category, stream markers, moderators, VIPs, channel-point
redemptions and hype trains." A saved login made before these two were added SHALL keep
working with the permissions it has, and ChatterSyn SHALL NOT ask its user to
reconnect, other than through a "Grant permission" link the user clicks.

#### Scenario: TES-33 new sign-in at the my-channel level
- **WHEN** the user picks Chat + moderate + my channel in the chooser and presses
  Continue
- **THEN** the sign-in request asks for that level's permissions, including
  channel:read:redemptions and channel:read:hype_train

#### Scenario: TES-34 chooser line
- **WHEN** the chooser opens
- **THEN** the Chat + moderate + my channel choice reads "Also run your own channel:
  raids, ads, title, category, stream markers, moderators, VIPs, channel-point
  redemptions and hype trains."

#### Scenario: TES-35 earlier my-channel login
- **WHEN** ChatterSyn starts with a saved login that has the 15 permissions of the
  Chat + moderate + my channel level from before this change
- **THEN** chat, commands and the dashboard's controls work as before, and no dialog
  or row asks the user to reconnect
