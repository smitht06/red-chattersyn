ChatterSyn is a chat client for streamers and moderators who use Twitch and YouTube at the same time: both live chats in one feed, and one input box that sends to both.

READING TWITCH CHAT WITHOUT SIGNING IN
Twitch chats can be read without signing in:
1. Choose File > New Twitch Tab (or click "Open a channel…" in the welcome panel).
2. Type the name of any live Twitch channel (see https://www.twitch.tv/directory) and click OK.
Messages appear within a few seconds.

SIGNING IN TO TWITCH AND SENDING A MESSAGE
The Twitch demo account's user name and password are in App Review Information (Sign-In Information).
1. Open Settings (Command-comma) and choose Accounts.
2. Under Twitch, click Connect Account…, keep the preselected choice, click Continue, and sign in with the demo account in the browser window that opens.
3. Back in ChatterSyn, type a message in the box at the bottom of a Twitch tab and press Return.
If Twitch asks the demo account for an email code, the screen recording below shows the whole flow.

YOUTUBE
No account is needed: ChatterSyn reads public YouTube chats with its own API key.
1. Choose File > New YouTube Tab and enter @LofiGirl (Lofi Girl's channel, live around the clock).
2. The stream's live chat appears in the tab within a few seconds.
Sending, moderating and editing a stream on YouTube need the user's own Google Cloud client (Settings > Accounts > Use Own Google Client…), which review doesn't need.

CHAT SAFETY
• The agreement to the Twitch and YouTube community guidelines opens at first launch, before any chat.
• Click a name in chat to open the user card: Ignore hides that person's messages (it also blocks them on Twitch when signed in), and Report… opens their channel page on Twitch or YouTube, where the platform's own Report is.
• Settings > Safety lists the ignored people and has Hidden words, which hide every message that contains them.
• Settings > About gives the support contact.
• Twitch's AutoMod and YouTube's own chat filters also apply to every chat ChatterSyn shows.

WHY CHATTERSYN ASKS FOR READ-WRITE ACCESS TO PICKED FILES
Qt, which ChatterSyn is built with, opens every file the user picks read-write, so the app has the read-write entitlement for user-selected files. ChatterSyn only reads them (a sound file, a client_secrets.json file).

WHY CHATTERSYN LISTENS ON LOCALHOST
ChatterSyn listens on localhost (127.0.0.1) only, never on other network interfaces:
• during a sign-in, to receive the browser's redirect back to the app (Twitch or an own Google client);
• when the user turns on Settings > Browser Sources, to serve the chat to OBS Studio as a browser source at http://localhost:17830/chat. It is off by default.

THE KO-FI LINK
Settings > About has a link to the developer's Ko-fi page, where people can leave a tip. ChatterSyn reads the App Store storefront and shows the link only on the United States storefront, as guideline 3.1.1(a) allows there; on every other storefront it is hidden. A tip unlocks nothing in the app.

SCREEN RECORDING
<screen recording link>
It shows the terms agreement, the Twitch sign-in, a message sent to Twitch, a public YouTube chat read without signing in, and the user card's Ignore and Report.
