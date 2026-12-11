## MODIFIED Requirements

### Requirement: Welcome panel buttons
"Connect Twitch" SHALL open the Twitch permission chooser, "Connect YouTube" SHALL
start Google sign-in, and "Open a channel…" SHALL open the "New Twitch Tab" dialog
(File → New Twitch Tab), which asks for a Twitch channel name. In the App Store build
(ChatterSyn.app from the Mac App Store), while no own Google client is saved, "Connect
YouTube" SHALL instead show the App Store YouTube message of the app-store capability.

#### Scenario: PRF-21 panel buttons
- **WHEN** the user presses "Connect Twitch" on the panel
- **THEN** the Twitch permission chooser opens

#### Scenario: MAS-65 Connect YouTube in the App Store build
- **WHEN** no own Google client is saved and the user presses "Connect YouTube" on the
  welcome panel of the App Store build
- **THEN** the App Store YouTube message appears with "Use Own Google Client…" and
  "Close", and no browser opens
