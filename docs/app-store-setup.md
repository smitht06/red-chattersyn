# Mac App Store setup

How ChatterSyn gets from this repository to the Mac App Store. Every `v*` tag builds
the sandboxed App Store version (ChatterSyn.app, bundle ID
`net.redcyberdragon.ChatterSyn`). The `app-store` job in
`.github/workflows/build.yml` then uploads it to App Store Connect, where it appears in
TestFlight. On stable tags, the job also prepares the App Store version, up to the
**Submit for Review** button. It never presses that button.

Work through the four parts in order. Part 1 happens once at Apple. Part 2 connects
GitHub and gets the first TestFlight build. Part 3 prepares App Review. Part 4 covers
the first approval and the yearly upkeep.

Never commit a certificate, a password, the API key, the review account or the review
YouTube key. They belong in GitHub secrets or App Store Connect.

## At Apple

You need the Apple Developer Program membership and the **Account Holder** or **Admin**
role.

### 1. Register the App ID

1. Open [Certificates, Identifiers & Profiles → Identifiers](https://developer.apple.com/account/resources/identifiers/list)
   and click **+**.
2. Choose **App IDs**, then **Continue**, then the type **App**, then **Continue**.
3. Enter the description `ChatterSyn`. Choose **Explicit**, enter the Bundle ID
   `net.redcyberdragon.ChatterSyn`, and turn on no capabilities.
4. Click **Continue**, then **Register**.

### 2. Create the Apple Distribution certificate

This certificate signs the app.

1. Make a certificate signing request (CSR) on this Mac. Open **Keychain Access** and
   choose **Keychain Access → Certificate Assistant → Request a Certificate From a
   Certificate Authority…**. Enter your email and the common name `ChatterSyn`, choose
   **Saved to disk**, and save `ChatterSyn.certSigningRequest`. Steps 2 and 3 can both
   use this request.
2. Open [Certificates](https://developer.apple.com/account/resources/certificates/list),
   click **+**, choose **Apple Distribution**, click **Continue**, upload the request,
   and click **Continue**. Download the certificate and double-click it, which adds it
   to your login keychain.
3. In Keychain Access → **login** → **My Certificates**, select
   **Apple Distribution: <your name> (<team ID>)**. Choose **File → Export Items…**,
   save it as `dist.p12`, and set a strong password.

### 3. Create the Mac Installer Distribution certificate

This certificate signs the `.pkg` that is uploaded.

1. In [Certificates](https://developer.apple.com/account/resources/certificates/list),
   click **+**, choose **Mac Installer Distribution**, and upload the same request.
   Download the certificate and double-click it.
2. In **My Certificates**, select **3rd Party Mac Developer Installer: <your name>
   (<team ID>)** (Apple may name it **Mac Installer Distribution: …**). Export it as
   `installer.p12` with its own strong password.

### 4. Create the Mac App Store provisioning profile

1. Open [Profiles](https://developer.apple.com/account/resources/profiles/list) and
   click **+**.
2. Under **Distribution**, choose **Mac App Store Connect** and click **Continue**.
3. Choose the App ID `net.redcyberdragon.ChatterSyn` and click **Continue**.
4. Choose the Apple Distribution certificate from step 2 and click **Continue**.
5. Name the profile `ChatterSyn Mac App Store`, click **Generate**, then **Download**.
   You get `ChatterSyn_Mac_App_Store.provisionprofile`.

### 5. Create the app record

1. Open [App Store Connect → Apps](https://appstoreconnect.apple.com/apps), click **+**,
   and choose **New App**.
2. Enter the following, then click **Create**:
   - **Platforms:** macOS
   - **Name:** `ChatterSyn`
   - **Primary Language:** English (U.S.)
   - **Bundle ID:** `net.redcyberdragon.ChatterSyn`
   - **SKU:** `chattersyn-mac` (any text you won't reuse; customers never see it)
   - **User Access:** Full Access

The new app starts with an open version 1.0. CI renames it to the first stable release.

### 6. Create the App Store Connect API key

1. Open [Users and Access → Integrations → App Store Connect API](https://appstoreconnect.apple.com/access/integrations/api).
   If it shows **Request Access**, the Account Holder requests it first.
2. Under **Team Keys**, click **+**. Enter the name `ChatterSyn CI`, choose the access
   **App Manager**, and click **Generate**.
3. Click **Download** next to the key. Apple lets you download it only once:
   `AuthKey_<key ID>.p8`. Note the **Key ID** in the key's row and the **Issuer ID**
   above the list.

You now have every file and value the setup checker asks for:

| Checker option | What it is |
|---|---|
| `--dist-p12` | `dist.p12` (step 2) and its password |
| `--installer-p12` | `installer.p12` (step 3) and its password |
| `--profile` | `ChatterSyn_Mac_App_Store.provisionprofile` (step 4) |
| `--api-key-p8` | `AuthKey_<key ID>.p8` (step 6) |
| `--key-id` | the Key ID (step 6) |
| `--issuer-id` | the Issuer ID (step 6) |

Keep these files in your password manager. Don't keep them in the repository folder.

## From GitHub to TestFlight

### 7. Check the files

On this Mac, from the repository folder:

```sh
uv run python scripts/appstore_check.py \
  --dist-p12 ~/AppStore/dist.p12 --installer-p12 ~/AppStore/installer.p12 \
  --profile ~/AppStore/ChatterSyn_Mac_App_Store.provisionprofile \
  --api-key-p8 ~/AppStore/AuthKey_ABC123DEF4.p8 --key-id ABC123DEF4 --issuer-id <Issuer ID>
```

It asks for both certificate passwords and doesn't show what you type. Every line
should start with `ok:`. Fix each `FAIL:` line first: it says what doesn't match. The
`expires:` lines give the dates for part 4's renewal.

### 8. Add the GitHub secrets

Open the repository's [Actions secrets](https://github.com/smitht06/red-chattersyn/settings/secrets/actions)
and add each of these with **New repository secret**. A `pbcopy` command puts the value
on the clipboard, ready to paste.

| Secret | Value |
|---|---|
| `APPSTORE_DIST_CERT_P12` | `base64 -i dist.p12 \| pbcopy` |
| `APPSTORE_DIST_CERT_PASSWORD` | the password of `dist.p12` |
| `APPSTORE_INSTALLER_CERT_P12` | `base64 -i installer.p12 \| pbcopy` |
| `APPSTORE_INSTALLER_CERT_PASSWORD` | the password of `installer.p12` |
| `APPSTORE_PROFILE` | `base64 -i ChatterSyn_Mac_App_Store.provisionprofile \| pbcopy` |
| `APPSTORE_API_KEY_P8` | `pbcopy < AuthKey_ABC123DEF4.p8` (the file's text) |
| `APPSTORE_API_KEY_ID` | the Key ID |
| `APPSTORE_API_ISSUER_ID` | the Issuer ID |

Clear the clipboard afterwards with `pbcopy < /dev/null`. Until all eight secrets
exist, the `app-store` job still builds and tests the app on every tag. It uploads
nothing and leaves the notice **App Store skipped: Missing Apple secrets: …**.

### 9. Enter the listing

Enter the listing from `packaging/appstore/` in App Store Connect. Its README says
which file holds which field, and where each field is in App Store Connect:
- the name, subtitle, categories, content rights and age rating;
- the price and availability;
- the App Privacy answers and the privacy policy link;
- the description, keywords, URLs, copyright and screenshots.

### 10. Set up internal TestFlight testing

1. In App Store Connect → **ChatterSyn** → **TestFlight**, click **+** next to
   **Internal Testing**. Create the group `Internal` and turn on **Enable automatic
   distribution**.
2. Add yourself, and anyone else in your App Store Connect team who tests.
3. Push the next tag. A release candidate from `/prerelease` is enough. The
   `app-store` job leaves the notice **App Store upload: Uploaded X.Y.Z build N
   (TestFlight)**. Apple processes the build for 15 to 60 minutes. Then it appears in
   the **TestFlight** app on your Mac, ready to install. Nothing is submitted for
   review.

`scripts/release_tools.py watch` and `verify` report the App Store job's notices for
every release.

## App Review

### 11. Create a Twitch account for App Review

App Review signs in with its own account, not yours. At
[twitch.tv/signup](https://www.twitch.tv/signup), create an account such as
`chattersyn_review` and verify its email. Its user name and password go only in App
Review Information (step 14).

### 12. Create a YouTube API key for App Review

App Review reads YouTube chat with an API key, because the App Store version has no
built-in YouTube sign-in yet. Give the key its own Google Cloud project, so its quota
is separate from ChatterSyn's and you can delete it later:
1. In the [Google Cloud console](https://console.cloud.google.com/projectcreate),
   create the project `ChatterSyn App Review`.
2. Open **APIs & Services → Library**, find **YouTube Data API v3**, and click
   **Enable**.
3. Open **APIs & Services → Credentials** and choose **Create credentials → API key**.
4. Edit the key. Under **API restrictions**, choose **Restrict key**, select only
   **YouTube Data API v3**, and click **Save**.

### 13. Make the screen recording

The review notes link to a short screen recording of the TestFlight build. Record it
with ⌘⇧5. Show:
- connecting the review Twitch account in Settings → Accounts;
- reading and sending Twitch chat;
- adding the YouTube API key and opening a live YouTube chat;
- turning on the OBS browser source.

Upload the recording somewhere a link can open it without signing in, such as an
unlisted YouTube video, and copy the link.

### 14. Fill in App Review Information

In App Store Connect → **ChatterSyn** → the version being prepared → **App Review
Information**:
- turn on **Sign-in required**, and enter the Twitch account's user name and password;
- fill in your contact details;
- paste `packaging/appstore/review-notes.md` into **Notes**, then add the YouTube API
  key and the recording's link where the notes say.

The account, its password and the key go only in App Review Information. Never put
them in the repository, an issue or a chat.

### 15. Submit for Review, only after chat-safety

Don't press **Submit for Review** the first time until the **chat-safety** change has
been released. That change adds reporting and blocking in chat, which App Review asks
of apps that show what other people write (guideline 1.2). Until then, use TestFlight.
CI prepares each stable version up to this button. You press it yourself.

## After approval, and upkeep

### 16. Add the App Store to the README and the site

After the first version is approved and released, replace the **macOS** part of the
README's Install section with the first block below, and the macOS lines of the site's
install card (`site/index.html`) with the second. Take the app's number from App Store
Connect → **App Information** → **Apple ID**.

```markdown
**macOS** (Apple silicon, macOS 14.4 or later): install either the Mac App Store
version or the Homebrew version, not both.

- **Mac App Store:** [ChatterSyn on the Mac App Store](https://apps.apple.com/app/id<Apple ID>).
  It updates through the App Store. For YouTube, add your own YouTube API key or
  Google app in Settings → Accounts; the built-in YouTube sign-in comes in an update.
- **Homebrew:**

      brew tap smitht06/chattersyn
      brew trust smitht06/chattersyn
      brew install --cask chattersyn

To switch from Homebrew to the Mac App Store, run `brew uninstall --cask chattersyn`,
install ChatterSyn from the Mac App Store, and sign in again in the App Store version.
It keeps its own settings and sign-ins.
```

```html
<p><strong>macOS</strong> (Apple silicon, macOS 14.4 or later): install either the Mac App Store version or the Homebrew version, not both.</p>
<p><strong>Mac App Store:</strong> <a href="https://apps.apple.com/app/id<Apple ID>">ChatterSyn on the Mac App Store</a>. It updates through the App Store. For YouTube, add your own YouTube API key or Google app in Settings → Accounts; the built-in YouTube sign-in comes in an update.</p>
<p><strong>Homebrew:</strong></p>
<pre>brew tap smitht06/chattersyn
brew trust smitht06/chattersyn
brew install --cask chattersyn</pre>
<p>To switch from Homebrew to the Mac App Store, run <code>brew uninstall --cask chattersyn</code>, install ChatterSyn from the Mac App Store, and sign in again in the App Store version. It keeps its own settings and sign-ins.</p>
```

### 17. Keep the review key until the YouTube sign-in ships

Keep the review YouTube key and its Google Cloud project until the built-in YouTube
sign-in ships in an App Store update. App Review uses the key for every update until
then. Afterwards, delete the key from App Review Information and shut down the
`ChatterSyn App Review` project (Google Cloud console → **IAM & Admin → Settings → Shut
down**).

### 18. Renew the certificates and the profile

Both certificates and the profile last about a year. The checker's `expires:` lines
show the dates. An expired file only stops CI from uploading new builds; the app stays
on the App Store. About a month before the first date:
1. Create new certificates, as in steps 2 and 3, and export them to new `.p12` files.
2. Open the profile in [Profiles](https://developer.apple.com/account/resources/profiles/list),
   click **Edit**, choose the new Apple Distribution certificate, click **Save**, and
   download it again.
3. Run `scripts/appstore_check.py` on the new files.
4. Replace these GitHub secrets: `APPSTORE_DIST_CERT_P12`,
   `APPSTORE_DIST_CERT_PASSWORD`, `APPSTORE_INSTALLER_CERT_P12`,
   `APPSTORE_INSTALLER_CERT_PASSWORD` and `APPSTORE_PROFILE`.

The API key doesn't expire. Replace `APPSTORE_API_KEY_P8` and `APPSTORE_API_KEY_ID`
only after revoking the key.

### Export compliance

The App Store build's Info.plist sets `ITSAppUsesNonExemptEncryption` to `NO`. That's
why App Store Connect doesn't ask the export compliance questions for each build. It is
your own claim as the developer: ChatterSyn uses standard encryption only, for HTTPS
and TLS. The US rules on encryption exports include a yearly self-classification
report for some apps that use standard encryption. Read them and decide whether they
apply to you:
- [License Exception ENC, 740.17(b)(1), and the annual self-classification report](https://www.bis.gov/learn-support/encryption-controls/license-exception-enc-740.17-b-1)
  (Bureau of Industry and Security)
- [15 CFR 740.17(e)(3): when and how to send the report](https://www.ecfr.gov/current/title-15/subtitle-B/chapter-VII/subchapter-C/part-740/section-740.17#p-740.17(e)(3))
