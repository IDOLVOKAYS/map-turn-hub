"""
========================================================================
  MAP TURN HUB - GOM TẤT CẢ 8 TURN VỀ 1 GIAO DIỆN CYBERPUNK NEON (F3)
========================================================================
- Chọn turn ở cột trái -> Ấn F3 để BẬT / TẮT turn đang chọn.
- Hỗ trợ thu phóng thông minh (nút - / + trên thanh tiêu đề, Ctrl+Cuộn chuột,
  hoặc kéo viền/góc cửa sổ để tự động canh chỉnh lại toàn bộ giao diện).
"""
from __future__ import annotations

import ctypes
import html
import json
import os
import queue
import sys
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

# Lưu ý: Qt6 tự động bật DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 khi khởi tạo QApplication
# (không gọi SetProcessDpiAwareness trước đó để tránh xung đột Access Denied của Qt).

import cv2
import numpy as np
from PySide6.QtCore import QEvent, QPoint, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QGuiApplication, QIcon, QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from hub_core.cyber_widgets import (
    CyberCheckBox,
    CyberHeroButton,
    CyberNavButton,
    CyberRootFrame,
    CyberSettingsDialog,
    MiniHudOverlay,
    NeonMLogoWidget,
    NeonToggleSwitch,
    ScreenSnipper,
    make_turn_icon,
    make_ui_pixmap,
)
from hub_core.audition_needs import (
    DEFAULT_MEAL_HUD_REGION,
    LOW_NEED,
    MEAL_HUD_INTERVAL_SECONDS,
    MEAL_TARGET,
    MEAL_WAIT_SECONDS,
    MealHudRegion,
    MealReading,
    meal_hud_region_from_screen,
    parse_meal_hud_region,
    read_food_water,
)
from hub_core.audition_room import TPL_ROOM_INFO, TPL_SONG_INROOM
from hub_core.live_preview import LivePreviewDialog
from hub_core.turn_audition import AuditionTurnWorker
from hub_core.turn_cau_ca import CauCaTurnWorker
from hub_core.turn_chat_cay import (
    SCAN_CHECK_PATH as CCAY_SCAN_CHECK_PATH,
    TEMPLATE_PATH as CCAY_TEMPLATE_PATH,
    ChatCayTurnWorker,
    get_chat_cay_monitor,
    load_chat_cay_config,
    save_chat_cay_config,
)
from hub_core.turn_dam_boc import DamBocTurnWorker
from hub_core.turn_mo_rac import MoRacTurnWorker
from hub_core.turn_ra_xe import RaXeTurnWorker
from hub_core.turn_speed_rhythm import SpeedRhythmTurnWorker
from hub_core.turn_vat_sua_bo import (
    SCAN_CHECK_PATH as VSB_SCAN_CHECK_PATH,
    TEMPLATE_PATH,
    VatSuaBoTurnWorker,
    get_game_monitor,
    list_monitors,
    load_config,
    save_config,
)
from hub_core.win32_utils import (
    VK_END,
    VK_F3,
    VK_F4,
    VK_F9,
    VK_F10,
    VK_OEM_4,
    VK_OEM_6,
    create_mss,
    get_global_monitor_idx,
    grab_bgr,
    is_admin,
    list_all_monitors,
    resolve_fivem_viewport,
    set_global_monitor_idx,
    user32,
    vk_to_name,
)

HUB_SETTINGS_PATH = Path(__file__).resolve().parent / "hub_settings.json"
BASE_W = 980
BASE_H = 815
MIN_SCALE = 0.62
MAX_SCALE = 1.20
DEFAULT_SCALE = 0.80
ZOOM_PRESETS = [0.65, 0.80, 1.00]


def load_hub_settings() -> dict:
    if HUB_SETTINGS_PATH.exists():
        try:
            with open(HUB_SETTINGS_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"ui_scale": DEFAULT_SCALE}


def save_hub_settings(data: dict) -> None:
    try:
        with open(HUB_SETTINGS_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


TURN_META = [
    {
        "id": "audition",
        "nav_label": "Audition V3",
        "title_main": "AUTO AUDITION",
        "title_accent": "V3",
        "plain_title": "AUTO AUDITION V3",
        "desc_template": (
            'Nhận diện mũi tên  •  Nút Đỏ đảo chiều  •  Canh bi bấm '
            '<span style="background:#1c2142; color:#c4b5fd; border:1px solid #6366f1; '
            'padding:1px 5px; border-radius:4px; font-weight:600;">SPACE</span> tự động.'
        ),
        "settings_title": "Cài đặt Audition V3",
    },
    {
        "id": "speed_rhythm",
        "nav_label": "Speed Rhythm V2",
        "title_main": "AUTO SPEED RHYTHM",
        "title_accent": "V2",
        "plain_title": "AUTO SPEED RHYTHM V2",
        "desc_template": (
            'Hồi quy vạch Laser 3 làn  •  Bắn phím '
            '<span style="background:#1c2142; color:#c4b5fd; border:1px solid #6366f1; '
            'padding:1px 5px; border-radius:4px; font-weight:600;">↑ ↓ ← → SPACE</span> '
            'chuẩn ms  •  Auto-Tune Perfect.'
        ),
        "settings_title": "Cài đặt Speed Rhythm V2 (PRO V3)",
    },
    {
        "id": "vat_sua_bo",
        "nav_label": "Vắt Sữa Bò [E]",
        "title_main": "AUTO VẮT SỮA BÒ",
        "title_accent": "[E]",
        "plain_title": "AUTO VẮT SỮA BÒ [E]",
        "desc_template": (
            'Tự động quét chữ '
            '<span style="background:#1c2142; color:#c4b5fd; border:1px solid #6366f1; '
            'padding:1px 5px; border-radius:4px; font-weight:600;">E</span> '
            'và giải minigame vòng tròn W / A / S / D.'
        ),
        "settings_title": "Cài đặt Vắt Sữa Bò [E]",
    },
    {
        "id": "cau_ca",
        "nav_label": "Câu Cá V3",
        "title_main": "AUTO CÂU CÁ",
        "title_accent": "V3",
        "plain_title": "AUTO CÂU CÁ V3",
        "desc_template": (
            'Nhấn phím '
            '<span style="background:#1c2142; color:#c4b5fd; border:1px solid #6366f1; '
            'padding:1px 5px; border-radius:4px; font-weight:600;">4</span> '
            '• Click Confirm  •  Quét hồ nước & bám chuột theo cá.'
        ),
        "settings_title": "Cài đặt Câu Cá V3",
    },
    {
        "id": "dam_boc",
        "nav_label": "Đấm Bốc",
        "title_main": "AUTO ĐẤM BỐC",
        "title_accent": "PRO",
        "plain_title": "AUTO ĐẤM BỐC",
        "desc_template": (
            'Tự click Bắt đầu  •  Quét 1ms bấm '
            '<span style="background:#1c2142; color:#c4b5fd; border:1px solid #6366f1; '
            'padding:1px 5px; border-radius:4px; font-weight:600;">Q / D</span> '
            'cực nhanh  •  Tự click Tập tiếp.'
        ),
        "settings_title": "Cài đặt Đấm Bốc (Bao Đấm)",
    },
    {
        "id": "mo_rac",
        "nav_label": "Mở Rác (Auto E)",
        "title_main": "AUTO MỞ RÁC",
        "title_accent": "[E]",
        "plain_title": "AUTO MỞ RÁC (AUTO E)",
        "desc_template": (
            'Tự động nhấn giữ phím '
            '<span style="background:#1c2142; color:#c4b5fd; border:1px solid #6366f1; '
            'padding:1px 5px; border-radius:4px; font-weight:600;">E</span> '
            'chuẩn DirectInput theo chu kỳ 5 giây.'
        ),
        "settings_title": "Cài đặt Mở Rác (Auto E)",
    },
    {
        "id": "chat_cay",
        "nav_label": "Chặt Cây [E]",
        "title_main": "AUTO CHẶT CÂY",
        "title_accent": "PRO",
        "plain_title": "AUTO CHẶT CÂY [E]",
        "desc_template": (
            'Tự quét chữ '
            '<span style="background:#1c2142; color:#c4b5fd; border:1px solid #6366f1; '
            'padding:1px 5px; border-radius:4px; font-weight:600;">E</span> '
            'chặt cây  •  Tự mở túi kéo gỗ xuống ĐỒ DƯỚI ĐẤT khi đầy.'
        ),
        "settings_title": "Cài đặt Chặt Cây PRO [E]",
    },
    {
        "id": "ra_xe",
        "nav_label": "Rã Xe Max",
        "title_main": "AUTO RÃ XE",
        "title_accent": "MAX",
        "plain_title": "AUTO RÃ XE MAX",
        "desc_template": (
            'Auto lăn chuột xuống siêu tốc theo nhịp  •  Phím '
            '<span style="background:#1c2142; color:#c4b5fd; border:1px solid #6366f1; '
            'padding:1px 5px; border-radius:4px; font-weight:600;">[ / ]</span> chỉnh nấc, '
            '<span style="background:#1c2142; color:#c4b5fd; border:1px solid #6366f1; '
            'padding:1px 5px; border-radius:4px; font-weight:600;">- / =</span> chỉnh nhịp.'
        ),
        "settings_title": "Cài đặt Rã Xe Max (Auto Lăn Chuột)",
    },
]


def _px(val: float, s: float, minimum: int = 1) -> int:
    return max(minimum, int(round(val * s)))


def build_cyber_qss(s: float) -> str:
    """Generate scale-proportional neon cyberpunk stylesheet."""
    f_body = _px(12, s, 9)
    f_small = _px(11, s, 8)
    f_log = _px(11, s, 8)
    r_card = _px(12, s, 7)
    r_sub = _px(9, s, 6)
    r_btn = _px(8, s, 5)
    groove_h = _px(7, s, 5)
    handle_d = _px(15, s, 11)
    handle_m = -max(4, int(round((handle_d - groove_h) / 2.0 + 1)))

    return f"""
QWidget {{
    font-family: "Segoe UI", sans-serif;
    color: #e6ecff;
    font-size: {f_body}px;
}}

QPushButton#TitleBtn {{
    background: transparent;
    border: none;
    color: #9aa7cc;
    font-size: {_px(12, s, 10)}px;
    border-radius: 5px;
}}
QPushButton#TitleBtn:hover {{
    background: rgba(139, 92, 246, 0.24);
    color: #ffffff;
}}
QPushButton#TitleCloseBtn {{
    background: transparent;
    border: none;
    color: #9aa7cc;
    font-size: {_px(12, s, 10)}px;
    border-radius: 5px;
}}
QPushButton#TitleCloseBtn:hover {{
    background: #e11d48;
    color: #ffffff;
}}

/* Zoom controls in title bar */
QFrame#ZoomBar {{
    background: rgba(20, 24, 48, 0.88);
    border: 1px solid rgba(112, 124, 230, 0.38);
    border-radius: {_px(8, s, 6)}px;
}}
QPushButton#ZoomStepBtn {{
    background: transparent;
    border: none;
    color: #c4b5fd;
    font-size: {_px(13, s, 11)}px;
    font-weight: 800;
    border-radius: {_px(5, s, 4)}px;
}}
QPushButton#ZoomStepBtn:hover {{
    background: rgba(124, 58, 237, 0.40);
    color: #ffffff;
}}
QPushButton#ZoomPctBtn {{
    background: transparent;
    border: none;
    color: #7dd3fc;
    font-size: {_px(11, s, 9)}px;
    font-weight: 700;
    padding: 0 {_px(4, s, 2)}px;
}}
QPushButton#ZoomPctBtn:hover {{
    color: #ffffff;
}}

/* Containers & Cards (solid pre-blended hex for zero cascading alpha-repaint overhead) */
QFrame#MainPanelFrame {{
    background: #0d1022;
    border: 1px solid #30376b;
    border-radius: {_px(13, s, 8)}px;
}}
QFrame#GlassCard {{
    background: #12162e;
    border: 1px solid #2e3668;
    border-radius: {r_card}px;
}}
QFrame#SettingsCard {{
    background: #131733;
    border: 1.2px solid #3d4e9e;
    border-radius: {r_card}px;
}}
QFrame#SubRowCard {{
    background: #0f1329;
    border: 1px solid #28305c;
    border-radius: {r_sub}px;
}}
QFrame#InfoBox {{
    background: #101733;
    border: 1px solid #24577d;
    border-radius: {r_sub}px;
}}
QFrame#SidebarFooter {{
    background: #141833;
    border: 1px solid #443985;
    border-radius: {r_card}px;
}}
QFrame#LogCard {{
    background: #0c0f20;
    border: 1px solid #2c3362;
    border-radius: {r_card}px;
}}

/* Badges & Pills */
QFrame#HeaderIconBox {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 rgba(124, 58, 237, 0.48),
        stop:1 rgba(59, 130, 246, 0.36));
    border: 1.4px solid #8b5cf6;
    border-radius: {_px(10, s, 6)}px;
}}
QFrame#F3Badge {{
    background: rgba(16, 185, 129, 0.14);
    border: 1.2px solid #22c55e;
    border-radius: {_px(13, s, 9)}px;
}}
QLabel#StatusPill {{
    background: rgba(16, 185, 129, 0.16);
    border: 1px solid rgba(52, 211, 153, 0.48);
    color: #4ade80;
    border-radius: {_px(11, s, 8)}px;
    padding: {_px(2, s, 1)}px {_px(14, s, 8)}px;
    min-height: {_px(16, s, 13)}px;
    font-size: {f_small}px;
    font-weight: 700;
}}
QLabel#ValuePill {{
    background: rgba(16, 185, 129, 0.14);
    border: 1px solid rgba(52, 211, 153, 0.40);
    color: #4ade80;
    border-radius: {_px(8, s, 6)}px;
    padding: {_px(2, s, 1)}px {_px(9, s, 6)}px;
    min-height: {_px(16, s, 13)}px;
    font-size: {f_small}px;
    font-weight: 700;
}}
QLabel#TagPill {{
    background: rgba(30, 36, 70, 0.85);
    border: 1px solid rgba(129, 140, 248, 0.32);
    color: #a5b4fc;
    border-radius: {_px(7, s, 5)}px;
    padding: {_px(2, s, 1)}px {_px(9, s, 6)}px;
    font-size: {_px(10.5, s, 8)}px;
    font-weight: 600;
}}

/* Secondary Cyber Buttons */
QPushButton#CyberActionBtn {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 rgba(91, 33, 182, 0.60),
        stop:1 rgba(55, 48, 163, 0.55));
    border: 1.2px solid #8b5cf6;
    border-radius: {r_btn}px;
    color: #eef2ff;
    font-size: {f_small}px;
    font-weight: 600;
    padding: {_px(4, s, 2)}px {_px(12, s, 7)}px;
}}
QPushButton#CyberActionBtn:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 rgba(124, 58, 237, 0.85),
        stop:1 rgba(79, 70, 229, 0.80));
    border: 1.2px solid #c4b5fd;
}}
QPushButton#CyberSubBtn {{
    background: rgba(29, 35, 68, 0.88);
    border: 1px solid rgba(110, 124, 220, 0.36);
    border-radius: {r_btn}px;
    color: #d8e1ff;
    font-size: {f_small}px;
    font-weight: 600;
    padding: {_px(4, s, 2)}px {_px(10, s, 6)}px;
}}
QPushButton#CyberSubBtn:hover {{
    background: rgba(48, 57, 108, 0.95);
    border: 1px solid #818cf8;
    color: #ffffff;
}}
QPushButton#ClearLogBtn {{
    background: rgba(27, 32, 62, 0.85);
    border: 1px solid rgba(112, 124, 230, 0.34);
    border-radius: {_px(6, s, 4)}px;
    color: #cbd5f5;
    font-size: {_px(10.5, s, 8)}px;
    font-weight: 600;
    padding: {_px(2, s, 1)}px {_px(9, s, 6)}px;
}}
QPushButton#ClearLogBtn:hover {{
    background: rgba(67, 56, 202, 0.50);
    border: 1px solid #a78bfa;
    color: #ffffff;
}}

/* Gradient Slider */
QSlider::groove:horizontal {{
    height: {groove_h}px;
    background: #171c36;
    border: 1px solid rgba(99, 102, 241, 0.30);
    border-radius: {max(2, groove_h // 2)}px;
}}
QSlider::sub-page:horizontal {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #7c3aed,
        stop:0.55 #6366f1,
        stop:1 #38bdf8);
    border-radius: {max(2, groove_h // 2)}px;
}}
QSlider::handle:horizontal {{
    background: qradialgradient(cx:0.5, cy:0.5, radius:0.5,
        stop:0 #ffffff,
        stop:0.65 #e0f2fe,
        stop:1 #38bdf8);
    border: 2px solid #93c5fd;
    width: {handle_d}px;
    height: {handle_d}px;
    margin: {handle_m}px 0;
    border-radius: {max(6, (handle_d + 4) // 2)}px;
}}
QSlider::handle:horizontal:hover {{
    border: 2px solid #ffffff;
}}

/* Inputs & ComboBox */
QLineEdit {{
    background: #0f1328;
    border: 1px solid rgba(110, 124, 225, 0.40);
    border-radius: {_px(6, s, 4)}px;
    padding: {_px(3, s, 2)}px {_px(7, s, 4)}px;
    color: #f1f5ff;
    font-size: {f_small}px;
    font-weight: 600;
}}
QLineEdit:focus {{
    border: 1px solid #38bdf8;
}}
QComboBox {{
    background: #141936;
    border: 1px solid rgba(110, 124, 225, 0.42);
    border-radius: {r_btn}px;
    padding: {_px(3, s, 2)}px {_px(8, s, 5)}px;
    color: #e6ecff;
    font-size: {f_small}px;
}}
QComboBox:hover {{
    border: 1px solid #8b5cf6;
}}
QComboBox::drop-down {{
    border: none;
    width: {_px(20, s, 14)}px;
}}
QComboBox QAbstractItemView {{
    background: #12162e;
    border: 1px solid #6366f1;
    color: #e6ecff;
    selection-background-color: #6d28d9;
}}

/* Progress Bar */
QProgressBar {{
    background: #12162c;
    border: 1px solid rgba(110, 124, 225, 0.35);
    border-radius: {_px(6, s, 4)}px;
    text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #7c3aed,
        stop:0.5 #38bdf8,
        stop:1 #4ade80);
    border-radius: {_px(5, s, 3)}px;
}}

/* Log Box */
QTextEdit#LogText {{
    background: #090b15;
    border: 1px solid rgba(85, 96, 185, 0.24);
    border-radius: {_px(8, s, 5)}px;
    font-family: "Consolas", "Cascadia Mono", monospace;
    font-size: {f_log}px;
    color: #d7e0f7;
    padding: {_px(5, s, 3)}px {_px(7, s, 4)}px;
}}

/* Scrollbar */
QScrollArea {{
    background: transparent;
    border: none;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 6px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: rgba(129, 140, 248, 0.38);
    border-radius: 3px;
    min-height: 20px;
}}
QScrollBar::handle:vertical:hover {{
    background: rgba(167, 139, 250, 0.65);
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
"""


class MapTurnHubWindow(QMainWindow):
    EDGE_MARGIN = 7

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Map Turn Hub - Phím F3 Bật/Tắt")
        self.setWindowIcon(QIcon(make_ui_pixmap("app", "#38bdf8", 32)))
        self.setMouseTracking(True)

        # Opaque frameless window (GPU-accelerated, rounded natively via Windows 11 DWM)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)

        self._resizing_programmatically = False
        self._ignore_auto_fit_until = 0.0
        self._screen_signal_connected_handle = None
        self._last_cursor_edges = Qt.Edge(0)

        # Coalesced status/progress slots to prevent UI flooding when workers loop fast
        self._pending_lock = threading.Lock()
        self._pending_status: tuple[str, str, str, str] | None = None
        self._pending_progress: tuple[str, float, float] | None = None
        self._rendered_status_text = ""
        self._rendered_status_style = ""
        self._rendered_detail_text = ""

        self.ui_queue: queue.SimpleQueue = queue.SimpleQueue()
        self._worker_logs: deque[str] = deque(maxlen=200)
        self.app_closing = threading.Event()
        self.is_snipping = False
        self._active_snipper: ScreenSnipper | None = None
        self._active_snippers: list[ScreenSnipper] = []
        self._vsb_last_scan_bgr: np.ndarray | None = None
        self._vsb_last_scan_info: str = ""
        self._ccay_last_scan_bgr: np.ndarray | None = None
        self._ccay_last_scan_info: str = ""

        # Settings (ui_scale = physical scale user chose, e.g. 0.80 = 80%)
        self.hub_cfg = load_hub_settings()
        self.target_phys_scale = float(
            max(MIN_SCALE, min(MAX_SCALE, self.hub_cfg.get("ui_scale", DEFAULT_SCALE)))
        )
        self.ui_scale = self.target_phys_scale
        self.toggle_vk = int(self.hub_cfg.get("toggle_vk", VK_F3))
        self.stop_vk = int(self.hub_cfg.get("stop_vk", VK_END))
        self.mini_hud_enabled = bool(self.hub_cfg.get("mini_hud_enabled", True))
        self.mini_hud_pos = str(self.hub_cfg.get("mini_hud_pos", "top_left"))
        self.is_editing_hotkey = False
        self.mini_hud = MiniHudOverlay()
        self._last_hud_vp_check = 0.0
        self._cached_hud_vp: dict | None = None

        # Shared config for Vắt Sữa Bò & Chặt Cây & Global Multi-Monitor
        self.vsb_cfg = load_config()
        self.ccay_cfg = load_chat_cay_config()
        self.monitors = list_monitors()
        self.global_monitor_idx = max(0, int(self.hub_cfg.get("global_monitor_idx", 0) or 0))
        if self.global_monitor_idx > len(self.monitors):
            self.global_monitor_idx = 0
        set_global_monitor_idx(self.global_monitor_idx)
        self._live_preview_dlg: LivePreviewDialog | None = None
        if self.vsb_cfg.get("monitor_index") is None:
            self.vsb_cfg["monitor_index"] = 0
            save_config(self.vsb_cfg)

        # Default OFF so Windows 11 keeps FiveM in hardware DirectFlip mode (zero game FPS drop)
        self.always_on_top = bool(self.hub_cfg.get("always_on_top", False))
        self._apply_topmost_flag(self.always_on_top, reshow=False)

        self.selected_turn_id = "audition"
        self.active_running_turn_id: str | None = None
        self._start_after_stop = False
        self._hub_hwnd = int(self.winId())

        # Instantiate all 8 workers
        self.workers = {
            "audition": AuditionTurnWorker(
                on_log=self._post_log,
                on_status=lambda t, c, d: self._post_status("audition", t, c, d),
                get_hub_hwnd=lambda: self._hub_hwnd,
                can_use_meal_slot=lambda slot: (0x30 + slot) not in (self.toggle_vk, self.stop_vk),
                on_meal_values=lambda values: self.ui_queue.put(("aud_meal_values", values)),
            ),
            "speed_rhythm": SpeedRhythmTurnWorker(
                on_log=self._post_log,
                on_status=lambda t, c, d: self._post_status("speed_rhythm", t, c, d),
                get_hub_hwnd=lambda: self._hub_hwnd,
            ),
            "vat_sua_bo": VatSuaBoTurnWorker(
                on_log=self._post_log,
                on_status=lambda t, c, d: self._post_status("vat_sua_bo", t, c, d),
                cfg=self.vsb_cfg,
                get_hub_hwnd=lambda: self._hub_hwnd,
                on_scan_preview=lambda img, info: self.ui_queue.put(("vsb_scan_preview", img, info)),
            ),
            "cau_ca": CauCaTurnWorker(
                on_log=self._post_log,
                on_status=lambda t, c, d: self._post_status("cau_ca", t, c, d),
            ),
            "dam_boc": DamBocTurnWorker(
                on_log=self._post_log,
                on_status=lambda t, c, d: self._post_status("dam_boc", t, c, d),
            ),
            "mo_rac": MoRacTurnWorker(
                on_log=self._post_log,
                on_status=lambda t, c, d: self._post_status("mo_rac", t, c, d),
                on_progress=lambda f, r: self._post_progress("mo_rac", f, r),
            ),
            "chat_cay": ChatCayTurnWorker(
                on_log=self._post_log,
                on_status=lambda t, c, d: self._post_status("chat_cay", t, c, d),
                cfg=self.ccay_cfg,
                on_hide_ui=lambda: self.ui_queue.put(("ui_hide",)),
                on_show_ui=lambda: self.ui_queue.put(("ui_show",)),
                get_hub_hwnd=lambda: self._hub_hwnd,
                on_scan_preview=lambda img, info: self.ui_queue.put(("ccay_scan_preview", img, info)),
            ),
            "ra_xe": RaXeTurnWorker(
                on_log=self._post_log,
                on_status=lambda t, c, d: self._post_status("ra_xe", t, c, d),
                get_hub_hwnd=lambda: self._hub_hwnd,
            ),
        }

        self.nav_buttons: dict[str, CyberNavButton] = {}
        self.panel_indices: dict[str, int] = {}
        self._scalable_checkboxes: list[CyberCheckBox] = []
        self._scalable_action_btns: list[tuple[QPushButton, int]] = []

        self._build_ui()
        self._restore_saved_turn_params()
        self._install_zoom_shortcuts()
        self._load_vsb_template_preview()
        self._load_ccay_template_preview()
        saved_tid = str(self.hub_cfg.get("selected_turn_id", "audition"))
        if saved_tid not in self.panel_indices:
            saved_tid = "audition"
        self._select_turn(saved_tid, initial=True)
        self._apply_scale(self.ui_scale, resize_window=True, save=False)
        self._refresh_hotkey_labels()
        self._sync_mini_hud()

        # Debounce timer for auto-scaling when manually dragging window edges
        self._auto_fit_timer = QTimer(self)
        self._auto_fit_timer.setSingleShot(True)
        self._auto_fit_timer.timeout.connect(self._on_auto_fit_timeout)

        # Debounce timer for disk JSON writes while dragging sliders (zero UI micro-stutter)
        self._dirty_saves: set[str] = set()
        self._save_debounce_timer = QTimer(self)
        self._save_debounce_timer.setSingleShot(True)
        self._save_debounce_timer.timeout.connect(self._flush_pending_saves)

        # Global F3 hotkey thread
        self._hotkey_thread = threading.Thread(target=self._hotkey_loop, daemon=True)
        self._hotkey_thread.start()

        # Adaptive UI timer: 100ms when idle (almost 0% CPU), 50ms when a turn is active
        self._ui_timer = QTimer(self)
        self._ui_timer.timeout.connect(self._drain_ui_queue)
        self._ui_timer.start(100)

        # Install event filter on application to track mouse near window edges for 8-way resize
        self.root.setMouseTracking(True)
        self.root.installEventFilter(self)

        # Tự động làm mới danh sách màn hình khi người dùng cắm/rút màn phụ hoặc đổi chế độ hiển thị (Win+P)
        qapp = QGuiApplication.instance()
        if qapp is not None:
            qapp.screenAdded.connect(lambda *_a: QTimer.singleShot(180, self._refresh_all_monitor_lists))
            qapp.screenRemoved.connect(lambda *_a: QTimer.singleShot(180, self._refresh_all_monitor_lists))
            qapp.primaryScreenChanged.connect(lambda *_a: QTimer.singleShot(180, self._refresh_all_monitor_lists))

    # ================= NATIVE DWM MOVE / RESIZE & MIXED-DPI GUARD =================
    def _apply_dwm_rounded_corners(self):
        """Enable hardware-accelerated Windows 11 rounded corners & native shadow."""
        try:
            hwnd = int(self.winId())
            dwm = ctypes.windll.dwmapi
            # DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWCP_ROUND = 2
            pref = ctypes.c_int(2)
            dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
        except Exception:
            pass

    def _hook_screen_changed(self):
        wh = self.windowHandle()
        if wh is not None and wh is not self._screen_signal_connected_handle:
            self._screen_signal_connected_handle = wh
            wh.screenChanged.connect(self._on_screen_changed)

    def event(self, event):
        handled = super().event(event)
        if event.type() == QEvent.Type.WinIdChange:
            self._hub_hwnd = int(self.internalWinId() or 0)
        return handled

    def showEvent(self, event):
        super().showEvent(event)
        self._apply_dwm_rounded_corners()
        self._hook_screen_changed()

    def _on_screen_changed(self, _screen):
        """Prevent mixed-DPI (100% <-> 125%) monitor crossings from stretching or lagging."""
        self._ignore_auto_fit_until = time.monotonic() + 0.55
        if hasattr(self, "_auto_fit_timer"):
            self._auto_fit_timer.stop()
        QTimer.singleShot(60, self._stabilize_size_after_screen_change)

    def _stabilize_size_after_screen_change(self):
        if self.isMaximized() or self.app_closing.is_set():
            return
        scr = self.screen()
        dpr = float(scr.devicePixelRatio()) if scr else 1.0
        # Compensate for secondary monitor DPI (e.g. 125%) so physical size stays identical!
        desired_logical = round(max(0.55, min(MAX_SCALE, self.target_phys_scale / max(1.0, dpr))), 2)
        if scr:
            avail = scr.availableGeometry()
            max_s = min((avail.width() * 0.92) / float(BASE_W), (avail.height() * 0.92) / float(BASE_H))
            desired_logical = round(max(0.55, min(desired_logical, max_s)), 2)

        if abs(desired_logical - self.ui_scale) >= 0.02 or abs(self.width() - int(BASE_W * desired_logical)) > 8:
            self._apply_scale(desired_logical, resize_window=True, save=False, update_phys_target=False)

    def _hit_test_qt_edges(self, pos: QPoint) -> Qt.Edge:
        if self.isMaximized():
            return Qt.Edge(0)
        m = self.EDGE_MARGIN
        edges = Qt.Edge(0)
        if pos.x() <= m:
            edges |= Qt.Edge.LeftEdge
        elif pos.x() >= self.width() - m:
            edges |= Qt.Edge.RightEdge
        if pos.y() <= m:
            edges |= Qt.Edge.TopEdge
        elif pos.y() >= self.height() - m:
            edges |= Qt.Edge.BottomEdge
        return edges

    def _cursor_for_qt_edges(self, edges: Qt.Edge):
        l = bool(edges & Qt.Edge.LeftEdge)
        r = bool(edges & Qt.Edge.RightEdge)
        t = bool(edges & Qt.Edge.TopEdge)
        b = bool(edges & Qt.Edge.BottomEdge)
        if (l and t) or (r and b):
            return Qt.CursorShape.SizeFDiagCursor
        if (r and t) or (l and b):
            return Qt.CursorShape.SizeBDiagCursor
        if l or r:
            return Qt.CursorShape.SizeHorCursor
        if t or b:
            return Qt.CursorShape.SizeVerCursor
        return Qt.CursorShape.ArrowCursor

    def eventFilter(self, obj, event):
        if obj is self.root:
            et = event.type()
            if et == QEvent.Type.MouseMove:
                pos = self.mapFromGlobal(event.globalPosition().toPoint())
                edges = self._hit_test_qt_edges(pos)
                if edges != self._last_cursor_edges:
                    self._last_cursor_edges = edges
                    self.setCursor(self._cursor_for_qt_edges(edges))
            elif et == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                pos = self.mapFromGlobal(event.globalPosition().toPoint())
                edges = self._hit_test_qt_edges(pos)
                if edges != Qt.Edge(0):
                    wh = self.windowHandle()
                    if wh is not None and wh.startSystemResize(edges):
                        return True
        return super().eventFilter(obj, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._resizing_programmatically or not hasattr(self, "_auto_fit_timer"):
            return
        if time.monotonic() < self._ignore_auto_fit_until:
            return
        # Wait 220ms after user stops dragging before re-applying QSS scale (zero mid-drag lag)
        self._auto_fit_timer.start(220)

    def _on_auto_fit_timeout(self):
        if time.monotonic() < self._ignore_auto_fit_until:
            return
        # Guard against crazy OS geometry glitches
        if self.width() > 2600 or self.height() > 2000:
            self._stabilize_size_after_screen_change()
            return
        target = min(self.width() / float(BASE_W), self.height() / float(BASE_H))
        target = round(max(MIN_SCALE, min(MAX_SCALE, target)), 2)
        if abs(target - self.ui_scale) >= 0.03:
            self._apply_scale(target, resize_window=False, save=True)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta > 0:
                self.zoom_step(+0.05)
            elif delta < 0:
                self.zoom_step(-0.05)
            event.accept()
            return
        super().wheelEvent(event)

    def _install_zoom_shortcuts(self):
        QShortcut(QKeySequence("Ctrl++"), self, activated=lambda: self.zoom_step(+0.05))
        QShortcut(QKeySequence("Ctrl+="), self, activated=lambda: self.zoom_step(+0.05))
        QShortcut(QKeySequence("Ctrl+-"), self, activated=lambda: self.zoom_step(-0.05))
        QShortcut(QKeySequence("Ctrl+0"), self, activated=lambda: self._apply_physical_scale(DEFAULT_SCALE, save=True))

    def zoom_step(self, delta: float):
        new_phys = round(max(MIN_SCALE, min(MAX_SCALE, self.target_phys_scale + delta)), 2)
        self._apply_physical_scale(new_phys, save=True)

    def cycle_zoom_preset(self):
        for p in ZOOM_PRESETS:
            if p > self.target_phys_scale + 0.03:
                self._apply_physical_scale(p, save=True)
                return
        self._apply_physical_scale(ZOOM_PRESETS[0], save=True)

    def _apply_physical_scale(self, phys_scale: float, save: bool = True):
        self.target_phys_scale = round(max(MIN_SCALE, min(MAX_SCALE, float(phys_scale))), 2)
        scr = self.screen()
        dpr = float(scr.devicePixelRatio()) if scr else 1.0
        logical_s = round(max(0.55, min(MAX_SCALE, self.target_phys_scale / max(1.0, dpr))), 2)
        self._apply_scale(logical_s, resize_window=True, save=save, update_phys_target=False)

    def _apply_scale(
        self,
        scale: float,
        resize_window: bool = True,
        save: bool = True,
        update_phys_target: bool = True,
    ):
        s = round(max(0.55, min(MAX_SCALE, float(scale))), 2)
        self.ui_scale = s
        if update_phys_target:
            scr = self.screen()
            dpr = float(scr.devicePixelRatio()) if scr else 1.0
            self.target_phys_scale = round(max(MIN_SCALE, min(MAX_SCALE, s * dpr)), 2)

        # Update QSS
        self.setStyleSheet(build_cyber_qss(s))

        # Update Title Bar & Zoom Pill
        self.title_bar.setFixedHeight(_px(36, s, 28))
        self.tb_lay.setContentsMargins(_px(12, s, 8), _px(3, s, 2), _px(8, s, 6), 0)
        self.app_ico.setPixmap(make_ui_pixmap("app", "#38bdf8", _px(18, s, 14)))
        self.tb_title.setStyleSheet(f"color: #dbe4ff; font-size: {_px(12, s, 9)}px; font-weight: 600;")

        self.zoom_bar.setFixedHeight(_px(24, s, 20))
        zb_sz = _px(22, s, 18)
        self.zoom_out_btn.setFixedSize(zb_sz, _px(20, s, 16))
        self.zoom_in_btn.setFixedSize(zb_sz, _px(20, s, 16))
        self.zoom_pct_btn.setText(f"{int(round(self.target_phys_scale * 100))}%")

        ctrl_w, ctrl_h = _px(30, s, 24), _px(24, s, 20)
        self.btn_min.setFixedSize(ctrl_w, ctrl_h)
        self.btn_max.setFixedSize(ctrl_w, ctrl_h)
        self.btn_close.setFixedSize(ctrl_w, ctrl_h)

        # Body & Sidebar spacing
        self.body_lay.setContentsMargins(_px(12, s, 8), _px(10, s, 6), _px(12, s, 8), _px(10, s, 6))
        self.body_lay.setSpacing(_px(12, s, 8))

        self.sidebar.setFixedWidth(_px(230, s, 152))
        self.sb_lay.setSpacing(_px(5.5, s, 3))

        self.logo_widget.set_ui_scale(s)
        self.brand_title.setStyleSheet(
            f"color: #ffffff; font-size: {_px(18.5, s, 12)}px; font-weight: 900; "
            f"font-style: italic; letter-spacing: {max(0.5, round(1.3 * s, 1))}px;"
        )
        self.brand_sub.setStyleSheet(
            f"color: #a78bfa; font-size: {_px(11, s, 8)}px; font-weight: 600; font-style: italic;"
        )
        self.sec_lbl.setStyleSheet(
            f"color: #818cf8; font-size: {_px(10.5, s, 8)}px; font-weight: 800; letter-spacing: 0.8px;"
        )

        for btn in self.nav_buttons.values():
            btn.set_ui_scale(s)

        # Sidebar footer
        self.fc_lay.setContentsMargins(_px(11, s, 7), _px(8, s, 6), _px(11, s, 7), _px(8, s, 6))
        self.fc_lay.setSpacing(_px(6, s, 4))
        self.topmost_switch.set_ui_scale(s)
        self.top_lbl.setStyleSheet(f"color: #e2e8ff; font-size: {_px(11.5, s, 9)}px; font-weight: 600;")
        adm_ok = is_admin()
        self.crown_lbl.setPixmap(make_ui_pixmap("crown", "#fbbf24" if adm_ok else "#f97316", _px(15, s, 12)))
        self.adm_txt.setStyleSheet(
            f"color: {'#4ade80' if adm_ok else '#fb923c'}; font-size: {_px(10.5, s, 8)}px; font-weight: 700;"
        )
        self.hk_lbl.setStyleSheet(f"color: #9aa7cc; font-size: {_px(10.5, s, 8)}px; line-height: 1.35;")
        self.ver_txt.setStyleSheet(f"color: #6b769e; font-size: {_px(10, s, 8)}px; font-style: italic;")

        # Right main panel
        self.mf_lay.setContentsMargins(_px(15, s, 9), _px(12, s, 8), _px(15, s, 9), _px(12, s, 8))
        self.mf_lay.setSpacing(_px(10, s, 6))

        # Header
        box_sz = _px(46, s, 32)
        self.header_icon_box.setFixedSize(box_sz, box_sz)
        self.f3_badge.setFixedHeight(_px(30, s, 23))
        self.f3_bolt.setPixmap(make_ui_pixmap("bolt", "#4ade80", _px(14, s, 11)))
        self.f3_txt.setStyleSheet(
            f"color: #4ade80; font-size: {_px(11, s, 8)}px; font-weight: 800; letter-spacing: 0.5px;"
        )
        self._update_header_texts()

        # Status card
        self.sc_lay.setContentsMargins(_px(14, s, 8), _px(8, s, 5), _px(14, s, 8), _px(8, s, 5))
        self.sc_lay.setSpacing(_px(5, s, 3))
        self._refresh_run_state_ui()

        # Hero button
        self.hero_btn.set_ui_scale(s)

        # Settings card
        self.set_lay.setContentsMargins(_px(14, s, 9), _px(8, s, 5), _px(14, s, 9), _px(8, s, 5))
        self.set_lay.setSpacing(_px(6, s, 4))
        self.gear_lbl.setPixmap(make_ui_pixmap("gear", "#c4b5fd", _px(17, s, 13)))
        self.settings_title_lbl.setStyleSheet(
            f"color: #ffffff; font-size: {_px(13.5, s, 10)}px; font-weight: 800;"
        )

        # Icons inside settings
        b_sz = _px(15, s, 12)
        i_sz = _px(17, s, 13)
        self.aud_bolt_ico.setPixmap(make_ui_pixmap("bolt", "#38bdf8", b_sz))
        self.sr_bolt_ico.setPixmap(make_ui_pixmap("bolt", "#38bdf8", b_sz))
        self.sr_space_ico.setPixmap(make_ui_pixmap("bolt", "#a78bfa", b_sz))
        self.mr_bolt_ico.setPixmap(make_ui_pixmap("bolt", "#38bdf8", b_sz))
        self.rx_bolt_ico.setPixmap(make_ui_pixmap("bolt", "#38bdf8", b_sz))
        for ico in (
            self.aud_info_ico,
            self.sr_info_ico,
            self.cc_info_ico,
            self.db_info_ico,
            self.mr_info_ico,
            self.rx_info_ico,
        ):
            ico.setPixmap(make_ui_pixmap("info", "#38bdf8", i_sz))

        info_font = f"color: #b7c4e6; font-size: {_px(11.5, s, 9)}px;"
        for lbl in (
            self.aud_info_txt,
            self.sr_info_txt,
            self.cc_info_txt,
            self.db_info_txt,
            self.mr_info_txt,
            self.rx_info_txt,
        ):
            lbl.setStyleSheet(info_font)

        for cb in self._scalable_checkboxes:
            cb.set_ui_scale(s)
        for btn, base_h in self._scalable_action_btns:
            btn.setFixedHeight(_px(base_h, s, 21))

        self.cc_cx_edit.setFixedWidth(_px(72, s, 50))
        self.cc_cy_edit.setFixedWidth(_px(72, s, 50))
        self.mr_progress.setFixedHeight(_px(13, s, 9))

        # Log card
        self.lc_lay.setContentsMargins(_px(12, s, 8), _px(8, s, 5), _px(12, s, 8), _px(8, s, 5))
        self.list_ico.setPixmap(make_ui_pixmap("list", "#a78bfa", _px(15, s, 12)))
        self.lh_lbl.setStyleSheet(
            f"color: #dbe4ff; font-size: {_px(10.5, s, 8)}px; font-weight: 800; letter-spacing: 0.7px;"
        )
        self.log_box.setFixedHeight(_px(86, s, 46))

        # Keep template previews crisp
        self._load_vsb_template_preview()
        self._load_ccay_template_preview()
        if self._vsb_last_scan_bgr is not None:
            self._vsb_update_scan_thumb(self._vsb_last_scan_bgr, self._vsb_last_scan_info)
        if self._ccay_last_scan_bgr is not None:
            self._ccay_update_scan_thumb(self._ccay_last_scan_bgr, self._ccay_last_scan_info)

        # Minimum size always allows shrinking cleanly across 100% and 125% monitors
        self.setMinimumSize(int(round(BASE_W * 0.54)), int(round(BASE_H * 0.54)))

        if resize_window and not self.isMaximized():
            new_w = int(round(BASE_W * s))
            new_h = int(round(BASE_H * s))
            self._resizing_programmatically = True
            try:
                old_center = self.frameGeometry().center()
                self.resize(new_w, new_h)
                if self.isVisible():
                    fg = self.frameGeometry()
                    fg.moveCenter(old_center)
                    # Keep title bar inside screen bounds
                    scr = self.screen() or QApplication.primaryScreen()
                    if scr:
                        avail = scr.availableGeometry()
                        nx = max(avail.left(), min(avail.right() - fg.width(), fg.left()))
                        ny = max(avail.top(), min(avail.bottom() - fg.height(), fg.top()))
                        self.move(nx, ny)
            finally:
                self._resizing_programmatically = False

        if save:
            self.hub_cfg["ui_scale"] = self.target_phys_scale
            save_hub_settings(self.hub_cfg)

    def _update_header_texts(self):
        s = self.ui_scale
        meta = self._get_meta(self.selected_turn_id)
        ico_sz = _px(23, s, 16)
        self.header_icon_lbl.setPixmap(make_turn_icon(self.selected_turn_id, "#ffffff", ico_sz).pixmap(QSize(ico_sz, ico_sz)))
        t_sz = _px(20, s, 13)
        self.header_title.setText(
            f'<span style="color:#ffffff; font-size:{t_sz}px; font-weight:900; font-style:italic; '
            f'letter-spacing:0.5px;">{meta["title_main"]} </span>'
            f'<span style="color:#a78bfa; font-size:{t_sz}px; font-weight:900; font-style:italic;">'
            f'{meta["title_accent"]}</span>'
        )
        self.header_desc.setStyleSheet(f"color: #a5b1d4; font-size: {_px(11.5, s, 9)}px;")
        self.header_desc.setText(meta["desc_template"])

    # ================= WINDOW CHROME & NATIVE DRAGGING =================
    def _apply_topmost_flag(self, enabled: bool, reshow: bool = True):
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window
        if enabled:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        if reshow:
            self.show()
            self._apply_dwm_rounded_corners()
            self._hook_screen_changed()

    def _toggle_maximize(self):
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def _title_mouse_press(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            pos = self.mapFromGlobal(event.globalPosition().toPoint())
            if self._hit_test_qt_edges(pos) != Qt.Edge(0):
                return
            wh = self.windowHandle()
            if wh is not None and wh.startSystemMove():
                event.accept()

    def _title_double_click(self, _event):
        self._toggle_maximize()

    # ================= UI CONSTRUCTION =================
    def _build_ui(self):
        self.root = CyberRootFrame(self)
        self.setCentralWidget(self.root)

        outer = QVBoxLayout(self.root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---------- CUSTOM TITLE BAR WITH ZOOM CONTROLS ----------
        self.title_bar = QWidget()
        self.title_bar.setFixedHeight(36)
        self.title_bar.mousePressEvent = self._title_mouse_press
        self.title_bar.mouseDoubleClickEvent = self._title_double_click

        self.tb_lay = QHBoxLayout(self.title_bar)
        self.tb_lay.setContentsMargins(12, 3, 8, 0)
        self.tb_lay.setSpacing(8)

        self.app_ico = QLabel()
        self.app_ico.setPixmap(make_ui_pixmap("app", "#38bdf8", 18))
        self.tb_lay.addWidget(self.app_ico)

        self.tb_title = QLabel("Map Turn Hub - Phím F3 Bật/Tắt")
        self.tb_lay.addWidget(self.tb_title)
        self.tb_lay.addStretch()

        # Zoom control pill: [ - ]  80%  [ + ]
        self.zoom_bar = QFrame()
        self.zoom_bar.setObjectName("ZoomBar")
        zb_lay = QHBoxLayout(self.zoom_bar)
        zb_lay.setContentsMargins(3, 1, 3, 1)
        zb_lay.setSpacing(2)

        self.zoom_out_btn = QPushButton("−")
        self.zoom_out_btn.setObjectName("ZoomStepBtn")
        self.zoom_out_btn.setToolTip("Thu nhỏ giao diện (Ctrl + -)")
        self.zoom_out_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.zoom_out_btn.clicked.connect(lambda: self.zoom_step(-0.05))
        zb_lay.addWidget(self.zoom_out_btn)

        self.zoom_pct_btn = QPushButton("80%")
        self.zoom_pct_btn.setObjectName("ZoomPctBtn")
        self.zoom_pct_btn.setToolTip("Bấm để đổi nhanh kích thước: 65% / 80% / 100%")
        self.zoom_pct_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.zoom_pct_btn.clicked.connect(self.cycle_zoom_preset)
        zb_lay.addWidget(self.zoom_pct_btn)

        self.zoom_in_btn = QPushButton("+")
        self.zoom_in_btn.setObjectName("ZoomStepBtn")
        self.zoom_in_btn.setToolTip("Phóng to giao diện (Ctrl + +)")
        self.zoom_in_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.zoom_in_btn.clicked.connect(lambda: self.zoom_step(+0.05))
        zb_lay.addWidget(self.zoom_in_btn)

        self.tb_lay.addWidget(self.zoom_bar)
        self.tb_lay.addSpacing(4)

        self.btn_live_preview = QPushButton("🔴 LIVE XEM")
        self.btn_live_preview.setObjectName("ZoomPctBtn")
        self.btn_live_preview.setToolTip(
            "Mở cửa sổ LIVE XEM trực tiếp màn hình game đang quét, đổi màn hình nóng & chấm/kéo vùng trực tiếp!"
        )
        self.btn_live_preview.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_live_preview.setStyleSheet(
            "background: rgba(225, 29, 72, 0.24); border: 1px solid #f43f5e; "
            "border-radius: 7px; color: #fecdd3; font-weight: 800; padding: 2px 9px;"
        )
        self.btn_live_preview.clicked.connect(self._open_live_preview)
        self.tb_lay.addWidget(self.btn_live_preview)
        self.tb_lay.addSpacing(4)

        self.btn_settings = QPushButton("⚙ Phím && HUD")
        self.btn_settings.setObjectName("ZoomPctBtn")
        self.btn_settings.setToolTip("Đổi phím nóng Bật/Tắt (F2, ~, Mouse4...) & cài đặt thanh Mini HUD")
        self.btn_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_settings.setStyleSheet(
            "background: rgba(124, 58, 237, 0.25); border: 1px solid #8b5cf6; "
            "border-radius: 7px; color: #e9d5ff; font-weight: 700; padding: 2px 8px;"
        )
        self.btn_settings.clicked.connect(self._open_hotkey_settings)
        self.tb_lay.addWidget(self.btn_settings)
        self.tb_lay.addSpacing(4)

        self.btn_min = QPushButton("—")
        self.btn_min.setObjectName("TitleBtn")
        self.btn_min.clicked.connect(self.showMinimized)

        self.btn_max = QPushButton("▢")
        self.btn_max.setObjectName("TitleBtn")
        self.btn_max.clicked.connect(self._toggle_maximize)

        self.btn_close = QPushButton("✕")
        self.btn_close.setObjectName("TitleCloseBtn")
        self.btn_close.clicked.connect(self.close)

        self.tb_lay.addWidget(self.btn_min)
        self.tb_lay.addWidget(self.btn_max)
        self.tb_lay.addWidget(self.btn_close)
        outer.addWidget(self.title_bar)

        div_top = QFrame()
        div_top.setFixedHeight(1)
        div_top.setStyleSheet(
            "background: qlineargradient(x1:0, y1:0, x2:1, y2:0, "
            "stop:0 rgba(139,92,246,0.45), stop:0.5 rgba(56,189,248,0.30), stop:1 rgba(139,92,246,0.20));"
        )
        outer.addWidget(div_top)

        # ---------- BODY ----------
        body = QWidget()
        self.body_lay = QHBoxLayout(body)
        self.body_lay.setContentsMargins(12, 10, 12, 10)
        self.body_lay.setSpacing(12)
        outer.addWidget(body, 1)

        # ========== LEFT SIDEBAR ==========
        self.sidebar = QWidget()
        self.sb_lay = QVBoxLayout(self.sidebar)
        self.sb_lay.setContentsMargins(3, 2, 3, 2)
        self.sb_lay.setSpacing(7)

        logo_wrap = QHBoxLayout()
        logo_wrap.addStretch()
        self.logo_widget = NeonMLogoWidget()
        logo_wrap.addWidget(self.logo_widget)
        logo_wrap.addStretch()
        self.sb_lay.addLayout(logo_wrap)

        self.brand_title = QLabel("MAP TURN HUB")
        self.brand_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sb_lay.addWidget(self.brand_title)

        self.brand_sub = QLabel("Smart Turn - Auto Features")
        self.brand_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sb_lay.addWidget(self.brand_sub)

        sb_div = QFrame()
        sb_div.setFixedHeight(1)
        sb_div.setStyleSheet(
            "background: qlineargradient(x1:0, y1:0, x2:1, y2:0, "
            "stop:0 rgba(139,92,246,0.0), stop:0.5 rgba(139,92,246,0.65), stop:1 rgba(56,189,248,0.0));"
        )
        self.sb_lay.addWidget(sb_div)

        sec_row = QHBoxLayout()
        sec_row.setContentsMargins(3, 2, 3, 1)
        self.sec_lbl = QLabel("DANH SÁCH TURN")
        sec_row.addWidget(self.sec_lbl)
        sec_row.addStretch()
        bars = QLabel("▮▮▮")
        bars.setStyleSheet("color: rgba(139, 92, 246, 0.72); font-size: 9px;")
        sec_row.addWidget(bars)
        self.sb_lay.addLayout(sec_row)

        for meta in TURN_META:
            tid = meta["id"]
            btn = CyberNavButton(tid, meta["nav_label"])
            btn.clicked.connect(lambda _checked=False, t=tid: self._select_turn(t))
            self.sb_lay.addWidget(btn)
            self.nav_buttons[tid] = btn

        self.sb_lay.addStretch(1)

        # Sidebar Footer Card
        foot_card = QFrame()
        foot_card.setObjectName("SidebarFooter")
        self.fc_lay = QVBoxLayout(foot_card)
        self.fc_lay.setContentsMargins(11, 10, 11, 10)
        self.fc_lay.setSpacing(8)

        top_row = QHBoxLayout()
        top_row.setSpacing(7)
        self.topmost_switch = NeonToggleSwitch(checked=self.always_on_top)
        self.topmost_switch.toggled.connect(self._on_topmost_toggled)
        top_row.addWidget(self.topmost_switch)
        self.top_lbl = QLabel("Luôn trên cùng")
        top_row.addWidget(self.top_lbl)
        top_row.addStretch()
        self.fc_lay.addLayout(top_row)

        adm_row = QHBoxLayout()
        adm_row.setSpacing(5)
        self.crown_lbl = QLabel()
        adm_row.addWidget(self.crown_lbl)
        self.adm_txt = QLabel("Admin: ĐÃ BẬT ✓" if is_admin() else "Admin: CHƯA BẬT !")
        adm_row.addWidget(self.adm_txt)
        adm_row.addStretch()
        self.fc_lay.addLayout(adm_row)

        self.hk_lbl = QLabel("F3  : Bật / Tắt turn chọn\nEND : Dừng khẩn cấp")
        self.fc_lay.addWidget(self.hk_lbl)

        self.sb_lay.addWidget(foot_card)

        ver_row = QHBoxLayout()
        ver_row.setContentsMargins(3, 1, 3, 0)
        ver_bars = QLabel("///")
        ver_bars.setStyleSheet("color: #7c3aed; font-size: 10px; font-weight: 900;")
        ver_row.addWidget(ver_bars)
        self.ver_txt = QLabel("Map Turn Hub v2.4 • Multi-Monitor Live")
        ver_row.addWidget(self.ver_txt)
        ver_row.addStretch()
        self.sb_lay.addLayout(ver_row)

        self.body_lay.addWidget(self.sidebar)

        # ========== RIGHT MAIN PANEL ==========
        main_frame = QFrame()
        main_frame.setObjectName("MainPanelFrame")
        self.mf_lay = QVBoxLayout(main_frame)
        self.mf_lay.setContentsMargins(15, 12, 15, 12)
        self.mf_lay.setSpacing(10)

        # 1. Header Banner
        header_row = QHBoxLayout()
        header_row.setSpacing(10)

        self.header_icon_box = QFrame()
        self.header_icon_box.setObjectName("HeaderIconBox")
        hib_lay = QVBoxLayout(self.header_icon_box)
        hib_lay.setContentsMargins(0, 0, 0, 0)
        self.header_icon_lbl = QLabel()
        self.header_icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hib_lay.addWidget(self.header_icon_lbl)
        header_row.addWidget(self.header_icon_box)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        self.header_title = QLabel()
        self.header_title.setTextFormat(Qt.TextFormat.RichText)
        title_col.addWidget(self.header_title)

        self.header_desc = QLabel()
        self.header_desc.setTextFormat(Qt.TextFormat.RichText)
        self.header_desc.setWordWrap(True)
        title_col.addWidget(self.header_desc)
        header_row.addLayout(title_col, 1)

        self.f3_badge = QFrame()
        self.f3_badge.setObjectName("F3Badge")
        self.f3_badge.setCursor(Qt.CursorShape.PointingHandCursor)
        self.f3_badge.setToolTip("Bấm để đổi phím nóng Bật/Tắt hoặc chỉnh Mini HUD")
        self.f3_badge.mousePressEvent = lambda _ev: self._open_hotkey_settings()
        f3_lay = QHBoxLayout(self.f3_badge)
        f3_lay.setContentsMargins(10, 0, 12, 0)
        f3_lay.setSpacing(5)
        self.f3_bolt = QLabel()
        f3_lay.addWidget(self.f3_bolt)
        self.f3_txt = QLabel("PHÍM NÓNG: F3")
        f3_lay.addWidget(self.f3_txt)
        header_row.addWidget(self.f3_badge, 0, Qt.AlignmentFlag.AlignVCenter)

        self.mf_lay.addLayout(header_row)

        # 2. Status Card
        status_card = QFrame()
        status_card.setObjectName("GlassCard")
        self.sc_lay = QVBoxLayout(status_card)
        self.sc_lay.setContentsMargins(14, 8, 14, 8)
        self.sc_lay.setSpacing(5)

        st_top = QHBoxLayout()
        st_top.addStretch()
        self.status_icon = QLabel()
        st_top.addWidget(self.status_icon)
        st_top.addSpacing(4)
        self.status_label = QLabel("Trạng thái: Đang dừng (Nhấn F3 để chạy)")
        st_top.addWidget(self.status_label)
        st_top.addStretch()
        self.sc_lay.addLayout(st_top)

        st_bot = QHBoxLayout()
        st_bot.addStretch()
        self.detail_pill = QLabel("Sẵn sàng")
        self.detail_pill.setObjectName("StatusPill")
        st_bot.addWidget(self.detail_pill)
        st_bot.addStretch()
        self.sc_lay.addLayout(st_bot)

        self.mf_lay.addWidget(status_card)

        # 3. Hero CTA Button
        self.hero_btn = CyberHeroButton("BẬT AUTO AUDITION V3  (F3)")
        self.hero_btn.clicked.connect(self.toggle_current_turn)
        self.mf_lay.addWidget(self.hero_btn)

        # 4. Settings Card
        settings_card = QFrame()
        settings_card.setObjectName("SettingsCard")

        self.set_lay = QVBoxLayout(settings_card)
        self.set_lay.setContentsMargins(14, 10, 14, 11)
        self.set_lay.setSpacing(8)

        sh_row = QHBoxLayout()
        self.gear_lbl = QLabel()
        sh_row.addWidget(self.gear_lbl)
        sh_row.addSpacing(4)
        self.settings_title_lbl = QLabel("Cài đặt Audition V3")
        sh_row.addWidget(self.settings_title_lbl)
        sh_row.addStretch()
        tag_lbl = QLabel("Thiết lập nâng cao")
        tag_lbl.setObjectName("TagPill")
        sh_row.addWidget(tag_lbl)
        self.set_lay.addLayout(sh_row)

        self.settings_stack = QStackedWidget()
        self.settings_stack.setStyleSheet("background: transparent;")
        self.set_lay.addWidget(self.settings_stack, 1)

        self._build_panel_audition()
        self._build_panel_speed_rhythm()
        self._build_panel_vat_sua_bo()
        self._build_panel_cau_ca()
        self._build_panel_dam_boc()
        self._build_panel_mo_rac()
        self._build_panel_chat_cay()
        self._build_panel_ra_xe()

        self.mf_lay.addWidget(settings_card, 1)

        # 5. Activity Log Card
        log_card = QFrame()
        log_card.setObjectName("LogCard")
        self.lc_lay = QVBoxLayout(log_card)
        self.lc_lay.setContentsMargins(12, 8, 12, 8)
        self.lc_lay.setSpacing(5)

        lh_row = QHBoxLayout()
        self.list_ico = QLabel()
        lh_row.addWidget(self.list_ico)
        lh_row.addSpacing(4)
        self.lh_lbl = QLabel("NHẬT KÝ HOẠT ĐỘNG")
        lh_row.addWidget(self.lh_lbl)
        lh_row.addStretch()

        clear_btn = QPushButton("  Xóa log")
        clear_btn.setObjectName("ClearLogBtn")
        clear_btn.setIcon(QIcon(make_ui_pixmap("trash", "#a78bfa", 13)))
        clear_btn.setIconSize(QSize(12, 12))
        clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_btn.clicked.connect(self._clear_log)
        lh_row.addWidget(clear_btn)
        self.lc_lay.addLayout(lh_row)

        self.log_box = QTextEdit()
        self.log_box.setObjectName("LogText")
        self.log_box.setReadOnly(True)
        self.log_box.document().setMaximumBlockCount(200)
        self.lc_lay.addWidget(self.log_box)

        self.mf_lay.addWidget(log_card)
        self.body_lay.addWidget(main_frame, 1)

    def _wrap_scroll(self, content: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content.setStyleSheet("background: transparent;")
        scroll.setWidget(content)
        return scroll

    # ---------- PANEL 1: AUDITION ----------
    def _build_panel_audition(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 2, 0)
        lay.setSpacing(4)

        sl_card = QFrame()
        sl_card.setObjectName("SubRowCard")
        sl_lay = QVBoxLayout(sl_card)
        sl_lay.setContentsMargins(10, 5, 10, 5)
        sl_lay.setSpacing(3)

        row_top = QHBoxLayout()
        row_top.setSpacing(5)
        self.aud_bolt_ico = QLabel()
        row_top.addWidget(self.aud_bolt_ico)
        row_top.addWidget(QLabel("Bấm sớm SPACE ([ / ]):"))
        self.aud_lead_val = QLabel("+3.0 px")
        self.aud_lead_val.setObjectName("ValuePill")
        row_top.addWidget(self.aud_lead_val)
        row_top.addStretch()

        tpl_room_btn = QPushButton("  Chụp mẫu phòng")
        tpl_room_btn.setObjectName("CyberSubBtn")
        tpl_room_btn.setIcon(QIcon(make_ui_pixmap("camera", "#c4b5fd", 14)))
        tpl_room_btn.setIconSize(QSize(13, 13))
        tpl_room_btn.setToolTip(
            "Đã có sẵn mẫu phòng ♪ Anesthesia! Bấm nếu muốn kéo chụp lại thẻ phòng bài hát khác."
        )
        tpl_room_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        tpl_room_btn.clicked.connect(self._aud_capture_room_tpl)
        self._scalable_action_btns.append((tpl_room_btn, 25))
        row_top.addWidget(tpl_room_btn)

        dbg_btn = QPushButton("Debug (F9)")
        dbg_btn.setObjectName("CyberActionBtn")
        dbg_btn.setToolTip("Chụp ảnh màn hình Audition lưu vào audition/audition_debug.png")
        dbg_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        dbg_btn.clicked.connect(self._aud_debug_capture)
        self._scalable_action_btns.append((dbg_btn, 25))
        row_top.addWidget(dbg_btn)
        sl_lay.addLayout(row_top)

        self.aud_lead_slider = QSlider(Qt.Orientation.Horizontal)
        self.aud_lead_slider.setRange(-60, 200)
        self.aud_lead_slider.setValue(30)
        self.aud_lead_slider.valueChanged.connect(self._on_aud_lead_change)
        sl_lay.addWidget(self.aud_lead_slider)
        lay.addWidget(sl_card)

        cb_card = QFrame()
        cb_card.setObjectName("SubRowCard")
        cb_lay = QVBoxLayout(cb_card)
        cb_lay.setContentsMargins(10, 4, 10, 5)
        cb_lay.setSpacing(2)

        ar_row = QHBoxLayout()
        ar_row.setSpacing(8)
        self.aud_autoroom_cb = CyberCheckBox("Tự vào phòng:")
        self.aud_autoroom_cb.setChecked(True)
        self.aud_autoroom_cb.toggled.connect(self._on_aud_autoroom_toggle)
        self._scalable_checkboxes.append(self.aud_autoroom_cb)
        ar_row.addWidget(self.aud_autoroom_cb)

        self.aud_room_mode_combo = QComboBox()
        self.aud_room_mode_combo.addItems([
            "Vào phòng sẵn (Anesthesia → Sẵn sàng)",
            "Tạo phòng mới: 1 người (Solo)",
            "Tạo phòng mới: Đợi 2 người",
            "Tạo phòng mới: Đợi 3 người",
            "Tạo phòng mới: Đợi 4 người",
            "Tạo phòng mới: Đợi 5 người",
        ])
        self.aud_room_mode_combo.setCurrentIndex(0)
        self.aud_room_mode_combo.setToolTip(
            "• Vào phòng sẵn: Tự nhấn [E] → tìm đúng thẻ phòng Anesthesia → bấm THAM GIA → bấm SẴN SÀNG\n"
            "• Tạo phòng mới: Tự tạo phòng → chọn Anesthesia — NCS → đợi đủ 1..5 người Sẵn Sàng → BẮT ĐẦU"
        )
        self.aud_room_mode_combo.currentIndexChanged.connect(self._on_aud_room_mode_change)
        ar_row.addWidget(self.aud_room_mode_combo, 1)
        cb_lay.addLayout(ar_row)

        self.aud_auto_meal_cb = CyberCheckBox(f"Tự ăn/uống từ dưới {LOW_NEED} lên {MEAL_TARGET} (phím 1/2)")
        self.aud_auto_meal_cb.setChecked(True)
        self.aud_auto_meal_cb.setToolTip(
            f"Khi đứng ngoài máy Queen Dance, Hub bấm 1 để ăn hoặc 2 để uống nếu chỉ số tương ứng xuống dưới {LOW_NEED}. "
            f"Hub chờ thanh sử dụng biến mất và đọc lại HUD khi dùng xong hoặc sau mỗi {MEAL_HUD_INTERVAL_SECONDS:.0f}s. "
            f"Nếu thanh sử dụng không hiện, một đợt chờ khoảng {MEAL_WAIT_SECONDS:.0f}s. "
            f"Hub mở phòng khi các chỉ số đang bù đạt {MEAL_TARGET}."
        )
        self.aud_auto_meal_cb.toggled.connect(self._on_aud_auto_meal_toggle)
        self._scalable_checkboxes.append(self.aud_auto_meal_cb)
        cb_lay.addWidget(self.aud_auto_meal_cb)

        hud_row = QHBoxLayout()
        self.aud_meal_region_btn = QPushButton("Chọn vùng HUD")
        self.aud_meal_scan_btn = QPushButton("Quét HUD")
        self.aud_meal_region_btn.clicked.connect(self._aud_select_meal_hud)
        self.aud_meal_scan_btn.clicked.connect(self._aud_start_meal_scan)
        for button in (self.aud_meal_region_btn, self.aud_meal_scan_btn):
            button.setObjectName("CyberSubBtn")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            self._scalable_action_btns.append((button, 25))
            hud_row.addWidget(button)
        self.aud_meal_values_lbl = QLabel("HUD chưa quét")
        self.aud_meal_values_lbl.setObjectName("ValuePill")
        hud_row.addWidget(self.aud_meal_values_lbl)
        hud_row.addStretch()
        cb_lay.addLayout(hud_row)
        self._aud_meal_scan_active = False

        self.aud_limit12_cb = CyberCheckBox("Giới hạn 50% thắng ở cấp >= 12 phím (phím tắt F4)  ")
        self.aud_limit12_cb.toggled.connect(self._on_aud_limit12_toggle)
        self._scalable_checkboxes.append(self.aud_limit12_cb)
        cb_lay.addWidget(self.aud_limit12_cb)
        lay.addWidget(cb_card)

        info = QFrame()
        info.setObjectName("InfoBox")
        info_lay = QHBoxLayout(info)
        info_lay.setContentsMargins(10, 5, 10, 5)
        info_lay.setSpacing(8)
        self.aud_info_ico = QLabel()
        info_lay.addWidget(self.aud_info_ico, 0, Qt.AlignmentFlag.AlignTop)
        self.aud_info_txt = QLabel(
            "• Vào phòng sẵn (delay 1–2s): Nhấn [E] → chỉ vào đúng phòng ♪ Anesthesia → bấm SẴN SÀNG (không bấm nhầm HỦY SẴN SÀNG, tự rời nếu sai bài).\n"
            "• Tạo phòng mới: Tự tạo phòng chọn Anesthesia & đợi đủ người. Vào bài tự nhảy chuẩn (Nút ĐỎ đảo chiều, đóng F8)."
        )
        self.aud_info_txt.setWordWrap(True)
        info_lay.addWidget(self.aud_info_txt, 1)
        lay.addWidget(info)
        lay.addStretch()

        self.panel_indices["audition"] = self.settings_stack.addWidget(self._wrap_scroll(page))

    # ---------- PANEL 1B: SPEED RHYTHM V2 ----------
    def _build_panel_speed_rhythm(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 2, 0)
        lay.setSpacing(4)

        sl_card = QFrame()
        sl_card.setObjectName("SubRowCard")
        sl_row = QHBoxLayout(sl_card)
        sl_row.setContentsMargins(10, 5, 10, 6)
        sl_row.setSpacing(14)

        col_l = QVBoxLayout()
        col_l.setSpacing(3)
        r1 = QHBoxLayout()
        r1.setSpacing(4)
        self.sr_bolt_ico = QLabel()
        r1.addWidget(self.sr_bolt_ico)
        r1.addWidget(QLabel("Bù trễ Nốt ↑↓←→:"))
        r1.addStretch()
        self.sr_note_lead_val = QLabel("+14.0 ms")
        self.sr_note_lead_val.setObjectName("ValuePill")
        r1.addWidget(self.sr_note_lead_val)
        col_l.addLayout(r1)

        self.sr_note_lead_slider = QSlider(Qt.Orientation.Horizontal)
        self.sr_note_lead_slider.setRange(-50, 450)  # -5.0 .. +45.0 ms
        self.sr_note_lead_slider.setValue(140)
        self.sr_note_lead_slider.valueChanged.connect(self._on_sr_note_lead_change)
        col_l.addWidget(self.sr_note_lead_slider)
        sl_row.addLayout(col_l, 1)

        col_r = QVBoxLayout()
        col_r.setSpacing(3)
        r2 = QHBoxLayout()
        r2.setSpacing(4)
        self.sr_space_ico = QLabel()
        r2.addWidget(self.sr_space_ico)
        r2.addWidget(QLabel("Bù trễ SPACE ([ / ]):"))
        r2.addStretch()
        self.sr_space_lead_val = QLabel("+14.0 ms")
        self.sr_space_lead_val.setObjectName("ValuePill")
        r2.addWidget(self.sr_space_lead_val)
        col_r.addLayout(r2)

        self.sr_space_lead_slider = QSlider(Qt.Orientation.Horizontal)
        self.sr_space_lead_slider.setRange(-50, 450)
        self.sr_space_lead_slider.setValue(140)
        self.sr_space_lead_slider.valueChanged.connect(self._on_sr_space_lead_change)
        col_r.addWidget(self.sr_space_lead_slider)
        sl_row.addLayout(col_r, 1)
        lay.addWidget(sl_card)

        cb_card = QFrame()
        cb_card.setObjectName("SubRowCard")
        cb_lay = QVBoxLayout(cb_card)
        cb_lay.setContentsMargins(10, 4, 10, 5)
        cb_lay.setSpacing(2)

        top_cb_row = QHBoxLayout()
        top_cb_row.setSpacing(6)
        self.sr_autotune_cb = CyberCheckBox("Tự hiệu chỉnh Perfect (Auto-Tune)  ")
        self.sr_autotune_cb.setChecked(True)
        self.sr_autotune_cb.toggled.connect(self._on_sr_autotune_toggle)
        self._scalable_checkboxes.append(self.sr_autotune_cb)
        top_cb_row.addWidget(self.sr_autotune_cb)
        top_cb_row.addStretch()

        rst_sr_btn = QPushButton("Mặc định")
        rst_sr_btn.setObjectName("CyberSubBtn")
        rst_sr_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        rst_sr_btn.setToolTip("Đặt lại bù trễ Nốt & SPACE về +14.0 ms")
        rst_sr_btn.clicked.connect(self._sr_reset_defaults)
        self._scalable_action_btns.append((rst_sr_btn, 25))
        top_cb_row.addWidget(rst_sr_btn)

        sr_dbg_btn = QPushButton("Debug (F9)")
        sr_dbg_btn.setObjectName("CyberActionBtn")
        sr_dbg_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        sr_dbg_btn.setToolTip("Chụp ảnh màn hình Speed Rhythm lưu vào audition/speed_rhythm_annotated.png")
        sr_dbg_btn.clicked.connect(self._sr_debug_capture)
        self._scalable_action_btns.append((sr_dbg_btn, 25))
        top_cb_row.addWidget(sr_dbg_btn)
        cb_lay.addLayout(top_cb_row)

        self.sr_limit_cb = CyberCheckBox("Giới hạn 50% thắng ở cấp >= 11 nốt (phím tắt F4)  ")
        self.sr_limit_cb.toggled.connect(self._on_sr_limit_toggle)
        self._scalable_checkboxes.append(self.sr_limit_cb)
        cb_lay.addWidget(self.sr_limit_cb)
        lay.addWidget(cb_card)

        info = QFrame()
        info.setObjectName("InfoBox")
        info_lay = QHBoxLayout(info)
        info_lay.setContentsMargins(10, 5, 10, 5)
        info_lay.setSpacing(8)
        self.sr_info_ico = QLabel()
        info_lay.addWidget(self.sr_info_ico, 0, Qt.AlignmentFlag.AlignTop)
        self.sr_info_txt = QLabel(
            "• Dành cho chế độ nhảy 3 làn ngang (Speed Rhythm V2): Hồi quy vạch laser toàn lượt + luồng bắn phím TIME_CRITICAL.\n"
            "• Phím [ / ] giảm/tăng 1.0 ms bù trễ  •  Auto-Tune tự đọc chữ PERFECT / RẤT TỐT dưới COMBO để tinh chỉnh."
        )
        self.sr_info_txt.setWordWrap(True)
        info_lay.addWidget(self.sr_info_txt, 1)
        lay.addWidget(info)
        lay.addStretch()

        self.panel_indices["speed_rhythm"] = self.settings_stack.addWidget(self._wrap_scroll(page))

    # ---------- PANEL 2: VẮT SỮA BÒ ----------
    def _build_panel_vat_sua_bo(self):
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 2, 0)
        lay.setSpacing(4)

        self.monitor_labels = [
            f"Màn {idx} ({m['width']}x{m['height']}{' - Chính' if pri else ''})"
            for idx, m, pri in self.monitors
        ] or ["Màn 1"]

        tpl_card = QFrame()
        tpl_card.setObjectName("SubRowCard")
        tc_lay = QVBoxLayout(tpl_card)
        tc_lay.setContentsMargins(10, 4, 10, 5)
        tc_lay.setSpacing(4)

        # Hàng 1: Mẫu [E] + trạng thái Minigame + Đổi mẫu + Vùng Minigame
        tr = QHBoxLayout()
        tr.setSpacing(6)
        t_lbl = QLabel("Mẫu [E]:")
        t_lbl.setStyleSheet("font-weight: 700; color: #e2e8ff;")
        tr.addWidget(t_lbl)

        self.vsb_tpl_preview = QLabel("Chưa có")
        self.vsb_tpl_preview.setStyleSheet(
            "background: #0b0e1c; border: 1px solid #353e78; border-radius: 6px; padding: 1px 4px;"
        )
        tr.addWidget(self.vsb_tpl_preview)

        self.vsb_tpl_status = QLabel("")
        self.vsb_tpl_status.setObjectName("ValuePill")
        tr.addWidget(self.vsb_tpl_status)
        tr.addStretch()

        cap_btn = QPushButton("Đổi mẫu")
        cap_btn.setObjectName("CyberSubBtn")
        cap_btn.setToolTip("Chỉ cần bấm nếu server thay đổi giao diện chữ [E] VẮT SỮA BÒ")
        cap_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cap_btn.clicked.connect(self._vsb_capture_template)
        self._scalable_action_btns.append((cap_btn, 26))
        tr.addWidget(cap_btn)

        self.vsb_mg_btn = QPushButton(self._vsb_mg_btn_text())
        self.vsb_mg_btn.setObjectName("CyberActionBtn")
        self.vsb_mg_btn.setToolTip("Kéo chọn vùng chứa vòng tròn Minigame (hoặc để Tự động giữa màn hình)")
        self.vsb_mg_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.vsb_mg_btn.clicked.connect(self._vsb_select_mg_region)
        self._scalable_action_btns.append((self.vsb_mg_btn, 26))
        tr.addWidget(self.vsb_mg_btn)

        rst_mg = QPushButton("↺")
        rst_mg.setObjectName("CyberSubBtn")
        rst_mg.setFixedWidth(28)
        rst_mg.setToolTip("Đặt lại vùng Minigame về Tự động")
        rst_mg.setCursor(Qt.CursorShape.PointingHandCursor)
        rst_mg.clicked.connect(self._vsb_reset_mg_region)
        self._scalable_action_btns.append((rst_mg, 26))
        tr.addWidget(rst_mg)
        tc_lay.addLayout(tr)

        # Hàng 2: Chọn Màn hình + Kéo chọn vùng quét E + Đặt lại
        mr = QHBoxLayout()
        mr.setSpacing(6)
        mr.addWidget(QLabel("Màn:"))
        self.vsb_mon_labels = ["Tự động (theo FiveM)"] + self.monitor_labels
        self.vsb_mon_combo = QComboBox()
        self.vsb_mon_combo.addItems(self.vsb_mon_labels)
        cur_idx = int(self.vsb_cfg.get("monitor_index", 0) or 0)
        cur_pos = cur_idx if 0 <= cur_idx < len(self.vsb_mon_labels) else 0
        self.vsb_mon_combo.setCurrentIndex(cur_pos)
        self.vsb_mon_combo.currentIndexChanged.connect(self._vsb_on_monitor_change)
        mr.addWidget(self.vsb_mon_combo, 1)

        self.vsb_region_btn = QPushButton(self._vsb_region_btn_text())
        self.vsb_region_btn.setObjectName("CyberSubBtn")
        self.vsb_region_btn.setToolTip("Kéo chọn vùng quét [E] trực tiếp trên bất kỳ màn hình nào")
        self.vsb_region_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.vsb_region_btn.clicked.connect(self._vsb_select_region)
        self._scalable_action_btns.append((self.vsb_region_btn, 26))
        mr.addWidget(self.vsb_region_btn, 1)

        rst_reg = QPushButton("↺")
        rst_reg.setObjectName("CyberSubBtn")
        rst_reg.setFixedWidth(28)
        rst_reg.setToolTip("Đặt lại vùng quét [E] mặc định bên phải màn hình")
        rst_reg.setCursor(Qt.CursorShape.PointingHandCursor)
        rst_reg.clicked.connect(self._vsb_reset_region)
        self._scalable_action_btns.append((rst_reg, 26))
        mr.addWidget(rst_reg)

        vsb_ref_mon = QPushButton("🔄")
        vsb_ref_mon.setObjectName("CyberSubBtn")
        vsb_ref_mon.setFixedWidth(28)
        vsb_ref_mon.setToolTip("Quét lại danh sách màn hình khi vừa cắm/đổi màn mới")
        vsb_ref_mon.setCursor(Qt.CursorShape.PointingHandCursor)
        vsb_ref_mon.clicked.connect(self._refresh_all_monitor_lists)
        self._scalable_action_btns.append((vsb_ref_mon, 26))
        mr.addWidget(vsb_ref_mon)

        vsb_live_btn = QPushButton("🔴 Live")
        vsb_live_btn.setObjectName("CyberActionBtn")
        vsb_live_btn.setToolTip("Xem trực tiếp màn hình & vùng quét Vắt Sữa Bò theo thời gian thực")
        vsb_live_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        vsb_live_btn.clicked.connect(self._open_live_preview)
        self._scalable_action_btns.append((vsb_live_btn, 26))
        mr.addWidget(vsb_live_btn)
        tc_lay.addLayout(mr)

        # Hàng 3: Ảnh kiểm tra thực tế (vẽ cả khung Xanh vùng [E] và khung Tím vùng Minigame!)
        sr = QHBoxLayout()
        sr.setSpacing(6)
        chk_lbl = QLabel("Ảnh quét:")
        chk_lbl.setStyleSheet("font-weight: 700; color: #7dd3fc;")
        sr.addWidget(chk_lbl)

        self.vsb_scan_thumb = QLabel("Bật F3 tự chụp kiểm tra")
        self.vsb_scan_thumb.setCursor(Qt.CursorShape.PointingHandCursor)
        self.vsb_scan_thumb.setToolTip("Bấm vào đây để mở ảnh toàn màn hình (có khung Xanh [E] & khung Tím Minigame)")
        self.vsb_scan_thumb.mousePressEvent = lambda _ev: self._vsb_open_scan_check()
        self.vsb_scan_thumb.setStyleSheet(
            "background: #0b0e1c; border: 1px solid #22c55e; border-radius: 6px; padding: 1px 6px; color: #86efac;"
        )
        sr.addWidget(self.vsb_scan_thumb)

        self.vsb_scan_info = QLabel("")
        self.vsb_scan_info.setObjectName("ValuePill")
        self.vsb_scan_info.hide()
        sr.addWidget(self.vsb_scan_info)
        sr.addStretch()

        snap_test_btn = QPushButton("Chụp thử")
        snap_test_btn.setObjectName("CyberSubBtn")
        snap_test_btn.setToolTip("Chụp ngay 1 tấm kiểm tra cả vùng [E] lẫn vùng Minigame")
        snap_test_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        snap_test_btn.clicked.connect(self._vsb_snap_test)
        self._scalable_action_btns.append((snap_test_btn, 25))
        sr.addWidget(snap_test_btn)

        open_chk_btn = QPushButton("Xem ảnh lớn")
        open_chk_btn.setObjectName("CyberActionBtn")
        open_chk_btn.setToolTip("Mở ảnh toàn màn hình có vẽ khung Xanh vùng [E] và khung Tím vùng Minigame")
        open_chk_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_chk_btn.clicked.connect(self._vsb_open_scan_check)
        self._scalable_action_btns.append((open_chk_btn, 25))
        sr.addWidget(open_chk_btn)
        tc_lay.addLayout(sr)
        lay.addWidget(tpl_card)

        # 2-column sliders
        sl_card = QFrame()
        sl_card.setObjectName("SubRowCard")
        sl_row = QHBoxLayout(sl_card)
        sl_row.setContentsMargins(10, 5, 10, 6)
        sl_row.setSpacing(14)

        col_l = QVBoxLayout()
        col_l.setSpacing(3)
        r1 = QHBoxLayout()
        r1.addWidget(QLabel("Ngưỡng nhận diện:"))
        r1.addStretch()
        self.vsb_thresh_lbl = QLabel(f"{self.vsb_cfg['threshold']:.2f}")
        self.vsb_thresh_lbl.setObjectName("ValuePill")
        r1.addWidget(self.vsb_thresh_lbl)
        col_l.addLayout(r1)

        self.vsb_thresh_slider = QSlider(Qt.Orientation.Horizontal)
        self.vsb_thresh_slider.setRange(40, 95)
        self.vsb_thresh_slider.setValue(int(round(self.vsb_cfg["threshold"] * 100)))
        self.vsb_thresh_slider.valueChanged.connect(self._vsb_on_thresh)
        col_l.addWidget(self.vsb_thresh_slider)
        sl_row.addLayout(col_l, 1)

        col_r = QVBoxLayout()
        col_r.setSpacing(3)
        r2 = QHBoxLayout()
        r2.addWidget(QLabel("Chờ giữa 2 lần E:"))
        r2.addStretch()
        self.vsb_cd_lbl = QLabel(f"{self.vsb_cfg['cooldown']:.1f}s")
        self.vsb_cd_lbl.setObjectName("ValuePill")
        r2.addWidget(self.vsb_cd_lbl)
        col_r.addLayout(r2)

        self.vsb_cd_slider = QSlider(Qt.Orientation.Horizontal)
        self.vsb_cd_slider.setRange(3, 100)
        self.vsb_cd_slider.setValue(int(round(self.vsb_cfg["cooldown"] * 10)))
        self.vsb_cd_slider.valueChanged.connect(self._vsb_on_cd)
        col_r.addWidget(self.vsb_cd_slider)
        sl_row.addLayout(col_r, 1)
        lay.addWidget(sl_card)

        cb_card = QFrame()
        cb_card.setObjectName("SubRowCard")
        cb_lay = QVBoxLayout(cb_card)
        cb_lay.setContentsMargins(10, 3, 10, 4)
        cb_lay.setSpacing(1)

        self.vsb_auto_mg_cb = CyberCheckBox("Tự giải minigame vòng tròn WASD sau khi ấn E")
        self.vsb_auto_mg_cb.setChecked(bool(self.vsb_cfg["auto_minigame"]))
        self.vsb_auto_mg_cb.toggled.connect(self._vsb_save_checks)
        self._scalable_checkboxes.append(self.vsb_auto_mg_cb)
        cb_lay.addWidget(self.vsb_auto_mg_cb)

        self.vsb_once_cb = CyberCheckBox("Chỉ ấn E 1 lần mỗi khi hiện chữ (tự nhường phím khi Alt+Tab)")
        self.vsb_once_cb.setChecked(bool(self.vsb_cfg["once_per_appear"]))
        self.vsb_once_cb.toggled.connect(self._vsb_save_checks)
        self._scalable_checkboxes.append(self.vsb_once_cb)
        cb_lay.addWidget(self.vsb_once_cb)
        lay.addWidget(cb_card)
        lay.addStretch()

        self.panel_indices["vat_sua_bo"] = self.settings_stack.addWidget(self._wrap_scroll(inner))

    # ---------- PANEL 3: CÂU CÁ ----------
    def _build_panel_cau_ca(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 2, 4, 2)
        lay.setSpacing(6)

        cfg_card = QFrame()
        cfg_card.setObjectName("SubRowCard")
        cl = QVBoxLayout(cfg_card)
        cl.setContentsMargins(10, 6, 10, 7)
        cl.setSpacing(6)

        # Hàng 0: Chọn Màn Hình Đa Màn + Quét lại màn + Nút 🔴 LIVE XEM
        r0 = QHBoxLayout()
        r0.setSpacing(6)
        r0.addWidget(QLabel("Màn hình:"))
        self.cc_mon_labels = ["Tự động (bám theo FiveM)"] + self.monitor_labels
        self.cc_mon_combo = QComboBox()
        self.cc_mon_combo.addItems(self.cc_mon_labels)
        cur_gm = self.global_monitor_idx if 0 <= self.global_monitor_idx < len(self.cc_mon_labels) else 0
        self.cc_mon_combo.setCurrentIndex(cur_gm)
        self.cc_mon_combo.currentIndexChanged.connect(self._cc_on_monitor_change)
        r0.addWidget(self.cc_mon_combo, 1)

        cc_ref_btn = QPushButton("🔄 Quét màn")
        cc_ref_btn.setObjectName("CyberSubBtn")
        cc_ref_btn.setToolTip("Cập nhật lại danh sách màn hình ngay khi vừa cắm/đổi màn khác")
        cc_ref_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cc_ref_btn.clicked.connect(self._refresh_all_monitor_lists)
        self._scalable_action_btns.append((cc_ref_btn, 27))
        r0.addWidget(cc_ref_btn)

        cc_live_btn = QPushButton("🔴 LIVE XEM HỒ & CÁ")
        cc_live_btn.setObjectName("CyberActionBtn")
        cc_live_btn.setToolTip(
            "Mở khung xem trực tiếp màn hình đang quét, thấy rõ điểm Confirm, khung Hồ nước & vòng ngắm Cá!"
        )
        cc_live_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cc_live_btn.clicked.connect(self._open_live_preview)
        self._scalable_action_btns.append((cc_live_btn, 27))
        r0.addWidget(cc_live_btn)
        cl.addLayout(r0)

        # Hàng 1: Tọa độ CONFIRM + Chấm điểm trực tiếp + Áp dụng + Mặc định
        r1 = QHBoxLayout()
        r1.setSpacing(6)
        r1.addWidget(QLabel("CONFIRM (X, Y):"))
        self.cc_cx_edit = QLineEdit("1090")
        self.cc_cy_edit = QLineEdit("645")
        r1.addWidget(self.cc_cx_edit)
        r1.addWidget(self.cc_cy_edit)

        pick_cf_btn = QPushButton("🎯 Chấm Confirm")
        pick_cf_btn.setObjectName("CyberActionBtn")
        pick_cf_btn.setToolTip("Click trực tiếp lên nút CONFIRM trên bất kỳ màn hình nào để lấy chuẩn tọa độ!")
        pick_cf_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        pick_cf_btn.clicked.connect(self._cc_pick_confirm_point)
        self._scalable_action_btns.append((pick_cf_btn, 27))
        r1.addWidget(pick_cf_btn)

        apply_btn = QPushButton("Áp dụng")
        apply_btn.setObjectName("CyberSubBtn")
        apply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        apply_btn.clicked.connect(self._cc_apply_settings)
        self._scalable_action_btns.append((apply_btn, 27))
        r1.addWidget(apply_btn)

        def_btn = QPushButton("Mặc định")
        def_btn.setObjectName("CyberSubBtn")
        def_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        def_btn.clicked.connect(self._cc_reset_defaults)
        self._scalable_action_btns.append((def_btn, 27))
        r1.addWidget(def_btn)
        r1.addStretch()
        cl.addLayout(r1)

        # Hàng 2: Vùng hồ nước
        r2 = QHBoxLayout()
        self.cc_roi_lbl = QLabel("Vùng hồ: Tự động co giãn đa màn hình & độ phân giải")
        self.cc_roi_lbl.setStyleSheet("color: #4ade80; font-weight: 600;")
        r2.addWidget(self.cc_roi_lbl)
        r2.addStretch()
        roi_btn = QPushButton("🔲 Kéo chọn vùng hồ")
        roi_btn.setObjectName("CyberSubBtn")
        roi_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        roi_btn.clicked.connect(self._cc_select_roi)
        self._scalable_action_btns.append((roi_btn, 27))
        r2.addWidget(roi_btn)
        cl.addLayout(r2)
        lay.addWidget(cfg_card)

        sl_card = QFrame()
        sl_card.setObjectName("SubRowCard")
        sl = QVBoxLayout(sl_card)
        sl.setContentsMargins(10, 8, 10, 8)
        sl.setSpacing(5)
        wt = QHBoxLayout()
        wt.addWidget(QLabel("Nghỉ giữa các chu kỳ câu:"))
        wt.addStretch()
        self.cc_wait_val = QLabel("3.0s")
        self.cc_wait_val.setObjectName("ValuePill")
        wt.addWidget(self.cc_wait_val)
        sl.addLayout(wt)

        self.cc_wait_slider = QSlider(Qt.Orientation.Horizontal)
        self.cc_wait_slider.setRange(5, 100)
        self.cc_wait_slider.setValue(30)
        self.cc_wait_slider.valueChanged.connect(self._cc_on_wait_change)
        sl.addWidget(self.cc_wait_slider)
        lay.addWidget(sl_card)

        info = QFrame()
        info.setObjectName("InfoBox")
        il = QHBoxLayout(info)
        il.setContentsMargins(10, 8, 10, 8)
        il.setSpacing(8)
        self.cc_info_ico = QLabel()
        il.addWidget(self.cc_info_ico, 0, Qt.AlignmentFlag.AlignTop)
        self.cc_info_txt = QLabel(
            "• Đổi sang màn hình khác? Bấm [🔴 LIVE XEM HỒ & CÁ] để xem trực tiếp màn đang quét, đổi Màn 1/2 nóng hoặc chấm thẳng nút CONFIRM & kéo VÙNG HỒ ngay trên Live!\n"
            "• Quy trình: Nhấn phím 4 → Chờ 1s Click CONFIRM → Quét hồ nước & tự di chuột bám cá 2 lượt rồi lặp lại."
        )
        self.cc_info_txt.setWordWrap(True)
        il.addWidget(self.cc_info_txt, 1)
        lay.addWidget(info)
        lay.addStretch()

        self.panel_indices["cau_ca"] = self.settings_stack.addWidget(self._wrap_scroll(page))

    # ---------- PANEL 4: ĐẤM BỐC ----------
    def _build_panel_dam_boc(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 2, 4, 2)
        lay.setSpacing(10)

        info = QFrame()
        info.setObjectName("InfoBox")
        il = QHBoxLayout(info)
        il.setContentsMargins(12, 10, 12, 10)
        il.setSpacing(8)
        self.db_info_ico = QLabel()
        il.addWidget(self.db_info_ico, 0, Qt.AlignmentFlag.AlignTop)
        self.db_info_txt = QLabel(
            "Luồng hoạt động tự động (Tốc độ quét 1ms bằng SendInput):\n"
            "• Thấy nút 'Bắt đầu' (thanh hồng dài) → Tự động click.\n"
            "• Ô Q hoặc D sáng hồng → Bấm ngay phím tương ứng không độ trễ.\n"
            "• Hết hiệp thấy nút 'Tập tiếp' → Tự click để lặp lại vô hạn.\n"
            "• Lưu ý: Mở bảng BAO ĐẤM ở chế độ Borderless / Windowed rồi bấm F3."
        )
        self.db_info_txt.setWordWrap(True)
        il.addWidget(self.db_info_txt, 1)
        lay.addWidget(info)

        br = QHBoxLayout()
        dbg_btn = QPushButton("  Chụp ảnh Debug vùng quét Đấm Bốc (F9)")
        dbg_btn.setObjectName("CyberActionBtn")
        dbg_btn.setIcon(QIcon(make_ui_pixmap("doc", "#c4b5fd", 15)))
        dbg_btn.setIconSize(QSize(14, 14))
        dbg_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        dbg_btn.clicked.connect(self._damboc_debug_capture)
        self._scalable_action_btns.append((dbg_btn, 34))
        br.addWidget(dbg_btn)
        br.addStretch()
        lay.addLayout(br)
        lay.addStretch()

        self.panel_indices["dam_boc"] = self.settings_stack.addWidget(self._wrap_scroll(page))

    # ---------- PANEL 5: MỞ RÁC (AUTO E) ----------
    def _build_panel_mo_rac(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 2, 4, 2)
        lay.setSpacing(8)

        sl_card = QFrame()
        sl_card.setObjectName("SubRowCard")
        sl = QVBoxLayout(sl_card)
        sl.setContentsMargins(10, 8, 10, 8)
        sl.setSpacing(6)

        rt = QHBoxLayout()
        self.mr_bolt_ico = QLabel()
        rt.addWidget(self.mr_bolt_ico)
        rt.addWidget(QLabel("Chu kỳ nhấn phím E (giây):"))
        rt.addStretch()
        self.mr_interval_val = QLabel("5.0s")
        self.mr_interval_val.setObjectName("ValuePill")
        rt.addWidget(self.mr_interval_val)
        sl.addLayout(rt)

        self.mr_interval_slider = QSlider(Qt.Orientation.Horizontal)
        self.mr_interval_slider.setRange(10, 150)
        self.mr_interval_slider.setValue(50)
        self.mr_interval_slider.valueChanged.connect(self._mr_on_interval_change)
        sl.addWidget(self.mr_interval_slider)
        lay.addWidget(sl_card)

        prog_card = QFrame()
        prog_card.setObjectName("SubRowCard")
        pl = QVBoxLayout(prog_card)
        pl.setContentsMargins(10, 8, 10, 10)
        pl.setSpacing(6)
        self.mr_countdown_lbl = QLabel("Đếm ngược lần bấm tiếp theo: --")
        self.mr_countdown_lbl.setStyleSheet("color: #e2e8ff; font-weight: 700;")
        pl.addWidget(self.mr_countdown_lbl)

        self.mr_progress = QProgressBar()
        self.mr_progress.setRange(0, 1000)
        self.mr_progress.setValue(0)
        pl.addWidget(self.mr_progress)
        lay.addWidget(prog_card)

        info = QFrame()
        info.setObjectName("InfoBox")
        il = QHBoxLayout(info)
        il.setContentsMargins(10, 8, 10, 8)
        il.setSpacing(8)
        self.mr_info_ico = QLabel()
        il.addWidget(self.mr_info_ico)
        self.mr_info_txt = QLabel("• Gửi phím E chuẩn DirectInput (giữ 0.15s) và tự kích hoạt cửa sổ FiveM.")
        self.mr_info_txt.setWordWrap(True)
        il.addWidget(self.mr_info_txt, 1)
        lay.addWidget(info)
        lay.addStretch()

        self.panel_indices["mo_rac"] = self.settings_stack.addWidget(self._wrap_scroll(page))

    # ---------- PANEL 6: CHẶT CÂY PRO [E] ----------
    def _build_panel_chat_cay(self):
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 2, 0)
        lay.setSpacing(4)

        tpl_card = QFrame()
        tpl_card.setObjectName("SubRowCard")
        tc_lay = QVBoxLayout(tpl_card)
        tc_lay.setContentsMargins(10, 4, 10, 5)
        tc_lay.setSpacing(4)

        # Hàng 1: Mẫu [E] + trạng thái bộ mẫu + nút Đổi mẫu gọn + Test Vứt Gỗ (F10)
        tr = QHBoxLayout()
        tr.setSpacing(6)
        t_lbl = QLabel("Mẫu [E]:")
        t_lbl.setStyleSheet("font-weight: 700; color: #e2e8ff;")
        tr.addWidget(t_lbl)

        self.ccay_tpl_preview = QLabel("Chưa có")
        self.ccay_tpl_preview.setStyleSheet(
            "background: #0b0e1c; border: 1px solid #353e78; border-radius: 6px; padding: 1px 4px;"
        )
        tr.addWidget(self.ccay_tpl_preview)

        self.ccay_tpl_status = QLabel("")
        self.ccay_tpl_status.setObjectName("ValuePill")
        tr.addWidget(self.ccay_tpl_status)
        tr.addStretch()

        cap_btn = QPushButton("Đổi mẫu")
        cap_btn.setObjectName("CyberSubBtn")
        cap_btn.setToolTip("Chỉ cần bấm nếu server thay đổi giao diện chữ [E] CHẶT CÂY")
        cap_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cap_btn.clicked.connect(self._ccay_capture_template)
        self._scalable_action_btns.append((cap_btn, 26))
        tr.addWidget(cap_btn)

        test_drop_btn = QPushButton("Test Vứt Gỗ (F10)")
        test_drop_btn.setObjectName("CyberActionBtn")
        test_drop_btn.setToolTip("Kiểm tra tự mở túi Tab và kéo gỗ xuống ô trống ĐỒ DƯỚI ĐẤT")
        test_drop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        test_drop_btn.clicked.connect(self._ccay_test_drop)
        self._scalable_action_btns.append((test_drop_btn, 26))
        tr.addWidget(test_drop_btn)
        tc_lay.addLayout(tr)

        # Hàng 2: Chọn Màn hình + Kéo chọn vùng quét E + Đặt lại
        mr = QHBoxLayout()
        mr.setSpacing(6)
        mr.addWidget(QLabel("Màn:"))
        self.ccay_mon_labels = ["Tự động (theo FiveM)"] + self.monitor_labels
        self.ccay_mon_combo = QComboBox()
        self.ccay_mon_combo.addItems(self.ccay_mon_labels)
        cur_idx = int(self.ccay_cfg.get("monitor_idx", 0) or 0)
        cur_pos = cur_idx if 0 <= cur_idx < len(self.ccay_mon_labels) else 0
        self.ccay_mon_combo.setCurrentIndex(cur_pos)
        self.ccay_mon_combo.currentIndexChanged.connect(self._ccay_on_monitor_change)
        mr.addWidget(self.ccay_mon_combo, 1)

        self.ccay_region_btn = QPushButton(self._ccay_region_btn_text())
        self.ccay_region_btn.setObjectName("CyberSubBtn")
        self.ccay_region_btn.setToolTip("Kéo chọn vùng quét [E] trực tiếp trên bất kỳ màn hình nào")
        self.ccay_region_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ccay_region_btn.clicked.connect(self._ccay_select_region)
        self._scalable_action_btns.append((self.ccay_region_btn, 26))
        mr.addWidget(self.ccay_region_btn, 1)

        rst_reg = QPushButton("↺")
        rst_reg.setObjectName("CyberSubBtn")
        rst_reg.setFixedWidth(28)
        rst_reg.setToolTip("Đặt lại vùng quét mặc định bên phải màn hình")
        rst_reg.setCursor(Qt.CursorShape.PointingHandCursor)
        rst_reg.clicked.connect(self._ccay_reset_region)
        self._scalable_action_btns.append((rst_reg, 26))
        mr.addWidget(rst_reg)

        ccay_ref_mon = QPushButton("🔄")
        ccay_ref_mon.setObjectName("CyberSubBtn")
        ccay_ref_mon.setFixedWidth(28)
        ccay_ref_mon.setToolTip("Quét lại danh sách màn hình khi vừa cắm/đổi màn mới")
        ccay_ref_mon.setCursor(Qt.CursorShape.PointingHandCursor)
        ccay_ref_mon.clicked.connect(self._refresh_all_monitor_lists)
        self._scalable_action_btns.append((ccay_ref_mon, 26))
        mr.addWidget(ccay_ref_mon)

        ccay_live_btn = QPushButton("🔴 Live")
        ccay_live_btn.setObjectName("CyberActionBtn")
        ccay_live_btn.setToolTip("Xem trực tiếp màn hình & vùng quét Chặt Cây theo thời gian thực")
        ccay_live_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ccay_live_btn.clicked.connect(self._open_live_preview)
        self._scalable_action_btns.append((ccay_live_btn, 26))
        mr.addWidget(ccay_live_btn)
        tc_lay.addLayout(mr)

        # Hàng 3: Ảnh kiểm tra vùng quét thực tế (gọn gàng, không trùng nhãn)
        sr = QHBoxLayout()
        sr.setSpacing(6)
        chk_lbl = QLabel("Ảnh quét:")
        chk_lbl.setStyleSheet("font-weight: 700; color: #7dd3fc;")
        sr.addWidget(chk_lbl)

        self.ccay_scan_thumb = QLabel("Bật F3 tự chụp kiểm tra")
        self.ccay_scan_thumb.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ccay_scan_thumb.setToolTip("Bấm vào đây để mở ảnh toàn màn hình có vẽ khung xanh vùng quét")
        self.ccay_scan_thumb.mousePressEvent = lambda _ev: self._ccay_open_scan_check()
        self.ccay_scan_thumb.setStyleSheet(
            "background: #0b0e1c; border: 1px solid #22c55e; border-radius: 6px; padding: 1px 6px; color: #86efac;"
        )
        sr.addWidget(self.ccay_scan_thumb)

        self.ccay_scan_info = QLabel("")
        self.ccay_scan_info.setObjectName("ValuePill")
        self.ccay_scan_info.hide()
        sr.addWidget(self.ccay_scan_info)
        sr.addStretch()

        snap_test_btn = QPushButton("Chụp thử")
        snap_test_btn.setObjectName("CyberSubBtn")
        snap_test_btn.setToolTip("Chụp ngay 1 tấm để xem đang quét màn hình nào & độ khớp bao nhiêu")
        snap_test_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        snap_test_btn.clicked.connect(self._ccay_snap_test)
        self._scalable_action_btns.append((snap_test_btn, 25))
        sr.addWidget(snap_test_btn)

        open_chk_btn = QPushButton("Xem ảnh lớn")
        open_chk_btn.setObjectName("CyberActionBtn")
        open_chk_btn.setToolTip("Mở tấm ảnh toàn màn hình có vẽ khung xanh vùng quét [E]")
        open_chk_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_chk_btn.clicked.connect(self._ccay_open_scan_check)
        self._scalable_action_btns.append((open_chk_btn, 25))
        sr.addWidget(open_chk_btn)
        tc_lay.addLayout(sr)
        lay.addWidget(tpl_card)

        # 2-column sliders
        sl_card = QFrame()
        sl_card.setObjectName("SubRowCard")
        sl_row = QHBoxLayout(sl_card)
        sl_row.setContentsMargins(10, 5, 10, 6)
        sl_row.setSpacing(14)

        col_l = QVBoxLayout()
        col_l.setSpacing(3)
        r1 = QHBoxLayout()
        r1.addWidget(QLabel("Ngưỡng nhận diện:"))
        r1.addStretch()
        self.ccay_thresh_lbl = QLabel(f"{self.ccay_cfg['threshold']:.2f}")
        self.ccay_thresh_lbl.setObjectName("ValuePill")
        r1.addWidget(self.ccay_thresh_lbl)
        col_l.addLayout(r1)

        self.ccay_thresh_slider = QSlider(Qt.Orientation.Horizontal)
        self.ccay_thresh_slider.setRange(40, 95)
        self.ccay_thresh_slider.setValue(int(round(self.ccay_cfg["threshold"] * 100)))
        self.ccay_thresh_slider.valueChanged.connect(self._ccay_on_thresh)
        col_l.addWidget(self.ccay_thresh_slider)
        sl_row.addLayout(col_l, 1)

        col_r = QVBoxLayout()
        col_r.setSpacing(3)
        r2 = QHBoxLayout()
        r2.addWidget(QLabel("Chờ giữa 2 lần E:"))
        r2.addStretch()
        self.ccay_cd_lbl = QLabel(f"{self.ccay_cfg['cooldown']:.1f}s")
        self.ccay_cd_lbl.setObjectName("ValuePill")
        r2.addWidget(self.ccay_cd_lbl)
        col_r.addLayout(r2)

        self.ccay_cd_slider = QSlider(Qt.Orientation.Horizontal)
        self.ccay_cd_slider.setRange(3, 100)
        self.ccay_cd_slider.setValue(int(round(self.ccay_cfg["cooldown"] * 10)))
        self.ccay_cd_slider.valueChanged.connect(self._ccay_on_cd)
        col_r.addWidget(self.ccay_cd_slider)
        sl_row.addLayout(col_r, 1)
        lay.addWidget(sl_card)

        # Tùy chọn tự động (gọn 2 dòng chính, tự động co giãn theo độ phân giải cửa sổ FiveM)
        cb_card = QFrame()
        cb_card.setObjectName("SubRowCard")
        cb_lay = QVBoxLayout(cb_card)
        cb_lay.setContentsMargins(10, 3, 10, 4)
        cb_lay.setSpacing(1)

        self.ccay_once_cb = CyberCheckBox("Chỉ ấn E 1 lần mỗi khi hiện chữ (tự nhường phím khi Alt+Tab)")
        self.ccay_once_cb.setChecked(bool(self.ccay_cfg["once_per_appear"]))
        self.ccay_once_cb.toggled.connect(self._ccay_save_checks)
        self._scalable_checkboxes.append(self.ccay_once_cb)
        cb_lay.addWidget(self.ccay_once_cb)

        self.ccay_autodrop_cb = CyberCheckBox("Tự mở túi kéo gỗ vào ô trống ĐỒ DƯỚI ĐẤT khi túi đầy")
        self.ccay_autodrop_cb.setChecked(bool(self.ccay_cfg.get("auto_drop_full", True)))
        self.ccay_autodrop_cb.toggled.connect(self._ccay_save_checks)
        self._scalable_checkboxes.append(self.ccay_autodrop_cb)
        cb_lay.addWidget(self.ccay_autodrop_cb)
        lay.addWidget(cb_card)
        lay.addStretch()

        self.panel_indices["chat_cay"] = self.settings_stack.addWidget(self._wrap_scroll(inner))

    # ---------- PANEL 7: RÃ XE MAX (AUTO LĂN CHUỘT) ----------
    def _build_panel_ra_xe(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 1, 2, 1)
        lay.setSpacing(6)

        sl_card = QFrame()
        sl_card.setObjectName("SubRowCard")
        sl = QVBoxLayout(sl_card)
        sl.setContentsMargins(10, 6, 10, 7)
        sl.setSpacing(5)

        # Thanh 1: Số nấc lăn mỗi nhịp
        r1 = QHBoxLayout()
        r1.setSpacing(6)
        self.rx_bolt_ico = QLabel()
        r1.addWidget(self.rx_bolt_ico)
        r1.addWidget(QLabel("Số nấc lăn xuống mỗi nhịp (phím [ / ]):"))
        r1.addStretch()
        self.rx_notches_val = QLabel("15 nấc")
        self.rx_notches_val.setObjectName("ValuePill")
        r1.addWidget(self.rx_notches_val)
        sl.addLayout(r1)

        self.rx_notches_slider = QSlider(Qt.Orientation.Horizontal)
        self.rx_notches_slider.setRange(1, 100)
        self.rx_notches_slider.setValue(15)
        self.rx_notches_slider.valueChanged.connect(self._rx_on_notches_change)
        sl.addWidget(self.rx_notches_slider)

        # Thanh 2: Thời gian ngưng giữa 2 nhịp lăn
        r2 = QHBoxLayout()
        r2.setSpacing(6)
        r2.addWidget(QLabel("Thời gian ngưng giữa 2 lần lăn (phím - / =):"))
        r2.addStretch()
        self.rx_pause_val = QLabel("0.50s")
        self.rx_pause_val.setObjectName("ValuePill")
        r2.addWidget(self.rx_pause_val)

        rst_rx = QPushButton("Mặc định")
        rst_rx.setObjectName("CyberSubBtn")
        rst_rx.setCursor(Qt.CursorShape.PointingHandCursor)
        rst_rx.setToolTip("Đặt lại chuẩn gốc: 15 nấc / nghỉ 0.50s")
        rst_rx.clicked.connect(self._rx_reset_defaults)
        self._scalable_action_btns.append((rst_rx, 24))
        r2.addWidget(rst_rx)
        sl.addLayout(r2)

        self.rx_pause_slider = QSlider(Qt.Orientation.Horizontal)
        self.rx_pause_slider.setRange(1, 100)  # 1..100 * 0.05s = 0.05s..5.00s
        self.rx_pause_slider.setValue(10)      # 10 * 0.05s = 0.50s
        self.rx_pause_slider.valueChanged.connect(self._rx_on_pause_change)
        sl.addWidget(self.rx_pause_slider)
        lay.addWidget(sl_card)

        info = QFrame()
        info.setObjectName("InfoBox")
        il = QHBoxLayout(info)
        il.setContentsMargins(10, 7, 10, 7)
        il.setSpacing(8)
        self.rx_info_ico = QLabel()
        il.addWidget(self.rx_info_ico, 0, Qt.AlignmentFlag.AlignTop)
        self.rx_info_txt = QLabel(
            "• Đặt con trỏ chuột vào điểm cần lăn trong game rồi bấm phím nóng để BẬT/TẮT.\n"
            "• Phím [ / ] : Giảm / Tăng nhanh ±3 nấc mỗi lần lăn ngay khi đang trong game.\n"
            "• Phím - / = : Giảm / Tăng nhanh ±0.05s thời gian ngưng giữa 2 nhịp lăn."
        )
        self.rx_info_txt.setWordWrap(True)
        il.addWidget(self.rx_info_txt, 1)
        lay.addWidget(info)
        lay.addStretch()

        self.panel_indices["ra_xe"] = self.settings_stack.addWidget(self._wrap_scroll(page))

    # ================= TURN SWITCHING & HOTKEY TOGGLE =================
    @property
    def _hk_name(self) -> str:
        return vk_to_name(self.toggle_vk, "F3")

    @property
    def _stop_hk_name(self) -> str:
        return vk_to_name(self.stop_vk, "END")

    def _refresh_hotkey_labels(self):
        hk = self._hk_name
        shk = self._stop_hk_name
        self.setWindowTitle(f"Map Turn Hub - Phím {hk} Bật/Tắt")
        self.tb_title.setText(f"Map Turn Hub - Phím {hk} Bật/Tắt")
        self.f3_txt.setText(f"PHÍM NÓNG: {hk}")
        self.hk_lbl.setText(f"{hk:<6s}: Bật / Tắt turn chọn\n{shk:<6s}: Dừng khẩn cấp")
        self._refresh_run_state_ui()

    def _open_hotkey_settings(self):
        self.is_editing_hotkey = True
        try:
            dlg = CyberSettingsDialog(
                self,
                toggle_vk=self.toggle_vk,
                stop_vk=self.stop_vk,
                hud_enabled=self.mini_hud_enabled,
                hud_pos=self.mini_hud_pos,
            )
            if dlg.exec():
                vals = dlg.result_values()
                self.toggle_vk = vals["toggle_vk"]
                self.stop_vk = vals["stop_vk"]
                self.mini_hud_enabled = vals["mini_hud_enabled"]
                self.mini_hud_pos = vals["mini_hud_pos"]
                self.hub_cfg["toggle_vk"] = self.toggle_vk
                self.hub_cfg["stop_vk"] = self.stop_vk
                self.hub_cfg["mini_hud_enabled"] = self.mini_hud_enabled
                self.hub_cfg["mini_hud_pos"] = self.mini_hud_pos
                save_hub_settings(self.hub_cfg)
                self._refresh_hotkey_labels()
                self._sync_mini_hud(force_vp=True)
                self._append_log(
                    f"[HUB] Đã lưu cài đặt: Bật/Tắt=[{self._hk_name}], Dừng=[{self._stop_hk_name}], "
                    f"Mini HUD={'BẬT' if self.mini_hud_enabled else 'TẮT'}"
                )
        finally:
            self.is_editing_hotkey = False

    def _sync_mini_hud(
        self,
        status_text: str | None = None,
        status_color: str = "#4ade80",
        force_vp: bool = False,
    ):
        if self.app_closing.is_set() or not self.mini_hud_enabled or self.is_snipping:
            if self.mini_hud.isVisible():
                self.mini_hud.hide()
            return

        now = time.perf_counter()
        if force_vp or self._cached_hud_vp is None or (now - self._last_hud_vp_check >= 1.2):
            self._last_hud_vp_check = now
            try:
                self._cached_hud_vp = resolve_fivem_viewport()
            except Exception:
                self._cached_hud_vp = None

        meta = self._get_meta(self.selected_turn_id)
        is_run = self.active_running_turn_id == self.selected_turn_id
        st = status_text if status_text is not None else ("Đang chạy..." if is_run else "Sẵn sàng")
        self.mini_hud.update_hud(
            turn_name=meta["nav_label"],
            status_text=st,
            hotkey_name=self._hk_name,
            running=is_run,
            status_color=status_color,
            vp=self._cached_hud_vp,
            pos_mode=self.mini_hud_pos,
        )

    def _restore_saved_turn_params(self):
        tp = self.hub_cfg.get("turn_params", {})
        if not isinstance(tp, dict):
            return

        # Audition
        aud = tp.get("audition", {})
        if isinstance(aud, dict):
            auto_meal = bool(aud.get("auto_eat_drink", True))
            self.aud_auto_meal_cb.blockSignals(True)
            self.aud_auto_meal_cb.setChecked(auto_meal)
            self.aud_auto_meal_cb.blockSignals(False)
            self.workers["audition"].auto_eat_drink = auto_meal
            region = parse_meal_hud_region(aud.get("meal_hud_region"))
            self.workers["audition"].meal_hud_region = region
            if region is not None:
                self.aud_meal_region_btn.setText("Đổi vùng HUD")
            if "space_lead_px" in aud:
                lead = max(-6.0, min(20.0, float(aud["space_lead_px"])))
                self.aud_lead_slider.blockSignals(True)
                self.aud_lead_slider.setValue(int(round(lead * 10)))
                self.aud_lead_slider.blockSignals(False)
                self.workers["audition"].space_lead_px = lead
                self.aud_lead_val.setText(f"{lead:+.1f} px")
            if "limit_12key_50pct" in aud:
                lim = bool(aud["limit_12key_50pct"])
                self.aud_limit12_cb.blockSignals(True)
                self.aud_limit12_cb.setChecked(lim)
                self.aud_limit12_cb.blockSignals(False)
                self.workers["audition"].limit_12key_50pct = lim
            if "auto_room" in aud:
                ar_en = bool(aud["auto_room"])
                self.aud_autoroom_cb.blockSignals(True)
                self.aud_autoroom_cb.setChecked(ar_en)
                self.aud_autoroom_cb.blockSignals(False)
                self.workers["audition"].auto_room = ar_en
                self.aud_room_mode_combo.setEnabled(ar_en)
            mode_str = str(aud.get("auto_room_mode", "join"))
            np_cnt = max(1, min(5, int(aud.get("auto_room_players", 1))))
            self.workers["audition"].auto_room_players = np_cnt
            if mode_str == "host":
                self.workers["audition"].auto_room_mode = "host"
                combo_idx = np_cnt  # 1..5 -> index 1..5
            else:
                self.workers["audition"].auto_room_mode = "join"
                combo_idx = 0
            self.aud_room_mode_combo.blockSignals(True)
            self.aud_room_mode_combo.setCurrentIndex(combo_idx)
            self.aud_room_mode_combo.blockSignals(False)

        # Speed Rhythm V2
        sr = tp.get("speed_rhythm", {})
        if isinstance(sr, dict):
            w_sr: SpeedRhythmTurnWorker = self.workers["speed_rhythm"]
            if "note_latency_ms" in sr:
                nl = max(-5.0, min(45.0, float(sr["note_latency_ms"])))
                w_sr.note_latency_ms = nl
                self.sr_note_lead_slider.blockSignals(True)
                self.sr_note_lead_slider.setValue(int(round(nl * 10)))
                self.sr_note_lead_slider.blockSignals(False)
                self.sr_note_lead_val.setText(f"{nl:+.1f} ms")
            if "space_latency_ms" in sr:
                sl_v = max(-5.0, min(45.0, float(sr["space_latency_ms"])))
                w_sr.space_latency_ms = sl_v
                self.sr_space_lead_slider.blockSignals(True)
                self.sr_space_lead_slider.setValue(int(round(sl_v * 10)))
                self.sr_space_lead_slider.blockSignals(False)
                self.sr_space_lead_val.setText(f"{sl_v:+.1f} ms")
            if "auto_tune" in sr:
                at = bool(sr["auto_tune"])
                w_sr.auto_tune = at
                self.sr_autotune_cb.blockSignals(True)
                self.sr_autotune_cb.setChecked(at)
                self.sr_autotune_cb.blockSignals(False)
            if "limit_high_50pct" in sr:
                lim_sr = bool(sr["limit_high_50pct"])
                w_sr.limit_high_50pct = lim_sr
                self.sr_limit_cb.blockSignals(True)
                self.sr_limit_cb.setChecked(lim_sr)
                self.sr_limit_cb.blockSignals(False)

        # Câu Cá
        cc = tp.get("cau_ca", {})
        if isinstance(cc, dict):
            w_cc: CauCaTurnWorker = self.workers["cau_ca"]
            m_cc = max(0, int(cc.get("monitor_idx", self.global_monitor_idx) or 0))
            if m_cc > len(self.monitors):
                m_cc = 0
            w_cc.monitor_idx = m_cc
            if 0 <= m_cc < self.cc_mon_combo.count():
                self.cc_mon_combo.blockSignals(True)
                self.cc_mon_combo.setCurrentIndex(m_cc)
                self.cc_mon_combo.blockSignals(False)
            if "confirm_x" in cc and "confirm_y" in cc:
                w_cc.confirm_x = int(cc["confirm_x"])
                w_cc.confirm_y = int(cc["confirm_y"])
                w_cc.custom_confirm = bool(cc.get("custom_confirm", False))
                crel = cc.get("confirm_rel")
                if isinstance(crel, (list, tuple)) and len(crel) == 2:
                    w_cc.confirm_rel = (float(crel[0]), float(crel[1]))
                cvp = cc.get("confirm_vp_rect")
                if isinstance(cvp, (list, tuple)) and len(cvp) == 4:
                    w_cc.confirm_vp_rect = tuple(int(v) for v in cvp)
                self.cc_cx_edit.setText(str(w_cc.confirm_x))
                self.cc_cy_edit.setText(str(w_cc.confirm_y))
            if cc.get("custom_roi") and all(k in cc for k in ("roi_left", "roi_top", "roi_right", "roi_bottom")):
                w_cc.roi_left = int(cc["roi_left"])
                w_cc.roi_top = int(cc["roi_top"])
                w_cc.roi_right = int(cc["roi_right"])
                w_cc.roi_bottom = int(cc["roi_bottom"])
                w_cc.custom_roi = True
                rrel = cc.get("roi_rel")
                if isinstance(rrel, (list, tuple)) and len(rrel) == 4:
                    w_cc.roi_rel = tuple(float(v) for v in rrel)
                rvp = cc.get("roi_vp_rect")
                if isinstance(rvp, (list, tuple)) and len(rvp) == 4:
                    w_cc.roi_vp_rect = tuple(int(v) for v in rvp)
                self.cc_roi_lbl.setText(
                    f"Vùng hồ riêng (tự theo màn): ({w_cc.roi_left}, {w_cc.roi_top}) → ({w_cc.roi_right}, {w_cc.roi_bottom})"
                )
            if "wait_between_cycles" in cc:
                wt = max(0.5, min(10.0, float(cc["wait_between_cycles"])))
                w_cc.wait_between_cycles = wt
                self.cc_wait_slider.blockSignals(True)
                self.cc_wait_slider.setValue(int(round(wt * 10)))
                self.cc_wait_slider.blockSignals(False)
                self.cc_wait_val.setText(f"{wt:.1f}s")

        # Mở Rác
        mr = tp.get("mo_rac", {})
        if isinstance(mr, dict) and "interval_seconds" in mr:
            iv = max(1.0, min(15.0, float(mr["interval_seconds"])))
            self.workers["mo_rac"].interval_seconds = iv
            self.mr_interval_slider.blockSignals(True)
            self.mr_interval_slider.setValue(int(round(iv * 10)))
            self.mr_interval_slider.blockSignals(False)
            self.mr_interval_val.setText(f"{iv:.1f}s")

        # Rã Xe Max
        rx = tp.get("ra_xe", {})
        if isinstance(rx, dict):
            w_rx: RaXeTurnWorker = self.workers["ra_xe"]
            if "notches_per_roll" in rx:
                nt = max(1, min(100, int(rx["notches_per_roll"])))
                w_rx.notches_per_roll = nt
                self.rx_notches_slider.blockSignals(True)
                self.rx_notches_slider.setValue(nt)
                self.rx_notches_slider.blockSignals(False)
                self.rx_notches_val.setText(f"{nt} nấc")
            if "pause_between_rolls" in rx:
                ps = max(0.05, min(5.00, float(rx["pause_between_rolls"])))
                w_rx.pause_between_rolls = ps
                self.rx_pause_slider.blockSignals(True)
                self.rx_pause_slider.setValue(int(round(ps / 0.05)))
                self.rx_pause_slider.blockSignals(False)
                self.rx_pause_val.setText(f"{ps:.2f}s")

    def _save_turn_params(self, immediate: bool = True):
        w_aud: AuditionTurnWorker = self.workers["audition"]
        w_sr: SpeedRhythmTurnWorker = self.workers["speed_rhythm"]
        w_cc: CauCaTurnWorker = self.workers["cau_ca"]
        w_mr: MoRacTurnWorker = self.workers["mo_rac"]
        w_rx: RaXeTurnWorker = self.workers["ra_xe"]
        self.hub_cfg["turn_params"] = {
            "audition": {
                "space_lead_px": w_aud.space_lead_px,
                "limit_12key_50pct": w_aud.limit_12key_50pct,
                "auto_room": w_aud.auto_room,
                "auto_room_mode": w_aud.auto_room_mode,
                "auto_room_players": w_aud.auto_room_players,
                "auto_eat_drink": w_aud.auto_eat_drink,
                "meal_hud_region": w_aud.meal_hud_region,
            },
            "speed_rhythm": {
                "note_latency_ms": round(w_sr.note_latency_ms, 1),
                "space_latency_ms": round(w_sr.space_latency_ms, 1),
                "auto_tune": w_sr.auto_tune,
                "limit_high_50pct": w_sr.limit_high_50pct,
            },
            "cau_ca": {
                "monitor_idx": w_cc.monitor_idx,
                "confirm_x": w_cc.confirm_x,
                "confirm_y": w_cc.confirm_y,
                "custom_confirm": w_cc.custom_confirm,
                "confirm_rel": list(w_cc.confirm_rel) if w_cc.confirm_rel else None,
                "confirm_vp_rect": list(w_cc.confirm_vp_rect) if w_cc.confirm_vp_rect else None,
                "roi_left": w_cc.roi_left,
                "roi_top": w_cc.roi_top,
                "roi_right": w_cc.roi_right,
                "roi_bottom": w_cc.roi_bottom,
                "custom_roi": w_cc.custom_roi,
                "roi_rel": list(w_cc.roi_rel) if w_cc.roi_rel else None,
                "roi_vp_rect": list(w_cc.roi_vp_rect) if w_cc.roi_vp_rect else None,
                "wait_between_cycles": w_cc.wait_between_cycles,
            },
            "mo_rac": {
                "interval_seconds": w_mr.interval_seconds,
            },
            "ra_xe": {
                "notches_per_roll": w_rx.notches_per_roll,
                "pause_between_rolls": w_rx.pause_between_rolls,
            },
        }
        if immediate or not hasattr(self, "_save_debounce_timer"):
            save_hub_settings(self.hub_cfg)
        else:
            self._schedule_cfg_save("hub")

    def _schedule_cfg_save(self, target: str):
        if not hasattr(self, "_save_debounce_timer"):
            if target == "hub":
                save_hub_settings(self.hub_cfg)
            elif target == "vsb":
                save_config(self.vsb_cfg)
            elif target == "ccay":
                save_chat_cay_config(self.ccay_cfg)
            return
        self._dirty_saves.add(target)
        self._save_debounce_timer.start(220)

    def _flush_pending_saves(self):
        if not getattr(self, "_dirty_saves", None):
            return
        pending = set(self._dirty_saves)
        self._dirty_saves.clear()
        if "hub" in pending:
            save_hub_settings(self.hub_cfg)
        if "vsb" in pending:
            save_config(self.vsb_cfg)
        if "ccay" in pending:
            save_chat_cay_config(self.ccay_cfg)

    def _get_meta(self, turn_id: str) -> dict:
        return next(m for m in TURN_META if m["id"] == turn_id)

    def _select_turn(self, turn_id: str, initial: bool = False):
        if not initial and turn_id == self.selected_turn_id:
            return

        self._start_after_stop = False
        if self.active_running_turn_id is not None and self.active_running_turn_id != turn_id:
            old_meta = self._get_meta(self.active_running_turn_id)
            self._stop_active_turn(silent=True)
            self._append_log(f"[HUB] Đang dừng {old_meta['plain_title']} khi chuyển turn.")

        self.selected_turn_id = turn_id
        meta = self._get_meta(turn_id)

        self._update_header_texts()
        self.settings_title_lbl.setText(meta["settings_title"])
        self.settings_stack.setCurrentIndex(self.panel_indices[turn_id])

        self._refresh_run_state_ui()
        if self._live_preview_dlg is not None and self._live_preview_dlg.isVisible():
            self._live_preview_dlg.sync_turn_context()
        if not initial:
            self.hub_cfg["selected_turn_id"] = turn_id
            save_hub_settings(self.hub_cfg)
            self._append_log(f"[HUB] Đã chọn: {meta['plain_title']} -> Nhấn {self._hk_name} để BẬT/TẮT.")

    def toggle_current_turn(self):
        if self.app_closing.is_set() or self.is_snipping or self.is_editing_hotkey:
            return
        self._finish_stopped_turn()
        if self.active_running_turn_id == self.selected_turn_id:
            self._stop_active_turn()
        else:
            self._start_selected_turn()

    def _start_selected_turn(self):
        if self.active_running_turn_id is not None:
            self._start_after_stop = True
            return

        tid = self.selected_turn_id
        self._track_turn_start(tid, self.workers[tid].start())

    def _track_turn_start(self, tid: str, result: tuple[bool, str]):
        ok, err = result
        if not ok:
            self._set_status_if_changed(f"Lỗi: {err}", "#fb7185", "")
            self._append_log(f"[LỖI] {err}")
            return

        self.active_running_turn_id = tid
        self._ui_timer.setInterval(50)
        meta = self._get_meta(tid)
        self._append_log(f"[+] ĐÃ BẬT {meta['plain_title']} ({self._hk_name} để dừng)")
        self._refresh_run_state_ui()

    def _stop_active_turn(self, silent: bool = False):
        self._start_after_stop = False
        tid = self.active_running_turn_id
        if tid is None or self.workers[tid].stop_event.is_set():
            return
        self.workers[tid].stop()
        if not silent:
            meta = self._get_meta(tid)
            self._append_log(f"[-] Đang dừng {meta['plain_title']}…")
        self._refresh_run_state_ui()

    def _finish_stopped_turn(self):
        tid = self.active_running_turn_id
        if tid is None or self.workers[tid].is_running:
            return
        if tid == "speed_rhythm":
            self._save_turn_params()
        self.active_running_turn_id = None
        self._ui_timer.setInterval(100)
        start_next = self._start_after_stop
        self._start_after_stop = False
        self._refresh_run_state_ui()
        if start_next and not (self.app_closing.is_set() or self.is_snipping or self.is_editing_hotkey):
            self._start_selected_turn()

    def _refresh_run_state_ui(self):
        s = self.ui_scale
        tid = self.selected_turn_id
        meta = self._get_meta(tid)
        is_running = self.active_running_turn_id == tid
        ico_sz = _px(19, s, 14)
        hk = self._hk_name

        for nav_id, btn in self.nav_buttons.items():
            btn.set_state(selected=(nav_id == tid), running=(nav_id == self.active_running_turn_id))

        self.hero_btn.set_running(is_running)
        if is_running and self.workers[tid].stop_event.is_set():
            self.hero_btn.setText(f"ĐANG DỪNG {meta['plain_title']}…")
            self._set_status_if_changed("Đang dừng…", "#fbbf24", "Đang giải phóng phím và chuột")
            self._sync_mini_hud("Đang dừng…", "#fbbf24")
        elif is_running:
            self.hero_btn.setText(f"DỪNG {meta['plain_title']}  ({hk})")
            self.status_icon.setPixmap(make_ui_pixmap("target", "#4ade80", ico_sz))
            self._set_status_if_changed(f"Đang chạy {meta['plain_title']}...", "#4ade80", "Đang hoạt động")
            self._sync_mini_hud("Đang chạy...", "#4ade80")
        else:
            self.hero_btn.setText(f"BẬT {meta['plain_title']}  ({hk})")
            self.status_icon.setPixmap(make_ui_pixmap("target", "#38bdf8", ico_sz))
            self._set_status_if_changed(f"Đang dừng (Nhấn {hk} để chạy)", "#eef2ff", "Sẵn sàng")
            self._sync_mini_hud("Sẵn sàng", "#94a3b8")

    # ================= GLOBAL HOTKEY THREAD =================
    def _hotkey_loop(self):
        prev_toggle = prev_f4 = prev_f9 = prev_f10 = prev_l = prev_r = prev_minus = prev_plus = prev_stop = False

        while not self.app_closing.is_set():
            if self.is_editing_hotkey:
                prev_toggle = prev_stop = True
                time.sleep(0.04)
                continue

            d_tog = bool(user32.GetAsyncKeyState(self.toggle_vk) & 0x8000)
            if d_tog and not prev_toggle:
                self.ui_queue.put(("hotkey_f3",))
            prev_toggle = d_tog

            d_stp = bool(user32.GetAsyncKeyState(self.stop_vk) & 0x8000)
            if d_stp and not prev_stop:
                self.ui_queue.put(("hotkey_end",))
            prev_stop = d_stp

            if self.selected_turn_id == "audition":
                prev_f10 = prev_minus = prev_plus = False
                d4 = bool(user32.GetAsyncKeyState(VK_F4) & 0x8000)
                if d4 and not prev_f4:
                    self.ui_queue.put(("aud_f4",))
                prev_f4 = d4

                dl = bool(user32.GetAsyncKeyState(VK_OEM_4) & 0x8000)
                if dl and not prev_l:
                    self.ui_queue.put(("aud_lead_delta", -1.0))
                prev_l = dl

                dr = bool(user32.GetAsyncKeyState(VK_OEM_6) & 0x8000)
                if dr and not prev_r:
                    self.ui_queue.put(("aud_lead_delta", 1.0))
                prev_r = dr

                d9 = bool(user32.GetAsyncKeyState(VK_F9) & 0x8000)
                if d9 and not prev_f9:
                    self.ui_queue.put(("aud_f9",))
                prev_f9 = d9
            elif self.selected_turn_id == "speed_rhythm":
                prev_f10 = prev_minus = prev_plus = False
                d4 = bool(user32.GetAsyncKeyState(VK_F4) & 0x8000)
                if d4 and not prev_f4:
                    self.ui_queue.put(("sr_f4",))
                prev_f4 = d4

                dl = bool(user32.GetAsyncKeyState(VK_OEM_4) & 0x8000)
                if dl and not prev_l and self.toggle_vk != VK_OEM_4:
                    self.ui_queue.put(("sr_lead_delta", -1.0))
                prev_l = dl

                dr = bool(user32.GetAsyncKeyState(VK_OEM_6) & 0x8000)
                if dr and not prev_r and self.toggle_vk != VK_OEM_6:
                    self.ui_queue.put(("sr_lead_delta", 1.0))
                prev_r = dr

                d9 = bool(user32.GetAsyncKeyState(VK_F9) & 0x8000)
                if d9 and not prev_f9:
                    self.ui_queue.put(("sr_f9",))
                prev_f9 = d9
            elif self.selected_turn_id == "dam_boc":
                prev_f4 = prev_f10 = prev_l = prev_r = prev_minus = prev_plus = False
                d9 = bool(user32.GetAsyncKeyState(VK_F9) & 0x8000)
                if d9 and not prev_f9:
                    self.ui_queue.put(("damboc_f9",))
                prev_f9 = d9
            elif self.selected_turn_id == "chat_cay":
                prev_f4 = prev_f9 = prev_l = prev_r = prev_minus = prev_plus = False
                d10 = bool(user32.GetAsyncKeyState(VK_F10) & 0x8000)
                if d10 and not prev_f10:
                    self.ui_queue.put(("ccay_f10",))
                prev_f10 = d10
            elif self.selected_turn_id == "ra_xe":
                prev_f4 = prev_f9 = prev_f10 = False
                dl = bool(user32.GetAsyncKeyState(VK_OEM_4) & 0x8000)
                if dl and not prev_l and self.toggle_vk != VK_OEM_4:
                    self.ui_queue.put(("rx_notches_delta", -3))
                prev_l = dl

                dr = bool(user32.GetAsyncKeyState(VK_OEM_6) & 0x8000)
                if dr and not prev_r and self.toggle_vk != VK_OEM_6:
                    self.ui_queue.put(("rx_notches_delta", +3))
                prev_r = dr

                dm = bool(user32.GetAsyncKeyState(0xBD) & 0x8000)  # VK_OEM_MINUS '-'
                if dm and not prev_minus and self.toggle_vk != 0xBD:
                    self.ui_queue.put(("rx_pause_delta", -1))
                prev_minus = dm

                dp = bool(user32.GetAsyncKeyState(0xBB) & 0x8000)  # VK_OEM_PLUS '='
                if dp and not prev_plus and self.toggle_vk != 0xBB:
                    self.ui_queue.put(("rx_pause_delta", +1))
                prev_plus = dp
            else:
                prev_f4 = prev_f9 = prev_f10 = prev_l = prev_r = prev_minus = prev_plus = False

            time.sleep(0.025)

    # ================= UI QUEUE DRAIN (COALESCED FOR ZERO LAG) =================
    def _post_log(self, msg: str):
        self._worker_logs.append(msg)

    def _post_status(self, turn_id: str, text: str, color: str, detail: str):
        with self._pending_lock:
            self._pending_status = (turn_id, text, color, detail)

    def _post_progress(self, turn_id: str, frac: float, remain: float):
        with self._pending_lock:
            self._pending_progress = (turn_id, frac, remain)

    def _set_status_if_changed(self, text: str, color: str, detail: str):
        full_txt = f"Trạng thái: {text}"
        if full_txt != self._rendered_status_text:
            self._rendered_status_text = full_txt
            self.status_label.setText(full_txt)
        style = f"color: {color}; font-size: {_px(12.8, self.ui_scale, 10)}px; font-weight: 700;"
        if style != self._rendered_status_style:
            self._rendered_status_style = style
            self.status_label.setStyleSheet(style)
        if detail and detail != self._rendered_detail_text:
            self._rendered_detail_text = detail
            self.detail_pill.setText(detail)

    def _drain_ui_queue(self):
        if self.app_closing.is_set():
            return

        for _ in range(30):
            try:
                item = self.ui_queue.get_nowait()
            except queue.Empty:
                break

            kind = item[0]
            if kind == "hotkey_f3":
                self.toggle_current_turn()
            elif kind == "hotkey_end":
                if self.active_running_turn_id is not None:
                    self._append_log("[END] Dừng khẩn cấp turn đang chạy!")
                    self._stop_active_turn(silent=True)
            elif kind == "aud_f4":
                self.aud_limit12_cb.setChecked(not self.aud_limit12_cb.isChecked())
            elif kind == "aud_lead_delta":
                delta = item[1]
                w: AuditionTurnWorker = self.workers["audition"]
                new_lead = max(-6.0, min(20.0, round(w.space_lead_px + delta, 1)))
                self.aud_lead_slider.setValue(int(round(new_lead * 10)))
            elif kind == "aud_f9":
                self._aud_debug_capture()
            elif kind == "aud_meal_values":
                if not self._aud_meal_scan_active:
                    self._aud_show_meal_values(item[1])
            elif kind == "aud_meal_scan":
                self._aud_finish_meal_scan(*item[1:])
            elif kind == "sr_f4":
                self.sr_limit_cb.setChecked(not self.sr_limit_cb.isChecked())
            elif kind == "sr_lead_delta":
                delta_ms = item[1]
                w_sr: SpeedRhythmTurnWorker = self.workers["speed_rhythm"]
                nn = max(-5.0, min(45.0, round(w_sr.note_latency_ms + delta_ms, 1)))
                ns = max(-5.0, min(45.0, round(w_sr.space_latency_ms + delta_ms, 1)))
                self.sr_note_lead_slider.setValue(int(round(nn * 10)))
                self.sr_space_lead_slider.setValue(int(round(ns * 10)))
                self._append_log(f"[Speed Rhythm] Bù trễ Nốt={nn:+.1f}ms | SPACE={ns:+.1f}ms")
            elif kind == "sr_f9":
                self._sr_debug_capture()
            elif kind == "damboc_f9":
                self._damboc_debug_capture()
            elif kind == "ccay_f10":
                self._ccay_test_drop()
            elif kind == "rx_notches_delta":
                delta_n = item[1]
                new_n = max(1, min(100, self.rx_notches_slider.value() + delta_n))
                self.rx_notches_slider.setValue(new_n)
                self._append_log(f"[Rã Xe] Số nấc mỗi lần lăn: {new_n} nấc")
            elif kind == "rx_pause_delta":
                delta_steps = item[1]
                new_step = max(1, min(100, self.rx_pause_slider.value() + delta_steps))
                self.rx_pause_slider.setValue(new_step)
                self._append_log(f"[Rã Xe] Thời gian ngưng giữa 2 lần lăn: {new_step * 0.05:.2f}s")
            elif kind == "vsb_scan_preview":
                _, roi_bgr, info_txt = item
                self._vsb_update_scan_thumb(roi_bgr, info_txt)
            elif kind == "ccay_scan_preview":
                _, roi_bgr, info_txt = item
                self._ccay_update_scan_thumb(roi_bgr, info_txt)
            elif kind == "ui_hide":
                self.hide()
            elif kind == "ui_show":
                self.show()
                self.raise_()
        for _ in range(30):
            try:
                msg = self._worker_logs.popleft()
            except IndexError:
                break
            self._append_log(msg)

        # Apply only the latest coalesced status & progress (zero redundant repaints)
        pending_st = None
        pending_pr = None
        with self._pending_lock:
            pending_st = self._pending_status
            self._pending_status = None
            pending_pr = self._pending_progress
            self._pending_progress = None

        if pending_st is not None:
            tid, text, color, detail = pending_st
            if (
                tid == self.selected_turn_id
                and self.active_running_turn_id == tid
                and not self.workers[tid].stop_event.is_set()
            ):
                self._set_status_if_changed(text, color, detail)
                self._sync_mini_hud(text, color)

        if pending_pr is not None:
            tid, frac, remain = pending_pr
            if tid == "mo_rac":
                val = int(round(frac * 1000))
                if self.mr_progress.value() != val:
                    self.mr_progress.setValue(val)
                txt = (
                    f"Đếm ngược lần bấm tiếp theo: {remain:.1f}s"
                    if self.active_running_turn_id == "mo_rac"
                    else "Đếm ngược lần bấm tiếp theo: --"
                )
                if self.mr_countdown_lbl.text() != txt:
                    self.mr_countdown_lbl.setText(txt)

        if self.active_running_turn_id is not None:
            if self.active_running_turn_id == "speed_rhythm":
                w_sr_live: SpeedRhythmTurnWorker = self.workers["speed_rhythm"]
                n_sl = max(-50, min(450, int(round(w_sr_live.note_latency_ms * 10))))
                s_sl = max(-50, min(450, int(round(w_sr_live.space_latency_ms * 10))))
                if self.sr_note_lead_slider.value() != n_sl:
                    self.sr_note_lead_slider.blockSignals(True)
                    self.sr_note_lead_slider.setValue(n_sl)
                    self.sr_note_lead_slider.blockSignals(False)
                    self.sr_note_lead_val.setText(f"{w_sr_live.note_latency_ms:+.1f} ms")
                if self.sr_space_lead_slider.value() != s_sl:
                    self.sr_space_lead_slider.blockSignals(True)
                    self.sr_space_lead_slider.setValue(s_sl)
                    self.sr_space_lead_slider.blockSignals(False)
                    self.sr_space_lead_val.setText(f"{w_sr_live.space_latency_ms:+.1f} ms")

        self._finish_stopped_turn()

    def _format_log_html(self, msg: str) -> str:
        ts = datetime.now().strftime("%H:%M:%S")
        safe = html.escape(msg)

        replacements = [
            ("[HUB]", '<span style="color:#38bdf8; font-weight:700;">[HUB]</span>'),
            ("[Đa Màn Hình]", '<span style="color:#38bdf8; font-weight:700;">[Đa Màn Hình]</span>'),
            ("[LIVE XEM", '<span style="color:#fb7185; font-weight:700;">[LIVE XEM</span>'),
            ("[+]", '<span style="color:#4ade80; font-weight:700;">[+]</span>'),
            ("[-]", '<span style="color:#fb923c; font-weight:700;">[-]</span>'),
            ("[OK]", '<span style="color:#4ade80; font-weight:700;">[OK]</span>'),
            ("[LỖI]", '<span style="color:#fb7185; font-weight:700;">[LỖI]</span>'),
            ("[END]", '<span style="color:#f43f5e; font-weight:700;">[END]</span>'),
            ("[DEBUG]", '<span style="color:#c084fc; font-weight:700;">[DEBUG]</span>'),
            ("AUTO AUDITION V3", '<span style="color:#a78bfa; font-weight:700;">AUTO AUDITION V3</span>'),
            ("[Auto Phòng]", '<span style="color:#38bdf8; font-weight:700;">[Auto Phòng]</span>'),
            ("[Phòng Nhảy]", '<span style="color:#38bdf8; font-weight:700;">[Phòng Nhảy]</span>'),
            ("AUTO SPEED RHYTHM V2", '<span style="color:#38bdf8; font-weight:700;">AUTO SPEED RHYTHM V2</span>'),
            ("[Speed Rhythm]", '<span style="color:#38bdf8; font-weight:700;">[Speed Rhythm]</span>'),
            ("[Auto-Tune]", '<span style="color:#4ade80; font-weight:700;">[Auto-Tune]</span>'),
            ("AUTO VẮT SỮA BÒ [E]", '<span style="color:#4ade80; font-weight:700;">AUTO VẮT SỮA BÒ [E]</span>'),
            ("AUTO CÂU CÁ V3", '<span style="color:#38bdf8; font-weight:700;">AUTO CÂU CÁ V3</span>'),
            ("AUTO ĐẤM BỐC", '<span style="color:#f472b6; font-weight:700;">AUTO ĐẤM BỐC</span>'),
            ("AUTO MỞ RÁC (AUTO E)", '<span style="color:#fbbf24; font-weight:700;">AUTO MỞ RÁC (AUTO E)</span>'),
            ("AUTO CHẶT CÂY [E]", '<span style="color:#34d399; font-weight:700;">AUTO CHẶT CÂY [E]</span>'),
            ("[Chặt Cây]", '<span style="color:#34d399; font-weight:700;">[Chặt Cây]</span>'),
            ("AUTO RÃ XE MAX", '<span style="color:#38bdf8; font-weight:700;">AUTO RÃ XE MAX</span>'),
            ("[Rã Xe]", '<span style="color:#38bdf8; font-weight:700;">[Rã Xe]</span>'),
        ]
        for old, new in replacements:
            safe = safe.replace(html.escape(old), new)

        return f'<span style="color:#7d89b0;">[{ts}]</span>  {safe}'

    def _append_log(self, msg: str):
        self.log_box.append(self._format_log_html(msg))
        sb = self.log_box.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _clear_log(self):
        self._worker_logs.clear()
        self.log_box.clear()

    # ================= SETTINGS CALLBACKS =================
    def _on_topmost_toggled(self, enabled: bool):
        self.always_on_top = enabled
        self.hub_cfg["always_on_top"] = enabled
        save_hub_settings(self.hub_cfg)
        self._apply_topmost_flag(enabled, reshow=True)

    # --- Audition ---
    def _on_aud_lead_change(self, int_val: int):
        lead = round(int_val / 10.0, 1)
        w: AuditionTurnWorker = self.workers["audition"]
        w.space_lead_px = lead
        self.aud_lead_val.setText(f"{lead:+.1f} px")
        self._save_turn_params(immediate=False)

    def _on_aud_limit12_toggle(self, enabled: bool):
        w: AuditionTurnWorker = self.workers["audition"]
        w.limit_12key_50pct = enabled
        self._save_turn_params()
        mode_txt = "BẬT (50% thắng ở >= 12 phím)" if enabled else "TẮT (Thắng 100% mọi cấp)"
        self._append_log(f"[Audition] Chế độ giới hạn 12 phím: {mode_txt}")

    def _on_aud_autoroom_toggle(self, enabled: bool):
        w: AuditionTurnWorker = self.workers["audition"]
        w.auto_room = enabled
        self.aud_room_mode_combo.setEnabled(enabled)
        self._save_turn_params()
        if not enabled:
            self._append_log("[Auto Phòng] Đã TẮT tự vào phòng (chỉ tự nhảy khi vào bài).")
        elif w.auto_room_mode == "join":
            self._append_log("[Auto Phòng] Đã BẬT: Tìm vào phòng sẵn (Anesthesia) -> tự nhấn SẴN SÀNG!")
        else:
            self._append_log(f"[Phòng Nhảy] Đã BẬT: Tự tạo phòng Anesthesia (đợi {w.auto_room_players} người).")

    def _on_aud_auto_meal_toggle(self, enabled: bool):
        self.workers["audition"].auto_eat_drink = enabled
        self._save_turn_params()

    def _aud_show_meal_values(self, values: MealReading | None):
        if values is None:
            self.aud_meal_values_lbl.setText("Chưa đọc được HUD")
        else:
            food, water = (str(value) if value is not None else "?" for value in values)
            self.aud_meal_values_lbl.setText(f"Đồ ăn {food} · Nước {water}")

    def _aud_select_meal_hud(self):
        def _done(selection, _mon_idx):
            with create_mss() as sct:
                vp = resolve_fivem_viewport(sct)
                if not vp["hwnd"]:
                    raise RuntimeError("Hãy hiện HUD trong FiveM rồi chọn vùng lại.")
                region = meal_hud_region_from_screen(selection, vp)
                if region is None:
                    raise ValueError("Kéo chọn cả hai ô đồ ăn và nước trong cửa sổ FiveM.")
                frame = grab_bgr(sct, vp)
                if frame is None:
                    raise RuntimeError("Chưa chụp được khung hình FiveM.")
            self._aud_start_meal_scan(frame=frame, selected_region=region)

        self._open_snipper_all_monitors("Kéo sát hai ô đồ ăn và nước, gồm biểu tượng và hai số", _done)

    def _aud_start_meal_scan(self, *, frame: np.ndarray | None = None, selected_region: MealHudRegion | None = None):
        if self._aud_meal_scan_active or self.app_closing.is_set():
            return
        worker: AuditionTurnWorker = self.workers["audition"]
        region = selected_region or worker.meal_hud_region or DEFAULT_MEAL_HUD_REGION
        self._aud_meal_scan_active = True
        self.aud_meal_scan_btn.setEnabled(False)
        self.aud_meal_region_btn.setEnabled(False)
        self.aud_meal_values_lbl.setText("Đang quét HUD…" if frame is not None else "Về FiveM trong 3 giây…")

        def _scan():
            values = None
            error = ""
            try:
                if frame is not None:
                    values = read_food_water(frame, self.app_closing, region, allow_default=selected_region is None)
                elif not self.app_closing.wait(3):
                    with create_mss() as sct:
                        for attempt in range(2):
                            if attempt and self.app_closing.wait(0.3):
                                break
                            vp = resolve_fivem_viewport(sct)
                            if not vp["hwnd"] or user32.GetForegroundWindow() != vp["hwnd"]:
                                if values is None:
                                    error = "Đưa FiveM ra trước trong lúc quét HUD."
                                break
                            shot = grab_bgr(sct, vp)
                            if shot is None:
                                error = "Chưa chụp được khung hình FiveM."
                                continue
                            latest = read_food_water(shot, self.app_closing, region)
                            if latest is not None:
                                last_food, last_water = values or (None, None)
                                food, water = latest
                                values = food if food is not None else last_food, water if water is not None else last_water
                                if None not in values:
                                    break
            except Exception as exc:
                error = str(exc)
            self.ui_queue.put(("aud_meal_scan", values, selected_region, error))

        threading.Thread(target=_scan, daemon=True).start()

    def _aud_finish_meal_scan(self, values, selected_region, error):
        self._aud_meal_scan_active = False
        self.aud_meal_scan_btn.setEnabled(True)
        self.aud_meal_region_btn.setEnabled(True)
        self._aud_show_meal_values(values)
        if values is None:
            self._append_log(f"[Audition HUD] {error or 'Chưa đọc được ô nào. Giữ HUD hiện trong FiveM rồi quét lại.'}")
            return
        if selected_region is not None and None not in values:
            self.workers["audition"].meal_hud_region = selected_region
            self.aud_meal_region_btn.setText("Đổi vùng HUD")
            self._save_turn_params()
        result = self.aud_meal_values_lbl.text()
        if selected_region is not None and None in values:
            result += " · Kéo chọn đủ hai ô để lưu vùng HUD."
        self._append_log(f"[Audition HUD] {result}")

    def _on_aud_room_mode_change(self, idx: int):
        w: AuditionTurnWorker = self.workers["audition"]
        if idx <= 0:
            w.auto_room_mode = "join"
            self._save_turn_params()
            self._append_log("[Auto Phòng] Chế độ: Tìm phòng có sẵn bài ♪ Anesthesia -> THAM GIA -> tự bấm SẴN SÀNG!")
        else:
            w.auto_room_mode = "host"
            w.auto_room_players = max(1, min(5, int(idx)))
            self._save_turn_params()
            mode = "Solo - vào bấm Bắt Đầu luôn" if w.auto_room_players == 1 else f"Đợi đủ {w.auto_room_players} người Sẵn Sàng"
            self._append_log(f"[Phòng Nhảy] Chế độ Tạo phòng mới: {w.auto_room_players} người ({mode})")

    def _aud_capture_room_tpl(self):
        def _done(region, mon_idx: int):
            if region["width"] > 650 or region["height"] > 320:
                self._append_log(
                    f"[Auto Phòng] Vùng chụp ({region['width']}x{region['height']}) quá lớn! "
                    f"Chỉ kéo sát dòng tên bài hát (VD: Anesthesia), hoặc mở [🔴 LIVE XEM] để kiểm tra màn hình."
                )
                return
            os.makedirs(TPL_ROOM_INFO.parent, exist_ok=True)
            with create_mss() as sct:
                shot = sct.grab(region)
                img = np.array(shot)[:, :, :3]
                if not cv2.imwrite(str(TPL_ROOM_INFO), img):
                    raise OSError(f"Không ghi được {TPL_ROOM_INFO.name}.")
            if TPL_SONG_INROOM.exists():
                try:
                    TPL_SONG_INROOM.unlink()
                except Exception:
                    pass
            w: AuditionTurnWorker = self.workers["audition"]
            w.reload_room_templates()
            self._append_log(
                f"[Auto Phòng] Đã cập nhật mẫu phòng (tpl_room_info.png: {region['width']}x{region['height']}) từ Màn {mon_idx}!"
            )

        self._open_snipper_all_monitors(
            "Kéo chọn khung thông tin tên bài hát trong thẻ phòng cần vào (VD: ♪ Anesthesia)",
            _done,
        )

    def _aud_debug_capture(self):
        w: AuditionTurnWorker = self.workers["audition"]
        if self.active_running_turn_id == "audition":
            w.request_debug_capture()
        else:
            self._append_log("[Audition] Hãy bật Audition (F3) trước khi chụp ảnh Debug.")

    # --- Speed Rhythm V2 ---
    def _on_sr_note_lead_change(self, int_val: int):
        ms = round(int_val / 10.0, 1)
        w: SpeedRhythmTurnWorker = self.workers["speed_rhythm"]
        w.note_latency_ms = ms
        self.sr_note_lead_val.setText(f"{ms:+.1f} ms")
        self._save_turn_params(immediate=False)

    def _on_sr_space_lead_change(self, int_val: int):
        ms = round(int_val / 10.0, 1)
        w: SpeedRhythmTurnWorker = self.workers["speed_rhythm"]
        w.space_latency_ms = ms
        self.sr_space_lead_val.setText(f"{ms:+.1f} ms")
        self._save_turn_params(immediate=False)

    def _on_sr_autotune_toggle(self, enabled: bool):
        w: SpeedRhythmTurnWorker = self.workers["speed_rhythm"]
        w.auto_tune = enabled
        self._save_turn_params()
        txt = "BẬT (Tự đọc chữ PERFECT / RẤT TỐT để tinh chỉnh)" if enabled else "TẮT (Giữ cố định ms hiện tại)"
        self._append_log(f"[Speed Rhythm] Auto-Tune Perfect: {txt}")

    def _on_sr_limit_toggle(self, enabled: bool):
        w: SpeedRhythmTurnWorker = self.workers["speed_rhythm"]
        w.limit_high_50pct = enabled
        self._save_turn_params()
        txt = "BẬT (50% thắng ở >= 11 nốt)" if enabled else "TẮT (Thắng 100% mọi cấp)"
        self._append_log(f"[Speed Rhythm] Giới hạn 11 nốt: {txt}")

    def _sr_reset_defaults(self):
        self.sr_note_lead_slider.setValue(140)
        self.sr_space_lead_slider.setValue(140)
        self._append_log("[Speed Rhythm] Đã đặt lại bù trễ Nốt & SPACE về mặc định +14.0 ms.")

    def _sr_debug_capture(self):
        w: SpeedRhythmTurnWorker = self.workers["speed_rhythm"]
        if self.active_running_turn_id == "speed_rhythm":
            w.request_debug_capture()
        else:
            self._append_log(f"[Speed Rhythm] Hãy bật Speed Rhythm V2 ({self._hk_name}) trước khi chụp ảnh Debug.")

    # --- Vắt Sữa Bò ---
    def _vsb_current_monitor(self) -> dict:
        with create_mss() as sct:
            return dict(get_game_monitor(sct, self.vsb_cfg))

    def _vsb_region_btn_text(self) -> str:
        r = self.vsb_cfg.get("region")
        if r:
            m_idx = int(self.vsb_cfg.get("monitor_index", 0) or 0)
            m_tag = f" Màn {m_idx}" if m_idx > 0 else ""
            return f"Vùng E: {r['width']}x{r['height']}{m_tag}"
        return "Chọn vùng E (Mặc định phải)"

    def _vsb_mg_btn_text(self) -> str:
        r = self.vsb_cfg.get("minigame_region")
        return f"Vòng MG: {r['width']}x{r['height']}" if r else "Vòng MG: Tự động"

    def _vsb_update_scan_thumb(self, roi_bgr: np.ndarray, info_txt: str = ""):
        if roi_bgr is None or roi_bgr.size == 0:
            return
        self._vsb_last_scan_bgr = roi_bgr
        self._vsb_last_scan_info = info_txt
        rgb = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2RGB)
        h, width, ch = rgb.shape
        qimg = QImage(rgb.data, width, h, ch * width, QImage.Format.Format_RGB888).copy()
        pm = QPixmap.fromImage(qimg).scaled(
            _px(96, self.ui_scale, 58),
            _px(24, self.ui_scale, 16),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.vsb_scan_thumb.setText("")
        self.vsb_scan_thumb.setPixmap(pm)
        if info_txt:
            self.vsb_scan_info.setText(info_txt)
            self.vsb_scan_info.show()
            self.vsb_scan_thumb.setToolTip(f"{info_txt} — Bấm để mở ảnh toàn màn hình!")

    def _vsb_snap_test(self):
        w: VatSuaBoTurnWorker = self.workers["vat_sua_bo"]
        threading.Thread(target=w.capture_scan_preview, daemon=True).start()

    def _vsb_open_scan_check(self):
        if VSB_SCAN_CHECK_PATH.exists():
            try:
                os.startfile(str(VSB_SCAN_CHECK_PATH))
            except Exception as exc:
                self._append_log(f"[!] Không mở được ảnh kiểm tra: {exc}")
        else:
            self._append_log("[Vắt Sữa Bò] Chưa có ảnh kiểm tra -> đang chụp ngay cho bạn...")
            w: VatSuaBoTurnWorker = self.workers["vat_sua_bo"]

            def _snap_and_open():
                if w.capture_scan_preview() is not None and VSB_SCAN_CHECK_PATH.exists():
                    try:
                        os.startfile(str(VSB_SCAN_CHECK_PATH))
                    except Exception:
                        pass

            threading.Thread(target=_snap_and_open, daemon=True).start()

    def _load_vsb_template_preview(self):
        w: VatSuaBoTurnWorker = self.workers["vat_sua_bo"]
        bgr = w.reload_template()
        self.vsb_tpl_status.setText(w.templates_summary())
        if bgr is None:
            self.vsb_tpl_preview.setPixmap(QPixmap())
            self.vsb_tpl_preview.setText("Chưa có template.png")
            return
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        h, width, ch = rgb.shape
        qimg = QImage(rgb.data, width, h, ch * width, QImage.Format.Format_RGB888).copy()
        pm = QPixmap.fromImage(qimg).scaled(
            _px(116, self.ui_scale, 70),
            _px(24, self.ui_scale, 16),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.vsb_tpl_preview.setText("")
        self.vsb_tpl_preview.setPixmap(pm)

    def _vsb_sync_monitor_combo(self, mon_idx: int):
        if 0 <= mon_idx < self.vsb_mon_combo.count():
            self.vsb_mon_combo.blockSignals(True)
            self.vsb_mon_combo.setCurrentIndex(mon_idx)
            self.vsb_mon_combo.blockSignals(False)

    def _open_snipper(self, title: str, on_done):
        """Dùng cho Câu Cá (kéo chọn trên mọi màn hình, trả về region)."""
        self._open_snipper_all_monitors(title, lambda region, _mon_idx: on_done(region))

    def _vsb_capture_template(self):
        def _done(region, mon_idx: int):
            with create_mss() as sct:
                shot = sct.grab(region)
                img = np.array(shot)[:, :, :3]
                if not cv2.imwrite(str(TEMPLATE_PATH), img):
                    raise OSError(f"Không ghi được {TEMPLATE_PATH.name}.")
            self.vsb_cfg["monitor_index"] = mon_idx
            save_config(self.vsb_cfg)
            self._vsb_sync_monitor_combo(mon_idx)
            self._load_vsb_template_preview()
            self._append_log(f"[Vắt Sữa Bò] Đã cập nhật mẫu template.png từ Màn {mon_idx}.")
            self._vsb_snap_test()

        self._open_snipper_all_monitors("Kéo chọn sát chữ [E] VẮT SỮA BÒ", _done)

    def _vsb_select_region(self):
        def _done(region, mon_idx: int):
            self.vsb_cfg["monitor_index"] = mon_idx
            self.vsb_cfg["region"] = region
            save_config(self.vsb_cfg)
            self._vsb_sync_monitor_combo(mon_idx)
            self.vsb_region_btn.setText(self._vsb_region_btn_text())
            self._append_log(
                f"[Vắt Sữa Bò] Đã đặt vùng quét E trên Màn {mon_idx}: "
                f"{region['width']}x{region['height']} tại ({region['left']}, {region['top']})"
            )
            self._vsb_snap_test()

        self._open_snipper_all_monitors("Chọn vùng chứa chữ [E] VẮT SỮA BÒ", _done)

    def _vsb_reset_region(self):
        self.vsb_cfg["region"] = None
        save_config(self.vsb_cfg)
        self.vsb_region_btn.setText(self._vsb_region_btn_text())
        self._append_log("[Vắt Sữa Bò] Đã đặt lại vùng quét E về mặc định bên phải màn hình.")
        self._vsb_snap_test()

    def _vsb_select_mg_region(self):
        def _done(region, mon_idx: int):
            self.vsb_cfg["monitor_index"] = mon_idx
            self.vsb_cfg["minigame_region"] = region
            save_config(self.vsb_cfg)
            self._vsb_sync_monitor_combo(mon_idx)
            self.vsb_mg_btn.setText(self._vsb_mg_btn_text())
            self._append_log(
                f"[Vắt Sữa Bò] Đã đặt vùng Minigame trên Màn {mon_idx}: "
                f"{region['width']}x{region['height']} tại ({region['left']}, {region['top']})"
            )
            self._vsb_snap_test()

        self._open_snipper_all_monitors("Chọn vùng chứa vòng tròn Minigame Vắt Sữa Bò", _done)

    def _vsb_reset_mg_region(self):
        self.vsb_cfg["minigame_region"] = None
        save_config(self.vsb_cfg)
        self.vsb_mg_btn.setText(self._vsb_mg_btn_text())
        self._append_log("[Vắt Sữa Bò] Đã đặt lại vùng Minigame về Tự động.")
        self._vsb_snap_test()

    def _vsb_on_monitor_change(self, pos: int):
        self.vsb_cfg["monitor_index"] = max(0, int(pos))
        self.vsb_cfg["region"] = None
        self.vsb_cfg["minigame_region"] = None
        save_config(self.vsb_cfg)
        self.vsb_region_btn.setText(self._vsb_region_btn_text())
        self.vsb_mg_btn.setText(self._vsb_mg_btn_text())
        mon = self._vsb_current_monitor()
        self._append_log(
            f"[Vắt Sữa Bò] Đổi sang {self.vsb_mon_labels[pos]} ({mon['width']}x{mon['height']} tại x={mon['left']})"
        )
        self._vsb_snap_test()

    def _vsb_on_thresh(self, val: int):
        self.vsb_cfg["threshold"] = round(val / 100.0, 2)
        self.vsb_thresh_lbl.setText(f"{self.vsb_cfg['threshold']:.2f}")
        self._schedule_cfg_save("vsb")

    def _vsb_on_cd(self, val: int):
        self.vsb_cfg["cooldown"] = round(val / 10.0, 1)
        self.vsb_cd_lbl.setText(f"{self.vsb_cfg['cooldown']:.1f}s")
        self._schedule_cfg_save("vsb")

    def _vsb_save_checks(self):
        self.vsb_cfg["auto_minigame"] = self.vsb_auto_mg_cb.isChecked()
        self.vsb_cfg["once_per_appear"] = self.vsb_once_cb.isChecked()
        save_config(self.vsb_cfg)

    # --- Đa màn hình & Cửa sổ 🔴 LIVE XEM ---
    def _refresh_all_monitor_lists(self) -> list[tuple[int, dict, bool]]:
        self.monitors = list_all_monitors(force_refresh=True)
        self.monitor_labels = [
            f"Màn {idx} ({m['width']}x{m['height']}{' - Chính' if pri else ''})"
            for idx, m, pri in self.monitors
        ] or ["Màn 1"]

        full_labels = ["Tự động (bám theo FiveM)"] + self.monitor_labels
        for combo, cur_val in (
            (getattr(self, "cc_mon_combo", None), self.workers["cau_ca"].monitor_idx),
            (getattr(self, "vsb_mon_combo", None), int(self.vsb_cfg.get("monitor_index", 0) or 0)),
            (getattr(self, "ccay_mon_combo", None), int(self.ccay_cfg.get("monitor_idx", 0) or 0)),
        ):
            if combo is not None:
                safe_pos = cur_val if 0 <= cur_val < len(full_labels) else 0
                combo.blockSignals(True)
                combo.clear()
                combo.addItems(full_labels)
                combo.setCurrentIndex(safe_pos)
                combo.blockSignals(False)

        self.vsb_mon_labels = list(full_labels)
        self.ccay_mon_labels = list(full_labels)
        self.cc_mon_labels = list(full_labels)

        if self.global_monitor_idx > len(self.monitors):
            self._set_hub_global_monitor(0, announce=False)

        if self._live_preview_dlg is not None:
            self._live_preview_dlg.reload_monitors_ui(sync_only=True)

        self._sync_mini_hud(force_vp=True)
        self._append_log(
            f"[Đa Màn Hình] Đã nhận diện {len(self.monitors)} màn hình: " + " | ".join(self.monitor_labels)
        )
        return self.monitors

    def _set_hub_global_monitor(self, mon_idx: int, announce: bool = True) -> None:
        idx = max(0, int(mon_idx or 0))
        if idx > len(self.monitors):
            idx = 0
        self.global_monitor_idx = idx
        set_global_monitor_idx(idx)
        self.hub_cfg["global_monitor_idx"] = idx
        save_hub_settings(self.hub_cfg)

        # Đồng bộ luôn cho Câu Cá, Vắt Sữa Bò & Chặt Cây để đổi màn 1 lần là tất cả ăn ngay!
        w_cc: CauCaTurnWorker = self.workers["cau_ca"]
        w_cc.monitor_idx = idx
        if hasattr(self, "cc_mon_combo") and 0 <= idx < self.cc_mon_combo.count():
            self.cc_mon_combo.blockSignals(True)
            self.cc_mon_combo.setCurrentIndex(idx)
            self.cc_mon_combo.blockSignals(False)

        self.vsb_cfg["monitor_index"] = idx
        save_config(self.vsb_cfg)
        self._vsb_sync_monitor_combo(idx)

        self.ccay_cfg["monitor_idx"] = idx
        save_chat_cay_config(self.ccay_cfg)
        self._ccay_sync_monitor_combo(idx)

        if self._live_preview_dlg is not None:
            self._live_preview_dlg.sync_selected_monitor(idx)

        self._save_turn_params()
        self._sync_mini_hud(force_vp=True)
        if announce:
            lbl = self.cc_mon_labels[idx] if idx < len(self.cc_mon_labels) else f"Màn {idx}"
            self._append_log(f"[Đa Màn Hình] Đã chuyển mục tiêu quét sang: {lbl}")

    def _open_live_preview(self):
        self.monitors = list_all_monitors(force_refresh=True)
        if self._live_preview_dlg is None:
            self._live_preview_dlg = LivePreviewDialog(
                parent=self,
                get_selected_turn=lambda: self.selected_turn_id,
                workers=self.workers,
                on_monitor_selected=lambda idx: self._set_hub_global_monitor(idx, announce=True),
                on_refresh_monitors=self._refresh_all_monitor_lists,
                on_apply_point=self._on_live_point_picked,
                on_apply_rect=self._on_live_rect_picked,
                on_reset_auto=self._on_live_reset_auto,
                on_screen_snip=self._on_live_screen_snip,
            )
        self._live_preview_dlg.sync_turn_context()
        self._live_preview_dlg.show()
        self._live_preview_dlg.raise_()
        self._live_preview_dlg.activateWindow()

    def _on_live_point_picked(self, tid: str, px: int, py: int, vp_info: dict):
        if tid == "cau_ca":
            w_cc: CauCaTurnWorker = self.workers["cau_ca"]
            w_cc.set_custom_confirm(px, py, vp=vp_info)
            self.cc_cx_edit.setText(str(px))
            self.cc_cy_edit.setText(str(py))
            self._save_turn_params()
            self._append_log(f"[LIVE XEM • Câu Cá] Đã chấm nút CONFIRM chuẩn tại ({px}, {py}) (tự co giãn khi đổi màn)!")

    def _on_live_rect_picked(self, tid: str, reg: dict, vp_info: dict):
        if tid == "cau_ca":
            w_cc: CauCaTurnWorker = self.workers["cau_ca"]
            w_cc.set_custom_roi(
                reg["left"],
                reg["top"],
                reg["left"] + reg["width"],
                reg["top"] + reg["height"],
                vp=vp_info,
            )
            self.cc_roi_lbl.setText(
                f"Vùng hồ riêng (tự theo màn): ({w_cc.roi_left}, {w_cc.roi_top}) → ({w_cc.roi_right}, {w_cc.roi_bottom})"
            )
            self._save_turn_params()
            self._append_log(
                f"[LIVE XEM • Câu Cá] Đã khóa VÙNG HỒ ({reg['width']}x{reg['height']}) tại ({reg['left']}, {reg['top']})!"
            )
        elif tid == "vat_sua_bo":
            self.vsb_cfg["region"] = reg
            save_config(self.vsb_cfg)
            self.vsb_region_btn.setText(self._vsb_region_btn_text())
            self._append_log(f"[LIVE XEM • Vắt Sữa Bò] Đã chọn vùng [E]: {reg['width']}x{reg['height']}")
            self._vsb_snap_test()
        elif tid == "chat_cay":
            self.ccay_cfg["region"] = reg
            save_chat_cay_config(self.ccay_cfg)
            self.ccay_region_btn.setText(self._ccay_region_btn_text())
            self._append_log(f"[LIVE XEM • Chặt Cây] Đã chọn vùng [E]: {reg['width']}x{reg['height']}")
            self._ccay_snap_test()
        elif tid == "audition":
            region_hud = meal_hud_region_from_screen(reg, vp_info)
            if region_hud is not None:
                self.workers["audition"].meal_hud_region = region_hud
                self.aud_meal_region_btn.setText("Đổi vùng HUD")
                self._save_turn_params()
                self._append_log("[LIVE XEM • Audition] Đã cập nhật vùng HUD Ăn/Uống!")

    def _on_live_reset_auto(self, tid: str):
        if tid == "cau_ca":
            self._cc_reset_defaults()
        elif tid == "vat_sua_bo":
            self._vsb_reset_region()
            self._vsb_reset_mg_region()
        elif tid == "chat_cay":
            self._ccay_reset_region()
        elif tid == "audition":
            self.workers["audition"].meal_hud_region = None
            self.aud_meal_region_btn.setText("Chọn vùng HUD")
            self._save_turn_params()
            self._append_log("[Audition] Đã đặt vùng HUD về tự động theo màn hình.")

    def _on_live_screen_snip(self, tid: str):
        if tid == "cau_ca":
            self._cc_select_roi()
        elif tid == "vat_sua_bo":
            self._vsb_select_region()
        elif tid == "chat_cay":
            self._ccay_select_region()
        elif tid == "audition":
            self._aud_select_meal_hud()

    # --- Câu Cá ---
    def _cc_on_monitor_change(self, pos: int):
        idx = max(0, int(pos))
        self._set_hub_global_monitor(idx, announce=True)

    def _cc_pick_confirm_point(self):
        w: CauCaTurnWorker = self.workers["cau_ca"]

        def _done(region, mon_idx: int):
            px, py = int(region["left"]), int(region["top"])
            with create_mss() as sct:
                vp = resolve_fivem_viewport(sct, monitor_idx=w.monitor_idx or mon_idx)
            w.set_custom_confirm(px, py, vp=vp)
            self.cc_cx_edit.setText(str(px))
            self.cc_cy_edit.setText(str(py))
            self._save_turn_params()
            self._append_log(
                f"[Câu Cá] Đã chấm nút Confirm trên Màn {mon_idx}: ({px}, {py}) (tự co giãn khi đổi màn!)"
            )

        self._open_snipper_all_monitors("Click chuột trái vào đúng nút CONFIRM trong game", _done, point_mode=True)

    def _cc_apply_settings(self):
        w: CauCaTurnWorker = self.workers["cau_ca"]
        try:
            cx_in = int(self.cc_cx_edit.text().strip())
            cy_in = int(self.cc_cy_edit.text().strip())
            if (cx_in, cy_in) == (w.BASE_CONFIRM_X, w.BASE_CONFIRM_Y):
                w.confirm_x, w.confirm_y = cx_in, cy_in
                w.custom_confirm = False
                w.confirm_rel = None
                w.confirm_vp_rect = None
            else:
                with create_mss() as sct:
                    vp = resolve_fivem_viewport(sct, monitor_idx=w.monitor_idx)
                w.set_custom_confirm(cx_in, cy_in, vp=vp)
            self._save_turn_params()
            mode = "tự nhớ tỷ lệ màn hình" if w.custom_confirm else "Auto-Scale theo cửa sổ FiveM"
            self._append_log(f"[Câu Cá] Đã cập nhật nút Confirm: ({w.confirm_x}, {w.confirm_y}) [{mode}]")
        except ValueError:
            self._append_log("[LỖI] Tọa độ X/Y không hợp lệ, vui lòng nhập số nguyên!")

    def _cc_reset_defaults(self):
        w: CauCaTurnWorker = self.workers["cau_ca"]
        w.reset_to_auto()
        w.wait_between_cycles = 3.0
        self.cc_cx_edit.setText(str(w.BASE_CONFIRM_X))
        self.cc_cy_edit.setText(str(w.BASE_CONFIRM_Y))
        self.cc_wait_slider.setValue(30)
        self.cc_roi_lbl.setText("Vùng hồ: Tự động co giãn đa màn hình & độ phân giải")
        self._save_turn_params()
        self._append_log("[Câu Cá] Đã đặt lại chế độ Auto-Scale tự động theo mọi màn hình FiveM.")

    def _cc_select_roi(self):
        w: CauCaTurnWorker = self.workers["cau_ca"]

        def _done(region, mon_idx: int):
            with create_mss() as sct:
                vp = resolve_fivem_viewport(sct, monitor_idx=w.monitor_idx or mon_idx)
            w.set_custom_roi(
                region["left"],
                region["top"],
                region["left"] + region["width"],
                region["top"] + region["height"],
                vp=vp,
            )
            self.cc_roi_lbl.setText(
                f"Vùng hồ riêng (tự theo màn): ({w.roi_left}, {w.roi_top}) → ({w.roi_right}, {w.roi_bottom})"
            )
            self._save_turn_params()
            self._append_log(
                f"[Câu Cá] Đã đặt vùng hồ trên Màn {mon_idx}: ({w.roi_left}, {w.roi_top}) -> ({w.roi_right}, {w.roi_bottom})"
            )

        self._open_snipper_all_monitors("Kéo chọn vùng hồ nước minigame Câu Cá", _done)

    def _cc_on_wait_change(self, val: int):
        w: CauCaTurnWorker = self.workers["cau_ca"]
        w.wait_between_cycles = round(val / 10.0, 1)
        self.cc_wait_val.setText(f"{w.wait_between_cycles:.1f}s")
        self._save_turn_params(immediate=False)

    # --- Đấm Bốc ---
    def _damboc_debug_capture(self):
        w: DamBocTurnWorker = self.workers["dam_boc"]
        if self.active_running_turn_id == "dam_boc":
            w.request_debug_capture()
        else:
            self._append_log(f"[Đấm Bốc] Hãy bật Đấm Bốc ({self._hk_name}) trước khi chụp ảnh Debug.")

    # --- Mở Rác ---
    def _mr_on_interval_change(self, val: int):
        w: MoRacTurnWorker = self.workers["mo_rac"]
        w.interval_seconds = round(val / 10.0, 1)
        self.mr_interval_val.setText(f"{w.interval_seconds:.1f}s")
        self._save_turn_params(immediate=False)

    # --- Chặt Cây ---
    def _ccay_current_monitor(self) -> dict:
        with create_mss() as sct:
            return dict(get_chat_cay_monitor(sct, self.ccay_cfg))

    def _ccay_region_btn_text(self) -> str:
        r = self.ccay_cfg.get("region")
        if r:
            m_idx = int(self.ccay_cfg.get("monitor_idx", 0) or 0)
            m_tag = f" Màn {m_idx}" if m_idx > 0 else ""
            return f"Vùng E: {r['width']}x{r['height']}{m_tag}"
        return "Chọn vùng E (Mặc định phải)"

    def _ccay_update_scan_thumb(self, roi_bgr: np.ndarray, info_txt: str = ""):
        if roi_bgr is None or roi_bgr.size == 0:
            return
        self._ccay_last_scan_bgr = roi_bgr
        self._ccay_last_scan_info = info_txt
        rgb = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2RGB)
        h, width, ch = rgb.shape
        qimg = QImage(rgb.data, width, h, ch * width, QImage.Format.Format_RGB888).copy()
        pm = QPixmap.fromImage(qimg).scaled(
            _px(96, self.ui_scale, 58),
            _px(24, self.ui_scale, 16),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.ccay_scan_thumb.setText("")
        self.ccay_scan_thumb.setPixmap(pm)
        if info_txt:
            self.ccay_scan_info.setText(info_txt)
            self.ccay_scan_info.show()
            self.ccay_scan_thumb.setToolTip(f"{info_txt} — Bấm để mở ảnh toàn màn hình!")

    def _ccay_snap_test(self):
        w: ChatCayTurnWorker = self.workers["chat_cay"]
        threading.Thread(target=w.capture_scan_preview, daemon=True).start()

    def _ccay_open_scan_check(self):
        if CCAY_SCAN_CHECK_PATH.exists():
            try:
                os.startfile(str(CCAY_SCAN_CHECK_PATH))
            except Exception as exc:
                self._append_log(f"[!] Không mở được ảnh kiểm tra: {exc}")
        else:
            self._append_log("[Chặt Cây] Chưa có ảnh kiểm tra -> đang chụp ngay cho bạn...")
            w: ChatCayTurnWorker = self.workers["chat_cay"]

            def _snap_and_open():
                if w.capture_scan_preview() is not None and CCAY_SCAN_CHECK_PATH.exists():
                    try:
                        os.startfile(str(CCAY_SCAN_CHECK_PATH))
                    except Exception:
                        pass

            threading.Thread(target=_snap_and_open, daemon=True).start()

    def _load_ccay_template_preview(self):
        w: ChatCayTurnWorker = self.workers["chat_cay"]
        bgr = w.reload_templates()
        self.ccay_tpl_status.setText(w.templates_summary())
        if bgr is None:
            self.ccay_tpl_preview.setPixmap(QPixmap())
            self.ccay_tpl_preview.setText("Chưa có template.png")
            return
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        h, width, ch = rgb.shape
        qimg = QImage(rgb.data, width, h, ch * width, QImage.Format.Format_RGB888).copy()
        pm = QPixmap.fromImage(qimg).scaled(
            _px(124, self.ui_scale, 76),
            _px(24, self.ui_scale, 16),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.ccay_tpl_preview.setText("")
        self.ccay_tpl_preview.setPixmap(pm)

    def _open_snipper_all_monitors(self, title: str, on_done, point_mode: bool = False):
        """Mở khung kéo chọn / chấm điểm đồng thời trên TẤT CẢ các màn hình hiện tại (tự quét màn mới nhất)."""
        if self.is_snipping or self.app_closing.is_set():
            return
        self.is_snipping = True
        live_was_open = bool(self._live_preview_dlg is not None and self._live_preview_dlg.isVisible())
        if live_was_open and self._live_preview_dlg is not None:
            self._live_preview_dlg.hide()
        self.hide()
        self._sync_mini_hud()
        finished = False

        def _finish(region=None, mon_idx=0):
            nonlocal finished
            if finished:
                return
            finished = True

            try:
                for sn in self._active_snippers:
                    sn.close()
                if region is not None and not self.app_closing.is_set():
                    on_done(region, mon_idx)
            except Exception as exc:
                self._append_log(f"[LỖI] Không chụp được vùng đã chọn: {exc}")
            finally:
                self._active_snippers.clear()
                self.is_snipping = False
                if not self.app_closing.is_set():
                    self.show()
                    self.raise_()
                    self.activateWindow()
                    if live_was_open and self._live_preview_dlg is not None:
                        self._live_preview_dlg.show()
                        self._live_preview_dlg.raise_()
                    self._sync_mini_hud(force_vp=True)

        def _spawn():
            if self.app_closing.is_set():
                _finish()
                return
            try:
                self.monitors = list_all_monitors(force_refresh=True)
                monitors = self.monitors or [(1, self._ccay_current_monitor(), True)]
                sorted_monitors = sorted(monitors, key=lambda item: (item[1]["left"], item[1]["top"]))
                rank_by_idx = {idx: rank for rank, (idx, _mon, _primary) in enumerate(sorted_monitors)}
                for idx, mon, _primary in monitors:
                    region = {**mon, "_spatial_rank": rank_by_idx[idx]}
                    sn = ScreenSnipper(
                        f"[Màn {idx}] {title}",
                        region,
                        lambda rect, idx=idx: _finish(rect, idx),
                        _finish,
                        point_mode=point_mode,
                    )
                    self._active_snippers.append(sn)
            except Exception as exc:
                self._append_log(f"[LỖI] Không mở được khung chọn vùng chụp: {exc}")
                _finish()

        QTimer.singleShot(140, _spawn)

    def _ccay_sync_monitor_combo(self, mon_idx: int):
        if 0 <= mon_idx < self.ccay_mon_combo.count():
            self.ccay_mon_combo.blockSignals(True)
            self.ccay_mon_combo.setCurrentIndex(mon_idx)
            self.ccay_mon_combo.blockSignals(False)

    def _ccay_capture_template(self):
        def _done(region, mon_idx: int):
            with create_mss() as sct:
                shot = sct.grab(region)
                img = np.array(shot)[:, :, :3]
                if not cv2.imwrite(str(CCAY_TEMPLATE_PATH), img):
                    raise OSError(f"Không ghi được {CCAY_TEMPLATE_PATH.name}.")
            self.ccay_cfg["monitor_idx"] = mon_idx
            save_chat_cay_config(self.ccay_cfg)
            self._ccay_sync_monitor_combo(mon_idx)
            self._load_ccay_template_preview()
            self._append_log(f"[Chặt Cây] Đã cập nhật mẫu template.png từ Màn {mon_idx}.")
            self._ccay_snap_test()

        self._open_snipper_all_monitors("Kéo chọn sát chữ [E] CHẶT CÂY", _done)

    def _ccay_select_region(self):
        def _done(region, mon_idx: int):
            self.ccay_cfg["monitor_idx"] = mon_idx
            self.ccay_cfg["region"] = region
            save_chat_cay_config(self.ccay_cfg)
            self._ccay_sync_monitor_combo(mon_idx)
            self.ccay_region_btn.setText(self._ccay_region_btn_text())
            self._append_log(
                f"[Chặt Cây] Đã chọn vùng quét E trên Màn {mon_idx}: "
                f"{region['width']}x{region['height']} tại ({region['left']}, {region['top']})"
            )
            self._ccay_snap_test()

        self._open_snipper_all_monitors("Chọn vùng chứa chữ [E] CHẶT CÂY", _done)

    def _ccay_reset_region(self):
        self.ccay_cfg["region"] = None
        save_chat_cay_config(self.ccay_cfg)
        self.ccay_region_btn.setText(self._ccay_region_btn_text())
        self._append_log("[Chặt Cây] Đã đặt lại vùng quét E về mặc định bên phải màn hình.")
        self._ccay_snap_test()

    def _ccay_on_monitor_change(self, pos: int):
        self.ccay_cfg["monitor_idx"] = max(0, int(pos))
        self.ccay_cfg["region"] = None
        save_chat_cay_config(self.ccay_cfg)
        self.ccay_region_btn.setText(self._ccay_region_btn_text())
        mon = self._ccay_current_monitor()
        self._append_log(
            f"[Chặt Cây] Đổi sang {self.ccay_mon_labels[pos]} ({mon['width']}x{mon['height']} tại x={mon['left']})"
        )
        self._ccay_snap_test()

    def _ccay_on_thresh(self, val: int):
        self.ccay_cfg["threshold"] = round(val / 100.0, 2)
        self.ccay_thresh_lbl.setText(f"{self.ccay_cfg['threshold']:.2f}")
        self._schedule_cfg_save("ccay")

    def _ccay_on_cd(self, val: int):
        self.ccay_cfg["cooldown"] = round(val / 10.0, 1)
        self.ccay_cd_lbl.setText(f"{self.ccay_cfg['cooldown']:.1f}s")
        self._schedule_cfg_save("ccay")

    def _ccay_save_checks(self):
        self.ccay_cfg["once_per_appear"] = self.ccay_once_cb.isChecked()
        self.ccay_cfg["auto_drop_full"] = self.ccay_autodrop_cb.isChecked()
        save_chat_cay_config(self.ccay_cfg)

    def _ccay_test_drop(self):
        self._finish_stopped_turn()
        if self.active_running_turn_id not in (None, "chat_cay"):
            return
        w: ChatCayTurnWorker = self.workers["chat_cay"]
        result = w.test_drop_async()
        if self.active_running_turn_id is None:
            self._track_turn_start("chat_cay", result)
        elif not result[0]:
            self._append_log(f"[LỖI] {result[1]}")

    # --- Rã Xe Max ---
    def _rx_on_notches_change(self, val: int):
        w: RaXeTurnWorker = self.workers["ra_xe"]
        w.notches_per_roll = max(1, int(val))
        self.rx_notches_val.setText(f"{w.notches_per_roll} nấc")
        self._save_turn_params(immediate=False)

    def _rx_on_pause_change(self, val: int):
        w: RaXeTurnWorker = self.workers["ra_xe"]
        w.pause_between_rolls = round(max(1, int(val)) * 0.05, 2)
        self.rx_pause_val.setText(f"{w.pause_between_rolls:.2f}s")
        self._save_turn_params(immediate=False)

    def _rx_reset_defaults(self):
        self.rx_notches_slider.setValue(15)
        self.rx_pause_slider.setValue(10)  # 0.50s
        self._append_log("[Rã Xe] Đã khôi phục mặc định: 15 nấc / nghỉ 0.50s.")

    # ================= CLEAN SHUTDOWN =================
    def closeEvent(self, event):
        if not self.app_closing.is_set():
            self.app_closing.set()
            self._save_debounce_timer.stop()
            self._ui_timer.stop()
            self._stop_active_turn(silent=True)
        self._finish_stopped_turn()
        if self.active_running_turn_id is not None:
            event.ignore()
            QTimer.singleShot(50, self.close)
            return
        self._flush_pending_saves()
        try:
            if self._live_preview_dlg is not None:
                self._live_preview_dlg.close()
        except Exception:
            pass
        try:
            self.mini_hud.close()
        except Exception:
            pass
        event.accept()


def main():
    if not is_admin() and "--no-admin" not in sys.argv:
        # Dùng pythonw.exe khi xin quyền Admin để KHÔNG mở cửa sổ đen cmd/python
        py_dir = os.path.dirname(sys.executable)
        pyw = os.path.join(py_dir, "pythonw.exe")
        exe = pyw if os.path.exists(pyw) else sys.executable
        params = " ".join(f'"{a}"' for a in [os.path.abspath(__file__)] + sys.argv[1:])
        r = ctypes.windll.shell32.ShellExecuteW(
            None,
            "runas",
            exe,
            params,
            os.path.dirname(os.path.abspath(__file__)),
            0,  # SW_HIDE console if any
        )
        if r > 32:
            sys.exit(0)

    try:
        # Dùng PassThrough để màn phụ 125% không bị Qt làm tròn/phóng to sai tỉ lệ
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
        app = QApplication(sys.argv)
        app.setFont(QFont("Segoe UI", 10))
        win = MapTurnHubWindow()
        win.show()
        sys.exit(app.exec())
    except Exception:
        import traceback
        crash_file = Path(__file__).resolve().parent / "hub_crash.log"
        crash_file.write_text(traceback.format_exc(), encoding="utf-8")
        raise


if __name__ == "__main__":
    main()
