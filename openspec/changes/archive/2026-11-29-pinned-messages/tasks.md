# pinned-messages — plan

## Goal

Real Twitch pins in one click from a hover icon, the channel's current pin in a banner
above chat, and a local pin wherever a real one isn't possible.

## Architecture

A Qt-free `services/twitch/pins.py` turns Helix pin answers into a `ChatPin` and maps
failures to reasons; `Helix` gains the three pin calls. A new `ui/pin_banner.py` draws
up to two pin rows. `ChatView` gets a hover pin button and Moderate pin lengths and
emits one `pin_requested(msg, duration)` signal; `ui/pin_controller.py` (thin
MainWindow delegates, like `usercard_controller.py`) decides real vs local, runs the
Helix calls, shows failure rows and runs one shared 30-second check per channel.

**Spec:** openspec/changes/pinned-messages/specs/pinned-messages/spec.md,
openspec/changes/pinned-messages/specs/twitch-mod-commands/spec.md

## Global Constraints

- "may pin" = `win._moderation.has_twitch_rights(channel)` AND a Twitch token whose
  scopes contain `auth.CHAT_MESSAGES_SCOPE` (`moderator:manage:chat_messages`).
- Check interval 30 s (`PIN_CHECK_SECONDS = 30`); one check per channel however many
  tabs show it; channels where you may not pin are never asked.
- Pin lengths: until the stream ends (no `duration_seconds`), 60, 300, 600, 1800.
- Tooltips: "Pin on Twitch (everyone sees it)" / "Pin for me only (viewers don't see it)".
- Row texts verbatim: "pinned by <name> · <m:ss> left", "pinned by <name> · until the
  stream ends", "Couldn't pin the message: <reason>.", "Couldn't unpin the message:
  <reason>.", "There's no pinned message.", "To pin a message, click the pin icon on it."
- Reasons: 403 "you're not allowed to pin in this channel", 404 "the message is gone",
  409 "it's already pinned", 429 "too many pins, try again in a moment", else
  "Twitch said <status>".
- A failed check changes nothing and adds no row. Pins never reach the OBS browser
  source. No new Twitch scope. `ChatView`'s existing "pinned" (auto-scroll follow)
  is unrelated: new names use "chat pin".

## Review Focus

1. Your own message's id is swapped in place when USERSTATE arrives → the hover icon
   must re-check the row on every mouse move, not cache "no id" (2.1 pins it with
   PIN-15).
2. The countdown timer and the check loop must stop when a tab closes or the app shuts
   down → no Qt timer or task left running (1.2 and 2.2 test it).
3. A check answer arriving after a newer pin/unpin from ChatterSyn must not bring back
   the old pin → each channel keeps a generation counter; a stale answer is dropped
   (2.2 tests it).
4. Broadcaster id lookups: `user_by_login` once per channel, cached for the session
   (2.2 asserts the call count with PIN-16).

## 1. Building blocks

- [x] 1.1 Helix pin calls and pin parsing — verify: uv run pytest tests/test_pins.py tests/test_helix.py -q passes

Covers: PIN-12 · Test: scenario-first

Files: create src/chattersyn/services/twitch/pins.py; modify
src/chattersyn/services/twitch/helix.py; test tests/test_pins.py, tests/test_helix.py

Interfaces:
- Produces: `HelixError.status: int | None` (set from the HTTP status in `_send`);
  `Helix.get_chat_pin(broadcaster_id, moderator_id) -> dict | None` (first `data[]`
  entry or None), `Helix.pin_chat_message(broadcaster_id, moderator_id, message_id,
  duration_seconds: int | None)` (PUT /chat/pins), `Helix.unpin_chat_message(
  broadcaster_id, moderator_id, message_id)` (DELETE /chat/pins).
- Produces in pins.py: `@dataclass ChatPin(message_id, sender_login, sender_name,
  pinned_by_name, text, emote_ranges: list[tuple[str, int, int]], ends_at:
  datetime | None)`; `pin_from_helix(entry: dict) -> ChatPin | None`;
  `failure_row(action: Literal["pin", "unpin"], status: int | None) -> str`;
  `PIN_LENGTHS = (None, 60, 300, 600, 1800)`.

1. Tests: `pin_from_helix` builds text and emote ranges from `message.fragments`
   (text + emote fragments, ranges in characters), `ends_at` None for a null field;
   `failure_row("pin", 403)` == "Couldn't pin the message: you're not allowed to pin in
   this channel." and each other reason, `failure_row("unpin", 500)` ends "Twitch said
   500."; Helix calls send the right method, path and query (httpx MockTransport),
   `duration_seconds` omitted for None, a 409 raises `HelixError` with `status == 409`.
   Expected: FAIL.
2. Implement. Expected: PASS; `uv run ruff check src/ tests/` clean.
3. Commit `feat(twitch): pinned chat API`.

- [x] 1.2 Pin banner widget — verify: uv run pytest tests/test_pin_banner.py -q passes

Covers: PIN-9, PIN-11, PIN-18, PIN-19, PIN-21 · Test: scenario-first

Files: create src/chattersyn/ui/pin_banner.py; modify src/chattersyn/ui/tab.py; test
tests/test_pin_banner.py

Interfaces:
- Consumes: `ChatPin`, `build_runs`, `twitch_emote_urls` (mapper), `Message`.
- Produces: `PinBanner(QWidget)` with `set_twitch_pin(pin: ChatPin | None, chat_msg:
  Message | None)`, `set_local_pin(msg: Message | None)`, signals
  `twitch_unpin_requested(str)` (message id) and `local_closed()`; `now` injectable
  (`Callable[[], datetime]`) and `tick()` for tests. `Tab.pin_banner` replaces
  `_pin_banner`; `Tab.show_pin` becomes `show_local_pin`; `Tab.twitch_unpin_requested`
  re-emits the banner's signal.

1. Tests: twitch row then local row (PIN-9); local × removes only that row and emits
   `local_closed` (PIN-11); a 60 s pin reads "pinned by X · 0:45 left" after 15 s and
   is gone at 60 s (PIN-18); "until the stream ends" for `ends_at` None; a long message
   lays out to two lines with the second ending "…" (PIN-19); with `chat_msg` given the
   name uses its colour and its runs (a 7TV `ImageRun` stays an image) (PIN-21);
   without it, Twitch emote ranges become images and the name uses the default colour;
   closing the banner stops its timer. Expected: FAIL.
2. Implement rows as small painted widgets: icon, name, a `QTextDocument` of the runs
   (images from `image_cache`, like the delegate's `_EmoteDocument`) clamped to two
   lines, the grey "pinned by" line, and a × button; one 1-second `QTimer` while a
   timed pin shows. Expected: PASS.
3. Commit `feat(ui): pin banner`.

## 2. Pinning in the app

- [x] 2.1 Hover pin button and Moderate pin lengths — verify: uv run pytest tests/test_chat_view_pin.py -q passes

Covers: PIN-4, PIN-5, PIN-15 · Test: scenario-first

Files: modify src/chattersyn/ui/chat_view.py, src/chattersyn/ui/tab.py; test
tests/test_chat_view_pin.py

Interfaces:
- Produces: `ChatView.set_chat_pin_mode(fn: Callable[[Message], Literal["real",
  "local"] | None])`; signal `pin_requested(object, object)` = (msg, duration) where
  duration is a `PIN_LENGTHS` value or the string "local"; the hover button's tooltip
  follows the mode. `Tab.pin_requested` re-emits it with the same arguments.

1. Tests: hovering a chat row shows the button at the row's right with the mode's
   tooltip; system rows and an own row with an empty id show none, and the same row
   shows it after its id is set in place (PIN-15, PIN-4); clicking emits (msg, None)
   for "real" and (msg, "local") for "local"; Moderate offers the five real lengths
   for "real" (PIN-5: "Pin for 5 minutes" emits (msg, 300)) and "Pin for me only" for
   "local". Expected: FAIL.
2. Implement a `QToolButton` on the viewport, placed on `visualRect(index)` on mouse
   move, hidden on leave/scroll. Expected: PASS.
3. Commit `feat(chat): pin button on hover`.

- [x] 2.2 Pin controller and the 30-second check — verify: uv run pytest tests/test_main_window_pins.py -q passes

Covers: PIN-1, PIN-2, PIN-3, PIN-6, PIN-7, PIN-8, PIN-10, PIN-12, PIN-16, PIN-17 · Test: scenario-first

Files: create src/chattersyn/ui/pin_controller.py; modify
src/chattersyn/ui/main_window.py; test tests/test_main_window_pins.py

Interfaces:
- Consumes: 1.1 Helix calls and `failure_row`, 1.2 `PinBanner`, 2.1 signals.
- Produces: `pin_mode(win, tab, msg)`, `async pin(win, tab, msg, duration)`,
  `async unpin(win, tab, message_id)`, `async check_channel(win, channel)`,
  `async check_loop(win)` (started with the services, cancelled in `shutdown()`).

1. Tests (fake Helix, demo-style window): real pin sends PUT without a duration and
   the banner shows it before any check (PIN-1); YouTube row and non-mod Twitch row
   become local pins with no request (PIN-2, PIN-3); a check finds a pin made
   elsewhere and one that's gone (PIN-6, PIN-7); a non-mod tab is never asked (PIN-8);
   × sends DELETE and removes the row (PIN-10); 403 adds the failure row and leaves the
   banner (PIN-12); two tabs on #chan over 60 s → 3 checks, 1 `user_by_login`
   (PIN-16); a failing check changes nothing (PIN-17); a stale check answer after an
   unpin is dropped; shutdown cancels the loop. Expected: FAIL.
2. Implement; wire tab signals in `_new_tab`/stream-tab creation; keep MainWindow
   delegates one line each. Expected: PASS.
3. Commit `feat(pins): pin and check Twitch pins`.

- [x] 2.3 /pin and /unpin — verify: uv run pytest tests/test_commands.py tests/test_main_window_pins.py -q passes

Covers: PIN-13, PIN-14, THM-26, THM-27 · Test: scenario-first

Files: modify src/chattersyn/services/commands.py, src/chattersyn/ui/main_window.py;
test tests/test_commands.py, tests/test_main_window_pins.py

Interfaces:
- Produces: `CommandOutcome.twitch_unpin: bool`; "pin" and "unpin" leave
  `_MOD_STUB_COMMANDS`.

1. Tests: "/pin hello" → no send, row "To pin a message, click the pin icon on it."
   (PIN-14); "/unpin" asks Twitch for the current pin and unpins it, the banner row
   goes (PIN-13); "/unpin" with no pin → "There's no pinned message."; a non-mod gets
   "Couldn't unpin the message: you're not allowed to pin in this channel."; "/poll"
   and "/settitle" unchanged (THM-26, THM-27). Expected: FAIL.
2. Implement through `pin_controller.unpin_current(win, tab)`. Expected: PASS.
3. Commit `feat(commands): /unpin`.

## 3. Docs

- [x] 3.1 README — verify: uv run pytest -q passes

Covers: — · Test: none: prose

Files: modify README.md

1. Add a short "Pinned messages" bullet under Features: the hover pin icon, real Twitch
   pins for broadcasters and mods, local pins elsewhere, the banner and its ×.
2. Run the full suite. Expected: PASS.
3. Commit `docs: pinned messages`.
