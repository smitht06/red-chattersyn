# Design: twitch-dashboard-panel

## Decision log

<!-- grillspec: depth=standard council=no budget=15 asked=33 -->

Facts found (2026-12-03):
- No web view in the app today. PySide6 6.12 wheel ships QtWebEngine (libQt6WebEngineCore ~195 MB),
  but builds strip it: Flatpak `BASEAPP_REMOVE_WEBENGINE: "1"`; chattersyn.spec excludes QtQuick/QtQml
  (QtWebEngine links against them). Import fails in the VSCodium Flatpak dev env (libgssapi_krb5.so.2).
- The Twitch Creator Dashboard (dashboard.twitch.tv/u/<login>/stream-manager) needs a twitch.tv web
  session; the app's OAuth token cannot sign a web view in.
- Native building blocks already exist: Helix client (services/twitch/helix.py), live/viewers poll
  (main_window._poll_twitch_live, ~60 s), scopes channel:manage:broadcast, moderator:read:followers,
  channel:edit:commercial, channel:manage:raids. No EventSub in the app (pins are polled).
- Layout: each Tab is a QVBoxLayout (header, pin banner, stack of merged/side-by-side views, banners,
  input); MainWindow holds a notebook of tabs. No QDockWidget used anywhere yet.

- IRC already parses subs/resubs/gift subs/raids/cheers (mapper.py SUB_MSG_IDS, USERNOTICE, bits);
  follows and channel-point redemptions without a message never come through IRC (EventSub only).

### Open

### Settled

- [x] D1 Panel content — **native panel drawn by ChatterSyn from Helix (no embedded browser)** · accepted · alternatives: embedded real dashboard via QtWebEngine (+200–300 MB per build, second web sign-in, macOS signing pain), embedded opt-in, button that opens the browser · reversible: costly
- [~] D7 v1 contents — **all four: stream info + title/category edit; quick actions (ad, marker, raid, shield, chat modes); activity feed from chat (subs, resubs, gifts, raids, cheers); full feed via EventSub (follows, channel-point redemptions)** · user · alternatives: drop EventSub to a later change · reversible: cheap per part · superseded by D8
- [x] D2 Channel — **follows the current tab's Twitch channel; parts the user's rights don't allow (broadcaster-only on a modded channel) are greyed out** · accepted · alternatives: always own channel, pick from a list · reversible: cheap
- [x] D8 Split — **this change ships the panel, stream info + title/category edit, quick actions and the chat-based activity feed (subs, resubs, gifts, raids, cheers); follows and channel-point redemptions via EventSub move to the follow-up change twitch-eventsub-feed (created, its own log)** · accepted · alternatives: everything in one change · reversible: cheap
- [x] D3 Placement — **one window-level panel docked on the right side of the main window (fixed side, no drag-to-dock)** · accepted · alternatives: left, bottom, user-draggable (drag-to-dock fails on Wayland) · reversible: cheap
- [x] D9 Toggle — **View → Twitch Dashboard (checkable) + rebindable hotkey, default Ctrl+D + a dashboard icon button in each tab's header** · user · alternatives: menu + hotkey only, menu only · reversible: cheap
- [x] D4 Detach — **a real separate top-level window (own taskbar entry, can sit behind, capturable alone in OBS); an Attach button in it, or closing it, docks it back on the right** · accepted · alternatives: Qt floating dock (tool window, always above, no taskbar entry) · reversible: cheap
- [x] D11 Collapse — **the toggle hides the panel entirely (chat gets the full width back); no leftover strip** · accepted · alternatives: thin strip with expand arrow · reversible: cheap
- [x] D10 Activity feed — **per Twitch channel, last 200 events, in memory for this session only (cleared on quit); switching tabs shows that channel's feed; the events keep appearing in chat as now** · accepted · alternatives: kept on disk, one merged feed · reversible: cheap
- [x] D5 Remembered across restarts — **shown/hidden, docked width, detached or not, detached window size (and position where the OS allows; Wayland does not)** · accepted · alternatives: width only, nothing · reversible: cheap
- [x] D6 Limited access — **message + fix link: no account → "Connect Twitch" link that starts sign-in; YouTube-only tab → "This tab has no Twitch channel"; missing scope → affected controls greyed with the existing "Grant permission" flow; not broadcaster/mod → greyed with a tooltip saying why** · accepted · alternatives: hide what can't work · reversible: cheap
- [x] D13 Confirmation — **Run ad and Start raid confirm inline in the panel (no pop-up dialog); marker, shield mode and chat-mode toggles act at once** · accepted · alternatives: confirm nothing (like slash commands), confirm everything · reversible: cheap
- [x] D12 Layout — **stacked top to bottom: Stream info, Quick actions, Activity feed; each section folds via its header; the feed takes the remaining height; folded sections are remembered** · accepted · alternatives: stacked fixed, tabs inside the panel · reversible: cheap
- [x] D14 Feed click — **clicking a feed entry opens that user's card (same as clicking a name in chat)** · accepted · alternatives: jump to the chat row, nothing · reversible: cheap
  (Budget reached at 14; user chose to go through the remaining items one by one.)
- [x] D15 Title/category saving — **Save button + Enter in the title saves; category field suggests matches as you type (Helix search_categories); unsaved edits are marked; a Revert button drops them; the refresh never overwrites a field being edited** · accepted · alternatives: save on leaving the field, Save button only · reversible: cheap
- [x] D16 Ad length — **drop-down 30/60/90/120/150/180 s next to Run ad, default 60 s, last pick remembered** · accepted · alternatives: fixed buttons per length, default 30 s · reversible: cheap
- [x] D17 Chat modes — **four toggles (slow, followers-only, sub-only, emote-only) showing the channel's live state; slow and followers-only each have a small duration field (defaults 30 s / 10 min) used when turned on** · accepted · alternatives: fixed durations, presets menu · reversible: cheap
- [x] D18 Refresh — **live/viewers/uptime from the existing ~60 s stream poll; follower count fetched on the same tick for the shown channel only; uptime ticks every second locally** · accepted · alternatives: 15 s while the panel is shown · reversible: cheap
- [x] D19 Raid — **target-channel field (suggestions from open tabs' channels) + Raid with inline confirm; during the ~90 s countdown the button becomes Cancel raid; only raids started from the panel show as pending (no Helix read for a pending raid)** · accepted · alternatives: no Cancel button (use /unraid) · reversible: cheap
- [x] D20 Shield mode — **toggle showing the live state, read from Helix GET /moderation/shield_mode on panel open, tab switch and after each click (existing moderator:manage:shield_mode scope allows the read)** · accepted · alternatives: On/Off buttons without state · reversible: cheap
- [x] D21 Header button — **small dashboard icon at the right end of every tab header, highlighted while the panel is shown (docked or detached); click toggles; greyed with a tooltip on YouTube-only tabs** · accepted · alternatives: Twitch tabs only, next to the channel name · reversible: cheap
- [x] D22 Action feedback — **inline status line in the panel section that was used; success fades after a few seconds, errors stay until dismissed; no chat rows** · accepted · alternatives: chat system rows (like slash commands), both · reversible: cheap
- [x] D23 Stream marker — **one click, no description, like Twitch's quick action** · accepted · alternatives: optional description field (≤140 chars) · reversible: cheap
- [x] D24 Internal details — **first-show docked width ~320 px; detached window title "Twitch Dashboard — <channel>"** · agent's call
  (Spec phase, 2026-12-03: decisions from writing the spec and the builder-check.)
- [x] D25 Feed order — **newest entry at the top** · accepted · alternatives: newest at the bottom like chat · reversible: cheap
- [x] D26 Gift bombs — **one grouped entry "<gifter> gifted N subs"; the individual gifts belonging to that bomb get no entries of their own; a single gift outside a bomb gets its own entry** · accepted · alternatives: one entry per notice (floods the feed) · reversible: cheap
- [x] D27 Category typed but not picked — **same rule as /setgame: exact name match (any case) wins, else Twitch's first search result; the status line names the category set; an untouched category field is not sent, so it never blocks a title-only save** · accepted · alternatives: must pick from the list · reversible: cheap
- [x] D28 Chat-mode fields — **spin boxes: slow mode in seconds 3–120 (default 30), followers-only in minutes 0–129,600 (default 10; 0 = any follower); while a mode is on its field shows the channel's current value and changing it applies the new value; last values remembered across restarts** · accepted · alternatives: not remembered, only used when turning on · reversible: cheap
- [x] D29 Offline — **Run ad and Add marker greyed out with the tooltip "Only while live" while the shown channel is offline; Raid stays usable and shows Twitch's reason if refused** · accepted · alternatives: keep all usable and show Twitch's refusal · reversible: cheap
- [x] D30 Panel header row — **"Twitch Dashboard — <channel>", Detach (Attach when detached) and a ✕ that hides the panel like the toggle; the header stays in the "Connect Twitch" and "no Twitch channel" states** · accepted · alternatives: title + Detach only · reversible: cheap
- [x] D31 Chat-mode field sending — **while a mode is on, a field change is sent on Enter or when the field loses focus (not per arrow step); while off, the field shows the user's remembered value; one remembered value per field for all channels** · accepted · alternatives: debounced per step, per-channel values · reversible: cheap
- [x] D32 Unsaved edits — **kept per channel until quit: hide/detach/attach keep them; switching back to a channel's tab restores them** · accepted · alternatives: dropped on tab switch · reversible: cheap
- [x] D33 Greyed-control reason order — **role first ("Only the broadcaster can …", no Grant link), then missing permission (greyed + "Grant permission"), then offline ("Only while live")** · accepted · alternatives: live first · reversible: cheap
- [x] D34 Hotkey in the detached window — **the dashboard hotkey also works while the detached window has focus; the other hotkeys stay main-window only** · accepted · alternatives: all hotkeys there, main window only · reversible: cheap
- [x] D35 Small details — **docked width at least 260 px, no maximum (a narrow main window narrows the chat first); "1 viewer" singular** · agent's call
  Builder-check findings settled from facts: a tab has at most one Twitch channel (Tab.twitch_channel); offline title/category
  come from Helix GET /channels, read with the follower count when the panel is shown, on tab switch and on each check;
  moderator = the mod flag in Twitch chat's USERSTATE (sent on join and after each sent message), broadcaster = signed-in
  login equals the channel; each channel is joined once (irc.join dedups) and there is no chat-history replay, so an event
  is recorded once; "own taskbar entry" restated as a top-level, unowned, non-tool, not-on-top window; the "no account"
  message wins over "no Twitch channel".
  Re-check findings settled from facts: channel-info, follower and Shield reads run only while the panel is shown;
  without the role or the shield permission the Shield toggle shows no state and nothing is read; uptime/viewers use
  the tab header's formats (H:MM:SS, hours uncapped; thousands separator); feed times use the chat timestamp setting
  (timestamps.format, default HH:mm:ss); status-line texts reuse the slash commands' result texts (mod_commands.py).

## Goals / Non-Goals

**Goals**

- A Twitch dashboard beside the chat: live state and stats, title/category editing,
  quick actions (ad, marker, raid, shield mode, chat modes) and an activity feed from
  chat, for the current tab's channel.
- Hide it with one key, or detach it to its own window (second monitor, OBS capture).

**Non-Goals**

- No embedded browser and no copy of Twitch's web Creator Dashboard (D1).
- No follows or channel-point redemptions, no EventSub: follow-up change
  twitch-eventsub-feed (D8).
- No new Twitch permission; no tags, content labels, ad schedule/snooze, polls or
  predictions.
- The feed is not saved to disk (D10).

## Open questions

None.
