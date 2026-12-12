## Why

Setup step 9 has the developer copy the Mac App Store listing from packaging/appstore/
into App Store Connect by hand: a dozen text fields, the categories, the age-rating
questionnaire, three screenshots and App Review Information. The copy has to be redone
whenever the kit changes. The developer already has an App Store Connect API key, and
the repository already talks to that API in CI. One command can make the listing match
the repository.

## What Changes

- A new script, scripts/appstore_listing.py (the listing push), run by hand on the
  developer's Mac with the setup checker's API key options. It previews what differs
  and writes only with `--apply`. It covers English (U.S.): name, subtitle,
  description, keywords, URLs, copyright, categories, the third-party content answer,
  the age-rating answers, the Mac screenshots and App Review Information.
- The private App Review values are asked for on every run without being shown, and
  are never saved or printed. They are the review account, the contact details, the
  YouTube API key and the screen-recording link.
- It writes only while the open version is being prepared or was rejected, and stops
  at App Store Connect's first refusal.
- Setup steps 9 and 14 and the kit's README give the command. App Privacy, the price,
  availability and trader status stay manual.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `app-store`: the listing push (added requirements) and the setup checklist's
  listing step (modified).

## Impact

scripts/ gains appstore_listing.py, which reuses the App Store Connect client in
appstore_ci.py; it gets tests, and docs/app-store-setup.md and
packaging/appstore/README.md change. The app, CI and dependencies stay as they are
(httpx and cryptography are already locked).
