# How ChatterSyn is organized

ChatterSyn is one PySide6 window that reads a Twitch chat and a YouTube live chat side by
side or merged, with one input that posts to both. It runs on asyncio inside Qt's event
loop (qasync). Everything lives in `src/chattersyn/`.

## Layers

| Layer | What it holds |
|---|---|
| `config.py` | `Settings` (settings.json, defaults, saving with a .bak) and `SecretsStore` (OS keyring). |
| `models.py` | The data every layer shares: `Message`, `Author`, `Platform`, the chat events. |
| `core/` | Helpers with no chat knowledge: the async bridge and rate limits, the image cache, text maths, the diagnostic log. |
| `services/` | Talking to Twitch and YouTube, plus chat logic with no widgets: commands, search, highlights, moderation state, emotes, chat logs, the browser source server, update checks. |
| `ui/` | Qt widgets and the controllers that connect them to the services. |

`services/` never imports `ui/`. `edition.py` says whether this is the App Store build.

## Startup

`app.run()` makes the QApplication and the event loop, takes the single-instance lock,
then `_main()` shows the terms window first in the App Store build
(`ui/notices.TermsWindow`), then creates `MainWindow` (`ui/main_window.py`). The window
builds the services (`TwitchService`, `YouTubeService`, `SendCoordinator`, `ChatLogger`,
`HighlightController`, `CommandController`), its controllers and the `Notebook` of tabs,
then starts the services. `--demo` replaces them with `ui/fake_feed.py`.

## Data flow

1. A service reads chat (Twitch IRC in `services/twitch/irc.py`, YouTube gRPC or REST in
   `services/youtube/reader.py`) and maps it to `Message` objects (`mapper.py` in each).
2. It emits them on the app-wide `bridge` (`core/async_tools.py`): `message`, `event`,
   `connection_state`, `send_result`, `auth_state`, `image_ready`.
3. `BridgeRouter` (`ui/bridge_router.py`) sends each one to the right tabs and panels.
4. A `Tab` (`ui/tab.py`) holds one Twitch channel and one YouTube target; its `ChatView`
   draws a `MessageModel` (1,000 rows by default) through `MessageDelegate`.
5. Sending goes from `InputWidget` through `InputController` (commands first) to
   `SendCoordinator`, which posts to one or both platforms.

## The window's controllers

`MainWindow` owns these; each keeps a reference to the window and reaches the others
through it (`self._win.pins`, …), never by importing them.

| Attribute | Class (file) | Owns |
|---|---|---|
| `router` | `BridgeRouter` (bridge_router.py) | Bridge signals to tabs; quota waits |
| `accounts` | `AccountController` (account_controller.py) | Sign-in, permissions, disconnect |
| `input` | `InputController` (input_controller.py) | Sending, commands, replies, Twitch moderation commands, the user list |
| `moderation` | `ModerationController` (moderation_controller.py) | Mod rights, YouTube bans and hides, ignores, hidden words, Twitch block list |
| `usercards` | `UsercardController` (usercard_controller.py) | The user card and its lookups |
| `pins` | `PinController` (pin_controller.py) | Twitch pins and local pins |
| `popups` | `PopupController` (popups.py) | Search and mentions popups |
| `menus` | `MenuController` (menus.py) | Menu bar and hotkeys |
| `overlay` | `OverlayController` (overlay_controller.py) | The OBS browser source |
| `eventsub` | `EventSubController` (eventsub_controller.py) | Follows, redemptions, hype trains |
| `dashboard` | `DashboardController` (dashboard_controller.py) | The Dashboard panel |
| `quick_actions` | `QuickActionsController` (dashboard_actions.py) | The Dashboard's quick actions |
| `youtube_dashboard` | `YouTubeDashboardController` (youtube_dashboard_controller.py) | The Dashboard's YouTube section |
| `updates` | `UpdateChecker` (notices.py) | The daily new-version check |
| `notebook` | `Notebook` (notebook.py) | Tabs: titles, new tabs, restore |

## Where each feature lives

- **Twitch**: `services/twitch/`: `service.py` (connection, tokens, metadata), `irc.py`,
  `auth.py` (PKCE sign-in), `helix.py` (REST API), `eventsub.py`, `mod_commands.py`.
- **YouTube**: `services/youtube/`: `service.py` and `watch.py` (one watch per tab target),
  `resolver.py` (finding the live chat), `reader.py`, `api.py`, `auth.py` (Google sign-in,
  through the Cloudflare relay in `site/functions/`), `quota.py` and `schedule.py`.
- **Dashboard**: `ui/dashboard/` (panel and sections), `services/twitch/dashboard.py`.
- **Browser source**: `services/overlay.py` (a 127.0.0.1 server), `ui/overlay_controller.py`.
- **Moderation and chat safety**: `services/moderation.py`, `ui/moderation_controller.py`,
  `ui/usercard.py`, the Safety page in `ui/settings_pages.py`.
- **Chat logs**: `services/logger.py`. **Updates**: `services/updates.py`, `ui/notices.py`.
- **App Store edition**: `edition.py`; packaging in `scripts/appstore_*.py`.
- **Settings dialog**: `ui/settings_dialog.py`, with its pages in `settings_pages.py` and
  `settings_lists.py`.

## Behaviour worth knowing

- Commands run before anything is sent: user commands (in `commands.json` in the config
  folder) shadow built-ins and may emit built-ins. Placeholders follow Chatterino's grammar
  and aliases. `/me` and a few others pass through to Twitch; unknown `/…` is refused.
- Twitch moderation goes through Helix. On YouTube, a ban uses `liveChatBans` (quota) and
  "delete" only hides the message here: the API has no event to match it to.
- Replies exist only on Twitch; on YouTube the Reply action inserts `@Name`.
- Timed-out and deleted rows stay visible, grayed; repeated timeouts stack as "(N times)".
- Search (Ctrl+F) works on a snapshot taken when it opens: `from:`, `in:`, `badge:`,
  `regex:`, `has:link`, `is:`, with `!` or `-` to negate a filter.
- Search, mentions and the user card's recent messages only see the scrollback; chat logs
  record everything as it arrives.

## Tests

`tests/` has one file per module (`test_<module>.py`). `conftest.py` gives every test an
in-memory keyring and a `make_window` fixture; `fakes.py` holds message builders, fake
servers and `wait_until`. Test names and docstrings carry the scenario IDs of the specs in
`openspec/specs/`. Run `QT_QPA_PLATFORM=offscreen uv run pytest -q`, as CI does.
