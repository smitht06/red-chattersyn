# ChatterSyn Homebrew tap

macOS cask tap for
[ChatterSyn](https://github.com/smitht06/red-chattersyn) — a dual Twitch +
YouTube chat client. Republished automatically by CI on every release tag.

## Install

```sh
brew tap smitht06/chattersyn
brew trust smitht06/chattersyn   # brew 7.0.10+ requires trusting third-party taps
brew install --cask chattersyn
```

## Update

```sh
brew upgrade --cask chattersyn
```

## Remove

```sh
brew uninstall --cask chattersyn          # keep preferences
brew uninstall --cask --zap chattersyn    # also trash its Preferences, Application Support and Caches folders
```

## Notes

- Apple Silicon only (arm64), macOS 14.4 or later (Qt 6.12). The cask
  declares `:sonoma` (14.0) because Homebrew has no 14.4 symbol.
- Signed with a Developer ID and notarized by Apple: it opens normally,
  whether installed with brew or from the DMG on the
  [releases page](https://github.com/smitht06/red-chattersyn/releases/latest).
- Credentials are stored in the Keychain under the service name
  `red-chattersyn`; `--zap` does not touch the Keychain. To remove leftover
  entries, open Keychain Access, search for "red-chattersyn", and delete them.
