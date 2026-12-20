# The Mac App Store kit

This folder holds the App Store build's files and the listing for App Store Connect.
The listing push, `scripts/appstore_listing.py`, enters the listing, the screenshots and
App Review Information for you. App Privacy, the price, availability and trader status
are set by hand. [docs/app-store-setup.md](../../docs/app-store-setup.md) says when:
step 9 for the listing, step 15 for App Review Information.

| File | What it is |
|---|---|
| `ChatterSyn.entitlements` | The sandbox entitlements every App Store build is signed with |
| `rthook_app_store.py` | The PyInstaller runtime hook that turns the App Store build's switch on |
| `listing.toml` | The listing: every value below |
| `review-notes.md` | The notes for App Review, plain text; the listing push fills in its four placeholders |
| `screenshots/` | Three 2880×1800 screenshots, numbered in upload order |

To copy one value from `listing.toml` without its quotes (here the description):

```sh
uv run python -c 'import tomllib; print(tomllib.load(open("packaging/appstore/listing.toml", "rb"))["description"].strip())' | pbcopy
```

## Push the listing

From the repository root, with the App Store Connect API key from setup step 6:

```sh
uv run python scripts/appstore_listing.py \
  --api-key-p8 ~/AppStore/AuthKey_ABC123DEF4.p8 --key-id ABC123DEF4 --issuer-id <Issuer ID>
```

It lists every field that differs from this folder, with its current and its new
value, and writes nothing. Run it again with `--apply` to write them.

It asks for the App Review values without showing them: the Twitch review account, the
contact details, the Google review account's email and password, the YouTube API key
and the recording's link. An empty answer keeps App Store Connect's value. After
`review-notes.md` changes, answer the Google review account's email and password, the
YouTube API key and the recording's link again, or the push can't write the new notes. It writes only English (U.S.), and only while the version is
being prepared or was rejected. It never touches What's New (CI writes that), App
Privacy, the price, availability or trader status.

## Where each value goes

The listing push fills in everything below except App Privacy, the price, availability
and trader status. The tables say where each value lands, for checking it or for
entering it by hand. In [App Store Connect](https://appstoreconnect.apple.com), open
**Apps → ChatterSyn**.

### App Information (sidebar, under General)

| Value | Field |
|---|---|
| `name` | Name |
| `subtitle` | Subtitle |
| `primary_language` | Primary Language |
| `primary_category` | Category → Primary |
| `secondary_category` | Category → Secondary |
| `content_rights` | Content Rights → Edit: answer that the app contains, shows or accesses third-party content, and confirm you have the rights to use it (Twitch's and YouTube's developer terms) |

Age Rating → Edit opens the questionnaire. Answer each question with the value of its
key in `[age_rating]`:

| Value | Question |
|---|---|
| `user_generated_content` | User-Generated Content |
| `messaging_and_chat` | Messaging and Chat |
| `social_media` | Social Media |
| `unrestricted_web_access` | Unrestricted Web Access: links open in the default browser, so No |
| `advertising` | Advertising |
| `profanity_or_crude_humor` | Profanity or Crude Humor |
| `mature_or_suggestive_themes` | Mature or Suggestive Themes |
| `alcohol_tobacco_or_drug_references` | Alcohol, Tobacco, or Drug Use or References |
| `cartoon_or_fantasy_violence` | Cartoon or Fantasy Violence |
| `realistic_violence` | Realistic Violence |
| `every_other_content_question` | Every other question: None, or No where the question is yes or no. Made for Kids stays off |
| `expected_rating` | The rating App Store Connect shows when you finish. If it shows another one, an answer is wrong |

### Pricing and Availability (sidebar)

| Value | Field |
|---|---|
| `price` | Price Schedule → Add Pricing: base country United States, price $0.00 (Free) |
| `availability` | Availability: every country or region, then remove China mainland (which needs an ICP filing) |

### App Privacy (sidebar)

| Value | Field |
|---|---|
| `privacy_policy_url` | Privacy Policy URL |
| `app_privacy` | Data Collection → Get Started: "No, we do not collect data from this app", then Publish |

### The version's page (sidebar, under macOS App)

| Value | Field |
|---|---|
| `screenshots/` | Previews and Screenshots: drag in all three, in their numbered order |
| `description` | Description |
| `keywords` | Keywords |
| `support_url` | Support URL |
| `marketing_url` | Marketing URL |
| `copyright` | Copyright |
| `review-notes.md` | App Review Information → Notes. The listing push puts the recording's link, the Google review account's email and password, and the YouTube API key in place of `<screen recording link>`, `<Google account email>`, `<Google account password>` and `<YouTube API key>`, in App Store Connect only, never in this file (step 15 of the setup checklist) |

CI fills in What's New and attaches the build (see `scripts/appstore_ci.py`).

### Business (top of the page, for the whole account)

| Value | Field |
|---|---|
| `trader` | Agreements → Compliance → Digital Services Act → Complete Compliance Requirements: "This is not a trader account." |

## Checks and limits

`tests/test_appstore_listing.py` checks Apple's limits: name and subtitle 30
characters, keywords 100, description and review notes 4,000, three to ten
screenshots of 2880×1800. It also checks that customer text uses American spelling
and never mentions Ko-fi, that the keywords name no other company or app, and that
the review notes hold no password, API key or token.

To make the screenshots again after a UI change, run the loop in the docstring of
`scripts/screenshot.py`. Look at each one: none may show Settings → About, where the
Ko-fi link is.
