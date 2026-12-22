# public-docs Specification

## Purpose

Defines what the project's public documents tell users and contributors: how to
report a security problem privately, what a bug report asks for, what the privacy
policy covers, and the README and site notes users need before installing.

Terms: the **private report page** is
`https://github.com/smitht06/red-chattersyn/security/advisories/new`.

## Requirements

### Requirement: Private security reports
The repository SHALL have a SECURITY.md that asks people to report security
problems through the private report page and not in a public issue.

#### Scenario: PRF-57 security policy
- **WHEN** someone opens the repository's security policy on GitHub
- **THEN** it links to the private report page and asks them not to open a public
  issue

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

### Requirement: Privacy policy covers this release
The site's privacy policy SHALL describe the OBS browser source (a page served only
to the user's own computer, showing the Stream tab's chat), the daily update check
(GitHub sees the IP address and the app version; Settings → General turns it off),
that Disconnect revokes ChatterSyn's access at Twitch and at Google (Google's
revoke covers every computer), and that security or private matters go through the
private report page; its "Last updated" date SHALL be the date of that change.

#### Scenario: PRF-60 privacy policy
- **WHEN** someone reads the privacy policy after this change
- **THEN** it mentions the OBS browser source, the update check and how to turn it
  off, revoking on Disconnect, and the private report page, with a new date

### Requirement: Notes before installing
The README and the site's home page SHALL say that YouTube features share one daily
Google limit while a higher limit is pending, and that heavy users can use their own
API key or Google app (Settings → Accounts, Advanced setup). The README's "Settings
and files" SHALL name the settings folder on macOS, Windows, Linux and the Flatpak.

#### Scenario: PRF-61 YouTube limit note
- **WHEN** someone reads the README or the site's home page
- **THEN** they find the shared YouTube daily limit and the own-key or own-app way
  around it

#### Scenario: PRF-62 settings folders
- **WHEN** someone reads the README's "Settings and files"
- **THEN** it names the settings folder for macOS, Windows, Linux and the Flatpak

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

### Requirement: Mac download first in the README and site
The macOS part of the README's Install section and of the site's install card SHALL
keep saying it needs Apple silicon and macOS 14.4 or later, then offer the DMG first:
ChatterSyn.dmg from
https://github.com/smitht06/red-chattersyn/releases/latest/download/ChatterSyn.dmg,
opened and chattersyn dragged to Applications; and the Homebrew commands second. The
site SHALL show that link as a "Download for Mac" button. Neither SHALL tell Mac users
how to get past Gatekeeper.

#### Scenario: DMG-22 README
- **WHEN** someone reads the README's Install section
- **THEN** its macOS part says it needs Apple silicon and macOS 14.4 or later, links
  ChatterSyn.dmg from the latest release first, says to drag chattersyn to
  Applications, and gives the Homebrew commands second

#### Scenario: DMG-23 site button
- **WHEN** someone clicks "Download for Mac" on the site after the stable release
  v0.10.18 and the pre-release v0.10.19rc1 are published
- **THEN** they download v0.10.18's ChatterSyn.dmg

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

### Requirement: Code signing policy page
The website SHALL have a page titled "Code signing policy" at /code-signing. It SHALL say
"Free code signing provided by SignPath.io, certificate by SignPath Foundation", and that
only chattersyn.exe in the Windows download is signed, and only for releases built by
GitHub Actions from the public repository.

#### Scenario: WSP-17 page content
- **WHEN** a visitor opens the site's /code-signing page
- **THEN** it shows the heading "Code signing policy", the SignPath credit line and what is signed

### Requirement: Team roles and privacy in the policy
The Code signing policy SHALL give the team roles: authors, the developer, who writes
ChatterSyn with an AI coding assistant; reviewer and approver, the developer, who reviews
every change and approves every signing. It SHALL say "ChatterSyn sends data only as its privacy policy describes", linking the
privacy policy.

#### Scenario: WSP-20 roles and privacy
- **WHEN** a visitor reads the Code signing policy
- **THEN** it names the three roles, says the code is written with an AI coding assistant, and says ChatterSyn sends data only as its privacy policy describes, linking it

### Requirement: Links to the code signing policy
The home page footer SHALL link to the Code signing policy next to the privacy policy and
the terms, and the README SHALL link to it.

#### Scenario: WSP-18 footer link
- **WHEN** a visitor opens the site's home page
- **THEN** its footer links to "Code signing policy" next to "Privacy policy" and "Terms of use"

#### Scenario: WSP-19 README link
- **WHEN** a reader opens the README
- **THEN** it links to the site's Code signing policy page
