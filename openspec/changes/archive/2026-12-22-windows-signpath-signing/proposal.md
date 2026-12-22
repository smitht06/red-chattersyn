## Why

The Windows download is unsigned, so Windows shows "Unknown publisher" and SmartScreen
warns before ChatterSyn starts. SignPath Foundation signs open-source projects for free,
if the project publishes a code signing policy, puts version data in its executable and
approves every signing by hand.

## What Changes

- chattersyn.exe carries version data (product, company, copyright, version).
- Release tags send chattersyn.exe to SignPath for signing once the developer has set
  the SignPath token and IDs; until then tags build unsigned, with a notice.
- A configured tag waits up to 60 minutes for the developer's approval, checks the
  signature and fails the Windows build if it isn't approved or valid.
- The site gets a Code signing policy page; a setup doc and the release skills cover the
  developer's steps.

## Capabilities

### New Capabilities
- `windows-signing`: version data in chattersyn.exe and its signing through SignPath on release tags.

### Modified Capabilities
- `public-docs`: the Code signing policy page.

## Impact

The Windows leg of .github/workflows/build.yml, chattersyn.spec, the website, the README,
a new docs/windows-signing-setup.md, and the /release and /prerelease skills. No change
to the app's behaviour.
