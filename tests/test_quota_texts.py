"""GSI-10, GSI-11, GSI-16: the YouTube quota texts and chat rows."""

from chattersyn.models.message import Platform, TextRun
from chattersyn.ui.quota_texts import (
    SETTINGS_ACCOUNTS_LINK,
    block_reason,
    quota_row,
    status_text,
)

SHARED_ROW_TEXT = (
    "ChatterSyn's daily YouTube quota, shared by everyone who uses its built-in Google "
    "sign-in, is used up until 09:05. Your own YouTube API key (for public chats) or "
    "your own Google client (for everything) avoids it: ")


def test_texts():
    """GSI-11, GSI-10, GSI-16: the tab status, the send toggle's tooltip and refusal,
    and both quota rows, word for word."""
    assert SETTINGS_ACCOUNTS_LINK == "chattersyn:settings-accounts"
    assert status_text("09:05", shared=True) == \
        "Shared YouTube quota used up · resumes at 09:05"
    assert status_text("09:05", shared=False) == "YouTube quota used up · resumes at 09:05"
    assert block_reason("09:05", shared=True) == \
        "Shared YouTube quota used up — resumes at 09:05"
    assert block_reason("09:05", shared=False) == "YouTube quota used up — resumes at 09:05"

    row = quota_row("lc1", "09:05", shared_limit=True, watch_key="k1")
    assert row.is_system
    assert row.platform is Platform.YOUTUBE
    assert row.channel_id == "lc1"
    assert row.extra == {"watch_key": "k1"}
    assert row.plain == SHARED_ROW_TEXT + "Settings → Accounts"
    assert row.runs == [
        TextRun(SHARED_ROW_TEXT),
        TextRun("Settings → Accounts", link="chattersyn:settings-accounts"),
    ]

    plain = quota_row("lc1", "09:05", shared_limit=False, watch_key="k1")
    assert plain.is_system
    assert plain.platform is Platform.YOUTUBE
    assert plain.extra == {"watch_key": "k1"}
    assert plain.plain == "YouTube quota used up · resumes at 09:05"
    assert plain.runs == [TextRun("YouTube quota used up · resumes at 09:05")]


APP_STORE_ROW_TEXT = (
    "The App Store version's daily YouTube quota, shared by everyone who uses it, is "
    "used up until 09:05. Your own YouTube API key avoids it: ")


def test_app_store_pool_row_text_AVF_59():
    """AVF-59: the App Store pool's row, word for word, with its Settings link."""
    from chattersyn.ui.quota_texts import app_store_row

    row = quota_row("lc1", "09:05", shared_limit=True, watch_key="k1", app_store=True)
    assert row.plain == APP_STORE_ROW_TEXT + "Settings → Accounts"
    assert row.runs == [
        TextRun(APP_STORE_ROW_TEXT),
        TextRun("Settings → Accounts", link="chattersyn:settings-accounts"),
    ]
    assert row.extra == {"watch_key": "k1"}
    import datetime as dt
    local = dt.datetime(2026, 11, 10, 9, 5).astimezone()
    assert app_store_row(local) == APP_STORE_ROW_TEXT + "Settings → Accounts"
