## Why

Twitch chat never reports follows, channel-point redemptions without text, automatic
rewards, Power-ups or hype trains, so streamers and their moderators miss them in
ChatterSyn's chat and in the dashboard's Activity feed. Twitch delivers these events
only through EventSub.

## What Changes

- A Twitch EventSub WebSocket connection while signed in, receiving follows on every
  open tab's channel where the user is broadcaster or moderator, and redemptions,
  automatic rewards, Power-ups and hype trains on the user's own channel.
- These events appear as chat rows (one switch per type in Settings → General) and in
  the Activity feed; never on the OBS browser source page. A redemption row leaves the
  typed text out, because chat already shows it.
- Two new permissions (channel:read:redemptions, channel:read:hype_train) join the
  "Chat + moderate + my channel" level; existing logins keep working and get a "Grant
  permission" link in the Activity feed.
- Failures show as a self-clearing status line in the Activity feed while ChatterSyn
  retries.

## Capabilities

### New Capabilities

- `twitch-eventsub`: which channels and events ChatterSyn receives, the chat rows and
  their texts, and the chat-row switches.

### Modified Capabilities

- `twitch-dashboard`: the Activity feed lists EventSub events, shows a "Grant
  permission" link for their missing permissions and a status line for failures.
- `accounts`: the "Chat + moderate + my channel" level gains two permissions and a
  longer chooser line.
- `browser-source`: the page leaves out the new rows.

## Impact

New EventSub service beside the Twitch IRC service (the `websockets` dependency is
already in use); Twitch auth scopes and the permission chooser; the dashboard feed and
controller; chat row mapping; Settings → General; the OBS overlay filter.
