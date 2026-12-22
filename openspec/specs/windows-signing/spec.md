# windows-signing Specification

## Purpose

Lets Windows show who published ChatterSyn: version data in chattersyn.exe and, on release
tags, a signature from SignPath Foundation that the developer approves for each release.

## Requirements

### Requirement: Version data in chattersyn.exe
Every Windows build's chattersyn.exe, from CI or a local scripts/build.py build, SHALL
carry version data: product name and file description "ChatterSyn", company
"RedCyberDragon", copyright "Copyright (c) 2026, RedCyberDragon", product version the full
ChatterSyn version, and file version the version's first three numbers followed by .0
(any rc, dev or post suffix dropped).

#### Scenario: WSP-1 file properties
- **WHEN** a user opens chattersyn.exe's Properties → Details from a 0.10.23 build
- **THEN** it shows product name ChatterSyn, file description ChatterSyn, company RedCyberDragon, copyright "Copyright (c) 2026, RedCyberDragon", product version 0.10.23 and file version 0.10.23.0

#### Scenario: WSP-2 release candidate
- **WHEN** the build is for version 0.10.23rc1
- **THEN** the product version is 0.10.23rc1 and the file version is 0.10.23.0

### Requirement: Signing on release tags
Every pushed v* tag's Windows build, release candidates included, SHALL send
chattersyn.exe to SignPath for signing when the secret SIGNPATH_API_TOKEN and the repository variables SIGNPATH_ORGANIZATION_ID,
SIGNPATH_PROJECT_SLUG and SIGNPATH_SIGNING_POLICY_SLUG are all set, and put the signed
chattersyn.exe in the release's Windows zip. Only chattersyn.exe SHALL be signed. Other
runs SHALL NOT send anything to SignPath, whatever is set, and leave no signing notice.

#### Scenario: WSP-3 configured tag
- **WHEN** a release tag is pushed with all four set and the developer approves the signing request
- **THEN** the release's Windows zip holds chattersyn.exe signed by SignPath Foundation

#### Scenario: WSP-4 only the exe
- **WHEN** a configured tag's Windows zip is built
- **THEN** every file in it other than chattersyn.exe is byte-identical to the one built earlier in the same run, before signing

#### Scenario: WSP-5 not a tag
- **WHEN** a push to main or a manual run builds the Windows zip
- **THEN** nothing is sent to SignPath, no approval is asked for, no signing notice is left and chattersyn.exe is unsigned, even with some or all of the four set

#### Scenario: WSP-6 nothing set
- **WHEN** a release tag is pushed with none of the four set
- **THEN** the Windows zip is built unsigned, the Windows build leaves the notice "Windows signing: unsigned (SignPath not set up)", and the release publishes as before

#### Scenario: WSP-7 partly set
- **WHEN** a release tag is pushed with some but not all of the four set
- **THEN** the Windows build fails with an error naming the missing ones, and the release, APT and Homebrew jobs don't run

### Requirement: Pinned SignPath action
The workflow SHALL name the SignPath action by a full commit SHA, like every other action.

#### Scenario: WSP-21 pinned action
- **WHEN** a reader looks at the Windows signing step in the workflow
- **THEN** the SignPath action is named by a 40-character commit SHA

### Requirement: Approval within 60 minutes
A configured tag's Windows build SHALL wait up to 60 minutes for the developer to approve
the signing request in SignPath, and SHALL fail if it isn't approved and signed by then.
A tag's Windows build SHALL have 120 minutes in all, as the macOS build has.

#### Scenario: WSP-8 approved in time
- **WHEN** the developer approves the signing request 20 minutes after it is sent
- **THEN** the Windows build continues with the signed chattersyn.exe

#### Scenario: WSP-9 not approved
- **WHEN** the signing request is neither approved nor signed within 60 minutes, or is denied
- **THEN** the Windows build fails, and the release, APT and Homebrew jobs don't run

#### Scenario: WSP-10 re-run after a timeout
- **WHEN** the developer re-runs the failed jobs and approves the new signing request in time
- **THEN** the release publishes with the signed chattersyn.exe

### Requirement: Signature check and notice
After signing, the Windows build SHALL check that chattersyn.exe's signature status is
Valid and its signer certificate's common name is exactly "SignPath Foundation", fail if not, and leave the notice "Windows signing:
signed by SignPath Foundation" when it is.

#### Scenario: WSP-11 valid signature
- **WHEN** the signed chattersyn.exe has a valid signature from SignPath Foundation
- **THEN** the Windows build leaves the notice "Windows signing: signed by SignPath Foundation" and continues

#### Scenario: WSP-12 bad signature
- **WHEN** the returned chattersyn.exe has no valid signature, or another signer
- **THEN** the Windows build fails and names the signature status it found

#### Scenario: WSP-13 watch and verify
- **WHEN** the developer runs release_tools watch or verify for a tag
- **THEN** the Windows signing notice is printed under the Windows build's line

#### Scenario: WSP-22 no notice
- **WHEN** a tag's run has no Windows signing notice (a tag from before this change, or a Windows build that failed before signing)
- **THEN** watch and verify print no signing line for it

### Requirement: Setup document
A setup document docs/windows-signing-setup.md SHALL give the developer's steps, in this
order: turning on multi-factor authentication for GitHub and SignPath, applying to
SignPath Foundation, setting up the SignPath project, setting the secret and the three
variables, approving each release's signing request, and updating the README's and the
site's Windows install notes after the first signed release.

#### Scenario: WSP-14 setup document
- **WHEN** the developer opens docs/windows-signing-setup.md
- **THEN** it has the steps in that order, with the secret and variable names exactly as above

### Requirement: Release skills ask for the approval
The /release and /prerelease skills SHALL tell the developer, every time they start
watching a tag, that if Windows signing is set up they must approve the SignPath signing
request within 60 minutes (the skills can't read whether it is set up).

#### Scenario: WSP-15 release skills
- **WHEN** /release or /prerelease starts watching a tag's CI run
- **THEN** it says: if Windows signing is set up, approve the SignPath signing request within 60 minutes

### Requirement: Install notes unchanged until signed
The README's and the site's Windows install notes SHALL stay as they are in this change.

#### Scenario: WSP-16 install notes unchanged
- **WHEN** this change ships
- **THEN** the README's and the site's Windows install notes still say SmartScreen may warn, as before
