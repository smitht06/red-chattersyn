"""Headless smoke run: boots ChatterSyn offscreen with the demo feed,
renders the window to a PNG after a few seconds, then quits.

Usage: uv run python scripts/screenshot.py [output.png] [seconds] [--size WxH] [--scene NAME]
       [--app-store]
(default 4 s; give emote images longer to load for store screenshots)

--size resizes the window before the grab; the PNG gets the window's size in
device pixels, so QT_SCALE_FACTOR=2 with --size 1440x900 gives 2880×1800.
--scene picks what the window shows:
  chat       the Stream tab's merged Twitch + YouTube demo chat (default);
  tabs       several channel tabs, the current one with Twitch and YouTube
             side by side;
  dashboard  the Dashboard beside the chat, with sample stream facts and
             activity.
--app-store shows the App Store edition, as App Store customers see it: it reads
YouTube with a stand-in built-in key (so no YouTube sign-in prompt shows), and the
window has no File/View/Help bar inside it (on a Mac that bar is the system's).
Demo mode has no account, so this script paints a live stream's facts on the
current tab's header (and the Dashboard) through the widgets' own setters, and
it clears the status bar's demo-mode line before the grab.

The Mac App Store screenshots (packaging/appstore/screenshots/, numbered in
upload order):

    for shot in 1-chat 2-dashboard 3-tabs; do
      QT_QPA_PLATFORM=offscreen QT_SCALE_FACTOR=2 uv run python scripts/screenshot.py \\
        "packaging/appstore/screenshots/$shot.png" 10 --size 1440x900 --scene "${shot#*-}" \\
        --app-store
    done
"""

import argparse
import asyncio
import datetime as dt
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _venv_fix import unhide_venv_files  # noqa: E402

unhide_venv_files()

import qasync
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from chattersyn import edition
from chattersyn.config.settings import Settings
from chattersyn.models.message import Platform
from chattersyn.services.twitch.dashboard import Access, Control, FeedEntry
from chattersyn.ui import theme
from chattersyn.ui.main_window import MainWindow

SCENES = ("chat", "tabs", "dashboard")
CHANNEL = "redcyberdragon29"  # the demo feed's channel
STREAM_TITLE = "Building a castle out of cheese, day 3"
DOCK_WIDTH = 520
# Made-up channel names for the tabs scene, so no real streamer appears.
EXTRA_TABS = ("cozy_corner_tv", "speedrun_sam", "pixel_painter")


def parse_size(text: str) -> tuple[int, int]:
    match = re.fullmatch(r"(\d+)x(\d+)", text)
    if not match:
        raise argparse.ArgumentTypeError(f"{text!r} is not WIDTHxHEIGHT, such as 1440x900")
    return int(match[1]), int(match[2])


def prepare_app_store() -> None:
    """The App Store edition, with a stand-in built-in key: never a real key, and the
    demo feed never calls YouTube. Before the window is made."""
    edition.APP_STORE = True
    edition.APP_STORE_YOUTUBE_KEY = "screenshot-stand-in-key"


def setup_scene(window: MainWindow, scene: str, *, app_store: bool) -> None:
    """What every scene shows before the wait: its tabs, the window shown (offscreen),
    the live headers, and for the App Store no in-window menu bar."""
    if scene == "tabs":
        open_tabs(window)
    # grab() renders the widget without needing it shown, so no window flashes.
    # Rows only re-lay-out for images that arrive while the view is visible,
    # though, so on the offscreen platform (nothing to flash) show it.
    if QGuiApplication.platformName() == "offscreen":
        window.show()
    if app_store:
        window.menuBar().hide()  # on a Mac the menu bar is the system's, not the window's
    if scene == "tabs":
        live_header(window._tabs[-1], EXTRA_TABS[-1], "Painting a pixel-art dragon", (342, 96))
    else:
        live_header(window._tabs[0], CHANNEL, STREAM_TITLE, (128, 57))


def open_tabs(window: MainWindow) -> None:
    """The tabs scene: a few more channel tabs; the last one, side by side, is current."""
    for name in EXTRA_TABS[:-1]:
        window.add_tab(name, None)
    window.add_tab(EXTRA_TABS[-1], None, side_by_side=True)


def live_header(tab, channel: str, title: str, viewers: tuple[int, int]) -> None:
    """The tab's header for a stream live on both platforms."""
    tab.header.set_twitch(channel, live=True)
    tab.header.set_youtube(title, live=True)
    tab.set_youtube_status("")
    tab.header.show_viewer_counts(True)
    tab.header.set_viewer_count(Platform.TWITCH, viewers[0])
    tab.header.set_viewer_count(Platform.YOUTUBE, viewers[1])


def fill_dashboard(window: MainWindow) -> None:
    """The dashboard scene: the docked panel with sample facts, as a broadcaster
    signed in to both platforms sees it. Quick actions is folded, so the panel
    fits a 900-point window."""
    host = window._dashboard_host
    window.resizeDocks([host.dock], [DOCK_WIDTH], Qt.Orientation.Horizontal)
    panel = host.panel
    now = dt.datetime.now(dt.UTC)
    panel.set_title(CHANNEL)
    panel.set_layout(twitch=True, youtube=True, twitch_connect=False)
    panel.set_folded(["Quick actions"])

    info = panel.stream_info
    info.set_channel_values(STREAM_TITLE, "Minecraft")
    info.set_live((now - dt.timedelta(hours=1, minutes=42)).isoformat(), 128)
    info.set_followers(2_431)
    info.set_access(Access(True), Access(True))
    panel.quick_actions.set_access({control: Access(True) for control in Control})

    youtube = panel.youtube
    youtube.set_channel("RedCyberDragon")
    youtube.set_live(True, now - dt.timedelta(hours=1, minutes=40), 57, 214)
    youtube.set_subscribers("1,250 subscribers")
    youtube.set_categories([("20", "Gaming"), ("24", "Entertainment")])
    youtube.set_values(STREAM_TITLE, "20")
    youtube.set_editable(True)

    def ago(minutes: int) -> dt.datetime:
        return (now - dt.timedelta(minutes=minutes)).astimezone()

    panel.feed.set_entries([
        FeedEntry(ago(1), "gwen7", "gwen7", "followed"),
        FeedEntry(ago(3), "", "Maya Lopez", "sent a Super Chat: $5.00", Platform.YOUTUBE),
        FeedEntry(ago(6), "katePlays", "katePlays", "raided with 42 viewers"),
        FeedEntry(ago(9), "james_pog", "james_pog", "gifted 5 subs"),
        FeedEntry(ago(12), "", "Leo Park", "became a member", Platform.YOUTUBE),
        FeedEntry(ago(15), "iris_uwu", "iris_uwu", "cheered 100 bits"),
        FeedEntry(ago(21), "hank_watchin", "hank_watchin", "resubscribed, 14 months"),
        FeedEntry(ago(26), "dana_kappa", "dana_kappa", "subscribed (Tier 1)"),
    ], "HH:mm")


async def main(out_path: Path, wait: float, size: tuple[int, int] | None, scene: str,
               app_store: bool = False) -> None:
    # A throwaway QSettings: closing the window saves its geometry, which must
    # not overwrite the size of the user's real ChatterSyn window.
    scratch = QSettings(str(Path(tempfile.mkdtemp()) / "screenshot.ini"), QSettings.Format.IniFormat)
    window = MainWindow(Settings(), demo=True, qsettings=scratch)
    if size is not None:
        window.resize(*size)
    setup_scene(window, scene, app_store=app_store)
    if scene == "dashboard":
        window._dashboard_host.show_panel()
        await asyncio.sleep(0.5)  # let the controller paint its demo state first
        fill_dashboard(window)
    await asyncio.sleep(wait)  # let the demo feed accumulate
    if size is not None and (window.width(), window.height()) != size:
        raise SystemExit(f"the window is {window.width()}x{window.height()}, not "
                         f"{size[0]}x{size[1]}: what it shows needs more room")
    window.statusBar().clearMessage()
    pixmap = window.grab()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    assert pixmap.save(str(out_path)), f"failed to save {out_path}"
    print(f"saved {out_path} ({pixmap.width()}×{pixmap.height()} device pixels)")
    # Stop feeds while the loop is still running so their cancellation settles
    # cleanly instead of surfacing "no running event loop" at Runner teardown.
    for feed in window._feeds:
        feed.stop()
    await asyncio.sleep(0)
    window.close()
    await asyncio.sleep(0)
    QApplication.instance().quit()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Render the --demo window to a PNG.")
    parser.add_argument("out", nargs="?", type=Path, default=Path("/tmp/chattersyn_m1.png"))
    parser.add_argument("seconds", nargs="?", type=float, default=4.0)
    parser.add_argument("--size", type=parse_size, help="window size in points, WIDTHxHEIGHT")
    parser.add_argument("--scene", choices=SCENES, default="chat")
    parser.add_argument("--app-store", action="store_true", help="the App Store edition, no in-window menu bar")
    args = parser.parse_args()
    if args.app_store:
        prepare_app_store()
    app = QApplication(sys.argv)
    theme.apply(app, "dark", 1.0)
    asyncio.run(main(args.out, args.seconds, args.size, args.scene, args.app_store),
                loop_factory=qasync.QEventLoop)
