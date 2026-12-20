## Why

The Mac App Store build reached TestFlight without ChatterSyn's built-in Google
sign-in (mac-app-store D19/D20), so App Store users could use YouTube only with their
own API key or Google Cloud project. Before the first App Store submission the built-in
YouTube sign-in should be in that build too. That needs Google to verify the app's
sensitive youtube.force-ssl scope, honest messages about the YouTube quota that every
built-in sign-in shares until Google raises it, and a way for App Review to sign in to
YouTube.

## What Changes

- The App Store build gets the built-in Google client: every Connect YouTube signs in
  right away, as in the other builds, and the App Store YouTube message goes. An own
  Google client and an own API key keep working.
- When the built-in sign-in's shared YouTube quota runs out, each waiting YouTube chat
  gets one row that explains the shared daily limit and its reset time, says an own API
  key or Google client avoids it, and links to Settings → Accounts. The tab status, the
  send toggle's tooltip and the Dashboard say "shared". An own key or own client keeps
  today's texts.
- New developer documents: docs/google-verification.md (the verification checklist,
  starting with the consent screen's publishing status and the Search Console domain;
  the scope justification; the demo-video script) and docs/youtube-quota-extension.md
  (the quota-extension request, updated with the Dashboard's YouTube calls). The
  consent-screen logo, a 120×120 PNG rendered from packaging/icon.svg, joins the
  rendered icons.
- App Store kit and checklist: the description mentions the shared limit instead of
  "coming in an update"; the review notes give a Google demo account, filled in
  privately by the listing push, and keep the review key as the fallback; the first
  Submit for Review waits for Google's verification, the relay rate-limit rule and a
  release with the built-in sign-in.
- The privacy policy's App Store section stops saying that version skips the sign-in
  relay.
- Signing in with an own Google client ends a shared-quota wait at once (D13); tabs
  that keep reading with an own API key get the shared-limit row too (D15).
- Replacing the logo renders the consent-screen PNG and reminds to upload it to Google
  (D16).
- Release order (D2): v0.10.17 is released before this change ships, and the App Store
  version its tag prepares stays unsubmitted. The work stays on a branch and reaches
  main only after v0.10.17 is tagged, because a release squashes every local main
  commit and stages untracked files.

## Capabilities

### New Capabilities

- `google-verification`: the developer documents for Google's verification of the
  built-in sign-in and for the YouTube quota extension.

### Modified Capabilities

- `app-store`: the built-in Google sign-in in the App Store build (replaces the three
  "no built-in sign-in" requirements), the sandbox feature list, the setup checklist's
  App Review and after-approval steps, the install text, the customer description, the
  review notes and the listing push's private answers.
- `first-run`: the welcome panel's "Connect YouTube" signs in in the App Store build
  too.
- `youtube-quota`: "shared" in the quota texts of the built-in sign-in's pool, and the
  shared-limit row.
- `youtube-dashboard`: "shared" in the YouTube section's quota wait and save error.
- `public-docs`: the privacy policy's App Store section.

## Impact

- App: the YouTube sign-in code loses its App Store gate, the App Store YouTube message
  is deleted, and the main window, the Dashboard's YouTube section and their quota texts
  change; the shared-limit row reuses the chat's link rows.
- Kit, scripts and documents: packaging/appstore/listing.toml and review-notes.md, the
  listing push (two more private answers), docs/app-store-setup.md, the two new docs,
  site/privacy.html, and the logo renderer with the new 120×120 PNG. Each gets tests.
- CI, the App Store job and the dependencies stay as they are.
- Outside the repository, the developer works through Google Cloud console, Search
  Console, Cloudflare, Google's quota form and App Store Connect with the documents;
  the change makes none of those changes itself.
- At archive: remove the "App Store YouTube message" term from
  openspec/specs/app-store/spec.md by hand (archive merges requirement blocks only).
