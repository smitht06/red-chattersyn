# Design: pinned-messages

## Goals / Non-Goals

Goals: real Twitch pins in one click for broadcasters and moderators; the channel's
current Twitch pin visible above chat; a local pin everywhere else.

Non-Goals: YouTube pins (no official API); showing pins on the OBS browser source;
a /pin command (pinning needs a specific message); seeing pins in channels you don't
moderate (Twitch doesn't allow it).

## Open questions

None.

## Decision log

<!-- grillspec: depth=standard council=no budget=15 asked=11 -->

### Open

### Settled

Facts (2026-11-25): Twitch Helix `GET/PUT/PATCH/DELETE /helix/chat/pins` (GA 2026-05-29); scope
`moderator:manage:chat_messages` (already in SCOPES — no reconnect); caller must be the broadcaster or
a moderator (moderator_id = token user), also to READ the pin; one mod pin per channel, a new pin
replaces it; duration 30–1800 s or omitted = until the stream ends; PUT 409 already pinned, 403 not
allowed, 404 message gone, 429 rate limit. No IRC or EventSub event for pins: polling only. YouTube
Data/Live API has no pin method and no way to read the pinned banner (only the unofficial InnerTube).
Today: right-click → Moderate → Pin shows a local-only banner in the tab (tab.show_pin); /pin /unpin
are stubs.

- [x] D1 YouTube — **real pins are Twitch only; YouTube messages keep the local banner (only you see it)** · accepted · alternatives: YouTube's unofficial InnerTube API (against YouTube terms, can break, risks Google app verification) · reversible: cheap
- [x] D2 What pinning a Twitch message does — **a real Twitch pin every viewer sees (broadcaster or mod only); it replaces any current pin** · accepted · alternatives: local-only banner · reversible: cheap
- [x] D3 Where the pin button is — **a small pin icon on the message under the mouse, at its right; one click pins** · accepted · alternatives: user card button (two clicks), top level of the right-click menu · reversible: cheap
- [x] D4 Showing the current Twitch pin — **a banner above the chat in every tab whose Twitch channel you broadcast or moderate (Stream tab included), checked every 30 s and right after you pin or unpin; channels you don't moderate show no Twitch pin** · accepted · alternatives: only the tab on screen (fewer requests), every 10 s (3× requests) · reversible: cheap
- [x] D5 Unpin — **× on the banner unpins on Twitch for everyone when it's a real pin you may remove; on a local pin it only hides the banner** · accepted · alternatives: × only hides locally · reversible: cheap
- [x] D6 Pin length — **one click pins until the stream ends (Twitch's default); right-click → Moderate → Pin for 1 / 5 / 10 / 30 minutes** · accepted · alternatives: fixed length in Settings, ask every time · reversible: cheap
- [x] D7 Hover button where a real pin isn't possible (YouTube rows, Twitch channels you don't moderate) — **a local pin; the tooltip says only you see it** · accepted · alternatives: no button there · reversible: cheap
- [x] D8 Banner content — **platform icon, the author's name in its colour, the message with emotes as images (long text wraps to 2 lines), and a small grey "pinned by X · 4:12 left" or "until the stream ends"** · accepted · alternatives: name and plain text only · reversible: cheap
- [x] D9 A local pin and a Twitch pin at once — **two rows: the Twitch pin first, then your local pin, each with its own ×** · accepted · alternatives: one banner, newest wins · reversible: cheap
- [x] D10 Commands — **/unpin removes the channel's Twitch pin; /pin stays out and explains to use the pin button** · accepted · alternatives: /pin <text> = Twitch send-and-pin (fixed 20 min); leave both as stubs · reversible: cheap
- [x] D11 OBS browser source — **doesn't show pins in this change** · accepted · alternatives: pin at the top of the overlay · reversible: cheap
- [x] D12 Who counts as "may pin" — **the same Twitch rights check moderation already uses (has_twitch_rights: broadcaster or mod, token has the scope)** · agent's call · alternatives: none sensible · reversible: cheap
- [x] D13 Pin errors (not allowed, message gone, already pinned, rate limit, offline) — **shown like /delete failures: a failure row in that tab's chat** · agent's call · alternatives: status bar only · reversible: cheap
- [x] D14 Rows with no pin button — **system rows and your own message before Twitch has given it its real id (it appears once the id arrives)** · agent's call · alternatives: none · reversible: cheap
- [x] D19 OBS stays as a non-goal only (no requirement): pins never reach the browser source because nothing new sends them · agent's call · alternatives: a guarding requirement · reversible: cheap
- [x] D15 Failure wording — **"Couldn't pin/unpin the message: <reason>." with 403 not allowed, 404 message gone, 409 already pinned, 429 too many pins, else "Twitch said <status>"** · agent's call · alternatives: one generic message · reversible: cheap
- [x] D16 A failed pin check (poll) — **keeps the banner as it was, adds nothing to chat, tries again at the next check** · agent's call · alternatives: clear the row; show an error row (noisy every 30 s) · reversible: cheap
- [x] D17 Banner row source — **Twitch's answer gives name, text, "pinned by"; when the message is in the tab, use its name colour and emotes (incl. 7TV etc.), else default colour and Twitch emotes; the row goes at 0:00; after an accepted pin/unpin the banner updates at once** · agent's call · alternatives: wait for the next check · reversible: cheap
- [x] D18 Several tabs on one channel — **one shared check per channel** · agent's call · alternatives: one check per tab (duplicate requests) · reversible: cheap
