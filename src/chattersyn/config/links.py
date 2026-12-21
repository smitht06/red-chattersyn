"""Public URLs the app links to (About pages, Settings → Accounts).

The site (homepage, privacy policy, terms) is site/ in this repo, deployed to
Cloudflare Pages by the `site` CI job. Google's OAuth verification requires
the privacy policy on the verified domain redcyberdragon.net.
"""

SITE = "https://chattersyn.redcyberdragon.net"
PRIVACY_POLICY = f"{SITE}/privacy"
TERMS = f"{SITE}/terms"
SOURCE = "https://github.com/smitht06/red-chattersyn"

# YouTube API Services require these in apps that use them.
YOUTUBE_TERMS = "https://www.youtube.com/t/terms"
GOOGLE_PRIVACY = "https://policies.google.com/privacy"

# Where users revoke ChatterSyn's access.
GOOGLE_CONNECTIONS = "https://myaccount.google.com/connections"
TWITCH_CONNECTIONS = "https://www.twitch.tv/settings/connections"

# Support ChatterSyn (Settings → About, README, site, GitHub's Sponsor button). The
# App Store build shows it only on the US storefront (App Review guideline 3.1.1(a)).
KOFI = "https://ko-fi.com/redcyberdragon"

# Contact (Settings → About, every build; App Review guideline 1.2 asks for it).
SUPPORT_EMAIL = "support@redcyberdragon.net"
ISSUES = f"{SOURCE}/issues"


# The terms agreement window in the App Store build (App Review guideline 1.2).
TWITCH_COMMUNITY_GUIDELINES = "https://safety.twitch.tv/s/article/Community-Guidelines"
YOUTUBE_COMMUNITY_GUIDELINES = "https://www.youtube.com/howyoutubeworks/policies/community-guidelines/"
