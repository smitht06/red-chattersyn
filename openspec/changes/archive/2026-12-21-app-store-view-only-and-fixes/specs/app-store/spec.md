## ADDED Requirements

### Requirement: YouTube in the App Store build without ChatterSyn's sign-in
The App Store build SHALL NOT sign in with ChatterSyn's built-in Google client. It SHALL
contain a built-in YouTube Data API key from the developer's Google Cloud project for the
App Store build, and while the user has no own API key and isn't signed in to YouTube, it
SHALL read public YouTube with that key: channel and video checks, viewer statistics, name
lookups, user-card lookups and live chats.

#### Scenario: AVF-26 a public chat without signing in
- **WHEN** an App Store build user with no sign-in and no own key opens a public live
  stream with File → New YouTube Tab
- **THEN** its chat appears

### Requirement: An own client's sign-in pays in the App Store build
Signed in with an own Google client, every YouTube call of the App Store build SHALL use
that sign-in, as in the other builds, except the public reads the user's own API key
makes (see the youtube-quota capability), and none SHALL use the built-in key.

#### Scenario: AVF-27 an own client pays when signed in
- **WHEN** an App Store build user signed in with their own Google client, with no own API
  key, opens a public live stream
- **THEN** its chat is read with their sign-in, not with the built-in key

### Requirement: Only the App Store build reads with a built-in key
The other builds SHALL contain no built-in key and SHALL keep ChatterSyn's Google sign-in.

#### Scenario: AVF-28 other builds unchanged
- **WHEN** a Homebrew build user with no Google sign-in and no API key opens a YouTube tab
- **THEN** it says "Connect your Google account to see YouTube chat here.", as before

### Requirement: Connect YouTube in the App Store build
While no own Google client is saved, every way to connect YouTube in the App Store build
(File → "Connect YouTube Account…", the welcome panel's "Connect YouTube", the
Dashboard's "Connect YouTube", Settings → Accounts → YouTube "Connect Account…" and the
Stream tab's YouTube sign-in prompt) SHALL open the App Store YouTube box. With an own
Google client saved, these ways SHALL start that client's sign-in.

#### Scenario: AVF-29 the box
- **WHEN** no own Google client is saved and the user picks File → "Connect YouTube
  Account…" in the App Store build
- **THEN** the box opens, no browser opens, and the box doesn't mention a later version

### Requirement: The App Store YouTube box
The App Store YouTube box SHALL read "The App Store version reads public YouTube chats
without signing in. To send messages, moderate or edit your stream on YouTube, sign in with
your own Google Cloud client." and have the buttons "Use Own Google Client…" and "Close".
"Use Own Google Client…" SHALL do what Settings → Accounts' button of that name does. The
box SHALL NOT mention a later version.

#### Scenario: AVF-30 own client from the box
- **WHEN** the user presses "Use Own Google Client…" in the box and picks a valid
  client_secrets.json
- **THEN** Google's sign-in page for that client opens in the browser

#### Scenario: AVF-31 own client saved
- **WHEN** an own Google client is saved and the user picks File → "Connect YouTube
  Account…" in the App Store build
- **THEN** Google's sign-in page for that client opens in the browser

### Requirement: A built-in sign-in is forgotten in the App Store build
When the App Store build starts with a stored YouTube sign-in made with ChatterSyn's
built-in Google client, it SHALL delete that sign-in on this Mac, without revoking it at
Google and without a dialog or row; public YouTube is then read with the built-in key. A
sign-in made with an own Google client SHALL stay.

#### Scenario: AVF-32 a TestFlight tester's sign-in
- **WHEN** a TestFlight tester who signed in to YouTube with build 143.1 starts this
  version
- **THEN** the stored sign-in is gone, nothing is sent to Google's revoke address, no
  dialog appears, and public YouTube chats still show

#### Scenario: AVF-33 own client kept
- **WHEN** the App Store build starts with a stored sign-in made with an own Google client
- **THEN** that sign-in is kept and used

### Requirement: Terms agreement in the App Store build
Until the user has agreed on this Mac, the App Store build SHALL show the terms agreement
window before its main window opens. Agree SHALL be remembered and open the main window.
Quit SHALL exit without opening the main window, and the window SHALL show again at the
next start. The other builds SHALL never show it.

#### Scenario: AVF-34 first start
- **WHEN** the App Store build starts for the first time
- **THEN** the agreement window shows before the main window opens

#### Scenario: AVF-35 an existing tester
- **WHEN** a TestFlight tester with accounts connected starts this version for the first
  time
- **THEN** the agreement window shows before the main window opens

#### Scenario: AVF-36 quit
- **WHEN** the user presses Quit in the agreement window
- **THEN** ChatterSyn exits without opening its main window, and the window shows again at
  the next start

#### Scenario: AVF-37 agreed once
- **WHEN** the user pressed Agree and restarts ChatterSyn
- **THEN** no agreement window shows

#### Scenario: AVF-38 other builds
- **WHEN** the Homebrew build starts for the first time
- **THEN** no agreement window shows

### Requirement: The terms agreement window
The terms agreement window SHALL be titled "Before you start" and read: "ChatterSyn shows
live Twitch and YouTube chats. There's no tolerance for objectionable content or abusive
users: Twitch's Community Guidelines and YouTube's Community Guidelines apply to everything
you send and read here. You can ignore, block and report people from their user card, and
hide words in Settings → Safety." The two guidelines SHALL be links to their pages, and its
buttons SHALL be "Agree" and "Quit".

#### Scenario: AVF-111 the window's text
- **WHEN** the terms agreement window shows
- **THEN** it says there's no tolerance for objectionable content or abusive users, links
  Twitch's and YouTube's Community Guidelines, and has the buttons "Agree" and "Quit"

### Requirement: The built-in key comes from a GitHub secret
The App Store job SHALL put the built-in key into the App Store build from the GitHub
Actions secret APPSTORE_YOUTUBE_API_KEY, and no file in the repository SHALL contain it.
When that secret is missing, a run that would upload SHALL fail before the upload, leaving
a notice that names the secret; a run that wouldn't upload SHALL build and smoke-test the
App Store build without a key, leave that notice, and succeed. No other build SHALL get
the key.

#### Scenario: AVF-39 a tag without the secret
- **WHEN** a v* tag is pushed, every Apple secret is set and APPSTORE_YOUTUBE_API_KEY isn't
- **THEN** the App Store job fails before uploading, its notice names
  APPSTORE_YOUTUBE_API_KEY, and the GitHub release, APT and Homebrew still publish

#### Scenario: AVF-40 a push to main without the secret
- **WHEN** a commit is pushed to main while APPSTORE_YOUTUBE_API_KEY isn't set
- **THEN** the App Store job builds and smoke-tests the App Store build, leaves the notice,
  and succeeds

#### Scenario: AVF-41 only the App Store build
- **WHEN** CI builds the Homebrew, Windows, Linux and Flatpak builds
- **THEN** none of them is given the key

### Requirement: CI error lines arrive whole
When preparing the App Store version fails, the error line the App Store job leaves SHALL
show the whole message, with its line breaks, colons and percent signs, as its notices do.

#### Scenario: AVF-42 a message with a line break
- **WHEN** App Store Connect refuses the version with a two-line message that contains
  "100%"
- **THEN** the job's error shows both lines and "100%"

### Requirement: Signing files stay out of the repository
The repository's .gitignore SHALL keep certificate files (*.p12), API keys (*.p8) and
provisioning profiles (*.provisionprofile) out of git, so a release, which commits every
change in the repository folder, can't commit one left there.

#### Scenario: AVF-43 files in the repository folder
- **WHEN** dist.p12 and ChatterSyn.provisionprofile lie in the repository folder
- **THEN** git status lists neither

### Requirement: Listing push shows progress and reasons
While screenshots upload and Apple processes them, the listing push SHALL print a line at
least every 30 seconds saying what it is waiting for. When Apple fails a screenshot
without giving a reason, it SHALL print "Apple couldn't process <file> and gave no
reason."

#### Scenario: AVF-44 long processing
- **WHEN** Apple takes 2 minutes to process the uploaded screenshots
- **THEN** the listing push prints a waiting line at least every 30 seconds

#### Scenario: AVF-45 no reason given
- **WHEN** Apple fails 1-chat.png without a reason
- **THEN** the listing push prints "Apple couldn't process 1-chat.png and gave no reason."

## MODIFIED Requirements

### Requirement: Setup checklist from GitHub to TestFlight
After the steps at Apple, docs/app-store-setup.md SHALL say to:
1. run the setup checker;
2. add the Apple secrets to GitHub, under the names it lists;
3. create the App Store build's Google Cloud project, turn on the YouTube Data API v3 in
   it, create an API key restricted to that API, and add the key to GitHub as the secret
   APPSTORE_YOUTUBE_API_KEY, saying that no other build uses that project and that the
   key never goes into the repository;
4. push the listing from packaging/appstore/ with the listing push: check its preview,
   then run it with `--apply`; and set App Privacy, the price, availability and trader
   status by hand;
5. set up internal TestFlight testing.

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

#### Scenario: AVF-46 the built-in key's step
- **WHEN** the developer reaches the step after the Apple secrets
- **THEN** it says how to create the App Store build's Google Cloud project and an API key
  restricted to the YouTube Data API, and to add the key only as the GitHub secret
  APPSTORE_YOUTUBE_API_KEY

### Requirement: Setup checklist after approval and upkeep
Last, docs/app-store-setup.md SHALL say to:
1. after the first approval, add the README and site text it gives;
2. keep the Twitch review account for later reviews, since App Review uses it for every
   update;
3. renew the certificates and the profile before they expire, then update the secrets;
4. when App Store users run out of the App Store build's YouTube quota, ask Google for
   more for that project, the way docs/youtube-quota-extension.md describes it for the
   main project.

It SHALL say that ITSAppUsesNonExemptEncryption = NO is the developer's own claim, and
link the US rules on the yearly self-classification report.

#### Scenario: MAS-38 after approval
- **WHEN** the first version is approved
- **THEN** the checklist gives the README and site text to add, and says to keep the
  Twitch review account for later reviews

#### Scenario: MAS-39 renewal
- **WHEN** a certificate or the profile is about to expire
- **THEN** the checklist says how to renew it and which secrets to replace

#### Scenario: AVF-49 more quota
- **WHEN** App Store users run out of the App Store build's YouTube quota
- **THEN** the checklist says how to ask Google for more quota for that project

### Requirement: Listing kit screenshots and limits
The listing kit SHALL hold three to ten 2880×1800 screenshots taken from the `--demo`
feed. No screenshot SHALL show a YouTube sign-in or an in-window menu bar (the Mac app's
menus are in the macOS menu bar). Its text SHALL fit Apple's limits: name and subtitle 30
characters, keywords 100, description and review notes 4,000.

#### Scenario: MAS-51 screenshots
- **WHEN** the screenshots in packaging/appstore/ are checked
- **THEN** there are three to ten, each 2880×1800 pixels

#### Scenario: MAS-52 limits
- **WHEN** the listing kit's text is checked
- **THEN** the name and subtitle are at most 30 characters, the keywords at most 100,
  and the description and review notes at most 4,000

#### Scenario: AVF-50 what the screenshots show
- **WHEN** the screenshots are looked at
- **THEN** none shows a YouTube sign-in or a File/View/Help bar inside the window

### Requirement: What customers read
In place of the shared-limit paragraph, the description SHALL say: "YouTube chats are read
without signing in, within a daily limit shared by everyone who uses ChatterSyn from the
App Store; your own YouTube Data API key avoids it. Sending messages, moderating and
editing your stream on YouTube need your own Google Cloud client (Settings → Accounts)."
No other line SHALL say that ChatterSyn sends to YouTube, moderates on YouTube or edits a
YouTube stream without saying it needs that client. The keywords SHALL name no other
company or app; the subtitle already carries Twitch and YouTube. Nothing customers see
(name, subtitle, description, keywords, screenshots) SHALL mention Ko-fi. The kit's
customer text SHALL use American spelling.

#### Scenario: MAS-54 no Ko-fi for customers
- **WHEN** the name, subtitle, description, keywords and screenshots are checked
- **THEN** none of them mentions Ko-fi

#### Scenario: MAS-55 YouTube caveat
- **WHEN** a customer reads the description
- **THEN** it says YouTube chats are read without signing in within a shared daily limit
  that their own API key avoids, and that sending, moderating and editing on YouTube need
  their own Google Cloud client, and nothing says a sign-in comes in an update

#### Scenario: MAS-56 keywords
- **WHEN** the keywords are checked
- **THEN** none of them is another company's or app's name, such as Twitch, YouTube,
  Google, BTTV, FrankerFaceZ, 7TV, OBS or Chatterino

#### Scenario: AVF-51 no YouTube sending without the client
- **WHEN** the description's lines about sending to both chats or editing a stream are
  read
- **THEN** each says, or sits under a line that says, that YouTube needs the user's own
  Google Cloud client

### Requirement: Review notes hold no credentials
The review notes SHALL have one place, written as a placeholder, for the link to the
screen recording ("<screen recording link>"), which shows what the setup checklist lists,
and no place for a Google account or an API key. No password, API key or token SHALL be
stored in the repository.

#### Scenario: MAS-58 no credentials in the repository
- **WHEN** the review notes in packaging/appstore/ are read
- **THEN** they point to App Review Information for the Twitch account, have a place for
  the recording's link only, and hold no password, API key or token

### Requirement: Private App Review values stay private
The listing push SHALL send the private App Review values only to App Store Connect and
never write them to a file. Its preview and output SHALL name such a field without its
value, and SHALL hide these values in any message from App Store Connect it prints, before
it shortens the message.

#### Scenario: ALP-9 nowhere else
- **WHEN** the listing push has run with `--apply`
- **THEN** the private values are in App Store Connect only: not in the repository,
  not in a file and not in the output

#### Scenario: ALP-10 hidden in App Store Connect's messages
- **WHEN** App Store Connect refuses the contact email with a message that repeats it
- **THEN** the listing push prints the message with the email hidden

#### Scenario: AVF-56 hidden before shortening
- **WHEN** App Store Connect answers with a message of more than 300 characters that is
  not JSON and repeats the contact email across its 300th character
- **THEN** no part of the email shows in the output

### Requirement: Review notes from the kit
With `--apply`, the listing push SHALL write App Review's notes as
packaging/appstore/review-notes.md, with the screen-recording link where the notes say.
When that answer is empty, the notes in App Store Connect SHALL stay as they are; once App
Review details exist, the listing push SHALL still list notes that differ from the kit's
beyond that link, and ask for it. The preview and the output SHALL name the notes without
their text.

#### Scenario: ALP-11 notes filled in
- **WHEN** the developer gives the screen-recording link and runs with `--apply`
- **THEN** App Review's notes are the kit's notes with the link where the notes say

#### Scenario: ALP-12 notes kept
- **WHEN** the developer leaves the screen-recording link empty
- **THEN** App Review's notes in App Store Connect stay as they are

#### Scenario: ALP-21 changed notes without the answers
- **WHEN** review-notes.md changed after App Review's notes were written, and the
  developer leaves the screen-recording link empty
- **THEN** the listing push says the review notes differ and asks for the link, the notes
  in App Store Connect stay as they are, and it doesn't say the listing is up to date

### Requirement: What's New from the release notes
What's New SHALL be the tag's release notes block as plain text:
- without the "Latest release" heading, the "Older releases and downloads" line and
  any line that mentions Ko-fi;
- without any line that mentions another way to get ChatterSyn or another platform: a
  whole word written exactly "Homebrew", "Flatpak", "APT", "DMG", "Windows" or "Linux"
  (a letter or digit right before or after it makes it part of another word), or ".deb"
  at the end of a word;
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

#### Scenario: AVF-57 other platforms left out
- **WHEN** the release notes block has a line "- **Signed Mac app:** the DMG and Homebrew
  install a signed app"
- **THEN** What's New doesn't contain that line

#### Scenario: AVF-126 platform words only as written
- **WHEN** the release notes block has the line "- **Pop-out chat windows:** keep their
  size after a screen capture"
- **THEN** What's New has the line "• Pop-out chat windows: keep their size after a screen
  capture"

### Requirement: Own Google credentials in the App Store build
A saved own Google client, the user's own Data API key and "Use Own Google Client…" in
Settings → Accounts SHALL work in the App Store build as in the other builds. The user's
own API key SHALL replace the built-in key for every read the built-in key would make.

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
- **WHEN** the App Store build signs in to YouTube
- **THEN** it no longer has a built-in Google client, so no sign-in or renewal goes
  through the Google sign-in relay; only an own client signs in

#### Scenario: AVF-58 own key replaces the built-in key
- **WHEN** an App Store build user who isn't signed in has saved their own Data API key
  and opens a public live stream
- **THEN** its chat is read with their key, and the App Store pool's estimate doesn't grow

### Requirement: Setup checklist for App Review
docs/app-store-setup.md SHALL then say to:
1. create a Twitch account for App Review;
2. make the screen recording the review notes link to, showing the terms agreement, the
   Twitch sign-in, a message sent to Twitch, a public YouTube chat read without signing
   in, and the user card's Ignore and Report;
3. enter the Twitch account, the contact details and the recording's link only in App
   Review Information, through the listing push, naming every answer it asks for (the
   Twitch account, the contact details and the recording's link) and that the
   recording's link must be given again after review-notes.md changes;
4. press Submit for Review the first time only after the open version's build comes from
   a stable release that has the chat-safety features and the built-in key.

#### Scenario: MAS-37 App Review steps
- **WHEN** the developer reaches the App Review steps
- **THEN** the checklist says to keep the Twitch review account only in App Store
  Connect, and to wait for a stable release with the chat-safety features before the
  first Submit for Review

#### Scenario: GSI-5 Google review account
- **WHEN** the developer reaches the App Review steps
- **THEN** the checklist no longer says to create a Google account with a YouTube channel
  for App Review or a review key, or to show a YouTube sign-in in the screen recording

#### Scenario: GSI-33 the listing push's answers
- **WHEN** the developer reaches the step that fills in App Review Information
- **THEN** it lists every answer the listing push asks for (the Twitch account, the
  contact details and the recording's link), no longer a Google review account's email
  and password, and says the recording's link must be given again after review-notes.md
  changes

#### Scenario: AVF-47 no Google account for App Review
- **WHEN** the developer reaches the App Review steps
- **THEN** the checklist asks for no Google account and no review key, and says App Review
  reads YouTube chats with the built-in key

#### Scenario: AVF-48 the first submission doesn't wait for Google
- **WHEN** the developer is about to press Submit for Review for the first time
- **THEN** the checklist says to wait for a stable release with the chat-safety features
  and the built-in key, and doesn't say to wait for Google's verification or the sign-in
  relay

#### Scenario: GSI-6 first submission waits for Google
- **WHEN** the developer is about to press Submit for Review for the first time
- **THEN** the checklist no longer says to wait until Google has verified the app or the
  relay's rate-limit rule is applied

### Requirement: Review notes
The review notes, which only App Review sees, SHALL explain:
- Twitch chats can be read without signing in;
- the Twitch demo account is in App Review Information's sign-in details;
- how to read YouTube, in this YouTube section, with a 24/7 live stream's address in
  place of <live stream>:

  "YOUTUBE
  No account is needed: ChatterSyn reads public YouTube chats with its own API key.
  1. Choose File > New YouTube Tab and enter <live stream>.
  2. The stream's live chat appears in the tab within a few seconds.
  Sending, moderating and editing a stream on YouTube need the user's own Google Cloud
  client (Settings > Accounts > Use Own Google Client…), which review doesn't need."
- where the chat-safety features are: the agreement at first launch; Ignore (which also
  blocks on Twitch) and Report on the user card that opens when a name is clicked; Hidden
  words in Settings > Safety; the contact details in Settings > About; and that Twitch's
  AutoMod and YouTube's own filters also apply;
- why the app asks for read-write access to files the user picks: Qt, which ChatterSyn
  is built with, opens every picked file read-write, though ChatterSyn only reads them;
- ChatterSyn listens on localhost, for sign-in redirects (Twitch or an own Google client)
  and the OBS browser source;
- the Ko-fi link appears only on the United States storefront (guideline 3.1.1(a)).

#### Scenario: MAS-57 what App Review learns
- **WHEN** App Review reads the review notes
- **THEN** they learn how to read Twitch chat without signing in, where the Twitch demo
  account is, how to read YouTube without an account, where the chat-safety features
  are, why ChatterSyn needs read-write access to picked files, why it listens on
  localhost and why the Ko-fi link shows only in the United States

#### Scenario: AVF-52 YouTube without an account
- **WHEN** App Review reads the YouTube part of the review notes
- **THEN** it names a 24/7 live stream to open, asks for no account or key, and doesn't
  say a YouTube sign-in comes in a later version

#### Scenario: GSI-8 YouTube in the review notes
- **WHEN** App Review reads the notes' YouTube part
- **THEN** it no longer asks App Review to sign in to YouTube with a Google review account
  or to use a review key: a public live chat opens without an account

#### Scenario: AVF-53 chat safety in the notes
- **WHEN** App Review reads the review notes
- **THEN** they say where to find the agreement, Ignore, Report, Hidden words and the
  contact details

### Requirement: Private App Review values are asked for
On every run, the listing push SHALL ask for the App Review values that must not be in
the repository, without showing what is typed:
- the review account's user name and password (the Twitch demo account, in App
  Review Information's sign-in details);
- the contact's first name, last name, phone and email;
- the screen-recording link, for the review notes.

It SHALL NOT ask for a Google account or a YouTube API key. An empty answer SHALL keep App
Store Connect's current value. The password SHALL be sent exactly as typed, spaces
included. Writing the review account SHALL turn on Sign-in required.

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

#### Scenario: AVF-54 no Google questions
- **WHEN** the listing push runs
- **THEN** it asks for no Google account email or password and no YouTube API key

#### Scenario: GSI-9 Google account asked privately
- **WHEN** the developer runs the listing push with `--apply`
- **THEN** it no longer asks for a Google review account's email and password

#### Scenario: AVF-55 password as typed
- **WHEN** the developer types a review password that ends with a space and runs with
  `--apply`
- **THEN** App Store Connect gets the password with that space

## RENAMED Requirements

- FROM: `### Requirement: Sign-in relay and own credentials in the App Store build`
- TO: `### Requirement: Own Google credentials in the App Store build`

## REMOVED Requirements

### Requirement: Built-in Google sign-in in the App Store build
**Reason**: The App Store build reads public YouTube with a built-in API key until Google
verifies ChatterSyn's sign-in (D2, D8); a later App Store update brings the sign-in back.
**Migration**: A stored built-in sign-in is forgotten at start, without a revoke; an own
Google client still signs in, and Connect YouTube explains this (see "Connect YouTube in
the App Store build").
