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
The Google demo account's email and password are on the last lines of these notes.
1. Choose File > Connect YouTube Account… and sign in with the Google demo account in the browser window that opens.
2. Choose File > New YouTube Tab and enter the URL of any live YouTube stream.
3. Type a message in the box at the bottom of the tab and press Return.
If Google asks the demo account for a verification code, or ChatterSyn says the shared YouTube quota is used up, read public chats with the YouTube Data API key on the last line of these notes instead: open Settings > Accounts, paste it into "Data API key" under "YouTube: advanced", click OK, and do step 2.

WHY CHATTERSYN LISTENS ON LOCALHOST
ChatterSyn listens on localhost (127.0.0.1) only, never on other network interfaces:
• during a sign-in, to receive the browser's redirect back to the app (Twitch or Google);
• when the user turns on Settings > Browser Sources, to serve the chat to OBS Studio as a browser source at http://localhost:17830/chat. It is off by default.

THE KO-FI LINK
Settings > About has a link to the developer's Ko-fi page, where people can leave a tip. ChatterSyn reads the App Store storefront and shows the link only on the United States storefront, as guideline 3.1.1(a) allows there; on every other storefront it is hidden. A tip unlocks nothing in the app.

SCREEN RECORDING
<screen recording link>
It shows the Twitch sign-in, a message sent to Twitch, the YouTube sign-in and a YouTube chat read with the API key.

GOOGLE DEMO ACCOUNT FOR REVIEW
Email address on the first line, password on the second:
<Google account email>
<Google account password>

YOUTUBE DATA API KEY FOR REVIEW
<YouTube API key>
