## MODIFIED Requirements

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
