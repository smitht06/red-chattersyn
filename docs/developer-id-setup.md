# Developer ID setup

How the Mac download gets signed. On every pushed `v*` tag, the macOS build in
`.github/workflows/build.yml` signs chattersyn.app with the Developer ID certificate
and the hardened runtime. Apple then notarizes the app and the DMG, CI staples both
tickets and checks them with Gatekeeper. Mac users open the DMG, or install with
Homebrew, without a warning. Every other run (a push to main, a run started by hand)
signs the app ad hoc and reads no Apple secret.

Notarizing reuses the App Store Connect API key from the
[Mac App Store setup](app-store-setup.md) (steps 6 and 8): the secrets
`APPSTORE_API_KEY_P8`, `APPSTORE_API_KEY_ID` and `APPSTORE_API_ISSUER_ID`. This
checklist adds the certificate and its password.

Until both Developer ID secrets exist, every release tag fails: the macOS build stops
at **Developer ID secrets**, and no GitHub release, APT index or Homebrew cask is
published for the tag. Finish this checklist before the next release tag.

Keep the private files outside the repository, for example in `~/DeveloperID/`.
`scripts/release.sh` commits every untracked file in the repository, so a `.p12` left
there would be published. Never commit the certificate, its password or the API key.

### 1. Create the Developer ID Application certificate

Only the **Account Holder** of the Apple Developer Program membership can create it.

1. Make a certificate signing request on this Mac. Open **Keychain Access** and choose
   **Keychain Access → Certificate Assistant → Request a Certificate From a
   Certificate Authority…**. Enter your email and the common name `ChatterSyn`,
   choose **Saved to disk**, and save the request.
2. Open [Certificates](https://developer.apple.com/account/resources/certificates/list),
   click **+**, choose **Developer ID Application**, and click **Continue**.
3. Choose **G2 Sub-CA (Xcode 11.4.1 or later)**, upload the request, and click
   **Continue**. Download the certificate and double-click it to add it to your login
   keychain.

### 2. Export it as a .p12

In Keychain Access → **login** → **My Certificates**, select **Developer ID
Application: <your name> (<team ID>)**. Its private key must show under it: a
certificate exported without its key can't sign. Choose **File → Export Items…**, save
it as `~/DeveloperID/developer-id.p12`, and set a strong password.

### 3. Check it

From the repository folder:

```sh
uv run python scripts/appstore_check.py --developer-id-p12 ~/DeveloperID/developer-id.p12
```

It asks for the password and doesn't show what you type. Every line should start with
`ok:`. Fix each `FAIL:` line first: it says what doesn't match. The `expires:` line
gives the date for renewing. With the App Store files at hand, add their options too
(step 7 of the App Store setup) to check everything in one run.

### 4. Add the GitHub secrets

Open the repository's [Actions secrets](https://github.com/smitht06/red-chattersyn/settings/secrets/actions)
and add both with **New repository secret**. The `pbcopy` command puts the value on the
clipboard, ready to paste.

| Secret | Value |
|---|---|
| `DEVELOPER_ID_CERT_P12` | `base64 -i ~/DeveloperID/developer-id.p12 \| pbcopy` |
| `DEVELOPER_ID_CERT_PASSWORD` | the password of `developer-id.p12` |

Clear the clipboard afterwards with `pbcopy < /dev/null`. Notarizing also needs
`APPSTORE_API_KEY_P8`, `APPSTORE_API_KEY_ID` and `APPSTORE_API_ISSUER_ID`: they exist
already once step 8 of the App Store setup is done.

### 5. Try it with a release candidate

Cut a release candidate (`/prerelease` in Claude Code). Its macOS build signs,
notarizes and checks the DMG. Apple's notary service can take a while, so the macOS
build may now run up to two hours. When the pre-release is out, download
`chattersyn-X.Y.ZrcN-macos-arm64.dmg` from it with a browser, open it, drag chattersyn
to Applications and start it: it should open without a warning. Then try what the
hardened runtime could break: Twitch and YouTube sign-in, sending a message, and
Ctrl+F search.

If something fails there that works in the Homebrew version of the last release, the
hardened runtime is blocking it: add the one entitlement that allows it. Write it in a
plist file in the repository (for example `com.apple.security.cs.allow-jit`, or
`com.apple.security.cs.allow-unsigned-executable-memory` for a crash in code that
calls C libraries), pass the file with `--entitlements` in the **Sign (Developer ID)**
step of `.github/workflows/build.yml`, and cut the next release candidate.

The site's **Download for Mac** button and the README's link point at
`releases/latest/download/ChatterSyn.dmg`, and GitHub's "latest" skips pre-releases.
They work only once a stable release carries ChatterSyn.dmg, so cut the stable release
soon after a good release candidate.

## If a release tag fails

The macOS build fails the whole release when a secret is missing, a password is wrong,
codesign or the notary service refuses, or Gatekeeper doesn't accept the result. Its
log says which; a notary rejection prints the notary service's reasons. Nothing is
published for the tag. The app-store job doesn't wait for this build: it still
uploads to TestFlight.

**Re-run failed jobs** runs the same commit again, so it fixes what lies outside the
code: a secret, the certificate, or an Apple service that didn't answer. Fix that
cause, for example replace a secret, then open the tag's run in the Actions tab and
choose **Re-run failed jobs**. GitHub runs the macOS build again, then the release,
APT and Homebrew jobs. The Linux and Windows builds of the first attempt stay as they
are.

A fix in the code or in `.github/workflows/build.yml` needs a new tag: commit it and
cut the next release candidate, then the stable release.

## Renewing the certificate

A Developer ID certificate lasts five years; the checker's `expires:` line shows the
date. Before it expires, replace it the same way:

1. Create a new certificate as in step 1 and export it as in step 2.
2. Check the new `.p12` as in step 3.
3. Replace the secrets `DEVELOPER_ID_CERT_P12` and `DEVELOPER_ID_CERT_PASSWORD`.

Downloads signed with the old certificate keep opening after it expires: each
signature carries a secure timestamp from the day it was made.
