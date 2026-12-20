# ChatterSyn: answers for the YouTube quota extension

Answers to paste into Google's
[YouTube API quota extension form](https://support.google.com/youtube/contact/yt_api_form),
sent as step 7 of [google-verification.md](google-verification.md). They update the
draft of 9 November 2026
(`openspec/changes/archive/2026-11-09-youtube-quota-budget/quota-extension.md`) with
the Dashboard's calls. Nothing here has been submitted. Fill in every placeholder
before sending. Re-check the form's own wording: the question headings below are
grouped by topic, not copied from the form.

No secrets belong in this file or in the form: no OAuth client secret, no API keys, no
tokens, no passwords.

## Placeholders only the developer can fill in

| Item | Value |
| --- | --- |
| Google Cloud project number | `[PLACEHOLDER: project number, from the Cloud console's project picker]` |
| Developer / company name | `[PLACEHOLDER: developer or company name]` |
| Contact name | `[PLACEHOLDER: contact name]` |
| Contact email | `[PLACEHOLDER: contact email]` |
| Contact phone | `[PLACEHOLDER: contact phone]` |
| Screencast / demo video link | `[PLACEHOLDER: demo video link; show sign-in, the Stream tab, a channel tab, a live chat, sending a message, the Dashboard's title and category save, the quota-wait message]` |
| Expected number of daily active users | `[PLACEHOLDER: expected daily users]` |
| Quota being requested (units/day) | `[PLACEHOLDER: quota asked for: expected daily users × 1,483 (the typical streaming day below), plus headroom]` |
| Current peak daily usage seen in the Cloud console | `[PLACEHOLDER: current peak daily usage, from IAM & Admin → Quotas, YouTube Data API v3]` |
| Measured streamList reconnect rate | `[PLACEHOLDER: streamList reconnect rate, measured on a real 2-hour stream; see the typical day's assumptions]` |

The OAuth client ID is public and the same as in the app:
`449926753228-i28f73kahf4hv37vg3th7oep7fsn7l02.apps.googleusercontent.com`.

## What ChatterSyn is

ChatterSyn is a free, open-source desktop chat client (Python and Qt, for macOS,
Windows and Linux; its Mac App Store version uses the same sign-in). It shows Twitch and
YouTube live chat in one window and has one input box that sends a message to both
chats. Source: https://github.com/smitht06/red-chattersyn, site:
https://chattersyn.redcyberdragon.net.

There is no ChatterSyn server that sees user data. Each user's copy of the app talks to
YouTube directly from their own computer. The only server is a small sign-in relay that
exchanges and renews Google tokens and stores nothing (see the privacy policy at
https://chattersyn.redcyberdragon.net/privacy).

Every signed-in user of the app uses the same Google Cloud project's quota (10,000
units/day by default), because the app ships one built-in OAuth client. A user can
optionally enter their own API key. Their public reads then count against the key's own
project, not ours. A user can also sign in with their own Google Cloud project
(Settings → Accounts → YouTube: advanced); none of their calls then count against ours.

## Why the app uses the YouTube Data API

- Read a live chat the user has open (a stream, a channel's current stream, or their
  own stream).
- Send the message the user types into that chat.
- Find out when a channel or the user's own broadcast goes live, so the chat tab
  attaches by itself.
- Show the stream title, viewer count and uptime above the chat.
- Show chatters' display names (the streaming chat feed carries only channel ids).
- Show a chatter's subscriber count on their user card, and let the user ban, time out
  and unban a chatter in their own stream's chat from it.
- Show the stream's likes and the channel's subscriber count in the Dashboard panel, and
  let the user change their own stream's title and category there.

OAuth scope requested: `https://www.googleapis.com/auth/youtube.force-ssl` (one scope;
needed for liveChatMessages.insert, liveChatBans and videos.update, and for reading the
user's own broadcast with `mine=true`).

## Every YouTube API method the app calls

Unit costs are those of Google's quota table
(developers.google.com/youtube/v3/determine_quota_cost, checked 12 December 2026), as
the app counts them
(`services/youtube/api.py`). "Key" means the call uses the user's own API key when one
is set and works (otherwise the sign-in, which is the shared project quota). "Sign-in"
means it is always made with the user's OAuth token and counts against the shared
project.

| Method | Cost | Credential | When it runs |
| --- | --- | --- | --- |
| `channels.list` (`forHandle` or `id`, part contentDetails/snippet/statistics) | 1 | Key | Once when a channel tab starts or after the quota resets (deep scan). Not on a normal re-check. Exception: a channel with no public uploads has nothing remembered, so every check is this lookup plus a 404 `playlistItems.list` (2 units). Also once each time the user opens a YouTube chatter's user card, for the chatter's subscriber count. |
| `channels.list` (`id`, part contentDetails/snippet/statistics) for the Dashboard | 1 | Key | The subscriber count of the tab on screen while the Dashboard panel is shown: when it is shown, on a tab switch, when the tab's channel becomes known, then every 10 min. Never while the quota is used up. |
| `playlistItems.list` (uploads playlist) | 1 | Key | Deep scan: one call per page of 50 uploads, at most 10 pages, stops early when a live video is found. Every re-check of a channel tab: one page only. |
| `videos.list` (liveStreamingDetails and snippet, up to 50 ids; one id with statistics for the stats refresh) | 1 | Key; sign-in for the Stream tab | Deep scan: one call per page of 50. Re-check: one call, only when the newest page changed or a video on it is upcoming/live. Video-URL tabs: one call per check. Stats refresh while a stream is read: every 120 s. Its statistics carry the likes the Dashboard shows, so the likes cost nothing extra. |
| `channels.list` (`part=snippet`, up to 50 ids) | 1 | Key | Display names of chatters not seen yet this session; first messages are held 0.3 s so one call covers a burst. Names are cached in memory until the app closes. |
| `channels.list` (`mine=true`) | 1 | Sign-in | Once after sign-in or reconnect, for the user's own name and channel id. |
| `liveBroadcasts.list` (`mine=true`) | 1 | Sign-in | The Stream tab (the user's own broadcast), every 2 min while no broadcast is live; every 30 s from 5 min before to 15 min after a scheduled start. |
| `liveChatMessages.streamList` (gRPC) | 5 per connection | Key, or sign-in for the Stream tab | Once per live chat read, plus one per reconnect. No per-message cost. This is the normal way chat is read. |
| `liveChatMessages.list` (REST) | 5 per poll | Sign-in | Fallback only: after 3 consecutive gRPC failures for a signed-in user. At most one poll every 12 s (up to 1,500 units/hour while it is in use). See "Known risk". |
| `liveChatMessages.insert` | 20 | Sign-in | One call per message the user sends to YouTube. |
| `liveChatBans.insert` | 200 | Sign-in | A ban or timeout the user chooses on the user card. |
| `liveChatBans.delete` | 200 | Sign-in | An unban the user chooses on the user card. |
| `videoCategories.list` (part snippet, the user's region and language) | 1 | Key | The Dashboard's category list: once per session, when the panel first shows the user's own live or scheduled stream; again only after a failed read. Never while the quota is used up. |
| `videos.update` (part snippet) | 50 | Sign-in | The Dashboard's Save of the user's own stream's title and category: one `videos.list` (1 unit, sign-in) reads the current snippet, then this call writes it back, so a save costs 51 units. Only when the user clicks Save; one save at a time. |

`search.list` is not called by the app (a helper for it exists in the code but nothing
uses it). The app does not use `videos.rate`, `commentThreads`, `subscriptions`,
uploads or any write method other than the three live chat ones above and the
Dashboard's `videos.update`.

### How often the checks run (code: `schedule.py`, `resolver.py`, `service.py`, `ui/youtube_dashboard_controller.py`)

A channel or video tab that is not live checks again on this schedule:

| Situation | Check interval |
| --- | --- |
| Tab on screen, nothing scheduled | Every 2 min for the first 30 min offline, then every 5 min |
| Tab on screen, a scheduled stream is known | Every 15 min until 5 min before the start, then every 30 s until 15 min after it, then back to 2 min / 5 min |
| Tab not on screen (another tab selected, or window minimized) | Every 15 min |
| Channel handle/id not found | Every 15 min, on screen or not |
| The user's own Stream tab (`mine:`) | Every 2 min, hidden or not; 30 s from 5 min before to 15 min after a scheduled start |
| Channel or video tab brought on screen | One check at once if the last check is over 60 s old (so tab switching costs at most about one check per minute). Not for the Stream tab or a not-found channel, which keep their own rhythm. |
| Live stream being read | No checks; stats refresh `videos.list` every 120 s, which also brings the likes the Dashboard shows |
| Dashboard panel shown | The subscriber count of the tab on screen: once when shown, on a tab switch, then every 10 min. The category list: once per session, for the user's own live or scheduled stream. Neither while the quota is used up. |
| Dashboard Save clicked | One `videos.list` and one `videos.update` (51 units); one save at a time |
| Quota used up | No calls at all until the reset (midnight Pacific plus a random 1 to 10 min), then one fresh deep scan |

A check on a channel the app already knows costs 1 unit (one `playlistItems.list` page)
when the newest uploads are unchanged, and 2 units when a video on the page is upcoming
or live (it also reads `videos.list`). The first check of a channel, and the first after
a quota reset, is a deep scan: 3 units for a channel with up to 50 uploads, at most 21
units (1 + 10 pages x 2) for a long catalogue.

Before the quota work of November 2026, an idle channel tab polled every 60 s and
rescanned the whole uploads list each time: 4,320 to 30,240 units per tab per day while
offline (1,440 checks x 3 to 21 units), and up to 60,480 while a stream was scheduled
(checked every 30 s). That is why the shared project quota ran out.

## Per-user daily cost

The figures are computed from the intervals above and from the unit costs in the table.
The idle-tab figures were also reproduced by the project's tests, which run the real
resolver and schedule for 24 simulated hours against a fake API that counts calls
(`test_idle_channel_tab_day_budget` in `tests/test_youtube_service.py`). The
Dashboard's figures follow from its 10-minute timer and the costs above.

### Worst case: tabs left open and idle for 24 hours, the Dashboard shown the whole time

| Left open 24 h | Units/day |
| --- | --- |
| One channel tab on screen, typical channel | about 300 (15 checks in the first 30 min + 282 at 5 min = 297, plus a 3-unit scan) |
| Same, every re-check also reads `videos.list` (a video upcoming without a start time) | 597 |
| Same, channel with no public uploads (every check is a lookup plus a 404) | 596 |
| One channel tab not on screen | about 99 (96 checks plus the scan), at most 195 |
| A channel tab whose handle is not found | 96 |
| The user's own Stream tab, no broadcast (checked every 2 min, on screen or not) | 720 |
| The Dashboard shown all day (the subscriber count of the tab on screen, every 10 min; key-eligible) | 144 |
| **Combined worst case: Stream tab + one on-screen channel tab + the Dashboard** | **720 + about 300 + 144 = about 1,164, at most 720 + 597 + 144 = 1,461** |
| Each further (hidden) channel tab | about 99 each, at most 195 |

Only one tab is on screen at a time, so there is at most one on-screen channel tab. The
bound of 600 units/day (597 and 596 above) is per on-screen channel tab and is
consistent with the test's <= 600 limit. The Stream tab is checked every 2 minutes
whether it is on screen or not, so it adds its 720 on top, and every hidden channel tab
adds about 99 to 195. The Dashboard reads one subscriber count every 10 minutes for the
tab on screen, however many tabs are open: 144 a day. It reads its category list only
while the user's own stream is live or scheduled, so not on an idle day, and it saves
only when the user clicks Save. A user with a Stream tab, one on-screen channel tab,
three hidden channel tabs and the Dashboard shown would spend about 720 + 300 + 144 +
3 x 99 = 1,461 units on an idle day, at most 720 + 597 + 144 + 3 x 195 = 2,046.

### Typical day for a user who streams: one Stream tab and two channel tabs, app open 4 hours, one 2-hour stream, the Dashboard shown during it

Assumptions (change them if your usage data says otherwise):

- No personal API key is set, so every call counts against the shared project. With a
  key, the rows marked "key-eligible" move to the user's own project.
- The user goes live 30 min after opening the app, streams 2 h on the Stream tab, and
  the app stays open 90 min after the stream.
- The two channel tabs are other channels that stay offline all day. Each is on screen
  1 h and hidden 3 h, and is selected 3 times. On-screen checks are counted at the
  2-min rate for the whole hour (the slower 5-min rate is not assumed). The deep scan
  is counted at the 21-unit maximum.
- 150 different people chat during the stream, arriving so that names are looked up in
  about 100 calls (many calls cover only one or two new people).
- The user sends 50 messages to YouTube during the stream.
- The chat stream reconnects once every 10 minutes (13 connections, counting the
  first). This is an assumption, not a measured figure.
- The Dashboard is shown on the Stream tab for the whole stream: it reads the user's
  subscriber count every 10 minutes (12 reads). It reads the category list once, and
  the user saves a new title and category once.
- No bans or timeouts, no scheduled broadcast, no user cards opened (1 unit each).

| Item | Method | Calculation | Units |
| --- | --- | --- | --- |
| Stream tab, before and after the stream | `liveBroadcasts.list` | 16 checks before going live + 45 after (90 min / 2 min), 1 each | 61 |
| Own channel name | `channels.list` mine | once | 1 |
| Viewer count, uptime and likes refresh | `videos.list` | 120 min / 2 min | 60 |
| Reading the chat | `streamList` | 13 connections x 5 | 65 |
| Chatter names (key-eligible) | `channels.list` | about 100 calls | 100 |
| Sending | `liveChatMessages.insert` | 50 x 20 | 1,000 |
| Two channel tabs (key-eligible) | `playlistItems.list`, `videos.list`, `channels.list` | per tab: scan 21 + 30 on-screen checks + 12 hidden checks + 3 at-once checks = 66; two tabs | 132 |
| Dashboard subscriber count (key-eligible) | `channels.list` | 120 min / 10 min | 12 |
| Dashboard category list (key-eligible) | `videoCategories.list` | once | 1 |
| Dashboard save of the title and category | `videos.list` + `videos.update` | 1 + 50, once | 51 |
| **Total** | | | **1,483** |

What drives it: sending (1,000 of 1,483) is the user's own typing and is the most
expensive single call after bans. Everything else adds up to 483 units, 64 of them the
Dashboard's (51 for the one save). If the user has their own API key set, 245 of those
units (names, the channel tabs, the subscriber counts and the category list) move to
the key's project and 1,238 stay on ours.

Other reference points:

- A user who only watches (no stream of their own, 4 h, two channel tabs, one chat read
  for 2 h, no sending): about 132 + 60 + 65 + 100 = 357 units, and 369 with the
  Dashboard shown while they read (12 subscriber reads).
- A signed-in user with the app open and idle all day, one on-screen channel tab and no
  Stream tab: about 300 units, worst case 597; with the Dashboard shown all day, about
  444, worst case 741.
- Each ban or timeout costs 200 units, each message sent 20, each Dashboard save 51.

### Why a larger quota is needed

At the default 10,000 units/day, the typical streaming day above (1,483 units) fits 6
users per day, and a user with a Stream tab and an on-screen channel tab left idle with
the Dashboard shown (about 1,164 to 1,461 units) fits about 6 to 8. Only a user with a
single idle on-screen channel tab and no Stream tab (about 300 units, 444 with the
Dashboard shown) fits about 22 to 33. These counts are across everyone who signs in
with the built-in client. Expected users: `[PLACEHOLDER: expected daily users]`. Quota
requested:
`[PLACEHOLDER: quota asked for: expected daily users × 1,483 for streamers (about 300 for viewers with no Stream tab), plus headroom]`
units/day.

## What ChatterSyn does to keep usage low

- Idle checks follow the schedule above instead of every 60 s, with the check rate
  depending on the tab being on screen, a known scheduled start, and how long the
  channel has been offline.
- A channel's uploads playlist is remembered after the first scan; re-checks read one
  page, and one `videos.list` only when something on it changed or is upcoming or live.
- A user's own API key (optional) is used first for public reads, so users who set one
  spend their own quota, not the shared one.
- The app keeps track of used-up quota per credential, using Google's reset time
  (midnight Pacific), shows when reading resumes, makes no calls while a pool is used
  up, and starts again by itself after the reset with a random 1 to 10 min delay so
  users do not all return at once.
- Quota bookkeeping uses the true costs (a ban is 200 units, a title and category save
  51).
- The Dashboard reads nothing about the video itself: live state, viewers, uptime,
  title, likes and category come from the checks the tab already makes, and its
  Activity feed's YouTube entries (Super Chats, memberships) come from the chat stream.
  It reads the subscriber count only for the tab on screen, only while the panel is
  shown, every 10 minutes, and never while the quota is used up. It reads the category
  list once per session, and it saves one change at a time, only when the user clicks
  Save.

## Known risk to disclose

- If streaming (gRPC) reads fail three times in a row for a signed-in user, the app
  falls back to polling `liveChatMessages.list`: 5 units per poll, at most one per
  12 s, so up to 1,500 units per hour for that user while it lasts (more when it drains
  extra pages). It is a fallback, and the app stays on REST for that chat until the
  chat ends or a REST call fails (then it tries gRPC again). We have no measured rate of
  how often this happens. This is the largest uncontrolled cost in the app.
- The stats refresh, the name lookups and the stream reconnects during a live stream
  are the assumed part of the typical day: they haven't been measured on a real stream.

## Data handling and policy compliance

All of this matches https://chattersyn.redcyberdragon.net/privacy (last updated
12 December 2026); re-read it before submitting.

- Use of Google data is limited to the features listed above. Not used for advertising,
  not sold, not shared. The app's use and transfer of information received from Google
  APIs adheres to the Google API Services User Data Policy, including the Limited Use
  requirements.
- No ChatterSyn server stores YouTube data. Chat messages go from YouTube to the user's
  computer only.
- Sign-in tokens are kept in the operating system's credential store (macOS Keychain,
  Windows Credential Manager, Secret Service on Linux). If there is none, the app says
  so and keeps them in a file in its settings folder that only the user's account can
  read. The user can disconnect in Settings → Accounts, which deletes them and asks
  Google to revoke the app's access, and can revoke access in their Google Account.
- The sign-in relay only passes the one-time code and the refresh request to Google,
  adds the app's credential, and does not store or log tokens.
- YouTube display names and the Dashboard's subscriber counts are held in memory until
  the app closes. A title or category the user saves in the Dashboard goes from their
  computer straight to YouTube.
- The user can have chat saved to local text files (on by default, switch in
  Settings → General). Logs of YouTube chats are deleted automatically after 30 days
  (the YouTube API Services limit on keeping API data), and images (avatars, badges) in
  the local cache are removed after 30 days.
- The privacy page links the YouTube Terms of Service and the Google Privacy Policy,
  and sign-in uses Google's own consent screen.

## Items to double-check before submitting

- Re-check the unit costs against Google's quota table.
- Fill in every placeholder; do not paste secrets.
- Measure a real 2-hour stream (number of streamList connections, name lookups,
  messages sent) and replace the assumptions in the typical-day table.
- Confirm the OAuth consent screen, privacy policy URL and the demo video match what
  the form asks for, and that the app is published to production
  ([google-verification.md](google-verification.md), step 1).
