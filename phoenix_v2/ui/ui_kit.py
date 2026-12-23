"""PHOENIX v2.4 Native UI Kit: Crisp Vector Icons (QPainter) & Windows 11 Mica/Acrylic DWM.

Zero external icon dependencies, 0 VRAM, HiDPI-sharp monochrome/tinted Lucide-style icons,
and native Windows 11 DwmSetWindowAttribute titlebar & Mica/Acrylic backdrop integration.
"""

from __future__ import annotations

import ctypes
import os
from typing import Optional

from phoenix_v2.ui.phoenix_rig import HAS_PYQT6

if HAS_PYQT6:
    from PyQt6.QtCore import QPointF, QRectF, Qt  # type: ignore
    from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap  # type: ignore


# Windows 11 DWM attributes
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWA_CAPTION_COLOR = 35
DWMWA_TEXT_COLOR = 36
DWMWA_SYSTEMBACKDROP_TYPE = 38

DWMWCP_ROUND = 2
DWMSBT_AUTO = 0
DWMSBT_NONE = 1
DWMSBT_MAINWINDOW = 2      # Mica
DWMSBT_TRANSIENTWINDOW = 3  # Acrylic
DWMSBT_TABBEDWINDOW = 4     # Tabbed Mica

BACKDROP_MODES = {
    "mica": DWMSBT_MAINWINDOW,
    "acrylic": DWMSBT_TRANSIENTWINDOW,
    "tabbed": DWMSBT_TABBEDWINDOW,
    "none": DWMSBT_NONE,
}


def hex_to_colorref(hex_color: str) -> int:
    """Convert '#RRGGBB' to Win32 COLORREF (0x00BBGGRR)."""
    h = str(hex_color or "").strip().lstrip("#")
    if len(h) != 6:
        return 0x00181010
    r = int(h[0:2], 16)
    g = int(h[2:4], 16)
    b = int(h[4:6], 16)
    return (b << 16) | (g << 8) | r


def apply_windows11_backdrop(
    hwnd: int,
    *,
    dark: bool,
    caption_hex: str,
    text_hex: str,
    border_hex: Optional[str] = None,
    backdrop: str = "acrylic",
) -> bool:
    """Apply Windows 11 DWM Mica/Acrylic backdrop, rounded corners, and theme-synced title bar."""
    if os.name != "nt" or not hwnd:
        return False
    if os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
        return False

    try:
        dwmapi = ctypes.windll.dwmapi
        applied = False

        def _set_int(attr: int, val: int) -> None:
            nonlocal applied
            c_val = ctypes.c_int(int(val))
            hr = dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(int(hwnd)),
                ctypes.c_uint(attr),
                ctypes.byref(c_val),
                ctypes.sizeof(c_val),
            )
            if hr == 0:
                applied = True

        _set_int(DWMWA_USE_IMMERSIVE_DARK_MODE, 1 if dark else 0)
        _set_int(DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND)
        _set_int(DWMWA_CAPTION_COLOR, hex_to_colorref(caption_hex))
        _set_int(DWMWA_TEXT_COLOR, hex_to_colorref(text_hex))
        if border_hex:
            _set_int(DWMWA_BORDER_COLOR, hex_to_colorref(border_hex))
        sb_val = BACKDROP_MODES.get(str(backdrop).strip().lower(), DWMSBT_TRANSIENTWINDOW)
        _set_int(DWMWA_SYSTEMBACKDROP_TYPE, sb_val)
        return applied
    except Exception:
        return False


def make_icon_pixmap(name: str, color: str = "#64748b", size: int = 16) -> "QPixmap":
    """Render a crisp 2x HiDPI Lucide-style vector icon onto a transparent QPixmap."""
    if not HAS_PYQT6:
        raise RuntimeError("PyQt6 is required for make_icon_pixmap")

    dpr = 2
    px = QPixmap(size * dpr, size * dpr)
    px.fill(Qt.GlobalColor.transparent)
    px.setDevicePixelRatio(float(dpr))

    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(QColor(color))
    pen.setWidthF(1.7)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    # Coordinate space normalized to 24x24 viewBox
    s = float(size) / 24.0
    p.scale(s, s)

    key = str(name or "").strip().lower()

    if key == "plus":
        p.drawLine(QPointF(12, 5), QPointF(12, 19))
        p.drawLine(QPointF(5, 12), QPointF(19, 12))
    elif key == "chat":
        path = QPainterPath()
        path.addRoundedRect(QRectF(3.5, 4.5, 17, 13), 3.5, 3.5)
        p.drawPath(path)
        p.drawLine(QPointF(7.5, 17.5), QPointF(5.5, 20.5))
        p.drawLine(QPointF(5.5, 20.5), QPointF(10.5, 17.5))
    elif key == "check_circle":
        p.drawEllipse(QRectF(3.5, 3.5, 17, 17))
        p.drawLine(QPointF(8.5, 12.2), QPointF(11.0, 14.8))
        p.drawLine(QPointF(11.0, 14.8), QPointF(16.0, 9.5))
    elif key == "users":
        p.drawEllipse(QRectF(6.5, 5.0, 6.0, 6.0))
        path = QPainterPath()
        path.moveTo(3.5, 19.0)
        path.quadTo(9.5, 13.5, 15.5, 19.0)
        p.drawPath(path)
        p.drawEllipse(QRectF(14.5, 6.5, 4.5, 4.5))
        path2 = QPainterPath()
        path2.moveTo(16.0, 13.8)
        path2.quadTo(19.5, 14.5, 21.0, 18.5)
        p.drawPath(path2)
    elif key == "brain":
        p.drawArc(QRectF(4.0, 5.0, 8.5, 14.0), 90 * 16, 180 * 16)
        p.drawArc(QRectF(11.5, 5.0, 8.5, 14.0), -90 * 16, 180 * 16)
        p.drawLine(QPointF(12.0, 5.0), QPointF(12.0, 19.0))
        p.drawLine(QPointF(7.5, 9.5), QPointF(10.0, 9.5))
        p.drawLine(QPointF(14.0, 14.5), QPointF(16.5, 14.5))
    elif key == "sliders":
        for y, cx in ((6.5, 9.0), (12.0, 15.5), (17.5, 10.5)):
            p.drawLine(QPointF(4.0, y), QPointF(cx - 2.2, y))
            p.drawLine(QPointF(cx + 2.2, y), QPointF(20.0, y))
            p.drawEllipse(QPointF(cx, y), 2.1, 2.1)
    elif key == "sun":
        p.drawEllipse(QPointF(12.0, 12.0), 4.2, 4.2)
        rays = [
            (12, 3.0, 12, 5.2), (12, 18.8, 12, 21.0),
            (3.0, 12, 5.2, 12), (18.8, 12, 21.0, 12),
            (5.6, 5.6, 7.2, 7.2), (16.8, 16.8, 18.4, 18.4),
            (18.4, 5.6, 16.8, 7.2), (7.2, 16.8, 5.6, 18.4),
        ]
        for x1, y1, x2, y2 in rays:
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
    elif key == "moon":
        path = QPainterPath()
        path.moveTo(19.5, 14.5)
        path.cubicTo(15.5, 16.5, 10.0, 13.5, 10.0, 8.5)
        path.cubicTo(10.0, 6.7, 10.6, 5.1, 11.7, 3.8)
        path.cubicTo(6.8, 4.3, 3.5, 8.5, 4.0, 13.5)
        path.cubicTo(4.6, 18.2, 9.0, 21.0, 14.0, 20.0)
        path.cubicTo(16.4, 19.5, 18.4, 17.5, 19.5, 14.5)
        p.drawPath(path)
    elif key == "panel_right":
        p.drawRoundedRect(QRectF(3.5, 4.5, 17.0, 15.0), 2.5, 2.5)
        p.drawLine(QPointF(14.5, 4.5), QPointF(14.5, 19.5))
    elif key == "eye":
        path = QPainterPath()
        path.moveTo(2.8, 12.0)
        path.quadTo(12.0, 4.0, 21.2, 12.0)
        path.quadTo(12.0, 20.0, 2.8, 12.0)
        p.drawPath(path)
        p.drawEllipse(QPointF(12.0, 12.0), 2.8, 2.8)
    elif key == "globe":
        p.drawEllipse(QRectF(3.5, 3.5, 17.0, 17.0))
        p.drawEllipse(QRectF(8.0, 3.5, 8.0, 17.0))
        p.drawLine(QPointF(3.8, 12.0), QPointF(20.2, 12.0))
    elif key == "terminal":
        p.drawRoundedRect(QRectF(3.5, 4.5, 17.0, 15.0), 2.5, 2.5)
        p.drawLine(QPointF(7.2, 9.5), QPointF(10.2, 12.0))
        p.drawLine(QPointF(10.2, 12.0), QPointF(7.2, 14.5))
        p.drawLine(QPointF(12.5, 14.5), QPointF(16.8, 14.5))
    elif key == "refresh":
        p.drawArc(QRectF(4.5, 4.5, 15.0, 15.0), 30 * 16, 290 * 16)
        p.drawLine(QPointF(18.5, 4.5), QPointF(19.0, 8.8))
        p.drawLine(QPointF(19.0, 8.8), QPointF(14.8, 8.5))
    elif key == "palette":
        p.drawEllipse(QRectF(3.5, 3.5, 17.0, 17.0))
        p.setBrush(QColor(color))
        for cx, cy in ((8.5, 10.0), (12.0, 7.8), (15.5, 10.0), (9.5, 14.5)):
            p.drawEllipse(QPointF(cx, cy), 1.1, 1.1)
    elif key == "send":
        path = QPainterPath()
        path.moveTo(4.0, 12.0)
        path.lineTo(20.0, 4.5)
        path.lineTo(14.5, 20.0)
        path.lineTo(11.5, 13.5)
        path.closeSubpath()
        p.drawPath(path)
    elif key == "stop":
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(6.0, 6.0, 12.0, 12.0), 2.2, 2.2)
    elif key == "alert":
        path = QPainterPath()
        path.moveTo(12.0, 3.8)
        path.lineTo(20.5, 19.2)
        path.lineTo(3.5, 19.2)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(12.0, 9.5), QPointF(12.0, 13.8))
        p.drawEllipse(QPointF(12.0, 16.5), 0.7, 0.7)
    elif key == "x":
        p.drawLine(QPointF(6.5, 6.5), QPointF(17.5, 17.5))
        p.drawLine(QPointF(17.5, 6.5), QPointF(6.5, 17.5))
    elif key == "screen":
        p.drawRoundedRect(QRectF(3.5, 4.5, 17.0, 12.0), 2.0, 2.0)
        p.drawLine(QPointF(9.0, 19.5), QPointF(15.0, 19.5))
        p.drawLine(QPointF(12.0, 16.5), QPointF(12.0, 19.5))
    elif key == "book_open":
        p.drawRoundedRect(QRectF(3.2, 5.0, 8.6, 14.0), 1.6, 1.6)
        p.drawRoundedRect(QRectF(12.2, 5.0, 8.6, 14.0), 1.6, 1.6)
        p.drawLine(QPointF(5.6, 9.0), QPointF(9.6, 9.0))
        p.drawLine(QPointF(14.4, 9.0), QPointF(18.4, 9.0))
    elif key == "clock":
        p.drawEllipse(QPointF(12.0, 12.0), 8.2, 8.2)
        p.drawLine(QPointF(12.0, 7.2), QPointF(12.0, 12.0))
        p.drawLine(QPointF(12.0, 12.0), QPointF(15.6, 14.0))
    elif key == "droplet":
        path = QPainterPath()
        path.moveTo(12.0, 3.8)
        path.cubicTo(17.5, 10.5, 18.8, 14.8, 16.8, 17.8)
        path.cubicTo(15.2, 20.2, 8.8, 20.2, 7.2, 17.8)
        path.cubicTo(5.2, 14.8, 6.5, 10.5, 12.0, 3.8)
        p.drawPath(path)
    elif key == "shield":
        path = QPainterPath()
        path.moveTo(12.0, 3.6)
        path.lineTo(19.2, 6.6)
        path.lineTo(19.2, 12.4)
        path.cubicTo(19.2, 16.6, 15.8, 19.2, 12.0, 20.6)
        path.cubicTo(8.2, 19.2, 4.8, 16.6, 4.8, 12.4)
        path.lineTo(4.8, 6.6)
        path.closeSubpath()
        p.drawPath(path)
    elif key == "list_todo":
        p.drawRoundedRect(QRectF(4.0, 5.2, 4.2, 4.2), 1.0, 1.0)
        p.drawRoundedRect(QRectF(4.0, 14.2, 4.2, 4.2), 1.0, 1.0)
        p.drawLine(QPointF(11.0, 7.3), QPointF(20.0, 7.3))
        p.drawLine(QPointF(11.0, 12.0), QPointF(20.0, 12.0))
        p.drawLine(QPointF(11.0, 16.3), QPointF(20.0, 16.3))
    elif key == "play":
        path = QPainterPath()
        path.moveTo(7.5, 5.2)
        path.lineTo(18.5, 12.0)
        path.lineTo(7.5, 18.8)
        path.closeSubpath()
        p.setBrush(QColor(color))
        p.drawPath(path)
    elif key == "pause":
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(6.5, 5.2, 3.8, 13.6), 1.2, 1.2)
        p.drawRoundedRect(QRectF(13.7, 5.2, 3.8, 13.6), 1.2, 1.2)
    else:
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(12.0, 12.0), 4.0, 4.0)

    p.end()
    return px


def make_vector_icon(name: str, color: str = "#64748b", size: int = 16) -> "QIcon":
    """Return a QIcon rendered via make_icon_pixmap."""
    return QIcon(make_icon_pixmap(name, color=color, size=size))


def make_phoenix_tray_icon(accent: str = "#f59e0b", size: int = 32) -> "QIcon":
    """Render a crisp HiDPI Phoenix mascot emblem for the Windows 11 System Tray."""
    if not HAS_PYQT6:
        raise RuntimeError("PyQt6 is required for make_phoenix_tray_icon")

    dpr = 2
    px = QPixmap(size * dpr, size * dpr)
    px.fill(Qt.GlobalColor.transparent)
    px.setDevicePixelRatio(float(dpr))

    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    s = float(size) / 32.0
    p.scale(s, s)

    # Dark rounded badge with warm accent border
    p.setPen(QPen(QColor(accent), 2.0))
    p.setBrush(QColor("#0f172a"))
    p.drawEllipse(QPointF(16.0, 16.0), 13.5, 13.5)

    # Top flame crest
    flame = QPainterPath()
    flame.moveTo(16.0, 5.2)
    flame.cubicTo(19.2, 8.6, 18.8, 11.4, 16.0, 12.2)
    flame.cubicTo(13.2, 11.4, 12.8, 8.6, 16.0, 5.2)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(accent))
    p.drawPath(flame)

    # Bright expressive mascot eyes
    p.setBrush(QColor("#38bdf8"))
    p.drawEllipse(QPointF(12.0, 17.0), 2.4, 2.8)
    p.drawEllipse(QPointF(20.0, 17.0), 2.4, 2.8)
    p.setBrush(QColor("#ffffff"))
    p.drawEllipse(QPointF(11.3, 16.0), 0.9, 0.9)
    p.drawEllipse(QPointF(19.3, 16.0), 0.9, 0.9)

    # Tiny warm beak
    beak = QPainterPath()
    beak.moveTo(14.5, 20.6)
    beak.lineTo(17.5, 20.6)
    beak.lineTo(16.0, 23.0)
    beak.closeSubpath()
    p.setBrush(QColor(accent))
    p.drawPath(beak)

    p.end()
    return QIcon(px)
