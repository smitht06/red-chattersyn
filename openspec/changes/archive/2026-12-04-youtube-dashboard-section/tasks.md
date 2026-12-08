# youtube-dashboard-section — plan

## Goal

Rename the panel to "Dashboard", add a collapsible "YouTube" section (stream info,
subscriber count, states, title and category editing on the user's own stream), show
only the sections a tab has, and put YouTube's paid and membership events in a feed
that mixes both platforms by each event's own time.

## Architecture

The YouTube service already reads everything except likes (added to the same stats
call), the category id and schedule (added to its state events), and three new calls
(video categories, video update, subscriber count via `channel_by_id`). A Qt-free
`services/youtube/dashboard.py` holds texts and rules; `ActivityFeed` grows keyed
sources, time order and YouTube dedup. A new `YouTubeSection` widget sits in the panel,
which drops its message pages for per-tab section visibility. A new
`ui/youtube_dashboard_controller.py` (MainWindow delegate, like `dashboard_controller`)
keeps per-tab YouTube state, subscriber reads, edits, the category list and saves;
`dashboard_controller` keeps the Twitch parts, the layout, the header name and the
merged feed.

**Spec:** openspec/changes/youtube-dashboard-section/specs/youtube-dashboard/spec.md,
openspec/changes/youtube-dashboard-section/specs/twitch-dashboard/spec.md

## Global Constraints

- Names: panel header `"Dashboard — <name>"` (`"Dashboard"` with no name), View menu
  item and Settings hotkey label `"Dashboard"`, header button tooltip `"Dashboard
  (<key>)"` (`"Dashboard"` unbound) and accessible name `"Dashboard"`. Settings key
  `hotkeys.toggle_dashboard` unchanged. Section title `"YouTube"`; the Twitch section
  titles stay `"Stream info"`, `"Quick actions"`, `"Activity feed"`.
- Section order: Stream info, Quick actions, YouTube, Activity feed (feed last, takes
  the leftover height). Connect line: `"Connect your Twitch account to use the Twitch
  sections."` with link `"Connect Twitch"`.
- Texts (verbatim): `"1 like"`, `"1,234 likes"`; `"1 subscriber"`, `"12,300
  subscribers"`, `"Subscribers hidden"`; `"Checking…"`, `"Scheduled for <date time>"`,
  `"Offline"`, `"Stream ended"`, `"Channel not found"`, `"Chat unavailable"`, `"Waiting
  for YouTube quota until <time>"`; `"Connect YouTube"`; `"Title set to <title>."`,
  `"Category set to <name>."` (both: one line, title first, joined by a space);
  `"YouTube quota used up until <time>."`; `"Save failed: <reason>"`. Times: local,
  `QLocale.system()` short format.
- Feed texts: `"sent a Super Chat: <amount>"`, `"sent a Super Sticker: <amount>"`,
  `"became a member"`, `"upgraded membership to <level>"` (`"upgraded membership"`
  without a level), `"member for N months"` (`"1 month"`), `"gifted N memberships"`
  (`"1 membership"`); `<amount>` = YouTube's `amountDisplayString`. Received gifted
  memberships get no entry; Super Chat comments never reach the feed.
- Quota: videos.list 1 unit (now `part=liveStreamingDetails,snippet,statistics`),
  `videoCategories.list` 1, `channels.list` 1, `videos.update` 50 (`QUOTA["update"]`).
  A save = one sign-in `videos` read + one update = 51 units of the shared pool,
  charged when each call is made. Public reads use the key pool when the user has a
  usable key, else the shared pool; a read is skipped while its pool is used up.
- Subscriber reads: on panel shown / tab switch / channel becoming known, then every
  10 minutes (`SUBSCRIBER_INTERVAL_MS = 600_000`), shown tab only, panel shown only,
  folded or not; last count cached per channel id.
- Feed: one source per Twitch channel (key = login) and per YouTube channel (key =
  `"yt:" + channel id`), 200 newest entries by own time each, YouTube events recorded
  once by message id; a tab's feed = its Twitch key + its YouTube key, newest first.
- Editable own stream: own (`YouTubeService.owns_channel`) and last known state LIVE or
  UPCOMING; stays editable through RESOLVING, QUOTA_EXHAUSTED and UNAVAILABLE. Edits
  keyed `(tab_key, video_id)`, dropped when the tab's video changes or the stream ends.
- Category list: `region_and_language(QLocale.system().name())`, assignable items only,
  read when the section first shows an editable own stream, retried after a failure the
  next time it does, kept for the session.

## Review Focus

1. A YouTube message routed before its tab knows the YouTube channel id → not
   recorded, no error (4.1 pins `test_message_without_channel_id_ignored`).
2. An async answer (subscriber read, category list, save) landing after the user
   switched tabs or hid the panel → not painted on the new tab (4.2
   `test_late_subscriber_answer_not_painted`, 4.3 `test_save_result_after_switch_not_painted`).
3. The video changes while a save is in flight → the saved values never overwrite the
   new video's fields (4.3 `test_video_changed_during_save`).
4. Timers after window close: the section's uptime tick and the subscriber timer stop
   in `dashboard_controller.stop` (4.2 `test_no_timer_after_close`).
5. YouTube dedup memory stays bounded: at most 1000 remembered ids per key (2.1
   `test_seen_ids_bounded`).

## 1. YouTube data

- [x] 1.1 Likes, category, schedule and new YouTube calls — verify: uv run pytest tests/test_youtube_api.py tests/test_youtube_service.py tests/test_youtube_mapper.py tests/test_youtube_resolver.py -q passes

Covers: — · Test: scenario-first

Files: modify src/chattersyn/services/youtube/api.py, service.py, resolver.py,
mapper.py; tests tests/test_youtube_api.py, test_youtube_service.py,
test_youtube_mapper.py, test_youtube_resolver.py

Interfaces:
- Produces: `QUOTA["update"] = 50`; `YouTubeApi.videos()` asks
  `part=liveStreamingDetails,snippet,statistics`; `YouTubeApi.video_categories(region:
  str, hl: str) -> list[dict]` (GET /videoCategories, `part=snippet`, `regionCode`,
  `hl`, 1 unit, public); `YouTubeApi.update_video_snippet(video_id: str, snippet: dict)
  -> dict` (PUT /videos `part=snippet`, body `{"id", "snippet"}`, 50 units, sign-in;
  needs a new `_put` like `_post`).
- Produces: `YoutubeState.likes: int | None = None`, `.category_id: str = ""`,
  `.scheduled_start: dt.datetime | None = None`; `Resolution.category_id`,
  `Resolution.likes` filled from the video read; every LIVE emit (resolution and stats
  loop) carries likes and category id; UPCOMING carries `scheduled_start`.
- Produces: `YouTubeService.public_pool() -> Pool` (KEY when `api.has_usable_key()`,
  else SHARED); `YouTubeService.pool_resume_at(pool: Pool) -> dt.datetime | None` (None
  when usable).
- Produces: `map_item` keeps `extra["membership"]` = the event's details dict for
  newSponsorEvent, memberMilestoneChatEvent, membershipGiftingEvent and
  giftMembershipReceivedEvent.

1. Write `test_videos_asks_statistics_at_one_unit`, `test_video_categories_request`,
   `test_update_video_snippet_charges_50` (PUT, body id + snippet),
   `test_stats_emit_carries_likes` (likeCount "87" → 87; absent → None),
   `test_resolution_carries_category_and_schedule`, `test_public_pool_follows_key`,
   `test_membership_details_kept` (memberMonth 6, memberLevelName "Gold", isUpgrade,
   giftMembershipsCount 5). Run them. Expected: FAIL (missing attributes/methods).
2. Implement the interfaces above.
3. Run the verify command, then `uv run pytest -q`. Expected: PASS.
4. Commit `feat(youtube): likes, category, schedule, categories and video update calls`.

- [x] 1.2 YouTube dashboard texts and rules — verify: uv run pytest tests/test_youtube_dashboard.py -q passes

Covers: YDB-14, YDB-15, YDB-19, YDB-20, YDB-21, YDB-30, YDB-31, YDB-39, YDB-40, YDB-42, YDB-55 · Test: scenario-first

Files: create src/chattersyn/services/youtube/dashboard.py; test
tests/test_youtube_dashboard.py

Interfaces:
- Produces: `feed_text(msg: Message) -> str | None` (None = no entry: plain chat,
  received gifts, anything else); `likes_text(n: int | None) -> str` ("" for None);
  `subscribers_text(count: int | None, hidden: bool) -> str` ("" for None, not
  hidden); `state_text(state: WatchState, *, scheduled: str = "", resume: str = "") ->
  str` (caller formats times; "" for LIVE); `region_and_language(locale_name: str) ->
  tuple[str, str]`; `next_editable(own: bool, state: WatchState, was_editable: bool) ->
  bool`.

1. Write tests with the Global Constraints' exact texts: `test_super_chat_text`
   ("$5.00" → "sent a Super Chat: $5.00", comment not in it), `test_super_sticker_text`,
   `test_new_member_text`, `test_upgrade_text` ("Gold" and no level),
   `test_milestone_text` (6 → "member for 6 months", 1 → "member for 1 month"),
   `test_gift_text` (5 and 1), `test_received_gift_has_no_text`,
   `test_likes_and_subscribers_texts` (1, 1234, 12300, hidden), `test_state_texts` (each
   WatchState), `test_region_and_language` ("de_DE" → ("DE", "de"), "en" → ("US",
   "en"), "C" → ("US", "en")), `test_next_editable` (LIVE/UPCOMING own → True; not own
   → False; RESOLVING/QUOTA_EXHAUSTED/UNAVAILABLE keep `was_editable`; ENDED, OFFLINE,
   NOT_FOUND, AUTH_REQUIRED → False). Run them. Expected: FAIL (ImportError).
2. Implement the module.
3. Run the verify command and `uv run ruff check src/ tests/`. Expected: PASS, clean.
4. Commit `feat(youtube): dashboard texts, feed texts and edit rules`.

## 2. Activity feed

- [x] 2.1 Feed with keyed sources, own-time order and YouTube dedup — verify: uv run pytest tests/test_dashboard.py -q passes

Covers: TDB-50, TDB-51, TDB-52, TDB-53, TDB-63, TDB-64, TDB-66, YDB-9, YDB-43, YDB-44, YDB-45, YDB-54 · Test: scenario-first

Files: modify src/chattersyn/services/twitch/dashboard.py; test tests/test_dashboard.py

Interfaces:
- Consumes: `feed_text(msg)` (1.2).
- Produces: `FeedEntry` gains `platform: Platform = Platform.TWITCH` and `user_id: str
  = ""`; `ActivityFeed.add(msg: Message, key: str | None = None) -> FeedEntry | None`
  (key defaults to `msg.channel_id`; a YouTube message needs `key`); entries kept
  sorted by `ts`, cap 200 drops the oldest by `ts`; YouTube ids remembered per key, at
  most 1000; `ActivityFeed.merged(keys: list[str]) -> list[FeedEntry]` newest first;
  `entries(channel)` unchanged for one key.

1. Write `test_youtube_201st_drops_oldest_by_time` (YDB-9), `test_late_entry_sorted_by_own_time`
   (Super Chat ts 20:00:05 added after cheer ts 20:00:10 → cheer first; YDB-43),
   `test_same_youtube_message_recorded_once` (YDB-44),
   `test_youtube_key_spans_live_chats` (two liveChatIds, same key → both; YDB-45),
   `test_backlog_entry_keeps_own_time` (YDB-54), `test_merged_two_keys_newest_first`,
   `test_cap_drops_oldest_by_own_time` (TDB-52), `test_seen_ids_bounded`. Run them.
   Expected: FAIL; the existing Twitch feed tests still PASS.
2. Implement.
3. Run the verify command, then `uv run pytest -q`. Expected: PASS.
4. Commit `feat(dashboard): feed sources per channel, own-time order, YouTube entries`.

## 3. Panel widgets

- [x] 3.1 Rename to Dashboard and enable the button on every tab — verify: uv run pytest tests/test_main_window_dashboard.py tests/test_dashboard_panel.py tests/test_settings_dialog.py -q passes

Covers: TDB-2, TDB-3, TDB-4, TDB-5, TDB-6, TDB-7, TDB-8, TDB-9, TDB-10, TDB-11, TDB-55, TDB-56, YDB-1, YDB-56 · Test: scenario-first

Files: modify src/chattersyn/ui/dashboard/panel.py, ui/tab_header.py, ui/main_window.py
(View menu action text), ui/settings_dialog.py (`"toggle_dashboard": "Dashboard"`);
tests tests/test_main_window_dashboard.py, tests/test_dashboard_panel.py,
tests/test_settings_dialog.py

Interfaces:
- Produces: `TITLE = "Dashboard"`; `DashboardPanel.set_title(name: str)`; tab header
  button always enabled (`set_dashboard_available` removed with its callers).

1. Update the tests that assert "Twitch Dashboard" to the Global Constraints' names;
   replace `test_youtube_only_tab_button_disabled_menu_still_toggles` with
   `test_youtube_only_tab_button_enabled` (TDB-5); add `test_tooltip_shows_hotkey`
   ("Dashboard (Ctrl+D)", YDB-1) and `test_saved_binding_kept_after_rename` (saved
   `hotkeys.toggle_dashboard` = Ctrl+Shift+D → label "Dashboard", Ctrl+Shift+D toggles;
   YDB-56). Run them. Expected: FAIL on the old names and the disabled button.
2. Implement the renames and the always-enabled button.
3. Run the verify command, then `QT_QPA_PLATFORM=offscreen uv run pytest -q`. Expected:
   PASS.
4. Commit `feat(dashboard): rename the panel to Dashboard; button on every tab`.

- [x] 3.2 YouTube section widget — verify: uv run pytest tests/test_youtube_section.py -q passes

Covers: YDB-10, YDB-11, YDB-35, YDB-60 · Test: scenario-first

Files: create src/chattersyn/ui/dashboard/youtube_section.py; test
tests/test_youtube_section.py

Interfaces:
- Produces: `class YouTubeSection(FoldSection)` titled "YouTube"; signals
  `save_requested`, `connect_clicked`; `set_channel(name: str)`, `set_values(title: str,
  category_id: str)`, `values() -> tuple[str, str]`, `set_live(started_at: datetime |
  None, viewers: int | None, likes: int | None)` (None started_at = not live),
  `set_state_text(text: str)`, `set_subscribers(text: str)`, `set_connect(shown: bool)`,
  `set_editable(editable: bool)` (False: plain title label, no category, Save, Revert),
  `set_categories(items: list[tuple[str, str]] | None)` (id, name; None or the value
  not in it → category combo empty and disabled), `edits() -> tuple[str | None, str |
  None]`, `set_edits(title, category_id)`, `edited_fields() -> set[str]`,
  `clear_edits()`, `status: StatusLine`, `stop()`. Enter in the title field and Save
  emit `save_requested`; Revert clears edits and shows `values()`. Viewers via
  `tab_header.format_viewers`, uptime via `format_uptime`, ticking each second.

1. Write `test_live_values_painted` (YDB-10 values), `test_uptime_ticks` (YDB-11, fake
   clock), `test_revert_restores_current` (YDB-35), `test_category_disabled_without_list`
   (YDB-60: title still editable, Save emits), `test_not_editable_hides_fields`,
   `test_enter_requests_save`, `test_edited_marks`. Run them. Expected: FAIL
   (ImportError).
2. Implement, reusing `StreamInfoSection`'s edited-mark styling.
3. Run the verify command. Expected: PASS.
4. Commit `feat(dashboard): YouTube section widget`.

- [x] 3.3 Panel layout per tab and logo feed rows — verify: uv run pytest tests/test_dashboard_panel.py -q passes

Covers: TDB-20, YDB-7, YDB-8 · Test: scenario-first

Files: modify src/chattersyn/ui/dashboard/panel.py, ui/dashboard/activity_feed.py;
test tests/test_dashboard_panel.py

Interfaces:
- Consumes: `YouTubeSection` (3.2), `FeedEntry.platform` (2.1).
- Produces: `panel.youtube`; `DashboardPanel.set_layout(*, twitch: bool, youtube: bool,
  twitch_connect: bool)` (connect line replaces Stream info and Quick actions when
  `twitch and twitch_connect`); `panel.connect_clicked` kept for the line's link;
  `PAGES` and `set_page` removed; `sections()` lists the YouTube section in order;
  `ActivityFeedSection.entry_clicked = Signal(object)` emitting the `FeedEntry`; each
  row's icon is `platform_logo(entry.platform, 16)`.

1. Write `test_section_order` (Stream info, Quick actions, YouTube, Activity feed),
   `test_layout_youtube_only`, `test_layout_twitch_connect_line`,
   `test_folding_youtube_grows_feed` (YDB-7), `test_feed_rows_have_platform_logo`
   (YDB-8), `test_entry_click_emits_entry`; keep TDB-20's test. Run them. Expected:
   FAIL.
2. Implement.
3. Run the verify command. Expected: PASS.
4. Commit `feat(dashboard): sections per tab, YouTube section in the panel, logo rows`.

## 4. Controllers

- [x] 4.1 Panel follows the tab: layout, header name, merged feed — verify: QT_QPA_PLATFORM=offscreen uv run pytest tests/test_main_window_dashboard.py tests/test_main_window_youtube_dashboard.py -q passes

Covers: TDB-16, TDB-17, TDB-18, TDB-19, YDB-2, YDB-3, YDB-4, YDB-5, YDB-6, YDB-8, YDB-41 · Test: scenario-first

Files: modify src/chattersyn/ui/dashboard_controller.py, ui/main_window.py; create
src/chattersyn/ui/youtube_dashboard_controller.py (only `channel_name` here); tests
tests/test_main_window_dashboard.py, create tests/test_main_window_youtube_dashboard.py

Interfaces:
- Consumes: `set_layout`, `set_title`, `entry_clicked` (3.1, 3.3), `ActivityFeed.add/
  merged` (2.1).
- Produces: `dashboard_controller.note_youtube_message(win, msg: Message, channel_id:
  str)`; `youtube_dashboard_controller.channel_name(win, tab) -> str` (last known YouTube
  channel title for the tab, "" when unknown); `MainWindow._open_usercard_by_login(tab,
  login, *, platform: Platform | None = None)` (YOUTUBE synthesizes a YouTube author
  with `user_id` = the entry's `user_id` when no row matches).
- main_window: the YouTube branch of `_on_bridge_message` calls
  `note_youtube_message` once per message with the first matching tab's
  `youtube_channel_id` (none known → skip).

1. Write `test_youtube_only_tab_shows_youtube_and_feed` (TDB-17),
   `test_twitch_only_tab_has_no_youtube_section` (YDB-4), `test_dual_tab_all_sections`
   (YDB-5), `test_no_account_youtube_only` (TDB-18), `test_no_account_dual_tab_connect_line`
   (YDB-6), `test_connect_restores_twitch_sections` (TDB-19), `test_header_dual_tab`
   ("Dashboard — alice", YDB-2), `test_header_youtube_only` ("Dashboard — Alice Live",
   YDB-3), `test_mixed_feed_order_and_logos` (YDB-8), `test_youtube_entry_opens_youtube_card`
   (YDB-41), `test_message_without_channel_id_ignored`; keep TDB-16's test. Run them.
   Expected: FAIL.
2. Implement.
3. Run the verify command, then `QT_QPA_PLATFORM=offscreen uv run pytest -q`. Expected:
   PASS.
4. Commit `feat(dashboard): panel follows Twitch and YouTube tabs; merged feed`.

- [x] 4.2 YouTube section state, subscriber count and Connect YouTube — verify: QT_QPA_PLATFORM=offscreen uv run pytest tests/test_main_window_youtube_dashboard.py -q passes

Covers: YDB-10, YDB-12, YDB-13, YDB-14, YDB-15, YDB-16, YDB-17, YDB-18, YDB-19, YDB-20, YDB-21, YDB-22, YDB-23, YDB-46, YDB-47, YDB-48, YDB-49, YDB-50, YDB-57 · Test: scenario-first

Files: modify src/chattersyn/ui/youtube_dashboard_controller.py, ui/main_window.py,
ui/dashboard_controller.py; test tests/test_main_window_youtube_dashboard.py

Interfaces:
- Consumes: `YoutubeState` fields and `public_pool`/`pool_resume_at` (1.1), texts
  (1.2), `YouTubeSection` (3.2).
- Produces: `on_state(win, tab, event: YoutubeState)` (called from `_on_youtube_state`),
  `on_current_tab(win)`, `on_shown_changed(win, shown: bool)`, `on_account_changed(win)`
  (YouTube auth_state), `stop(win)`; subscriber reads with
  `win._youtube.api.channel_by_id(channel_id)` (`statistics.subscriberCount`,
  `hiddenSubscriberCount`); the timer's timeout calls `_subscriber_tick(win)`;
  `connect_clicked` → `win._connect_youtube()`; Connect shown when the tab's state is
  AUTH_REQUIRED or `not win._youtube.can_read()`.

1. Write, with a fake `win._youtube` (counting api calls, `can_read`, `owns_channel`,
   pool methods): `test_live_state_painted` (YDB-10), `test_no_likes_reported`
   (YDB-12), `test_no_extra_video_reads` (YDB-13), `test_subscribers_shown` /
   `test_subscribers_hidden` (YDB-14, 15), `test_three_reads_in_25_minutes` (fire
   `_subscriber_tick` twice; YDB-16), `test_only_shown_tab_read` (YDB-17),
   `test_hidden_panel_reads_nothing` (YDB-18), `test_scheduled_offline_quota_texts`
   (YDB-19, 20, 21), `test_connect_youtube_link` / `test_connect_then_stream_shown`
   (YDB-22, 23), `test_channel_and_title_after_end` (YDB-46),
   `test_checking_shows_no_channel` (YDB-47), `test_failed_read_keeps_count` (YDB-48),
   `test_read_waits_for_channel` (YDB-49), `test_pool_used_up_skips_read` (YDB-50),
   `test_cached_count_on_return` (YDB-57), `test_late_subscriber_answer_not_painted`,
   `test_no_timer_after_close`. Run them. Expected: FAIL.
2. Implement.
3. Run the verify command, then `QT_QPA_PLATFORM=offscreen uv run pytest -q`. Expected:
   PASS.
4. Commit `feat(dashboard): YouTube section follows the tab's stream; subscriber count`.

- [x] 4.3 Editing, category list and saving on the own stream — verify: QT_QPA_PLATFORM=offscreen uv run pytest tests/test_main_window_youtube_dashboard.py -q passes

Covers: YDB-24, YDB-25, YDB-26, YDB-27, YDB-28, YDB-29, YDB-32, YDB-33, YDB-34, YDB-36, YDB-37, YDB-38, YDB-51, YDB-52, YDB-53, YDB-58, YDB-59, YDB-60 · Test: scenario-first

Files: modify src/chattersyn/ui/youtube_dashboard_controller.py; test
tests/test_main_window_youtube_dashboard.py

Interfaces:
- Consumes: `video_categories`, `videos(signin=True)`, `update_video_snippet`,
  `pool_resume_at` (1.1); `next_editable`, `region_and_language` (1.2); section editing
  API (3.2); per-tab state (4.2).
- Produces: `save(win)` (async): shared pool used up → status error `"YouTube quota
  used up until <time>."`, nothing sent; else read the snippet, keep every field but
  `title` and `categoryId`, update, then the status texts; failure → `"Save failed:
  <reason>"`. Edits stored per `(tab_key, video_id)`.

1. Write `test_enter_saves_title` (YDB-24), `test_category_pick_saved` (YDB-25),
   `test_title_only_keeps_category_description_tags` (YDB-26), `test_scheduled_editable`
   (YDB-27), `test_other_channel_not_editable` (YDB-28), `test_ended_not_editable`
   (YDB-29), `test_category_list_read_once` (YDB-32), `test_check_keeps_edits` (YDB-33),
   `test_edits_survive_tab_switch` (YDB-34), `test_refused_save_reason` (YDB-36),
   `test_save_costs_51_units` (YDB-37), `test_quota_used_up_blocks_save` (YDB-38),
   `test_current_category_shown` (YDB-51), `test_failed_list_read_retried` (YDB-52),
   `test_next_video_drops_edits` (YDB-53), `test_editable_during_quota_wait` (YDB-58),
   `test_both_saved_one_line` (YDB-59), `test_title_saves_without_list` (YDB-60),
   `test_save_result_after_switch_not_painted`, `test_video_changed_during_save`. Run
   them. Expected: FAIL.
2. Implement.
3. Run the verify command, `uv run ruff check src/ tests/ scripts/` and
   `QT_QPA_PLATFORM=offscreen uv run pytest -q`. Expected: PASS, clean.
4. Commit `feat(dashboard): edit the own YouTube stream's title and category`.
