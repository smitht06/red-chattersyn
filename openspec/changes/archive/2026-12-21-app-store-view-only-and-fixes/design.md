# Design: app-store-view-only-and-fixes

## Decision log

<!-- grillspec: depth=standard council=no budget=15 asked=24 -->

### Open

### Settled

- [x] D1 Scope — **one change and one release** for App Store YouTube view-only, the `_expire_disable` timer bug and the open deferred minors · user · alternatives: separate changes and releases · reversible: cheap
  > "roll this into 1 release/change"
- [x] D2 Goal of view-only — **the first App Store submission no longer waits for Google's verification of the built-in sign-in** · user · alternatives: keep the built-in sign-in in the App Store build and wait for Google (submitted 17 Dec; up to ~10 days, longer if Google asks for changes) · reversible: cheap
  > "if app review on google takes that long can we simplify it to view only for youtube for the app store release?" (17 Dec)
- [x] D3 YouTube in the App Store build without ChatterSyn's sign-in — **a built-in YouTube API key from a new Google Cloud project used only by the App Store build**: public chats work out of the box; that project's 10,000 units/day stays apart from the pool the other builds' built-in sign-in shares; the key ships inside the app, restricted to the YouTube Data API, so abuse only drains the App Store pool (roughly 28 two-hour streams a day across all App Store users until its quota is raised); the developer creates the project and key, and CI adds the key to the App Store build only, from a GitHub Actions secret (the repo is public, and GitHub's push protection blocks Google API keys) · accepted · alternatives: a built-in key in the existing project (shares the main pool, and an extracted key drains it for everyone), own API key only (YouTube shows nothing until the user creates a key; App Review needs a review-only key) · reversible: cheap
- [x] D4 Own Google client in the App Store build — **kept**: Settings → Accounts still offers "Use own Google client"; people with their own Google Cloud project can sign in and send, moderate and edit on YouTube; reviewers never need it · accepted · alternatives: remove it (strictly no YouTube sign-in in the App Store build) · reversible: cheap
- [x] D5 Chat safety — **included in this change**: ignoring users, a hidden-words filter, reporting, published contact details (App Review guideline 1.2), so this release's App Store build can go to App Review · accepted · alternatives: its own change (the App Store launch would need a second release) · reversible: cheap
- [x] D6 Timer fix scope — **both one-shot timers not tied to the window** (`_expire_disable`, main_window.py 1003, and the "no keyring" warning box, 2353) get the window as their context, so Qt cancels them when it goes away · accepted · alternatives: only `_expire_disable` · reversible: cheap
- [x] D7 Own YouTube API key in the App Store build — **the user's own key replaces the built-in key**: they read with their own 10,000 units a day, as an own key already works in the other builds · accepted · alternatives: always the built-in key · reversible: cheap
- [x] D8 Built-in sign-in later — **comes back to the App Store build in a later App Store update once Google verifies ChatterSyn** (a small follow-up change; App Store rules forbid switching features on remotely); the built-in key can stay for reading · accepted · alternatives: the App Store build stays view-only for good · reversible: cheap
- [x] D9 Connect YouTube in the App Store build (welcome panel, Settings → Accounts, Stream tab, Dashboard) — **a short explanation box**: the App Store version reads public YouTube chats without signing in; to send, moderate or edit your stream, sign in with your own Google Cloud client; buttons "Use Own Google Client…" and "Close"; no promise of a future update (App Review dislikes "coming soon") · accepted · alternatives: hide Connect YouTube (own client only in Settings → Accounts), go straight to the client-file picker · reversible: cheap
- [x] D10 Stored built-in sign-in in the App Store build (TestFlight testers of builds 139.1–143.1) — **forgotten quietly when the app starts**: deleted on that Mac only, never revoked at Google (revoking would also sign ChatterSyn out on the tester's other computers); they read with the built-in key and can sign in with an own client · accepted · alternatives: kept until the token renewal fails and shows the usual error · reversible: cheap
- [x] D11 App Review access for YouTube — **a public channel, no account**: reviewers read any public live chat with the built-in key; the review notes name a 24/7 live channel to open; the Google demo account drops out of the review notes, and the listing push stops asking for it · accepted · alternatives: keep the Google demo account for the own-client path (reviewers would also need a client file) · reversible: cheap
- [x] D12 Ignoring a user — **Ignore/Unignore in the user card and a list in Settings, for Twitch and YouTube; their messages stop showing in ChatterSyn; ignoring a Twitch user also blocks them on Twitch itself** (whispers too; needs a new Twitch permission, `user:manage:blocked_users`, so Twitch users grant again); YouTube has no blocking API, so a YouTube ignore stays in ChatterSyn · user (over the recommended ChatterSyn-only ignore) · alternatives: ChatterSyn only (no new permission) · reversible: costly (a permission added to Twitch sign-ins)
- [x] D13 Hidden words — **a Hidden words list in Settings; a message containing one (whole word, any case) doesn't show; the list starts empty**; the review notes say Twitch's AutoMod and YouTube's own filters also apply · accepted · alternatives: mask the word with *** (the rest stays visible); a built-in starter list of slurs, on by default (needs upkeep, hides innocent messages) · reversible: cheap
- [x] D14 Report and contact — **Report in the user card opens the person's Twitch or YouTube channel page with a one-line hint to use its ⋮ menu** (neither platform has a report link, and their APIs can't report a person or a chat message); **contact: a support email address the developer sets up (for example forwarded by Cloudflare Email Routing) plus GitHub Issues**, shown in Settings → About, on the website and behind the App Store support URL (the website) · accepted · alternatives: GitHub Issues only (needs a GitHub account; Apple may not count it as easy to reach) · reversible: cheap
- [~] D15 Terms agreement — **App Store build only: the welcome panel asks once to agree that there's no tolerance for objectionable content or abusive users, and that Twitch's and YouTube's rules apply** (Apple's 1.2 rejections commonly ask for it, though the guideline text doesn't) · accepted · alternatives: no agreement (if App Review asks, a review round of a few days) · reversible: cheap · superseded by D26
- [x] D16 Twitch's block list — **mirrored**: when signed in, ChatterSyn reads the Twitch block list (`user:read:blocked_users`, asked in the same grant as blocking) and hides those people too; they appear in Settings' ignore list, and Unignore unblocks them on Twitch · accepted · alternatives: only ChatterSyn's Ignore blocks (one permission; people blocked on twitch.tv still show) · reversible: cheap
- [x] D17 Deferred minors in scope — **all four groups**: bugs users can hit (about 30), release and repo safety, docs and test gaps, and code structure (three import cycles, splitting main_window.py) · user (code structure over the recommendation to leave it for its own change) · alternatives: leave code structure out (a risky refactor inside a big release, nothing visible) · reversible: cheap
- [x] D18 The Twitch block permissions (D12, D16) — **in the basic Chat level, so anyone signed in can block; asked when they first ignore a Twitch user**: ChatterSyn hides that person at once, and a chat line offers "Grant permission" to block on Twitch too; nobody is made to sign in again otherwise · accepted without discussion · alternatives: ask every Twitch user right after the update · reversible: cheap
- [x] D19 What ignoring and hidden words hide — **ignores match the account, so a name change doesn't undo them; hidden from chat, the OBS browser source, highlight and mention sounds and the Activity feed; the chat log file still records them** (evidence for moderators) · accepted without discussion · alternatives: match by name; also leave them out of the chat log · reversible: cheap
- [x] D20 The App Store listing for the view-only build — **rewrite its YouTube lines** (chats are read without signing in; sending, moderating and editing need your own Google Cloud client), **replace the shared-limit paragraph, check the 3 screenshots and re-shoot any that shows a YouTube sign-in** · accepted without discussion · reversible: cheap
- [x] D21 Declining the terms agreement — **quits ChatterSyn; the agreement is asked again at the next start** · accepted without discussion · alternatives: use without agreeing · reversible: cheap
- [x] D22 The built-in key's GitHub secret missing — **the app-store job fails**, so a build that can't read YouTube never reaches TestFlight or App Review · accepted without discussion · alternatives: build without the key · reversible: cheap
- [x] D23 More quota for the App Store project — **not now**: the setup doc says how to ask Google once App Store users run out (about 28 two-hour streams a day in all); until then the run-out message points to an own API key · accepted without discussion · alternatives: request it now · reversible: cheap
- [x] D24 YouTube in every build — **keep the gap for now**: only the App Store build is view-only, and only until Google verifies (D8 then makes every build the same again); the other builds keep the one-click Google sign-in and get no built-in reading key · accepted · alternatives: read without signing in in every build (the key also ships in the public downloads; one shared reading limit), view-only in every build (current users lose YouTube sending; costly to undo) · reversible: cheap
  > "wait, would it make more sense to just make all releases the same with yt view only? so theres consistancy?"
- [x] D25 The review notes' fallback API key — **dropped**: the review notes name a 24/7 live channel to open, and the listing push asks for neither a key nor a Google account; if the built-in key's daily limit ran out during review, App Review would come back (one extra round) · accepted · alternatives: keep a fallback key from another Google project (the listing push asks for it every run) · reversible: cheap
- [x] D26 Terms agreement (supersedes D15's welcome-panel placement) — **App Store build only: a window before the main window opens, shown once, with "Agree" and "Quit"**, for new users and existing testers alike: no tolerance for objectionable content or abusive users, and Twitch's and YouTube's rules apply; App Review sees it on first launch · accepted · alternatives: the welcome panel only (anyone with an account connected is never asked) · reversible: cheap
- [x] D27 A way back from an own Google client — **"Stop Using Own Client" next to "Use Own Google Client…", shown only while one is saved**: it forgets the saved client and its YouTube sign-in on this computer without revoking anything at Google, so the built-in sign-in, or the App Store build's built-in key, takes over · accepted · alternatives: leave it out (only deleting a Keychain item by hand) · reversible: cheap
- [x] D28 CI runs that don't upload, without the built-in key's secret — **fail only when uploading**: a tag that would upload fails before the upload; other runs build and smoke-test without the key and leave a notice naming the missing secret, as for missing Apple secrets · accepted · alternatives: fail every App Store job until the secret exists · reversible: cheap
- [x] D29 Who pays for public reads in the App Store build while signed in with an own Google client (no own API key) — **their own client**: every YouTube call uses that sign-in, as in the other builds; the built-in key serves only people who aren't signed in, which keeps the App Store pool for them · accepted · alternatives: the built-in key pays for reading (each own-client user also draws on the shared limit) · reversible: cheap
- [x] D30 Unignore — **only new messages show**: the messages hidden while the person was ignored don't come back (the chat log file still has them) · accepted · alternatives: bring this session's hidden messages back in the open tabs · reversible: cheap
- [x] D31 The support email address — **support@redcyberdragon.net**, forwarded to the developer (for example by Cloudflare Email Routing), set up before the release; shown with GitHub Issues in Settings → About, on the website and in the privacy policy · accepted · alternatives: chattersyn@redcyberdragon.net · reversible: cheap
- [x] D32 Keeping Twitch ignores and the Twitch block list in step — **Twitch decides, nothing later**: ChatterSyn blocks or unblocks only when the user ignores or unignores (or right after a grant, for that person); ignores made while signed out, without the permission, under another Twitch account or whose block failed stay ChatterSyn-only and are never blocked later on their own; at start and after a sign-in or grant, the signed-in account's block list is read: people on it are ignored, and people ChatterSyn knows as blocked for that account who are gone from it stop being ignored; an unblock that fails or can't be made adds a row saying to unblock them on twitch.tv; a failed read changes nothing · accepted · alternatives: catch up at the next sign-in (remembered blocks and unblocks made later, on whichever account is signed in) · reversible: cheap

## Goals / Non-Goals

Goals:
- The App Store build can go to App Review without waiting for Google's verification
  (D2), with public YouTube chats working out of the box (D3).
- Chat safety in every build that meets App Review guideline 1.2 (D5, D12–D16, D18, D19,
  D26, D30).
- The two timers end with their window (D6), and the deferred minors are cleared (D17).

Non-Goals:
- The built-in Google sign-in in the App Store build: a later App Store update brings it
  back once Google verifies (D8).
- A reading key in the other builds (D24).
- A built-in list of hidden words (D13), reports sent by ChatterSyn itself (D14), and more
  quota for the App Store project now (D23).
- Adding people to the ignore list by name in Settings: Settings lists and removes; people
  are ignored from their user card (D12).

## Deferred minors (D17)

Every minor issue D17 brought in, with where it was found and the scenario that covers
it. "Plan only" means no behaviour is specified: the plan gives it a task with a test
where one can prove it.

Bugs users can hit:
1. Quitting cuts off a running Twitch sign-in renewal (mac-app-store review) → AVF-90
2. A hung shutdown step outlasts the 15-second limit, and the time-out skips the chat
   log's tail (mac-app-store review) → AVF-91
3. A failing shutdown step skips the steps after it (mac-app-store review) → AVF-92
4. A warning box vanishes with a short-lived dialog (mac-app-store review) → AVF-88
5. The Settings window is never freed (mac-app-store review) → AVF-89
6. A bad Google client file shows no box (mac-app-store review) → AVF-70
7. "Complete Twitch sign-in in your browser…" stays after a declined grant
   (public-release review) → AVF-71
8. Dashboard: a save finishing while the panel is hidden leaves "edited" (dashboard
   review) → AVF-76
9. Dashboard: a save that needs a sign-in drops the edits (dashboard review) → AVF-77
10. Dashboard: the "Save failed" line follows tab switches (dashboard review) → AVF-78
11. Dashboard: a second tab on the same stream shows the old title for ~2 min (dashboard
    review) → AVF-79
12. Dashboard: the Stream tab shows the previous broadcast's category for ~2 min
    (dashboard review) → AVF-80
13. Dashboard: likes ~2 min late on channel and video tabs (dashboard review) → AVF-81
14. Dashboard: the category list is rebuilt every ~2 min (dashboard review) → AVF-82
15. Dashboard: a late paint restarts the uptime timer after closing (dashboard review)
    → AVF-83
16. Dashboard: closed tabs' records are kept (dashboard review) → AVF-84
17. EventSub: a server move leaks the old socket (EventSub review) → AVF-97
18. EventSub: a half-open socket takes 10 s to close (EventSub review) → AVF-98
19. EventSub: the retry count isn't reset per session (EventSub review) → AVF-99
20. EventSub rows reset the "(N times)" stacking (EventSub review) → AVF-100
21. Switched-off EventSub rows still trigger highlights (EventSub review) → AVF-101
22. Pins: the own row's pin icon waits for the next mouse move (pins review) → AVF-102
23. Pins: a closed tab's banner timer ticks on (pins review) → AVF-103
24. Pins: pin click tasks aren't stopped at quit (pins review) → plan only, a test of the
    living PRF-42
25. /unpin says "There's no pinned message." when the lookup failed (pins review)
    → AVF-104
26. The daily update check drifts after sleep (public-release review) → AVF-105
27. An empty `{}` secrets.json is kept forever (google-signin review) → AVF-107
28. Own sent messages are missing from chat logs (#202) → AVF-106
29. Quota rows are missing from chat logs (google-signin review) → AVF-64
30. The send tooltip still says "signed out" after signing in again during a wait
    (google-signin review) → AVF-63
31. No way back to the built-in Google client (google-signin review; settled by D27)
    → AVF-67..69

Release and repo safety:
32. Certificate downloads don't retry, and the older intermediate is a hard dependency
    (developer-id M1) → AVF-108, AVF-109
33. A temporary keychain isn't always deleted (developer-id M2) → AVF-110
34. `*.p12` and `*.provisionprofile` aren't git-ignored (developer-id M4, listing-push review)
    → AVF-43
35. appstore_ci.py's ::error line isn't escaped (mac-app-store review) → AVF-42
36. The listing push trims answers, the password too (listing-push review) → AVF-55
37. The listing push shows no progress while uploading or processing (listing-push
    review) → AVF-44
38. The listing push prints a dangling colon for FAILED without errors (listing-push
    review) → AVF-45
39. The listing push hides text after the 300-character cut (listing-push review)
    → AVF-56
40. A workflow test misses block-list `needs:` (mac-app-store review) → plan only

Docs and test gaps:
41. What's New may name other platforms, guideline 2.3.10 (mac-app-store review)
    → AVF-57, AVF-126
42. The review notes don't say why picked files open read-write (mac-app-store review)
    → MAS-57
43. The screenshots show Qt's in-window menu bar (mac-app-store review) → AVF-50
44. The setup checklist says "the review accounts" (google-signin review) → MAS-37
45. The release skills' Submit for Review reminder still waits for Google (D2) → plan only
46. PLACEHOLDERS and NOTES_ANSWERS duplicate each other (google-signin review) → plan only
47. A stale dashboard_controller docstring (dashboard review) → plan only
48. Two flaky tests: TSR-18 (public-release review) and test_helix_streams_live → plan only
49. Tests the reviews found missing: the listing push's upload HTTP error and a FAILED
    screenshot at preview time (listing-push review); an unreadable grant at
    sign_in_completed, no run-out time then a sign-in, nothing to do when the pool isn't
    used up, a reloaded own-client grant renewing at Google (google-signin review)
    → plan only
50. A test lambda that is never disconnected (public-release review) → plan only
51. "Task exception was never retrieved" in test output (google-signin review) → plan only

Code structure (no visible change):
52. Three import cycles: twitch/dashboard and the YouTube service;
    dashboard_controller and youtube_dashboard_controller; dashboard_actions and
    dashboard_controller → plan only
53. main_window.py (~1,970 lines) split into smaller files → plan only

Already settled, no work: the release skills' "~45 min" and "4 assets" (developer-id
M3), the manual Homebrew run before a DMG release (developer-id M5: v0.10.18 has a DMG),
tasks.md line 320 of the archived mac-app-store change (archives stay as they are).
Developer-id M6 "nits" were never written down, so nothing is listed for them.

Not in D17's groups: the parked items (the Connect-vs-fallback login-deletion race, a
send right after a reconnect before the re-JOIN, the unverified gRPC quota detector and
the other parked YouTube notes), the Dashboard follow-ups (a Ctrl+D conflict check,
per-channel caching on tab switch) and the YouTube API's missing category for scheduled
broadcasts.

## Open questions

- OQ1 The support email address: settled by D31 (support@redcyberdragon.net).
- OQ2 The 24/7 live stream the review notes name (D11). Recommendation: a long-running
  public 24/7 stream with live chat on, checked live just before the listing push. Decide
  during execution.
