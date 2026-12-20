# Design: app-store-google-signin

## Decision log

<!-- grillspec: depth=standard council=no budget=15 asked=15 -->

> Facts (2026-12-12): the App Store build has no built-in Google client
> (`builtin_client_config()` returns None when `edition.is_app_store()`); mac-app-store
> D19/D20 chose to launch without it until Google verifies the app, with the user's own
> API key or own Google client meanwhile, and D32 keeps a review-only YouTube API key
> until the built-in sign-in ships. The built-in client asks for one scope,
> `youtube.force-ssl` (sensitive): until Google verifies, new users see "Google hasn't
> verified this app" and at most 100 users can sign in; in "Testing" only listed test
> users can, and refresh tokens die after 7 days. Verification needs domain ownership of
> chattersyn.redcyberdragon.net in Search Console, the homepage and privacy policy (both
> on the site; the policy has the Limited Use statement, YouTube Terms and Google Privacy
> Policy links and a revoke link), a scope justification and a demo video. Every built-in
> sign-in shares one Google project's 10,000 units/day (about 5-7 active users use it up);
> the quota extension needs Google's compliance audit (weeks); its draft
> (openspec/changes/archive/2026-11-09-youtube-quota-budget/quota-extension.md) predates
> the v0.10.14-16 Dashboard calls and still has placeholders. Turning the sign-in on must
> ship in an App Store build, never as a remote switch (2.3.1). v0.10.17rc2 is on
> TestFlight; nothing is submitted to App Review yet.

### Open

### Settled

- [x] D1 Launch gate — **Google verification first**: the first App Store submission, with the built-in sign-in turned on, waits until Google has verified the app (no "hasn't verified this app" screen, no 100-user cap); the quota extension may still be pending at launch · accepted · alternatives: wait for the quota extension too (moves the launch out the most); submit with the unverified sign-in (warning screen, 100-user cap, App Review may object) · reversible: cheap
  > Facts: the developer isn't sure of the consent screen's publishing status, or whether the domain is verified in Search Console; the verification steps start by checking both. In-app, a used-up shared pool shows only "YouTube quota used up — resumes at <time>" (tab/status) and "YouTube quota used up until <time>." (Dashboard): nothing says the quota is shared or points to an own API key or client.
- [x] D2 Release vehicle — **release v0.10.17 now** for GitHub/APT/Homebrew; the App Store version its tag prepares stays unsubmitted (verify's "Submit for Review" reminder doesn't apply to it), and the next stable release reuses that App Store version with the built-in sign-in turned on · accepted · alternatives: hold v0.10.17 as rc3 until Google approves (regular users wait days to weeks for fixes) · reversible: cheap
- [x] D3 Verification docs — **docs/google-verification.md** in the public repo, next to docs/app-store-setup.md: the verification checklist, the scope justification text and the demo-video script (nothing secret; reused when Google re-checks after a scope or logo change) · accepted · alternatives: the change folder (archived, harder to find); git-ignored audit/ (local only) · reversible: cheap
- [x] D4 Consent-screen logo — **upload ChatterSyn's logo** with the verification: a 120x120 PNG rendered from packaging/icon.svg; a later logo change needs Google to check it again · accepted · alternatives: leave it off (no logo; adding it later starts another check) · reversible: cheap
- [x] D5 Relay rate limit — **a launch prerequisite**: the Cloudflare rate-limit rule from docs/relay-rate-limit.md is applied before the first App Store submission and is a step of the launch checklist · accepted · alternatives: leave it on the open list (a flood from one address could use up the free daily Functions allowance and stop every YouTube sign-in) · reversible: cheap
- [x] D6 Shared quota — **explain it and point to an own key or client**: when the built-in sign-in's shared pool runs out, the app says it is ChatterSyn's daily YouTube limit shared by everyone using the built-in sign-in, when it resets, and that the user's own YouTube API key (public chats) or own Google client (everything) avoids it; the App Store description mentions the shared limit too · accepted · alternatives: a per-install daily cap (enforced only inside the app, more code and state, heavy users hit it sooner); nothing new · reversible: cheap
  > Facts: README.md and site/index.html already say YouTube features share one daily Google limit across the built-in sign-in and point to an own API key or Google app in Settings → Accounts. A user's own key or own client running out uses its own limit, so today's neutral "YouTube quota used up" fits it.
- [x] D7 Quota-extension request — **update the draft and submit it now**: add the Dashboard's YouTube calls (v0.10.14-16) to the Nov 9 draft and submit it while the verification runs · accepted · alternatives: submit after the App Store launch with real usage numbers (the 10,000/day limit stays weeks longer) · reversible: cheap
- [x] D8 Connect YouTube in the App Store build — **same as the other builds**: the built-in client is on in the App Store build; Connect YouTube signs in right away; the App Store YouTube message ("isn't in the App Store version yet") goes away; "Use Own Google Client…" stays in Settings → Accounts as in the other builds · accepted · alternatives: a notice before the first sign-in in the App Store build only · reversible: cheap
  > Facts: the App Store entitlements already include network.server (the sign-in's localhost redirect, used today by Twitch and the own Google client).
- [x] D9 App Review access — **a Google demo account plus the review key**: the review notes give a Google demo account with a YouTube channel, entered privately like the Twitch account, for signing in and sending a YouTube message; the review-only API key stays as the fallback (Google asks the reviewer for a verification code, or the shared quota is used up); the screen recording also shows the YouTube sign-in · accepted · alternatives: the demo account only (a challenged sign-in can stall the review); the key only (App Review may reject a sign-in feature it can't try, guideline 2.1) · reversible: cheap
  > Facts: ChatterSyn doesn't join an upcoming stream's chat (resolver: "chat not joinable before the stream starts"), so the YouTube send steps use any live stream, like the Twitch steps. App Store Connect has one Sign-In Information pair (the Twitch account), so the Google account goes into the notes through private placeholders the listing push fills in.
- [x] D10 Caveat replacement — follows D6, D8 and D9: every "the built-in YouTube sign-in comes in an update" text goes (listing.toml description, review-notes.md, docs/app-store-setup.md steps 12, 16 and 17); the description says YouTube sign-in shares a daily limit that an own key or client avoids; docs/app-store-setup.md keeps the review key as the fallback instead of "delete it once the sign-in ships" and adds the Google demo account · agent's call (follows D6, D8, D9; exact wording at spec review) · reversible: cheap
- [x] D11 Shared-limit explanation — **a chat row with a Settings link**: when the built-in sign-in's shared pool runs out, each waiting YouTube chat gets one system row (ChatterSyn's daily YouTube limit, shared by everyone using the built-in sign-in, is used up until <time>; the user's own YouTube API key or Google client avoids it) with a clickable Settings → Accounts link, like the "Grant permission" row; the tab status, the send switch's tooltip and the Dashboard line say "shared"; a user's own key or own client running out keeps today's message · accepted · alternatives: the status and tooltips only (easy to miss); a message box once a day (interrupts a stream) · reversible: cheap
- [x] D12 Quota-extension request — **docs/youtube-quota-extension.md** in the public repo, next to docs/google-verification.md: the updated request; placeholders (such as the project number) stay placeholders and are filled in only on Google's form; the archived Nov 9 draft stays as history · accepted · alternatives: a section of docs/google-verification.md (one long file); git-ignored audit/ (local only) · reversible: cheap
- [x] D13 Own client during a shared wait — **signing in with an own Google client ends the wait at once**: the used-up state belongs to ChatterSyn's Google project, so the waiting tabs start again and sending works again, on the user's own project quota · accepted · alternatives: keep waiting until the reset (the shared-limit row's advice would only help from the next day) · reversible: cheap
  > Facts (builder-check): an API key added during a sign-in quota wait already ends the wait for public reads (set_api_key wakes every watch); a waiting watch's chat already gets a plain "YouTube quota used up · resumes at HH:MM" row, which the shared-limit row replaces for the built-in sign-in (D11: one row); "uses the built-in client" means no own Google client is saved (auth.uses_builtin_client). Google's authorized domain is the top private domain redcyberdragon.net, whose DNS is on Cloudflare; the terms page is chattersyn.redcyberdragon.net/terms.
- [x] D14 Privacy policy — follows D8: the privacy policy's App Store section drops "No sign-in relay", and nothing in the policy says the App Store version skips the relay (the policy must match the app, and Google reads it during verification) · agent's call (follows D8) · reversible: cheap
- [x] D15 Shared-limit row for key readers — **every YouTube tab the run-out affects gets the row once**: when the built-in sign-in's shared pool runs out, tabs whose reads wait and tabs whose reads go on with the user's API key (their sends wait) both get the shared-limit row, once per run-out · accepted · alternatives: only tabs whose reads wait (key readers see only the "Shared…" tooltip and refusal, no hint about an own client) · reversible: cheap
- [x] D16 Logo replacement reminder — **remind on replace**: replace_logo.py apply and the /replace-logo report end with a reminder to upload packaging/google-consent-logo.png on the consent screen, after which Google checks the app again · accepted · alternatives: only docs/google-verification.md says it (easy to forget) · reversible: cheap
  > Facts (re-check): a run-out has to remember the client it happened under, so a wait's texts don't flip when an own client is saved without a finished sign-in, and so a sign-in with that same client doesn't end it; refused bans, timeouts and deletes have their own texts today; setup step 14 lists the listing push's private answers; a release squashes every local main commit and stages untracked files, so this work stays on a branch until v0.10.17 is tagged (D2).
- [x] D17 Run-out client — **the client of the sign-in in use**: a shared-pool run-out belongs to the Google client the sign-in in use was granted to (the stored grant's client), not the saved client config, so a saved own client whose sign-in was cancelled doesn't hide the shared limit, and finishing that sign-in ends the wait · accepted · alternatives: the saved client (as first specified: the run-out then counts as the own client's, its texts lose "Shared", and finishing that sign-in keeps the wait until midnight PT) · reversible: cheap
  > Facts (final review): after Settings → Accounts → Use Own Google Client… with the browser sign-in cancelled, the saved config is the own client while the stored grant, renewed through the relay, is still the built-in client's; a grant's client is google-auth's Credentials.client_id.

## Goals / Non-Goals

Goals:

- The App Store build ships with the built-in Google/YouTube sign-in, and its first
  App Store submission waits until Google has verified the app (D1, D8).
- Users learn why YouTube stopped when the shared quota runs out, and how their own key
  or Google client avoids it (D6, D11).
- The developer has the documents to get the app verified and the quota raised (D3,
  D4, D7, D12), and App Review can sign in to YouTube (D9).

Non-Goals:

- A per-install quota cap or any other new quota logic (rejected in D6).
- Changing the Twitch side, CI, the App Store job or verify's Submit for Review
  reminder (D2: the developer leaves v0.10.17's App Store version unsubmitted).
- Reading a scheduled stream's chat before it starts.
- Doing the Google Cloud console, Search Console, Cloudflare, quota-form or App Store
  Connect steps: the documents guide the developer through them.

## Open questions

None.
