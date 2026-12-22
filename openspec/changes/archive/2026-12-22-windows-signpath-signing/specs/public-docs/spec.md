## ADDED Requirements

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
