"""Auto Chặt Cây PRO [E] turn worker (ported 1:1 from latest auto_chat_cay/app.py)."""
from __future__ import annotations

import ctypes
import json
import threading
import time
from pathlib import Path
from typing import Callable, Optional

import cv2
import numpy as np
import pydirectinput

from .win32_utils import (
    BaseTurnWorker,
    create_mss,
    find_fivem_window,
    force_activate_window,
    resolve_fivem_viewport,
    user32,
    validate_custom_region,
)

pydirectinput.PAUSE = 0
pydirectinput.FAILSAFE = False

ASSET_DIR = Path(__file__).resolve().parent.parent / "auto_chat_cay"
TEMPLATE_PATH = ASSET_DIR / "template.png"
FULL_TEMPLATE_PATH = ASSET_DIR / "template_full.png"
BAG_OPEN_TEMPLATE_PATH = ASSET_DIR / "template_bag_open.png"
CHOPPING_TEMPLATE_PATH = ASSET_DIR / "template_chopping.png"
WOOD1_TEMPLATE_PATH = ASSET_DIR / "template_wood1.png"
WOOD2_TEMPLATE_PATH = ASSET_DIR / "template_wood2.png"
CONFIG_PATH = ASSET_DIR / "config.json"
SCAN_CHECK_PATH = ASSET_DIR / "last_scan_check.png"

DEFAULT_CONFIG = {
    "threshold": 0.68,
    "cooldown": 0.35,
    "scan_interval": 0.025,
    "once_per_appear": True,
    "auto_drop_full": True,
    "multi_scale": False,
    "always_on_top": False,
    "monitor_idx": 0,  # 0 = Tự động (theo FiveM / Màn chính), 1..N = Màn cụ thể
    "region": None,    # Optional custom ROI for [E] CHẶT CÂY
}

# Exact 10x2 slot grid centers for ĐỒ DƯỚI ĐẤT (measured from native 1920x1080)
GROUND_SLOTS_X_PCT = (
    0.4620, 0.5135, 0.5651, 0.6172, 0.6687,
    0.7203, 0.7724, 0.8240, 0.8760, 0.9275,
)
GROUND_SLOTS_Y_PCT = (0.1920, 0.2850)

# ── Low-level Win32 SendInput (hardware-level mouse, dual VK+ScanCode key & focus) ──
ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.c_ulong),
        ("wParamL", ctypes.c_ushort),
        ("wParamH", ctypes.c_ushort),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("union", _INPUT_UNION)]


INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000


class WinInput:
    @staticmethod
    def _send_mouse(dx: int, dy: int, flags: int):
        inp = INPUT(type=INPUT_MOUSE)
        inp.union.mi = MOUSEINPUT(dx=dx, dy=dy, mouseData=0, dwFlags=flags, time=0, dwExtraInfo=0)
        ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    @classmethod
    def move_abs(cls, x: int, y: int):
        vx = user32.GetSystemMetrics(76)
        vy = user32.GetSystemMetrics(77)
        vw = max(1, user32.GetSystemMetrics(78))
        vh = max(1, user32.GetSystemMetrics(79))
        nx = int((x - vx) * 65535 / max(1, vw - 1))
        ny = int((y - vy) * 65535 / max(1, vh - 1))
        cls._send_mouse(nx, ny, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK)

    @classmethod
    def drag_smooth(cls, x1: int, y1: int, x2: int, y2: int, hwnd: int, stop_event: threading.Event) -> bool:
        """Hardware SendInput drag: move -> LEFTDOWN -> 6px dragstart nudge -> smooth ease -> LEFTUP."""
        def interrupted(delay: float) -> bool:
            return stop_event.wait(delay) or user32.GetForegroundWindow() != hwnd

        if interrupted(0):
            return False
        cls.move_abs(x1, y1)
        if interrupted(0.09):
            return False
        cls._send_mouse(0, 0, MOUSEEVENTF_LEFTDOWN)
        completed = False
        try:
            if interrupted(0.09):
                return False

            # Nudge 6px to trigger the game UI's drag threshold.
            cls.move_abs(x1 + 6, y1)
            if interrupted(0.05):
                return False

            steps = 20
            for i in range(1, steps + 1):
                t = i / steps
                ease = 3 * t * t - 2 * t * t * t
                cls.move_abs(int(x1 + (x2 - x1) * ease), int(y1 + (y2 - y1) * ease))
                if interrupted(0.014):
                    return False

            cls.move_abs(x2, y2)
            completed = not interrupted(0.12)
        finally:
            try:
                if not completed and user32.GetForegroundWindow() == hwnd:
                    cls.move_abs(x1, y1)
            finally:
                cls._send_mouse(0, 0, MOUSEEVENTF_LEFTUP)
        stop_event.wait(0.10)
        return completed

    @staticmethod
    def find_game_hwnd() -> int:
        # Chỉ tìm đúng class cửa sổ engine GTA V / FiveM (grcWindow), không bắt nhầm Chrome/Discord
        hwnd = ctypes.windll.user32.FindWindowW("grcWindow", None)
        return int(hwnd) if hwnd else 0

    @staticmethod
    def hwnd_info(hwnd: int) -> str:
        if not hwnd:
            return "0"
        cls = ctypes.create_unicode_buffer(128)
        tit = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(hwnd, cls, 128)
        user32.GetWindowTextW(hwnd, tit, 128)
        return f"{hwnd}({cls.value}:{tit.value[:28]})"

    @staticmethod
    def hwnd_pid(hwnd: int) -> int:
        if not hwnd:
            return 0
        pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value)

    @classmethod
    def is_safe_to_press_e(cls, hub_hwnd: int = 0) -> tuple[bool, bool]:
        """
        Kiểm tra có an toàn để bấm phím E hay không (tránh gõ chữ 'e' vào Discord/Chrome khi Alt+Tab).
        Trả về (can_press, paused_outside_game).
        """
        fg = int(user32.GetForegroundWindow() or 0)
        if not fg or (hub_hwnd and fg == hub_hwnd):
            return False, True

        game_hwnd = cls.find_game_hwnd()
        if not game_hwnd:
            found_hwnd, _ = find_fivem_window()
            game_hwnd = int(found_hwnd or 0)

        if game_hwnd:
            if fg == game_hwnd:
                return True, False
            g_pid = cls.hwnd_pid(game_hwnd)
            if g_pid and cls.hwnd_pid(fg) == g_pid:
                return True, False
            return False, True

        # Nếu chưa mở FiveM: vẫn chặn các cửa sổ chat / trình duyệt / terminal để không bao giờ gõ nhầm 'e'
        cls_buf = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(fg, cls_buf, 128)
        if cls_buf.value in {
            "Chrome_WidgetWin_1",
            "Chrome_WidgetWin_0",
            "MozillaWindowClass",
            "CASCADIA_HOSTING_WINDOW_CLASS",
            "ConsoleWindowClass",
        }:
            return False, True
        return True, False

    @staticmethod
    def window_overlaps_monitor(hwnd: int, mon: dict) -> bool:
        """Kiểm tra cửa sổ Hub có nằm đè lên màn hình đang chạy FiveM hay không."""
        if not hwnd or not user32.IsWindowVisible(hwnd):
            return False
        rect = (ctypes.c_long * 4)()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return False
        mx1, my1 = mon["left"], mon["top"]
        mx2, my2 = mx1 + mon["width"], my1 + mon["height"]
        return rect[0] < mx2 and rect[2] > mx1 and rect[1] < my2 and rect[3] > my1

    @staticmethod
    def press_key(key: str):
        """Gửi đồng thời cả Virtual-Key (wVk) + Hardware ScanCode (wScan) qua SendInput."""
        key_map = {
            "tab": (0x09, 0x0F, 0.14),
            "esc": (0x1B, 0x01, 0.12),
            "e": (0x45, 0x12, 0.05),
        }
        if key not in key_map:
            pydirectinput.keyDown(key, _pause=False)
            time.sleep(0.08)
            pydirectinput.keyUp(key, _pause=False)
            return

        vk, scan, hold = key_map[key]
        KEYEVENTF_KEYUP = 0x0002
        inp_down = INPUT(type=1)
        inp_down.union.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=0, time=0, dwExtraInfo=0)
        inp_up = INPUT(type=1)
        inp_up.union.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)

        ctypes.windll.user32.SendInput(1, ctypes.byref(inp_down), ctypes.sizeof(INPUT))
        time.sleep(hold)
        ctypes.windll.user32.SendInput(1, ctypes.byref(inp_up), ctypes.sizeof(INPUT))


def load_chat_cay_config() -> dict:
    if CONFIG_PATH.exists():
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            return {**DEFAULT_CONFIG, **data}
        except Exception:
            pass
    return DEFAULT_CONFIG.copy()


def save_chat_cay_config(cfg: dict) -> None:
    try:
        ASSET_DIR.mkdir(parents=True, exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


def get_chat_cay_monitor_and_index(sct, cfg: dict) -> tuple[int, dict]:
    """Dùng chung bộ bắt cửa sổ FiveM Auto-Scale: tự lấy đúng khung vẽ FiveM trên mọi màn hình & độ phân giải."""
    vp = resolve_fivem_viewport(
        sct,
        monitor_idx=int(cfg.get("monitor_idx", 0) or 0),
        custom_region=cfg.get("region"),
    )
    return vp["mon_idx"], vp


def get_chat_cay_monitor(sct, cfg: dict) -> dict:
    """0 = Tự động (ưu tiên màn chứa vùng chọn / FiveM / màn chính), 1..N = màn cụ thể."""
    _, mon = get_chat_cay_monitor_and_index(sct, cfg)
    return mon


class ChatCayTurnWorker(BaseTurnWorker):
    def __init__(
        self,
        on_log: Callable[[str], None],
        on_status: Callable[[str, str, str], None],
        cfg: dict,
        on_hide_ui: Optional[Callable[[], None]] = None,
        on_show_ui: Optional[Callable[[], None]] = None,
        get_hub_hwnd: Optional[Callable[[], int]] = None,
        on_scan_preview: Optional[Callable[[np.ndarray, str], None]] = None,
    ):
        super().__init__(on_log, on_status)
        self.cfg = cfg
        self.on_hide_ui = on_hide_ui
        self.on_show_ui = on_show_ui
        self.get_hub_hwnd = get_hub_hwnd
        self.on_scan_preview = on_scan_preview

        self.dropping = False
        self._drop_test_requested = threading.Event()
        self.press_count = 0
        self.tree_count = 0
        self.drop_count = 0

        self.template_gray: Optional[np.ndarray] = None
        self.template_core_gray: Optional[np.ndarray] = None
        self.full_template_gray: Optional[np.ndarray] = None
        self.bag_open_template_gray: Optional[np.ndarray] = None
        self.chopping_template_gray: Optional[np.ndarray] = None
        self.wood_templates: list[tuple[str, np.ndarray]] = []
        self.template_size = (0, 0)
        self._scale_cache: dict[tuple[int, float], np.ndarray] = {}
        self.reload_templates()

    @staticmethod
    def _extract_e_core(gray: np.ndarray) -> np.ndarray:
        """
        Tự động cắt sát phần chữ & icon sáng bên trong hộp [E] CHẶT CÂY,
        loại bỏ hoàn toàn viền nền đất/cỏ/tuyết và vạch hồng đếm giờ để điểm khớp luôn đạt 0.90+ mọi thời tiết.
        """
        h, w = gray.shape[:2]
        if h < 34 or w < 85:
            return gray
        y_top = max(2, int(round(h * 0.18)))
        y_bot = min(h - 2, int(round(h * 0.88)))
        x_pad = 4
        mid = gray[y_top:y_bot, x_pad : max(x_pad + 1, w - 6)]
        if mid.size == 0:
            return gray
        bright_thr = max(95.0, float(np.percentile(mid, 88)))
        ys, xs = np.where(mid >= bright_thr)
        if len(ys) < 25:
            return gray
        cy1 = max(0, y_top + int(ys.min()) - 4)
        cy2 = min(h, y_top + int(ys.max()) + 5)
        cx1 = max(0, x_pad + int(xs.min()) - 4)
        cx2 = min(w, x_pad + int(xs.max()) + 5)
        if (cy2 - cy1) >= 16 and (cx2 - cx1) >= 50:
            return gray[cy1:cy2, cx1:cx2].copy()
        return gray

    def _get_scaled_tpl(self, tpl: np.ndarray, screen_h: int) -> np.ndarray:
        """Tự động co giãn mẫu theo chiều cao màn hình game (1080p gốc) có cache 0ms."""
        ratio = round(max(0.5, min(2.2, screen_h / 1080.0)), 3)
        if abs(ratio - 1.0) <= 0.03:
            return tpl
        key = (id(tpl), ratio)
        cached = self._scale_cache.get(key)
        if cached is not None:
            return cached
        th, tw = tpl.shape[:2]
        nw, nh = max(10, int(round(tw * ratio))), max(10, int(round(th * ratio)))
        interp = cv2.INTER_AREA if ratio < 1.0 else cv2.INTER_LINEAR
        resized = cv2.resize(tpl, (nw, nh), interpolation=interp)
        self._scale_cache[key] = resized
        return resized

    def reload_templates(self) -> Optional[np.ndarray]:
        """Reload all templates from auto_chat_cay/ and return BGR of template.png for UI preview."""
        self._scale_cache.clear()
        bgr_preview = None
        if TEMPLATE_PATH.exists():
            bgr = cv2.imread(str(TEMPLATE_PATH))
            if bgr is not None:
                self.template_gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
                self.template_core_gray = self._extract_e_core(self.template_gray)
                ch, cw = self.template_core_gray.shape
                self.template_size = (cw, ch)
                bgr_preview = bgr
            else:
                self.template_gray = None
                self.template_core_gray = None
                self.template_size = (0, 0)
        else:
            self.template_gray = None
            self.template_core_gray = None
            self.template_size = (0, 0)

        def _load_gray(path: Path) -> Optional[np.ndarray]:
            return cv2.imread(str(path), cv2.IMREAD_GRAYSCALE) if path.exists() else None

        self.full_template_gray = _load_gray(FULL_TEMPLATE_PATH)
        self.bag_open_template_gray = _load_gray(BAG_OPEN_TEMPLATE_PATH)
        self.chopping_template_gray = _load_gray(CHOPPING_TEMPLATE_PATH)

        self.wood_templates = []
        for label, path in (("Gỗ cứng", WOOD1_TEMPLATE_PATH), ("Gỗ quý", WOOD2_TEMPLATE_PATH)):
            im = _load_gray(path)
            if im is not None:
                self.wood_templates.append((label, im))

        return bgr_preview

    def templates_summary(self) -> str:
        ok_full = "✓" if self.full_template_gray is not None else "✗"
        ok_chop = "✓" if self.chopping_template_gray is not None else "✗"
        return f"Túi:{ok_full} Chặt:{ok_chop} Gỗ:{len(self.wood_templates)}/2"

    def validate_before_start(self) -> Optional[str]:
        if self.template_gray is None:
            return "Chưa có mẫu template.png! Hãy bấm 'Chụp mẫu E'."
        r = self.cfg.get("region")
        if r and (r["width"] < self.template_size[0] or r["height"] < self.template_size[1]):
            return "Vùng quét nhỏ hơn mẫu! Hãy bấm ↺ để đặt lại."
        return None

    @staticmethod
    def _match_pos(
        screen_gray: np.ndarray,
        tpl: np.ndarray,
        multi_scale: bool,
        max_bg_mean: Optional[float] = None,
        fast_accept: float = 0.78,
    ) -> tuple[float, int, int]:
        sh, sw = screen_gray.shape
        th, tw = tpl.shape
        if sh >= th and sw >= tw:
            res = cv2.matchTemplate(screen_gray, tpl, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            x0, y0 = max_loc
            bg_ok = max_bg_mean is None or float(screen_gray[y0 : y0 + th, x0 : x0 + tw].mean()) <= max_bg_mean
            base_score = float(max_val) if bg_ok else 0.0
            # Fast-path: đã khớp cao ở tỉ lệ 1.0x -> trả kết quả ngay (~2ms); nếu chưa đạt ngưỡng -> tự dò cả tỉ lệ DPI 125%/150%/80%
            if base_score >= fast_accept or (not multi_scale and base_score >= 0.68):
                return base_score, x0 + tw // 2, y0 + th // 2
        elif not multi_scale:
            return 0.0, 0, 0
        else:
            base_score, x0, y0 = 0.0, 0, 0

        best = base_score
        best_cx = x0 + tw // 2 if base_score > 0 else 0
        best_cy = y0 + th // 2 if base_score > 0 else 0
        probe_scales = (
            (0.75, 0.80, 0.85, 0.93, 1.07, 1.15, 1.25, 1.35, 1.50)
            if multi_scale
            else (0.80, 0.93, 1.07, 1.25, 1.50)
        )
        for scale in probe_scales:
            nw, nh = int(round(tw * scale)), int(round(th * scale))
            if nw < 10 or nh < 10 or nh > sh or nw > sw:
                continue
            resized = cv2.resize(tpl, (nw, nh), interpolation=cv2.INTER_AREA)
            res = cv2.matchTemplate(screen_gray, resized, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            sx0, sy0 = max_loc
            if max_bg_mean is not None and float(screen_gray[sy0 : sy0 + nh, sx0 : sx0 + nw].mean()) > max_bg_mean:
                continue
            if max_val > best:
                best = float(max_val)
                best_cx = sx0 + nw // 2
                best_cy = sy0 + nh // 2
        return best, best_cx, best_cy

    def _match_e_prompt(
        self, gray_e: np.ndarray, screen_h: int, fast_accept: float = 0.78
    ) -> tuple[float, int, int, tuple[int, int]]:
        """
        So khớp chữ [E] CHẶT CÂY siêu tốc (~1.5ms) bằng lõi chữ đã tách viền + tự co giãn theo độ phân giải.
        Trả về (score, cx, cy, (tw, th)).
        """
        tpl_base = self.template_core_gray if self.template_core_gray is not None else self.template_gray
        if tpl_base is None:
            return 0.0, 0, 0, (0, 0)
        tpl = self._get_scaled_tpl(tpl_base, screen_h)
        th, tw = tpl.shape[:2]
        use_ms = bool(self.cfg.get("multi_scale", False))
        score, cx, cy = self._match_pos(
            gray_e, tpl, multi_scale=use_ms, max_bg_mean=185.0, fast_accept=fast_accept
        )
        return score, cx, cy, (tw, th)

    def _bag_open_score(self, sct, bag_region: dict, screen_h: int, use_ms: bool) -> float:
        if self.bag_open_template_gray is None:
            return 0.0
        raw = np.asarray(sct.grab(bag_region))
        gray = cv2.cvtColor(raw, cv2.COLOR_BGRA2GRAY)
        tpl = self._get_scaled_tpl(self.bag_open_template_gray, screen_h)
        score, _, _ = self._match_pos(gray, tpl, use_ms)
        return score

    def _is_bag_open(self, sct, bag_region: dict, screen_h: int, use_ms: bool) -> bool:
        return self._bag_open_score(sct, bag_region, screen_h, use_ms) >= 0.58

    @staticmethod
    def _find_empty_ground_slot(
        sct, full_screen: dict, skip_indices: set[int]
    ) -> tuple[int, int, int]:
        """Quét 2x10 ô ĐỒ DƯỚI ĐẤT kết hợp độ lệch chuẩn sáng + biên độ tương phản (p95-p5) + độ bão hòa màu."""
        w, h = full_screen["width"], full_screen["height"]
        pad = max(14, int(w * 0.013))
        centers_x = [int(w * pct) for pct in GROUND_SLOTS_X_PCT]
        centers_y = [int(h * pct) for pct in GROUND_SLOTS_Y_PCT]
        left, right = max(0, min(centers_x) - pad), min(w, max(centers_x) + pad)
        top, bottom = max(0, min(centers_y) - pad), min(h, max(centers_y) + pad)
        region = {
            "left": full_screen["left"] + left,
            "top": full_screen["top"] + top,
            "width": right - left,
            "height": bottom - top,
        }
        bgra = np.asarray(sct.grab(region))
        gray = cv2.cvtColor(bgra, cv2.COLOR_BGRA2GRAY)
        hsv_s = cv2.cvtColor(bgra, cv2.COLOR_BGR2HSV)[:, :, 1]

        slots = []
        idx = 0
        for cy in centers_y:
            for cx in centers_x:
                y1, y2 = max(0, cy - pad) - top, min(h, cy + pad) - top
                x1, x2 = max(0, cx - pad) - left, min(w, cx + pad) - left
                patch_g = gray[y1:y2, x1:x2]
                patch_s = hsv_s[y1:y2, x1:x2]
                if patch_g.size > 0:
                    span_g = float(np.percentile(patch_g, 94) - np.percentile(patch_g, 6))
                    s_val = float(patch_g.std()) + 0.25 * span_g + 0.35 * float(patch_s.std())
                else:
                    s_val = 999.0
                slots.append((idx, cx, cy, s_val))
                idx += 1

        min_std = min((s[3] for s in slots), default=0.0)
        empty_limit = max(13.0, min_std + 8.5)
        for s_idx, cx, cy, s_val in slots:
            if s_idx not in skip_indices and s_val <= empty_limit:
                return s_idx, full_screen["left"] + cx, full_screen["top"] + cy

        fallback_idx = next((i for i in range(20) if i not in skip_indices), 0)
        r, c = divmod(fallback_idx, 10)
        return (
            fallback_idx,
            full_screen["left"] + int(w * GROUND_SLOTS_X_PCT[c]),
            full_screen["top"] + int(h * GROUND_SLOTS_Y_PCT[r]),
        )

    def _emit_status(self, text: str, color: str, score_e: float = 0.0, score_full: float = 0.0) -> None:
        self.on_status(
            text,
            color,
            f"E: {score_e:.2f}  |  Túi đầy: {score_full:.2f}  |  Cây: {self.tree_count}  |  Vứt: {self.drop_count}",
        )

    def _handle_full_bag(
        self,
        sct,
        full_screen: dict,
        multi_scale: bool,
    ) -> bool:
        cancel_ev = self.stop_event
        if cancel_ev.is_set():
            return False
        self.dropping = True
        did_hide_hub = False
        try:
            my_hwnd = self.get_hub_hwnd() if self.get_hub_hwnd else 0
            game_hwnd, _ = find_fivem_window()
            if not game_hwnd:
                self.on_log("[Chặt Cây] Đang chờ cửa sổ FiveM để vứt gỗ.")
                return False
            force_activate_window(game_hwnd)
            self._emit_status("Chuyển vào game & kéo gỗ...", "#e67e22")
            if self.on_hide_ui and WinInput.window_overlaps_monitor(my_hwnd, full_screen):
                self.on_hide_ui()
                did_hide_hub = True
            if cancel_ev.wait(0.22) or user32.GetForegroundWindow() != game_hwnd:
                return False

            w, h = full_screen["width"], full_screen["height"]
            bag_region = {
                "left": full_screen["left"] + int(w * 0.12),
                "top": full_screen["top"] + int(h * 0.12),
                "width": int(w * 0.32),
                "height": int(h * 0.72),
            }
            use_ms = bool(multi_scale)
            wood_thresh = 0.62

            # 1) Kiểm tra TÚI QUẦN đã mở chưa; nếu chưa thì bấm Tab (tối đa 2 lần)
            last_bscore = self._bag_open_score(sct, bag_region, h, use_ms)
            bag_is_open = last_bscore >= 0.58
            for tab_try in range(2):
                if bag_is_open:
                    break
                if cancel_ev.is_set() or user32.GetForegroundWindow() != game_hwnd:
                    return False
                self.on_log(f"[Chặt Cây] Bấm Tab mở túi (lần {tab_try + 1})...")
                WinInput.press_key("tab")
                deadline = time.perf_counter() + 1.5
                while time.perf_counter() < deadline and not cancel_ev.is_set():
                    last_bscore = self._bag_open_score(sct, bag_region, h, use_ms)
                    if last_bscore >= 0.58:
                        bag_is_open = True
                        break
                    cancel_ev.wait(0.12)

            if not bag_is_open:
                fg_now = user32.GetForegroundWindow()
                self.on_log(f"[LỖI] Túi chưa mở (khớp={last_bscore:.2f}, fg={WinInput.hwnd_info(fg_now)})")
                self._emit_status("Lỗi: Túi chưa mở! Xem nhật ký bên dưới.", "#ff5555")
                return False

            if cancel_ev.wait(0.20):
                return False

            # 2) Quét & kéo từng loại gỗ sang ô TRỐNG ở ĐỒ DƯỚI ĐẤT, có xác minh sau khi kéo
            used_slots: set[int] = set()
            dropped_stacks = 0

            for _ in range(10):
                if cancel_ev.is_set() or user32.GetForegroundWindow() != game_hwnd:
                    return False
                raw = np.asarray(sct.grab(bag_region))
                gray = cv2.cvtColor(raw, cv2.COLOR_BGRA2GRAY)

                best_match = None
                for w_name, w_tpl_raw in self.wood_templates:
                    w_tpl = self._get_scaled_tpl(w_tpl_raw, h)
                    score, cx, cy = self._match_pos(gray, w_tpl, use_ms)
                    if score >= wood_thresh:
                        best_match = (w_name, score, bag_region["left"] + cx, bag_region["top"] + cy, w_tpl)
                        break

                if best_match is None:
                    break

                w_name, w_score, wx, wy, w_tpl = best_match
                moved = False
                for retry in range(2):
                    slot_idx, dx, dy = self._find_empty_ground_slot(sct, full_screen, used_slots)
                    if cancel_ev.is_set() or user32.GetForegroundWindow() != game_hwnd:
                        return False
                    self.on_log(f"[Chặt Cây] Kéo {w_name} ({w_score:.2f}) → ô #{slot_idx + 1} ĐỒ DƯỚI ĐẤT")
                    if not WinInput.drag_smooth(wx, wy, dx, dy, game_hwnd, cancel_ev):
                        return False
                    used_slots.add(slot_idx)
                    if cancel_ev.wait(0.35):
                        return False

                    verify_raw = np.asarray(sct.grab(bag_region))
                    verify_gray = cv2.cvtColor(verify_raw, cv2.COLOR_BGRA2GRAY)
                    v_score, v_cx, v_cy = self._match_pos(verify_gray, w_tpl, use_ms)
                    same_spot = (
                        v_score >= wood_thresh
                        and abs((bag_region["left"] + v_cx) - wx) < 35
                        and abs((bag_region["top"] + v_cy) - wy) < 35
                    )
                    if not same_spot:
                        moved = True
                        dropped_stacks += 1
                        break
                    self.on_log(f"[Chặt Cây] Thử kéo lại {w_name} sang ô khác (lần {retry + 2})...")

                if not moved:
                    self.on_log(f"[!] Không kéo được {w_name} (kiểm tra quyền Admin!).")
                    break

            # 3) Đóng túi đồ bằng ESC (chỉ khi túi chắc chắn đang mở)
            if cancel_ev.is_set() or user32.GetForegroundWindow() != game_hwnd:
                return False
            if self._is_bag_open(sct, bag_region, h, use_ms):
                WinInput.press_key("esc")
                cancel_ev.wait(0.35)
            self.on_log(f"[OK] Đã vứt {dropped_stacks} ô gỗ và đóng túi.")
            return dropped_stacks > 0
        finally:
            self.dropping = False
            if did_hide_hub and self.on_show_ui:
                self.on_show_ui()

    def test_drop_async(self) -> tuple[bool, str]:
        if not self.wood_templates:
            return False, "Chưa có mẫu gỗ (template_wood1.png / template_wood2.png)!"
        if self.is_running:
            if self.stop_event.is_set():
                return False, "Chặt Cây đang dừng."
            if not self.dropping:
                self._drop_test_requested.set()
            return True, ""
        return self._start_task(self._run_drop_test)

    def _run_drop_test(self) -> None:
        self.on_log("[Chặt Cây] Bắt đầu Test Vứt Gỗ (F10)...")
        if not self.stop_event.wait(0.35):
            with create_mss() as sct:
                mon = get_chat_cay_monitor(sct, self.cfg)
                self._handle_full_bag(sct, mon, self.cfg.get("multi_scale", False))

    def _cleanup(self) -> None:
        self._drop_test_requested.clear()

    def get_roi_e(self, full_screen: dict, sct=None) -> dict:
        """Lấy đúng vùng quét [E] người dùng đã chọn trên màn hiện tại, hoặc tự động co giãn bên phải cửa sổ FiveM."""
        valid_custom = validate_custom_region(self.cfg.get("region"), sct, active_vp=full_screen)
        if valid_custom is not None:
            return valid_custom
        w, h = full_screen["width"], full_screen["height"]
        return {
            "left": full_screen["left"] + int(w * 0.76),
            "top": full_screen["top"] + int(h * 0.36),
            "width": max(40, int(w * 0.24)),
            "height": max(40, int(h * 0.30)),
        }

    def capture_scan_preview(self, sct=None) -> Optional[np.ndarray]:
        """Chụp 1 tấm ảnh màn hình đang quét (vẽ khung xanh lá quanh vùng [E]) + trả về ảnh cắt vùng [E]."""
        own_sct = sct is None
        if own_sct:
            sct = create_mss()
        try:
            mon_idx, full_screen = get_chat_cay_monitor_and_index(sct, self.cfg)
            roi_e = self.get_roi_e(full_screen, sct)

            full_bgr = cv2.cvtColor(np.asarray(sct.grab(full_screen)), cv2.COLOR_BGRA2BGR)
            roi_bgr = cv2.cvtColor(np.asarray(sct.grab(roi_e)), cv2.COLOR_BGRA2BGR)

            # Tính thử điểm khớp E ngay trên tấm ảnh vừa chụp (bằng bộ lọc lõi chữ E chống chói)
            score_e = 0.0
            cx = cy = 0
            tw = th = 0
            if self.template_gray is not None:
                gray_e = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2GRAY)
                score_e, cx, cy, (tw, th) = self._match_e_prompt(gray_e, full_screen["height"], fast_accept=0.95)
                if score_e >= 0.45 and tw > 0 and th > 0:
                    tx1, ty1 = max(0, cx - tw // 2), max(0, cy - th // 2)
                    tx2, ty2 = min(roi_bgr.shape[1] - 1, tx1 + tw), min(roi_bgr.shape[0] - 1, ty1 + th)
                    cv2.rectangle(roi_bgr, (tx1, ty1), (tx2, ty2), (0, 230, 255), 2)

            # Vẽ khung xanh lá đậm quanh vùng quét [E] lên ảnh toàn màn hình để người dùng mở xem trực quan
            fh, fw = full_bgr.shape[:2]
            rx1 = max(2, min(fw - 3, roi_e["left"] - full_screen["left"]))
            ry1 = max(2, min(fh - 3, roi_e["top"] - full_screen["top"]))
            rx2 = max(rx1 + 4, min(fw - 2, rx1 + roi_e["width"]))
            ry2 = max(ry1 + 4, min(fh - 2, ry1 + roi_e["height"]))
            cv2.rectangle(full_bgr, (rx1, ry1), (rx2, ry2), (0, 255, 110), 4)
            if score_e >= 0.45 and tw > 0 and th > 0:
                fx1 = max(0, rx1 + cx - tw // 2)
                fy1 = max(0, ry1 + cy - th // 2)
                cv2.rectangle(full_bgr, (fx1, fy1), (fx1 + tw, fy1 + th), (0, 230, 255), 3)

            banner = (
                f"MAN {mon_idx} | VUNG QUET [E]: {roi_e['width']}x{roi_e['height']} "
                f"@ ({roi_e['left']},{roi_e['top']}) | KHOP E: {score_e:.2f}"
            )
            bx = max(12, min(rx1, fw - 680))
            by = ry1 - 12 if ry1 > 44 else min(fh - 16, ry2 + 28)
            cv2.putText(full_bgr, banner, (bx, by), cv2.FONT_HERSHEY_SIMPLEX, 0.68, (0, 0, 0), 4)
            cv2.putText(full_bgr, banner, (bx, by), cv2.FONT_HERSHEY_SIMPLEX, 0.68, (0, 255, 110), 2)

            ASSET_DIR.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(SCAN_CHECK_PATH), full_bgr)

            pill_info = f"Màn {mon_idx} • Khớp:{score_e:.2f}"
            self.on_log(
                f"[Chặt Cây] Ảnh kiểm tra: Màn {mon_idx} ({full_screen['width']}x{full_screen['height']}) | "
                f"Vùng E=({roi_e['width']}x{roi_e['height']} tại {roi_e['left']},{roi_e['top']}) | Khớp={score_e:.2f}"
            )
            if self.on_scan_preview:
                self.on_scan_preview(roi_bgr, pill_info)
            return roi_bgr
        except Exception as exc:
            self.on_log(f"[!] Không chụp được ảnh kiểm tra: {exc}")
            return None
        finally:
            if own_sct:
                try:
                    sct.close()
                except Exception:
                    pass

    def _run(self) -> None:
        self.on_log("[Chặt Cây] Bắt đầu quét siêu tốc (<25ms) - thấy [E] là chặt ngay!")
        self._emit_status("Đang quét siêu tốc [E] CHẶT CÂY...", "#2ecc71", 0.0, 0.0)

        last_e_time = 0.0
        was_e_visible = False

        was_chopping = False
        chop_miss_count = 0

        last_bot_scan = 0.0
        score_chop = 0.0
        score_full = 0.0

        last_full_time = 0.0
        was_full_visible = False
        full_miss_count = 0

        with create_mss() as sct:
            # Chụp ngay 1 tấm ảnh kiểm tra khi vừa BẬT turn (F3) để biết chắc đã quét đúng màn & đúng chỗ chưa!
            self.capture_scan_preview(sct)

            while not self.stop_event.is_set():
                if self._drop_test_requested.is_set():
                    self._drop_test_requested.clear()
                    self._run_drop_test()
                    was_e_visible = False
                    continue
                t0 = time.perf_counter()
                full_screen = get_chat_cay_monitor(sct, self.cfg)
                w, h = full_screen["width"], full_screen["height"]
                threshold = self.cfg["threshold"]
                cooldown = max(0.18, float(self.cfg["cooldown"]))
                once_mode = self.cfg["once_per_appear"]
                multi_scale = self.cfg["multi_scale"]
                auto_drop = self.cfg.get("auto_drop_full", True)

                roi_e = self.get_roi_e(full_screen, sct)

                # BƯỚC 1 (ƯU TIÊN SỐ 1 - ~1.5ms): Quét lõi chữ [E] CHẶT CÂY & BẤM NGAY LẬP TỨC!
                score_e = 0.0
                try:
                    gray_e = cv2.cvtColor(np.asarray(sct.grab(roi_e)), cv2.COLOR_BGRA2GRAY)
                    score_e, _, _, _ = self._match_e_prompt(gray_e, h, fast_accept=max(0.76, threshold))
                except Exception:
                    pass

                now = time.perf_counter()
                pressed_now = False
                paused_outside = False
                my_hwnd = self.get_hub_hwnd() if self.get_hub_hwnd else 0

                # Nếu vừa chặt xong cây cũ (>= 0.8s sau lần bấm E trước) mà chữ [E] CHẶT CÂY đã hiện lại -> mở khóa bấm luôn!
                if was_chopping and score_e >= threshold and (now - last_e_time >= 0.85):
                    try:
                        roi_chop_quick = {
                            "left": full_screen["left"] + int(w * 0.32),
                            "top": full_screen["top"] + int(h * 0.82),
                            "width": int(w * 0.36),
                            "height": int(h * 0.16),
                        }
                        if self.chopping_template_gray is not None:
                            g_cq = cv2.cvtColor(np.asarray(sct.grab(roi_chop_quick)), cv2.COLOR_BGRA2GRAY)
                            chop_tpl_q = self._get_scaled_tpl(self.chopping_template_gray, h)
                            sc_q, _, _ = self._match_pos(
                                g_cq, chop_tpl_q, multi_scale, max_bg_mean=195.0
                            )
                            if sc_q < 0.65:
                                was_chopping = False
                                chop_miss_count = 0
                                self.tree_count += 1
                                self.on_log(f"[Chặt Cây] Chặt xong cây #{self.tree_count}!")
                    except Exception:
                        pass

                if not was_chopping and score_e >= threshold:
                    can_press, paused_outside = WinInput.is_safe_to_press_e(my_hwnd)
                    if not can_press:
                        # Đang Alt+Tab gõ phím ở ngoài FiveM -> không bấm 'e' nhầm vào khung chat, giữ mở khóa chờ quay lại!
                        was_e_visible = False
                    else:
                        should_e = (
                            (not was_e_visible and (now - last_e_time >= cooldown))
                            if once_mode
                            else (now - last_e_time >= cooldown)
                        )
                        was_e_visible = True
                        if should_e:
                            # BẤM E TỨC THÌ NGAY FRAME ĐẦU TIÊN THẤY CHỮ E!
                            WinInput.press_key("e")
                            last_e_time = time.perf_counter()
                            self.press_count += 1
                            pressed_now = True
                elif score_e < (threshold - 0.06):
                    # Vừa mất chữ E là mở khóa ngay ở frame kế tiếp
                    was_e_visible = False

                # BƯỚC 2 (CHẠY THƯA ~6 FPS ĐỂ KHÔNG BAO GIỜ LÀM CHẬM VÒNG QUÉT E): Quét ĐANG CHẶT & TÚI ĐỒ ĐÃ ĐẦY
                now2 = time.perf_counter()
                if now2 - last_bot_scan >= 0.16:
                    last_bot_scan = now2
                    roi_bottom = {
                        "left": full_screen["left"] + int(w * 0.25),
                        "top": full_screen["top"] + int(h * 0.50),
                        "width": int(w * 0.50),
                        "height": int(h * 0.50),
                    }
                    try:
                        gray_bot = cv2.cvtColor(np.asarray(sct.grab(roi_bottom)), cv2.COLOR_BGRA2GRAY)
                        if self.chopping_template_gray is not None:
                            chop_tpl = self._get_scaled_tpl(self.chopping_template_gray, h)
                            score_chop, _, _ = self._match_pos(
                                gray_bot, chop_tpl, multi_scale, max_bg_mean=195.0
                            )
                        if auto_drop and self.full_template_gray is not None and self.wood_templates:
                            full_tpl = self._get_scaled_tpl(self.full_template_gray, h)
                            score_full, _, _ = self._match_pos(
                                gray_bot, full_tpl, multi_scale, max_bg_mean=135.0
                            )
                    except Exception:
                        pass

                    is_chopping = score_chop >= 0.65
                    if is_chopping:
                        chop_miss_count = 0
                        was_chopping = True
                    elif was_chopping:
                        chop_miss_count += 1
                        if chop_miss_count >= 2:
                            was_chopping = False
                            self.tree_count += 1
                            self.on_log(f"[Chặt Cây] Chặt xong cây #{self.tree_count}!")

                    if auto_drop and self.full_template_gray is not None and self.wood_templates:
                        if score_full >= 0.68:
                            full_miss_count = 0
                            should_drop = (not was_full_visible) and (now2 - last_full_time >= 3.5)
                            was_full_visible = True
                            if should_drop:
                                self.on_log(f"[Chặt Cây] Phát hiện TÚI ĐỒ ĐÃ ĐẦY ({score_full:.2f})!")
                                if self._handle_full_bag(sct, full_screen, multi_scale):
                                    self.drop_count += 1
                                    self._emit_status("Đã vứt gỗ xong!", "#e67e22", score_e, score_full)
                                last_full_time = time.perf_counter()
                                was_e_visible = False
                        else:
                            full_miss_count += 1
                            if full_miss_count >= 2:
                                was_full_visible = False

                if not self.dropping:
                    if pressed_now:
                        self._emit_status(f"Đã ấn E chặt cây ngay (#{self.press_count})!", "#f1c40f", score_e, score_full)
                    elif paused_outside:
                        self._emit_status("Tạm nhường phím (Đang ở ngoài FiveM)...", "#fbbf24", score_e, score_full)
                    else:
                        status_text = "Đang chặt cây..." if was_chopping else "Đang quét siêu tốc [E]..."
                        status_color = "#3498db" if was_chopping else "#2ecc71"
                        self._emit_status(status_text, status_color, score_e, score_full)

                elapsed = time.perf_counter() - t0
                fast_interval = min(0.03, float(self.cfg.get("scan_interval", 0.025)))
                sleep_time = max(0.008, fast_interval - elapsed)
                self.stop_event.wait(sleep_time)
