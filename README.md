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

**macOS** (Apple silicon, macOS 14.4 or later): download
[ChatterSyn.dmg](https://github.com/smitht06/red-chattersyn/releases/latest/download/ChatterSyn.dmg),
open it and drag chattersyn to Applications. Or install it with Homebrew:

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

## Support ChatterSyn

ChatterSyn is free. If it helps your streams, you can support its development on
[Ko-fi](https://ko-fi.com/redcyberdragon).

## Development

```sh
uv sync
uv run chattersyn --demo
uv run ruff check src/ tests/ && uv run pytest -q
```

Releasing: [docs/releasing.md](docs/releasing.md).

<!-- release-notes:start -->
## Latest release: v0.10.20 (2026-12-21)

### New
- **Ignore people:** a user's card (click their name) now has Ignore and Unignore. An ignored person's messages and events disappear from ChatterSyn. On Twitch, ChatterSyn also blocks them on your account, and people you block on twitch.tv are ignored here too. Older sign-ins get a one-time "Grant permission" link for this.
- **Hidden words:** add words or phrases under Settings → Safety. Messages containing one of them as a whole word don't show. Your own messages always show, and chat logs still keep everything.
- **Report from the user card:** Report… opens Twitch's or YouTube's own report page for that person.
- **Stop Using Own Client:** Settings → Accounts can now forget your own Google client and its sign-in on this computer. ChatterSyn's own sign-in is used again.
- **App Store version (TestFlight):** reads public YouTube chats without signing in. Sending and moderating on YouTube need your own Google client. It asks you to agree to the chat terms on first launch.

### Improved
- **Contact details:** Settings → About and the website now give a support email next to GitHub Issues.
- **Clearer client file errors:** picking a file that isn't a Google client_secrets.json now says so.
- **Own messages in chat logs:** messages you send are now written to the chat log too.

### Fixed
- **Signed out after quitting:** quitting while ChatterSyn was renewing your Twitch sign-in could sign you out at the next start.
- **Late update notice:** the daily new-version check could be skipped for a day after the Mac slept.
- **Dashboard YouTube section:**
  - Unsaved title or category edits were lost when the panel was hidden or the sign-in dropped.
  - A new broadcast showed the previous one's category.
  - Likes and viewer counts were late.
- **Pins:**
  - The pin icon on your own new message appeared only after moving the mouse.
  - A closed tab's pin countdown kept running.
  - /unpin wrongly said "no pinned message" when Twitch couldn't be reached.
- **"(N times)" stacking:** follow and redemption rows broke the "(N times)" count on repeated timeouts, and rows you'd switched off still triggered highlights.

Older releases and downloads: [GitHub Releases](https://github.com/smitht06/red-chattersyn/releases).
<!-- release-notes:end -->
