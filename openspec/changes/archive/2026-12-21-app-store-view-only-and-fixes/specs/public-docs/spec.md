## ADDED Requirements

### Requirement: Contact on the website
The website's home page and its privacy page SHALL give the support email,
support@redcyberdragon.net, and a link to the repository's GitHub Issues as the ways to reach the developer, so the App Store
support URL (the website) leads to them.

#### Scenario: AVF-93 contact on the site
- **WHEN** someone opens https://chattersyn.redcyberdragon.net
- **THEN** the page shows support@redcyberdragon.net and a GitHub Issues link

### Requirement: Privacy policy covers chat safety
The site's privacy policy SHALL say that the ignore list and the hidden words stay on the
user's computer, that ignoring a Twitch person blocks them on the user's Twitch account
and that ChatterSyn reads that account's block list, and it SHALL give the support email,
support@redcyberdragon.net, as a contact. Its "Last updated" date SHALL be the date of that change.

#### Scenario: AVF-94 chat safety in the policy
- **WHEN** someone reads the privacy policy after this change
- **THEN** it says the ignore list and hidden words stay on the computer, that ignoring
  someone on Twitch blocks them there and that ChatterSyn reads the Twitch block list,
  gives support@redcyberdragon.net, and shows a new "Last updated" date

## MODIFIED Requirements

### Requirement: Privacy policy covers the App Store version
The site's privacy policy SHALL have a section on the App Store version
(ChatterSyn.app from the Mac App Store), saying that it:
- makes no update check;
- keeps its data in ~/Library/Containers/net.redcyberdragon.ChatterSyn, and removing
  that folder deletes it;
- keeps its sign-ins in its own Keychain entries, net.redcyberdragon.ChatterSyn;
- reads public YouTube chats with its own YouTube Data API key, straight from Google,
  without a Google account, and doesn't use ChatterSyn's Google sign-in or the sign-in
  relay; a sign-in with the user's own Google client goes straight to Google.

The policy's "Last updated" date SHALL be the date of the latest change to it.

#### Scenario: MAS-71 App Store section
- **WHEN** someone reads the privacy policy after this change
- **THEN** its App Store section says the App Store version makes no update check,
  names ~/Library/Containers/net.redcyberdragon.ChatterSyn as where its data lives and
  how to remove it, and names its own Keychain entries; and the page shows a new "Last
  updated" date

#### Scenario: AVF-95 YouTube in the App Store version
- **WHEN** someone reads the App Store section of the privacy policy
- **THEN** it says the App Store version reads public YouTube chats with its own API key
  without a Google account, and doesn't use ChatterSyn's Google sign-in or the sign-in
  relay

### Requirement: Issue forms
New issues SHALL start from one of two forms, with blank issues turned off and a
link to the private report page for security problems: a bug form that requires
the ChatterSyn version, the operating system, the install method (Homebrew, APT,
Flatpak, Windows zip, macOS DMG, Mac App Store, from source) and what happened, and
offers an optional field for the diagnostic log; and a feature form that requires what
the user would like ChatterSyn to do.

#### Scenario: PRF-58 new bug report
- **WHEN** someone starts a new issue and picks the bug form
- **THEN** they must fill in the version, operating system, install method and what
  happened before submitting

#### Scenario: PRF-59 no blank issues
- **WHEN** someone starts a new issue
- **THEN** they can choose the bug form, the feature form or the private report
  link, and no blank issue

#### Scenario: DMG-24 macOS DMG install method
- **WHEN** someone who installed from the DMG fills in the bug form
- **THEN** the install methods offer "macOS DMG" and no longer "macOS zip"

#### Scenario: AVF-96 Mac App Store install method
- **WHEN** someone who installed from the Mac App Store fills in the bug form
- **THEN** the install methods offer "Mac App Store"
