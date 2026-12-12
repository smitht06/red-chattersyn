## ADDED Requirements

### Requirement: Listing push runs by hand
The listing push is scripts/appstore_listing.py. It SHALL run only when the developer
starts it on their Mac, and SHALL take the App Store Connect API key the way the setup
checker does: `--api-key-p8` (the key file), `--key-id` and `--issuer-id`. It SHALL
read the listing from packaging/appstore/. No CI job SHALL run it.

#### Scenario: ALP-1 the checker's key options
- **WHEN** the developer runs the listing push with the `--api-key-p8`, `--key-id` and
  `--issuer-id` values they gave the setup checker
- **THEN** it reads the app's listing from App Store Connect with that key and shows
  its preview

#### Scenario: ALP-2 not in CI
- **WHEN** a release tag runs CI
- **THEN** no job runs the listing push, and the App Store job changes nothing in the
  listing except What's New, as before

### Requirement: Listing push preview
Without `--apply`, the listing push SHALL list every field whose value in App Store
Connect differs from packaging/appstore/, each with its current and its new value, and
SHALL change nothing in App Store Connect. When it lists nothing, it SHALL say the
listing is up to date.

#### Scenario: ALP-3 preview
- **WHEN** the subtitle in App Store Connect differs from the kit's, and the developer
  runs the listing push without `--apply`
- **THEN** the output lists the subtitle with its current and its new value, and App
  Store Connect still has the old subtitle

#### Scenario: ALP-4 up to date
- **WHEN** every field in App Store Connect matches the kit, and the developer leaves
  every private App Review value empty
- **THEN** the listing push says the listing is up to date

### Requirement: Listing push writes the kit
With `--apply`, the listing push SHALL set these English (U.S.) fields in App Store
Connect to the listing kit's values, then list what it changed:
- the name, subtitle and privacy policy URL;
- the description, keywords, support URL and marketing URL;
- the copyright, both categories and the third-party content answer;
- the age-rating answers: a question the kit doesn't name gets "None" ("No" if it is
  a yes/no question), and Made for Kids stays off.

#### Scenario: ALP-5 first push
- **WHEN** the developer runs the listing push with `--apply` for an app whose listing
  fields are empty
- **THEN** App Store Connect shows the kit's name, subtitle, privacy policy URL,
  description, keywords, support and marketing URLs, copyright, categories,
  third-party content answer and age-rating answers, and a next run with every private
  value left empty says the listing is up to date

### Requirement: Listing push leaves the rest alone
The listing push SHALL leave What's New, every language other than English (U.S.), App
Privacy, the price, availability and trader status as they are.

#### Scenario: ALP-6 left alone
- **WHEN** the listing push runs with `--apply`
- **THEN** What's New, every language other than English (U.S.), App Privacy, the
  price, availability and trader status are unchanged

### Requirement: Private App Review values are asked for
On every run, the listing push SHALL ask for the App Review values that must not be in
the repository, without showing what is typed:
- the review account's user name and password;
- the contact's first name, last name, phone and email;
- the YouTube API key and the screen-recording link, for the review notes.

An empty answer SHALL keep App Store Connect's current value. Writing the review
account SHALL turn on Sign-in required.

#### Scenario: ALP-7 hidden answers
- **WHEN** the developer types the review account's password
- **THEN** the password isn't shown as it is typed, and the preview and the output say
  only that the password will change

#### Scenario: ALP-8 empty keeps the current value
- **WHEN** the developer leaves the contact phone empty and runs with `--apply`
- **THEN** App Store Connect keeps its current contact phone

#### Scenario: ALP-20 sign-in required
- **WHEN** the developer gives the review account's user name and password and runs
  with `--apply`
- **THEN** App Review Information has Sign-in required turned on, with that account

### Requirement: Private App Review values stay private
The listing push SHALL send the private App Review values only to App Store Connect and
never write them to a file. Its preview and output SHALL name such a field without its
value, and SHALL hide these values in any message from App Store Connect it prints.

#### Scenario: ALP-9 nowhere else
- **WHEN** the listing push has run with `--apply`
- **THEN** the private values are in App Store Connect only: not in the repository,
  not in a file and not in the output

#### Scenario: ALP-10 hidden in App Store Connect's messages
- **WHEN** App Store Connect refuses the contact email with a message that repeats it
- **THEN** the listing push prints the message with the email hidden

### Requirement: Review notes from the kit
With `--apply`, the listing push SHALL write App Review's notes as
packaging/appstore/review-notes.md, with the screen-recording link and the YouTube API
key where the notes say. When either of the two answers is empty, the notes in App
Store Connect SHALL stay as they are; once App Review details exist, the listing push
SHALL still list notes that differ from the kit's beyond those two values, and ask for
both answers. The preview and the output SHALL name the notes without their text.

#### Scenario: ALP-11 notes filled in
- **WHEN** the developer gives the screen-recording link and the YouTube API key and
  runs with `--apply`
- **THEN** App Review's notes are the kit's notes with the link and the key where the
  notes say

#### Scenario: ALP-12 notes kept
- **WHEN** the developer leaves the YouTube API key empty
- **THEN** App Review's notes in App Store Connect stay as they are

#### Scenario: ALP-21 changed notes without the answers
- **WHEN** review-notes.md changed after App Review's notes were written, and the
  developer leaves the YouTube API key or the screen-recording link empty
- **THEN** the listing push says the review notes differ and asks for both answers,
  the notes in App Store Connect stay as they are, and it doesn't say the listing is
  up to date

### Requirement: Listing push writes only an editable version
The listing push SHALL change App Store Connect only while the open version is being
prepared or was rejected. It SHALL say why, change nothing and exit with a non-zero
status, with or without `--apply`, in these cases:
- the open version is waiting for review, is in review, is approved but not yet
  released, or is in a state the listing push doesn't know;
- the app has no open version.

#### Scenario: ALP-13 version with App Review
- **WHEN** the open version is waiting for review, in review, or approved but not yet
  released
- **THEN** the listing push says the listing can't change while that version is in
  that state, changes nothing, and exits with a non-zero status

#### Scenario: ALP-14 no open version
- **WHEN** every version of the app has been released
- **THEN** the listing push says a new version must exist first (the next stable tag
  creates one), changes nothing, and exits with a non-zero status

### Requirement: Screenshots from the kit
The listing push SHALL compare App Store Connect's Mac screenshots with the files in
packaging/appstore/screenshots/, by their content and their order (the files' name
order). When they match, it SHALL upload nothing. When they differ, the preview SHALL
say the screenshots will be replaced, and `--apply` SHALL replace the whole Mac set
with the kit's files in that order.

#### Scenario: ALP-15 unchanged screenshots
- **WHEN** App Store Connect's Mac screenshots match the kit's files
- **THEN** the listing push uploads nothing and doesn't list the screenshots

#### Scenario: ALP-16 a new screenshot
- **WHEN** one of the kit's screenshot files has changed
- **THEN** the preview says the screenshots will be replaced, and with `--apply` the
  Mac set becomes the kit's files in their name order

#### Scenario: ALP-17 interrupted replacement
- **WHEN** a run stopped while it was replacing the screenshots
- **THEN** the next run finds the set different and replaces it again

### Requirement: Listing push stops at a refusal
When App Store Connect refuses a change, the listing push SHALL print App Store
Connect's message, write nothing more and exit with a non-zero status. What it wrote
before the refusal SHALL stay written.

#### Scenario: ALP-18 refused field
- **WHEN** App Store Connect refuses the subtitle during `--apply`
- **THEN** the listing push prints App Store Connect's message, writes nothing after
  it and exits with a non-zero status, and the next preview lists the fields that
  still differ

## MODIFIED Requirements

### Requirement: Setup checklist from GitHub to TestFlight
After the steps at Apple, docs/app-store-setup.md SHALL say to:
1. run the setup checker;
2. add the Apple secrets to GitHub, under the names it lists;
3. push the listing from packaging/appstore/ with the listing push: check its preview,
   then run it with `--apply`; and set App Privacy, the price, availability and trader
   status by hand;
4. set up internal TestFlight testing.

packaging/appstore/README.md SHALL give the listing push's command too.

#### Scenario: MAS-36 first TestFlight build
- **WHEN** the developer has followed the checklist this far and pushes a v* tag
- **THEN** the build reaches the internal testers in TestFlight, and nothing is
  submitted for review

#### Scenario: ALP-19 listing step
- **WHEN** the developer reaches the listing step of the checklist
- **THEN** it gives the listing push's command, says to check the preview before
  `--apply`, and names App Privacy, the price, availability and trader status as the
  parts set by hand
