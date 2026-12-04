## Why

Streamers and their moderators keep Twitch's Creator Dashboard open in a browser next
to ChatterSyn just to change the title or category, run an ad, start a raid, flip chat
modes or see who subscribed. A dashboard inside ChatterSyn, beside the chat it already
shows, removes that second window, and it can still go to a second monitor when wanted.

## What Changes

- A Twitch dashboard panel, drawn by ChatterSyn itself from the Twitch API (no
  embedded browser), docked on the right of the main window. View → Twitch Dashboard,
  Ctrl+D (rebindable) and a button in every tab header show or hide it.
- The panel follows the current tab's Twitch channel. It can be detached into its own
  window and attached again; its layout is remembered across restarts.
- Three foldable sections: Stream info (live state, viewers, uptime, followers, title
  and category editor), Quick actions (ad, marker, raid, shield mode, chat modes) and
  an Activity feed of subs, gifts, raids and cheers taken from chat.
- Controls the user may not use are greyed out with the reason; a missing Twitch
  permission offers "Grant permission"; no account offers "Connect Twitch".
- Follows and channel-point redemptions (EventSub) are not in this change; they come
  in the follow-up change twitch-eventsub-feed.

## Capabilities

### New Capabilities
- `twitch-dashboard`: the dashboard panel, its window handling and its sections.

### Modified Capabilities
- `accounts`: the panel's "Connect Twitch" link is one more way to connect Twitch and
  opens the permission chooser like the others.

## Impact

Main window (new docked panel, View menu item, hotkey), tab header (new button),
settings (panel layout, ad length, Ctrl+D default hotkey), Twitch Helix client (read
channel information, read shield mode state). No new dependency, no new Twitch
permission, no change to the builds.
