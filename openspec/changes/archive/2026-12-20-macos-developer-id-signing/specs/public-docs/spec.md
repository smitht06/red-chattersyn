## ADDED Requirements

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

## MODIFIED Requirements

### Requirement: Issue forms
New issues SHALL start from one of two forms, with blank issues turned off and a
link to the private report page for security problems: a bug form that requires
the ChatterSyn version, the operating system, the install method (Homebrew, APT,
Flatpak, Windows zip, macOS DMG, from source) and what happened, and offers an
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

#### Scenario: DMG-24 macOS DMG install method
- **WHEN** someone who installed from the DMG fills in the bug form
- **THEN** the install methods offer "macOS DMG" and no longer "macOS zip"
