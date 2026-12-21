## MODIFIED Requirements

### Requirement: YouTube sign-in hint
When no Google account is connected and no YouTube API key is set, ChatterSyn's
YouTube status message SHALL read "Connect your Google account to see YouTube chat
here." and SHALL NOT mention an API key. The App Store build, which reads public YouTube
with its built-in key, SHALL NOT show this message.

#### Scenario: PRF-22 no Google account
- **WHEN** ChatterSyn starts with no Google account and no YouTube API key
- **THEN** the YouTube status shown in the status bar and in the tab reads "Connect
  your Google account to see YouTube chat here."

#### Scenario: AVF-75 the App Store build
- **WHEN** the App Store build starts with no Google account and no own YouTube API key
- **THEN** no YouTube status reads "Connect your Google account to see YouTube chat here."

### Requirement: Welcome panel buttons
"Connect Twitch" SHALL open the Twitch permission chooser, "Connect YouTube" SHALL
start Google sign-in, and "Open a channel…" SHALL open the "New Twitch Tab" dialog
(File → New Twitch Tab), which asks for a Twitch channel name. In the App Store build
(ChatterSyn.app from the Mac App Store), "Connect YouTube" SHALL open the box the
app-store capability describes while no own Google client is saved; the other buttons
SHALL work there as described.

#### Scenario: PRF-21 panel buttons
- **WHEN** the user presses "Connect Twitch" on the panel
- **THEN** the Twitch permission chooser opens

#### Scenario: AVF-74 Connect YouTube in the App Store build
- **WHEN** no own Google client is saved and the user presses "Connect YouTube" on the
  welcome panel of the App Store build
- **THEN** the box explaining the App Store version's YouTube opens, and no browser opens

#### Scenario: MAS-65 Connect YouTube in the App Store build
- **WHEN** no own Google client is saved and the user presses "Connect YouTube" on the
  welcome panel of the App Store build
- **THEN** Google's sign-in page no longer opens: the App Store YouTube box does (AVF-74)

