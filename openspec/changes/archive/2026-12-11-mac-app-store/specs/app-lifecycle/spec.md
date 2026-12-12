## ADDED Requirements

### Requirement: Quitting waits for the shutdown
Quitting through File → Quit, ⌘Q (Ctrl+Q on Windows and Linux) or the Dock's Quit
SHALL close ChatterSyn's windows and stop its connections the same way as closing the
main window, and only then exit. Quitting SHALL NOT show an error dialog or write to
crash.log.

#### Scenario: MAS-74 quit from the menu
- **WHEN** the user presses ⌘Q while ChatterSyn is connected to Twitch
- **THEN** its windows close, its connections are closed, and it exits without an
  error dialog
