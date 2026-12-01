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
<!-- grillspec:memory:end -->
