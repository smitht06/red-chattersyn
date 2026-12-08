# Design: youtube-dashboard-section

## Decision log

<!-- grillspec: depth=standard council=no budget=15 asked=15 -->

### Open

### Settled

- [x] D1 YouTube section contents — **info + edit own title**: live state, viewers, uptime, title, likes; on the user's own YouTube stream, edit title and category · accepted · alternatives: info only (zero quota); + quick actions (moderator add/remove, 50 units each) · reversible: cheap
  > Facts: viewers/uptime/title already come from the watch's videos.list every 120 s (1 unit); likes = part=statistics on the same call (no extra units); videos.update = 50 units from the shared 10,000/day pool; the API has no ads, raids, slow mode, markers or members-only switch.
- [x] D2 Panel by tab platform — **show what applies**: Twitch sections for the tab's Twitch channel, the YouTube section for its YouTube chat; a YouTube-only tab shows only the YouTube section; without a Twitch account a "Connect Twitch" line replaces only the Twitch sections · accepted · alternatives: keep Twitch first (account + channel required; YouTube only on dual tabs) · reversible: cheap
- [x] D3 Panel name — **"Dashboard"** (header, View menu entry, tab-header button tooltip) · accepted · alternatives: keep "Twitch Dashboard" · reversible: cheap
- [x] D4 Section titles — **Twitch sections keep "Stream info", "Quick actions", "Activity feed"; the new one is "YouTube"** (saved fold state stays valid) · accepted · alternatives: prefix the Twitch ones with "Twitch" (folds saved under old titles forgotten once) · reversible: cheap
- [x] D5 YouTube activity — **in the Activity feed**: Super Chats, Super Stickers, new members, member milestones, gifted memberships, marked YouTube with the amount; the feed shows the tab's Twitch and YouTube events together; a YouTube-only tab gets the feed too; no extra quota · accepted · alternatives: chat only; own list in the YouTube section · reversible: cheap
  > Fact: YouTube user cards exist (enrich_youtube_usercard), so a YouTube entry can open one.
- [x] D6 Position — **Stream info, Quick actions, YouTube, Activity feed** (feed stays last, takes leftover height) · accepted · alternatives: right after Stream info; first · reversible: cheap
- [x] D7 Editable fields — **title and category** (YouTube video categories picked from a list); description and tags kept unchanged · accepted · alternatives: title only; + description · reversible: cheap
  > Fact: videos.update part=snippet needs title + categoryId and clears omitted description/tags, so a save re-sends the current ones (videos.list 1 unit + update 50 units).
- [x] D8 Edit rules — **same as Twitch Stream info**: edited marker, Save / Enter in title, Revert, unsaved edits kept per tab until quit and never overwritten by checks; allowed while the own stream is live or scheduled · accepted · alternatives: live only · reversible: cheap
- [x] D9 Panel header — **"Dashboard — <tab's name>"**: the Twitch channel on Twitch and dual tabs, the YouTube channel's name on YouTube-only tabs; the YouTube section names its own channel · accepted · alternatives: both names on dual tabs (long); just "Dashboard" · reversible: cheap
- [x] D10 Not-live YouTube states — **mirror the tab's YouTube state**: scheduled (start time; title editable if own), offline, ended, "Waiting for quota until …", "Connect YouTube" when ChatterSyn can't read YouTube; last known title shown · accepted · alternatives: one "Not live" line · reversible: cheap
- [x] D11 Subscriber count — **shown; read when the section is shown / tab switched, then every 10 min**, only for the shown tab while the panel is shown (1 unit each, ~6/hour); YouTube's rounded figure; hidden counts say "hidden" · accepted · alternatives: none; with every 2-min check (~30/hour) · reversible: cheap
- [x] D12 Category list region — **the computer's country (system locale), else US**; read once per session (1 unit) · accepted · alternatives: always US · reversible: cheap
- [x] D13 YouTube feed texts — **"sent a Super Chat: $5.00", "sent a Super Sticker: $2.00", "became a member", "member for 6 months", "gifted 5 memberships"**; one entry per gift, recipients' received-membership rows not listed; Super Chat comments stay in chat · accepted · alternatives: include the comment; list recipients too · reversible: cheap
- [x] D14 Feed platform marker — **the platform logo (Twitch / YouTube) at the start of every feed row**, as on chat rows · accepted · alternatives: logo on YouTube rows only; "YouTube:" text prefix · reversible: cheap
- [~] D15 Feed sources and history — **YouTube entries come from any YouTube chat open in the tab (not only the user's own), like Twitch's; each source keeps its last 200 entries (Twitch channel, YouTube chat), merged newest first; empty after a restart** · agent's call · alternatives: one shared 200 cap per tab · reversible: cheap · superseded by D17 (key per YouTube channel, not per chat)
- [x] D16 Data reads — **live state, viewers, uptime, title and likes come from the existing 2-min YouTube check (likes added to that same call); no new polling besides the subscriber count (D11); a save reads the video's current snippet once to keep description and tags** · agent's call (follows D1, D7, D11 and the quota facts) · reversible: cheap
- [x] D17 YouTube feed key — **per YouTube channel** (the stream's channel; a channel tab's feed continues into its next stream, like Twitch per channel); each event recorded once by its YouTube message id · accepted without discussion · alternatives: per live chat (new feed each stream) · reversible: cheap
- [x] D18 Join backlog — **the recent messages YouTube sends on joining a chat go into the feed too** (chat shows them as well); re-sent ones dropped by message id · accepted without discussion · alternatives: only events after joining · reversible: cheap
- [x] D19 Feed order — **by each event's own time, newest first; the time shown is the event's own time** · accepted without discussion · alternatives: arrival order · reversible: cheap
- [x] D20 Unsaved YouTube edits — **belong to the tab's video: kept through "Checking…" and quota waits, dropped when the tab moves to another video or the stream ends** · accepted without discussion · alternatives: carry over to the next video; keep until quit regardless · reversible: cheap
- [x] D21 Membership upgrades — **"upgraded membership to <level>"** · accepted without discussion · alternatives: "became a member"; not listed · reversible: cheap
- [x] D22 Category list — **read the first time the section shows an own editable stream; after a failed read, tried again the next time it is needed; names in the system language, else English** · accepted without discussion · alternatives: read at startup; US English names · reversible: cheap
- [x] D23 Builder-check facts and small rules — **the category field shows the video's category from the tab's existing reads (videos.list snippet, no extra units); reads count in the pool the youtube-quota rules give them (public reads on the user's API key when there is one, else the shared pool; saves always the shared pool); a subscriber read waits until the stream's channel is known, is skipped while its pool is used up, and a failed one keeps the last count until the next 10-min try; the channel name shows in every state (D9); no title line when no title is known; "upgraded membership" when YouTube names no level** · agent's call · reversible: cheap
- [x] D24 Builder re-check rulings — **(a) until the category list is read (or when the video's category is not in it) the category field is empty and cannot be changed, the title stays editable and saves; (b) an own stream stays editable while ChatterSyn re-checks it, waits for quota or reports its chat unavailable, as long as its last known state was live or scheduled (follows D20); (c) the not-live texts mirror the tab's YouTube states (looking for the stream, scheduled, offline, ended, not found, chat unavailable, quota wait, sign-in needed), wording "Waiting for YouTube quota until <time>" refines D10's; (d) the last subscriber count per channel shows at once when the user returns to a tab, then a read follows; reads go on while the YouTube section is folded (D11: "while the panel is shown"); "1 subscriber"; (e) category names: the request asks for the system language and YouTube answers in English when it lacks it; the list read is a public read (key pool when there is a key), skipped while its pool is used up; "needed" = the section shows an editable own stream (panel shown, tab switch, stream becoming editable); (f) title and category saved together show "Title set to X. Category set to Y." on one line, as on Twitch; each call of a save counts when made (1 + 50 units), accepted or not; only a used-up shared pool stops a save, never the estimate; (g) each event's own time = the time Twitch (IRC tmi-sent-ts, EventSub message time) or YouTube (publishedAt) stamped on it; the feed cap drops the oldest by that time; (h) the Settings hotkey label also becomes "Dashboard" (extends D3); the saved binding is kept (same setting key)** · agent's call · reversible: cheap

## Goals / Non-Goals

Goals:
- Show the current tab's YouTube stream in the dashboard panel, in its own collapsible
  "YouTube" section, at no extra quota beyond the subscriber count (D1, D11, D16).
- Let the user fix the title and category of their own YouTube stream with the same
  editing rules as Twitch's Stream info (D7, D8).
- Put YouTube's paid and membership events in the Activity feed next to Twitch's (D5,
  D13-D15).
- Make the panel useful on YouTube-only tabs and without a Twitch account (D2).

Non-Goals:
- YouTube quick actions (moderators, members-only mode, slow mode): the API offers
  almost none of them (D1).
- Editing a YouTube stream's description or tags (D7).
- Super Chat comments in the feed; they stay in chat (D13).
- Showing EventSub-style failure lines or "Grant permission" for YouTube.

## Open questions

- OQ1 (builder re-check) The living twitch-dashboard spec's Purpose and Terms still say
  "Twitch dashboard panel" and list three sections; an archive merges requirement
  blocks only and cannot change them. Recommendation: after archiving, update that
  Purpose and Terms text to match the merged requirements, with the user's OK. Decide
  at archive time; it changes no requirement.
