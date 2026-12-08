## Why

The dashboard panel only knows Twitch: a YouTube-only tab shows "This tab has no
Twitch channel." and nothing else, and streamers who also stream to YouTube have to
leave ChatterSyn to see their YouTube stream's state, fix its title or keep track of
Super Chats and new members.

## What Changes

- The panel is renamed "Dashboard" (header, View menu item, hotkey name, header button
  tooltip and accessible name) and its header names the tab's Twitch channel, or the
  YouTube channel on a YouTube-only tab.
- A new collapsible "YouTube" section between Quick actions and the Activity feed shows
  the tab's YouTube stream: channel, live state, viewers, uptime, title, likes and the
  subscriber count, or the stream's state when it is not live.
- On the user's own YouTube stream (live or scheduled) the section edits the title and
  the category, with the same rules as Twitch's Stream info.
- The panel shows what applies to the tab: Twitch sections for a Twitch channel, the
  YouTube section for a YouTube chat; without a Twitch account only the Twitch
  sections are replaced by a "Connect Twitch" line.
- The Activity feed also lists YouTube Super Chats, Super Stickers, new members,
  member milestones and gifted memberships, each row starting with its platform logo.

## Capabilities

### New Capabilities
- `youtube-dashboard`: the YouTube section (stream info, subscriber count, states,
  title and category editing) and YouTube events in the Activity feed.

### Modified Capabilities
- `twitch-dashboard`: the panel's name and header, which sections a tab shows, the
  no-account state, the section order, and a feed that mixes both platforms.

## Impact

The dashboard panel (ui/dashboard/), its controller, the tab header's dashboard button,
the View menu and hotkey labels, the YouTube service (likes on the existing stats call,
subscriber count, category list, video update) and the YouTube quota estimate (a
title or category save costs 51 units of the shared pool).
