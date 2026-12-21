# Twitch Helix and EventSub gotchas

Moved here from the project memory block in AGENTS.md (app-store-view-only-and-fixes,
2026-12-20) to make room; each line is unchanged, with the change that found it.

- Helix /users/follows is gone: follow checks use /channels/followers?user_id=, need
  moderator:read:followers and broadcaster/mod rights (twitch-usercard-follows)
- Helix lists of moderators (/moderation/moderators) and VIPs (/channels/vips) answer
  only the broadcaster's token; mods get a refusal (twitch-helix-mod-commands)
- Helix /streams returns nothing for an offline channel; offline title/category come
  from GET /channels?broadcaster_id= (any user token, no scope) (twitch-dashboard-panel)
- Helix cannot read a pending raid (only start/cancel); the app can only show raids it
  started itself as pending (twitch-dashboard-panel)
- Twitch lets only the client id that created a channel-point reward complete/refund its
  redemptions; ChatterSyn can't manage rewards made on Twitch (twitch-eventsub-feed)
- EventSub redemptions, hype train, polls, predictions, subs, cheers and ad breaks are
  broadcaster-only; a moderator's token gets follows, shoutouts, shield mode
  (twitch-eventsub-feed)
