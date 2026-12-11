<!-- grillspec:begin -->
## grillspec

This repository uses grillspec phases (grill → spec → plan → execute); run `grillspec status` (the agent gets the exact command for this machine at session start) to see the current one.
<!-- grillspec:end -->

<!-- grillspec:memory:begin -->
## Project memory (grillspec)
- [constraint] YouTube quota is per Google project: all built-in sign-in users share 10,000 units/day (reset midnight PT); count units/day before adding YouTube polling (youtube-quota-budget)
- [gotcha] Twitch never echoes your own PRIVMSG; the sent message's real id arrives in USERSTATE's id tag (client-nonce isn't echoed back) (audit-2026-11-08)
- [gotcha] Twitch IRC checks the token only at connect: an expired token keeps a live connection, then gets "Login authentication failed" on the next reconnect (twitch-signin-resilience)
- [constraint] Twitch public-client refresh tokens are single-use: never cancel a refresh mid-flight; every token save must check the store is unchanged (twitch-signin-resilience)
- [gotcha] Helix /users/follows is gone: follow checks use /channels/followers?user_id=, need moderator:read:followers and broadcaster/mod rights (twitch-usercard-follows)
- [gotcha] Helix lists of moderators (/moderation/moderators) and VIPs (/channels/vips) answer only the broadcaster's token; mods get a refusal (twitch-helix-mod-commands)
- [gotcha] Own-message ids: one USERSTATE id or msg_* NOTICE per sent chat line, per connection; never queue server commands (/help), clear waiting sends on disconnect (twitch-own-message-ids)
- [constraint] SecretsStore: a keyring write must drop that key from secrets.json, or a later file-to-keyring migration restores a stale single-use token (audit-low-and-housekeeping)
- [gotcha] Twitch pins: Helix /chat/pins needs broadcaster/mod even to read; no IRC or EventSub event, so poll; YouTube's API can't pin or read pins (pinned-messages)
- [gotcha] Google OAuth revoke ends ChatterSyn's access to that Google account on every computer; Twitch /oauth2/revoke ends only that one token (public-release-fixes)
- [gotcha] PySide6/shiboken6 wheels ship no licence text (METADATA only); THIRD-PARTY-NOTICES must supply the LGPL-3.0 and GPL-3.0 texts itself (public-release-fixes)
- [constraint] The repo is public: audit reports listing unfixed weaknesses live in git-ignored audit/ (.git/info/exclude), never committed (public-release-fixes)
- [gotcha] Links in system rows: test drawing through MessageDelegate, not only the model; model-only tests missed an undrawn Grant permission link (public-release-fixes)
- [gotcha] QtNetwork fails to load in the VSCodium Flatpak dev env (libgssapi_krb5.so.2 missing): single-instance uses a request file + QFileSystemWatcher (public-release-fixes)
- [constraint] No embedded browser: builds strip QtWebEngine (Flatpak BASEAPP_REMOVE_WEBENGINE; chattersyn.spec excludes QtQuick/QtQml); build Twitch UI natively from Helix (twitch-dashboard-panel)
- [gotcha] Helix /streams returns nothing for an offline channel; offline title/category come from GET /channels?broadcaster_id= (any user token, no scope) (twitch-dashboard-panel)
- [gotcha] A gift bomb arrives as one submysterygift USERNOTICE plus N subgift notices; anything counting or listing gifts must not count the bomb twice (twitch-dashboard-panel)
- [gotcha] Helix cannot read a pending raid (only start/cancel); the app can only show raids it started itself as pending (twitch-dashboard-panel)
- [gotcha] TwitchService.start() loads saved tokens without emitting auth_state; UI showing account state must re-sync after _start_services, not only on auth_state (twitch-dashboard-panel)
- [gotcha] QApplication.quit closes top-level windows in no fixed order; a parentless window must treat its close as quitting (catch QEvent.Quit first) (twitch-dashboard-panel)
- [gotcha] Leaked test MainWindows each keep an app-wide eventFilter; theme.apply then scales with leaks (suite hit 30 min). conftest's autouse fixture deletes them (twitch-dashboard-panel)
- [gotcha] EventSub socket: subscribe within 10 s of welcome or Twitch closes it (4003); max 3 sockets per user+client id; on reconnect keep the old one until new welcome (twitch-eventsub-feed)
- [gotcha] Twitch lets only the client id that created a channel-point reward complete/refund its redemptions; ChatterSyn can't manage rewards made on Twitch (twitch-eventsub-feed)
- [gotcha] EventSub redemptions, hype train, polls, predictions, subs, cheers and ad breaks are broadcaster-only; a moderator's token gets follows, shoutouts, shield mode (twitch-eventsub-feed)
- [gotcha] CI runs Qt offscreen on an 800x800 screen; restoreGeometry shrinks bigger windows, so GUI tests must fit it (run QT_QPA_PLATFORM=offscreen pytest) (ci-offscreen-tests)
- [gotcha] Settings OK rebuilds TwitchService.helix (rebuild_helix) and closes the old one; long-lived code must read win._twitch.helix when needed, never keep it (twitch-eventsub-feed)
- [gotcha] websockets connect() pings every 20 s by default; Twitch EventSub allows no inbound traffic but pongs (4001), so pass ping_interval=None (twitch-eventsub-feed)
- [gotcha] YouTube videos.update part=snippet replaces the whole snippet: send title + categoryId and re-send description/tags or they are cleared; 50 units (youtube-dashboard-section)
- [gotcha] grillspec archive merges requirement blocks only: a modified capability's Purpose/Terms never change, so put definitions a change needs in requirements (youtube-dashboard-section)
- [gotcha] YouTube channels.list subscriberCount is rounded to 3 significant figures and absent when hiddenSubscriberCount is true; never show it as 0 (youtube-dashboard-section)
- [gotcha] App Store Connect: one open version per app (a new app starts with an open 1.0; reuse it, PATCH versionString); whatsNew is refused (409) before a first release (mac-app-store)
- [constraint] Mac App Store build: no own update check (2.4.5(vii)); ship new features only as App Store updates, never behind a remote switch (2.3.1 hidden features) (mac-app-store)
- [constraint] Mac App Store build: Ko-fi or any payment link only while the storefront is the United States (3.1.1(a)); App Store metadata never mentions Ko-fi (mac-app-store)
- [gotcha] GitHub's public REST API returns Actions job steps and annotations but not job summaries: CI facts release_tools reads must be ::notice:: annotations (mac-app-store)
<!-- grillspec:memory:end -->
