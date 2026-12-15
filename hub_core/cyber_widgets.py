"""Custom neon cyberpunk PySide6 widgets, vector icons, and DPI-aware ScreenSnipper."""
from __future__ import annotations

import math
from typing import Callable, Optional

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QGuiApplication,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .win32_utils import (
    VK_END,
    VK_F3,
    make_window_clickthrough,
    poll_hotkey_capture,
    vk_to_name,
)


_TURN_ICON_CACHE: dict[tuple[str, str, int], QIcon] = {}
_UI_PIXMAP_CACHE: dict[tuple[str, str, int], QPixmap] = {}


def _new_icon_pixmap(size: int = 24) -> tuple[QPixmap, QPainter]:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    return pm, p


def make_turn_icon(turn_id: str, color: str = "#ffffff", size: int = 22) -> QIcon:
    """Draw crisp anti-aliased vector icons for each turn (cached O(1))."""
    ckey = (turn_id, color, int(size))
    cached = _TURN_ICON_CACHE.get(ckey)
    if cached is not None:
        return cached
    pm, p = _new_icon_pixmap(size)
    c = QColor(color)
    s = float(size)

    if turn_id == "audition":
        pen = QPen(c, s * 0.095, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(c)
        p.drawEllipse(QRectF(s * 0.16, s * 0.64, s * 0.24, s * 0.20))
        p.drawEllipse(QRectF(s * 0.56, s * 0.56, s * 0.24, s * 0.20))
        p.drawLine(QPointF(s * 0.38, s * 0.72), QPointF(s * 0.38, s * 0.22))
        p.drawLine(QPointF(s * 0.78, s * 0.64), QPointF(s * 0.78, s * 0.14))
        beam = QPolygonF([
            QPointF(s * 0.38, s * 0.22),
            QPointF(s * 0.78, s * 0.14),
            QPointF(s * 0.78, s * 0.27),
            QPointF(s * 0.38, s * 0.35),
        ])
        p.drawPolygon(beam)

    elif turn_id == "vat_sua_bo":
        pen = QPen(c, s * 0.085, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(s * 0.35, s * 0.11, s * 0.30, s * 0.12), s * 0.04, s * 0.04)
        path = QPainterPath()
        path.moveTo(s * 0.38, s * 0.23)
        path.lineTo(s * 0.38, s * 0.34)
        path.lineTo(s * 0.24, s * 0.48)
        path.lineTo(s * 0.24, s * 0.84)
        path.quadTo(s * 0.24, s * 0.90, s * 0.31, s * 0.90)
        path.lineTo(s * 0.69, s * 0.90)
        path.quadTo(s * 0.76, s * 0.90, s * 0.76, s * 0.84)
        path.lineTo(s * 0.76, s * 0.48)
        path.lineTo(s * 0.62, s * 0.34)
        path.lineTo(s * 0.62, s * 0.23)
        p.drawPath(path)
        fill = QColor(c)
        fill.setAlpha(140)
        p.setBrush(fill)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(s * 0.29, s * 0.58, s * 0.42, s * 0.26), s * 0.04, s * 0.04)

    elif turn_id == "cau_ca":
        pen = QPen(c, s * 0.085, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        fish = QPainterPath()
        fish.moveTo(s * 0.14, s * 0.56)
        fish.quadTo(s * 0.44, s * 0.22, s * 0.74, s * 0.52)
        fish.lineTo(s * 0.88, s * 0.36)
        fish.lineTo(s * 0.88, s * 0.72)
        fish.lineTo(s * 0.74, s * 0.56)
        fish.quadTo(s * 0.44, s * 0.86, s * 0.14, s * 0.56)
        p.drawPath(fish)
        p.setBrush(c)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(s * 0.31, s * 0.52), s * 0.055, s * 0.055)

    elif turn_id == "dam_boc":
        pen = QPen(c, s * 0.085, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(s * 0.24, s * 0.16, s * 0.56, s * 0.50), s * 0.20, s * 0.20)
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.38, s * 0.20, s * 0.26), s * 0.08, s * 0.08)
        p.drawRoundedRect(QRectF(s * 0.30, s * 0.68, s * 0.44, s * 0.18), s * 0.05, s * 0.05)

    elif turn_id == "mo_rac":
        pen = QPen(c, s * 0.085, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(QPointF(s * 0.18, s * 0.26), QPointF(s * 0.82, s * 0.26))
        p.drawRoundedRect(QRectF(s * 0.38, s * 0.14, s * 0.24, s * 0.12), s * 0.04, s * 0.04)
        body = QPolygonF([
            QPointF(s * 0.24, s * 0.26),
            QPointF(s * 0.30, s * 0.86),
            QPointF(s * 0.70, s * 0.86),
            QPointF(s * 0.76, s * 0.26),
        ])
        p.drawPolygon(body)
        p.drawLine(QPointF(s * 0.42, s * 0.42), QPointF(s * 0.44, s * 0.72))
        p.drawLine(QPointF(s * 0.58, s * 0.42), QPointF(s * 0.56, s * 0.72))

    elif turn_id == "chat_cay":
        # Crisp layered pine tree icon
        pen = QPen(c, s * 0.085, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        crown = QPolygonF([
            QPointF(s * 0.50, s * 0.12),
            QPointF(s * 0.72, s * 0.42),
            QPointF(s * 0.60, s * 0.42),
            QPointF(s * 0.80, s * 0.70),
            QPointF(s * 0.20, s * 0.70),
            QPointF(s * 0.40, s * 0.42),
            QPointF(s * 0.28, s * 0.42),
        ])
        p.drawPolygon(crown)
        p.drawLine(QPointF(s * 0.50, s * 0.70), QPointF(s * 0.50, s * 0.89))
        p.drawLine(QPointF(s * 0.36, s * 0.89), QPointF(s * 0.64, s * 0.89))

    elif turn_id == "speed_rhythm":
        track_c = QColor(c)
        track_c.setAlpha(155)
        p.setPen(QPen(track_c, s * 0.065, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for ry in (0.28, 0.50, 0.72):
            p.drawLine(QPointF(s * 0.12, s * ry), QPointF(s * 0.88, s * ry))
        p.setPen(QPen(c, s * 0.11, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(s * 0.44, s * 0.14), QPointF(s * 0.44, s * 0.86))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        p.drawEllipse(QPointF(s * 0.24, s * 0.28), s * 0.085, s * 0.085)
        p.drawEllipse(QPointF(s * 0.66, s * 0.50), s * 0.095, s * 0.095)
        p.drawEllipse(QPointF(s * 0.80, s * 0.72), s * 0.085, s * 0.085)

    elif turn_id == "ra_xe":
        # Crisp sports car silhouette with dual wheels for Rã Xe Max
        pen = QPen(c, s * 0.085, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        body = QPainterPath()
        body.moveTo(s * 0.12, s * 0.64)
        body.lineTo(s * 0.12, s * 0.50)
        body.lineTo(s * 0.28, s * 0.46)
        body.lineTo(s * 0.40, s * 0.26)
        body.lineTo(s * 0.66, s * 0.26)
        body.lineTo(s * 0.78, s * 0.46)
        body.lineTo(s * 0.89, s * 0.50)
        body.lineTo(s * 0.89, s * 0.64)
        body.closeSubpath()
        p.drawPath(body)
        p.setBrush(QColor("#0d1024"))
        p.drawEllipse(QPointF(s * 0.29, s * 0.67), s * 0.12, s * 0.12)
        p.drawEllipse(QPointF(s * 0.71, s * 0.67), s * 0.12, s * 0.12)

    p.end()
    ico = QIcon(pm)
    if len(_TURN_ICON_CACHE) > 256:
        _TURN_ICON_CACHE.clear()
    _TURN_ICON_CACHE[ckey] = ico
    return ico


def make_ui_pixmap(kind: str, color: str = "#ffffff", size: int = 20) -> QPixmap:
    """Draw small crisp UI icons (gear, bolt, target, crown, info, list, trash, doc, camera, app) with O(1) cache."""
    ckey = (kind, color, int(size))
    cached = _UI_PIXMAP_CACHE.get(ckey)
    if cached is not None:
        return cached
    pm, p = _new_icon_pixmap(size)
    c = QColor(color)
    s = float(size)

    if kind == "bolt":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        poly = QPolygonF([
            QPointF(s * 0.58, s * 0.08),
            QPointF(s * 0.22, s * 0.54),
            QPointF(s * 0.49, s * 0.54),
            QPointF(s * 0.40, s * 0.92),
            QPointF(s * 0.78, s * 0.44),
            QPointF(s * 0.51, s * 0.44),
        ])
        p.drawPolygon(poly)

    elif kind == "target":
        pen = QPen(c, s * 0.095, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(s * 0.14, s * 0.14, s * 0.72, s * 0.72))
        p.setBrush(c)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(s * 0.39, s * 0.39, s * 0.22, s * 0.22))
        p.setPen(pen)
        p.drawLine(QPointF(s * 0.50, s * 0.06), QPointF(s * 0.50, s * 0.22))
        p.drawLine(QPointF(s * 0.50, s * 0.78), QPointF(s * 0.50, s * 0.94))
        p.drawLine(QPointF(s * 0.06, s * 0.50), QPointF(s * 0.22, s * 0.50))
        p.drawLine(QPointF(s * 0.78, s * 0.50), QPointF(s * 0.94, s * 0.50))

    elif kind == "gear":
        pen = QPen(c, s * 0.10, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(s * 0.30, s * 0.30, s * 0.40, s * 0.40))
        for i in range(8):
            ang = i * math.pi / 4.0
            x1 = s * 0.5 + math.cos(ang) * s * 0.29
            y1 = s * 0.5 + math.sin(ang) * s * 0.29
            x2 = s * 0.5 + math.cos(ang) * s * 0.42
            y2 = s * 0.5 + math.sin(ang) * s * 0.42
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    elif kind == "crown":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        poly = QPolygonF([
            QPointF(s * 0.12, s * 0.78),
            QPointF(s * 0.12, s * 0.32),
            QPointF(s * 0.34, s * 0.52),
            QPointF(s * 0.50, s * 0.22),
            QPointF(s * 0.66, s * 0.52),
            QPointF(s * 0.88, s * 0.32),
            QPointF(s * 0.88, s * 0.78),
        ])
        p.drawPolygon(poly)

    elif kind == "info":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        p.drawEllipse(QRectF(s * 0.10, s * 0.10, s * 0.80, s * 0.80))
        p.setPen(QPen(QColor("#0d1020"), s * 0.11, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawPoint(QPointF(s * 0.50, s * 0.32))
        p.drawLine(QPointF(s * 0.50, s * 0.47), QPointF(s * 0.50, s * 0.71))

    elif kind == "list":
        pen = QPen(c, s * 0.095, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        for y in (0.26, 0.50, 0.74):
            p.drawLine(QPointF(s * 0.16, s * y), QPointF(s * 0.24, s * y))
            p.drawLine(QPointF(s * 0.36, s * y), QPointF(s * 0.84, s * y))

    elif kind == "trash":
        pen = QPen(c, s * 0.09, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.drawLine(QPointF(s * 0.20, s * 0.28), QPointF(s * 0.80, s * 0.28))
        p.drawRect(QRectF(s * 0.38, s * 0.15, s * 0.24, s * 0.13))
        p.drawRect(QRectF(s * 0.27, s * 0.28, s * 0.46, s * 0.56))

    elif kind == "doc":
        pen = QPen(c, s * 0.09, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.drawRoundedRect(QRectF(s * 0.20, s * 0.12, s * 0.60, s * 0.76), s * 0.08, s * 0.08)
        p.drawLine(QPointF(s * 0.34, s * 0.38), QPointF(s * 0.66, s * 0.38))
        p.drawLine(QPointF(s * 0.34, s * 0.54), QPointF(s * 0.66, s * 0.54))
        p.drawLine(QPointF(s * 0.34, s * 0.70), QPointF(s * 0.54, s * 0.70))

    elif kind == "camera":
        pen = QPen(c, s * 0.09, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.drawRoundedRect(QRectF(s * 0.12, s * 0.28, s * 0.76, s * 0.54), s * 0.10, s * 0.10)
        p.drawLine(QPointF(s * 0.34, s * 0.28), QPointF(s * 0.40, s * 0.17))
        p.drawLine(QPointF(s * 0.40, s * 0.17), QPointF(s * 0.60, s * 0.17))
        p.drawLine(QPointF(s * 0.60, s * 0.17), QPointF(s * 0.66, s * 0.28))
        p.drawEllipse(QPointF(s * 0.50, s * 0.55), s * 0.15, s * 0.15)

    elif kind == "app":
        grad = QLinearGradient(0, 0, s, s)
        grad.setColorAt(0.0, QColor("#38bdf8"))
        grad.setColorAt(1.0, QColor("#8b5cf6"))
        p.setPen(QPen(QBrush(grad), s * 0.13, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(QColor("#111428"))
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.14, s * 0.72, s * 0.72), s * 0.18, s * 0.18)

    p.end()
    if len(_UI_PIXMAP_CACHE) > 256:
        _UI_PIXMAP_CACHE.clear()
    _UI_PIXMAP_CACHE[ckey] = pm
    return pm


class NeonMLogoWidget(QWidget):
    """Glowing 3D cyber 'M' monogram with responsive scale support."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scale = 1.0
        self.set_ui_scale(1.0)

    def set_ui_scale(self, scale: float) -> None:
        self._scale = scale
        self.setFixedSize(max(50, int(round(90 * scale))), max(30, int(round(52 * scale))))
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        sc = self._scale

        glow = QRadialGradient(w * 0.5, h * 0.52, w * 0.52)
        glow.setColorAt(0.0, QColor(124, 58, 237, 115))
        glow.setColorAt(0.55, QColor(56, 189, 248, 45))
        glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(QRectF(2, 1, w - 4, h - 2))

        path = QPainterPath()
        path.moveTo(w * 0.14, h * 0.86)
        path.lineTo(w * 0.31, h * 0.18)
        path.lineTo(w * 0.50, h * 0.58)
        path.lineTo(w * 0.69, h * 0.18)
        path.lineTo(w * 0.86, h * 0.86)

        grad_outer = QLinearGradient(w * 0.14, 0, w * 0.86, h)
        grad_outer.setColorAt(0.0, QColor(139, 92, 246, 130))
        grad_outer.setColorAt(0.5, QColor(56, 189, 248, 160))
        grad_outer.setColorAt(1.0, QColor(192, 38, 211, 130))
        p.setPen(QPen(QBrush(grad_outer), max(5.0, 10.5 * sc), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

        grad_core = QLinearGradient(w * 0.14, h * 0.18, w * 0.86, h * 0.86)
        grad_core.setColorAt(0.0, QColor("#a855f7"))
        grad_core.setColorAt(0.45, QColor("#e0f2fe"))
        grad_core.setColorAt(0.65, QColor("#38bdf8"))
        grad_core.setColorAt(1.0, QColor("#c084fc"))
        p.setPen(QPen(QBrush(grad_core), max(2.8, 5.0 * sc), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPath(path)

        highlight = QPainterPath()
        highlight.moveTo(w * 0.24, h * 0.50)
        highlight.lineTo(w * 0.31, h * 0.18)
        highlight.lineTo(w * 0.50, h * 0.58)
        highlight.lineTo(w * 0.69, h * 0.18)
        highlight.lineTo(w * 0.76, h * 0.50)
        p.setPen(QPen(QColor(255, 255, 255, 195), max(1.0, 1.7 * sc), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPath(highlight)
        p.end()


class NeonToggleSwitch(QWidget):
    """Smooth animated purple-cyan glowing toggle switch with scale support."""

    toggled = Signal(bool)

    def __init__(self, checked: bool = True, parent=None):
        super().__init__(parent)
        self._scale = 1.0
        self.setFixedSize(44, 23)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._checked = checked
        self._pos = 1.0 if checked else 0.0
        self._anim = QPropertyAnimation(self, b"thumbPos", self)
        self._anim.setDuration(170)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def set_ui_scale(self, scale: float) -> None:
        self._scale = scale
        self.setFixedSize(max(30, int(round(44 * scale))), max(16, int(round(23 * scale))))
        self.update()

    def get_thumb_pos(self) -> float:
        return self._pos

    def set_thumb_pos(self, val: float) -> None:
        self._pos = val
        self.update()

    thumbPos = Property(float, get_thumb_pos, set_thumb_pos)

    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, state: bool, emit: bool = False) -> None:
        if self._checked == state:
            return
        self._checked = state
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if state else 0.0)
        self._anim.start()
        if emit:
            self.toggled.emit(state)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setChecked(not self._checked, emit=True)
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        r = h / 2.0

        if self._pos > 0.05:
            grad = QLinearGradient(0, 0, w, 0)
            grad.setColorAt(0.0, QColor("#6d28d9"))
            grad.setColorAt(0.65, QColor("#8b5cf6"))
            grad.setColorAt(1.0, QColor("#38bdf8"))
            p.setBrush(grad)
            p.setPen(QPen(QColor(196, 181, 253, 180), 1.0))
        else:
            p.setBrush(QColor("#1e2338"))
            p.setPen(QPen(QColor("#394066"), 1.0))
        p.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), r - 1, r - 1)

        margin = max(2.2, 3.2 * self._scale)
        d = h - 2 * margin
        x = margin + self._pos * (w - 2 * margin - d)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 245))
        p.drawEllipse(QRectF(x, margin, d, d))
        p.end()


class CyberCheckBox(QCheckBox):
    """Custom neon purple-cyan checkbox with crisp vector white checkmark & scale support."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self._scale = 1.0
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(22)

    def set_ui_scale(self, scale: float) -> None:
        self._scale = scale
        self.setMinimumHeight(max(18, int(round(22 * scale))))
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        sc = self._scale
        box_sz = max(14.0, round(19.0 * sc))
        y = (self.height() - box_sz) / 2.0
        rect = QRectF(1.0, y, box_sz, box_sz)
        rad = max(3.5, 5.0 * sc)

        if self.isChecked():
            grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
            grad.setColorAt(0.0, QColor("#7c3aed"))
            grad.setColorAt(0.6, QColor("#6366f1"))
            grad.setColorAt(1.0, QColor("#38bdf8"))
            p.setBrush(grad)
            p.setPen(QPen(QColor("#c4b5fd"), 1.2))
            p.drawRoundedRect(rect, rad, rad)
            pen = QPen(
                QColor("#ffffff"),
                max(1.6, 2.2 * sc),
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
            p.setPen(pen)
            p.drawLine(
                QPointF(rect.left() + box_sz * 0.24, rect.top() + box_sz * 0.53),
                QPointF(rect.left() + box_sz * 0.44, rect.top() + box_sz * 0.73),
            )
            p.drawLine(
                QPointF(rect.left() + box_sz * 0.44, rect.top() + box_sz * 0.73),
                QPointF(rect.left() + box_sz * 0.78, rect.top() + box_sz * 0.30),
            )
        else:
            p.setBrush(QColor("#141832"))
            p.setPen(QPen(QColor("#6366f1"), 1.3))
            p.drawRoundedRect(rect, rad, rad)

        font_pt = max(7.8, 9.5 * sc)
        f = QFont("Segoe UI")
        f.setPointSizeF(font_pt)
        p.setFont(f)
        p.setPen(QColor("#dbe4ff"))
        gap = max(7.0, 10.5 * sc)
        p.drawText(
            QRectF(box_sz + gap, 0, self.width() - box_sz - gap - 2.0, self.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self.text(),
        )
        p.end()


class CyberHeroButton(QPushButton):
    """Full-width neon gradient CTA button with lightweight painted glow & diagonal sheen."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self._scale = 1.0
        self.setFixedHeight(52)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._running = False
        self._hovered = False
        self._pressed = False

    def set_ui_scale(self, scale: float) -> None:
        self._scale = scale
        self.setFixedHeight(max(34, int(round(52 * scale))))
        self.update()

    def set_running(self, running: bool) -> None:
        self._running = running
        self.update()

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self._pressed = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        self._pressed = True
        self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        self._pressed = False
        self.update()
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        sc = self._scale
        rect = QRectF(1.5, 1.5, self.width() - 3.0, self.height() - 3.0)
        radius = max(8.0, 12.0 * sc)

        clip = QPainterPath()
        clip.addRoundedRect(rect, radius, radius)
        p.save()
        p.setClipPath(clip)

        grad = QLinearGradient(rect.left(), 0, rect.right(), 0)
        if self._running:
            grad.setColorAt(0.0, QColor("#f43f5e" if self._hovered else "#e11d48"))
            grad.setColorAt(0.55, QColor("#ef4444" if self._hovered else "#dc2626"))
            grad.setColorAt(1.0, QColor("#fb7185" if self._hovered else "#be123c"))
        else:
            grad.setColorAt(0.0, QColor("#22d3ee" if self._hovered else "#06b6d4"))
            grad.setColorAt(0.32, QColor("#38bdf8" if self._hovered else "#2563eb"))
            grad.setColorAt(0.72, QColor("#8b5cf6" if self._hovered else "#6d28d9"))
            grad.setColorAt(1.0, QColor("#d946ef" if self._hovered else "#a855f7"))
        p.fillRect(rect, grad)

        gloss = QLinearGradient(0, rect.top(), 0, rect.top() + rect.height() * 0.5)
        gloss.setColorAt(0.0, QColor(255, 255, 255, 55 if self._hovered else 38))
        gloss.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillRect(QRectF(rect.left(), rect.top(), rect.width(), rect.height() * 0.5), gloss)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 28))
        for offset in (24 * sc, 40 * sc, 56 * sc):
            rx = rect.right() - offset
            stripe = QPolygonF([
                QPointF(rx, rect.bottom()),
                QPointF(rx + 9 * sc, rect.bottom()),
                QPointF(rx + 23 * sc, rect.top()),
                QPointF(rx + 14 * sc, rect.top()),
            ])
            p.drawPolygon(stripe)

        if self._pressed:
            p.fillRect(rect, QColor(0, 0, 0, 35))
        p.restore()

        border_grad = QLinearGradient(rect.left(), 0, rect.right(), 0)
        if self._running:
            border_grad.setColorAt(0.0, QColor(254, 205, 211, 210))
            border_grad.setColorAt(1.0, QColor(251, 113, 133, 210))
        else:
            border_grad.setColorAt(0.0, QColor(165, 243, 252, 230))
            border_grad.setColorAt(0.5, QColor(196, 181, 253, 190))
            border_grad.setColorAt(1.0, QColor(240, 171, 252, 225))
        p.setPen(QPen(QBrush(border_grad), 1.3))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect, radius, radius)

        font = QFont("Segoe UI")
        font.setPointSizeF(max(9.0, 12.8 * sc))
        font.setWeight(QFont.Weight.Bold)
        font.setItalic(True)
        p.setFont(font)
        fm = p.fontMetrics()
        txt = self.text()
        txt_w = fm.horizontalAdvance(txt)
        glyph_w = max(10.0, 15.0 * sc)
        gap = max(7.0, 11.0 * sc)
        total_w = glyph_w + gap + txt_w
        start_x = (self.width() - total_w) / 2.0
        cy = self.height() / 2.0

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#ffffff"))
        if self._running:
            gs = max(9.0, 13.0 * sc)
            p.drawRoundedRect(QRectF(start_x + 1, cy - gs / 2.0, gs, gs), 2.2, 2.2)
        else:
            gh = max(5.5, 8.0 * sc)
            tri = QPolygonF([
                QPointF(start_x + 1.5, cy - gh),
                QPointF(start_x + 1.5, cy + gh),
                QPointF(start_x + glyph_w, cy),
            ])
            p.drawPolygon(tri)

        p.setPen(QColor("#ffffff"))
        p.drawText(
            QRectF(start_x + glyph_w + gap, 0, txt_w + 10, self.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            txt,
        )
        p.end()


class CyberNavButton(QPushButton):
    """Sidebar turn button with lightweight painted neon glow, running dot, & scale support."""

    def __init__(self, turn_id: str, label: str, parent=None):
        super().__init__(label, parent)
        self.turn_id = turn_id
        self._scale = 1.0
        self._icon_sz = 19
        self.setFixedHeight(42)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._selected = False
        self._running = False
        self._hovered = False

        self._rebuild_icons()

    def _rebuild_icons(self) -> None:
        self._icon_white = make_turn_icon(self.turn_id, "#ffffff", self._icon_sz)
        self._icon_muted = make_turn_icon(self.turn_id, "#c7d2fe", self._icon_sz)

    def set_ui_scale(self, scale: float) -> None:
        self._scale = scale
        self._icon_sz = max(13, int(round(18 * scale)))
        self.setFixedHeight(max(24, int(round(35 * scale))))
        self._rebuild_icons()
        self.update()

    def set_state(self, selected: bool, running: bool) -> None:
        self._selected = selected
        self._running = running
        self.update()

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        sc = self._scale
        rect = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        radius = max(7.0, 11.0 * sc)

        if self._running:
            grad = QLinearGradient(rect.left(), 0, rect.right(), 0)
            grad.setColorAt(0.0, QColor("#be123c"))
            grad.setColorAt(0.6, QColor("#e11d48"))
            grad.setColorAt(1.0, QColor("#9f1239"))
            p.setBrush(grad)
            p.setPen(QPen(QColor("#fda4af"), 1.3))
        elif self._selected:
            grad = QLinearGradient(rect.left(), 0, rect.right(), 0)
            grad.setColorAt(0.0, QColor("#5b21b6"))
            grad.setColorAt(0.5, QColor("#7c3aed"))
            grad.setColorAt(1.0, QColor("#9333ea"))
            p.setBrush(grad)
            border_grad = QLinearGradient(rect.left(), 0, rect.right(), 0)
            border_grad.setColorAt(0.0, QColor("#a5f3fc"))
            border_grad.setColorAt(0.5, QColor("#ddd6fe"))
            border_grad.setColorAt(1.0, QColor("#e879f9"))
            p.setPen(QPen(QBrush(border_grad), 1.4))
        else:
            bg = QColor(30, 35, 66, 225) if self._hovered else QColor(20, 24, 46, 200)
            border = QColor(129, 140, 248, 125) if self._hovered else QColor(99, 102, 241, 48)
            p.setBrush(bg)
            p.setPen(QPen(border, 1.0))

        p.drawRoundedRect(rect, radius, radius)

        pad_x = max(10, int(round(15 * sc)))
        icon = self._icon_white if (self._selected or self._running) else self._icon_muted
        pm = icon.pixmap(QSize(self._icon_sz, self._icon_sz))
        p.drawPixmap(pad_x, int((self.height() - self._icon_sz) / 2), pm)

        font = QFont("Segoe UI")
        font.setPointSizeF(max(8.0, 9.8 * sc))
        font.setWeight(QFont.Weight.Bold if (self._selected or self._running) else QFont.Weight.DemiBold)
        p.setFont(font)
        p.setPen(QColor("#ffffff") if (self._selected or self._running) else QColor("#d5dcf2"))
        txt_x = pad_x + self._icon_sz + max(8, int(round(11 * sc)))
        p.drawText(
            QRectF(txt_x, 0, self.width() - txt_x - 16, self.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self.text(),
        )

        if self._running:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#4ade80"))
            dot_r = max(3.2, 4.2 * sc)
            p.drawEllipse(QPointF(self.width() - max(11, 15 * sc), self.height() / 2.0), dot_r, dot_r)
        p.end()


class CyberRootFrame(QWidget):
    """Frameless dark cosmic-neon background with cached QPixmap for ultra-fast <0.2ms repaints."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self._bg_cache: Optional[QPixmap] = None
        self._bg_key: tuple[int, int, float] = (0, 0, 0.0)

    def _ensure_bg_cache(self) -> QPixmap:
        w, h = self.width(), self.height()
        dpr = float(self.devicePixelRatioF())
        key = (w, h, dpr)
        if self._bg_cache is not None and self._bg_key == key:
            return self._bg_cache

        pm = QPixmap(max(1, int(round(w * dpr))), max(1, int(round(h * dpr))))
        pm.setDevicePixelRatio(dpr)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        fw, fh = float(w), float(h)
        rect = QRectF(0.0, 0.0, fw, fh)

        base = QLinearGradient(0, 0, fw, fh)
        base.setColorAt(0.0, QColor("#0d0c1d"))
        base.setColorAt(0.5, QColor("#090b16"))
        base.setColorAt(1.0, QColor("#0a0c1c"))
        p.fillRect(rect, base)

        g1 = QRadialGradient(fw * 0.08, fh * 0.14, fw * 0.36)
        g1.setColorAt(0.0, QColor(124, 58, 237, 78))
        g1.setColorAt(0.5, QColor(88, 28, 135, 28))
        g1.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(rect, g1)

        g2 = QRadialGradient(fw * 0.10, fh * 0.88, fw * 0.30)
        g2.setColorAt(0.0, QColor(59, 130, 246, 58))
        g2.setColorAt(0.55, QColor(99, 102, 241, 22))
        g2.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(rect, g2)

        g3 = QRadialGradient(fw * 0.88, fh * 0.65, fw * 0.35)
        g3.setColorAt(0.0, QColor(56, 189, 248, 48))
        g3.setColorAt(0.5, QColor(124, 58, 237, 24))
        g3.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(rect, g3)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(139, 92, 246, 20))
        p.drawPolygon(QPolygonF([
            QPointF(0, fh * 0.03), QPointF(fw * 0.07, 0), QPointF(fw * 0.11, 0), QPointF(0, fh * 0.15)
        ]))
        p.setBrush(QColor(56, 189, 248, 14))
        p.drawPolygon(QPolygonF([
            QPointF(0, fh * 0.84), QPointF(fw * 0.21, fh * 0.70), QPointF(fw * 0.25, fh * 0.70), QPointF(0, fh * 0.90)
        ]))

        bgrad = QLinearGradient(0, 0, fw, fh)
        bgrad.setColorAt(0.0, QColor(139, 92, 246, 195))
        bgrad.setColorAt(0.5, QColor(56, 189, 248, 145))
        bgrad.setColorAt(1.0, QColor(168, 85, 247, 195))
        p.setPen(QPen(QBrush(bgrad), 1.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(0.8, 0.8, fw - 1.6, fh - 1.6), 8, 8)
        p.end()

        self._bg_cache = pm
        self._bg_key = key
        return pm

    def paintEvent(self, event):
        p = QPainter(self)
        pm = self._ensure_bg_cache()
        r = event.rect()
        dpr = pm.devicePixelRatio()
        src = QRectF(r.x() * dpr, r.y() * dpr, r.width() * dpr, r.height() * dpr)
        p.drawPixmap(QRectF(r), pm, src)
        p.end()


class ScreenSnipper(QWidget):
    """DPI-aware fullscreen transparent overlay over a target MSS monitor to drag-select a region."""

    def __init__(
        self,
        title_text: str,
        monitor: dict,
        on_done: Callable[[dict], None],
        on_cancel: Optional[Callable[[], None]] = None,
        point_mode: bool = False,
    ):
        super().__init__(None)
        self.title_text = title_text
        self.monitor = monitor
        self.on_done = on_done
        self.on_cancel = on_cancel
        self.point_mode = bool(point_mode)

        self._dragging = False
        self._start = QPoint()
        self._end = QPoint()

        target_geom = QRect(monitor["left"], monitor["top"], monitor["width"], monitor["height"])
        self._dpr = 1.0
        screens = QGuiApplication.screens()
        matched = False
        for scr in screens:
            g = scr.geometry()
            dpr = scr.devicePixelRatio()
            phys_w = int(round(g.width() * dpr))
            phys_h = int(round(g.height() * dpr))
            if abs(g.x() - monitor["left"]) <= 4 and abs(g.y() - monitor["top"]) <= 4:
                target_geom = g
                self._dpr = dpr
                matched = True
                break
            if phys_w == monitor["width"] and phys_h == monitor["height"] and g.x() == monitor["left"]:
                target_geom = g
                self._dpr = dpr
                matched = True
                break

        # Fallback: match by left-to-right spatial order if DPI virtual desktop shifts logical x/y
        if not matched and screens:
            mon_order = monitor.get("_spatial_rank")
            if mon_order is not None and 0 <= mon_order < len(screens):
                scr_sorted = sorted(screens, key=lambda s: (s.geometry().x(), s.geometry().y()))
                scr = scr_sorted[mon_order]
                target_geom = scr.geometry()
                self._dpr = scr.devicePixelRatio()

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setGeometry(target_geom)
        self.show()
        self.raise_()
        self.activateWindow()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        super().closeEvent(event)
        if self.on_cancel is not None:
            QTimer.singleShot(0, self.on_cancel)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            pt = event.position().toPoint()
            if self.point_mode:
                phys_x = self.monitor["left"] + int(round(pt.x() * self._dpr))
                phys_y = self.monitor["top"] + int(round(pt.y() * self._dpr))
                self.on_done({"left": phys_x, "top": phys_y, "width": 1, "height": 1})
                return
            self._dragging = True
            self._start = pt
            self._end = self._start
            self.update()

    def mouseMoveEvent(self, event):
        if self._dragging:
            self._end = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self._end = event.position().toPoint()
            rect = QRect(self._start, self._end).normalized().intersected(self.rect())

            phys_x = self.monitor["left"] + int(round(rect.x() * self._dpr))
            phys_y = self.monitor["top"] + int(round(rect.y() * self._dpr))
            phys_w = int(round(rect.width() * self._dpr))
            phys_h = int(round(rect.height() * self._dpr))

            if phys_w >= 10 and phys_h >= 10:
                self.on_done({"left": phys_x, "top": phys_y, "width": phys_w, "height": phys_h})
            else:
                self.close()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.fillRect(self.rect(), QColor(6, 8, 18, 120))

        action_hint = "Click chuột trái vào đúng điểm" if self.point_mode else "Kéo chuột để chọn"
        hint = f"{self.title_text}  ({action_hint}, nhấn ESC để hủy)"
        font = QFont("Segoe UI", 13, QFont.Weight.Bold)
        p.setFont(font)
        fm = p.fontMetrics()
        tw = fm.horizontalAdvance(hint) + 36
        pill = QRectF((self.width() - tw) / 2.0, 24, tw, 40)
        p.setBrush(QColor(14, 17, 34, 225))
        p.setPen(QPen(QColor("#38bdf8"), 1.5))
        p.drawRoundedRect(pill, 10, 10)
        p.setPen(QColor("#4ade80"))
        p.drawText(pill, Qt.AlignmentFlag.AlignCenter, hint)

        if self._dragging:
            sel = QRect(self._start, self._end).normalized()
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
            p.fillRect(sel, Qt.GlobalColor.transparent)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            p.setPen(QPen(QColor("#00ff88"), 2))
            p.setBrush(QColor(0, 255, 136, 25))
            p.drawRect(sel)

            pw = int(round(sel.width() * self._dpr))
            ph = int(round(sel.height() * self._dpr))
            dim_txt = f"{pw} × {ph} px"
            p.setFont(QFont("Consolas", 10, QFont.Weight.Bold))
            p.setPen(QColor("#00ff88"))
            p.drawText(sel.x(), max(78, sel.y() - 6), dim_txt)
        p.end()


class MiniHudOverlay(QWidget):
    """
    Thanh trạng thái nổi siêu nhỏ góc màn hình game:
    - Xuyên chuột 100% (không bao giờ che click trong game, không cướp focus).
    - Tự ẩn khỏi ảnh chụp MSS (WDA_EXCLUDEFROMCAPTURE) nên không bao giờ ảnh hưởng nhận diện.
    """

    def __init__(self):
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._turn_name = "Chặt Cây [E]"
        self._status_text = "Sẵn sàng"
        self._hotkey_name = "F3"
        self._running = False
        self._status_color = "#94a3b8"
        self._state_key = None
        self._last_geom = QRect()
        self._clickthrough_applied = False

        self.setFixedHeight(28)
        self._recalc_width()

    def showEvent(self, event):
        super().showEvent(event)
        make_window_clickthrough(int(self.winId()), exclude_from_capture=True)
        self._clickthrough_applied = True

    def _recalc_width(self) -> None:
        f_bold = QFont("Segoe UI", 9, QFont.Weight.Bold)
        f_norm = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
        from PySide6.QtGui import QFontMetrics

        fm_b = QFontMetrics(f_bold)
        fm_n = QFontMetrics(f_norm)
        act_txt = f"{self._hotkey_name}: {'Dừng' if self._running else 'Bật'}"
        w = (
            26
            + fm_b.horizontalAdvance(self._turn_name + ": ")
            + fm_n.horizontalAdvance(self._status_text)
            + 22
            + fm_b.horizontalAdvance(act_txt)
            + 18
        )
        self.setFixedWidth(max(210, min(540, w)))

    def update_hud(
        self,
        turn_name: str,
        status_text: str,
        hotkey_name: str,
        running: bool,
        status_color: str = "#4ade80",
        vp: Optional[dict] = None,
        pos_mode: str = "top_left",
    ) -> None:
        short_st = status_text.replace("Trạng thái: ", "").strip()
        if len(short_st) > 34:
            short_st = short_st[:32] + "…"

        new_key = (turn_name, short_st, hotkey_name, running, status_color)
        if new_key != self._state_key:
            self._state_key = new_key
            self._turn_name = turn_name
            self._status_text = short_st
            self._hotkey_name = hotkey_name
            self._running = running
            self._status_color = status_color
            self._recalc_width()
            self.update()

        if vp is not None:
            self._place_on_viewport(vp, pos_mode)

        if not self.isVisible():
            self.show()
        if not self._clickthrough_applied:
            make_window_clickthrough(int(self.winId()), exclude_from_capture=True)
            self._clickthrough_applied = True

    def _place_on_viewport(self, vp: dict, pos_mode: str) -> None:
        cx_phys = vp["left"] + vp["width"] // 2
        cy_phys = vp["top"] + vp["height"] // 2

        target_scr = None
        for scr in QGuiApplication.screens():
            g = scr.geometry()
            dpr = scr.devicePixelRatio()
            pw = int(round(g.width() * dpr))
            ph = int(round(g.height() * dpr))
            if g.x() <= cx_phys < g.x() + pw and g.y() <= cy_phys < g.y() + ph:
                target_scr = scr
                break
        if target_scr is None:
            target_scr = QGuiApplication.primaryScreen()
        if target_scr is None:
            return

        sg = target_scr.geometry()
        dpr = float(target_scr.devicePixelRatio() or 1.0)
        # Convert physical viewport origin & size inside this screen to Qt logical coords
        rel_x = int(round((vp["left"] - sg.x()) / dpr))
        rel_y = int(round((vp["top"] - sg.y()) / dpr))
        log_w = int(round(vp["width"] / dpr))

        vx = sg.x() + max(0, rel_x)
        vy = sg.y() + max(0, rel_y)
        vw = max(240, min(sg.width(), log_w))

        pad_x, pad_y = 14, 10
        if pos_mode == "top_center":
            tx = vx + (vw - self.width()) // 2
        elif pos_mode == "top_right":
            tx = vx + vw - self.width() - pad_x
        else:
            tx = vx + pad_x
        ty = vy + pad_y

        new_rect = QRect(tx, ty, self.width(), self.height())
        if new_rect != self._last_geom:
            self._last_geom = new_rect
            self.move(tx, ty)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)

        # Nền tối bán trong suốt dịu mắt + viền neon theo trạng thái chạy/dừng
        p.setBrush(QColor(10, 13, 26, 208))
        border_col = QColor("#4ade80") if self._running else QColor(129, 140, 248, 150)
        p.setPen(QPen(border_col, 1.2))
        p.drawRoundedRect(rect, 9.0, 9.0)

        cy = self.height() / 2.0
        dot_x = 13.0
        p.setPen(Qt.PenStyle.NoPen)
        if self._running:
            p.setBrush(QColor(74, 222, 128, 70))
            p.drawEllipse(QPointF(dot_x, cy), 6.5, 6.5)
            p.setBrush(QColor("#4ade80"))
        else:
            p.setBrush(QColor("#64748b"))
        p.drawEllipse(QPointF(dot_x, cy), 4.0, 4.0)

        x = 24.0
        f_bold = QFont("Segoe UI", 9, QFont.Weight.Bold)
        p.setFont(f_bold)
        fm_b = p.fontMetrics()
        t_lbl = f"{self._turn_name}: "
        tw1 = fm_b.horizontalAdvance(t_lbl)
        p.setPen(QColor("#f8fafc"))
        p.drawText(QRectF(x, 0, tw1 + 4, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, t_lbl)
        x += tw1

        f_norm = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
        p.setFont(f_norm)
        fm_n = p.fontMetrics()
        tw2 = fm_n.horizontalAdvance(self._status_text)
        st_col = QColor(self._status_color if self._running else "#cbd5e1")
        p.setPen(st_col)
        p.drawText(
            QRectF(x, 0, tw2 + 4, self.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self._status_text,
        )
        x += tw2 + 8

        p.setPen(QPen(QColor(148, 163, 184, 90), 1.0))
        p.drawLine(QPointF(x, 6), QPointF(x, self.height() - 6))
        x += 8

        p.setFont(f_bold)
        act_txt = f"{self._hotkey_name}: {'Dừng' if self._running else 'Bật'}"
        p.setPen(QColor("#fbbf24") if self._running else QColor("#38bdf8"))
        p.drawText(
            QRectF(x, 0, self.width() - x - 6, self.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            act_txt,
        )
        p.end()


class CyberSettingsDialog(QDialog):
    """
    Hộp thoại Cài đặt Phím Nóng & Mini HUD:
    - Cho phép bấm gán phím bất kỳ (F1..F12, ~, CapsLock, Mouse4, Mouse5, Numpad...) làm phím Bật/Tắt & Dừng khẩn cấp.
    - Bật / Tắt và chọn góc hiển thị Mini HUD trong game.
    """

    def __init__(
        self,
        parent: QWidget,
        toggle_vk: int,
        stop_vk: int,
        hud_enabled: bool,
        hud_pos: str,
    ):
        super().__init__(parent)
        self.setWindowTitle("Cài đặt Phím Nóng & Mini HUD")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setModal(True)
        self.setFixedSize(436, 336)

        self.toggle_vk = int(toggle_vk)
        self.stop_vk = int(stop_vk)
        self._capturing_target: Optional[str] = None  # "toggle" | "stop" | None
        self._capture_ready_at = 0.0

        self.setStyleSheet(
            """
            QDialog {
                background: #0d1024;
                border: 1.5px solid #6366f1;
                border-radius: 12px;
                color: #eef2ff;
                font-family: "Segoe UI";
            }
            QFrame#RowBox {
                background: #141834;
                border: 1px solid rgba(110, 124, 225, 0.28);
                border-radius: 9px;
            }
            QLabel {
                color: #dbe4ff;
                font-size: 12px;
                background: transparent;
            }
            QPushButton#KeyBindBtn {
                background: #1a2044;
                border: 1px solid #38bdf8;
                border-radius: 7px;
                color: #7dd3fc;
                font-weight: 800;
                font-size: 12px;
                padding: 5px 12px;
                min-width: 135px;
            }
            QPushButton#KeyBindBtn:hover {
                background: #232b59;
                border-color: #a78bfa;
                color: #ffffff;
            }
            QPushButton#SaveBtn {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #2563eb, stop:1 #7c3aed);
                border: 1px solid #c4b5fd;
                border-radius: 8px;
                color: #ffffff;
                font-weight: 800;
                font-size: 12px;
                padding: 6px 16px;
            }
            QPushButton#SaveBtn:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #38bdf8, stop:1 #8b5cf6);
            }
            QPushButton#SubDlgBtn {
                background: #181d3a;
                border: 1px solid rgba(129, 140, 248, 0.4);
                border-radius: 8px;
                color: #cbd5e1;
                font-weight: 600;
                font-size: 12px;
                padding: 6px 12px;
            }
            QPushButton#SubDlgBtn:hover {
                background: #232952;
                color: #ffffff;
            }
            QComboBox {
                background: #1a2044;
                border: 1px solid rgba(129, 140, 248, 0.45);
                border-radius: 7px;
                color: #eef2ff;
                padding: 4px 8px;
                font-size: 12px;
            }
            QComboBox QAbstractItemView {
                background: #131730;
                color: #eef2ff;
                selection-background-color: #4f46e5;
            }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # Header
        hdr = QHBoxLayout()
        title_lbl = QLabel("⚙  CÀI ĐẶT PHÍM NÓNG & MINI HUD")
        title_lbl.setStyleSheet("color: #ffffff; font-size: 14px; font-weight: 900; letter-spacing: 0.4px;")
        hdr.addWidget(title_lbl)
        hdr.addStretch()
        close_x = QPushButton("✕")
        close_x.setObjectName("SubDlgBtn")
        close_x.setStyleSheet("padding: 0px; font-weight: 800;")
        close_x.setFixedSize(28, 26)
        close_x.setCursor(Qt.CursorShape.PointingHandCursor)
        close_x.clicked.connect(self.reject)
        hdr.addWidget(close_x)
        root.addLayout(hdr)

        sub = QLabel("Hỗ trợ mọi phím bàn phím (F1–F12, ~, CapsLock...) & nút hông chuột (Mouse4, Mouse5).")
        sub.setStyleSheet("color: #94a3b8; font-size: 11px;")
        sub.setWordWrap(True)
        root.addWidget(sub)

        # Row 1: Toggle Hotkey
        box1 = QFrame()
        box1.setObjectName("RowBox")
        r1 = QHBoxLayout(box1)
        r1.setContentsMargins(12, 8, 12, 8)
        lbl1 = QLabel("Phím Bật / Tắt Turn:")
        lbl1.setStyleSheet("font-weight: 700; color: #f8fafc;")
        r1.addWidget(lbl1)
        r1.addStretch()
        self.toggle_btn = QPushButton()
        self.toggle_btn.setObjectName("KeyBindBtn")
        self.toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_btn.clicked.connect(lambda: self._start_capture("toggle"))
        r1.addWidget(self.toggle_btn)
        root.addWidget(box1)

        # Row 2: Emergency Stop Hotkey
        box2 = QFrame()
        box2.setObjectName("RowBox")
        r2 = QHBoxLayout(box2)
        r2.setContentsMargins(12, 8, 12, 8)
        lbl2 = QLabel("Phím Dừng Khẩn Cấp:")
        lbl2.setStyleSheet("font-weight: 700; color: #f8fafc;")
        r2.addWidget(lbl2)
        r2.addStretch()
        self.stop_btn = QPushButton()
        self.stop_btn.setObjectName("KeyBindBtn")
        self.stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_btn.clicked.connect(lambda: self._start_capture("stop"))
        r2.addWidget(self.stop_btn)
        root.addWidget(box2)

        # Row 3: Mini HUD settings
        box3 = QFrame()
        box3.setObjectName("RowBox")
        v3 = QVBoxLayout(box3)
        v3.setContentsMargins(12, 8, 12, 9)
        v3.setSpacing(6)

        self.hud_cb = CyberCheckBox("Hiện thanh Mini HUD nổi góc màn hình game (xuyên chuột)")
        self.hud_cb.setChecked(bool(hud_enabled))
        v3.addWidget(self.hud_cb)

        pos_row = QHBoxLayout()
        pos_row.addWidget(QLabel("Vị trí Mini HUD:"))
        pos_row.addStretch()
        self.pos_combo = QComboBox()
        self._pos_items = [
            ("top_left", "Góc trên bên trái"),
            ("top_center", "Chính giữa mép trên"),
            ("top_right", "Góc trên bên phải"),
        ]
        for _k, label in self._pos_items:
            self.pos_combo.addItem(label)
        cur_p = next((i for i, (k, _l) in enumerate(self._pos_items) if k == hud_pos), 0)
        self.pos_combo.setCurrentIndex(cur_p)
        pos_row.addWidget(self.pos_combo)
        v3.addLayout(pos_row)
        root.addWidget(box3)

        # Notice / feedback label
        self.msg_lbl = QLabel("Mẹo: Bấm vào ô phím màu xanh rồi nhấn phím hoặc nút chuột muốn đổi.")
        self.msg_lbl.setStyleSheet("color: #38bdf8; font-size: 11px;")
        root.addWidget(self.msg_lbl)

        root.addStretch()

        # Footer buttons
        ftr = QHBoxLayout()
        rst_btn = QPushButton("Mặc định (F3 / END)")
        rst_btn.setObjectName("SubDlgBtn")
        rst_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        rst_btn.clicked.connect(self._reset_defaults)
        ftr.addWidget(rst_btn)
        ftr.addStretch()

        cancel_btn = QPushButton("Hủy")
        cancel_btn.setObjectName("SubDlgBtn")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        ftr.addWidget(cancel_btn)

        save_btn = QPushButton("Lưu cài đặt")
        save_btn.setObjectName("SaveBtn")
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.clicked.connect(self.accept)
        ftr.addWidget(save_btn)
        root.addLayout(ftr)

        self._poll_timer = QTimer(self)
        self._poll_timer.timeout.connect(self._poll_key)
        self._refresh_btns()

    def _refresh_btns(self) -> None:
        if self._capturing_target == "toggle":
            self.toggle_btn.setText("Nhấn phím bất kỳ... (ESC hủy)")
            self.toggle_btn.setStyleSheet("background:#3b2f13; border:1px solid #fbbf24; color:#fde68a;")
        else:
            self.toggle_btn.setText(f"[ {vk_to_name(self.toggle_vk)} ]  —  Đổi phím")
            self.toggle_btn.setStyleSheet("")

        if self._capturing_target == "stop":
            self.stop_btn.setText("Nhấn phím bất kỳ... (ESC hủy)")
            self.stop_btn.setStyleSheet("background:#3b2f13; border:1px solid #fbbf24; color:#fde68a;")
        else:
            self.stop_btn.setText(f"[ {vk_to_name(self.stop_vk, 'END')} ]  —  Đổi phím")
            self.stop_btn.setStyleSheet("")

    def _start_capture(self, target: str) -> None:
        import time as _time

        self._capturing_target = target
        self._capture_ready_at = _time.perf_counter() + 0.18
        self.msg_lbl.setText("Đang lắng nghe... Hãy bấm phím bàn phím hoặc nút hông chuột (nhấn ESC để hủy).")
        self.msg_lbl.setStyleSheet("color: #fbbf24; font-size: 11px; font-weight: 700;")
        self._refresh_btns()
        if not self._poll_timer.isActive():
            self._poll_timer.start(25)

    def _poll_key(self) -> None:
        import time as _time

        if self._capturing_target is None or _time.perf_counter() < self._capture_ready_at:
            return

        status, vk, kname = poll_hotkey_capture()
        if status == "none":
            return

        if status == "cancel":
            self._capturing_target = None
            self._poll_timer.stop()
            self.msg_lbl.setText("Đã hủy thao tác đổi phím.")
            self.msg_lbl.setStyleSheet("color: #94a3b8; font-size: 11px;")
            self._refresh_btns()
            return

        if status == "reserved":
            self.msg_lbl.setText(f"Phím [{kname}] đang được tool dùng trong game! Hãy chọn phím khác (F2, ~, Mouse4...).")
            self.msg_lbl.setStyleSheet("color: #fb7185; font-size: 11px; font-weight: 700;")
            return

        if status == "ok":
            other_vk = self.stop_vk if self._capturing_target == "toggle" else self.toggle_vk
            if vk == other_vk:
                self.msg_lbl.setText(f"Phím [{kname}] đang trùng với phím kia! Hãy chọn phím khác.")
                self.msg_lbl.setStyleSheet("color: #fb7185; font-size: 11px; font-weight: 700;")
                return

            if self._capturing_target == "toggle":
                self.toggle_vk = vk
            else:
                self.stop_vk = vk
            self._capturing_target = None
            self._poll_timer.stop()
            self.msg_lbl.setText(f"✓ Đã nhận phím [{kname}]! Bấm 'Lưu cài đặt' để áp dụng.")
            self.msg_lbl.setStyleSheet("color: #4ade80; font-size: 11px; font-weight: 700;")
            self._refresh_btns()

    def _reset_defaults(self) -> None:
        self._capturing_target = None
        self._poll_timer.stop()
        self.toggle_vk = VK_F3
        self.stop_vk = VK_END
        self.hud_cb.setChecked(True)
        self.pos_combo.setCurrentIndex(0)
        self.msg_lbl.setText("Đã khôi phục mặc định: Bật/Tắt = F3, Dừng khẩn cấp = END.")
        self.msg_lbl.setStyleSheet("color: #38bdf8; font-size: 11px;")
        self._refresh_btns()

    def result_values(self) -> dict:
        pos_key = self._pos_items[self.pos_combo.currentIndex()][0]
        return {
            "toggle_vk": self.toggle_vk,
            "stop_vk": self.stop_vk,
            "mini_hud_enabled": self.hud_cb.isChecked(),
            "mini_hud_pos": pos_key,
        }

