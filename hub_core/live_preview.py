"""
Cửa sổ 🔴 LIVE XEM (Real-Time Multi-Monitor & CV Vision Preview) cho Map Turn Hub.
- Xem trực tiếp màn hình / cửa sổ FiveM mà tool đang quét (~12 FPS mượt nhẹ, đóng lại tốn 0% CPU).
- Tự ẩn chính cửa sổ Live Xem khỏi ảnh chụp MSS (WDA_EXCLUDEFROMCAPTURE trên Win10 2004+ / Win11).
- Vẽ trực tiếp vị trí nút CONFIRM, khung VÙNG HỒ, vòng tâm CÁ MỤC TIÊU, vùng quét [E], Minigame, HUD...
- Cho phép ĐỔI MÀN HÌNH NÓNG và CHẤM ĐIỂM CONFIRM / KÉO CHỌN VÙNG HỒ ngay trên khung video Live Xem
  (khắc phục 100% mọi lỗi lệch DPI, nhiều màn hình, màn phụ tọa độ âm, màn 2K / Laptop 16:10 / Ultrawide).
"""
from __future__ import annotations

import threading
import time
from typing import Callable, Optional

import cv2
import numpy as np
from PySide6.QtCore import QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen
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

from .turn_cau_ca import find_target_fish, is_minigame_active
from .win32_utils import (
    create_mss,
    get_global_monitor_idx,
    grab_bgr,
    list_all_monitors,
    resolve_fivem_viewport,
    scale_rect_1080,
    set_window_exclude_from_capture,
)


class LiveVideoCanvas(QWidget):
    """Khung hiển thị luồng video trực tiếp kèm chế độ chấm điểm / kéo chọn vùng ngay trên hình."""

    pointPicked = Signal(int, int, object)  # (phys_x, phys_y, base_rect_dict)
    rectPicked = Signal(object, object)     # (phys_region_dict, base_rect_dict)
    pickCancelled = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setMinimumSize(540, 310)
        self.setMouseTracking(True)
        self._qimg: Optional[QImage] = None
        self._frame_origin: dict = {"left": 0, "top": 0, "width": 1920, "height": 1080}
        self._vp_info: dict = {"left": 0, "top": 0, "width": 1920, "height": 1080}
        self._draw_rect = QRectF()

        self._pick_mode: Optional[str] = None  # None | "point" | "rect"
        self._hover_pos = QPoint(-1, -1)
        self._dragging = False
        self._drag_start = QPoint()
        self._drag_end = QPoint()

    @property
    def pick_mode(self) -> Optional[str]:
        return self._pick_mode

    def set_pick_mode(self, mode: Optional[str]) -> None:
        self._pick_mode = mode
        self._dragging = False
        if mode in ("point", "rect"):
            self.setCursor(Qt.CursorShape.CrossCursor)
            self.setFocus()
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()

    def update_frame(self, qimg: QImage, frame_origin: dict, vp_info: dict) -> None:
        self._qimg = qimg
        self._frame_origin = dict(frame_origin)
        self._vp_info = dict(vp_info)
        self.update()

    def _compute_draw_rect(self) -> QRectF:
        if self._qimg is None or self._qimg.isNull():
            return QRectF(0, 0, self.width(), self.height())
        cw, ch = float(self.width()), float(self.height())
        iw, ih = float(self._qimg.width()), float(self._qimg.height())
        if iw <= 0 or ih <= 0 or cw <= 0 or ch <= 0:
            return QRectF(0, 0, cw, ch)
        scale = min(cw / iw, ch / ih)
        dw, dh = iw * scale, ih * scale
        dx, dy = (cw - dw) * 0.5, (ch - dh) * 0.5
        return QRectF(dx, dy, dw, dh)

    def _widget_to_physical(self, pt: QPoint) -> Optional[tuple[int, int]]:
        if self._qimg is None or self._qimg.isNull():
            return None
        dr = self._compute_draw_rect()
        if dr.width() < 4 or dr.height() < 4:
            return None
        rx = (pt.x() - dr.left()) / dr.width()
        ry = (pt.y() - dr.top()) / dr.height()
        rx = max(0.0, min(1.0, rx))
        ry = max(0.0, min(1.0, ry))
        px = int(round(self._frame_origin["left"] + rx * self._frame_origin["width"]))
        py = int(round(self._frame_origin["top"] + ry * self._frame_origin["height"]))
        return px, py

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self._pick_mode is not None:
            self.set_pick_mode(None)
            self.pickCancelled.emit()
            return
        super().keyPressEvent(event)

    def mouseMoveEvent(self, event):
        pos = event.position().toPoint()
        self._hover_pos = pos
        if self._dragging:
            self._drag_end = pos
        if self._pick_mode is not None:
            self.update()
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton and self._pick_mode is not None:
            self.set_pick_mode(None)
            self.pickCancelled.emit()
            return

        if event.button() == Qt.MouseButton.LeftButton and self._pick_mode is not None:
            pos = event.position().toPoint()
            if self._pick_mode == "point":
                mapped = self._widget_to_physical(pos)
                if mapped is not None:
                    px, py = mapped
                    vp_copy = dict(self._vp_info)
                    self.set_pick_mode(None)
                    self.pointPicked.emit(px, py, vp_copy)
                return
            if self._pick_mode == "rect":
                self._dragging = True
                self._drag_start = pos
                self._drag_end = pos
                self.update()
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._pick_mode == "rect" and self._dragging:
            self._dragging = False
            self._drag_end = event.position().toPoint()
            p1 = self._widget_to_physical(self._drag_start)
            p2 = self._widget_to_physical(self._drag_end)
            self.set_pick_mode(None)
            if p1 is not None and p2 is not None:
                x1, x2 = sorted((p1[0], p2[0]))
                y1, y2 = sorted((p1[1], p2[1]))
                if (x2 - x1) >= 16 and (y2 - y1) >= 16:
                    reg = {"left": x1, "top": y1, "width": x2 - x1, "height": y2 - y1}
                    self.rectPicked.emit(reg, dict(self._vp_info))
                else:
                    self.pickCancelled.emit()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        p.fillRect(self.rect(), QColor("#070914"))

        if self._qimg is None or self._qimg.isNull():
            p.setPen(QColor("#7dd3fc"))
            p.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Đang kết nối luồng hình ảnh LIVE XEM...")
            p.end()
            return

        dr = self._compute_draw_rect()
        self._draw_rect = dr
        p.drawImage(dr, self._qimg)

        # Khung viền neon mảnh quanh vùng hình
        p.setPen(QPen(QColor(56, 189, 248, 130), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(dr)

        # Hiển thị hướng dẫn & con trỏ tọa độ khi đang ở chế độ Chấm điểm / Kéo vùng trên Live
        if self._pick_mode is not None:
            banner_txt = (
                "🎯 CLICK TRÁI trực tiếp lên nút CONFIRM trong hình bên dưới (Chuột phải / ESC để hủy)"
                if self._pick_mode == "point"
                else "🔲 NHẤN GIỮ & KÉO CHUỘT TRÁI bao quanh vùng cần quét trong hình (Chuột phải / ESC để hủy)"
            )
            p.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
            fm = p.fontMetrics()
            bw = min(self.width() - 16, fm.horizontalAdvance(banner_txt) + 28)
            brect = QRectF((self.width() - bw) * 0.5, 8.0, bw, 28.0)
            p.setBrush(QColor(15, 23, 42, 230))
            p.setPen(QPen(QColor("#f43f5e" if self._pick_mode == "point" else "#22c55e"), 1.5))
            p.drawRoundedRect(brect, 7.0, 7.0)
            p.setPen(QColor("#fde047"))
            p.drawText(brect, Qt.AlignmentFlag.AlignCenter, banner_txt)

            if self._hover_pos.x() >= 0:
                mapped = self._widget_to_physical(self._hover_pos)
                if mapped is not None:
                    hx, hy = self._hover_pos.x(), self._hover_pos.y()
                    p.setPen(QPen(QColor(250, 204, 21, 190), 1.0, Qt.PenStyle.DashLine))
                    p.drawLine(int(dr.left()), hy, int(dr.right()), hy)
                    p.drawLine(hx, int(dr.top()), hx, int(dr.bottom()))
                    coord_str = f"({mapped[0]}, {mapped[1]})"
                    p.setFont(QFont("Consolas", 9, QFont.Weight.Bold))
                    c_rect = QRectF(min(self.width() - 115, hx + 10), max(40, hy - 24), 108, 20)
                    p.setBrush(QColor(9, 12, 24, 220))
                    p.setPen(QPen(QColor("#38bdf8"), 1.0))
                    p.drawRoundedRect(c_rect, 4.0, 4.0)
                    p.setPen(QColor("#4ade80"))
                    p.drawText(c_rect, Qt.AlignmentFlag.AlignCenter, coord_str)

            if self._pick_mode == "rect" and self._dragging:
                sel = QRect(self._drag_start, self._drag_end).normalized()
                p.setPen(QPen(QColor("#00ff88"), 2.0))
                p.setBrush(QColor(0, 255, 136, 40))
                p.drawRect(sel)

        p.end()


class LivePreviewDialog(QDialog):
    """
    Cửa sổ 🔴 LIVE XEM đa màn hình cho Map Turn Hub:
    - Chạy luồng chụp riêng biệt chỉ khi mở cửa sổ (đóng lại = 0% CPU).
    - Đổi màn hình trực tiếp, làm mới danh sách màn nóng, phóng to vùng hồ/vùng quét,
      và chấm/kéo vùng trực tiếp ngay trên khung hình Live.
    """

    frameReady = Signal(QImage, object, object, str)

    def __init__(
        self,
        parent: QWidget,
        get_selected_turn: Callable[[], str],
        workers: dict,
        on_monitor_selected: Callable[[int], None],
        on_refresh_monitors: Callable[[], list[tuple[int, dict, bool]]],
        on_apply_point: Callable[[str, int, int, dict], None],
        on_apply_rect: Callable[[str, dict, dict], None],
        on_reset_auto: Callable[[str], None],
        on_screen_snip: Callable[[str], None],
    ):
        super().__init__(parent)
        self.setWindowTitle("🔴 LIVE XEM — Trực Tiếp Màn Hình & Vùng Quét")
        self.resize(820, 560)
        self.setMinimumSize(620, 420)

        self._get_selected_turn = get_selected_turn
        self._workers = workers
        self._on_monitor_selected = on_monitor_selected
        self._on_refresh_monitors = on_refresh_monitors
        self._on_apply_point = on_apply_point
        self._on_apply_rect = on_apply_rect
        self._on_reset_auto = on_reset_auto
        self._on_screen_snip = on_screen_snip

        self._paused = False
        self._zoom_roi = False
        self._exclude_capture = True
        self._stop_worker = threading.Event()
        self._capture_thread: Optional[threading.Thread] = None

        self.setStyleSheet(
            """
            QDialog {
                background: #0b0e1f;
                color: #e6ecff;
                font-family: "Segoe UI";
            }
            QFrame#BarCard {
                background: #121735;
                border: 1px solid #313b78;
                border-radius: 9px;
            }
            QLabel {
                color: #dbe4ff;
                font-size: 12px;
            }
            QLabel#LiveBadge {
                background: rgba(239, 68, 68, 0.18);
                border: 1px solid #ef4444;
                border-radius: 7px;
                color: #fca5a5;
                font-weight: 800;
                padding: 2px 8px;
            }
            QLabel#InfoPill {
                background: rgba(16, 185, 129, 0.14);
                border: 1px solid rgba(52, 211, 153, 0.45);
                border-radius: 7px;
                color: #4ade80;
                font-weight: 700;
                padding: 2px 9px;
                font-size: 11px;
            }
            QPushButton {
                background: #1b224a;
                border: 1px solid rgba(129, 140, 248, 0.42);
                border-radius: 7px;
                color: #eef2ff;
                font-weight: 600;
                font-size: 11.5px;
                padding: 4px 10px;
            }
            QPushButton:hover {
                background: #28326b;
                border-color: #38bdf8;
                color: #ffffff;
            }
            QPushButton#PrimaryLiveBtn {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6d28d9, stop:1 #2563eb);
                border: 1px solid #c4b5fd;
                font-weight: 700;
            }
            QPushButton#PrimaryLiveBtn:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #7c3aed, stop:1 #3b82f6);
            }
            QComboBox {
                background: #161c3d;
                border: 1px solid rgba(129, 140, 248, 0.45);
                border-radius: 7px;
                color: #eef2ff;
                padding: 3px 8px;
                font-size: 11.5px;
                font-weight: 600;
            }
            QComboBox QAbstractItemView {
                background: #11152e;
                color: #eef2ff;
                selection-background-color: #5b21b6;
            }
            QCheckBox {
                color: #cbd5f5;
                font-size: 11.5px;
                font-weight: 600;
            }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 10)
        root.setSpacing(6)

        # ── Hàng 1: Chọn Màn Hình + Làm mới + Chế độ Zoom + Trạng thái Live ──
        top_card = QFrame()
        top_card.setObjectName("BarCard")
        r1 = QHBoxLayout(top_card)
        r1.setContentsMargins(9, 6, 9, 6)
        r1.setSpacing(6)

        self.live_badge = QLabel("🔴 LIVE")
        self.live_badge.setObjectName("LiveBadge")
        r1.addWidget(self.live_badge)

        r1.addWidget(QLabel("Màn:"))
        self.mon_combo = QComboBox()
        self.mon_combo.setMinimumWidth(195)
        self.mon_combo.currentIndexChanged.connect(self._handle_mon_combo)
        r1.addWidget(self.mon_combo)

        refresh_btn = QPushButton("🔄 Quét lại màn")
        refresh_btn.setToolTip("Cập nhật ngay danh sách màn hình khi vừa cắm/rút hoặc đổi màn mới")
        refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_btn.clicked.connect(self.reload_monitors_ui)
        r1.addWidget(refresh_btn)

        self.view_combo = QComboBox()
        self.view_combo.addItems(["Toàn màn game (Viewport)", "Phóng to Vùng Quét / Hồ (Zoom)"])
        self.view_combo.currentIndexChanged.connect(self._on_view_mode_changed)
        r1.addWidget(self.view_combo)

        self.pause_btn = QPushButton("⏸ Tạm dừng")
        self.pause_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pause_btn.clicked.connect(self._toggle_pause)
        r1.addWidget(self.pause_btn)

        r1.addStretch()

        self.topmost_cb = QCheckBox("📌 Ghim nổi")
        self.topmost_cb.setToolTip("Giữ cửa sổ Live Xem nổi trên cùng khi vào game căn chỉnh")
        self.topmost_cb.toggled.connect(self._toggle_topmost)
        r1.addWidget(self.topmost_cb)

        root.addWidget(top_card)

        # ── Hàng 2: Công cụ căn chỉnh nhanh trực tiếp ngay trên khung Live ──
        act_card = QFrame()
        act_card.setObjectName("BarCard")
        r2 = QHBoxLayout(act_card)
        r2.setContentsMargins(9, 5, 9, 5)
        r2.setSpacing(6)

        self.pick_pt_btn = QPushButton("🎯 Chấm CONFIRM trên Live")
        self.pick_pt_btn.setObjectName("PrimaryLiveBtn")
        self.pick_pt_btn.setToolTip("Click trực tiếp vào nút CONFIRM ngay trong hình Live bên dưới!")
        self.pick_pt_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pick_pt_btn.clicked.connect(self._start_pick_point)
        r2.addWidget(self.pick_pt_btn)

        self.pick_rect_btn = QPushButton("🔲 Kéo VÙNG HỒ / QUÉT trên Live")
        self.pick_rect_btn.setObjectName("PrimaryLiveBtn")
        self.pick_rect_btn.setToolTip("Kéo khung chọn vùng hồ nước / vùng quét ngay trên hình Live bên dưới!")
        self.pick_rect_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pick_rect_btn.clicked.connect(self._start_pick_rect)
        r2.addWidget(self.pick_rect_btn)

        self.snip_real_btn = QPushButton("🖥 Kéo trên màn thật")
        self.snip_real_btn.setToolTip("Mở lớp phủ kéo chọn trực tiếp trên tất cả màn hình thật")
        self.snip_real_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.snip_real_btn.clicked.connect(lambda: self._on_screen_snip(self._get_selected_turn()))
        r2.addWidget(self.snip_real_btn)

        self.reset_auto_btn = QPushButton("↺ Tự động theo màn")
        self.reset_auto_btn.setToolTip("Đặt lại Auto-Scale tự động co giãn theo màn hình hiện tại")
        self.reset_auto_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset_auto_btn.clicked.connect(lambda: self._on_reset_auto(self._get_selected_turn()))
        r2.addWidget(self.reset_auto_btn)

        r2.addStretch()
        self.info_pill = QLabel("Đang khởi tạo...")
        self.info_pill.setObjectName("InfoPill")
        r2.addWidget(self.info_pill)

        root.addWidget(act_card)

        # ── Khung Video Live ──
        self.canvas = LiveVideoCanvas(self)
        self.canvas.pointPicked.connect(self._on_canvas_point_picked)
        self.canvas.rectPicked.connect(self._on_canvas_rect_picked)
        self.canvas.pickCancelled.connect(self._refresh_action_buttons)
        root.addWidget(self.canvas, 1)

        self.frameReady.connect(self._on_frame_ready)
        self.reload_monitors_ui(sync_only=True)
        self._refresh_action_buttons()

    def reload_monitors_ui(self, sync_only: bool = False) -> None:
        mons = list_all_monitors(force_refresh=not sync_only) if sync_only else self._on_refresh_monitors()
        labels = ["Tự động (bám theo FiveM)"] + [
            f"Màn {idx} ({m['width']}x{m['height']}{' - Chính' if pri else ''})"
            for idx, m, pri in mons
        ]
        cur = get_global_monitor_idx()
        self.mon_combo.blockSignals(True)
        self.mon_combo.clear()
        self.mon_combo.addItems(labels)
        self.mon_combo.setCurrentIndex(cur if 0 <= cur < len(labels) else 0)
        self.mon_combo.blockSignals(False)

    def sync_selected_monitor(self, mon_idx: int) -> None:
        if 0 <= mon_idx < self.mon_combo.count():
            self.mon_combo.blockSignals(True)
            self.mon_combo.setCurrentIndex(mon_idx)
            self.mon_combo.blockSignals(False)

    def sync_turn_context(self) -> None:
        self.canvas.set_pick_mode(None)
        self._refresh_action_buttons()

    def _refresh_action_buttons(self) -> None:
        tid = self._get_selected_turn()
        self.pick_pt_btn.setVisible(tid == "cau_ca")
        if tid == "cau_ca":
            self.pick_rect_btn.setText("🔲 Kéo VÙNG HỒ trên Live")
        elif tid in ("vat_sua_bo", "chat_cay"):
            self.pick_rect_btn.setText("🔲 Kéo VÙNG [E] trên Live")
        elif tid == "audition":
            self.pick_rect_btn.setText("🔲 Kéo HUD Ăn/Uống trên Live")
        else:
            self.pick_rect_btn.setText("🔲 Kéo vùng trên Live")
        self.pick_rect_btn.setVisible(tid in ("cau_ca", "vat_sua_bo", "chat_cay", "audition"))
        self.snip_real_btn.setVisible(tid in ("cau_ca", "vat_sua_bo", "chat_cay", "audition"))

    def _handle_mon_combo(self, pos: int) -> None:
        idx = max(0, int(pos))
        self._on_monitor_selected(idx)

    def _on_view_mode_changed(self, idx: int) -> None:
        self._zoom_roi = idx == 1

    def _toggle_pause(self) -> None:
        self._paused = not self._paused
        if self._paused:
            self.pause_btn.setText("▶ Tiếp tục")
            self.live_badge.setText("⏸ ĐÃ DỪNG HÌNH")
        else:
            self.pause_btn.setText("⏸ Tạm dừng")
            self.live_badge.setText("🔴 LIVE")

    def _toggle_topmost(self, checked: bool) -> None:
        flags = self.windowFlags()
        if checked:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        else:
            flags &= ~Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.show()
        set_window_exclude_from_capture(int(self.winId()), self._exclude_capture)

    def _start_pick_point(self) -> None:
        if self._zoom_roi:
            self.view_combo.setCurrentIndex(0)
        self.canvas.set_pick_mode("point")

    def _start_pick_rect(self) -> None:
        if self._zoom_roi:
            self.view_combo.setCurrentIndex(0)
        self.canvas.set_pick_mode("rect")

    def _on_canvas_point_picked(self, px: int, py: int, vp_info: dict) -> None:
        self._on_apply_point(self._get_selected_turn(), px, py, vp_info)

    def _on_canvas_rect_picked(self, reg: dict, vp_info: dict) -> None:
        self._on_apply_rect(self._get_selected_turn(), reg, vp_info)

    def showEvent(self, event):
        super().showEvent(event)
        set_window_exclude_from_capture(int(self.winId()), self._exclude_capture)
        self.reload_monitors_ui(sync_only=True)
        self._refresh_action_buttons()
        self._start_stream()

    def closeEvent(self, event):
        self._stop_stream()
        self.canvas.set_pick_mode(None)
        super().closeEvent(event)

    def hideEvent(self, event):
        if not self.isVisible():
            self._stop_stream()
        super().hideEvent(event)

    def _start_stream(self) -> None:
        if self._capture_thread is not None and self._capture_thread.is_alive():
            return
        self._stop_worker.clear()
        self._capture_thread = threading.Thread(target=self._capture_loop, daemon=True)
        self._capture_thread.start()

    def _stop_stream(self) -> None:
        self._stop_worker.set()

    def _on_frame_ready(self, qimg: QImage, origin: dict, vp_info: dict, status_str: str) -> None:
        if not self.isVisible():
            return
        self.info_pill.setText(status_str)
        self.canvas.update_frame(qimg, origin, vp_info)

    # ── Luồng chụp & vẽ overlay CV trực tiếp (~12 FPS) ──
    def _capture_loop(self) -> None:
        with create_mss() as sct:
            while not self._stop_worker.is_set():
                t0 = time.perf_counter()
                if self._paused:
                    self._stop_worker.wait(0.10)
                    continue
                try:
                    tid = self._get_selected_turn()
                    vp = resolve_fivem_viewport(sct)
                    qimg, origin, status_txt = self._grab_and_annotate(sct, tid, vp)
                    if qimg is not None:
                        self.frameReady.emit(qimg, origin, vp, status_txt)
                except Exception:
                    pass
                elapsed = time.perf_counter() - t0
                wait_s = max(0.035, 0.082 - elapsed)
                self._stop_worker.wait(wait_s)

    def _grab_and_annotate(
        self, sct, tid: str, vp: dict
    ) -> tuple[Optional[QImage], dict, str]:
        vx, vy, vw, vh = vp["left"], vp["top"], vp["width"], vp["height"]
        mon_idx = vp.get("mon_idx", 1)
        has_fivem = bool(vp.get("hwnd"))

        # Xác định vùng ROI trọng tâm của turn hiện tại (để vẽ khung & hỗ trợ chế độ Zoom)
        zoom_reg = None
        extra_tag = ""

        if tid == "cau_ca":
            w_cc = self._workers["cau_ca"]
            _hw, (cx, cy), roi_mon, fish_scale, vp_cc = w_cc.resolve_targets(sct)
            vp = vp_cc
            vx, vy, vw, vh = vp["left"], vp["top"], vp["width"], vp["height"]
            mon_idx = vp.get("mon_idx", 1)
            has_fivem = bool(vp.get("hwnd"))
            zoom_reg = roi_mon

            if self._zoom_roi:
                roi_raw = grab_bgr(sct, roi_mon)
                if roi_raw is None:
                    return None, roi_mon, f"Màn {mon_idx} | Không chụp được vùng hồ"
                vis = np.ascontiguousarray(roi_raw)
                lake_on = is_minigame_active(vis, fish_scale)
                fish_pt = (
                    find_target_fish(
                        vis,
                        roi_mon["left"],
                        roi_mon["top"],
                        roi_mon["width"],
                        roi_mon["height"],
                        w_cc.offset_x,
                        w_cc.offset_y,
                        scale=fish_scale,
                    )
                    if lake_on
                    else None
                )
                col_b = (0, 255, 120) if lake_on else (255, 200, 0)
                cv2.rectangle(vis, (1, 1), (vis.shape[1] - 2, vis.shape[0] - 2), col_b, 2)
                if fish_pt is not None:
                    fx_l = fish_pt[0] - roi_mon["left"]
                    fy_l = fish_pt[1] - roi_mon["top"]
                    r_px = max(6, int(round(10 * fish_scale)))
                    cv2.circle(vis, (fx_l, fy_l), r_px, (0, 255, 255), 2)
                    cv2.drawMarker(vis, (fx_l, fy_l), (0, 80, 255), cv2.MARKER_CROSS, r_px * 2, 2)
                    extra_tag = f" | 🎯 CÁ ({fish_pt[0]},{fish_pt[1]})"
                else:
                    extra_tag = " | ✔ THẤY HỒ NƯỚC!" if lake_on else " | Đang chờ hồ..."
                status_str = f"Màn {mon_idx} ({vw}×{vh}) | Zoom Hồ {roi_mon['width']}×{roi_mon['height']}{extra_tag}"
                return self._bgr_to_qimage(vis), roi_mon, status_str

        elif tid == "vat_sua_bo":
            w_vsb = self._workers["vat_sua_bo"]
            mon_idx, vp = w_vsb.get_active_viewport(sct) if hasattr(w_vsb, "get_active_viewport") else (vp["mon_idx"], vp)
            vx, vy, vw, vh = vp["left"], vp["top"], vp["width"], vp["height"]
            zoom_reg = w_vsb.get_roi_e(vp, sct)
        elif tid == "chat_cay":
            w_ccay = self._workers["chat_cay"]
            zoom_reg = w_ccay.get_roi_e(vp, sct)
        elif tid == "audition":
            zoom_reg = scale_rect_1080(vp, 560, 790, 1360, 1025)
        elif tid == "speed_rhythm":
            zoom_reg = {
                "left": vx,
                "top": vy + int(vh * 0.70),
                "width": vw,
                "height": max(40, vh - int(vh * 0.70)),
            }

        if self._zoom_roi and zoom_reg is not None:
            z_raw = grab_bgr(sct, zoom_reg)
            if z_raw is None:
                return None, zoom_reg, f"Màn {mon_idx} | Không chụp được vùng Zoom"
            vis_z = np.ascontiguousarray(z_raw)
            cv2.rectangle(vis_z, (1, 1), (vis_z.shape[1] - 2, vis_z.shape[0] - 2), (0, 255, 140), 2)
            status_str = f"Màn {mon_idx} ({vw}×{vh}) | Zoom {zoom_reg['width']}×{zoom_reg['height']}"
            return self._bgr_to_qimage(vis_z), zoom_reg, status_str

        # ── Chụp toàn khung Viewport đang chọn ──
        full_raw = grab_bgr(sct, {"left": vx, "top": vy, "width": vw, "height": vh})
        if full_raw is None:
            return None, vp, f"Màn {mon_idx} | Chưa chụp được khung hình"

        # Thu nhỏ thông minh xuống chiều rộng <= 960px trước khi vẽ chữ để vừa sắc nét vừa siêu nhẹ (<2ms)
        fh, fw = full_raw.shape[:2]
        disp_scale = min(1.0, 960.0 / float(max(1, fw)))
        if disp_scale < 0.99:
            dw = max(64, int(round(fw * disp_scale)))
            dh = max(64, int(round(fh * disp_scale)))
            vis = cv2.resize(full_raw, (dw, dh), interpolation=cv2.INTER_AREA)
        else:
            vis = np.ascontiguousarray(full_raw)
            disp_scale = 1.0

        def _to_vis(px: int, py: int) -> tuple[int, int]:
            return int(round((px - vx) * disp_scale)), int(round((py - vy) * disp_scale))

        def _rect_to_vis(r: dict) -> tuple[int, int, int, int]:
            x1, y1 = _to_vis(r["left"], r["top"])
            x2, y2 = _to_vis(r["left"] + r["width"], r["top"] + r["height"])
            return x1, y1, x2, y2

        # Cảnh báo ngay nếu màn hình đen (do để Exclusive Fullscreen thay vì Windowed Borderless)
        bright = float(vis[::8, ::8].mean())
        if bright < 4.5:
            cv2.putText(
                vis,
                "CANH BAO ANH DEN: Hay doi FiveM sang Windowed Borderless!",
                (20, max(36, vis.shape[0] // 2)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.72,
                (0, 0, 255),
                2,
                cv2.LINE_AA,
            )

        # Vẽ overlay chi tiết theo từng Turn
        if tid == "cau_ca":
            w_cc = self._workers["cau_ca"]
            _hw, (cx, cy), roi_mon, fish_scale, _ = w_cc.resolve_targets(sct)

            # Cắt trực tiếp vùng hồ từ full_raw để nhận diện cá realtime không tốn thêm lần chụp thứ 2!
            rx0 = max(0, roi_mon["left"] - vx)
            ry0 = max(0, roi_mon["top"] - vy)
            rx1 = min(fw, rx0 + roi_mon["width"])
            ry1 = min(fh, ry0 + roi_mon["height"])
            roi_patch = full_raw[ry0:ry1, rx0:rx1] if (rx1 > rx0 + 10 and ry1 > ry0 + 10) else None

            lake_on = is_minigame_active(roi_patch, fish_scale) if roi_patch is not None else False
            fish_pt = (
                find_target_fish(
                    roi_patch,
                    vx + rx0,
                    vy + ry0,
                    rx1 - rx0,
                    ry1 - ry0,
                    w_cc.offset_x,
                    w_cc.offset_y,
                    scale=fish_scale,
                )
                if (lake_on and roi_patch is not None)
                else None
            )

            # 1) Điểm CONFIRM
            vcx, vcy = _to_vis(cx, cy)
            cv2.circle(vis, (vcx, vcy), 11, (220, 60, 255), 2, cv2.LINE_AA)
            cv2.drawMarker(vis, (vcx, vcy), (120, 255, 255), cv2.MARKER_CROSS, 22, 2)
            self._put_tag(vis, f"CONFIRM ({cx},{cy})", vcx + 12, vcy - 8, (220, 60, 255))

            # 2) Khung VÙNG HỒ
            x1, y1, x2, y2 = _rect_to_vis(roi_mon)
            lake_col = (0, 255, 110) if lake_on else (255, 210, 40)
            cv2.rectangle(vis, (x1, y1), (x2, y2), lake_col, 2)
            lbl_lake = "HO NUOC: DANG BAT CA!" if lake_on else f"VUNG HO ({roi_mon['width']}x{roi_mon['height']})"
            self._put_tag(vis, lbl_lake, x1, max(20, y1 - 8), lake_col)

            # 3) Tâm CÁ MỤC TIÊU
            if fish_pt is not None:
                vfx, vfy = _to_vis(fish_pt[0], fish_pt[1])
                cv2.circle(vis, (vfx, vfy), 10, (0, 255, 255), 2, cv2.LINE_AA)
                cv2.drawMarker(vis, (vfx, vfy), (0, 70, 255), cv2.MARKER_CROSS, 18, 2)
                self._put_tag(vis, f"CA ({fish_pt[0]},{fish_pt[1]})", vfx + 10, vfy + 16, (0, 255, 255))
                extra_tag = f" | 🎯 Cá ({fish_pt[0]},{fish_pt[1]})"
            else:
                extra_tag = " | ✔ Thấy Hồ!" if lake_on else " | Chờ Hồ"

        elif tid == "vat_sua_bo":
            w_vsb = self._workers["vat_sua_bo"]
            roi_e = w_vsb.get_roi_e(vp, sct)
            roi_mg = w_vsb.get_mg_region(vp, sct)
            ex1, ey1, ex2, ey2 = _rect_to_vis(roi_e)
            mx1, my1, mx2, my2 = _rect_to_vis(roi_mg)
            cv2.rectangle(vis, (ex1, ey1), (ex2, ey2), (0, 255, 110), 2)
            self._put_tag(vis, f"VUNG [E] ({roi_e['width']}x{roi_e['height']})", ex1, max(20, ey1 - 8), (0, 255, 110))
            cv2.rectangle(vis, (mx1, my1), (mx2, my2), (240, 100, 255), 2)
            self._put_tag(vis, "VONG MINIGAME WASD", mx1, max(20, my1 - 8), (240, 100, 255))

        elif tid == "chat_cay":
            w_ccay = self._workers["chat_cay"]
            roi_e = w_ccay.get_roi_e(vp, sct)
            ex1, ey1, ex2, ey2 = _rect_to_vis(roi_e)
            cv2.rectangle(vis, (ex1, ey1), (ex2, ey2), (0, 255, 110), 2)
            self._put_tag(vis, f"VUNG [E] CHAT CAY ({roi_e['width']}x{roi_e['height']})", ex1, max(20, ey1 - 8), (0, 255, 110))

        elif tid == "audition":
            if zoom_reg is not None:
                ax1, ay1, ax2, ay2 = _rect_to_vis(zoom_reg)
                cv2.rectangle(vis, (ax1, ay1), (ax2, ay2), (255, 210, 50), 2)
                self._put_tag(vis, "KHUNG MUI TEN & THANH BI SPACE", ax1, max(20, ay1 - 8), (255, 210, 50))
            w_aud = self._workers["audition"]
            hud_r = getattr(w_aud, "meal_hud_region", None)
            if hud_r:
                hr = scale_rect_1080(vp, *hud_r)
                hx1, hy1, hx2, hy2 = _rect_to_vis(hr)
                cv2.rectangle(vis, (hx1, hy1), (hx2, hy2), (80, 255, 140), 2)
                self._put_tag(vis, "HUD AN/UONG", hx1, max(20, hy1 - 8), (80, 255, 140))

        elif tid == "speed_rhythm" and zoom_reg is not None:
            sx1, sy1, sx2, sy2 = _rect_to_vis(zoom_reg)
            cv2.rectangle(vis, (sx1, sy1), (sx2, sy2), (255, 200, 40), 2)
            self._put_tag(vis, "VUNG DO 3 LAN SPEED RHYTHM", sx1 + 8, max(20, sy1 - 8), (255, 200, 40))

        # Thanh tiêu đề góc trên trái trên hình
        fivem_txt = "FiveM: OK" if has_fivem else "Chua mo FiveM (Quet Man Hinh)"
        hdr = f"MAN {mon_idx} | {vw}x{vh} @ ({vx},{vy}) | {fivem_txt}"
        self._put_tag(vis, hdr, 10, 22, (80, 230, 255))

        origin_rect = {"left": vx, "top": vy, "width": vw, "height": vh}
        status_pill = f"Màn {mon_idx}: {vw}×{vh} @ ({vx},{vy}) | {'FiveM ✓' if has_fivem else 'Màn hình'}{extra_tag}"
        return self._bgr_to_qimage(vis), origin_rect, status_pill

    @staticmethod
    def _put_tag(img: np.ndarray, text: str, x: int, y: int, bgr_col: tuple[int, int, int]) -> None:
        h, w = img.shape[:2]
        tx = max(6, min(w - 160, int(x)))
        ty = max(18, min(h - 8, int(y)))
        cv2.putText(img, text, (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(img, text, (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.50, bgr_col, 1, cv2.LINE_AA)

    @staticmethod
    def _bgr_to_qimage(bgr: np.ndarray) -> QImage:
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        return QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888).copy()
