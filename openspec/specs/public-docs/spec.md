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
Flatpak, Windows zip, macOS zip, from source) and what happened, and offers an
optional field for the diagnostic log; and a feature form that requires what the
user would like ChatterSyn to do.

#### Scenario: PRF-58 new bug report
- **WHEN** someone starts a new issue and picks the bug form
- **THEN** they must fill in the version, operating system, install method and what
  happened before submitting

#### Scenario: PRF-59 no blank issues
- **WHEN** someone starts a new issue
- **THEN** they can choose the bug form, the feature form or the private report
  link, and no blank issue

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
