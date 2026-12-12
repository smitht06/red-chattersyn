## Why

The developer has rejoined the Apple Developer Program. Today macOS users can only get
ChatterSyn as an unnotarized zip through Homebrew. That build is not sandboxed, has no
App Store identity and runs its own update check, so it can't be submitted to the Mac
App Store. Nothing in the repository can build, sign, upload or describe an App Store
version.

## What Changes

- A new App Store build of ChatterSyn: ChatterSyn.app, bundle ID
  net.redcyberdragon.ChatterSyn, App Sandbox, Apple silicon, macOS 14.4+. Its version
  follows the release and its build number always grows.
- Differences in the App Store build:
  - no update check;
  - no built-in Google sign-in until Google verifies the app (the user's own API key
    or Google client still work, and Connect YouTube explains this);
  - chat logs always in the app's own folder;
  - its own Keychain entries and a fresh start;
  - the Ko-fi link only on the US App Store storefront.
- Ko-fi (https://ko-fi.com/redcyberdragon) in Settings → About of every other build,
  in the README, on the website and as GitHub's Sponsor button.
- CI builds and smoke-tests the sandboxed app on every push. On every v* tag it signs,
  validates and uploads the build to App Store Connect (release candidates go to
  TestFlight). On stable tags it also prepares the App Store version with What's New
  from the release notes. The developer presses Submit. The App Store job never holds
  up the GitHub, APT or Homebrew releases.
- A local script for sandboxed test builds. A setup checklist (docs/app-store-setup.md)
  and a checker (scripts/appstore_check.py) for the Apple side.
- A listing kit (packaging/appstore/) in English (U.S.) with the name, subtitle,
  description, keywords, categories, age-rating, privacy and content-rights answers,
  screenshots and review notes. App Review gets a Twitch demo account and a YouTube
  API key for review, kept until the built-in YouTube sign-in ships.
- The release tools report the App Store job, and the privacy policy gains an App Store
  section.

## Capabilities

### New Capabilities
- `app-store`: the App Store build (identity, sandbox, own sign-in storage, chat-log
  folder, YouTube without the built-in sign-in), its CI upload and version
  preparation, local test builds, the setup checklist and checker, the listing kit and
  the release tools' App Store reporting.

### Modified Capabilities
- `update-notice`: the App Store build sends no update request and hides the setting.
- `first-run`: the welcome panel's Connect YouTube in the App Store build.
- `distribution`: licence notices in ChatterSyn.app; the Ko-fi link in Settings →
  About.
- `public-docs`: the privacy policy's App Store section; Ko-fi in the README, on the
  site and on GitHub.

## Impact

- Build: the PyInstaller spec gains an App Store variant (bundle ID, Info.plist keys,
  entitlements, a build-time App Store switch).
- CI: build.yml gains an App Store job on macos-15 that uses the new Apple secrets.
- Scripts: a local test build, appstore_check.py, and the release tools (watch,
  verify) plus the /release and /prerelease skills.
- App code: the update-notice service, YouTube auth and the Connect YouTube entry
  points, chat-log paths, the secrets store's Keychain service name, Settings → About,
  and a StoreKit storefront check through ctypes.
- New files: docs/app-store-setup.md, packaging/appstore/, .github/FUNDING.yml.
- Site: the privacy policy, and the home page's Ko-fi link.
- Unchanged: the Homebrew build keeps com.chattersyn.app.
