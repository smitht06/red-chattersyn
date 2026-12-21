# chat-safety Specification

## Purpose

Lets people keep abusive users and words out of their ChatterSyn chats, in every build:
ignore people (which also blocks them on Twitch), hide messages with words they choose,
report people to Twitch or YouTube, and reach the developer. Together these meet App
Review guideline 1.2 for the App Store build.

Terms:

- An **ignored person** is a Twitch or YouTube account on the ignore list. Ignores match
  the account (its Twitch user ID or YouTube channel ID), not its name.
- The **ignore list** is the "Ignored people" list on Settings' "Safety" page.
- A **hidden word** is an entry of the "Hidden words" list on Settings' "Safety" page. A
  message matches it when the entry appears in the message as a whole word (or whole
  words), in any case.
- A **hidden message** is a chat message from an ignored person, or one that matches a
  hidden word.
- The **block permissions** are the Twitch permissions user:read:blocked_users and
  user:manage:blocked_users.
- The **user card** is the card that opens when the user clicks a chatter's name, on
  Twitch or YouTube.
- The **support email** is support@redcyberdragon.net, the address the developer reads
  for ChatterSyn.
- The **current tab** is the tab showing when something happens.
- A Twitch person is **blocked for an account** when ChatterSyn blocked them on that
  Twitch account or found them on its block list.

## Requirements

### Requirement: Ignoring from the user card
The user card of a Twitch or YouTube chatter SHALL have an "Ignore" button, which reads
"Unignore" while that person is ignored; the user's own card SHALL have neither. Ignore
SHALL add the person to the ignore list and at once remove their chat messages and event
rows from every open tab, their messages from the OBS browser source page and their
entries from the Activity feed; moderation rows about them (timeouts, bans, deleted
messages) SHALL stay. ChatterSyn SHALL remember the ignore list across restarts.

#### Scenario: AVF-1 ignore hides at once
- **WHEN** bob has messages in two open tabs and the user presses Ignore on bob's user
  card
- **THEN** bob's messages disappear from both tabs, and his later messages don't show

#### Scenario: AVF-116 already on stream
- **WHEN** bob's message shows on the OBS browser source page and the user ignores bob
- **THEN** bob's message leaves the OBS page

#### Scenario: AVF-117 already in the feed
- **WHEN** the Activity feed has bob's follow and the user ignores bob
- **THEN** the feed no longer shows bob's follow

#### Scenario: AVF-118 moderation rows stay
- **WHEN** a tab shows the row saying bob was timed out and the user ignores bob
- **THEN** that row stays

#### Scenario: AVF-3 a new name
- **WHEN** ignored Twitch user bob renames his account to robert and sends a message
- **THEN** the message doesn't show

#### Scenario: AVF-4 remembered
- **WHEN** the user ignores bob and restarts ChatterSyn
- **THEN** bob is still ignored

### Requirement: Unignoring
Unignore SHALL remove the person from the ignore list: their messages from then on SHALL
show, and the messages hidden while they were ignored SHALL NOT come back.

#### Scenario: AVF-2 unignore
- **WHEN** the user presses Unignore on the card of ignored bob, and bob then sends "hi"
- **THEN** "hi" shows, and none of bob's messages hidden earlier come back

### Requirement: The Safety page
Settings SHALL have a "Safety" page with the "Ignored people" list and the "Hidden words"
list. "Ignored people" SHALL show every ignored person with their platform and last known
name, including the people mirrored from Twitch's block list, and SHALL let the user
remove one, which does what Unignore does.

#### Scenario: AVF-5 the list
- **WHEN** the user has ignored Twitch user bob and the YouTube channel "Spam Bot"
- **THEN** Settings → Safety lists both, each with its platform

#### Scenario: AVF-6 removing from the list
- **WHEN** the user removes bob from "Ignored people" and presses OK
- **THEN** bob is no longer ignored, as after Unignore

### Requirement: Ignoring blocks on Twitch
While the user is signed in to Twitch with the block permissions, ignoring a Twitch
person SHALL also block them on that account, and unignoring a person blocked for that
account (on the card or in the list) SHALL unblock them there. ChatterSyn SHALL block or
unblock only at those moments, or right after a grant (see the accounts capability).
Ignoring a YouTube person SHALL send nothing to YouTube.

#### Scenario: AVF-7 blocked on Twitch
- **WHEN** a user signed in with the block permissions ignores Twitch user bob
- **THEN** bob is also blocked on the user's Twitch account

#### Scenario: AVF-8 unblocked on Twitch
- **WHEN** that user then unignores bob
- **THEN** bob is unblocked on Twitch

#### Scenario: AVF-10 YouTube stays in ChatterSyn
- **WHEN** the user ignores a YouTube chatter
- **THEN** their messages stop showing and nothing is sent to YouTube

### Requirement: A Twitch block or unblock that fails
When a block fails, the person SHALL stay ignored in ChatterSyn only, and the current tab
SHALL get the row "Couldn't block <name> on Twitch: <reason>.". When an unblock fails, or
the person is blocked for an account ChatterSyn can't unblock them on now (signed out,
another account, or no block permissions), the person SHALL still be unignored, and the
current tab SHALL get the row "<name> is still blocked on Twitch: unblock them on
twitch.tv, or they'll be ignored again when ChatterSyn next reads your block list.".

#### Scenario: AVF-9 Twitch can't be reached
- **WHEN** the block request fails because Twitch can't be reached
- **THEN** bob stays ignored in ChatterSyn and the current tab shows "Couldn't block bob
  on Twitch: <reason>."

#### Scenario: AVF-119 unignored while signed out
- **WHEN** carol is blocked for the user's Twitch account, and the user unignores her in
  Settings → Safety while signed out of Twitch
- **THEN** carol is unignored, and the current tab shows "carol is still blocked on
  Twitch: unblock them on twitch.tv, or they'll be ignored again when ChatterSyn next
  reads your block list."

### Requirement: Twitch's block list in ChatterSyn
While the user is signed in to Twitch with the block permissions, ChatterSyn SHALL read
the signed-in account's block list at start and after each Twitch sign-in or grant.
Everyone on it SHALL be ignored, as blocked for that account. A person blocked for that
account who is gone from the list SHALL stop being ignored. A read that fails SHALL
change nothing until the next read.

#### Scenario: AVF-11 blocked on twitch.tv
- **WHEN** the user blocked carol on twitch.tv and starts ChatterSyn signed in with the
  block permissions
- **THEN** carol's messages don't show, and Settings → Safety lists her

#### Scenario: AVF-12 unblocked on twitch.tv
- **WHEN** carol came from the block list, the user unblocks her on twitch.tv and
  restarts ChatterSyn
- **THEN** carol's messages show again and the list no longer has her

#### Scenario: AVF-121 the read fails
- **WHEN** reading the block list fails at start
- **THEN** the ignore list stays as it was

### Requirement: Ignores that stay in ChatterSyn
Ignores made while signed out of Twitch, without the block permissions, under another
account, or whose block failed SHALL stay ignored in ChatterSyn only, and ChatterSyn
SHALL NOT block them later on its own. People blocked for another account SHALL stay
ignored.

#### Scenario: AVF-13 earlier ignores stay in ChatterSyn
- **WHEN** the user ignored Twitch user dave while signed out, then signs in with the
  block permissions
- **THEN** dave stays ignored and isn't blocked on Twitch

#### Scenario: AVF-120 another account
- **WHEN** carol is blocked for Twitch account A, and the user signs in to ChatterSyn as
  account B, whose block list doesn't have her
- **THEN** carol stays ignored

### Requirement: Asking for the block permissions
When the user ignores a Twitch person while signed in to Twitch without the block
permissions, ChatterSyn SHALL ignore them at once and add the grant row "Blocking <name>
on Twitch too needs a new Twitch permission. Grant permission" (the accounts capability
says what a grant does). Signed out of Twitch, ignoring SHALL add no row. ChatterSyn SHALL
NOT ask for the block permissions in any other way.

#### Scenario: AVF-14 ignore without the permissions
- **WHEN** a user whose Twitch sign-in predates this change ignores bob
- **THEN** bob's messages disappear at once and the tab shows "Blocking bob on Twitch too
  needs a new Twitch permission. Grant permission"

#### Scenario: AVF-15 nobody else is asked
- **WHEN** a user whose Twitch sign-in predates this change uses ChatterSyn without
  ignoring anyone
- **THEN** no row or dialog asks them to grant a permission or to sign in again

### Requirement: Hidden words
The "Hidden words" list SHALL start empty, and the user SHALL be able to add entries to it
and remove entries from it. A Twitch or YouTube chat message that matches an entry SHALL
be hidden; the user's own messages SHALL NOT be. A change SHALL apply to messages that
arrive after it, without a restart, and ChatterSyn SHALL remember the list across
restarts.

#### Scenario: AVF-16 whole word, any case
- **WHEN** "Hidden words" holds "darn" and the messages "DARN it", "darning socks" and "oh
  darn." arrive
- **THEN** "DARN it" and "oh darn." are hidden and "darning socks" shows

#### Scenario: AVF-17 empty at first
- **WHEN** the user opens Settings → Safety for the first time
- **THEN** "Hidden words" is empty

#### Scenario: AVF-18 own messages
- **WHEN** the user sends "darn" while "Hidden words" holds "darn"
- **THEN** the user's message shows

### Requirement: Where hidden messages go
A hidden message SHALL NOT show in any tab's chat, on the OBS browser source page or in
the Activity feed, and SHALL NOT trigger a highlight, a mention or their sound. The same
SHALL hold for the rows and feed entries of an ignored person's events (a follow, a
redemption, a Super Chat, a membership) and for those whose text matches a hidden word.
The chat log file SHALL still record hidden messages.

#### Scenario: AVF-19 not on stream
- **WHEN** an ignored person sends a message in the channel the OBS browser source shows
- **THEN** the message doesn't appear on the OBS page

#### Scenario: AVF-20 no highlight
- **WHEN** an ignored person's message mentions the user's name
- **THEN** no highlight, mention or sound happens

#### Scenario: AVF-21 kept in the chat log
- **WHEN** an ignored person sends a message while chat logging is on
- **THEN** the message is in that channel's chat log file

#### Scenario: AVF-22 events of an ignored person
- **WHEN** an ignored person redeems a channel-point reward on the user's channel
- **THEN** neither the chat nor the Activity feed shows it

### Requirement: Reporting from the user card
The user card SHALL have a "Report…" button that opens the person's channel page in the
browser: https://www.twitch.tv/<login> for Twitch, https://www.youtube.com/channel/<channel
ID> for YouTube. The card SHALL show under it how to report there: "To report them, use the
⋮ menu on their Twitch channel page." or "To report them, open About on their YouTube
channel page and use its flag." ChatterSyn SHALL send no report itself.

#### Scenario: AVF-23 Twitch
- **WHEN** the user presses "Report…" on Twitch user bob's card
- **THEN** https://www.twitch.tv/bob opens in the browser, and the card says "To report
  them, use the ⋮ menu on their Twitch channel page."

#### Scenario: AVF-24 YouTube
- **WHEN** the user presses "Report…" on the card of the YouTube channel UC123
- **THEN** https://www.youtube.com/channel/UC123 opens in the browser

### Requirement: Contact in Settings → About
Settings → About SHALL show "Contact:" with the support email, support@redcyberdragon.net,
as an email link and "GitHub Issues" as a link to
https://github.com/smitht06/red-chattersyn/issues, in every build.

#### Scenario: AVF-25 contact links
- **WHEN** the user opens Settings → About
- **THEN** it shows support@redcyberdragon.net and a "GitHub Issues" link
