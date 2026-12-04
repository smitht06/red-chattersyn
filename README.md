# ChatterSyn

A desktop chat client for streamers and mods who use **Twitch and YouTube at
the same time**: both live chats in one feed, and one input box that posts to
both.

![ChatterSyn showing Twitch and YouTube chat in one feed, with emotes and badges](docs/screenshots/main.png)

## Features

- **One feed, one input.** Twitch and YouTube chat side by side in each tab;
  Enter sends to both (per-platform toggles, character counters, rate limits).
- **Stream tab.** Follows your own channel and joins your YouTube live chat as
  soon as you go live.
- **Emotes.** Twitch, 7TV, BTTV and FFZ, animated, with a picker and
  autocomplete.
- **User cards.** Click a name for account details, recent messages and, where
  you're a mod, ban, timeout and delete buttons.
- **Moderation commands.** `/ban`, `/timeout`, `/slow`, `/vip`, `/mod`,
  `/announce`, `/raid`, `/shoutout`, `/mods`, `/vips` and more, with
  suggestions as you type `/`.
- **Pinned messages.** Hover a message and click the pin icon: where you're the
  broadcaster or a mod, it's pinned on Twitch for everyone (right-click for 1–30
  minutes); elsewhere it's pinned just for you. The channel's current Twitch pin
  shows above the chat, with who pinned it and the time left; × unpins it.
- **Chat on stream.** Show your Stream tab's chat in OBS as a browser source, with
  your own font, colours and fade-out; deleted messages disappear from it at once.
- **Also:** highlights and mentions, Ctrl+F search, live status and uptime,
  chat logs, custom commands, hotkeys, dark and light themes.

<img src="docs/screenshots/usercard.png" alt="A Twitch user card with recent messages and moderation buttons" width="300">

## Install

**macOS** (Apple Silicon, macOS 14.4+):

```sh
brew tap smitht06/chattersyn
brew trust smitht06/chattersyn
brew install --cask chattersyn
```

**Linux** (Ubuntu, Debian, Mint): add the APT repository once, and
`apt upgrade` keeps ChatterSyn up to date.

```sh
curl -fsSL https://chattersyn-apt.pages.dev/chattersyn.gpg \
  | sudo gpg --dearmor -o /usr/share/keyrings/chattersyn.gpg
echo "deb [signed-by=/usr/share/keyrings/chattersyn.gpg] https://chattersyn-apt.pages.dev stable main" \
  | sudo tee /etc/apt/sources.list.d/chattersyn.list
sudo apt update && sudo apt install chattersyn
```

**Any Linux (Flatpak)**: download `chattersyn-<version>-linux-x86_64.flatpak`
from [Releases](https://github.com/smitht06/red-chattersyn/releases), then
`flatpak install --user <file>`.

**Windows**: download `chattersyn-<version>-windows-x86_64.zip` from
[Releases](https://github.com/smitht06/red-chattersyn/releases), unzip it and
run `chattersyn.exe`. On first launch SmartScreen may warn you: More info → Run
anyway.

**From source** (Python 3.11–3.13 and [uv](https://docs.astral.sh/uv/)):
`uv tool install .`, then `chattersyn`. Add `--demo` to try it with a fake
chat and no accounts.

## Sign in

Twitch chat works without an account. To send, see badges and live status, and
moderate, open **Settings → Accounts** (Ctrl+, / Cmd+,):

- **Twitch:** Connect Account… under Twitch, pick what you'll use it for (Chat,
  Chat + moderate, or Chat + moderate + my channel), and approve in your browser.
  A command that needs more offers a **Grant permission** link.
- **YouTube:** Connect Account… under YouTube, and approve in your browser. While Google
  reviews ChatterSyn, Google shows "Google hasn't verified this app": click
  **Advanced**, then **Go to ChatterSyn**.

YouTube features share one daily Google limit across everyone who uses
ChatterSyn's built-in sign-in, while a higher limit is pending. If you reach it, or
use YouTube all day, add your own API key or Google app in **Settings → Accounts**
([Advanced setup](docs/advanced-setup.md)).

Your sign-ins are stored in the system keychain, never in the settings file.
Using your own Twitch or Google app, or a YouTube API key, is covered in
[Advanced setup](docs/advanced-setup.md).

## Chat on stream (OBS)

1. In ChatterSyn: **Settings → Browser Sources**, tick **Show chat as a browser
   source for OBS**, press **OK**, then **Copy** the URL
   (`http://localhost:17830/chat`).
2. In OBS: **Sources → + → Browser**, paste the URL, set the size to about
   400 × 600, and leave the background transparent.

It shows your Stream tab's chat (your Twitch channel, and your YouTube stream once
you're live). Font, size, colours, outline, icons, badges, emotes, timestamps, fade
time and message count are set on the same Settings page and update OBS right
away. Tick **Keep messages until the limit is reached** to turn the fade off. The
page is only reachable from your own computer.

Start ChatterSyn before OBS. If OBS was opened first, the source stays empty:
press **Refresh** in the source's properties.

## Settings and files

Settings live in `settings.json` in ChatterSyn's settings folder:

- macOS: `~/Library/Preferences/ChatterSyn/chattersyn/`
- Windows: `%LOCALAPPDATA%\ChatterSyn\chattersyn\`
- Linux: `~/.config/ChatterSyn/chattersyn/`
- Flatpak: `~/.var/app/net.redcyberdragon.ChatterSyn/config/ChatterSyn/chattersyn/`

Chat logs are one file per channel per day in `logs/` next to it; YouTube logs
are deleted after 30 days, as YouTube's rules require. Settings → About opens
the diagnostic log.

## Development

```sh
uv sync
uv run chattersyn --demo
uv run ruff check src/ tests/ && uv run pytest -q
```

Releasing: [docs/releasing.md](docs/releasing.md).

<!-- release-notes:start -->
## Latest release: v0.10.15 (2026-12-04)

### Action needed
- **New Twitch permission:** to see channel-point redemptions and hype trains on your own channel, click **Grant permission** in the dashboard's Activity feed once, or sign in to Twitch again with "Chat + moderate + my channel".

### New
- **Follows in chat:** new follows appear as chat rows and in the dashboard's Activity feed on channels you own or moderate. Click the name to open the user card.
- **Channel-point redemptions:** redemptions on your own channel, including automatic rewards and Power-ups, appear in chat and the Activity feed with the reward's name and cost.
- **Hype trains:** the start and end of a hype train on your own channel, with the level reached, appear in chat and the Activity feed.
- **Chat switches:** Settings → General has one switch each for follows, redemptions and hype trains in chat. The Activity feed always shows them, and they never appear in the OBS browser source.
- **Feed status line:** if Twitch refuses an event or the connection drops, the Activity feed says which events are unavailable and why. ChatterSyn keeps retrying, and the line clears once events arrive again.

Older releases and downloads: [GitHub Releases](https://github.com/smitht06/red-chattersyn/releases).
<!-- release-notes:end -->
