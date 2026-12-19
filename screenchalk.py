#!/usr/bin/env python3
"""
ScreenChalk — screen annotation tool for macOS (PyQt6)
v2 features: spotlight, laser pointer, step numbers, multi-monitor
(canvas opens on the screen under the cursor), global hotkey F6
(idle -> freeze & start / drawing -> pause / paused -> resume)

Run:  python3 screenchalk.py
Deps: pip install PyQt6 pynput
Permissions: System Settings -> Privacy & Security -> Screen Recording & Accessibility
"""

import math
import sys
import time
from enum import Enum, auto

from PyQt6.QtCore import (QObject, QPoint, QPointF, QRect, QRectF,
                          QSize, Qt, QTimer, pyqtSignal)
from PyQt6.QtGui import (QAction, QBrush, QColor, QCursor, QFont, QFontMetrics,
                         QGuiApplication,
                         QImage, QKeySequence, QPainter, QPainterPath, QPen,
                         QPicture, QPixmap, QPolygonF, QShortcut, QRadialGradient,
                         QLinearGradient, QConicalGradient)
from PyQt6.QtWidgets import (QApplication, QButtonGroup, QFileDialog, QGridLayout,
                             QHBoxLayout, QLabel, QLineEdit, QToolButton,
                             QVBoxLayout, QWidget)

# Try pynput for the global hotkey; degrade gracefully if missing
try:
    from pynput import keyboard
    from pynput.keyboard import Key
    HAS_PYNPUT = True
except ImportError:
    HAS_PYNPUT = False

# Try pyobjc so our windows can follow the user across macOS Spaces
# instead of being pinned to whichever Space they were first shown on
try:
    import objc
    from AppKit import (NSApplication, NSApplicationActivationPolicyAccessory,
                         NSWindowCollectionBehaviorCanJoinAllSpaces,
                         NSWindowCollectionBehaviorFullScreenAuxiliary,
                         NSWindowCollectionBehaviorStationary,
                         NSWindowCollectionBehaviorIgnoresCycle,
                         NSScreenSaverWindowLevel)
    HAS_APPKIT = True
except ImportError:
    HAS_APPKIT = False

# Try Quartz for the macOS Screen Recording permission preflight. Without
# that permission, screen capture silently returns ONLY the desktop wallpaper
# (a valid, non-null image) rather than failing, so the user's windows vanish
# from the frozen page. We must check the permission before freezing.
try:
    from Quartz import (CGPreflightScreenCaptureAccess,
                        CGRequestScreenCaptureAccess)
    HAS_SCREEN_CAPTURE_API = True
except ImportError:
    HAS_SCREEN_CAPTURE_API = False


def has_capture_permission() -> bool:
    """True when macOS lets us capture other apps' windows (Screen Recording).
    Without the Quartz API we can't tell, so assume yes."""
    if not HAS_SCREEN_CAPTURE_API:
        return True
    try:
        return bool(CGPreflightScreenCaptureAccess())
    except Exception:
        return True


SCREEN_RECORDING_SETTINGS = ("x-apple.systempreferences:com.apple.preference.security"
                             "?Privacy_ScreenCapture")


def open_capture_settings():
    """Register ScreenChalk in the Screen Recording list and open that page."""
    if HAS_SCREEN_CAPTURE_API:
        try:
            CGRequestScreenCaptureAccess()   # adds the app to the list (prompts once)
        except Exception:
            pass
    import subprocess
    subprocess.Popen(["open", SCREEN_RECORDING_SETTINGS])


def join_active_space(widget):
    """Keep a floating window visible above every other app/Space,
    including other apps' fullscreen Spaces: raise it to screen-saver
    level and let it follow the user to the active Space instead of
    being pinned to the Space (and app) it was first shown on."""
    if not HAS_APPKIT:
        return
    try:
        ns_view = objc.objc_object(c_void_p=int(widget.winId()))
        ns_window = ns_view.window()
        if ns_window is not None:
            ns_window.setCollectionBehavior_(
                NSWindowCollectionBehaviorCanJoinAllSpaces
                | NSWindowCollectionBehaviorFullScreenAuxiliary
                | NSWindowCollectionBehaviorStationary
                | NSWindowCollectionBehaviorIgnoresCycle
            )
            ns_window.setLevel_(NSScreenSaverWindowLevel)
            ns_window.setHidesOnDeactivate_(False)
            if widget.windowFlags() & Qt.WindowType.NoDropShadowWindowHint:
                ns_window.setHasShadow_(False)
    except Exception:
        pass


# ---------------------------------------------------------------- constants

class Tool(Enum):
    PEN = auto()
    ERASER = auto()
    LINE = auto()
    ARROW = auto()
    DARROW = auto()
    RECT = auto()
    RECT_F = auto()
    ELLIPSE = auto()
    ELLIPSE_F = auto()
    TEXT = auto()
    CHECK = auto()
    CROSS = auto()
    AREA = auto()
    ZOOM = auto()
    # --- extended tools ---
    PATH = auto()       # polyline (TradingView-style path)
    HLINE = auto()      # full-width horizontal / vertical line
    SPOTLIGHT = auto()  # spotlight
    LASER = auto()      # laser pointer
    NUMBER = auto()     # step number stamp
    MOSAIC = auto()     # pixelate a region (hide private info)


def _late_constants():
    global LIVE_DISABLED_TOOLS, FADE_TOOLS
    LIVE_DISABLED_TOOLS = (Tool.ZOOM, Tool.SPOTLIGHT, Tool.MOSAIC)
    FADE_TOOLS = (Tool.PEN, Tool.LINE, Tool.ARROW, Tool.DARROW, Tool.RECT,
                  Tool.RECT_F, Tool.ELLIPSE, Tool.ELLIPSE_F)


PEN_SIZES = [2, 4, 8, 14, 22]

# Vivid, saturated pen colors (shown as round swatches)
OPAQUE_COLORS = [
    QColor("#FF1744"),  # red
    QColor("#FF6D00"),  # orange
    QColor("#FFD600"),  # yellow
    QColor("#00E676"),  # green
    QColor("#2962FF"),  # blue
    QColor("#D500F9"),  # purple
    QColor("#000000"),  # black
    QColor("#555A64"),  # dark gray
    QColor("#9AA0A8"),  # gray
    QColor("#D3D6DB"),  # light gray
    QColor("#FFFFFF"),  # white
]
# Neon highlighter colors (translucent, shown as rounded-square swatches)
HL_ALPHA = 120
TRANSPARENT_COLORS = [
    QColor(255, 255, 0, HL_ALPHA),    # neon yellow
    QColor(57, 255, 20, HL_ALPHA),    # neon green
    QColor(0, 229, 255, HL_ALPHA),    # neon cyan
    QColor(41, 121, 255, HL_ALPHA),   # neon blue
    QColor(255, 63, 212, HL_ALPHA),   # neon pink
    QColor(255, 145, 0, HL_ALPHA),    # neon orange
    QColor(255, 82, 82, HL_ALPHA),    # neon red
    QColor(179, 136, 255, HL_ALPHA),  # neon violet
]

# Toolbar theme
UI_BG = QColor(255, 255, 255, 246)
UI_FG = QColor("#2B2F3A")
UI_LINE = QColor(20, 24, 40, 30)
UI_ACCENT_A = QColor("#7C4DFF")
UI_ACCENT_B = QColor("#00B0FF")

UNDO_LIMIT = 40

# Tools that need the frozen screenshot
LIVE_DISABLED_TOOLS = None   # filled after Tool is defined (see below)

FADE_HOLD = 2.5    # fading ink: seconds fully visible
FADE_OUT = 1.0     # then seconds to fade away
FADE_TOOLS = None  # filled below

BOARDS = [None, "white", "black", "grid"]
BOARD_NAMES = {None: "Board off", "white": "Whiteboard", "black": "Blackboard",
               "grid": "Grid paper"}


_late_constants()


def shift_down() -> bool:
    return bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)


def constrain_45(p0: QPointF, p1: QPointF) -> QPointF:
    d = p1 - p0
    length = math.hypot(d.x(), d.y())
    if length < 1e-6:
        return p1
    ang = round(math.atan2(d.y(), d.x()) / (math.pi / 4)) * (math.pi / 4)
    return QPointF(p0.x() + length * math.cos(ang), p0.y() + length * math.sin(ang))


def constrain_square(p0: QPointF, p1: QPointF) -> QPointF:
    dx, dy = p1.x() - p0.x(), p1.y() - p0.y()
    side = max(abs(dx), abs(dy))
    return QPointF(p0.x() + math.copysign(side, dx or 1),
                   p0.y() + math.copysign(side, dy or 1))


# ---------------------------------------------------------------- text input

class InlineText(QLineEdit):
    def __init__(self, canvas, pos: QPointF, color: QColor, font: QFont):
        super().__init__(canvas)
        self.canvas = canvas
        self.anchor = pos
        c = QColor(color)
        c.setAlpha(255)
        self.setFont(font)
        self.setStyleSheet(
            f"QLineEdit {{ background: rgba(255,255,255,200); color: {c.name()};"
            f" border: 1px dashed {c.name()}; padding: 2px; }}")
        fm_h = self.fontMetrics().height()
        self.move(int(pos.x()), int(pos.y() - fm_h / 2))
        self.setMinimumWidth(220)
        self.returnPressed.connect(self.commit)
        self.show()
        self.setFocus()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.canvas.text_edit = None
            self.deleteLater()
            return
        super().keyPressEvent(e)

    def commit(self):
        text = self.text()
        if text:
            self.canvas.commit_text(self.anchor, text, self.font())
        self.canvas.text_edit = None
        self.deleteLater()


# ---------------------------------------------------------------- icons

def _poly(*pts):
    return QPolygonF([QPointF(x, y) for x, y in pts])


def _stroke(p, color, w=2.0):
    p.setPen(QPen(QColor(color), w, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)


def _fill(p, color):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(color)))


def _arrow_head(p, tip, frm, color, size=7.5):
    ang = math.atan2(tip[1] - frm[1], tip[0] - frm[0])
    a1, a2 = ang + math.radians(152), ang - math.radians(152)
    _fill(p, color)
    p.drawPolygon(_poly(tip,
                        (tip[0] + size * math.cos(a1), tip[1] + size * math.sin(a1)),
                        (tip[0] + size * math.cos(a2), tip[1] + size * math.sin(a2))))


def _with_alpha(c, a):
    c = QColor(c)
    c.setAlpha(a)
    return c


# Default accent color per icon (drawn in addition to the base fg color)
ICON_TINT = {
    "pen": "#FF1744", "line": "#00B0FF", "path": "#FF9100", "hline": "#00BFA5",
    "rect_f": "#FF1744", "ellipse_f": "#FF1744", "number": "#FF1744",
    "check": "#00E676", "cross": "#FF1744", "eraser": "#FF80AB",
    "clear": "#FF5252", "spotlight": "#FFD740", "laser": "#FF1744",
    "zoom": "#00B8D4", "save": "#00B0FF", "quicksave": "#FFAB00",
    "frozen": "#40C4FF", "live": "#00E676", "resume": "#00E676",
    "copy": "#B388FF", "area": "#FFAB00",
    "mosaic": "#00B8D4", "fade": "#E040FB", "board": "#00C853",
    "timer": "#FF6D00", "help": "#7C4DFF",
}


def paint_icon(p: QPainter, name: str, fg: QColor, tint: QColor):
    """Draw a vector icon into a 24x24 logical box."""
    if name == "pen":
        _fill(p, tint)
        p.drawPolygon(_poly((7, 15), (16, 6), (19, 9), (10, 18)))
        _stroke(p, fg, 1.6)
        p.drawPolygon(_poly((4.5, 20.5), (6, 15), (16, 5), (20, 9), (10, 19)))
        p.drawLine(QPointF(14, 7), QPointF(18, 11))
        _fill(p, fg)
        p.drawPolygon(_poly((4.5, 20.5), (5.4, 17.3), (7.7, 19.6)))
    elif name == "line":
        _stroke(p, fg, 2.2)
        p.drawLine(QPointF(5, 19), QPointF(19, 5))
        p.setPen(QPen(fg, 1.4))
        p.setBrush(QBrush(tint))
        p.drawEllipse(QPointF(5, 19), 2.6, 2.6)
        p.drawEllipse(QPointF(19, 5), 2.6, 2.6)
    elif name == "path":
        _stroke(p, fg, 2.0)
        pts = [(3, 18), (9, 8), (14, 15), (21, 5)]
        p.drawPolyline(_poly(*pts))
        p.setPen(QPen(fg, 1.3))
        p.setBrush(QBrush(tint))
        for x, y in pts:
            p.drawEllipse(QPointF(x, y), 2.1, 2.1)
    elif name == "hline":
        _stroke(p, fg, 2.2)
        p.drawLine(QPointF(2, 12), QPointF(22, 12))
        p.setPen(QPen(fg, 1.5))
        p.setBrush(QBrush(tint))
        p.drawEllipse(QPointF(12, 12), 3.2, 3.2)
    elif name == "arrow":
        _stroke(p, fg, 2.2)
        p.drawLine(QPointF(5, 19), QPointF(16, 8))
        _arrow_head(p, (20, 4), (5, 19), fg, 9)
    elif name == "darrow":
        _stroke(p, fg, 2.2)
        p.drawLine(QPointF(8, 16), QPointF(16, 8))
        _arrow_head(p, (20, 4), (4, 20), fg, 8.5)
        _arrow_head(p, (4, 20), (20, 4), fg, 8.5)
    elif name in ("rect", "rect_f"):
        p.setPen(QPen(fg, 2.0))
        p.setBrush(QBrush(tint) if name == "rect_f" else Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(3.5, 6, 17, 12), 2.5, 2.5)
    elif name in ("ellipse", "ellipse_f"):
        p.setPen(QPen(fg, 2.0))
        p.setBrush(QBrush(tint) if name == "ellipse_f" else Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(3, 5.5, 18, 13))
    elif name == "text":
        _stroke(p, fg, 2.6)
        p.drawLine(QPointF(5.5, 5.5), QPointF(18.5, 5.5))
        p.drawLine(QPointF(12, 5.5), QPointF(12, 19))
        _stroke(p, fg, 1.8)
        p.drawLine(QPointF(9, 19.5), QPointF(15, 19.5))
    elif name == "number":
        _fill(p, tint)
        p.drawEllipse(QPointF(12, 12), 9.5, 9.5)
        f = QFont()
        f.setPixelSize(13)
        f.setBold(True)
        p.setFont(f)
        lum = 0.3 * tint.red() + 0.59 * tint.green() + 0.11 * tint.blue()
        p.setPen(QColor("#111") if lum > 170 else QColor("white"))
        p.drawText(QRectF(0, 0, 24, 24.5), Qt.AlignmentFlag.AlignCenter, "1")
    elif name == "check":
        _stroke(p, tint, 3.2)
        p.drawPolyline(_poly((4.5, 12.5), (9.5, 17.5), (19.5, 6.5)))
    elif name == "cross":
        _stroke(p, tint, 3.2)
        p.drawLine(QPointF(6, 6), QPointF(18, 18))
        p.drawLine(QPointF(18, 6), QPointF(6, 18))
    elif name == "eraser":
        p.save()
        p.translate(12.5, 11)
        p.rotate(-45)
        _fill(p, tint)
        p.drawRoundedRect(QRectF(-9, -4.5, 8, 9), 2, 2)
        p.drawRect(QRectF(-5, -4.5, 4, 9))
        p.setPen(QPen(fg, 1.7))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(-9, -4.5, 18, 9), 2.2, 2.2)
        p.restore()
        _stroke(p, fg, 1.6)
        p.drawLine(QPointF(11, 21), QPointF(20, 21))
    elif name == "clear":
        _stroke(p, fg, 1.8)
        p.drawLine(QPointF(4, 7), QPointF(20, 7))
        p.drawPolyline(_poly((9, 7), (9.5, 4), (14.5, 4), (15, 7)))
        p.drawPolyline(_poly((6, 7), (7, 20.5), (17, 20.5), (18, 7)))
        _stroke(p, tint, 1.8)
        p.drawLine(QPointF(10, 10.5), QPointF(10.3, 17))
        p.drawLine(QPointF(14, 10.5), QPointF(13.7, 17))
    elif name in ("undo", "redo"):
        p.save()
        if name == "redo":
            p.translate(24, 0)
            p.scale(-1, 1)
        _stroke(p, fg, 2.1)
        path = QPainterPath(QPointF(4.5, 10))
        path.lineTo(14.5, 10)
        path.cubicTo(18, 10, 20, 12.5, 20, 15)
        path.cubicTo(20, 17.5, 18, 20, 14.5, 20)
        path.lineTo(9, 20)
        p.drawPath(path)
        p.drawPolyline(_poly((9, 5.5), (4.5, 10), (9, 14.5)))
        p.restore()
    elif name == "spotlight":
        _fill(p, QColor(43, 47, 58, 200))
        p.drawRoundedRect(QRectF(2.5, 2.5, 19, 19), 4.5, 4.5)
        g = QRadialGradient(QPointF(12, 12), 7)
        g.setColorAt(0.0, QColor("white"))
        g.setColorAt(0.55, tint)
        g.setColorAt(1.0, _with_alpha(tint, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(QPointF(12, 12), 7, 7)
    elif name == "laser":
        for (x, y, r, a) in [(4.5, 19.5, 1.1, 70), (7.5, 16.5, 1.5, 120), (10.5, 13.5, 1.9, 180)]:
            _fill(p, _with_alpha(tint, a))
            p.drawEllipse(QPointF(x, y), r, r)
        g = QRadialGradient(QPointF(16, 8), 7.5)
        g.setColorAt(0.0, _with_alpha(tint, 170))
        g.setColorAt(1.0, _with_alpha(tint, 0))
        p.setBrush(QBrush(g))
        p.drawEllipse(QPointF(16, 8), 7.5, 7.5)
        p.setPen(QPen(QColor("white"), 1.2))
        p.setBrush(QBrush(tint))
        p.drawEllipse(QPointF(16, 8), 3.6, 3.6)
    elif name == "area":
        _stroke(p, fg, 2.1)
        p.drawPolyline(_poly((7, 2.5), (7, 17), (21.5, 17)))
        p.drawPolyline(_poly((2.5, 7), (17, 7), (17, 21.5)))
        _fill(p, _with_alpha(tint, 220))
        p.drawRect(QRectF(8, 8, 8, 8))
    elif name == "zoom":
        _stroke(p, fg, 2.1)
        p.drawEllipse(QPointF(10.5, 10.5), 6.8, 6.8)
        _stroke(p, fg, 3.2)
        p.drawLine(QPointF(15.8, 15.8), QPointF(20.5, 20.5))
        _stroke(p, tint, 1.9)
        p.drawLine(QPointF(10.5, 7.5), QPointF(10.5, 13.5))
        p.drawLine(QPointF(7.5, 10.5), QPointF(13.5, 10.5))
    elif name == "pause":
        _stroke(p, fg, 1.7)
        p.drawRoundedRect(QRectF(3, 4.5, 18, 13), 2.2, 2.2)
        p.drawLine(QPointF(8, 20.5), QPointF(16, 20.5))
        _fill(p, fg)
        p.drawRoundedRect(QRectF(9, 8, 2.2, 6), 1, 1)
        p.drawRoundedRect(QRectF(12.8, 8, 2.2, 6), 1, 1)
    elif name == "copy":
        _stroke(p, fg, 1.8)
        p.drawRoundedRect(QRectF(4, 3.5, 11, 13), 2, 2)
        p.setPen(QPen(fg, 1.8))
        p.setBrush(QBrush(tint))
        p.drawRoundedRect(QRectF(9, 8, 11, 13), 2, 2)
    elif name == "save":
        _stroke(p, fg, 1.9)
        p.drawPolyline(_poly((4, 14.5), (4, 20), (20, 20), (20, 14.5)))
        _stroke(p, tint, 2.2)
        p.drawLine(QPointF(12, 3.5), QPointF(12, 15))
        p.drawPolyline(_poly((7.5, 10.5), (12, 15), (16.5, 10.5)))
    elif name == "quicksave":
        p.setPen(QPen(tint, 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        p.setBrush(QBrush(tint))
        p.drawPolygon(_poly((13.5, 2), (5, 13.5), (11, 13.5), (9.5, 22),
                            (19, 9.5), (13, 9.5), (15, 2)))
    elif name == "frozen":
        _stroke(p, tint, 1.9)
        for k in range(6):
            a = math.radians(90 + 60 * k)
            ex, ey = 12 + 9.5 * math.cos(a), 12 - 9.5 * math.sin(a)
            p.drawLine(QPointF(12, 12), QPointF(ex, ey))
            bx, by = 12 + 6 * math.cos(a), 12 - 6 * math.sin(a)
            for s in (-1, 1):
                b = a + s * math.radians(42)
                p.drawLine(QPointF(bx, by),
                           QPointF(bx + 3.4 * math.cos(b), by - 3.4 * math.sin(b)))
    elif name == "mosaic":
        cell = 16 / 3
        shades = [235, 120, 200, 90, None, 150, 180, 60, 230]
        p.setPen(Qt.PenStyle.NoPen)
        for i, a in enumerate(shades):
            x, y = 4 + (i % 3) * cell, 4 + (i // 3) * cell
            p.setBrush(QBrush(tint if a is None else _with_alpha(fg, a)))
            p.drawRect(QRectF(x + 0.4, y + 0.4, cell - 0.8, cell - 0.8))
    elif name == "fade":
        path = QPainterPath(QPointF(3, 19))
        path.cubicTo(7, 9, 11, 21, 14, 13)
        path.cubicTo(15.5, 9, 17, 8, 18, 8)
        g = QLinearGradient(QPointF(3, 19), QPointF(18, 8))
        g.setColorAt(0, _with_alpha(fg, 0))
        g.setColorAt(1, fg)
        p.setPen(QPen(QBrush(g), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        _fill(p, tint)
        star = QPainterPath(QPointF(19.5, 1.5))
        for (x, y) in [(20.6, 4.4), (23.5, 5.5), (20.6, 6.6), (19.5, 9.5),
                       (18.4, 6.6), (15.5, 5.5), (18.4, 4.4)]:
            star.lineTo(x, y)
        star.closeSubpath()
        p.drawPath(star)
    elif name == "board":
        _stroke(p, fg, 1.8)
        p.drawRoundedRect(QRectF(2.5, 3.5, 19, 13), 1.8, 1.8)
        p.drawLine(QPointF(8, 16.5), QPointF(6, 21.5))
        p.drawLine(QPointF(16, 16.5), QPointF(18, 21.5))
        _stroke(p, tint, 1.8)
        chalk = QPainterPath(QPointF(6, 12.5))
        chalk.cubicTo(8, 7, 10, 7, 11.5, 11)
        chalk.cubicTo(13, 14.5, 15, 13, 18, 7.5)
        p.drawPath(chalk)
    elif name == "timer":
        _stroke(p, fg, 1.9)
        p.drawEllipse(QPointF(12, 13.5), 8, 8)
        p.drawLine(QPointF(9.5, 2.8), QPointF(14.5, 2.8))
        p.drawLine(QPointF(12, 2.8), QPointF(12, 5.5))
        p.drawLine(QPointF(18.6, 6.4), QPointF(20, 5))
        _stroke(p, tint, 2.2)
        p.drawLine(QPointF(12, 13.5), QPointF(12, 8.5))
        p.drawLine(QPointF(12, 13.5), QPointF(15.2, 15.5))
    elif name == "help":
        _stroke(p, fg, 1.8)
        p.drawEllipse(QPointF(12, 12), 9.5, 9.5)
        f = QFont()
        f.setPixelSize(14)
        f.setBold(True)
        p.setFont(f)
        p.setPen(tint)
        p.drawText(QRectF(0, 0, 24, 24.5), Qt.AlignmentFlag.AlignCenter, "?")
    elif name in ("live", "resume"):
        p.setPen(QPen(tint, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        p.setBrush(QBrush(tint))
        if name == "live":
            p.drawPolygon(_poly((7.5, 5), (19, 12), (7.5, 19)))
        else:
            p.drawPolygon(_poly((10, 7), (19, 12), (10, 17)))
            p.drawRoundedRect(QRectF(5, 7, 2.2, 10), 1, 1)


# ---------------------------------------------------------------- toolbar

class FlatBtn(QToolButton):
    """Toolbar button that paints its own vector icon."""
    SIZE = 30

    def __init__(self, icon, tip, checkable=False, fixed=None, tint=None):
        super().__init__()
        self.icon_name = icon
        self.tint = QColor(tint or ICON_TINT.get(icon, UI_FG.name()))
        self.highlight = False          # "active" look without being checked
        self.on_wheel = None            # optional callback(steps: int)
        self.setToolTip(tip)
        self.setCheckable(checkable)
        s = fixed or self.SIZE
        self.setFixedSize(s, s)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet("QToolButton { border: none; background: transparent; }")

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        on = self.isChecked() or self.highlight
        if on:
            g = QLinearGradient(r.topLeft(), r.bottomRight())
            g.setColorAt(0, UI_ACCENT_A)
            g.setColorAt(1, UI_ACCENT_B)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(g))
            p.drawRoundedRect(r, 8, 8)
        elif self.isEnabled() and self.underMouse():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(20, 24, 40, 18))
            p.drawRoundedRect(r, 8, 8)
        if not self.isEnabled():
            p.setOpacity(0.28)
        box = min(round(self.height() * 2 / 3), self.width() - 4)
        p.translate((self.width() - box) / 2, (self.height() - box) / 2)
        p.scale(box / 24, box / 24)
        paint_icon(p, self.icon_name, QColor("white") if on else UI_FG, self.tint)
        p.end()


    def wheelEvent(self, e):
        if self.on_wheel is not None:
            dy = e.angleDelta().y()
            if dy:
                self.on_wheel(1 if dy > 0 else -1)
            e.accept()
        else:
            super().wheelEvent(e)


class ColorBtn(QToolButton):
    """Round swatch (pen color) or rounded-square swatch (highlighter)."""

    def __init__(self, color: QColor, tip, custom=False):
        super().__init__()
        self.color = QColor(color) if color is not None else None
        self.custom = custom
        self.setCheckable(True)
        self.setFixedSize(22, 22)
        self.setToolTip(tip)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet("QToolButton { border: none; background: transparent; }")

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QPointF(self.width() / 2, self.height() / 2)
        rad = 7.0 if not self.underMouse() else 8.0
        sw = QRectF(c.x() - rad, c.y() - rad, 2 * rad, 2 * rad)
        highlighter = self.color is not None and self.color.alpha() < 255 and not self.custom

        if self.custom and self.color is None:
            g = QConicalGradient(c, 90)
            for i, hue in enumerate(range(0, 361, 60)):
                g.setColorAt(i / 6, QColor.fromHsv(hue % 360, 255, 255))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(g))
            p.drawEllipse(sw)
            _fill(p, QColor("white"))
            p.drawEllipse(c, 2.4, 2.4)
        else:
            col = QColor(self.color)
            edge = QPen(QColor(20, 24, 40, 55), 1)
            if highlighter:
                col.setAlpha(255)      # show the neon hue at full strength on the dark bar
                hr = sw.adjusted(0, 1.5, 0, -1.5)
                p.setPen(edge)
                p.setBrush(QBrush(col))
                p.drawRoundedRect(hr, 3, 3)
                # diagonal translucent band marks it as a highlighter
                p.save()
                p.setClipRect(hr)
                _fill(p, QColor(255, 255, 255, 95))
                p.drawPolygon(_poly((hr.left(), hr.bottom()), (hr.left() + 6, hr.bottom()),
                                    (hr.left() + 12, hr.top()), (hr.left() + 6, hr.top())))
                p.restore()
            else:
                p.setPen(edge)
                p.setBrush(QBrush(col))
                p.drawEllipse(sw)
                if self.custom:   # small rainbow dot marks the custom slot
                    g = QConicalGradient(QPointF(sw.right() - 1.5, sw.bottom() - 1.5), 90)
                    for i, hue in enumerate(range(0, 361, 60)):
                        g.setColorAt(i / 6, QColor.fromHsv(hue % 360, 255, 255))
                    p.setPen(QPen(UI_BG, 1))
                    p.setBrush(QBrush(g))
                    p.drawEllipse(QPointF(sw.right() - 1.5, sw.bottom() - 1.5), 3.2, 3.2)
        if self.isChecked():
            ring = sw.adjusted(-2.8, -2.8, 2.8, 2.8)
            p.setPen(QPen(QColor("#2B2F3A"), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            if highlighter:
                p.drawRoundedRect(ring.adjusted(0, 1.5, 0, -1.5), 5, 5)
            else:
                p.drawEllipse(ring)
        p.end()


class SizeBtn(QToolButton):
    def __init__(self, size_px: int):
        super().__init__()
        self.size_px = size_px
        self.dot_color = QColor(UI_FG)
        self.setCheckable(True)
        self.setFixedSize(19, 24)
        self.setToolTip(f"Pen size {size_px}px")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet("QToolButton { border: none; background: transparent; }")

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.isChecked():
            p.setPen(QPen(QColor(124, 77, 255, 255), 1.5))
            p.setBrush(QColor(124, 77, 255, 40))
            p.drawRoundedRect(r, 6, 6)
        elif self.underMouse():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(20, 24, 40, 18))
            p.drawRoundedRect(r, 6, 6)
        d = min(3 + self.size_px * 0.55, 14, self.width() - 3)
        col = QColor(self.dot_color)
        col.setAlpha(255)
        light = (0.3 * col.red() + 0.59 * col.green() + 0.11 * col.blue()) > 225
        p.setPen(QPen(QColor(20, 24, 40, 90), 1) if light else Qt.PenStyle.NoPen)
        p.setBrush(QBrush(col))
        p.drawEllipse(QRectF((self.width() - d) / 2, (self.height() - d) / 2, d, d))
        p.end()


class ColorDropBtn(QToolButton):
    """Shows the current color; click to open the color panel."""

    def __init__(self, width):
        super().__init__()
        self.color = QColor(OPAQUE_COLORS[0])
        self.open = False
        self.setFixedSize(width, 24)
        self.setToolTip("Colors (click to choose)")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet("QToolButton { border: none; background: transparent; }")

    def set_color(self, c: QColor):
        self.color = QColor(c)
        self.update()

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.open or self.underMouse():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(20, 24, 40, 30 if self.open else 18))
            p.drawRoundedRect(r, 7, 7)
        col = QColor(self.color)
        highlighter = col.alpha() < 255
        col.setAlpha(255)
        sw = QRectF(r.left() + 4, r.center().y() - 7, 22, 14)
        p.setPen(QPen(QColor(20, 24, 40, 55), 1))
        p.setBrush(QBrush(col))
        p.drawRoundedRect(sw, 3 if highlighter else 7, 3 if highlighter else 7)
        if highlighter:   # same diagonal band as the highlighter swatches
            p.save()
            p.setClipRect(sw)
            _fill(p, QColor(255, 255, 255, 95))
            p.drawPolygon(_poly((sw.left() + 4, sw.bottom()), (sw.left() + 10, sw.bottom()),
                                (sw.left() + 16, sw.top()), (sw.left() + 10, sw.top())))
            p.restore()
        # caret: points right when closed (panel opens to the side), left when open
        cx, cy = r.right() - 7, r.center().y()
        _fill(p, UI_FG)
        if self.open:
            p.drawPolygon(_poly((cx + 2.5, cy - 4), (cx + 2.5, cy + 4), (cx - 2.5, cy)))
        else:
            p.drawPolygon(_poly((cx - 2.5, cy - 4), (cx - 2.5, cy + 4), (cx + 2.5, cy)))
        p.end()


class ColorPanel(QWidget):
    """Floating swatch panel, a child of the canvas so it stays above it."""

    def __init__(self, canvas):
        super().__init__(canvas)
        self.setStyleSheet(PANEL_STYLE.format(cls="ColorPanel", r=12))
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.hide()

    def mousePressEvent(self, e):
        e.accept()   # don't let clicks on the panel's padding reach the canvas


def _separator(root):
    line = QLabel()
    line.setFixedHeight(1)
    line.setStyleSheet("background: rgba(20,24,40,22); margin: 0 4px;")
    root.addWidget(line)


def _grip(text="• • •"):
    grip = QLabel(text)
    grip.setAlignment(Qt.AlignmentFlag.AlignCenter)
    grip.setStyleSheet("color: rgba(20,24,40,70); font-size: 9px; background: transparent;")
    grip.setFixedHeight(12)
    return grip


PANEL_STYLE = (
    "{cls} {{ background: rgba(255,255,255,246); border: 1px solid rgba(20,24,40,40);"
    " border-radius: {r}px; }}"
    " QToolTip {{ color: #2B2F3A; background: #FFFFFF; border: 1px solid #ccc; }}")


class Toolbar(QWidget):
    COLS = 2
    BTN = 26   # toolbar button height (icons keep this size)
    BTN_W = 22  # toolbar button width: narrow, so the two columns sit close

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
        self._drag = None
        self.setStyleSheet(PANEL_STYLE.format(cls="Toolbar", r=10))
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        root = QVBoxLayout(self)
        root.setContentsMargins(1, 3, 1, 4)
        root.setSpacing(3)

        def grid_of(widgets, cols=self.COLS, spacing=0):
            g = QGridLayout()
            g.setHorizontalSpacing(spacing)
            g.setVerticalSpacing(spacing)
            for i, w in enumerate(widgets):
                g.addWidget(w, i // cols, i % cols,
                            alignment=Qt.AlignmentFlag.AlignHCenter)
            root.addLayout(g)

        root.addWidget(_grip("• •"))

        # --- help + done (the mode is chosen from the launcher before drawing,
        #     so the toolbar carries no frozen/live switch)
        self.help_btn = FlatBtn("help", "Keyboard shortcuts  [?]")
        self.help_btn.clicked.connect(canvas.toggle_help)
        done = QToolButton()
        done.setText("✓")
        done.setToolTip("Done — close canvas")
        done.setFixedSize(self.BTN_W, self.BTN)
        done.setCursor(Qt.CursorShape.PointingHandCursor)
        done.setStyleSheet(
            "QToolButton { color: white; font-size: 17px; font-weight: bold; border: none;"
            " border-radius: 8px; background: qlineargradient(x1:0,y1:0,x2:1,y2:1,"
            " stop:0 #00E676, stop:1 #00B8D4); }"
            " QToolButton:hover { background: qlineargradient(x1:0,y1:0,x2:1,y2:1,"
            " stop:0 #33FF99, stop:1 #18D8F0); }")
        done.clicked.connect(canvas.finish)
        grid_of([self.help_btn, done])
        _separator(root)

        # --- pen sizes (dots shown in the current color)
        self.size_group = QButtonGroup(self)
        self.size_btns = []
        for s in PEN_SIZES:
            b = SizeBtn(s)
            b.clicked.connect(lambda _, v=s: canvas.set_pen_size(v))
            self.size_group.addButton(b)
            self.size_btns.append(b)
            if s == canvas.pen_size:
                b.setChecked(True)
        grid_of(self.size_btns, cols=3, spacing=0)
        _separator(root)

        # --- colors live in a pop-out panel; the toolbar keeps one button
        #     showing the current color
        self.color_drop = ColorDropBtn(self.COLS * self.BTN_W)
        self.color_drop.clicked.connect(self.toggle_colors)
        root.addWidget(self.color_drop, alignment=Qt.AlignmentFlag.AlignHCenter)
        _separator(root)

        self.color_panel = ColorPanel(canvas)
        proot = QVBoxLayout(self.color_panel)
        proot.setContentsMargins(6, 6, 6, 6)
        proot.setSpacing(4)

        def panel_grid(widgets):
            g = QGridLayout()
            g.setHorizontalSpacing(0)
            g.setVerticalSpacing(0)
            for i, w in enumerate(widgets):
                g.addWidget(w, i // 4, i % 4, alignment=Qt.AlignmentFlag.AlignHCenter)
            proot.addLayout(g)

        # vivid pen colors + custom, then neon highlighters
        self.color_group = QButtonGroup(self)
        self.color_btns = []
        opaque = []
        for co in OPAQUE_COLORS:
            b = ColorBtn(co, f"Pen color {co.name().upper()}")
            b.clicked.connect(lambda _, col=co: canvas.set_color(col))
            self.color_group.addButton(b)
            self.color_btns.append(b)
            opaque.append(b)
        self.custom_btn = ColorBtn(None, "Custom color…", custom=True)
        self.custom_btn.clicked.connect(self.pick_custom)
        self.color_group.addButton(self.custom_btn)
        opaque.append(self.custom_btn)
        opaque[0].setChecked(True)
        panel_grid(opaque)
        _separator(proot)

        hl = []
        for ct in TRANSPARENT_COLORS:
            b = ColorBtn(ct, "Highlighter (translucent)")
            b.clicked.connect(lambda _, col=ct: canvas.set_color(col))
            self.color_group.addButton(b)
            self.color_btns.append(b)
            hl.append(b)
        panel_grid(hl)
        # picking any swatch closes the panel (custom opens its dialog first)
        for b in self.color_btns:
            b.clicked.connect(self.hide_colors)
        self.color_panel.adjustSize()

        # --- tools (tooltips show the single-key shortcut)
        self.tool_group = QButtonGroup(self)
        self.tool_group.setExclusive(True)
        specs = [
            (Tool.PEN, "pen", "Freehand pen  [P]"),
            (Tool.LINE, "line", "Line  [L]  (Shift: 45° steps)"),
            (Tool.PATH, "path", "Polyline  [U]  (click to add points, double/right-click to finish, ESC to cancel, Shift: 45°)"),
            (Tool.HLINE, "hline", "Horizontal line across screen  [-]  (Shift+click = vertical)"),
            (Tool.ARROW, "arrow", "Arrow  [A]  (Shift: 45° steps)"),
            (Tool.DARROW, "darrow", "Double arrow  [D]  (Shift: 45° steps)"),
            (Tool.RECT, "rect", "Rectangle  [R]  (Shift: square)"),
            (Tool.ELLIPSE, "ellipse", "Ellipse  [E]  (Shift: circle)"),
            (Tool.TEXT, "text", "Text  [T]  (click to move, Enter to place, ESC to cancel)"),
            (Tool.RECT_F, "rect_f", "Filled rectangle  (Shift: square)"),
            (Tool.ELLIPSE_F, "ellipse_f", "Filled ellipse  (Shift: circle)"),
            (Tool.NUMBER, "number", "Step number stamp  [N]  (right-click resets counter)"),
            (Tool.CHECK, "check", "Green check mark  [V]"),
            (Tool.CROSS, "cross", "Red cross mark"),
            (Tool.ERASER, "eraser", "Eraser  [X]"),
            (Tool.SPOTLIGHT, "spotlight", "Spotlight  [S]  (highlight cursor area)"),
            (Tool.LASER, "laser", "Laser pointer  [O]  (fades when idle)"),
            (Tool.ZOOM, "zoom", "Zoom / color picker  [Z]  (wheel to zoom, drag to pan, Shift+click copies hex)"),
            (Tool.AREA, "area", "Select area for copy/save  [Q]  (click to reset)"),
            (Tool.MOSAIC, "mosaic", "Mosaic  [M]  — drag over private info to pixelate it (frozen mode)"),
        ]
        self.tool_btns = {}
        for tool, icon, tip in specs:
            b = FlatBtn(icon, tip, checkable=True)
            b.clicked.connect(lambda _, t=tool: canvas.set_tool(t))
            self.tool_group.addButton(b)
            self.tool_btns[tool] = b

        self.undo_btn = FlatBtn("undo", "Undo (Cmd+Z)")
        self.undo_btn.clicked.connect(canvas.undo)
        self.redo_btn = FlatBtn("redo", "Redo (Cmd+Shift+Z)")
        self.redo_btn.clicked.connect(canvas.redo)
        clear_btn = FlatBtn("clear", "Clear all  [Delete]")
        clear_btn.clicked.connect(canvas.clear_all)

        # Presentation toggles
        self.fade_btn = FlatBtn("fade", "Fading ink  [F]  — pen & shapes vanish after a few seconds")
        self.fade_btn.clicked.connect(canvas.toggle_fade)
        self.board_btn = FlatBtn("board", "Board  [W] white  [K] black  [G] grid — click to cycle")
        self.board_btn.clicked.connect(canvas.cycle_board)
        self.timer_btn = FlatBtn("timer", "")
        self.timer_btn.clicked.connect(canvas.toggle_countdown)
        self.timer_btn.on_wheel = canvas.adjust_countdown
        self.update_timer_tip(canvas.countdown_minutes)

        # Drawing
        grid_of([self.tool_btns[t] for t, _, _ in specs[:15]])
        _separator(root)
        # Editing
        grid_of([self.undo_btn, self.redo_btn, clear_btn])
        _separator(root)
        # Presentation
        grid_of([self.tool_btns[Tool.SPOTLIGHT], self.tool_btns[Tool.LASER],
                 self.tool_btns[Tool.ZOOM],
                 self.fade_btn, self.board_btn, self.timer_btn])
        _separator(root)
        # Capture / output
        self.pause_btn = FlatBtn("pause", "Pause: hide canvas, keep annotations (resume via the strip or F6)")
        self.pause_btn.clicked.connect(canvas.pause)
        action_btns = [self.tool_btns[Tool.AREA], self.tool_btns[Tool.MOSAIC]]
        for icon, tip, fn in [
            ("copy", "Copy screen/area to clipboard  [Cmd+C]", canvas.copy_clip),
            ("save", "Save screen/area as image  [Cmd+S]", canvas.save_file),
            ("quicksave", "Quick-save to Desktop (timestamped, no dialog)", canvas.quick_save),
        ]:
            b = FlatBtn(icon, tip)
            b.clicked.connect(fn)
            action_btns.append(b)
        action_btns.append(self.pause_btn)
        grid_of(action_btns)

        for b in self.findChildren(FlatBtn):
            b.setFixedSize(self.BTN_W, self.BTN)
        for b in self.size_btns:          # 3 per row must fit in two button widths
            b.setFixedSize(14, 22)

        self.tool_btns[Tool.PEN].setChecked(True)
        self.on_color_changed(canvas.color)
        self.adjustSize()

    # ---- color feedback: pen icon, filled shapes and size dots follow the color
    def on_color_changed(self, c: QColor):
        self.color_drop.set_color(c)
        solid = QColor(c)
        solid.setAlpha(255)
        for b in self.size_btns:
            b.dot_color = solid
            b.update()
        for t in (Tool.PEN, Tool.RECT_F, Tool.ELLIPSE_F, Tool.NUMBER):
            self.tool_btns[t].tint = solid
            self.tool_btns[t].update()

    # ---- keep the toolbar in step with keyboard shortcuts
    def sync_tool(self, tool):
        if tool in self.tool_btns:
            self.tool_btns[tool].setChecked(True)

    def sync_color(self, c: QColor):
        for b in self.color_btns:
            if b.color is not None and b.color.rgba() == c.rgba():
                b.setChecked(True)
                return

    def sync_size(self, s: int):
        for b in self.size_btns:
            if b.size_px == s:
                b.setChecked(True)

    def sync_toggles(self):
        c = self.canvas
        self.fade_btn.highlight = c.fade_mode
        self.board_btn.highlight = c.board is not None
        self.timer_btn.highlight = c.countdown_end is not None
        for b in (self.fade_btn, self.board_btn, self.timer_btn):
            b.update()

    # ---- color panel (pops out beside the toolbar, next to the color button)
    def toggle_colors(self):
        if self.color_panel.isVisible():
            self.hide_colors()
        else:
            self.show_colors()

    def show_colors(self):
        panel, cv = self.color_panel, self.canvas
        btn = self.color_drop.mapTo(cv, QPoint(0, 0))
        x = self.x() + self.width() + 6
        if x + panel.width() > cv.width():          # no room on the right: open left
            x = self.x() - panel.width() - 6
        y = btn.y() + (self.color_drop.height() - panel.height()) // 2
        y = max(0, min(y, cv.height() - panel.height()))
        panel.move(max(0, x), y)
        panel.show()
        panel.raise_()
        self.color_drop.open = True
        self.color_drop.update()

    def hide_colors(self):
        if self.color_panel.isVisible():
            self.color_panel.hide()
        self.color_drop.open = False
        self.color_drop.update()

    def update_timer_tip(self, minutes: int):
        self.timer_btn.setToolTip(
            f"Countdown timer: {minutes} min — click to start/stop, scroll to change minutes")

    def pick_custom(self):
        from PyQt6.QtWidgets import QColorDialog
        prev = self.custom_btn.color
        if prev is not None:
            self.canvas.set_color(prev)
        dlg = QColorDialog(prev or QColor("#FF1744"), self.canvas)
        dlg.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog, True)
        dlg.setOption(QColorDialog.ColorDialogOption.ShowAlphaChannel, True)
        dlg.setWindowTitle("Custom color")
        dlg.colorSelected.connect(self._apply_custom)
        if prev is None:
            # cancelled before ever picking: fall back to the first swatch
            dlg.rejected.connect(lambda: (self.color_btns[0].setChecked(True),
                                          self.canvas.set_color(OPAQUE_COLORS[0])))
        self._color_dlg = dlg
        dlg.show()
        join_active_space(dlg)
        dlg.raise_()
        dlg.activateWindow()

    def _apply_custom(self, c: QColor):
        if not c.isValid():
            return
        self.custom_btn.color = QColor(c)
        self.custom_btn.setToolTip(f"Custom color {c.name().upper()} (click to change)")
        self.custom_btn.setChecked(True)
        self.custom_btn.update()
        self.canvas.set_color(QColor(c))

    def set_mode_indicator(self, live: bool):
        pass   # the toolbar no longer shows mode buttons

    def set_live_mode(self, live: bool):
        for t in LIVE_DISABLED_TOOLS:
            self.tool_btns[t].setEnabled(not live)
            tip = self.tool_btns[t].toolTip()
            base = tip.split(" (")[0]
            self.tool_btns[t].setToolTip(base + (" (unavailable in live mode)" if live else ""))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.hide_colors()
            self._drag = e.position().toPoint()

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            new = self.pos() + e.position().toPoint() - self._drag
            new.setX(max(0, min(new.x(), self.canvas.width() - self.width())))
            new.setY(max(0, min(new.y(), self.canvas.height() - self.height())))
            self.move(new)

    def mouseReleaseEvent(self, e):
        self._drag = None


# ---------------------------------------------------------------- canvas

class Canvas(QWidget):
    def __init__(self, launcher):
        # No drop shadow: macOS derives a window's shadow from its opaque
        # pixels and does not recompute it when content moves. On the
        # translucent live canvas the toolbar is the only opaque content,
        # so dragging the toolbar left a toolbar-shaped ghost behind.
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.launcher = launcher
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self.live = False
        self._screen = None
        self.screenshot: QPixmap | None = None
        self.annot: QPixmap | None = None
        self.undo_stack: list[QPixmap] = []
        self.redo_stack: list[QPixmap] = []

        self.tool = Tool.PEN
        self.last_draw_tool = Tool.PEN
        self.color = OPAQUE_COLORS[0]
        self.pen_size = PEN_SIZES[1]

        self.drawing = False
        self.start_pt = QPointF()
        self.cur_pt = QPointF()
        self.path_pts: list[QPointF] = []

        self.area: QRect | None = None
        self._suppress_overlays = False
        self.text_edit: InlineText | None = None
        self.cursor_pos = QPointF(-100, -100)

        self.zoom = 1.0
        self.zoom_off = QPointF(0, 0)
        self.panning = False
        self.pan_anchor = QPointF()

        # --- extended tool state ---
        self.step_counter = 1
        self.path_vertices: list[QPointF] = []   # in-progress polyline vertices
        self.laser_pos: QPointF | None = None
        self.laser_timer = QTimer(self)
        self.laser_timer.setInterval(1500)  # fade after 1.5 s idle
        self.laser_timer.timeout.connect(self._clear_laser)
        self.flash_text: str | None = None
        self.flash_timer = QTimer(self)
        self.flash_timer.setSingleShot(True)
        self.flash_timer.timeout.connect(self._clear_flash)

        # --- borrowed from ZoomIt / gInk / Presentify
        self.board = None               # None | "white" | "black" | "grid"
        self.fade_mode = False          # fading ink
        self.fading: list = []          # [QPicture, t_release]
        self.fade_timer = QTimer(self)
        self.fade_timer.setInterval(33)
        self.fade_timer.timeout.connect(self._fade_tick)
        self.countdown_minutes = 5
        self.countdown_end: float | None = None
        self.countdown_timer = QTimer(self)
        self.countdown_timer.setInterval(250)
        self.countdown_timer.timeout.connect(self._countdown_tick)
        self.show_help = False

        self.toolbar = Toolbar(self)
        for seq, fn in ((QKeySequence.StandardKey.Copy, self.copy_clip),
                        (QKeySequence.StandardKey.Save, self.save_file)):
            sc_ = QShortcut(seq, self, fn)
            # only when the canvas itself has focus, so Cmd+C still copies
            # text inside an open text box
            sc_.setContext(Qt.ShortcutContext.WidgetShortcut)
        QShortcut(QKeySequence.StandardKey.Undo, self, self.undo)
        QShortcut(QKeySequence.StandardKey.Redo, self, self.redo)

    def begin(self, live: bool = False):
        self.live = live
        # Multi-monitor: the canvas opens on the screen under the cursor.
        # With macOS "Displays have separate Spaces" (default), one window
        # cannot span displays, so we target a single screen per session.
        screen = (QGuiApplication.screenAt(QCursor.pos())
                  or QGuiApplication.primaryScreen())
        self._screen = screen
        geo = screen.geometry()
        dpr = screen.devicePixelRatio()

        if live:
            self.screenshot = None
            self.annot = QPixmap(int(geo.width() * dpr), int(geo.height() * dpr))
            self.annot.setDevicePixelRatio(dpr)
        else:
            # Frozen mode needs Screen Recording permission. When it is
            # missing, macOS screen capture does not fail — it silently
            # returns only the desktop wallpaper, so the user's windows
            # disappear and the frozen page looks blank/screensaver-like.
            # Preflight the permission and bail out with clear guidance
            # instead of freezing a wallpaper-only capture.
            if HAS_SCREEN_CAPTURE_API and not CGPreflightScreenCaptureAccess():
                CGRequestScreenCaptureAccess()  # prompt + register app in the list
                self.launcher.show_error(
                    "ScreenChalk needs Screen Recording permission to freeze the "
                    "screen.\n\nWithout it, macOS captures only the desktop "
                    "wallpaper and your windows disappear. Enable it in System "
                    "Settings -> Privacy & Security -> Screen Recording, then "
                    "quit and reopen ScreenChalk.")
                return
            # Make sure any overlay from a previous session is fully gone
            # before grabbing, otherwise its annotations can get baked
            # into this screenshot (the compositor needs a moment to
            # redraw after a translucent overlay window is hidden).
            self.hide()
            QApplication.processEvents()
            import time
            time.sleep(0.15)
            self.screenshot = screen.grabWindow(0)
            if self.screenshot.isNull() or self.screenshot.width() == 0:
                self.launcher.show_error("Screen capture failed. Grant permission in System Settings -> Privacy & Security -> Screen Recording, then restart.")
                return
            self.annot = QPixmap(self.screenshot.size())
            self.annot.setDevicePixelRatio(self.screenshot.devicePixelRatio())
        self.annot.fill(Qt.GlobalColor.transparent)
        
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.update_history_buttons()
        
        self.area = None
        self.zoom, self.zoom_off = 1.0, QPointF(0, 0)
        self.step_counter = 1  # reset step numbering
        self.path_vertices.clear()
        
        self.toolbar.set_live_mode(live)
        self.toolbar.set_mode_indicator(live)
        if live and self.tool in LIVE_DISABLED_TOOLS:
            self.set_tool(Tool.PEN)
            self.toolbar.tool_btns[Tool.PEN].setChecked(True)
            
        self.setGeometry(geo)
        self.toolbar.move(12, (geo.height() - self.toolbar.height()) // 2)
        self.show()
        join_active_space(self)
        self.raise_()
        self.activateWindow()

    def finish(self):
        self.toolbar.hide_colors()
        if self.text_edit:
            self.text_edit.deleteLater()
            self.text_edit = None
        # Show the launcher BEFORE hiding the canvas so the app never has
        # zero visible windows; otherwise macOS hands focus to another
        # app's window and may switch Spaces to reach it.
        self.launcher.show_idle()
        self.hide()

    def pause(self):
        self.toolbar.hide_colors()
        if self.text_edit:
            self.text_edit.commit()
        if self.path_vertices:
            self.finish_path()
        self.launcher.show_paused()  # before hide(): see finish()
        self.hide()

    def resume(self):
        self.show()
        join_active_space(self)
        self.raise_()
        self.activateWindow()

    def on_mode_btn(self, live: bool):
        if live == self.live:
            self.finish()
        else:
            self.finish()
            self.launcher.start_mode(live)

    def set_tool(self, tool: Tool):
        if self.text_edit:
            self.text_edit.commit()
        if self.tool == Tool.PATH and tool != Tool.PATH:
            self.finish_path()   # commit in-progress polyline when switching tools
        self.tool = tool
        if tool not in (Tool.ZOOM, Tool.AREA, Tool.SPOTLIGHT, Tool.LASER, Tool.NUMBER,
                        Tool.MOSAIC):
            self.last_draw_tool = tool
        if tool != Tool.ZOOM and self.zoom != 1.0:
            self.zoom, self.zoom_off = 1.0, QPointF(0, 0)
        self.update()

    def set_color(self, c: QColor):
        self.color = c
        if hasattr(self, 'toolbar'):
            self.toolbar.on_color_changed(c)

    def set_pen_size(self, s: int):
        self.pen_size = s
        self.update()

    def w2i(self, p: QPointF) -> QPointF:
        return QPointF((p.x() - self.zoom_off.x()) / self.zoom,
                       (p.y() - self.zoom_off.y()) / self.zoom)

    def update_history_buttons(self):
        if hasattr(self, 'toolbar'):
            self.toolbar.undo_btn.setEnabled(bool(self.undo_stack))
            self.toolbar.redo_btn.setEnabled(bool(self.redo_stack))

    def push_undo(self):
        self.undo_stack.append(self.annot.copy())
        if len(self.undo_stack) > UNDO_LIMIT:
            self.undo_stack.pop(0)
        self.redo_stack.clear()
        self.update_history_buttons()

    def undo(self):
        if self.undo_stack:
            self.redo_stack.append(self.annot.copy())
            if len(self.redo_stack) > UNDO_LIMIT:
                self.redo_stack.pop(0)
            self.annot = self.undo_stack.pop()
            self.update()
            self.update_history_buttons()

    def redo(self):
        if self.redo_stack:
            self.undo_stack.append(self.annot.copy())
            if len(self.undo_stack) > UNDO_LIMIT:
                self.undo_stack.pop(0)
            self.annot = self.redo_stack.pop()
            self.update()
            self.update_history_buttons()

    def clear_all(self):
        self.fading.clear()
        self.push_undo()
        self.annot.fill(Qt.GlobalColor.transparent)
        self.update()

    def composite(self) -> QPixmap:
        if self.live:
            if not has_capture_permission():
                # Grabbing now would pop the system permission dialog under
                # the full-screen canvas, where it can't be clicked, and
                # return only the wallpaper. Leave the canvas and explain.
                self.pause()
                self.launcher.set_permission_locked(True)
                self.launcher.show_error(
                    "Copying or saving in live mode needs Screen Recording "
                    "permission. Turn on ScreenChalk in System Settings -> "
                    "Privacy & Security -> Screen & System Audio Recording, "
                    "then quit and reopen ScreenChalk.")
                return None
            self.toolbar.hide_colors()
            self.toolbar.hide()
            self._suppress_overlays = True
            self.repaint()
            QApplication.processEvents()
            import time
            time.sleep(0.15)
            screen = self._screen or QGuiApplication.primaryScreen()
            out = screen.grabWindow(0)
            self._suppress_overlays = False
            self.toolbar.show()
            self.update()
            if out.isNull() or out.width() == 0:
                self.launcher.show_error("Exporting in live mode requires Screen Recording permission.")
                return QPixmap(1, 1)
        else:
            out = self.screenshot.copy()
            p = QPainter(out)
            self.draw_board(p)
            p.drawPixmap(0, 0, self.annot)
            p.end()
        if self.area and self.area.width() > 4 and self.area.height() > 4:
            dpr = out.devicePixelRatio()
            dev = QRect(int(self.area.x() * dpr), int(self.area.y() * dpr),
                        int(self.area.width() * dpr), int(self.area.height() * dpr))
            out = out.copy(dev)
            out.setDevicePixelRatio(dpr)
        return out

    def copy_clip(self):
        out = self.composite()
        if out is not None:
            QApplication.clipboard().setPixmap(out)

    def quick_save(self):
        """Save straight to Desktop with a timestamped name, no dialog."""
        import datetime
        import os
        desktop = os.path.join(os.path.expanduser("~"), "Desktop")
        if not os.path.isdir(desktop):
            desktop = os.path.expanduser("~")
        name = datetime.datetime.now().strftime("screenchalk_%Y%m%d_%H%M%S.png")
        path = os.path.join(desktop, name)
        out = self.composite()
        if out is None:
            return
        ok = out.save(path)
        self.flash(f"Saved: {name}" if ok else "Save failed")

    def flash(self, text: str, msec: int = 1800):
        """Show a transient message at the bottom of the canvas."""
        self.flash_text = text
        self.flash_timer.start(msec)
        self.update()

    def _clear_flash(self):
        self.flash_text = None
        self.update()

    def save_file(self):
        # The canvas overlay is full-screen, stays-on-top, and sits at
        # NSScreenSaverWindowLevel. A native save panel runs far below that
        # level, so it opens *behind* the overlay — which then swallows every
        # click, making the dialog look frozen. Hide the overlay while the
        # modal dialog is up, then restore it. composite() reads from the
        # stored screenshot/annot (frozen) or re-grabs the screen (live), so
        # it doesn't need the overlay visible.
        if self.live and not has_capture_permission():
            self.composite()     # explains, pauses, locks; no dialog first
            return
        self.hide()
        QApplication.processEvents()
        try:
            path, _ = QFileDialog.getSaveFileName(
                self, "Save image", "screenchalk.png", "PNG (*.png);;JPEG (*.jpg)")
        finally:
            self.show()
            join_active_space(self)
            self.raise_()
            self.activateWindow()
        if path:
            out = self.composite()
            if out is not None:
                out.save(path)

    def commit_text(self, pos: QPointF, text: str, font: QFont):
        self.push_undo()
        p = QPainter(self.annot)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QColor(self.color)
        p.setPen(QPen(c))
        p.setFont(font)
        fm_h = p.fontMetrics().ascent()
        p.drawText(QPointF(pos.x() + 3, pos.y() + fm_h / 2), text)
        p.end()
        self.update()

    def stamp(self, pos: QPointF, check: bool):
        self.push_undo()
        # Match the text tool's font height at the current pen size
        font = QFont()
        font.setPointSize(10 + self.pen_size * 2)
        font.setBold(True)
        s = QFontMetrics(font).height()
        p = QPainter(self.annot)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = max(3.0, s * 0.16)
        if check:
            pen = QPen(QColor(0, 160, 0), w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            path = QPainterPath(QPointF(pos.x() - s * 0.45, pos.y() + s * 0.02))
            path.lineTo(QPointF(pos.x() - s * 0.12, pos.y() + s * 0.38))
            path.lineTo(QPointF(pos.x() + s * 0.5, pos.y() - s * 0.42))
            p.drawPath(path)
        else:
            pen = QPen(QColor(210, 0, 0), w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            d = s * 0.42
            p.drawLine(QPointF(pos.x() - d, pos.y() - d), QPointF(pos.x() + d, pos.y() + d))
            p.drawLine(QPointF(pos.x() - d, pos.y() + d), QPointF(pos.x() + d, pos.y() - d))
        p.end()
        self.update()

    def zoom_at(self, widget_pt: QPointF, new_zoom: float):
        new_zoom = max(1.0, min(8.0, new_zoom))
        img_pt = self.w2i(widget_pt)
        self.zoom = new_zoom
        if new_zoom == 1.0:
            self.zoom_off = QPointF(0, 0)
        else:
            self.zoom_off = QPointF(widget_pt.x() - img_pt.x() * new_zoom, widget_pt.y() - img_pt.y() * new_zoom)
        self.update()

    def wheelEvent(self, e):
        mods = e.modifiers()
        if mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier):
            dy = e.angleDelta().y()
            if dy:
                self.step_pen_size(1 if dy > 0 else -1)
            return
        if self.tool == Tool.ZOOM:
            factor = 1.2 if e.angleDelta().y() > 0 else 1 / 1.2
            self.zoom_at(e.position(), self.zoom * factor)
        else:
            super().wheelEvent(e)

    def pixel_hex(self, img_pt: QPointF) -> str:
        if not self.screenshot: return "#------"
        comp = self.screenshot.toImage()
        dpr = self.screenshot.devicePixelRatio()
        x = int(img_pt.x() * dpr)
        y = int(img_pt.y() * dpr)
        if 0 <= x < comp.width() and 0 <= y < comp.height():
            c = comp.pixelColor(x, y)
            a = self.annot.toImage().pixelColor(x, y)
            if a.alpha() > 0:
                af = a.alphaF()
                c = QColor(round(a.red() * af + c.red() * (1 - af)),
                           round(a.green() * af + c.green() * (1 - af)),
                           round(a.blue() * af + c.blue() * (1 - af)))
            return c.name().upper()
        return "#------"

    def mousePressEvent(self, e):
        pos = e.position()

        # A click outside the open color panel just closes it
        if self.toolbar.color_panel.isVisible():
            self.toolbar.hide_colors()
            return

        # Polyline: right-click finishes
        if e.button() == Qt.MouseButton.RightButton and self.tool == Tool.PATH:
            self.finish_path()
            return

        # Step number: right-click resets the counter
        if e.button() == Qt.MouseButton.RightButton and self.tool == Tool.NUMBER:
            self.step_counter = 1
            self.update()
            return

        if e.button() != Qt.MouseButton.LeftButton:
            return

        if self.tool == Tool.ZOOM:
            if shift_down():
                QApplication.clipboard().setText(self.pixel_hex(self.w2i(pos)))
            else:
                self.panning = True
                self.pan_anchor = pos
            return

        ipos = self.w2i(pos)

        if self.tool == Tool.TEXT:
            if self.text_edit:
                # Before Enter: clicking elsewhere moves the text box
                self.text_edit.anchor = ipos
                fm_h = self.text_edit.fontMetrics().height()
                self.text_edit.move(int(ipos.x()), int(ipos.y() - fm_h / 2))
                self.text_edit.setFocus()
                return
            font = QFont()
            font.setPointSize(10 + self.pen_size * 2)
            font.setBold(True)
            self.text_edit = InlineText(self, ipos, self.color, font)
            return

        if self.tool == Tool.CHECK:
            self.stamp(ipos, check=True)
            return
        if self.tool == Tool.CROSS:
            self.stamp(ipos, check=False)
            return
            
        # Polyline: left click appends a vertex
        if self.tool == Tool.PATH:
            if self.path_vertices and shift_down():
                ipos = constrain_45(self.path_vertices[-1], ipos)
            self.path_vertices.append(ipos)
            self.update()
            return

        # H/V line: one click drops a full-span line (Shift = vertical)
        if self.tool == Tool.HLINE:
            self.push_undo()
            p = QPainter(self.annot)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            pen = QPen(QColor(self.color), self.pen_size, Qt.PenStyle.SolidLine,
                       Qt.PenCapStyle.FlatCap)
            p.setPen(pen)
            if shift_down():
                p.drawLine(QPointF(ipos.x(), 0), QPointF(ipos.x(), self.height()))
            else:
                p.drawLine(QPointF(0, ipos.y()), QPointF(self.width(), ipos.y()))
            p.end()
            self.update()
            return

        # Step number: left click stamps the next number
        if self.tool == Tool.NUMBER:
            self.push_undo()
            p = QPainter(self.annot)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            radius = 15 + self.pen_size * 2
            num_color = QColor(self.color)
            num_color.setAlpha(255)   # numbers always opaque; alpha digits look washed out
            # circle background
            p.setBrush(QBrush(QColor(255, 255, 255, 200)))
            p.setPen(QPen(num_color, 2))
            p.drawEllipse(QPointF(ipos.x(), ipos.y()), radius, radius)
            # digit
            p.setPen(QPen(num_color))
            font = QFont()
            font.setBold(True)
            font.setPointSize(12 + self.pen_size)
            p.setFont(font)
            fm = p.fontMetrics()
            text = str(self.step_counter)
            # center the digit
            p.drawText(QPointF(ipos.x() - fm.horizontalAdvance(text)/2, ipos.y() + fm.height()/3), text)
            p.end()
            self.step_counter += 1
            self.update()
            return

        self.drawing = True
        self.start_pt = ipos
        self.cur_pt = ipos
        self.path_pts = [ipos]
        if self.tool == Tool.ERASER:
            self.push_undo()
            self.erase_to(ipos, first=True)

    def mouseMoveEvent(self, e):
        pos = e.position()
        self.cursor_pos = pos

        # Laser: update position and restart the fade timer
        if self.tool == Tool.LASER:
            self.laser_pos = pos
            self.laser_timer.start()
            self.update()
            return

        if self.tool == Tool.ZOOM and self.panning:
            self.zoom_off += pos - self.pan_anchor
            self.pan_anchor = pos
            self.update()
            return

        if self.drawing:
            ipos = self.w2i(pos)
            self.cur_pt = ipos
            if self.tool == Tool.PEN:
                self.path_pts.append(ipos)
            elif self.tool == Tool.ERASER:
                self.erase_to(ipos)
                self.path_pts = [ipos]
        if self.drawing or self.tool in (Tool.ERASER, Tool.ZOOM, Tool.SPOTLIGHT, Tool.HLINE) \
                or (self.tool == Tool.PATH and self.path_vertices):
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if self.tool == Tool.ZOOM:
            self.panning = False
            return
        if not self.drawing:
            return
        self.drawing = False
        ipos = self.w2i(e.position())

        if self.tool == Tool.AREA:
            r = QRectF(self.start_pt, constrain_square(self.start_pt, ipos) if shift_down() else ipos).normalized().toRect()
            self.area = r if (r.width() > 4 and r.height() > 4) else None
            self.update()
            return
        if self.tool == Tool.ERASER:
            self.update()
            return
        if self.tool == Tool.MOSAIC:
            end = constrain_square(self.start_pt, ipos) if shift_down() else ipos
            self.pixelate(QRectF(self.start_pt, end).normalized())
            return
        if self.fade_mode and self.tool in FADE_TOOLS:
            pic = QPicture()
            p = QPainter(pic)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            self.draw_shape(p, final=True)
            p.end()
            self.fading.append([pic, time.monotonic()])
            self.fade_timer.start()
            self.update()
            return

        self.push_undo()
        p = QPainter(self.annot)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.draw_shape(p, final=True)
        p.end()
        self.update()

    def mouseDoubleClickEvent(self, e):
        if self.tool == Tool.PATH and e.button() == Qt.MouseButton.LeftButton:
            if (len(self.path_vertices) >= 2 and
                    (self.path_vertices[-1] - self.path_vertices[-2]).manhattanLength() < 4):
                self.path_vertices.pop()
            self.finish_path()
        else:
            super().mouseDoubleClickEvent(e)

    def finish_path(self):
        """Commit the in-progress polyline (needs >= 2 points) as one stroke."""
        if len(self.path_vertices) >= 2:
            self.push_undo()
            p = QPainter(self.annot)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            pen = QPen(QColor(self.color), self.pen_size, Qt.PenStyle.SolidLine,
                       Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            path = QPainterPath(self.path_vertices[0])
            for q in self.path_vertices[1:]:
                path.lineTo(q)
            p.drawPath(path)
            p.end()
        self.path_vertices.clear()
        self.update()

    def _clear_laser(self):
        self.laser_pos = None
        self.update()

    def erase_to(self, pt: QPointF, first=False):
        p = QPainter(self.annot)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        w = self.pen_size * 3
        pen = QPen(Qt.GlobalColor.black, w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        prev = self.path_pts[-1] if (self.path_pts and not first) else pt
        p.drawLine(prev, pt)
        p.end()

    def current_end(self) -> QPointF:
        if self.tool in (Tool.LINE, Tool.ARROW, Tool.DARROW) and shift_down():
            return constrain_45(self.start_pt, self.cur_pt)
        if self.tool in (Tool.RECT, Tool.RECT_F, Tool.ELLIPSE, Tool.ELLIPSE_F) and shift_down():
            return constrain_square(self.start_pt, self.cur_pt)
        return self.cur_pt

    def draw_shape(self, p: QPainter, final: bool):
        c = QColor(self.color)
        pen = QPen(c, self.pen_size, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        end = self.current_end()

        if self.tool == Tool.PEN:
            if len(self.path_pts) == 1:
                p.drawPoint(self.path_pts[0])
            else:
                path = QPainterPath(self.path_pts[0])
                for q in self.path_pts[1:]:
                    path.lineTo(q)
                p.drawPath(path)
        elif self.tool == Tool.LINE:
            p.drawLine(self.start_pt, end)
        elif self.tool in (Tool.ARROW, Tool.DARROW):
            self.draw_arrow(p, self.start_pt, end, c, both=(self.tool == Tool.DARROW))
        elif self.tool in (Tool.RECT, Tool.RECT_F):
            r = QRectF(self.start_pt, end).normalized()
            if self.tool == Tool.RECT_F:
                p.setBrush(QBrush(c))
                p.setPen(Qt.PenStyle.NoPen)
            p.drawRect(r)
        elif self.tool in (Tool.ELLIPSE, Tool.ELLIPSE_F):
            r = QRectF(self.start_pt, end).normalized()
            if self.tool == Tool.ELLIPSE_F:
                p.setBrush(QBrush(c))
                p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(r)

    def draw_arrow(self, p: QPainter, a: QPointF, b: QPointF, c: QColor, both: bool):
        d = b - a
        if math.hypot(d.x(), d.y()) < 1e-6:
            return
        head = self.pen_size * 3 + 8

        def shaft_end(tip: QPointF, tail: QPointF) -> QPointF:
            ang = math.atan2(tip.y() - tail.y(), tip.x() - tail.x())
            return QPointF(tip.x() - head * 0.7 * math.cos(ang), tip.y() - head * 0.7 * math.sin(ang))

        a_shaft = shaft_end(a, b) if both else a
        b_shaft = shaft_end(b, a)
        p.drawLine(a_shaft, b_shaft)
        p.setBrush(QBrush(c))
        p.setPen(Qt.PenStyle.NoPen)
        for tip, tail, on in ((b, a, True), (a, b, both)):
            if not on:
                continue
            ang = math.atan2(tip.y() - tail.y(), tip.x() - tail.x())
            left = ang + math.radians(152)
            right = ang - math.radians(152)
            poly = QPolygonF([
                tip,
                QPointF(tip.x() + head * math.cos(left), tip.y() + head * math.sin(left)),
                QPointF(tip.x() + head * math.cos(right), tip.y() + head * math.sin(right)),
            ])
            p.drawPolygon(poly)
        pen = QPen(c, self.pen_size, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)

    def paintEvent(self, e):
        if not self.annot:
            return
        suppress = getattr(self, "_suppress_overlays", False)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        p.save()
        p.translate(self.zoom_off)
        p.scale(self.zoom, self.zoom)
        if self.screenshot:
            p.drawPixmap(0, 0, self.screenshot)
        self.draw_board(p)
        p.drawPixmap(0, 0, self.annot)

        if self.fading and not suppress:
            now = time.monotonic()
            for pic, t0 in self.fading:
                age = now - t0
                p.setOpacity(1.0 if age < FADE_HOLD
                             else max(0.0, 1 - (age - FADE_HOLD) / FADE_OUT))
                p.drawPicture(0, 0, pic)
            p.setOpacity(1.0)

        if self.drawing and self.tool == Tool.MOSAIC:
            end = constrain_square(self.start_pt, self.cur_pt) if shift_down() else self.cur_pt
            r = QRectF(self.start_pt, end).normalized()
            p.fillRect(r, QBrush(QColor(255, 255, 255, 90), Qt.BrushStyle.Dense5Pattern))
            self.draw_area_rect(p, r)
        
        if self.drawing and self.tool not in (Tool.ERASER, Tool.AREA, Tool.SPOTLIGHT, Tool.LASER,
                                              Tool.NUMBER, Tool.MOSAIC):
            self.draw_shape(p, final=False)

        # H/V line preview: translucent aiming line follows the cursor
        if self.tool == Tool.HLINE:
            gc = QColor(self.color)
            gc.setAlpha(min(gc.alpha(), 130))
            p.setPen(QPen(gc, self.pen_size, Qt.PenStyle.SolidLine,
                          Qt.PenCapStyle.FlatCap))
            cur = self.w2i(self.cursor_pos)
            if shift_down():
                p.drawLine(QPointF(cur.x(), 0), QPointF(cur.x(), self.height()))
            else:
                p.drawLine(QPointF(0, cur.y()), QPointF(self.width(), cur.y()))

        # Polyline preview: fixed segments + rubber band + vertex dots
        if self.tool == Tool.PATH and self.path_vertices:
            c = QColor(self.color)
            pen = QPen(c, self.pen_size, Qt.PenStyle.SolidLine,
                       Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            prev = QPainterPath(self.path_vertices[0])
            for q in self.path_vertices[1:]:
                prev.lineTo(q)
            cur = self.w2i(self.cursor_pos)
            if shift_down():
                cur = constrain_45(self.path_vertices[-1], cur)
            prev.lineTo(cur)
            p.drawPath(prev)
            p.setPen(QPen(QColor(40, 40, 40), 1))
            p.setBrush(QBrush(QColor(255, 255, 255)))
            for q in self.path_vertices:
                p.drawEllipse(q, 2.5, 2.5)
            p.setBrush(Qt.BrushStyle.NoBrush)
            
        if not suppress:
            if self.drawing and self.tool == Tool.AREA:
                end = constrain_square(self.start_pt, self.cur_pt) if shift_down() else self.cur_pt
                r = QRectF(self.start_pt, end).normalized()
                self.draw_area_rect(p, r)
            elif self.area:
                self.draw_area_rect(p, QRectF(self.area))
                
        p.restore()

        if suppress:
            p.end()
            return

        # Spotlight: translucent mask with an odd-even-fill hole (widget
        # coords). Clear composition is avoided: on a translucent window it
        # would punch through to the real desktop, not the frozen image.
        if self.tool == Tool.SPOTLIGHT and not self.live:
            radius = 100 + self.pen_size * 5
            mask = QPainterPath()
            mask.setFillRule(Qt.FillRule.OddEvenFill)
            mask.addRect(QRectF(self.rect()))
            mask.addEllipse(self.cursor_pos, radius, radius)
            p.fillPath(mask, QColor(0, 0, 0, 180))

        # Laser: drawn on top, never written to annot (widget coords)
        if self.tool == Tool.LASER and self.laser_pos:
            radius = 10 + self.pen_size * 2
            gradient = QRadialGradient(self.laser_pos, radius)
            gradient.setColorAt(0, QColor(255, 50, 50, 255))
            gradient.setColorAt(0.4, QColor(255, 0, 0, 150))
            gradient.setColorAt(1, QColor(255, 0, 0, 0))
            p.setBrush(QBrush(gradient))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(self.laser_pos, radius, radius)

        if self.tool == Tool.ERASER and self.zoom == 1.0:
            w = self.pen_size * 3
            p.setPen(QPen(QColor(80, 80, 80), 1, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(self.cursor_pos, w / 2, w / 2)

        self.draw_countdown(p)
        if self.show_help:
            self.draw_help(p)

        if self.flash_text:
            self.draw_info(p, f"  {self.flash_text}  ")
        elif self.tool == Tool.ZOOM:
            ipt = self.w2i(self.cursor_pos)
            info = (f"  {self.zoom:.1f}×   X:{int(ipt.x())} Y:{int(ipt.y())}  "
                    f"{self.pixel_hex(ipt)}   (Shift+click copies hex)  ")
            self.draw_info(p, info)

        if self.drawing and self.tool == Tool.AREA:
            r = QRectF(self.start_pt, self.cur_pt).normalized()
            self.draw_info(p, f"  {int(r.width())} × {int(r.height())}  @ ({int(r.x())}, {int(r.y())})  ")
        p.end()

    def draw_area_rect(self, p: QPainter, r: QRectF):
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255), 1.5 / self.zoom))
        p.drawRect(r)
        pen = QPen(QColor(20, 20, 20), 1.5 / self.zoom, Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.drawRect(r)

    def draw_info(self, p: QPainter, text: str):
        font = QFont()
        font.setPointSize(13)
        p.setFont(font)
        fm = p.fontMetrics()
        w = fm.horizontalAdvance(text) + 8
        h = fm.height() + 8
        x = (self.width() - w) / 2
        y = self.height() - h - 14
        p.setPen(Qt.PenStyle.NoPen)
        p.setPen(QPen(QColor(20, 24, 40, 40), 1))
        p.setBrush(QColor(255, 255, 255, 240))
        p.drawRoundedRect(QRectF(x, y, w, h), 8, 8)
        p.setPen(QColor("#2B2F3A"))
        p.drawText(QRectF(x, y, w, h), Qt.AlignmentFlag.AlignCenter, text)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape and self.toolbar.color_panel.isVisible():
            self.toolbar.hide_colors()
            return
        if e.key() == Qt.Key.Key_Escape and self.show_help:
            self.toggle_help()
            return
        if e.key() != Qt.Key.Key_Escape and self.handle_shortcut(e):
            return
        if e.key() == Qt.Key.Key_Escape:
            if self.tool == Tool.PATH and self.path_vertices:
                self.path_vertices.clear()   # abandon in-progress polyline
                self.update()
            elif self.zoom != 1.0:
                self.zoom_at(QPointF(self.width() / 2, self.height() / 2), 1.0)
            elif self.area:
                self.area = None
                self.update()
            else:
                self.finish()
        else:
            super().keyPressEvent(e)


    # ================================================================
    # Features borrowed from ZoomIt / gInk / Presentify
    # ================================================================

    COLOR_NAMES = ["Red", "Orange", "Yellow", "Green", "Blue", "Purple",
                   "Black", "Dark gray", "Gray", "Light gray", "White"]
    HL_NAMES = ["Yellow", "Green", "Cyan", "Blue", "Pink", "Orange", "Red", "Violet"]

    # ---- tool / color / size selection that keeps the toolbar in sync
    def select_tool(self, tool: Tool, label: str = ""):
        if self.live and tool in LIVE_DISABLED_TOOLS:
            self.flash("Needs frozen mode", 1200)
            return
        self.set_tool(tool)
        self.toolbar.sync_tool(tool)
        if label:
            self.flash(label, 900)

    def select_color(self, c: QColor, label: str):
        self.set_color(QColor(c))
        self.toolbar.sync_color(c)
        self.flash(label, 900)

    def step_pen_size(self, d: int):
        i = min(range(len(PEN_SIZES)), key=lambda k: abs(PEN_SIZES[k] - self.pen_size))
        i = max(0, min(len(PEN_SIZES) - 1, i + d))
        self.set_pen_size(PEN_SIZES[i])
        self.toolbar.sync_size(PEN_SIZES[i])
        self.flash(f"Pen size {PEN_SIZES[i]}px", 800)

    # ---- mosaic (ZoomIt blur pen / CleanShot pixelate)
    def pixelate(self, r: QRectF):
        if not self.screenshot or r.width() < 4 or r.height() < 4:
            self.update()
            return
        dpr = self.screenshot.devicePixelRatio()
        dev = QRect(int(r.x() * dpr), int(r.y() * dpr),
                    int(r.width() * dpr), int(r.height() * dpr))
        dev = dev.intersected(QRect(0, 0, self.screenshot.width(), self.screenshot.height()))
        if dev.width() < 2 or dev.height() < 2:
            return
        src = self.screenshot.toImage().copy(dev)
        src.setDevicePixelRatio(1)
        ann = self.annot.toImage().copy(dev)
        ann.setDevicePixelRatio(1)
        p = QPainter(src)
        p.drawImage(0, 0, ann)            # pixelate what the viewer sees
        p.end()
        block = max(6, int((6 + self.pen_size) * dpr))
        small = src.scaled(max(1, dev.width() // block), max(1, dev.height() // block),
                           Qt.AspectRatioMode.IgnoreAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
        big = small.scaled(dev.width(), dev.height(),
                           Qt.AspectRatioMode.IgnoreAspectRatio,
                           Qt.TransformationMode.FastTransformation)
        big.setDevicePixelRatio(dpr)
        self.push_undo()
        p = QPainter(self.annot)
        p.drawImage(QPointF(dev.x() / dpr, dev.y() / dpr), big)
        p.end()
        self.update()

    # ---- whiteboard / blackboard / grid (ZoomIt W / K)
    def draw_board(self, p: QPainter):
        if not self.board:
            return
        r = QRectF(0, 0, self.width(), self.height())
        if self.board == "black":
            p.fillRect(r, QColor("#16181D"))
            return
        p.fillRect(r, QColor("#FFFFFF") if self.board == "white" else QColor("#FCFCF8"))
        if self.board == "grid":
            step = 32
            for i, x in enumerate(range(0, int(r.width()) + 1, step)):
                p.setPen(QPen(QColor(0, 120, 255, 70 if i % 4 == 0 else 32), 1))
                p.drawLine(QPointF(x + 0.5, 0), QPointF(x + 0.5, r.height()))
            for i, y in enumerate(range(0, int(r.height()) + 1, step)):
                p.setPen(QPen(QColor(0, 120, 255, 70 if i % 4 == 0 else 32), 1))
                p.drawLine(QPointF(0, y + 0.5), QPointF(r.width(), y + 0.5))

    def set_board(self, board):
        self.board = board
        self.toolbar.sync_toggles()
        self.flash(BOARD_NAMES[board], 1000)
        self.update()

    def cycle_board(self):
        self.set_board(BOARDS[(BOARDS.index(self.board) + 1) % len(BOARDS)])

    def toggle_board(self, board):
        self.set_board(None if self.board == board else board)

    # ---- fading ink (gInk / Presentify)
    def toggle_fade(self):
        self.fade_mode = not self.fade_mode
        self.toolbar.sync_toggles()
        self.flash("Fading ink ON — strokes vanish after a few seconds"
                   if self.fade_mode else "Fading ink OFF", 1400)

    def _fade_tick(self):
        now = time.monotonic()
        self.fading = [f for f in self.fading if now - f[1] < FADE_HOLD + FADE_OUT]
        if not self.fading:
            self.fade_timer.stop()
        self.update()

    # ---- countdown timer (ZoomIt break timer)
    def toggle_countdown(self):
        if self.countdown_end is not None:
            self.countdown_end = None
            self.countdown_timer.stop()
            self.flash("Timer stopped", 900)
        else:
            self.countdown_end = time.monotonic() + self.countdown_minutes * 60
            self.countdown_timer.start()
        self.toolbar.sync_toggles()
        self.update()

    def adjust_countdown(self, steps: int):
        self.countdown_minutes = max(1, min(90, self.countdown_minutes + steps))
        self.toolbar.update_timer_tip(self.countdown_minutes)
        if self.countdown_end is not None:
            self.countdown_end = time.monotonic() + self.countdown_minutes * 60
        self.flash(f"Timer: {self.countdown_minutes} min", 900)

    def _countdown_tick(self):
        if self.countdown_end is None or time.monotonic() - self.countdown_end > 8:
            self.countdown_end = None
            self.countdown_timer.stop()
            self.toolbar.sync_toggles()
        self.update()

    def draw_countdown(self, p: QPainter):
        if self.countdown_end is None:
            return
        left = self.countdown_end - time.monotonic()
        font = QFont()
        font.setPixelSize(34)
        font.setBold(True)
        p.setFont(font)
        if left > 0:
            secs = int(math.ceil(left))
            text = f"{secs // 60:02d}:{secs % 60:02d}"
            bg = (QColor(255, 255, 255, 240) if left > 60 else
                  QColor(255, 109, 0, 235) if left > 10 else QColor(255, 23, 68, 240))
            p.setOpacity(1.0)
        else:
            text = "Time's up!"
            bg = QColor(255, 23, 68, 240)
            p.setOpacity(0.55 + 0.45 * abs(math.sin(time.monotonic() * 3)))
        fm = p.fontMetrics()
        w, h = fm.horizontalAdvance(text) + 44, fm.height() + 18
        r = QRectF((self.width() - w) / 2, 22, w, h)
        p.setPen(QPen(QColor(20, 24, 40, 45), 1))
        p.setBrush(bg)
        p.drawRoundedRect(r, h / 2, h / 2)
        p.setPen(QColor("#2B2F3A") if bg.red() == 255 and bg.green() == 255 else QColor("white"))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)
        p.setOpacity(1.0)

    # ---- shortcut cheat sheet
    HELP = [
        ("Draw", [("P", "Pen"), ("L", "Line"), ("U", "Polyline"), ("-", "Full-width line"),
                  ("A", "Arrow"), ("D", "Double arrow"), ("R", "Rectangle"),
                  ("E", "Ellipse"), ("T", "Text"), ("N", "Step number"),
                  ("V", "Check mark"), ("X", "Eraser")]),
        ("Present", [("S", "Spotlight"), ("O", "Laser pointer"), ("Z", "Zoom"),
                     ("F", "Fading ink on/off"), ("W", "Whiteboard"), ("K", "Blackboard"),
                     ("G", "Grid paper")]),
        ("Color & size", [("1 – 9, 0", "Pen colors"), ("H", "Next highlighter"),
                          ("[  ]", "Pen size −/+"), ("⌘ + scroll", "Pen size")]),
        ("Capture", [("Q", "Select area"), ("M", "Mosaic / pixelate"), ("⌘C", "Copy"),
                     ("⌘S", "Save")]),
        ("Edit", [("⌘Z / ⇧⌘Z", "Undo / redo"), ("Delete", "Clear all"),
                  ("Esc", "Close"), ("?", "This help"), ("F6", "Start / pause (global)")]),
    ]

    def toggle_help(self):
        self.show_help = not self.show_help
        self.update()

    def draw_help(self, p: QPainter):
        cols = [self.HELP[:2], self.HELP[2:]]
        kf, lf, hf = QFont(), QFont(), QFont()
        kf.setPixelSize(13); kf.setBold(True)
        lf.setPixelSize(13)
        hf.setPixelSize(12); hf.setBold(True); hf.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.2)
        row_h, key_w, lab_w, pad = 24, 96, 170, 28
        heights = [sum(30 + row_h * len(items) for _, items in col) for col in cols]
        W = pad * 2 + len(cols) * (key_w + lab_w) + 30
        H = pad * 2 + 34 + max(heights)
        x0, y0 = (self.width() - W) / 2, (self.height() - H) / 2
        p.setPen(QPen(QColor(20, 24, 40, 40), 1))
        p.setBrush(QColor(255, 255, 255, 246))
        p.drawRoundedRect(QRectF(x0, y0, W, H), 18, 18)
        tf = QFont(); tf.setPixelSize(18); tf.setBold(True)
        p.setFont(tf)
        p.setPen(QColor("#2B2F3A"))
        p.drawText(QRectF(x0 + pad, y0 + pad - 4, W, 26), "Keyboard shortcuts")
        p.setFont(lf)
        p.setPen(QColor(20, 24, 40, 120))
        p.drawText(QRectF(x0, y0 + pad - 4, W - pad, 26),
                   Qt.AlignmentFlag.AlignRight, "Esc or ? to close")
        for ci, col in enumerate(cols):
            x = x0 + pad + ci * (key_w + lab_w + 30)
            y = y0 + pad + 34
            for title, items in col:
                p.setFont(hf)
                p.setPen(QColor("#7C4DFF"))
                p.drawText(QRectF(x, y, key_w + lab_w, 22), title.upper())
                y += 30
                for k, label in items:
                    p.setFont(kf)
                    kw = p.fontMetrics().horizontalAdvance(k) + 16
                    kr = QRectF(x, y, max(26, kw), 20)
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor(124, 77, 255, 28))
                    p.drawRoundedRect(kr, 5, 5)
                    p.setPen(QColor("#4A2DB8"))
                    p.drawText(kr, Qt.AlignmentFlag.AlignCenter, k)
                    p.setFont(lf)
                    p.setPen(QColor("#2B2F3A"))
                    p.drawText(QRectF(x + key_w, y, lab_w, 20),
                               Qt.AlignmentFlag.AlignVCenter, label)
                    y += row_h

    # ---- single-key shortcuts (ZoomIt style)
    def handle_shortcut(self, e) -> bool:
        mods = e.modifiers() & ~(Qt.KeyboardModifier.ShiftModifier |
                                 Qt.KeyboardModifier.KeypadModifier)
        if mods:
            return False
        k = e.key()
        K = Qt.Key
        tools = {
            K.Key_P: (Tool.PEN, "Pen"), K.Key_L: (Tool.LINE, "Line"),
            K.Key_U: (Tool.PATH, "Polyline"), K.Key_Minus: (Tool.HLINE, "Full-width line"),
            K.Key_A: (Tool.ARROW, "Arrow"), K.Key_D: (Tool.DARROW, "Double arrow"),
            K.Key_R: (Tool.RECT, "Rectangle"), K.Key_E: (Tool.ELLIPSE, "Ellipse"),
            K.Key_T: (Tool.TEXT, "Text"), K.Key_N: (Tool.NUMBER, "Step number"),
            K.Key_V: (Tool.CHECK, "Check mark"), K.Key_X: (Tool.ERASER, "Eraser"),
            K.Key_S: (Tool.SPOTLIGHT, "Spotlight"), K.Key_O: (Tool.LASER, "Laser"),
            K.Key_Z: (Tool.ZOOM, "Zoom"), K.Key_Q: (Tool.AREA, "Select area"),
            K.Key_M: (Tool.MOSAIC, "Mosaic"),
        }
        if k in tools:
            self.select_tool(*tools[k])
        elif K.Key_1 <= k <= K.Key_9 or k == K.Key_0:
            i = 9 if k == K.Key_0 else k - K.Key_1
            self.select_color(OPAQUE_COLORS[i], self.COLOR_NAMES[i])
        elif k == K.Key_H:
            cur = next((i for i, c in enumerate(TRANSPARENT_COLORS)
                        if c.rgba() == QColor(self.color).rgba()), -1)
            i = (cur + 1) % len(TRANSPARENT_COLORS)
            self.select_color(TRANSPARENT_COLORS[i], f"Highlighter: {self.HL_NAMES[i]}")
        elif k == K.Key_BracketLeft:
            self.step_pen_size(-1)
        elif k == K.Key_BracketRight:
            self.step_pen_size(1)
        elif k == K.Key_F:
            self.toggle_fade()
        elif k == K.Key_W:
            self.toggle_board("white")
        elif k == K.Key_K:
            self.toggle_board("black")
        elif k == K.Key_G:
            self.toggle_board("grid")
        elif k in (K.Key_Delete, K.Key_Backspace):
            self.clear_all()
            self.flash("Cleared (Cmd+Z to undo)", 1200)
        elif k in (K.Key_Question, K.Key_Slash):
            self.toggle_help()
        else:
            return False
        return True

# ---------------------------------------------------------------- launcher

class Launcher(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle("ScreenChalk")
        self.setStyleSheet(PANEL_STYLE.format(cls="Launcher", r=12))
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.busy = False
        self.paused = False
        self._press_pos = None
        self.canvas = Canvas(self)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 2, 4, 5)
        lay.setSpacing(2)
        lay.addWidget(_grip("• •"))
        frozen = FlatBtn("frozen", "Start frozen: capture the screen as a still canvas (F6)")
        frozen.clicked.connect(lambda: self.start_mode(live=False))
        live = FlatBtn("live", "Start live: draw over the moving screen")
        live.clicked.connect(lambda: self.start_mode(live=True))
        resume = FlatBtn("resume", "Resume drawing (annotations kept, F6)")
        resume.highlight = True
        resume.clicked.connect(self.on_resume)
        resume.hide()
        self.btn_frozen, self.btn_live, self.btn_resume = frozen, live, resume
        lay.addWidget(frozen, alignment=Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(live, alignment=Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(resume, alignment=Qt.AlignmentFlag.AlignHCenter)

        # Shown instead of usable start buttons until Screen Recording is granted
        perm = QToolButton()
        perm.setText("!")
        perm.setToolTip("ScreenChalk needs Screen Recording permission.\n"
                        "Click to open System Settings, turn ScreenChalk on,\n"
                        "then quit and reopen ScreenChalk.")
        perm.setFixedSize(FlatBtn.SIZE, FlatBtn.SIZE)
        perm.setCursor(Qt.CursorShape.PointingHandCursor)
        perm.setStyleSheet(
            "QToolButton { color: white; font-size: 17px; font-weight: bold; border: none;"
            " border-radius: 8px; background: #FF9100; }"
            " QToolButton:hover { background: #FFAB40; }")
        perm.clicked.connect(self.ask_permission)
        perm.hide()
        self.btn_perm = perm
        lay.addWidget(perm, alignment=Qt.AlignmentFlag.AlignHCenter)

        self.locked = False
        self._perm_timer = QTimer(self)
        self._perm_timer.setInterval(2000)
        self._perm_timer.timeout.connect(self.refresh_permission)
        self.adjustSize()

        geo = QGuiApplication.primaryScreen().geometry()
        self.move(geo.right() - self.width() - 16, geo.top() + 60)

    # ---- Screen Recording permission gate
    def set_permission_locked(self, locked: bool):
        """While locked, the start buttons (and F6) are disabled and the orange
        '!' button leads to System Settings."""
        self.locked = locked
        self.btn_perm.setVisible(locked)
        for b in (self.btn_frozen, self.btn_live):
            b.setEnabled(not locked)
            b.update()
        if locked:
            self._perm_timer.start()
        else:
            self._perm_timer.stop()
        self.adjustSize()

    def refresh_permission(self):
        self.set_permission_locked(not has_capture_permission())

    def ask_permission(self):
        open_capture_settings()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._press_pos = e.position().toPoint()

    def mouseMoveEvent(self, e):
        if self._press_pos is not None:
            self.move(self.pos() + e.position().toPoint() - self._press_pos)

    def mouseReleaseEvent(self, e):
        self._press_pos = None

    def contextMenuEvent(self, e):
        from PyQt6.QtWidgets import QMenu
        menu = QMenu(self)
        quit_act = QAction("Quit", menu)
        menu.addAction(quit_act)
        # Accessory apps are often inactive here; activate first so the
        # first click on the menu item isn't swallowed as an activation click.
        if HAS_APPKIT:
            try:
                NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
            except Exception:
                pass
        self.activateWindow()
        chosen = menu.exec(e.globalPos())
        if chosen is quit_act:
            # Quit after the menu's nested event loop has fully unwound.
            # exit() (unlike Qt 6 quit()) does not first negotiate closing
            # every window, which could silently cancel the first attempt.
            QTimer.singleShot(0, lambda: QApplication.instance().exit(0))

    def show_idle(self):
        self.paused = False
        self.btn_resume.hide()
        self.btn_frozen.show()
        self.btn_live.show()
        self.adjustSize()
        self.show()
        join_active_space(self)
        self.raise_()

    def show_paused(self):
        self.paused = True
        self.btn_frozen.hide()
        self.btn_live.hide()
        self.btn_resume.show()
        self.adjustSize()
        self.show()
        join_active_space(self)
        self.raise_()

    def on_resume(self):
        self.paused = False
        self.canvas.resume()  # show the canvas first, then hide the launcher
        self.hide()

    def start_mode(self, live: bool):
        if self.busy or self.paused or self.canvas.isVisible():
            return
        if self.locked:          # F6 lands here too: send the user to Settings
            self.ask_permission()
            return
        self.busy = True
        # Go invisible instead of hide(): a hidden launcher leaves the app
        # with no visible window during the delay, so macOS activates some
        # other app's window and can jump to that window's Space.
        self.setWindowOpacity(0.0)
        QTimer.singleShot(300, lambda: self._begin(live))

    def _begin(self, live: bool):
        self.canvas.begin(live=live)
        self.busy = False
        if self.canvas.isVisible():
            self.hide()
        self.setWindowOpacity(1.0)
        if not self.canvas.isVisible():
            self.show()

    def paintEvent(self, e):
        # Paint the rounded dark panel ourselves: the window is translucent
        # so the corners outside the rounded rect stay see-through.
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(20, 24, 40, 40), 1))
        p.setBrush(QBrush(UI_BG))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)
        p.end()

    def show_error(self, msg: str):
        from PyQt6.QtWidgets import QMessageBox
        self.setWindowOpacity(1.0)
        self.show()
        QMessageBox.warning(self, "ScreenChalk", msg)


# ---------------------------------------------------------------- global hotkey

class HotkeyBridge(QObject):
    """Bridge from the pynput listener thread to the Qt main thread.
    pynput callbacks run outside Qt; touching QTimer/UI there is unsafe.
    Emitting a Qt signal across threads is safe (queued to the main loop)."""
    triggered = pyqtSignal()


def setup_global_hotkey(launcher):
    """Global hotkey F6 state machine: idle -> freeze & start;
    drawing -> pause; paused -> resume. One key toggles between
    drawing and using other apps."""
    if not HAS_PYNPUT:
        print("Note: pynput not installed; global hotkey (F6) disabled. Install: pip install pynput")
        return None

    bridge = HotkeyBridge()

    def on_f6():
        if launcher.canvas.isVisible():
            launcher.canvas.pause()
        elif launcher.paused:
            launcher.on_resume()
        else:
            launcher.start_mode(live=False)

    bridge.triggered.connect(on_f6)

    def on_press(key):
        try:
            if key == Key.f6:
                bridge.triggered.emit()
        except Exception:
            pass

    listener = keyboard.Listener(on_press=on_press)
    listener.daemon = True
    listener.start()
    print("Global hotkey enabled: F6 = freeze & start / pause / resume.")
    return bridge


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    if HAS_APPKIT:
        # Accessory apps (no Dock icon) can show floating windows over
        # other apps' fullscreen Spaces; regular apps cannot.
        NSApplication.sharedApplication().setActivationPolicy_(
            NSApplicationActivationPolicyAccessory)
    launcher = Launcher()
    
    # set up the global hotkey
    hotkey_bridge = setup_global_hotkey(launcher)  # noqa: F841  keep ref alive
    
    launcher.show()
    join_active_space(launcher)

    # First run (or permission lost after an update): lock the start buttons
    # and take the user to the Screen Recording page before anything else.
    if not has_capture_permission():
        launcher.set_permission_locked(True)
        QTimer.singleShot(500, launcher.ask_permission)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()