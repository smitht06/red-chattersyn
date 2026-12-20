## MODIFIED Requirements

### Requirement: Privacy policy covers the App Store version
The site's privacy policy SHALL have a section on the App Store version
(ChatterSyn.app from the Mac App Store), saying that it:
- makes no update check;
- keeps its data in ~/Library/Containers/net.redcyberdragon.ChatterSyn, and removing
  that folder deletes it;
- keeps its sign-ins in its own Keychain entries, net.redcyberdragon.ChatterSyn.

Nothing in the policy SHALL say the App Store version skips the Google sign-in relay:
its built-in Google sign-in uses the relay as in the other builds. The policy's "Last
updated" date SHALL be the date of the latest change to it.

#### Scenario: MAS-71 App Store section
- **WHEN** someone reads the privacy policy after this change
- **THEN** its App Store section says the App Store version makes no update check,
  names ~/Library/Containers/net.redcyberdragon.ChatterSyn as where its data lives and
  how to remove it, and names its own Keychain entries; nothing in the policy says the App
  Store version skips the sign-in relay; and the page shows a new "Last updated" date
