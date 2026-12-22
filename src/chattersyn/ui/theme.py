"""Theming: Fusion style with a hand-made dark or light QPalette, and the platform
logos (inline SVG, cached per size and pixel ratio) that mark each chat row. Widgets
that cache drawing (the message delegate) rebuild on `theme_notifier.changed`."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QObject, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

from ..models import Platform


class _ThemeNotifier(QObject):
    changed = Signal()


theme_notifier = _ThemeNotifier()

BASE_FONT_PT = 11

DARK = {
    QPalette.ColorRole.Window: "#1e1e1e",
    QPalette.ColorRole.WindowText: "#dedede",
    QPalette.ColorRole.Base: "#262626",
    QPalette.ColorRole.AlternateBase: "#2b2b2b",
    QPalette.ColorRole.Text: "#dedede",
    QPalette.ColorRole.Button: "#2f2f2f",
    QPalette.ColorRole.ButtonText: "#dedede",
    QPalette.ColorRole.BrightText: "#ff5555",
    QPalette.ColorRole.Highlight: "#7a5cff",
    QPalette.ColorRole.HighlightedText: "#ffffff",
    QPalette.ColorRole.Link: "#4f8cff",
    QPalette.ColorRole.ToolTipBase: "#2f2f2f",
    QPalette.ColorRole.ToolTipText: "#dedede",
    QPalette.ColorRole.PlaceholderText: "#7a7a7a",
}

LIGHT = {
    QPalette.ColorRole.Window: "#f2f2f2",
    QPalette.ColorRole.WindowText: "#1e1e1e",
    QPalette.ColorRole.Base: "#ffffff",
    QPalette.ColorRole.AlternateBase: "#f7f7f7",
    QPalette.ColorRole.Text: "#1e1e1e",
    QPalette.ColorRole.Button: "#e4e4e4",
    QPalette.ColorRole.ButtonText: "#1e1e1e",
    QPalette.ColorRole.BrightText: "#cc0000",
    QPalette.ColorRole.Highlight: "#7a5cff",
    QPalette.ColorRole.HighlightedText: "#ffffff",
    QPalette.ColorRole.Link: "#0057cc",
    QPalette.ColorRole.ToolTipBase: "#ffffff",
    QPalette.ColorRole.ToolTipText: "#1e1e1e",
    QPalette.ColorRole.PlaceholderText: "#8a8a8a",
}


def build_palette(theme: str) -> QPalette:
    """The dark or light QPalette."""
    colors = DARK if theme == "dark" else LIGHT
    palette = QPalette()
    for role, value in colors.items():
        palette.setColor(role, QColor(value))
    palette.setColor(QPalette.ColorRole.Mid, palette.color(QPalette.ColorRole.Base))
    palette.setColor(QPalette.ColorRole.Midlight, palette.color(QPalette.ColorRole.Button))
    palette.setColor(QPalette.ColorRole.Dark, QColor("#141414" if theme == "dark" else "#c8c8c8"))
    palette.setColor(QPalette.ColorRole.Light, QColor("#3c3c3c" if theme == "dark" else "#ffffff"))
    palette.setColor(QPalette.ColorRole.Shadow, QColor("#0f0f0f" if theme == "dark" else "#999999"))
    return palette


def apply(app: QApplication, theme: str, ui_scale: float = 1.0) -> None:
    """Set the Fusion style, the `theme` palette and the UI scale on `app`."""
    app.setStyle("Fusion")
    app.setPalette(build_palette(theme))
    font = app.font()
    font.setPointSizeF(BASE_FONT_PT * ui_scale)
    app.setFont(font)
    theme_notifier.changed.emit()


# 24x24 viewBox outlines (Simple Icons), in the brands' own colours: the
# Twitch glitch gets a white face behind the purple so the eyes read on dark
# rows; the YouTube button gets its white play triangle.
_SVG = {
    Platform.TWITCH: (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        '<path fill="#ffffff" d="M20.571 11.143l-3.428 3.428h-3.429l-3 3v-3H6.857V1.714'
        'h13.714Z"/>'
        '<path fill="#9146ff" d="M11.571 4.714h1.715v5.143H11.57zm4.715 0H18v5.143h-1.714z'
        'M6 0L1.714 4.286v15.428h5.143V24l4.286-4.286h3.428L22.286 12V0zm14.571 11.143'
        'l-3.428 3.428h-3.429l-3 3v-3H6.857V1.714h13.714Z"/></svg>'
    ),
    Platform.YOUTUBE: (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        '<path fill="#ff0000" d="M23.498 6.186a3.016 3.016 0 0 0-2.122-2.136C19.505 3.545'
        ' 12 3.545 12 3.545s-7.505 0-9.377.505A3.017 3.017 0 0 0 .502 6.186C0 8.07 0 12'
        ' 0 12s0 3.93.502 5.814a3.016 3.016 0 0 0 2.122 2.136c1.871.505 9.376.505 9.376'
        '.505s7.505 0 9.377-.505a3.015 3.015 0 0 0 2.122-2.136C24 15.93 24 12 24 12s0-3.93'
        '-.502-5.814z"/>'
        '<path fill="#ffffff" d="M9.545 15.568V8.432L15.818 12l-6.273 3.568z"/></svg>'
    ),
}

_cache: dict[tuple[Platform, int, float], QPixmap] = {}


def platform_logo(platform: Platform, size: int, dpr: float = 1.0) -> QPixmap | None:
    """`size`x`size` logical-pixel logo for `platform`, or None if it has none."""
    svg = _SVG.get(platform)
    if svg is None:
        return None
    key = (platform, size, round(dpr, 2))
    pixmap = _cache.get(key)
    if pixmap is None:
        side = max(1, round(size * dpr))
        pixmap = QPixmap(side, side)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        QSvgRenderer(QByteArray(svg.encode("ascii"))).render(painter, QRectF(0, 0, side, side))
        painter.end()
        pixmap.setDevicePixelRatio(dpr)
        _cache[key] = pixmap
    return pixmap
