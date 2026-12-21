## Why

The App Store build's first submission waits for Google to verify ChatterSyn's built-in
Google sign-in, and App Review also needs chat-safety features (guideline 1.2) before it
approves a chat app. This change lets the App Store build read public YouTube chats
without that sign-in, adds chat safety to every build, fixes two timers that outlive
their window, and clears the minor issues earlier changes left open, in one release.

## What Changes

- App Store build, YouTube view-only until Google verifies (D2, D8, D24): a built-in
  YouTube Data API key from an App Store-only Google project reads public chats without
  signing in (D3); an own API key replaces it (D7); an own Google client still signs in
  and then pays for every call (D4, D29); Connect YouTube explains this in a box (D9); a
  stored built-in sign-in is forgotten quietly (D10); "Stop Using Own Client" goes back
  (D27). The other builds keep the one-click Google sign-in and get no key.
- App Store pool: its own run-out texts (D23) and a failing-key note.
- CI adds the key from the GitHub secret APPSTORE_YOUTUBE_API_KEY to the App Store build
  only; a run that would upload fails without it, other runs leave a notice (D22, D28).
- App Review: the review notes name a 24/7 live channel, need no Google account or key,
  and point to the chat-safety features (D11, D25); the listing's YouTube lines, the
  shared-limit paragraph and the screenshots match the view-only build (D20); the setup
  checklist drops Google's verification from the first-submission gate and gains the
  Google project, key and quota steps (D3, D23).
- App Store build only: a terms agreement window before the main window opens (D26, D21).
- Chat safety in every build (D5): Ignore and Unignore on the user card and a Safety page
  in Settings (D12, D30); ignoring blocks on Twitch and mirrors Twitch's block list,
  with two new permissions in the Chat level asked on the first Twitch ignore (D16, D18);
  Hidden words (D13); hidden messages stay off chat, the OBS page, the Activity feed and
  highlights but stay in the chat log (D19); Report opens the person's channel page;
  contact details in Settings → About and on the website (D14).
- Timers tied to the main window (D6).
- Deferred minors (D17):
  - bugs users can hit: quitting (a Twitch renewal cut off, the 15-second limit, chat-log
    tail, failing steps), a lost warning box, Settings never freed, a bad client file
    without a box, the stale grant status, YouTube Dashboard saves, timers and stale
    values, EventSub sockets, stacking, highlights and retries, pin icon and banner
    timer, /unpin after a failed lookup, the update check after sleep, an empty
    secrets.json, own messages and quota rows missing from chat logs, the stale send
    tooltip after signing in again during a wait;
  - release and repo safety: certificate downloads retry, temporary keychains always
    deleted, *.p12 and *.provisionprofile git-ignored, an escaped CI error line, the
    listing push's password, progress, reasons and hiding before shortening, What's New
    without other platforms;
  - docs and test gaps: the review notes say why files open read-write, the setup
    checklist's review-account wording, the release skills' Submit for Review reminder,
    the duplicated placeholder lists, a stale docstring, two flaky tests, the test gaps
    the final reviews named, a never-disconnected test lambda, the "Task exception was
    never retrieved" test noise;
  - code structure: three import cycles untangled and main_window.py split, with no
    visible change.
  - Already settled since they were found: the release skills' "~45 min" and "4 assets",
    the manual Homebrew run before a DMG release (v0.10.18 has one), and tasks.md line 320
    of the archived mac-app-store change (archives stay as they are).

## Capabilities

### New Capabilities
- `chat-safety`: ignoring and blocking people, Twitch's block list, hidden words, where
  hidden messages go, reporting and contact details in Settings → About.

### Modified Capabilities
- `app-store`: YouTube without ChatterSyn's sign-in, the Connect YouTube box, forgetting a
  built-in sign-in, the terms agreement, the key's secret, the setup checklist, review
  notes, listing and listing push, What's New, CI error lines, signing files.
- `youtube-quota`: the App Store pool, a failing built-in key, reads without a key,
  quota rows in chat logs, the send tooltip after signing in again.
- `accounts`: block permissions in the Chat level, the block grant, the grant status,
  "Stop Using Own Client", a bad client file.
- `first-run`: Connect YouTube and the YouTube hint in the App Store build.
- `youtube-dashboard`: Connect YouTube in the App Store build; saves, edits, stale values
  and timers.
- `app-lifecycle`: quitting, delayed actions, lost warnings, Settings freed.
- `public-docs`: contact on the website, the privacy policy, the bug form's install
  methods.
- `twitch-eventsub`: switched-off rows, connections, retries, stacking.
- `pinned-messages`: the own message's pin icon, banner timers of closed tabs.
- `twitch-mod-commands`: /unpin after a failed lookup.
- `update-notice`: the daily check after sleep.
- `local-data`: an empty secrets.json, own messages in chat logs.
- `mac-download`: certificate downloads, temporary keychains.

## Impact

The YouTube service and quota pools, the App Store edition (packaging/appstore/, the
build spec, the App Store job), Settings (Accounts, Safety, About), the user cards, the
chat model, the OBS browser source, the Activity feed, Twitch sign-in scopes and Helix
blocks, the dashboard controllers, EventSub, pins, quitting, the listing push, CI
workflow steps, docs/app-store-setup.md, the website, and the release skills. A new
GitHub secret (APPSTORE_YOUTUBE_API_KEY) and a new Google Cloud project, both the
developer's to create.
