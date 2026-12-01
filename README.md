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
## Latest release: v0.10.13 (2026-11-30)

### New
- **Choose Twitch permissions:** Connecting Twitch now asks what ChatterSyn may do. The choices are chat only, chat + moderate (the default), or chat + moderate + your own channel. Logins you already have keep the permissions they have.
- **Grant permission from chat:** When a command needs a permission you didn't give (a ban, /unpin, a channel command), the note in chat has a "Grant permission" link that asks Twitch for it. Type the command again afterwards.
- **Welcome panel:** With no account connected, a new tab shows how to start. You can connect Twitch or Google, or open a Twitch channel, which works without an account.
- **New-version notice:** Once a day, ChatterSyn checks GitHub for a newer release and shows a notice in the status bar when there is one. For APT and Homebrew installs, the notice includes the upgrade command. Clicking ✕ hides it until the next version. Turn the check off in Settings → General → "Check for new versions".
- **Open-source licences:** In the installed app, Settings → About has an "Open-source licences" button that lists the bundled libraries and their licences.

### Improved
- **Disconnect cancels access:** Disconnect in Settings → Accounts now also cancels ChatterSyn's access with Twitch or Google, not just the login saved on this computer. Google applies this to every computer, so disconnecting YouTube also signs ChatterSyn out of YouTube on your other computers. Settings warns you about this.
- **One copy at a time:** Starting ChatterSyn while it's already running brings the open window to the front instead of opening a second copy.
- **Links in chat:** Links in YouTube messages are now clickable. Addresses starting with www. are links on both platforms. A full stop or closing bracket right after a link is no longer part of it.
- **Error reports:** An unexpected error now opens one dialog per session that points to crash.log. Login tokens are blanked out in both the dialog and the log. Later errors only add a note in the status bar.
- **Screen readers:** Screen readers can now name the icon-only buttons, such as the emote picker, pin, close tab, new tab and side by side.
- **YouTube sign-in hint:** With no Google account or API key, the YouTube status now reads "Connect your Google account to see YouTube chat here."

### Fixed
- **Empty channel name:** Clicking OK in "New Twitch Tab" without typing a name opened a default channel. Now it opens nothing.
- **Titles with < or &:** A channel name or stream title containing `<` or `&` could show up as formatting in the tab header. It now shows exactly as written.
- **Homebrew zap:** `brew uninstall --zap chattersyn` left the settings and cache folders behind. It now removes them.

Older releases and downloads: [GitHub Releases](https://github.com/smitht06/red-chattersyn/releases).
<!-- release-notes:end -->
