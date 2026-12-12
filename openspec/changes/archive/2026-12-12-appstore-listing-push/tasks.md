# appstore-listing-push — plan

## Goal

One command on the developer's Mac makes the English (U.S.) Mac App Store listing in
App Store Connect match packaging/appstore/. It previews by default and writes with
`--apply`.

## Architecture

A new scripts/appstore_listing.py holds the listing push. `ListingConnect` subclasses
`appstore_ci.AppStoreConnect`, reusing its ES256 token, `_call` and errors, and adds the
listing's reads and writes. `run()` works in this order:
1. finds the open version and stops unless it's editable;
2. asks for the private App Review values;
3. reads a `Snapshot` of App Store Connect;
4. turns the differences from the kit (`load_kit`) into `Change`s;
5. prints them (preview), or writes them per target in a fixed order and stops at the
   first refusal.

Tests drive `main()` against `FakeConnect`, an in-memory App Store Connect behind
`httpx.MockTransport` that answers in Apple's JSON:API shapes (OpenAPI 4.6.1). Every
test runs the real client.

Not provable offline, so first seen at the developer's first live run (a refusal prints
Apple's message, ALP-18):
- the category ids;
- INFREQUENT_OR_MILD for the five named questions;
- follow-up questions such as socialMediaAgeRestricted answered No.

**Spec:** openspec/changes/appstore-listing-push/specs/app-store/spec.md; decisions in
openspec/changes/appstore-listing-push/design.md.

## Global Constraints

- No password, API key or token SHALL be stored in the repository. App Review
  credentials live only in App Store Connect. The listing push never writes the
  private App Review values to a file and never prints them (ALP-9).
- English (U.S.) (`en-US`) only. The listing push never submits a version for review.
  CI and .github/workflows/build.yml stay unchanged.
- Commit or push only when the user explicitly asks. Never add a Co-Authored-By
  trailer (CLAUDE.md).
- A task is done only when `QT_QPA_PLATFORM=offscreen env -u VIRTUAL_ENV uv run pytest -q`
  and `env -u VIRTUAL_ENV uv run ruff check src/ tests/ scripts/` pass. No test touches
  the network: every HTTP request goes through `httpx.MockTransport`.
- Each new test names the scenario it pins in its docstring (`"""ALP-3."""`).
- No new dependency (httpx, cryptography and difflib are already available).

## Review Focus

1. App Store Connect may answer a version without review details with HTTP 404 or with
   `"data": null`. Both mean "create one" (task 1.3 pins both).
2. App Store Connect may hand text back with "\r\n" line ends or without the kit's
   trailing newline. That still counts as up to date (task 1.1 pins it).
3. An empty private answer is never sent, not even as "", which would clear App Store
   Connect's value (task 1.3: no request body carries `contactPhone`).
4. Apple splits a screenshot upload into parts. Each part gets exactly
   `bytes[offset:offset + length]`, without the API's Authorization header (task 1.4
   pins it with two parts per file).
5. A screenshot Apple fails to process (`FAILED`) is a refusal. The run names the file
   and Apple's error, and exits non-zero (task 1.4 pins it).

## 1. The listing push

- [x] 1.1 Preview of the listing fields — verify: QT_QPA_PLATFORM=offscreen env -u VIRTUAL_ENV uv run pytest -q tests/test_appstore_listing_push.py passes

Covers: ALP-1, ALP-3, ALP-4, ALP-13, ALP-14 · Test: scenario-first

Files: create scripts/appstore_listing.py; test tests/test_appstore_listing_push.py

Interfaces:
- Consumes: `AppStoreConnect`, `AppStoreConnectError`, `Version`, `EDITABLE` and
  `RELEASED` from appstore_ci; `BUNDLE_ID` from appstore_bundle.
- Produces in scripts/appstore_listing.py:
  - `KIT` (repo/packaging/appstore) and `LOCALE = "en-US"`.
  - `Kit` (frozen) holds:
    - API-named dicts: `app`, `categories`, `info_localization`, `age_rating`,
      `version`, `version_localization`;
    - `notes: str`;
    - `screenshots: tuple[Path, ...]`.
  - `load_kit(folder: Path = KIT) -> Kit`.
  - `Resource(type: str, id: str, attributes: dict)` (frozen).
  - `Snapshot` (frozen) holds:
    - the Resources `app`, `info`, `info_localization`, `age_rating`, `version` and
      `version_localization`;
    - `categories: dict[str, str | None]`.
  - `Change(target: Resource, key: str, label: str, old, new, private: bool = False, relationship: bool = False)`.
  - `ListingConnect(AppStoreConnect)` with `snapshot(app_id: str, version_id: str) -> Snapshot`.
  - `changes(kit: Kit, snapshot: Snapshot) -> list[Change]`.
  - `describe(change: Change) -> list[str]`.
  - `run(store, kit: Kit, *, apply: bool, getpass, out, sleep) -> int`.
  - `main(argv=None, getpass=getpass.getpass, out=print, client: httpx.Client | None = None, sleep=time.sleep) -> int`.

1. Write the tests and run them. Expected: FAIL (ModuleNotFoundError: appstore_listing).
   - **Fixtures:**
     - `api_key`: a P-256 PEM in tmp `AuthKey_KEY123.p8`.
     - `kit`: a tmp copy of packaging/appstore whose screenshots/ holds three small,
       distinct `1-chat.png`, `2-dashboard.png` and `3-tabs.png`.
     - `fake`: a `FakeConnect` starting with:
       - app `app1` (bundleId net.redcyberdragon.ChatterSyn);
       - version `v1` "1.0" in PREPARE_FOR_SUBMISSION;
       - appInfo `info1` in state PREPARE_FOR_SUBMISSION;
       - en-US appInfoLocalization `infoloc1`, with name "ChatterSyn";
       - ageRatingDeclaration `age1`, every attribute null;
       - en-US appStoreVersionLocalization `loc1`, every field empty;
       - no review details and no screenshot set.
   - **Helper:** `push(fake, kit, *args, answers=())` calls `main()` with:
     - `--api-key-p8`, `--key-id KEY123` and `--issuer-id issuer-uuid`;
     - `--kit` set to the kit copy;
     - the fake's client, and getpass answering from `answers` (then "");
     - `out=lines.append` and a no-op `sleep`.

     It returns (exit code, lines).
   - **Tests:**
     - `test_key_options_read_the_listing` (ALP-1): the Bearer JWT has header kid
       KEY123 and payload iss issuer-uuid, and the output starts with the preview
       header.
     - `test_preview_lists_a_difference_and_writes_nothing` (ALP-3): with fake subtitle
       "Old subtitle", one line reads
       `subtitle: "Old subtitle" → "Twitch and YouTube chat in one"`. No PATCH, POST or
       DELETE is sent, and the fake still has "Old subtitle".
     - `test_up_to_date` (ALP-4): with the fake filled from `load_kit(kit)`'s values,
       the output is exactly `["The listing is up to date."]` and the exit code is 0.
     - `test_text_compared_without_line_end_noise`: the description is stored with
       "\r\n" and no trailing newline. The output is still up to date.
     - `test_version_with_app_review_stops` (ALP-13) runs for WAITING_FOR_REVIEW,
       IN_REVIEW, PENDING_DEVELOPER_RELEASE and an unknown "NEW_APPLE_STATE", each with
       and without `--apply`. Each run exits 1, prints
       `The listing can't change while version 1.0 is waiting for review.` (for that
       state), and sends no write.
     - `test_no_open_version_stops` (ALP-14): with only a READY_FOR_DISTRIBUTION
       version, the run exits 1, sends no write and prints
       `No version is open in App Store Connect: a new version must exist first (the next stable tag creates one).`
     - `test_kit_values`:
       - categories are SOCIAL_NETWORKING and ENTERTAINMENT;
       - contentRightsDeclaration is USES_THIRD_PARTY_CONTENT;
       - profanityOrCrudeHumor is INFREQUENT_OR_MILD; userGeneratedContent is True;
         socialMedia and gambling are False; contests is NONE; kidsAgeBand is None;
       - no ageRatingOverrideV2 key;
       - the description is stripped;
       - an answer "Maybe" raises ValueError naming its key, and so do notes without
         `<YouTube API key>`.
2. Implement `load_kit`:
   - **Text fields:**
     - `name`, `subtitle`, `privacy_policy_url` → `info_localization` name, subtitle,
       privacyPolicyUrl;
     - `description` (stripped), `keywords`, `support_url`, `marketing_url` →
       `version_localization` description, keywords, supportUrl, marketingUrl;
     - `copyright` → `version`.
   - **Third-party content:** `content_rights` starting with "Yes" →
     `app.contentRightsDeclaration` USES_THIRD_PARTY_CONTENT; starting with "No" →
     DOES_NOT_USE_THIRD_PARTY_CONTENT.
   - **Categories:** `categories` primaryCategory and secondaryCategory. The id is the
     name upper-cased, with "&" → "AND" and runs of other non-letters → "_".
   - **Notes and screenshots:**
     - `notes`: review-notes.md, stripped. It must hold `<screen recording link>` and
       `<YouTube API key>`, or ValueError.
     - `screenshots`: screenshots/*.png in name order.
2a. Map the age rating:
   - **The questions:**
     - `YES_NO_QUESTIONS`: advertising, ageAssurance, datingAndRelationships, gambling,
       healthOrWellnessTopics, lootBox, messagingAndChat, parentalControls,
       sharedLocation, socialMedia, socialMediaAgeRestricted, unrestrictedWebAccess,
       userGeneratedContent.
     - `LEVEL_QUESTIONS`: alcoholTobaccoOrDrugUseOrReferences, contests,
       gamblingSimulated, gunsOrOtherWeapons, horrorOrFearThemes,
       matureOrSuggestiveThemes, medicalOrTreatmentInformation, profanityOrCrudeHumor,
       sexualContentGraphicAndNudity, sexualContentOrNudity, violenceCartoonOrFantasy,
       violenceRealistic, violenceRealisticProlongedGraphicOrSadistic.
   - **Kit keys:** a question's key is its name in snake_case, except
     `alcohol_tobacco_or_drug_references`, `cartoon_or_fantasy_violence` and
     `realistic_violence`. A question the kit doesn't name gets False or "NONE".
     `kidsAgeBand` is None. `every_other_content_question` and `expected_rating` aren't
     sent. The overrides, the GRAC number and developerAgeRatingInfoUrl are never sent.
   - **Answers:**
     - Yes/No → True/False;
     - None → NONE, Infrequent/Mild → INFREQUENT_OR_MILD, Frequent/Intense →
       FREQUENT_OR_INTENSE, Infrequent → INFREQUENT, Frequent → FREQUENT;
     - another key or answer → ValueError naming the key.
3. Implement `ListingConnect.snapshot` with these reads:
   - GET `/v1/apps/{app}`.
   - GET `/v1/apps/{app}/appInfos?include=primaryCategory,secondaryCategory`. Take the
     first info whose `state` is neither READY_FOR_DISTRIBUTION nor
     REPLACED_WITH_NEW_INFO. A category id comes from `relationships.<name>.data.id`,
     or is None.
   - GET `/v1/appInfos/{info}/appInfoLocalizations` and
     `/v1/appStoreVersions/{version}/appStoreVersionLocalizations`: keep the item whose
     `locale` is en-US. If there is none, raise
     `AppStoreConnectError(None, "… has no English (U.S.) localization")`.
   - GET `/v1/appInfos/{info}/ageRatingDeclaration` and `/v1/appStoreVersions/{version}`.
4. Implement `changes` and `describe`:
   - **Order:** app, categories (target `info`, `relationship=True`),
     info_localization, age_rating, version, version_localization.
   - **When a field differs:** strings and None compare after "\r\n" → "\n" and
     strip, with None equal to "". Anything else compares with `==`, so a None question
     differs from False and from "NONE".
   - **Labels:** name, subtitle, privacy policy URL, description, keywords, support URL,
     marketing URL, copyright, primary category, secondary category, third-party
     content, and `age rating: <attribute>`.
   - **Lines:** `label: "old" → "new"`.
     - None and "" show as (empty), True/False as Yes/No, and the level values as the
       kit writes them.
     - A value with a newline gets the label line plus
       `difflib.unified_diff(..., "current", "new", n=1, lineterm="")`.
     - A `private` change shows as `label: will change`.
5. Implement `run` for the preview:
   - **No app:** `App Store Connect has no app with bundle ID net.redcyberdragon.ChatterSyn: create the app record first`, exit 1.
   - **Open version:** the first version not in RELEASED. With none, print the ALP-14
     line. With one outside EDITABLE, print the ALP-13 line, with the state lower-cased
     and "_" → " ". Either way exit 1.
   - **Snapshot and changes:** with no changes, print `The listing is up to date.`
     Otherwise print
     `Fields that differ from packaging/appstore/ (nothing written; run again with --apply to write them):`,
     then every `describe` line. Exit 0.
   - **Errors:** an AppStoreConnectError prints its text and exits 1.
5a. Implement `main`:
   - **Options:** `--api-key-p8` (Path), `--key-id` and `--issuer-id` (all required),
     `--apply`, and `--kit` (Path, default `KIT`).
   - **Errors:** an unreadable key file prints `can't read <path>` and exits 1. A
     ValueError from `ListingConnect` prints
     `<file name> isn't an App Store Connect API key` and exits 1.
6. Run the file's tests. Expected: PASS. Then run the full suite and ruff. Expected:
   PASS.

- [x] 1.2 Writing with --apply — verify: QT_QPA_PLATFORM=offscreen env -u VIRTUAL_ENV uv run pytest -q tests/test_appstore_listing_push.py passes

Covers: ALP-5, ALP-6, ALP-18 · Test: scenario-first

Files: modify scripts/appstore_listing.py; test tests/test_appstore_listing_push.py

Interfaces:
- Consumes: `Change`, `Snapshot`, `run`, `FakeConnect` (1.1).
- Produces: `ListingConnect.write(target: Resource, attributes: dict, relationships: dict) -> None`.

1. Write the tests and run them. Expected: FAIL (`--apply` writes nothing yet).
   - `test_first_push_fills_the_listing` (ALP-5): `--apply` on the empty fake exits 0.
     - The fake then holds:
       - the kit's name, subtitle, privacyPolicyUrl, description, keywords, supportUrl,
         marketingUrl and copyright;
       - SOCIAL_NETWORKING and ENTERTAINMENT, and USES_THIRD_PARTY_CONTENT;
       - every age-rating answer from `load_kit`.
     - A next run without `--apply` prints `The listing is up to date.`
   - `test_rest_left_alone` (ALP-6):
     - **Setup:** the fake also holds whatsNew "Old notes" on `loc1`, a fr-FR version
       localization with description "Bonjour", and ageRatingOverrideV2 "NONE".
     - **Check:** after `--apply` all three are unchanged. Every write goes to one of
       apps/app1, appInfos/info1, appInfoLocalizations/infoloc1,
       ageRatingDeclarations/age1, appStoreVersions/v1 or
       appStoreVersionLocalizations/loc1, and no body carries whatsNew.
   - `test_refusal_stops` (ALP-18):
     - **Setup:** the fake answers 409 "The subtitle is too long." to an
       appInfoLocalizations PATCH that holds subtitle.
     - **Check:** the run exits 1, prints that text, and sends no write after the
       refused one. The next preview lists name, subtitle, privacy policy URL and every
       field after them, but not the third-party content or the categories.
2. Implement `write`: PATCH `/v1/{type}/{id}` with
   `{"data": {"type", "id", "attributes"?, "relationships"?}}`, leaving out an empty
   section. A relationship is `{"<name>": {"data": {"type": "appCategories", "id": <id>}}}`.
3. In `run` with `apply`, group consecutive changes with the same target and write each
   group once, in order. After each write, print its changes' `describe` lines. At the
   end, print `Wrote <n> changes.` and exit 0. An AppStoreConnectError prints its text
   and exits 1, with nothing written after it.
4. Run the file's tests, the full suite and ruff. Expected: PASS.

- [x] 1.3 Private App Review values and the review notes — verify: QT_QPA_PLATFORM=offscreen env -u VIRTUAL_ENV uv run pytest -q tests/test_appstore_listing_push.py passes

Covers: ALP-7, ALP-8, ALP-9, ALP-10, ALP-11, ALP-12, ALP-20, ALP-21 · Test: scenario-first

Files: modify scripts/appstore_listing.py; test tests/test_appstore_listing_push.py

Interfaces:
- Consumes: `changes`, `run`, `write` (1.1, 1.2).
- Produces:
  - `PRIVATE`, the (key, label) pairs in asking order:
    - demoAccountName "review account user name";
    - demoAccountPassword "review account password";
    - contactFirstName "contact first name"; contactLastName "contact last name";
    - contactPhone "contact phone"; contactEmail "contact email";
    - youtube_key "YouTube API key for the review notes";
    - recording_link "screen recording link for the review notes".
  - `ask_private(getpass) -> dict[str, str]`.
  - `hide(text: str, private: dict[str, str]) -> str`.
  - `Snapshot.review: Resource | None = None`.
  - `changes(kit, snapshot, private: dict[str, str] | None = None)`.
  - `ListingConnect.create_review_detail(version_id: str, attributes: dict) -> None`.

1. Write the tests and run them. Expected: FAIL (no prompts yet).
   - `test_answers_are_hidden` (ALP-7):
     - **Setup:** password "s3cret-pass"; the fake's current password is "old".
     - **Check:** getpass gets 8 prompts in `PRIVATE` order. The preview and the
       `--apply` output both say `review account password: will change`, and
       "s3cret-pass" appears in neither.
   - `test_empty_keeps_current` (ALP-8): the fake's contactPhone is "+1 555 0100". Only
     the email is answered. After `--apply` the phone is unchanged and no request body
     carries `contactPhone`.
   - `test_sign_in_required` (ALP-20): the fake has no review details (404). Name and
     password are answered. `--apply` POSTs them with `demoAccountRequired: true` and
     the open version as `appStoreVersion`.
   - `test_missing_review_detail_as_null`: the same, but GET answers `"data": null`.
   - `test_private_values_go_nowhere_else` (ALP-9):
     - **Setup:** all 8 answers, `--apply`, run from a tmp working folder.
     - **Check:** the output contains none of them. The working folder and the kit copy
       hold the same files before and after. Only `/v1/appStoreReviewDetails` requests
       carry them.
   - `test_refusal_message_hides_values` (ALP-10): the fake refuses the review write
     with "contactEmail 'dev@example.com' is not valid". The output reads
     `contactEmail '<hidden>' is not valid` and the exit code is 1.
   - `test_notes_filled_in` (ALP-11): link and key are answered. After `--apply` the
     notes are the kit's notes with `<screen recording link>` and `<YouTube API key>`
     replaced. The preview says `review notes: will change` and shows no note text.
   - `test_notes_kept_without_key` (ALP-12): only the link is answered. The notes stay
     as they are, and no `review notes` line appears.
2. Implement `ask_private`:
   - one getpass per `PRIVATE` entry, in order, with the prompt
     `<label> (not shown; empty keeps App Store Connect's): `;
   - answers are stripped.
2a. Implement `hide`: replace every non-empty value with `<hidden>`, longest first.
3. Read `Snapshot.review` with GET `/v1/appStoreVersions/{version}/appStoreReviewDetail`.
   HTTP 404, or `"data": null`, gives None.
4. Extend `changes`, after version_localization. The target is `snapshot.review`, or
   `Resource("appStoreReviewDetails", "", {})` meaning create.
   - **Account and contact:** each non-empty answer among the first six keys that
     differs from the current value is a `private` change.
   - **Sign-in required:** a given account name or password, with demoAccountRequired
     not True, adds a change of demoAccountRequired to True, labelled "Sign-in required".
   - **Notes:** only with both youtube_key and recording_link, the kit's notes with both
     placeholders replaced. If they differ, it's a `private` change labelled "review
     notes".
5. Implement `create_review_detail`: POST `/v1/appStoreReviewDetails` with the attributes
   and `relationships.appStoreVersion`. In `run`, write to a target whose id is "" by
   creating it.
5a. Update `run`:
   - ask after the version check (a run that stops there needs no answers);
   - pass the answers to `changes`;
   - print every AppStoreConnectError through `hide`.
6. Run the file's tests, the full suite and ruff. Expected: PASS.

- [x] 1.4 Screenshots — verify: QT_QPA_PLATFORM=offscreen env -u VIRTUAL_ENV uv run pytest -q tests/test_appstore_listing_push.py passes

Covers: ALP-15, ALP-16, ALP-17 · Test: scenario-first

Files: modify scripts/appstore_listing.py; test tests/test_appstore_listing_push.py

Interfaces:
- Consumes: `changes`, `run`, `Snapshot` (1.1–1.3).
- Produces:
  - `Shot(id: str, checksum: str | None, state: str | None)`;
  - `Snapshot.screenshot_set: str | None = None` and `Snapshot.shots: tuple[Shot, ...] = ()`;
  - `ListingConnect.replace_screenshots(localization_id: str, set_id: str | None, old_ids: Sequence[str], files: Sequence[Path], sleep) -> bool`.

1. Write the tests and run them. Expected: FAIL (screenshots not compared yet). The
   fake's upload operations are two parts per file, at `https://upload.example/<id>/<n>`.
   - `test_unchanged_screenshots` (ALP-15): the fake's APP_DESKTOP set holds the kit's
     three files, with their MD5 checksums, all COMPLETE. Only GETs touch screenshots,
     and no `screenshots` line appears.
   - `test_changed_screenshot_replaces_the_set` (ALP-16):
     - **Setup:** the second shot's checksum differs.
     - **Preview:** says
       `screenshots: will be replaced with 1-chat.png, 2-dashboard.png, 3-tabs.png`.
     - **`--apply`:** the old shots are deleted and the set holds three new ones in
       name order. The uploaded parts join to each file's bytes, without an
       Authorization header. The commits carry MD5 hex checksums.
     - **After:** the next preview is up to date.
   - `test_interrupted_replacement` (ALP-17): the set holds one COMPLETE shot and one
     AWAITING_UPLOAD shot without a checksum. The preview lists the screenshots, and
     `--apply` replaces them.
   - `test_no_set_creates_one`: the POST to `/v1/appScreenshotSets` carries
     screenshotDisplayType APP_DESKTOP and the en-US version localization.
   - `test_processing_failure_stops`: the fake marks `2-dashboard.png` FAILED with
     "IMAGE_INCORRECT_DIMENSIONS". The run exits 1 and prints the file name and that
     code.
2. Read the screenshots:
   - GET `/v1/appStoreVersionLocalizations/{loc}/appScreenshotSets?filter[screenshotDisplayType]=APP_DESKTOP`;
   - GET `/v1/appScreenshotSets/{set}/appScreenshots`: each gives
     `Shot(id, sourceFileChecksum, assetDeliveryState.state)`, in order.
3. Extend `changes`: the screenshots match when the counts are equal and each shot, in
   order, has its file's MD5 hex and the state UPLOAD_COMPLETE or COMPLETE. Otherwise
   add a last change:
   - target `Resource("appScreenshotSets", set id or "", {})`, key "screenshots", label
     "screenshots";
   - it shows as `screenshots: will be replaced with <names joined by ", ">`.
4. Implement `replace_screenshots`:
   1. With no set, POST `/v1/appScreenshotSets` (APP_DESKTOP, relationship
      appStoreVersionLocalization).
   2. DELETE `/v1/appScreenshots/{id}` for each old id.
   3. For each file: POST `/v1/appScreenshots` with fileName, fileSize and
      appScreenshotSet. Then send each upload operation as method/url/requestHeaders
      with `content=data[offset:offset + length]`, without the Authorization header; a
      status of 400 or more raises AppStoreConnectError. Then PATCH
      `/v1/appScreenshots/{id}` with `uploaded: true` and the MD5 hex as
      sourceFileChecksum.
   4. PATCH `/v1/appScreenshotSets/{set}/relationships/appScreenshots` with the new ids
      in name order.
   5. Check GET `/v1/appScreenshots/{id}` up to 60 times, 5 s apart (`sleep`), until
      every shot is COMPLETE. FAILED raises
      `AppStoreConnectError(None, "Apple couldn't process <file>: <code: description; …>")`.
      If they're still processing, return False and `run` prints
      `Apple is still processing the screenshots; App Store Connect shows them when it's done.`
5. Run the file's tests, the full suite and ruff. Expected: PASS.

## 2. Setup checklist

- [x] 2.1 Setup steps 9 and 14, the kit's README, and CI left alone — verify: QT_QPA_PLATFORM=offscreen env -u VIRTUAL_ENV uv run pytest -q tests/test_appstore_docs.py tests/test_appstore_workflow.py tests/test_appstore_listing.py passes

Covers: ALP-19, ALP-2, MAS-36 · Test: scenario-first

Files: modify docs/app-store-setup.md, packaging/appstore/README.md, packaging/appstore/listing.toml (header comment only); test tests/test_appstore_docs.py, tests/test_appstore_workflow.py

Interfaces:
- Consumes: the command line from 1.1 (`--api-key-p8`, `--key-id`, `--issuer-id`, `--apply`).

1. Write the tests and run them. Expected: FAIL for ALP-19 and D7. ALP-2's guard passes
   from the start, since CI has never run the script, and it pins that this stays so.
   - `test_listing_step_gives_the_push` (ALP-19): step 9 holds
     `scripts/appstore_listing.py`, the three key options and `--apply`, with "preview"
     appearing before `--apply`. It names App Privacy, the price, availability and
     trader status. packaging/appstore/README.md holds `scripts/appstore_listing.py`
     and `--apply`.
   - In `test_app_review_steps` (MAS-37), add the D7 check: step 14 holds
     `appstore_listing.py`, and still "go only in App Review Information".
   - `test_listing_push_not_in_ci` (ALP-2): .github/workflows/build.yml doesn't contain
     `appstore_listing`.
   - `test_github_to_testflight` (MAS-36) stays as it is and keeps passing: step 9
     still names packaging/appstore/, and the checklist keeps its four steps.
2. Rewrite step 9 ("Enter the listing"):
   - run the listing push with the checker's key options and read its preview;
   - leave the App Review questions empty for now (step 14);
   - run it again with `--apply`;
   - then set App Privacy, the price, availability and trader status by hand, where the
     kit's README says.
2a. Rewrite step 14: once steps 11–13 are done, run the listing push with `--apply` again
   and answer the App Review questions:
   - the review account, which turns on Sign-in required;
   - the contact details;
   - the YouTube API key and the recording's link, which fill in the notes.

   It keeps the sentence saying the account, its password and the key go only in App
   Review Information.
3. In packaging/appstore/README.md:
   - the intro says the listing push enters everything except App Privacy, the price,
     availability and trader status;
   - add a "Push the listing" section with the command and `--apply`;
   - keep the "Where each value goes" tables.

   Change listing.toml's first comment line to say the listing push sends it to App
   Store Connect.
4. Run the three test files. Expected: PASS. Then run the full suite and ruff. Expected:
   PASS.
