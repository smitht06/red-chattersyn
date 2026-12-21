# Getting ChatterSyn's Google sign-in verified

ChatterSyn's built-in Google sign-in (Connect YouTube in every build, the Mac App Store
one included) uses ChatterSyn's own Google Cloud project: the project of the built-in
Google client `449926753228-i28f73kahf4hv37vg3th7oep7fsn7l02.apps.googleusercontent.com`.
Its one scope, `youtube.force-ssl`, is a sensitive scope. Until Google verifies the app,
people who sign in see a warning, and only 100 people can ever sign in. This checklist
gets the app verified and its YouTube quota raised.

Work through it in order, signed in with the Google account that owns the project. Most
steps happen in [Google Cloud console](https://console.cloud.google.com) → **Google Auth
Platform**, with the ChatterSyn project chosen at the top of the page. Google renames
console pages from time to time; if one has moved, the
[Google Auth Platform help](https://support.google.com/cloud/answer/15544987) names its
new place.

Nothing here is secret, and nothing secret goes in this file. The client secret lives
only in Cloudflare, where the sign-in relay adds it.

## Checklist

### 1. Check the publishing status

Open **Google Auth Platform → Audience** and look at **Publishing status**:

- **Testing**: only the test users listed on that page can sign in, and their sign-ins
  end after 7 days, so they have to connect YouTube again. Google's
  verification needs In production: click **Publish app** and confirm. The test users
  can stay on the list.
- **In production**: anyone with a Google account can sign in. Until Google verifies
  the app, they see "Google hasn't verified this app" and must click **Advanced** to go
  on, and at most 100 users can sign in over the project's life. Nothing to change here:
  go on with step 2.

### 2. Check the domain in Search Console

Google accepts the branding's links only on a domain you own. Open
[Search Console](https://search.google.com/search-console) with the same Google account
(it must be an Owner or Editor of the Cloud project) and look in the property list for
a Domain property named `redcyberdragon.net`. A Domain property covers every
subdomain, `chattersyn.redcyberdragon.net` included; a URL-prefix property doesn't.

- If it's listed and verified, go on with step 3.
- If it isn't, add it:
  1. Click **Add property**, choose **Domain**, enter `redcyberdragon.net`, and copy the
     TXT record Search Console shows (`google-site-verification=…`).
  2. Cloudflare runs the domain's DNS. In the
     [Cloudflare dashboard](https://dash.cloudflare.com), open `redcyberdragon.net` →
     **DNS** → **Records** → **Add record**. Choose type **TXT**, enter `@` as the name,
     paste the record as the content, and click **Save**.
  3. Back in Search Console, click **Verify**. A new DNS record can take a while to be
     seen; if verifying fails, try again later.

  Keep the TXT record: removing it takes the verification away.

### 3. Fill in the branding

Open **Google Auth Platform → Branding** and enter:

- **App name**: `ChatterSyn`.
- **User support email**: an address of your choosing that you read. Google shows it
  on the consent screen. It must be your Google account's address or a Google Group you
  manage.
- **App logo**: upload `packaging/google-consent-logo.png`, the 120×120 logo rendered
  from `packaging/icon.svg`. When the logo changes later, `/replace-logo` renders a new
  one and reminds you to upload it here; Google then checks the app again before the
  consent screen shows the new logo.
- **App domain**: the home page `https://chattersyn.redcyberdragon.net`, the privacy
  policy `https://chattersyn.redcyberdragon.net/privacy` and the terms of service
  `https://chattersyn.redcyberdragon.net/terms`.
- **Authorized domains**: `redcyberdragon.net` (step 2).
- **Developer contact information**: the developer contact email of your choosing.
  Google writes there about the verification, so use one you read.

Click **Save**, then **Verify Branding**: Google checks the branding automatically.
When the status reads **Ready to publish**, click **Publish branding** within 7 days;
after that the check has to run again. If it finds problems, **View issues** lists
them: fix them and verify again.

### 4. Add the scope and its justification

Open **Google Auth Platform → Data Access** and click **Add or remove scopes**. Find
`https://www.googleapis.com/auth/youtube.force-ssl` (filter for `youtube.force-ssl`),
tick it, click **Update**, then **Save**. It appears among the sensitive scopes. It's
ChatterSyn's only scope: don't add others, since Google asks for the narrowest scopes an
app needs.

Google asks how the app uses each sensitive scope. Paste this as the justification for
`youtube.force-ssl`:

```text
ChatterSyn is a desktop chat client for streamers and moderators who stream on YouTube
and Twitch at the same time. It uses youtube.force-ssl only for these features, each
started by the signed-in user:
1. Reading the YouTube live chats the user opens (liveChatMessages.list and its
   streamList connection).
2. Sending the messages the user types to a YouTube live chat (liveChatMessages.insert).
3. Moderating the live chat of the user's own stream, when the user chooses to:
   banning, timing out and unbanning a chatter (liveChatBans.insert and
   liveChatBans.delete).
4. Following the user's own stream: finding their live or scheduled broadcast so its
   chat opens as soon as they go live (liveBroadcasts.list and channels.list with
   mine=true).
5. Editing the title and category of the user's own stream from ChatterSyn's Dashboard
   (videos.list, videoCategories.list and videos.update).
A narrower YouTube scope isn't enough: youtube.readonly can read chats and the user's
broadcasts, but it can't send a chat message, ban or time out a chatter, or change a
video's title and category. Those calls need youtube or youtube.force-ssl, and ChatterSyn
asks for youtube.force-ssl.
```

### 5. Record the demo video

Google wants a video of the whole sign-in and of each feature the justification names.
Record the screen (⌘⇧5 on a Mac) with a Google account that has a YouTube channel and a
live stream to use, and a second account of yours as the chatter to moderate. Show, in
this order:

1. In ChatterSyn, choose File → **Connect YouTube Account…**. The browser opens
   Google's sign-in.
2. Hold on the browser's address bar until its `client_id=449926753228-…` part can be
   read: the address bar must show ChatterSyn's client ID. Zoom in if it's small.
3. Sign in. If the language at the bottom left of Google's pages isn't English, switch
   it to English: the consent screen must be in English.
4. If Google shows "Google hasn't verified this app", show it, click **Advanced** and
   follow the link on to ChatterSyn. Then show the consent screen with ChatterSyn's name
   and the YouTube permission it asks for.
5. Allow access. Show the browser's "ChatterSyn is connected to YouTube" page, then
   ChatterSyn's "YouTube account connected".
6. Reading live chats: choose File → New YouTube Tab, enter a live stream's URL, and
   show its live chat arriving in ChatterSyn next to the same chat on youtube.com.
7. Sending: type a message in the tab, press Return to send it, and show it in
   YouTube's chat.
8. Moderation: in your own stream's chat, click the second account's name and, in its
   user card, click **Ban**, then **Unban**, then **Timeout 5m**, in that order (Unban
   lifts a ban, not an earlier timeout). Show each one take effect, clicking the name
   again if the card has closed.
9. Your own stream: choose File → New Stream Tab and show it following your live
   stream, with its chat open.
10. Title and category: choose View → Dashboard, change the title and the category in
    its YouTube section, click **Save**, and show the new title and category on
    YouTube.

Keep it to a few minutes. In [YouTube Studio](https://studio.youtube.com), upload it as
an unlisted video (**Visibility: Unlisted**) and copy its link. Paste the link in
**Google Auth Platform → Data Access**, in the demo video's YouTube link field next to
the justification, and click **Save**.

### 6. Submit for verification and answer Google's emails

Open **Google Auth Platform → Verification Center**. Check that the branding status is
published, then follow its prompts to submit the app's data access for verification; it
lists anything still missing. Google's Trust & Safety team reviews it, which can take up to 10
days, longer when they ask for changes. They write to the support email and the developer contact email from
step 3, often asking for changes to the video or the justification. Answer each email
in its thread. The Verification Center shows when the review waits for you. While it
runs, keep the app In production and leave its branding and scope as they are.

### 7. Ask for more YouTube quota

Don't wait for the verification: send the quota-extension request now. YouTube's API
team reviews it separately, which can take weeks. Fill in the placeholders in
[docs/youtube-quota-extension.md](youtube-quota-extension.md), then enter its answers in
[Google's YouTube API quota extension form](https://support.google.com/youtube/contact/yt_api_form)
(choose the quota extension request in the form). Until Google grants more, everyone who
uses the built-in sign-in shares the project's 10,000 units a day.

### 8. After the verification

When Google writes that the app is verified, the Verification Center shows its data
access as verified, and the consent screen no longer warns. The Mac App Store version
doesn't wait for it: it reads YouTube with its own built-in key and has no built-in
sign-in, so its App Review steps in [docs/app-store-setup.md](app-store-setup.md)
(steps 12 to 15) go on without this verification.
