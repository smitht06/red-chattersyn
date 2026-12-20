# app-store Specification

## Purpose

Defines ChatterSyn's Mac App Store build: how it differs from the other builds, how
each release reaches App Store Connect, and what the developer needs at Apple. That
covers the setup checklist and checker, the listing, the listing push and the review
notes.

Terms:

- The **App Store build** is ChatterSyn.app built for the Mac App Store (bundle ID
  net.redcyberdragon.ChatterSyn), whether it comes from the App Store, from TestFlight,
  from CI's smoke test or from a local test build.
- The **Homebrew build** is chattersyn.app (bundle ID com.chattersyn.app) from the
  GitHub release DMG and the Homebrew cask.
- The **App Store job** is the CI job that builds, tests, signs and uploads the App
  Store build.
- The **Apple secrets** are the GitHub Actions secrets the App Store job signs and
  uploads with: the Apple Distribution and Mac Installer Distribution certificates and
  their passwords, the Mac App Store provisioning profile, and the App Store Connect
  API key with its key ID and issuer ID. Their names are listed in the setup
  checklist.
- A **notice** is a message the App Store job leaves on its CI run (a GitHub Actions
  notice). GitHub shows it on the run's page, and the release tools read it through
  GitHub's public API.
- The **open version** is the one App Store version that App Store Connect lets an app
  have in progress: being prepared, rejected, waiting for review, in review, or
  approved but not yet released. A new app record starts with an open version 1.0.
- The **release notes block** is the "Latest release" block at the bottom of
  README.md.
- The **storefront** is the App Store country of the Apple Account signed in to the
  App Store on the Mac.

## Requirements

### Requirement: App Store build identity
The App Store build SHALL be the app ChatterSyn.app, named ChatterSyn, with bundle ID
net.redcyberdragon.ChatterSyn. It SHALL run on Macs with Apple silicon and macOS 14.4
or later, and be signed with the App Sandbox entitlement. Its Info.plist SHALL declare
the category Social Networking (public.app-category.social-networking) and
ITSAppUsesNonExemptEncryption = NO.

#### Scenario: MAS-1 declarations
- **WHEN** the App Store build's Info.plist and signature are read
- **THEN** they show the name ChatterSyn, the bundle ID net.redcyberdragon.ChatterSyn,
  the Social Networking category, ITSAppUsesNonExemptEncryption NO, a minimum macOS of
  14.4, an arm64-only app and the App Sandbox entitlement

### Requirement: App Store build version numbers
The App Store build's version (CFBundleShortVersionString) SHALL be the release's
X.Y.Z, and for a release candidate its numeric base. Its build number
(CFBundleVersion) SHALL be `<run number>.<run attempt>` of the CI run that built it,
so each upload has a higher build number than the one before.

#### Scenario: MAS-2 release candidate build
- **WHEN** CI run 512, attempt 1, builds the App Store build for v0.10.17rc2
- **THEN** its version is 0.10.17 and its build number is 512.1

#### Scenario: MAS-3 re-run
- **WHEN** attempt 2 of that run builds it again
- **THEN** its build number is 512.2

### Requirement: Features work inside the sandbox
In the App Store build, everything SHALL work as in the Homebrew build except what
this capability changes. That includes:
- Twitch sign-in, and Google sign-in with the built-in or the user's own Google client;
- the OBS browser source on localhost;
- links opening in the default browser;
- chat logs, the image cache, settings, one running copy and the highlight ping;
- "Open Chat Log Folder", "Open Diagnostic Log Folder" and "Open-source licences".

#### Scenario: MAS-4 Twitch sign-in
- **WHEN** the user connects Twitch in the App Store build and approves on Twitch's
  page
- **THEN** Settings → Accounts reads "Connected as <login>" and messages can be sent to
  Twitch chat

#### Scenario: MAS-5 OBS browser source
- **WHEN** the browser source is turned on in the App Store build
- **THEN** http://localhost:17830/chat shows the Stream tab's chat in OBS or in a
  browser on the same Mac

#### Scenario: MAS-6 second launch
- **WHEN** the App Store build is opened again while it runs
- **THEN** the running window comes to the front and no second window opens

### Requirement: Data stays in the app's container
The App Store build's settings, chat logs, image cache and diagnostic log SHALL be
inside its sandbox container, ~/Library/Containers/net.redcyberdragon.ChatterSyn. It
SHALL write nothing to ~/Library/Preferences/ChatterSyn, ~/Library/Application
Support/ChatterSyn or ~/Library/Caches/ChatterSyn.

#### Scenario: MAS-7 data location
- **WHEN** the App Store build has saved its settings and written a chat log
- **THEN** settings.json and the log are under
  ~/Library/Containers/net.redcyberdragon.ChatterSyn, and
  ~/Library/Preferences/ChatterSyn is unchanged

### Requirement: Own Keychain entries and a fresh start
The App Store build SHALL store its sign-ins and the YouTube API key in the Keychain
under the service net.redcyberdragon.ChatterSyn. It SHALL never read, write or delete
entries of the service red-chattersyn, which the other builds use. It SHALL start
with its own settings: nothing from the Homebrew build's settings or sign-ins is
carried over.

#### Scenario: MAS-8 first start next to Homebrew
- **WHEN** the Homebrew build has a saved Twitch login and tabs, and the App Store
  build starts for the first time
- **THEN** the App Store build shows the welcome panel and Twitch as not connected,
  and macOS asks for no Keychain permission

#### Scenario: MAS-9 separate entries
- **WHEN** the user connects Twitch in the App Store build
- **THEN** the login is stored under the Keychain service net.redcyberdragon.ChatterSyn,
  and the Homebrew build still finds its own login unchanged

### Requirement: Chat logs stay in the app's folder
In the App Store build, chat logs SHALL always go to the logs folder inside the app's
container, the folder "Open Chat Log Folder" opens. The App Store build SHALL ignore a
`logging.path` set in settings.json, and the diagnostic log SHALL say once per launch
that it was ignored. Other builds SHALL keep writing chat logs to `logging.path` when
it is set.

#### Scenario: MAS-10 custom path ignored
- **WHEN** the App Store build's settings.json sets `logging.path` to a folder in
  ~/Documents
- **THEN** chat logs are written to the container's logs folder, and the diagnostic
  log has one line saying `logging.path` is ignored

#### Scenario: MAS-11 other builds unchanged
- **WHEN** the Homebrew build's settings.json sets `logging.path`
- **THEN** chat logs are written to that folder as before

### Requirement: Upload when a release tag is pushed
When a v* tag is pushed, the App Store job SHALL:
1. build the App Store build;
2. sign it for App Store distribution, with the Mac App Store provisioning profile
   embedded;
3. package it as a .pkg signed for installer distribution;
4. have Apple's tools validate it;
5. upload it to App Store Connect, where it becomes a TestFlight build of version X.Y.Z
   (for a release candidate, its numeric base).

The job SHALL never submit anything for review.

#### Scenario: MAS-18 stable tag
- **WHEN** v0.10.17 is pushed and every Apple secret is set
- **THEN** a 0.10.17 build appears in App Store Connect and in TestFlight, and nothing
  is submitted for review

#### Scenario: MAS-19 release candidate
- **WHEN** v0.10.17rc1 is pushed
- **THEN** a TestFlight build of version 0.10.17 appears and no App Store version is
  prepared

### Requirement: The App Store job never holds up a release
The GitHub release, APT and Homebrew jobs SHALL neither wait for the App Store job nor
depend on its result. While any Apple secret is missing, the App Store job SHALL still
build and smoke-test the App Store build, skip distribution signing and the upload,
leave a notice that names the missing secrets, and succeed.

#### Scenario: MAS-20 failed upload
- **WHEN** the upload of v0.10.17 to App Store Connect fails
- **THEN** the App Store job fails, and the GitHub release, the APT repository and the
  Homebrew tap still publish 0.10.17

#### Scenario: MAS-21 secrets missing
- **WHEN** a tag is pushed before the Apple secrets exist
- **THEN** the App Store job builds and smoke-tests the App Store build, uploads
  nothing, leaves a notice naming the missing secrets, and succeeds

### Requirement: App Store version prepared on stable tags
On a stable tag, CI SHALL wait up to 60 minutes for Apple to process the uploaded
build, then prepare version X.Y.Z:
- when the open version is being prepared or was rejected, CI SHALL reuse it and set
  its number to X.Y.Z;
- when no version is open, CI SHALL create version X.Y.Z.

CI SHALL set the version's What's New and attach the build. It SHALL never submit the
version.

#### Scenario: MAS-22 first release
- **WHEN** v0.10.17 is the first stable tag after the app record was created, and
  Apple has processed its build
- **THEN** the open version 1.0 becomes 0.10.17, with that build attached, ready to
  submit

#### Scenario: MAS-23 unsent version
- **WHEN** CI prepared 0.10.17, the developer didn't submit it, and v0.10.18 is pushed
- **THEN** the open version becomes 0.10.18, with the 0.10.18 build attached

#### Scenario: MAS-24 after a rejection
- **WHEN** App Review rejected 0.10.18 and v0.10.19 is pushed
- **THEN** the rejected version becomes 0.10.19, with the 0.10.19 build attached,
  ready to submit

#### Scenario: MAS-25 after a release
- **WHEN** 0.10.17 is on the App Store, no version is open, and v0.10.18 is pushed
- **THEN** App Store Connect shows a new version 0.10.18 ready to submit, with that
  build attached and What's New filled in

### Requirement: When the version can't be prepared
CI SHALL leave the version unprepared, leave a notice saying why, and not fail the job
when:
- Apple hasn't processed the build after 60 minutes;
- the open version is waiting for review, in review, or approved but not yet released.

#### Scenario: MAS-26 another version in review
- **WHEN** v0.10.18 is pushed while 0.10.17 is waiting for review
- **THEN** the 0.10.18 build is uploaded, no version is prepared, a notice says
  0.10.17 is waiting for review, and the job succeeds

#### Scenario: MAS-27 slow processing
- **WHEN** Apple hasn't processed the 0.10.17 build after 60 minutes
- **THEN** no version is prepared, a notice says processing didn't finish, and the job
  succeeds

### Requirement: What's New from the release notes
What's New SHALL be the tag's release notes block as plain text:
- without the "Latest release" heading, the "Older releases and downloads" line and
  any line that mentions Ko-fi;
- with other headings as plain lines, and list items starting with "• ";
- without bold, code and link markup, keeping each link's text;
- cut to the leading whole lines that fit in 4,000 characters.

#### Scenario: MAS-28 plain text
- **WHEN** the release notes block has the line
  `- **Edit your YouTube stream:** change the title` under `### New`
- **THEN** What's New has the lines `New` and
  `• Edit your YouTube stream: change the title`, and neither the "Latest release"
  heading nor the "Older releases and downloads" line

#### Scenario: MAS-29 Ko-fi line left out
- **WHEN** the release notes block has a line that mentions Ko-fi
- **THEN** What's New doesn't contain that line

#### Scenario: MAS-30 long notes
- **WHEN** the release notes block is 5,000 characters long as plain text
- **THEN** What's New holds the leading whole lines that fit in 4,000 characters

### Requirement: What's New on the first version
Until a version of ChatterSyn has been released on the Mac App Store, CI SHALL leave
What's New empty, because App Store Connect accepts it only after a first release, and
SHALL leave a notice saying so.

#### Scenario: MAS-31 first version
- **WHEN** CI prepares the first version of ChatterSyn
- **THEN** its What's New is empty, a notice says why, and the job succeeds

### Requirement: Every CI run tests the sandboxed build
On every CI run (pushes to main, v* tags and manual runs), the App Store job SHALL
build the App Store build, sign it ad hoc with its sandbox entitlements so that it
runs under the App Sandbox, and run it with `--demo` for 12 seconds. The job SHALL fail
when the app exits early. Only a pushed v* tag SHALL upload anything.

#### Scenario: MAS-32 crash under the sandbox
- **WHEN** a change makes the App Store build quit at launch under the sandbox
- **THEN** the App Store job of that run fails

#### Scenario: MAS-33 push to main
- **WHEN** a commit is pushed to main
- **THEN** the sandboxed build is built and run for 12 seconds, and nothing is uploaded
  to App Store Connect

### Requirement: Local test builds
A local build script SHALL build the App Store build on the developer's Mac with
build number 0. It SHALL sign the build ad hoc with its sandbox entitlements, so it
runs under the App Sandbox on that Mac, and SHALL never upload anything.

#### Scenario: MAS-34 local test build
- **WHEN** the developer runs the local App Store test build and opens the app
- **THEN** ChatterSyn.app runs sandboxed with its settings under
  ~/Library/Containers/net.redcyberdragon.ChatterSyn, and nothing is sent to App Store
  Connect

### Requirement: Setup checklist at Apple
docs/app-store-setup.md SHALL start with the steps at Apple, in order, each saying
where to click and what to enter:
1. register the App ID net.redcyberdragon.ChatterSyn;
2. create the Apple Distribution and Mac Installer Distribution certificates;
3. create the Mac App Store provisioning profile for that App ID;
4. create the app record: name ChatterSyn, that bundle ID, primary language English
   (U.S.), a SKU;
5. create an App Store Connect API key with the App Manager role.

#### Scenario: MAS-35 steps at Apple
- **WHEN** the developer follows the steps at Apple
- **THEN** each step names the page at Apple and what to enter, and the steps end with
  every file and value the setup checker asks for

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

### Requirement: Setup checklist for App Review
docs/app-store-setup.md SHALL then say to:
1. create a Twitch account for App Review;
2. create a Google account for App Review, with a YouTube channel, so App Review can
   sign in to YouTube and send a message;
3. create a YouTube API key for App Review in its own Google Cloud project, restricted
   to the YouTube Data API, as App Review's fallback for reading public chats;
4. make the screen recording the review notes link to, showing the Twitch sign-in, a
   message sent to Twitch, the YouTube sign-in and a YouTube chat read with the key;
5. enter the accounts, the key and the recording's link only in App Review Information,
   through the listing push, naming every answer it asks for (the Twitch account, the
   contact details, the Google review account's email and password, the key and the
   recording's link) and that all four notes answers must be given again after
   review-notes.md changes;
6. press Submit for Review the first time only after the chat-safety change is
   released, Google has verified the app (docs/google-verification.md), the sign-in
   relay's rate-limit rule is applied (docs/relay-rate-limit.md), and the open version's
   build comes from a stable release with the built-in Google sign-in.

#### Scenario: MAS-37 App Review steps
- **WHEN** the developer reaches the App Review steps
- **THEN** the checklist says to keep the accounts and the key only in App Store
  Connect, and to wait for the chat-safety release before the first Submit for Review

#### Scenario: GSI-5 Google review account
- **WHEN** the developer reaches the App Review steps
- **THEN** the checklist says to create a Google account with a YouTube channel for App
  Review, to keep the review key as App Review's fallback, and to show the YouTube
  sign-in in the screen recording, and it no longer says the key exists because the App
  Store version lacks the YouTube sign-in

#### Scenario: GSI-33 the listing push's answers
- **WHEN** the developer reaches the step that fills in App Review Information
- **THEN** it lists every answer the listing push asks for, including the Google review
  account's email and password, and says that after review-notes.md changes the four
  notes answers must be given again

#### Scenario: GSI-6 first submission waits for Google
- **WHEN** the developer is about to press Submit for Review for the first time
- **THEN** the checklist says to wait until Google has verified the app, the relay's
  rate-limit rule is applied, and the open version's build comes from a stable release
  with the built-in Google sign-in

### Requirement: Setup checklist after approval and upkeep
Last, docs/app-store-setup.md SHALL say to:
1. after the first approval, add the README and site text it gives;
2. keep the review key and the Google review account for later reviews, since App
   Review uses them for every update;
3. renew the certificates and the profile before they expire, then update the secrets.

It SHALL say that ITSAppUsesNonExemptEncryption = NO is the developer's own claim, and
link the US rules on the yearly self-classification report.

#### Scenario: MAS-38 after approval
- **WHEN** the first version is approved
- **THEN** the checklist gives the README and site text to add, and says to keep the
  review key and the Google review account for later reviews

#### Scenario: MAS-39 renewal
- **WHEN** a certificate or the profile is about to expire
- **THEN** the checklist says how to renew it and which secrets to replace

### Requirement: Install text after approval
The README and site text the checklist gives SHALL list the Mac App Store, then the
DMG, then Homebrew, and say to install either the App Store version or
chattersyn.app, not both. Switching SHALL mean `brew uninstall --cask chattersyn`
(Homebrew) or moving chattersyn.app to the Trash (DMG), then signing in again in the
App Store version. The text SHALL have no YouTube note for the App Store version:
YouTube works there as in the other builds.

#### Scenario: MAS-40 install text
- **WHEN** the developer reads the text to add after approval
- **THEN** it lists the Mac App Store first, then the DMG, then Homebrew, says to
  install either the App Store version or chattersyn.app, and gives the switching
  steps for Homebrew and for the DMG

#### Scenario: GSI-7 no YouTube note
- **WHEN** the developer reads the text to add after approval
- **THEN** it doesn't say the YouTube sign-in comes in an update, and gives no YouTube
  step for the App Store version

### Requirement: Setup checker
scripts/appstore_check.py SHALL check the Apple files before they go into GitHub. It
SHALL print one line per check and the expiry dates of both certificates and the
profile, and exit non-zero when:
- the profile is not a Mac App Store profile for net.redcyberdragon.ChatterSyn;
- the profile's team differs, or it lacks the Apple Distribution certificate;
- the certificates aren't one Apple Distribution and one Mac Installer Distribution;
- a certificate or the profile has expired.

#### Scenario: MAS-41 wrong bundle ID
- **WHEN** the checker is given a profile for com.chattersyn.app
- **THEN** it says the profile is for com.chattersyn.app, not
  net.redcyberdragon.ChatterSyn, and exits non-zero

#### Scenario: MAS-42 profile without the certificate
- **WHEN** the profile was made for another Apple Distribution certificate
- **THEN** it says the profile doesn't include the given certificate and exits
  non-zero

#### Scenario: MAS-43 wrong certificate type
- **WHEN** a Developer ID Application certificate is given as the distribution
  certificate
- **THEN** it names that certificate's type and exits non-zero

#### Scenario: MAS-44 expired profile
- **WHEN** the profile has expired
- **THEN** it prints the profile's expiry date and exits non-zero

### Requirement: Setup checker asks App Store Connect
The checker SHALL also exit non-zero when App Store Connect refuses the API key or has
no app with bundle ID net.redcyberdragon.ChatterSyn. It SHALL ask for the certificate
passwords without showing them, and SHALL never print or save a password, the API key
or a token.

#### Scenario: MAS-45 API key refused
- **WHEN** App Store Connect refuses the API key
- **THEN** it says the API key was refused and exits non-zero

#### Scenario: MAS-46 no app record
- **WHEN** App Store Connect accepts the API key but has no app with bundle ID
  net.redcyberdragon.ChatterSyn
- **THEN** it says to create the app record first and exits non-zero

#### Scenario: MAS-47 everything matches
- **WHEN** every file matches, and App Store Connect accepts the API key and has the
  app
- **THEN** it prints each check as passed with the three expiry dates and exits 0

#### Scenario: MAS-48 passwords stay private
- **WHEN** the checker runs
- **THEN** it asks for each certificate password without showing what is typed, and
  its output holds no password, API key or token

### Requirement: Listing kit text
packaging/appstore/ SHALL hold the listing the developer enters in App Store Connect,
with English (U.S.) as its primary language:
- the name "ChatterSyn" and the subtitle "Twitch and YouTube chat in one";
- the description and the keywords;
- the categories Social Networking (primary) and Entertainment (secondary);
- the price: free.

#### Scenario: MAS-49 listing text
- **WHEN** the developer opens the listing kit
- **THEN** it gives the primary language, name, subtitle, description, keywords,
  categories and price, ready to enter in App Store Connect

### Requirement: Listing kit links and declarations
The listing kit SHALL also hold:
- the Support and Marketing URL https://chattersyn.redcyberdragon.net;
- the privacy policy URL https://chattersyn.redcyberdragon.net/privacy;
- the copyright "2026 RedCyberDragon";
- the App Privacy answer "Data Not Collected";
- the content-rights answer: it shows third-party content;
- availability in every storefront except China mainland, as a non-trader.

#### Scenario: MAS-50 links and declarations
- **WHEN** the developer opens the listing kit
- **THEN** it gives both URLs, the copyright, the App Privacy and content-rights
  answers and the availability, ready to enter in App Store Connect

### Requirement: Listing kit screenshots and limits
The listing kit SHALL hold three to ten 2880×1800 screenshots taken from the `--demo`
feed. Its text SHALL fit Apple's limits: name and subtitle 30 characters, keywords
100, description and review notes 4,000.

#### Scenario: MAS-51 screenshots
- **WHEN** the screenshots in packaging/appstore/ are checked
- **THEN** there are three to ten, each 2880×1800 pixels

#### Scenario: MAS-52 limits
- **WHEN** the listing kit's text is checked
- **THEN** the name and subtitle are at most 30 characters, the keywords at most 100,
  and the description and review notes at most 4,000

### Requirement: Age-rating answers
The listing kit SHALL hold the age-rating answers, which give 13+:
- user-generated content and messaging and chat: yes;
- social media, unrestricted web access and advertising: no;
- "infrequent/mild" for profanity or crude humor, mature or suggestive themes, alcohol,
  tobacco or drug references, and violence;
- every other content question: none.

#### Scenario: MAS-53 rating
- **WHEN** the developer enters the kit's age-rating answers in App Store Connect
- **THEN** App Store Connect gives ChatterSyn the rating 13+

### Requirement: What customers read
In place of the old YouTube caveat, the description SHALL say: "YouTube features
share one daily limit across everyone who uses ChatterSyn's built-in Google sign-in.
If you reach it, or use YouTube all day, add your own YouTube Data API key or your own
Google Cloud project in Settings → Accounts." The keywords SHALL name no other company or
app; the subtitle already carries Twitch and YouTube. Nothing customers see (name,
subtitle, description, keywords, screenshots) SHALL mention Ko-fi. The kit's customer
text SHALL use American spelling.

#### Scenario: MAS-54 no Ko-fi for customers
- **WHEN** the name, subtitle, description, keywords and screenshots are checked
- **THEN** none of them mentions Ko-fi

#### Scenario: MAS-55 YouTube caveat
- **WHEN** a customer reads the description
- **THEN** it says YouTube features share one daily limit that their own API key or
  Google Cloud project avoids, and nothing says the YouTube sign-in is missing or comes
  in an update

#### Scenario: MAS-56 keywords
- **WHEN** the keywords are checked
- **THEN** none of them is another company's or app's name, such as Twitch, YouTube,
  Google, BTTV, FrankerFaceZ, 7TV, OBS or Chatterino

### Requirement: Review notes
The review notes, which only App Review sees, SHALL explain:
- Twitch chats can be read without signing in;
- the Twitch demo account is in App Review Information's sign-in details, and the
  Google demo account and the YouTube API key for review are on the notes' last lines;
- how to use YouTube, in this YouTube section:

  "YOUTUBE
  The Google demo account's email and password are on the last lines of these notes.
  1. Choose File > Connect YouTube Account… and sign in with the Google demo account
  in the browser window that opens.
  2. Choose File > New YouTube Tab and enter the URL of any live YouTube stream.
  3. Type a message in the box at the bottom of the tab and press Return.
  If Google asks the demo account for a verification code, or ChatterSyn says the
  shared YouTube quota is used up, read public chats with the YouTube Data API key on
  the last line of these notes instead: open Settings > Accounts, paste it into "Data
  API key" under "YouTube: advanced", click OK, and do step 2."
- ChatterSyn listens on localhost, for sign-in redirects (Twitch or Google) and the
  OBS browser source;
- the Ko-fi link appears only on the United States storefront (guideline 3.1.1(a)).

#### Scenario: MAS-57 what App Review learns
- **WHEN** App Review reads the review notes
- **THEN** they learn how to read Twitch chat without signing in, where the demo
  accounts and the YouTube API key are, how to use YouTube, why ChatterSyn listens on
  localhost and why the Ko-fi link shows only in the United States

#### Scenario: GSI-8 YouTube in the review notes
- **WHEN** App Review reads the YouTube part of the review notes
- **THEN** it gives the sign-in steps with the Google demo account and the step to send
  a message in any live stream, names the key as the fallback for reading chats, and
  doesn't say the YouTube sign-in comes in a later version

### Requirement: Review notes hold no credentials
The review notes SHALL have places, written as placeholders, for the link to the
screen recording ("<screen recording link>"), which shows the Twitch sign-in, a message
sent to Twitch, the YouTube sign-in and a YouTube chat read with the key; for the
Google demo account's email and password ("<Google account email>" and "<Google
account password>"); and for the key ("<YouTube API key>"). No password, API key or
token SHALL be stored in the repository.

#### Scenario: MAS-58 no credentials in the repository
- **WHEN** the review notes in packaging/appstore/ are read
- **THEN** they point to App Review Information for the Twitch account, have places
  for the Google account's email and password, the key and the recording's link, and
  hold no password, API key or token

### Requirement: Release tools report the App Store job
`scripts/release_tools.py watch` and `verify` SHALL report the App Store job of the
tag's CI run, read from GitHub's public API without App Store Connect credentials:
- whether the build was uploaded;
- on a stable tag, whether the App Store version was prepared;
- the job's notices.

The /release and /prerelease skills SHALL name the App Store step.

#### Scenario: MAS-59 watching a tag
- **WHEN** `watch v0.10.17` runs while the tag's CI run is going
- **THEN** it lists the App Store job's state next to the other jobs

### Requirement: Verify's Submit reminder and failures
On a stable tag, `verify` SHALL end with a reminder to press Submit for Review in App
Store Connect. A failed App Store job SHALL make `verify` exit non-zero, while it still
reports the GitHub release, APT and Homebrew.

#### Scenario: MAS-60 stable tag verified
- **WHEN** `verify 0.10.17` runs after the App Store job uploaded the build and
  prepared the version
- **THEN** it reports both as done and ends with the Submit for Review reminder

#### Scenario: MAS-61 release candidate verified
- **WHEN** `verify 0.10.17rc1` runs after the App Store job uploaded the build
- **THEN** it reports the TestFlight upload and shows no Submit reminder

#### Scenario: MAS-62 App Store job failed
- **WHEN** the App Store job of v0.10.17 failed
- **THEN** `verify` reports the App Store step as failed, still reports the GitHub
  release, APT and Homebrew results, and exits non-zero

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
- the review account's user name and password (the Twitch demo account, in App
  Review Information's sign-in details);
- the contact's first name, last name, phone and email;
- the Google review account's email and password, the YouTube API key and the
  screen-recording link, for the review notes.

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

#### Scenario: GSI-9 Google account asked privately
- **WHEN** the listing push asks for the Google review account's email and password
- **THEN** neither is shown as it is typed, and the preview and the output don't show
  them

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
packaging/appstore/review-notes.md, with the screen-recording link, the YouTube API
key and the Google review account's email and password where the notes say. When any
of these four answers is empty, the notes in App Store Connect SHALL stay as they are;
once App Review details exist, the listing push SHALL still list notes that differ
from the kit's beyond those four values, and ask for all four answers. The preview and
the output SHALL name the notes without their text.

#### Scenario: ALP-11 notes filled in
- **WHEN** the developer gives the screen-recording link, the YouTube API key and the
  Google review account's email and password, and runs with `--apply`
- **THEN** App Review's notes are the kit's notes with each of the four values where
  the notes say

#### Scenario: ALP-12 notes kept
- **WHEN** the developer leaves the YouTube API key empty
- **THEN** App Review's notes in App Store Connect stay as they are

#### Scenario: ALP-21 changed notes without the answers
- **WHEN** review-notes.md changed after App Review's notes were written, and the
  developer leaves any of the four answers empty
- **THEN** the listing push says the review notes differ and asks for all four
  answers, the notes in App Store Connect stay as they are, and it doesn't say the
  listing is up to date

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

### Requirement: Built-in Google sign-in in the App Store build
The App Store build SHALL contain ChatterSyn's built-in Google client, as the other
builds do. While no own Google client is saved, every way to connect YouTube SHALL
start Google sign-in with it in the browser:
- File → "Connect YouTube Account…";
- the welcome panel's "Connect YouTube";
- the Dashboard's "Connect YouTube";
- Settings → Accounts → YouTube "Connect Account…".

#### Scenario: GSI-1 Connect YouTube signs in
- **WHEN** no own Google client is saved and the user picks File → "Connect YouTube
  Account…" in the App Store build
- **THEN** Google's sign-in page opens in the browser, and after approval Settings →
  Accounts shows YouTube as connected

### Requirement: Sign-in relay and own credentials in the App Store build
The App Store build's built-in Google sign-ins and their renewals SHALL go through the
Google sign-in relay at chattersyn.redcyberdragon.net, as in the other builds. A saved
own Google client, the Data API key and "Use Own Google Client…" in Settings →
Accounts SHALL work as in the other builds.

#### Scenario: GSI-2 own client
- **WHEN** the user presses "Use Own Google Client…" in Settings → Accounts of the App
  Store build and picks a valid client_secrets.json
- **THEN** Google's sign-in page for that client opens in the browser, and later
  Connect YouTube signs in with that client

#### Scenario: GSI-3 own API key
- **WHEN** the user enters their own Data API key in Settings → Accounts of the App
  Store build and opens a public live stream
- **THEN** its chat is shown

#### Scenario: GSI-4 sign-in relay
- **WHEN** the App Store build completes a sign-in with the built-in client, and later
  renews it
- **THEN** both requests go through the Google sign-in relay at
  chattersyn.redcyberdragon.net, as in the other builds
