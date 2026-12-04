# Design: twitch-eventsub-feed

## Decision log

<!-- grillspec: depth=standard council=no budget=15 asked=0 -->

Split from twitch-dashboard-panel on 2026-12-03 (its D8): this change adds follows and
channel-point redemptions to the dashboard panel's activity feed through a new EventSub
WebSocket service. Grill it after twitch-dashboard-panel ships; it builds on that panel's feed.

Facts found (2026-12-03):
- No EventSub in the app today (pins are polled). IRC already delivers subs/resubs/gifts/raids/cheers.
- Follows and channel-point redemptions without a message never come through IRC.

### Open

- [ ] Q1 Which EventSub events (follows, redemptions; maybe hype train, polls, predictions, ad break begin)
- [ ] Q2 Which source wins for subs/raids/cheers: keep IRC, or move them to EventSub (dedup rules)
- [ ] Q3 Which permission level gets the new scopes (e.g. channel:read:redemptions) and how existing users re-grant
- [ ] Q4 Mods on someone else's channel: which events they can get (follows yes via moderator:read:followers; redemptions broadcaster-only)
- [ ] Q5 Connection lifecycle: one connection for all open tabs' channels vs only the current tab; reconnect/keepalive handling

### Settled
