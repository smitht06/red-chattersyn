# first-run Specification

## Purpose

Defines what a new user sees before connecting any account, so the first screen
explains what to do next instead of showing an error.

Terms:

- **No account connected** means neither a Twitch sign-in nor a Google sign-in is
  connected.
- A **chat message** is a message from Twitch or YouTube chat; ChatterSyn's own
  status rows are not chat messages.
- The **welcome panel** shows the title "Welcome to ChatterSyn", the buttons
  "Connect Twitch", "Connect YouTube" and "Open a channel…", and the line "Twitch
  chat works without an account."

## Requirements

### Requirement: Welcome panel
While no account is connected, every tab that has received no chat message SHALL
show the welcome panel in its chat area instead of its rows; the rows are kept and
appear when the panel goes away. The panel SHALL go away from every tab when an
account connects, and from one tab when that tab's first chat message arrives.

#### Scenario: PRF-18 first launch
- **WHEN** ChatterSyn starts for the first time, with no settings and no account
- **THEN** the Your Stream tab shows the welcome panel

#### Scenario: PRF-19 an account connects
- **WHEN** the user connects Twitch while the welcome panel shows
- **THEN** the panel disappears from every tab

#### Scenario: PRF-20 a channel without an account
- **WHEN** the user opens a Twitch channel with "Open a channel…" while no account is
  connected, and its first chat message arrives
- **THEN** that tab shows its chat, and the Your Stream tab still shows the panel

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

### Requirement: An empty channel name opens nothing
Pressing OK in the "New Twitch Tab" dialog with the channel name left empty SHALL
open no tab.

#### Scenario: PRF-65 empty channel name
- **WHEN** the user presses OK in "New Twitch Tab" without typing a channel name
- **THEN** no tab opens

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
