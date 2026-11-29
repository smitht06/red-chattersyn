## Why

Mods and streamers want to see what's pinned in their Twitch chat and pin a message
quickly. Today ChatterSyn only has a local banner (right-click → Moderate → Pin) that
viewers never see, and pins made on Twitch never show up. Twitch's pinned-chat API
(generally available since May 2026) makes real pins possible; YouTube's API has none.

## What Changes

- A pin icon on the message under the mouse: one click pins it on Twitch for every
  viewer (broadcaster or mod), until the stream ends. Right-click offers 1, 5, 10 or
  30 minutes. Where a real pin isn't possible (YouTube, channels you don't moderate)
  the icon makes a local pin only you see.
- A banner above the chat shows the channel's current Twitch pin, checked every
  30 seconds, with who pinned it and the time left; a local pin shows as a second row.
- × on the banner unpins (on Twitch for a real pin); `/unpin` works; `/pin` explains
  the button.

## Capabilities

### New Capabilities
- `pinned-messages`: pinning chat messages and showing the current pin.

### Modified Capabilities
- `twitch-mod-commands`: /unpin is implemented and /pin explains the pin button.

## Impact

Twitch Helix client (pins), the chat view (hover button, context menu), the tab's
pin banner, MainWindow wiring and polling, the command runner. No new Twitch
permission (moderator:manage:chat_messages is already granted), no new dependencies.
