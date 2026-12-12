# Design: appstore-listing-push

## Decision log

<!-- grillspec: depth=quick council=no budget=5 asked=5 -->

### Open

### Settled

- [x] D1 What the script pushes — **everything in packaging/appstore/ that the App Store Connect API accepts: name, subtitle, description, keywords, support, marketing and privacy policy URLs, copyright, primary and secondary category, the third-party content answer, the age-rating answers, the 3 screenshots and App Review Information (notes, review account, contact); set once by hand: App Privacy (no API), price, availability, trader status** · accepted · alternatives: text only (smaller script; screenshots and age rating stay manual) · reversible: cheap
- [x] D2 App Review's private values — **the YouTube API key and screen-recording link in the review notes, the Twitch review account's user name and password, and the contact name, phone and email are asked for on every run without showing what is typed; they go only to App Store Connect and are never saved or printed; an empty answer keeps App Store Connect's current value** · accepted · alternatives: App Review Information left by hand · reversible: cheap
- [x] D3 Safety — **by default the script lists every field it would change (old → new) and writes nothing; `--apply` writes; it writes to the App Store version open for editing (the one CI prepares) and stops with a message while that version is waiting for review, in review or approved (CI's prepare-version rule)** · accepted · alternatives: write at once · reversible: cheap
- [x] D4 Screenshots — **the Mac screenshot set is replaced only when it differs from the kit's files (compared by content), in the kit's order; an unchanged set is not uploaded again** · accepted · alternatives: upload on every run (slower; a failed run more easily leaves a half-replaced set) · reversible: cheap
- [x] D5 Where it runs — **only on the developer's Mac, by hand, with the same key files and options as scripts/appstore_check.py; CI keeps updating only What's New on release tags** · accepted · alternatives: also in CI on stable tags (keeps the listing in sync, but undoes edits made in App Store Connect) · reversible: cheap
- [x] D6 Internals — **a new scripts/appstore_listing.py reusing the App Store Connect client in scripts/appstore_ci.py; English (U.S.) only (mac-app-store D33); the kit's readable answers are translated to the API's values in the script; an API refusal prints Apple's message and stops with a non-zero exit; the review notes are written only when both of their values (YouTube API key, screen-recording link) get an answer, otherwise App Store Connect's notes stay as they are; docs/app-store-setup.md step 9 and packaging/appstore/README.md point at the script** · agent's call (follows from D1–D5; no other effect on what the developer sees) · reversible: cheap
- [x] D7 Setup step 14 — **docs/app-store-setup.md step 14 (Fill in App Review Information) says to run the listing push again once the review account, the YouTube API key and the recording exist (steps 11–13 come after step 9), instead of typing them in by hand; they still go only into App Review Information, so the living "Setup checklist for App Review" requirement holds unchanged** · agent's call (docs wording that follows from D1, D2 and D6) · reversible: cheap

## Goals / Non-Goals

### Goals

- One command on the developer's Mac makes the English (U.S.) App Store listing match
  packaging/appstore/, and can be re-run whenever the kit changes.
- Safe by default: a preview first, writes only with `--apply`, and only to a version
  App Review isn't looking at.
- The private App Review values never reach the repository, a file or the output.

### Non-Goals

- Running in CI, or on release tags (D5): CI keeps writing only What's New.
- App Privacy (no API), the price, availability and trader status: set once by hand (D1).
- Other languages (D6; mac-app-store D33 keeps English (U.S.) only).
- Submitting the version for review, or touching TestFlight.

## Open questions

None.
