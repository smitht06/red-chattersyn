## MODIFIED Requirements

### Requirement: Install text after approval
The README and site text the checklist gives SHALL list the Mac App Store, then the
DMG, then Homebrew, and say to install either the App Store version or
chattersyn.app, not both. Switching SHALL mean `brew uninstall --cask chattersyn`
(Homebrew) or moving chattersyn.app to the Trash (DMG), then signing in again in the
App Store version. The text SHALL have no YouTube note for the App Store version:
YouTube works there as in the other builds.

#### Scenario: MAS-40 install text
- **WHEN** the developer reads the text to add after approval
- **THEN** it lists the Mac App Store first, then the DMG, then Homebrew, says to
  install either the App Store version or chattersyn.app, and gives the switching
  steps for Homebrew and for the DMG

#### Scenario: GSI-7 no YouTube note
- **WHEN** the developer reads the text to add after approval
- **THEN** it doesn't say the YouTube sign-in comes in an update, and gives no YouTube
  step for the App Store version
