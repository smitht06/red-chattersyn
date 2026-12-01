## Why

ChatterSyn is about to be announced publicly. The 2026-11-29 audit found what a
stranger meets first: a 15-permission Twitch consent screen even for viewers, an
error as the first thing on screen, no way to hear about new versions on Windows,
Flatpak and source installs, builds without licence notices, no private channel
for security reports, a dialog storm from one repeating error, and several rough
edges (dead www. links, titles shown as HTML, an unredacted crash.log, two copies
fighting over settings, Disconnect that leaves access granted).

## What Changes

- Twitch sign-in offers three permission levels (Chat / Chat + moderate / Chat +
  moderate + my channel); a command that needs more offers a one-click "Grant
  permission". Existing sign-ins keep what they granted.
- Disconnect revokes the sign-in at Twitch and at Google.
- First launch shows a welcome panel instead of a YouTube error.
- A daily update check shows a quiet, dismissible status-bar notice when a newer
  version exists (off switch in Settings, never in demo mode).
- A second launch brings the running window forward; at most one error dialog per
  session; background jobs are kept until they finish or ChatterSyn quits.
- Every build ships licence notices, linked from Settings → About; the Linux
  metadata lists the current version; Homebrew's zap removes every folder.
- Links: www. links work, trailing punctuation is left out, YouTube links are
  clickable; stream titles show as written; crash.log is redacted; icon-only
  buttons get screen-reader names.
- Docs: SECURITY.md with private reporting, issue forms, an updated privacy policy,
  a note about the shared YouTube daily limit, settings folders for every OS.
- Tooling: the pytest-asyncio loop-scope warning is fixed.

## Capabilities

### New Capabilities
- `accounts`: Twitch permission levels at sign-in, granting a missing permission
  later, and what Disconnect revokes.
- `first-run`: what a new user sees before connecting an account.
- `update-notice`: the daily check for a newer ChatterSyn and its notice.
- `app-lifecycle`: a second launch, unhandled errors and background jobs.
- `chat-display`: links in messages and stream titles in the tab header.
- `accessibility`: names for icon-only buttons.
- `distribution`: licence notices, Linux metadata and Homebrew uninstall.
- `public-docs`: security reporting, issue forms, privacy policy and README notes.

### Modified Capabilities
- `twitch-mod-commands`: a missing permission offers a one-click grant; sign-in
  asks for the chosen level; /unpin's missing-permission row.
- `twitch-usercard`: the follow permission is requested at the moderate levels.
- `local-data`: crash details are redacted.

## Impact

Twitch and Google sign-in (scope levels, revoke), Settings (chooser, Disconnect
note, update switch, About link), the main window (welcome panel, grant rows,
update notice), app start-up (single instance, error dialogs, crash redaction),
message links and the tab header, packaging (PyInstaller spec, .deb, Flatpak,
cask, AppStream metainfo, release tooling), site/privacy.html, README, SECURITY.md,
.github/ISSUE_TEMPLATE, pyproject's pytest options. New network requests: GitHub's
release list (daily, can be turned off) and the two revoke endpoints. No new
runtime dependency.
