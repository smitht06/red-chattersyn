## ADDED Requirements

### Requirement: Privacy policy covers the App Store version
The site's privacy policy SHALL have a section on the App Store version
(ChatterSyn.app from the Mac App Store), saying that it:
- makes no update check;
- keeps its data in ~/Library/Containers/net.redcyberdragon.ChatterSyn, and removing
  that folder deletes it;
- keeps its sign-ins in its own Keychain entries, net.redcyberdragon.ChatterSyn;
- doesn't use the Google sign-in relay.

The policy's "Last updated" date SHALL be the date of that change.

#### Scenario: MAS-71 App Store section
- **WHEN** someone reads the privacy policy after this change
- **THEN** its App Store section says the App Store version makes no update check,
  names ~/Library/Containers/net.redcyberdragon.ChatterSyn as where its data lives and
  how to remove it, names its own Keychain entries, and says it doesn't use the sign-in
  relay, and the page shows a new "Last updated" date

### Requirement: Ko-fi in the README, site and GitHub
The README and the site's home page SHALL link to https://ko-fi.com/redcyberdragon as
the way to support ChatterSyn. The repository SHALL have a .github/FUNDING.yml naming
the Ko-fi account redcyberdragon, so GitHub shows a Sponsor button.

#### Scenario: MAS-72 README and site
- **WHEN** someone reads the README or the site's home page
- **THEN** they find a link to https://ko-fi.com/redcyberdragon to support ChatterSyn

#### Scenario: MAS-73 GitHub Sponsor button
- **WHEN** someone opens the repository on GitHub
- **THEN** its Sponsor button leads to https://ko-fi.com/redcyberdragon
