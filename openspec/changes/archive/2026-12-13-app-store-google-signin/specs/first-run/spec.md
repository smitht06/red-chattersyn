## MODIFIED Requirements

### Requirement: Welcome panel buttons
"Connect Twitch" SHALL open the Twitch permission chooser, "Connect YouTube" SHALL
start Google sign-in, and "Open a channel…" SHALL open the "New Twitch Tab" dialog
(File → New Twitch Tab), which asks for a Twitch channel name. This SHALL hold in the
App Store build (ChatterSyn.app from the Mac App Store) as well.

#### Scenario: PRF-21 panel buttons
- **WHEN** the user presses "Connect Twitch" on the panel
- **THEN** the Twitch permission chooser opens

#### Scenario: MAS-65 Connect YouTube in the App Store build
- **WHEN** no own Google client is saved and the user presses "Connect YouTube" on the
  welcome panel of the App Store build
- **THEN** Google's sign-in page opens in the browser
