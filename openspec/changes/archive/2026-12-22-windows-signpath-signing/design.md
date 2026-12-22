# Design: windows-signpath-signing

## Decision log

<!-- grillspec: depth=standard council=no budget=15 asked=11 -->

Facts (checked 2026-12-22): SignPath Foundation terms (signpath.org/terms): OSI licence
(BSD-3 ✓), built in CI from the public repo on GitHub-hosted runners, "Code signing policy"
on the project's home page (credit line, team roles authors/reviewers/approvers, privacy),
MFA on GitHub + SignPath for every member, product name + version in file metadata, only
binaries built from the project's own source (upstream libraries signed by their owners),
every signing request approved by hand. Action: signpath/github-action-submit-signing-request
v3 (artifact from actions/upload-artifact v4; api-token, organization-id, project-slug,
signing-policy-slug, github-artifact-id; wait-for-completion; output-artifact-directory).
Today: Windows leg builds dist/chattersyn/ (PyInstaller folder, chattersyn.exe has no
version resource), Compress-Archive → chattersyn-X.Y.Z-windows-x86_64.zip; README says
SmartScreen may warn. Site: site/index.html footer links privacy + terms pages.

### Open


### Settled

- [x] D1 What gets signed — **chattersyn.exe only** · accepted · alternatives: exe + unsigned DLLs/pyds (signs third-party code, against SignPath's terms) · reversible: cheap
- [x] D2 Which runs sign — **release tags only** (pushed v* tags, like the macOS Developer ID signing) · accepted · alternatives: every push (an approval per push) · reversible: cheap
- [x] D3 Rollout — **ship the signing step dormant now**: IDs from GitHub repository variables, the API token from a secret; until they are set, tags build unsigned with a CI notice; after approval the developer only sets them · accepted · alternatives: policy page now, CI after approval (two releases, testable at once) · reversible: cheap. Risk: the step is untested until SignPath approves.
- [x] D4 A configured tag whose signing isn't approved in time — **fail the Windows leg** (release, APT and Homebrew then don't run; approve and Re-run failed jobs) · accepted · alternatives: publish that zip unsigned · reversible: cheap
- [x] D5 Approval wait — **60 minutes** per tag · accepted · alternatives: 30 min (timeouts if away), 120 min (leg timeout must grow) · reversible: cheap
- [x] D6 Code signing policy — **own site page (site/code-signing.html) linked from the home page footer** next to Privacy and Terms, plus one README line · accepted · alternatives: a home-page section, README only · reversible: cheap
- [x] D7 Team roles — **say it plainly**: authors = the developer with an AI coding assistant; reviewer and approver = the developer · accepted · alternatives: roles only · reversible: cheap
- [x] D8 chattersyn.exe version data — **ProductName and FileDescription "ChatterSyn", CompanyName "RedCyberDragon", LegalCopyright "Copyright (c) 2026, RedCyberDragon"** (as the LICENSE), version from pyproject · accepted · alternatives: "ChatterSyn contributors" · reversible: cheap
- [x] D9 Proof of signing — **the Windows leg checks the signature right after signing** (Get-AuthenticodeSignature: Valid, signer SignPath Foundation; fails otherwise) **and leaves a ::notice:: saying signed or unsigned**, which watch/verify print · accepted · alternatives: verify downloads the zip and checks; no check · reversible: cheap
- [x] D10 Docs — **a setup doc (docs/windows-signing-setup.md) ships now** (apply, MFA, SignPath project, the secret + variables, approving each release); its last step: update the README and site install notes once a signed release is out; the install notes stay as they are until then · accepted · alternatives: change the notes now (untrue until approval) · reversible: cheap
- [x] D11 Names and partial setup — **secret SIGNPATH_API_TOKEN; repository variables SIGNPATH_ORGANIZATION_ID, SIGNPATH_PROJECT_SLUG, SIGNPATH_SIGNING_POLICY_SLUG; signing turns on only when all four are set; some but not all set fails the tag's Windows leg naming the missing ones** · agent's call
- [x] D12 Version numbers in the exe — **file version is the numeric X.Y.Z.0 (an rc tag drops "rcN"), product version the full version string**; the SignPath action is pinned to a commit SHA like every other action · agent's call
- [x] D13 Release skills — **/release and /prerelease tell the developer to approve the signing request in SignPath while watch runs** (a consequence of D4/D5) · agent's call
- [x] D14 Policy's privacy statement — **"ChatterSyn sends data only as its privacy policy describes", linking it** · accepted · alternatives: list the services inline (must stay in sync with the privacy page) · reversible: cheap
  > the drafted "only to servers you ask for" was untrue: the update check goes to GitHub, the sign-in through the Cloudflare relay
- [x] D15 Spec clarifications from the builder-check — **rc tags sign too (D2's "pushed v* tags"); non-tag runs ignore the settings and leave no notice; the signer check is status Valid + certificate CN exactly "SignPath Foundation"; no notice → watch/verify print no line; a tag's Windows leg gets 120 minutes like macOS; version data in CI and local builds, file version = first three numbers + .0; the skills always print the conditional approval reminder; the action pin gets its own scenario** · agent's call

## Goals / Non-Goals

Goals: chattersyn.exe in Windows releases signed for free by SignPath Foundation, approved
by the developer per release, without unsigned builds slipping out once signing is set
up; everything SignPath's terms ask of the project in place before applying.

Non-goals: signing the DLLs and other files in the zip (D1), signing non-tag builds (D2),
an installer or the Microsoft Store, changing the install notes before a signed release
(D10), any change to the app's behaviour.

## Open questions

None.
