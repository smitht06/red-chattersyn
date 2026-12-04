# Design: twitch-eventsub-feed

## Decision log

<!-- grillspec: depth=standard council=no budget=15 asked=11 -->

Split from twitch-dashboard-panel on 2026-12-03 (its D8): this change adds follows and
channel-point redemptions to the dashboard panel's activity feed through a new EventSub
WebSocket service. Grill it after twitch-dashboard-panel ships; it builds on that panel's feed.

Facts found (2026-12-03):

- No EventSub in the app today (pins are polled). IRC already delivers subs/resubs/gifts/raids/cheers.
- Follows and channel-point redemptions without a message never come through IRC.

Facts found (2026-12-04, Twitch EventSub docs + code):

- WebSocket transport: wss://eventsub.wss.twitch.tv/ws; user access tokens only; at most 3
  connections per user+client id; 300 enabled subscriptions per connection; total cost 10
  (authorized subscriptions cost 0); a subscription must be created within 10 s of the
  welcome message or Twitch closes the connection (4003); keepalive 10-600 s; session_reconnect
  gives a reconnect_url about 30 s ahead, subscriptions carry over, keep the old socket until
  the new welcome; revocations: user_removed, authorization_revoked, version_removed.
- channel.follow v2: condition broadcaster + moderator_user_id, scope moderator:read:followers,
  broadcaster OR moderator. That scope is already in the "Chat + moderate" level (auth.py).
- channel.channel_points_custom_reward_redemption.add v1: broadcaster only,
  channel:read:redemptions (or :manage:); payload user, reward title/cost/prompt, user_input,
  status. Automatic rewards (highlight, unlock emote, Power-ups): separate type, no title.
- Broadcaster-only, each a new scope: hype train v2 (channel:read:hype_train), polls
  (channel:read:polls), predictions (channel:read:predictions), ad break begin (channel:read:ads),
  channel.subscribe (channel:read:subscriptions), channel.cheer (bits:read). Broadcaster or
  moderator: shoutouts (moderator:read:shoutouts, or the manage scope we have), Shield mode
  begin/end (moderator:read:shield_mode, or the manage scope we have).
- So a moderator on someone else's channel can get follows but never redemptions (was Q4: a fact).
- Chat shows a redemption with text as a plain message (no reward marker); none without text.
- websockets is already a dependency (IRC). The dashboard already knows broadcaster/moderator
  per channel. The feed keeps 200 entries per channel and records every channel's events.

### Open

(none)

### Settled

- [x] D1 Events — **follows, custom channel-point redemptions, automatic rewards & Power-ups, hype train start/end** · user · alternatives: follows + custom redemptions only (no extra permission for hype train); polls, predictions, ad breaks, shoutouts (not chosen) · reversible: cheap
- [x] D2 Subs/gifts/raids/cheers source — **keep them from chat (IRC); EventSub only for what IRC lacks** · accepted · alternatives: EventSub on own channel (broadcaster-only, 2 more permissions, dedup rules) · reversible: cheap
- [x] D3 Channels and lifetime — **every open tab's channel where the user is broadcaster or moderator, whether or not the panel is shown; one connection while signed in** · accepted · alternatives: only while the panel is shown (misses events while hidden); only the current tab (misses other tabs, re-subscribes per switch) · reversible: cheap
- [x] D4 Automatic rewards use event type v1 — **v1, because v2 drops Power-ups and D1 asked for them** · agent's call (follows from D1) · alternatives: v2 (no Power-ups) · reversible: cheap
- [x] D5 Redemptions are **read-only** in the feed — fact: Twitch lets an app complete/refund only redemptions of rewards that app created (was Q10) · fact · reversible: n/a
- [x] D6 Permissions — **channel:read:redemptions + channel:read:hype_train join the "Chat + moderate + my channel" level, named in its chooser text; existing logins keep working and the Activity feed shows a "Grant permission" link on the user's own channel while either is missing; no forced reconnect** · accepted · alternatives: "Chat + moderate" level (mods asked for unusable permissions); a new fourth level · reversible: costly (scopes in users' saved logins)
- [x] D7 Chat rows — **follows, redemptions (custom + automatic) and hype trains also appear as chat rows, not only in the feed** · user · alternatives: feed only (recommended; no flood risk in chat); redemptions + hype in chat, follows feed-only · reversible: cheap
- [x] D8 Follow floods — **plain entries in the shared 200-entry cap; no collapsing** · accepted · alternatives: collapse bursts ("37 new followers"); separate cap for follows · reversible: cheap
- [x] D9 Failures — **a dismissable status line in the Activity feed section names what is unavailable and Twitch's reason; ChatterSyn keeps retrying in the background and clears the line on success** · accepted · alternatives: log only; chat row in the tab · reversible: cheap
- [x] D10 Duplicate text — **the chat row leaves the user's text out ("alice redeemed Hydrate (500 points)"); the text keeps showing as the user's own chat message from IRC, as today; the feed entry includes the text; no matching between IRC and EventSub** · accepted · alternatives: merge into the chat message (match user/reward/text, either may arrive first); row with the text (shows twice) · reversible: cheap
- [x] D11 Chat-row switches — **Settings → General gets "Show follows / channel-point redemptions / hype trains in chat", one per type, all on by default; the feed keeps every entry regardless** · accepted · alternatives: follows switch only; no switches · reversible: cheap
- [x] D12 OBS overlay — **the new rows do not appear in the browser source overlay; it stays as today** · accepted · alternatives: redemptions + hype trains only; all three · reversible: cheap
- [x] D13 Texts — **as proposed: "alice followed"; "alice redeemed Hydrate (500 points)" (feed adds the user's text); automatic rewards: "highlighted their message (N points)", "sent a message in sub-only mode (N points)", "unlocked a random sub emote X (N points)", "unlocked the emote X (N points)", "unlocked a modified emote X (N points)", "sent a message effect (Power-up)", "gigantified an emote (Power-up)", "sent a celebration (Power-up)"; "Hype train started" (Golden Kappa Train / Treasure Train named so); "Hype train ended at level N"** · accepted · alternatives: shorter, without costs or the Power-up label · reversible: cheap
- [x] D14 Follows' permission — **a login without moderator:read:followers (the "Chat" level) gets the same "Grant permission" link for follows, on any channel where the user is broadcaster or moderator (extends D6)** · agent's call · alternatives: skip follows silently · reversible: cheap
- [x] D15 Chat rows — **shown in every tab of that channel, styled like the existing sub/raid rows; clicking a follow or redemption row or feed entry opens the user card like other entries; hype train entries have no user and do nothing on click** · agent's call (matches existing rows and the dashboard feed spec) · reversible: cheap
- [x] D16 Subscription lifecycle — **subscriptions are added when a channel tab opens or the user becomes its broadcaster/moderator, removed when its last tab closes; the connection closes on sign-out/Disconnect; reconnects follow Twitch's session_reconnect and retry with backoff after failures; hype train uses v2** · agent's call (follows from D3, D9 and the Twitch rules) · reversible: cheap
- [x] D17 Duplicates — **Twitch's message id identifies an event; a repeat delivery is dropped, a new follow after an unfollow is a new event** · agent's call (needed for "record each event once"; builder-check) · reversible: cheap
- [x] D18 Lost role — **when Twitch chat reports the user as no longer a channel's moderator, that channel's follows stop (it is no longer a watched channel, D3)** · agent's call (builder-check) · reversible: cheap
- [x] D19 Failure reasons — **"no connection to Twitch", "channel not found", Twitch's own message for refusals, and "the channel no longer exists" / "access was withdrawn" / "Twitch no longer offers this event" for revocations; <What> names only events the user's role allows in that channel** · agent's call (wording under D9; builder-check) · reversible: cheap
- [x] D20 Retry schedule — **first retry after about 5 s, doubling per failed try, at most 5 minutes apart** · agent's call (bounds for D16's backoff; builder-check) · reversible: cheap
- [x] D21 Missing permission — **events without a granted permission are not requested from Twitch and show no failure line, only the Grant link; the link asks for "my channel" when the broadcaster lacks a redemption or hype train permission, else "Chat + moderate"** · agent's call (precises D6/D14; builder-check) · reversible: cheap
- [x] D22 Failure line details — **one line per channel, for its latest failure; it names only events the login has permission for (none: no line); a dismissed line shows again for a new failure after recovery or with a different reason; the Grant link disappears once every needed permission is held; chat-row switches apply at once** · agent's call (builder re-check; precises D9, D6, D11) · reversible: cheap

## Goals / Non-Goals

Goals:

- Follows, channel-point redemptions, automatic rewards, Power-ups and hype trains in
  the chat and in the dashboard's Activity feed (D1, D7).
- One EventSub connection for every watched channel, panel shown or not (D3, D16).
- Existing logins keep working; new permissions come through a "Grant permission" link
  (D6, D14).

Non-Goals:

- Completing or refunding redemptions (D5: Twitch allows it only for rewards the app
  created).
- Moving subs, gifts, raids or cheers to EventSub (D2).
- Polls, predictions, ad breaks, shoutouts (not chosen in D1).
- Showing the new rows on the OBS browser source page (D12).
- Collapsing follow floods (D8).

## Open questions

None.
