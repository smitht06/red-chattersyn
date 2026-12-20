## ADDED Requirements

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

## MODIFIED Requirements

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
The README and site text the checklist gives SHALL list the Mac App Store first and
say to install either it or Homebrew, not both. Switching from Homebrew SHALL mean
`brew uninstall --cask chattersyn`, then signing in again in the App Store version.
The text SHALL have no YouTube note for the App Store version: YouTube works there as
in the other builds.

#### Scenario: MAS-40 install text
- **WHEN** the developer reads the text to add after approval
- **THEN** it lists the Mac App Store first, says to install either it or Homebrew,
  and gives the switching steps

#### Scenario: GSI-7 no YouTube note
- **WHEN** the developer reads the text to add after approval
- **THEN** it doesn't say the YouTube sign-in comes in an update, and gives no YouTube
  step for the App Store version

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

## REMOVED Requirements

### Requirement: No built-in Google sign-in
**Reason**: The App Store build now contains the built-in Google client (D8), and its
sign-ins go through the relay like the other builds.
**Migration**: Nothing to do. The own Google client and the own API key keep working
(GSI-2, GSI-3).

### Requirement: Connect YouTube explains the App Store version
**Reason**: Every Connect YouTube in the App Store build now signs in right away (D8);
the App Store YouTube message is gone.
**Migration**: Nothing to do.

### Requirement: Own Google client in the App Store build
**Reason**: The App Store YouTube message and its "Use Own Google Client…" button are
gone (D8). The button of that name in Settings → Accounts stays, as in the other
builds (GSI-2).
**Migration**: Nothing to do; a saved own Google client keeps being used.
