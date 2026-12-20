# google-verification Specification

## Purpose

Defines the developer documents for getting ChatterSyn's built-in Google sign-in
verified by Google and its shared YouTube quota raised: the verification checklist,
the scope justification, the demo-video script, the consent-screen logo and the
quota-extension request.

Terms: the **consent screen** is the Google sign-in screen of ChatterSyn's own Google
Cloud project, the project of the built-in Google client, set up in Google Cloud
console.

## Requirements

### Requirement: Verification checklist
docs/google-verification.md SHALL give the steps to get the built-in Google sign-in
verified, in order, each saying where to click and what to enter:
1. check the consent screen's publishing status;
2. check that the domain redcyberdragon.net is verified in Google Search Console, as
   a Domain property of the developer's Google account, and verify it with a DNS TXT
   record in Cloudflare (which runs that domain's DNS) if it isn't;
3. fill in the consent screen's branding: the app name ChatterSyn, the logo, the
   homepage https://chattersyn.redcyberdragon.net, the privacy policy
   https://chattersyn.redcyberdragon.net/privacy, the terms of service
   https://chattersyn.redcyberdragon.net/terms, the authorized domain
   redcyberdragon.net, and a support email and a developer contact email of the
   developer's choosing (Google shows the support email on the consent screen);
4. list the one scope, youtube.force-ssl, with the scope justification;
5. record the demo video by the script, upload it to YouTube as an unlisted video, and
   give its link;
6. submit the app for verification and answer Google's emails;
7. submit the quota-extension request from docs/youtube-quota-extension.md without
   waiting for the verification;
8. once Google has verified the app, go on with the App Review steps in
   docs/app-store-setup.md.

#### Scenario: GSI-19 first checks
- **WHEN** the developer starts the checklist
- **THEN** its first two steps check the consent screen's publishing status and the
  domain's verification in Search Console, and say what to do for each answer

#### Scenario: GSI-20 end of the checklist
- **WHEN** the developer follows the checklist to its end
- **THEN** it has them submit the verification and the quota-extension request, and
  sends them on to the App Review steps once Google has verified the app

### Requirement: Publishing status explained
The status step SHALL say what each publishing status means for sign-ins: in Testing
only listed test users can sign in and their sign-ins end after 7 days; In production
anyone can sign in, but until Google verifies the app they see "Google hasn't verified
this app" and at most 100 users can sign in. It SHALL say that verification needs the
In production status.

#### Scenario: GSI-27 status meanings
- **WHEN** the developer finds the consent screen in Testing
- **THEN** the step says only test users can sign in and their sign-ins end after 7
  days, and that the app must be In production before it is submitted for verification

### Requirement: Verification document holds no secrets
docs/google-verification.md SHALL hold no secret (no client secret, password, token
or API key) and no email address: it names the support and developer contact emails
only as the developer's choice.

#### Scenario: GSI-30 nothing private
- **WHEN** docs/google-verification.md is read in the repository
- **THEN** there is no client secret, password, token, API key or email address in it,
  and the branding step says which emails to enter without writing them out

### Requirement: Scope justification
docs/google-verification.md SHALL give the scope justification to enter for
youtube.force-ssl: each ChatterSyn feature that needs it (reading live chats, sending
the messages the user types, the moderation the user chooses, following the user's own
stream, and editing its title and category), and why a narrower YouTube scope isn't
enough (youtube.readonly can't send, moderate or edit).

#### Scenario: GSI-21 justification text
- **WHEN** the developer reaches the scope step
- **THEN** the document gives the justification text, naming each feature that needs
  youtube.force-ssl and why youtube.readonly isn't enough

### Requirement: Demo-video script
docs/google-verification.md SHALL give the script of the demo video Google asks for: a
sign-in that starts at ChatterSyn's File → "Connect YouTube Account…" and goes through
the consent screen in English, with ChatterSyn's name on it and the client ID shown in
the browser's address bar; then, in ChatterSyn, each feature the scope justification
names.

#### Scenario: GSI-22 demo video
- **WHEN** the developer reads the demo-video script
- **THEN** it tells them to show the consent screen in English with ChatterSyn's name
  and the client ID in the address bar, then each feature the scope justification
  names

### Requirement: Consent-screen logo
packaging/google-consent-logo.png SHALL be ChatterSyn's logo as a 120×120 PNG,
rendered from packaging/icon.svg with the other rendered icons and carrying the SVG's
fingerprint like them, so the test suite's logo test fails when it is stale. The
checklist's branding step SHALL say to upload it, and
that changing the logo after verification means Google checks the app again.

#### Scenario: GSI-23 logo file
- **WHEN** packaging/google-consent-logo.png is checked
- **THEN** it is 120×120 pixels and carries the fingerprint of the current
  packaging/icon.svg, so the logo test passes

#### Scenario: GSI-24 logo in the branding step
- **WHEN** the developer reaches the branding step
- **THEN** it says to upload packaging/google-consent-logo.png, and that a later logo
  change makes Google check the app again

### Requirement: Reminder when the logo changes
`scripts/replace_logo.py apply` SHALL render packaging/google-consent-logo.png with the
other icons and end with a reminder to upload it on the consent screen, after which
Google checks the app again. The /replace-logo skill's report SHALL repeat that
reminder.

#### Scenario: GSI-34 logo replaced
- **WHEN** the developer replaces the logo with /replace-logo
- **THEN** packaging/google-consent-logo.png is rendered from the new SVG, and the
  output reminds them to upload it on the consent screen, where Google checks the app
  again

### Requirement: Quota-extension request
docs/youtube-quota-extension.md SHALL hold the answers for Google's YouTube
quota-extension form: what ChatterSyn is; every YouTube API method it calls, with its
cost, the quota pool it uses and how often it runs, including the Dashboard's calls
(the title and category save at 51 units, the category list, the subscriber count
every 10 minutes while shown, and the likes the stream check reads); the per-user daily
cost for the 2026-11-09 draft's two usage profiles, recomputed with those calls: the
typical streaming day (the Stream tab and two channel tabs, the app open 4 hours, one
2-hour stream) with the panel shown during the stream, one title-and-category save and
one category-list read; and tabs left open for 24 hours with the panel shown the whole
time and no save; the quota asked for, as a marked placeholder with how to work it out (the
expected users times the typical per-user cost, plus headroom); and how the data is
handled.

#### Scenario: GSI-25 Dashboard calls
- **WHEN** the developer reads the request's list of YouTube API methods
- **THEN** it includes the Dashboard's calls with their costs, the per-user daily cost
  of both usage profiles counts them, and the quota asked for is a placeholder with how
  to work it out

### Requirement: Quota-extension request holds no secrets
In docs/youtube-quota-extension.md, each value only the developer can fill in SHALL be
a placeholder written `[PLACEHOLDER: …]`: the Google Cloud project number, the
developer or company name, the contact name, email and phone, the demo video link, the
expected daily users, the quota asked for, the current peak daily usage and the
measured streamList reconnect rate. The public OAuth client ID SHALL be written out.
The file SHALL hold no secret and no email address. The archived draft of 2026-11-09
SHALL stay as it is.

#### Scenario: GSI-26 placeholders and no secrets
- **WHEN** the request is read in the repository
- **THEN** each of those values is a `[PLACEHOLDER: …]`, and there is no API key,
  password, token, client secret or email address in it
