"""Activity feed texts of YouTube chat items (youtube-dashboard capability).
Its own module, importing only the models, so the Twitch dashboard rules can
use it without pulling in the YouTube service."""

from __future__ import annotations

from chattersyn.models.message import Message


def count_text(n: int, word: str) -> str:
    """`n` and `word`, plural unless `n` is 1 ("1 like", "1,200 likes")."""
    return f"{n:,} {word}" if n == 1 else f"{n:,} {word}s"


def _int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def feed_text(msg: Message) -> str | None:
    """The Activity feed text of a YouTube chat item; None for items that get
    no entry (chat, received gifted memberships, anything else)."""
    extra = msg.extra
    kind = extra.get("youtube_type", "")
    if kind in ("superChatEvent", "superStickerEvent"):
        amount = (extra.get("superchat") or {}).get("amountDisplayString", "")
        what = "Super Chat" if kind == "superChatEvent" else "Super Sticker"
        return f"sent a {what}: {amount}"
    details = extra.get("membership") or {}
    if kind == "newSponsorEvent":
        if details.get("isUpgrade"):
            level = details.get("memberLevelName") or ""
            return f"upgraded membership to {level}" if level else "upgraded membership"
        return "became a member"
    if kind == "memberMilestoneChatEvent":
        return f"member for {count_text(_int(details.get('memberMonth')), 'month')}"
    if kind == "membershipGiftingEvent":
        return f"gifted {count_text(_int(details.get('giftMembershipsCount')), 'membership')}"
    return None
