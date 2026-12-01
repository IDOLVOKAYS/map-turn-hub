"""Auto Chặt Cây PRO [E] turn worker (ported 1:1 from auto_chat_cay/app.py)."""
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
    user32,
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

DEFAULT_CONFIG = {
    "threshold": 0.72,
    "cooldown": 1.2,
    "scan_interval": 0.10,
    "once_per_appear": True,
    "auto_drop_full": True,
    "multi_scale": False,
    "always_on_top": False,
    "monitor_index": None,  # None -> auto-pick primary monitor (left=0, top=0)
    "region": None,         # Optional custom ROI for [E] CHẶT CÂY
}

# Exact 10x2 slot grid centers for ĐỒ DƯỚI ĐẤT (measured from native 1920x1080)
GROUND_SLOTS_X_PCT = (
    0.4620, 0.5135, 0.5651, 0.6172, 0.6687,
    0.7203, 0.7724, 0.8240, 0.8760, 0.9275,
)
GROUND_SLOTS_Y_PCT = (0.1920, 0.2850)

# ── Low-level Win32 SendInput (hardware-level mouse drag) ───────────────────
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
    def drag_smooth(cls, x1: int, y1: int, x2: int, y2: int):
        """Hardware SendInput drag: move -> LEFTDOWN -> 6px dragstart nudge -> smooth ease -> LEFTUP."""
        cls.move_abs(x1, y1)
        time.sleep(0.09)
        cls._send_mouse(0, 0, MOUSEEVENTF_LEFTDOWN)
        time.sleep(0.09)

        # Nudge 6px to reliably trigger HTML5/React dragstart threshold
        cls.move_abs(x1 + 6, y1)
        time.sleep(0.05)

        steps = 20
        for i in range(1, steps + 1):
            t = i / steps
            ease = 3 * t * t - 2 * t * t * t
            nx = int(x1 + (x2 - x1) * ease)
            ny = int(y1 + (y2 - y1) * ease)
            cls.move_abs(nx, ny)
            time.sleep(0.014)

        cls.move_abs(x2, y2)
        time.sleep(0.12)
        cls._send_mouse(0, 0, MOUSEEVENTF_LEFTUP)
        time.sleep(0.10)

    @staticmethod
    def press_key(key: str):
        pydirectinput.keyDown(key, _pause=False)
        time.sleep(0.12 if key in ("tab", "esc") else 0.08)
        pydirectinput.keyUp(key, _pause=False)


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


def get_chat_cay_monitor(sct, cfg: dict) -> dict:
    idx = cfg.get("monitor_index")
    if isinstance(idx, int) and 1 <= idx < len(sct.monitors):
        return sct.monitors[idx]
    for i in range(1, len(sct.monitors)):
        m = sct.monitors[i]
        if m.get("is_primary") or (m["left"] == 0 and m["top"] == 0):
            return m
    return sct.monitors[1]


class ChatCayTurnWorker(BaseTurnWorker):
    def __init__(
        self,
        on_log: Callable[[str], None],
        on_status: Callable[[str, str, str], None],
        cfg: dict,
        on_hide_ui: Optional[Callable[[], None]] = None,
        on_show_ui: Optional[Callable[[], None]] = None,
    ):
        super().__init__(on_log, on_status)
        self.cfg = cfg
        self.on_hide_ui = on_hide_ui
        self.on_show_ui = on_show_ui

        self.dropping = False
        self.drop_lock = threading.Lock()
        self.press_count = 0
        self.tree_count = 0
        self.drop_count = 0

        self.template_gray: Optional[np.ndarray] = None
        self.full_template_gray: Optional[np.ndarray] = None
        self.bag_open_template_gray: Optional[np.ndarray] = None
        self.chopping_template_gray: Optional[np.ndarray] = None
        self.wood_templates: list[tuple[str, np.ndarray]] = []
        self.template_size = (0, 0)
        self.reload_templates()

    def reload_templates(self) -> Optional[np.ndarray]:
        """Reload all templates from auto_chat_cay/ and return BGR of template.png for UI preview."""
        bgr_preview = None
        if TEMPLATE_PATH.exists():
            bgr = cv2.imread(str(TEMPLATE_PATH))
            if bgr is not None:
                self.template_gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
                h, w = self.template_gray.shape
                self.template_size = (w, h)
                bgr_preview = bgr
            else:
                self.template_gray = None
                self.template_size = (0, 0)
        else:
            self.template_gray = None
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
        return f"Túi:{ok_full}  Chặt:{ok_chop}  Gỗ:{len(self.wood_templates)}/2"

    def validate_before_start(self) -> Optional[str]:
        if self.template_gray is None:
            return "Chưa có mẫu template.png! Hãy bấm 'Chụp mẫu E'."
        r = self.cfg.get("region")
        if r and (r["width"] < self.template_size[0] or r["height"] < self.template_size[1]):
            return "Vùng quét nhỏ hơn mẫu! Hãy bấm ↺ để đặt lại."
        return None

    @staticmethod
    def _match_pos(
        screen_gray: np.ndarray, tpl: np.ndarray, multi_scale: bool
    ) -> tuple[float, int, int]:
        sh, sw = screen_gray.shape
        th, tw = tpl.shape
        if not multi_scale:
            if sh < th or sw < tw:
                return 0.0, 0, 0
            res = cv2.matchTemplate(screen_gray, tpl, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            return float(max_val), max_loc[0] + tw // 2, max_loc[1] + th // 2

        best = 0.0
        best_cx, best_cy = 0, 0
        for scale in (0.75, 0.85, 1.0, 1.15, 1.3):
            nw, nh = int(tw * scale), int(th * scale)
            if nw < 10 or nh < 10 or nh > sh or nw > sw:
                continue
            resized = tpl if scale == 1.0 else cv2.resize(tpl, (nw, nh), interpolation=cv2.INTER_AREA)
            res = cv2.matchTemplate(screen_gray, resized, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            if max_val > best:
                best = float(max_val)
                best_cx = max_loc[0] + nw // 2
                best_cy = max_loc[1] + nh // 2
        return best, best_cx, best_cy

    def _is_bag_open(self, sct, bag_region: dict, use_ms: bool) -> bool:
        if self.bag_open_template_gray is None:
            return False
        raw = np.array(sct.grab(bag_region))
        gray = cv2.cvtColor(raw, cv2.COLOR_BGRA2GRAY)
        score, _, _ = self._match_pos(gray, self.bag_open_template_gray, use_ms)
        return score >= 0.70

    @staticmethod
    def _find_empty_ground_slot(
        sct, full_screen: dict, skip_indices: set[int]
    ) -> tuple[int, int, int]:
        raw = np.array(sct.grab(full_screen))
        gray = cv2.cvtColor(raw, cv2.COLOR_BGRA2GRAY)
        w, h = full_screen["width"], full_screen["height"]
        pad = max(14, int(w * 0.013))

        idx = 0
        for y_pct in GROUND_SLOTS_Y_PCT:
            cy = int(h * y_pct)
            for x_pct in GROUND_SLOTS_X_PCT:
                cx = int(w * x_pct)
                if idx not in skip_indices:
                    y1, y2 = max(0, cy - pad), min(h, cy + pad)
                    x1, x2 = max(0, cx - pad), min(w, cx + pad)
                    patch = gray[y1:y2, x1:x2]
                    if patch.size > 0 and float(patch.std()) < 4.5:
                        return idx, full_screen["left"] + cx, full_screen["top"] + cy
                idx += 1

        fallback_idx = next((i for i in range(20) if i not in skip_indices), 0)
        r, c = divmod(fallback_idx, 10)
        return (
            fallback_idx,
            full_screen["left"] + int(w * GROUND_SLOTS_X_PCT[c]),
            full_screen["top"] + int(h * GROUND_SLOTS_Y_PCT[r]),
        )

    def _emit_status(self, text: str, color: str, score_e: float = 0.0) -> None:
        self.on_status(
            text,
            color,
            f"Khớp E: {score_e:.2f}  |  Cây: {self.tree_count}  |  Vứt: {self.drop_count}  |  E: {self.press_count}",
        )

    def _handle_full_bag(self, sct, full_screen: dict, multi_scale: bool, abort_evt: threading.Event) -> None:
        if not self.drop_lock.acquire(blocking=False):
            return
        self.dropping = True
        hwnd, _ = find_fivem_window()

        self._emit_status("Đang ẩn Hub & kéo gỗ vào ĐỒ DƯỚI ĐẤT...", "#e67e22")
        if self.on_hide_ui:
            self.on_hide_ui()
        time.sleep(0.18)

        try:
            if hwnd:
                force_activate_window(hwnd, wait_sec=0.04)

            w, h = full_screen["width"], full_screen["height"]
            bag_region = {
                "left": full_screen["left"] + int(w * 0.12),
                "top": full_screen["top"] + int(h * 0.12),
                "width": int(w * 0.32),
                "height": int(h * 0.72),
            }
            use_ms = multi_scale or (w != 1920)
            wood_thresh = 0.68

            # 1) Mở túi đồ bằng Tab (tối đa 2 lần)
            bag_is_open = self._is_bag_open(sct, bag_region, use_ms)
            for tab_try in range(2):
                if bag_is_open or abort_evt.is_set():
                    break
                self.on_log(f"[Chặt Cây] Bấm Tab mở túi (lần {tab_try + 1})...")
                WinInput.press_key("tab")
                deadline = time.perf_counter() + 1.4
                while time.perf_counter() < deadline and not abort_evt.is_set():
                    if self._is_bag_open(sct, bag_region, use_ms):
                        bag_is_open = True
                        break
                    abort_evt.wait(0.12)

            if not bag_is_open:
                self.on_log("[LỖI] Túi chưa mở! Hãy kiểm tra quyền Admin hoặc click vào game.")
                self._emit_status("Lỗi: Túi chưa mở (kiểm tra Admin)!", "#ff5555")
                return

            if abort_evt.wait(0.20):
                return

            # 2) Quét & kéo từng loại gỗ sang ô TRỐNG ở ĐỒ DƯỚI ĐẤT
            used_slots: set[int] = set()
            dropped_stacks = 0

            for _ in range(10):
                if abort_evt.is_set():
                    break
                raw = np.array(sct.grab(bag_region))
                gray = cv2.cvtColor(raw, cv2.COLOR_BGRA2GRAY)

                best_match = None
                for w_name, w_tpl in self.wood_templates:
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
                    self.on_log(f"[Chặt Cây] Kéo {w_name} ({w_score:.2f}) → ô #{slot_idx + 1} ĐỒ DƯỚI ĐẤT")
                    WinInput.drag_smooth(wx, wy, dx, dy)
                    used_slots.add(slot_idx)
                    if abort_evt.wait(0.35):
                        return

                    verify_raw = np.array(sct.grab(bag_region))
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

            # 3) Đóng túi đồ bằng ESC
            if self._is_bag_open(sct, bag_region, use_ms):
                WinInput.press_key("esc")
                abort_evt.wait(0.35)
            self.on_log(f"[OK] Đã vứt {dropped_stacks} ô gỗ và đóng túi.")
        finally:
            self.dropping = False
            self.drop_lock.release()
            if self.on_show_ui:
                self.on_show_ui()
            if hwnd:
                time.sleep(0.08)
                force_activate_window(hwnd, wait_sec=0.02)

    def test_drop_async(self) -> None:
        """Run a standalone test wood-drop sequence (triggered by F4 or UI button)."""
        if self.dropping:
            return
        if not self.wood_templates:
            self.on_log("[LỖI] Chưa có mẫu gỗ (template_wood1.png / template_wood2.png)!")
            return

        def _run_test():
            time.sleep(0.30)
            abort = threading.Event()
            with create_mss() as sct:
                mon = get_chat_cay_monitor(sct, self.cfg)
                self._handle_full_bag(sct, mon, self.cfg.get("multi_scale", False), abort)

        threading.Thread(target=_run_test, daemon=True).start()

    def _run(self) -> None:
        self.on_log("[Chặt Cây] Bắt đầu quét [E] CHẶT CÂY & túi đầy...")
        self._emit_status("Đang quét [E] CHẶT CÂY...", "#2ecc71", 0.0)

        last_e_time = 0.0
        was_e_visible = False
        e_miss_count = 0

        was_chopping = False
        chop_miss_count = 0

        last_full_time = 0.0
        was_full_visible = False
        full_miss_count = 0

        with create_mss() as sct:
            while not self.stop_event.is_set():
                t0 = time.perf_counter()
                full_screen = get_chat_cay_monitor(sct, self.cfg)
                w, h = full_screen["width"], full_screen["height"]
                threshold = self.cfg["threshold"]
                cooldown = self.cfg["cooldown"]
                once_mode = self.cfg["once_per_appear"]
                multi_scale = self.cfg["multi_scale"]
                auto_drop = self.cfg.get("auto_drop_full", True)

                roi_e = self.cfg.get("region") or {
                    "left": full_screen["left"] + int(w * 0.80),
                    "top": full_screen["top"] + int(h * 0.40),
                    "width": int(w * 0.20),
                    "height": int(h * 0.24),
                }
                roi_bottom = {
                    "left": full_screen["left"] + int(w * 0.30),
                    "top": full_screen["top"] + int(h * 0.85),
                    "width": int(w * 0.40),
                    "height": int(h * 0.15),
                }

                score_e = 0.0
                score_chop = 0.0
                score_full = 0.0
                try:
                    gray_e = cv2.cvtColor(np.array(sct.grab(roi_e)), cv2.COLOR_BGRA2GRAY)
                    score_e, _, _ = self._match_pos(gray_e, self.template_gray, multi_scale)

                    gray_bot = cv2.cvtColor(np.array(sct.grab(roi_bottom)), cv2.COLOR_BGRA2GRAY)
                    if self.chopping_template_gray is not None:
                        score_chop, _, _ = self._match_pos(gray_bot, self.chopping_template_gray, multi_scale)
                    if auto_drop and self.full_template_gray is not None and self.wood_templates:
                        score_full, _, _ = self._match_pos(gray_bot, self.full_template_gray, multi_scale)
                except Exception:
                    pass

                now = time.perf_counter()

                # Trạng thái ĐANG CHẶT CÂY
                is_chopping = score_chop >= 0.65
                if is_chopping:
                    chop_miss_count = 0
                    was_chopping = True
                else:
                    if was_chopping:
                        chop_miss_count += 1
                        if chop_miss_count >= 4:
                            was_chopping = False
                            self.tree_count += 1
                            self.on_log(f"[Chặt Cây] Chặt xong cây #{self.tree_count}!")

                status_text = "Đang chặt cây..." if was_chopping else "Đang quét [E]..."
                status_color = "#3498db" if was_chopping else "#2ecc71"

                # 1) Ưu tiên xử lý TÚI ĐỒ ĐÃ ĐẦY
                if auto_drop and self.full_template_gray is not None and self.wood_templates:
                    if score_full >= 0.62:
                        full_miss_count = 0
                        should_drop = (not was_full_visible) and (now - last_full_time >= 3.5)
                        was_full_visible = True
                        if should_drop:
                            self.on_log(f"[Chặt Cây] Phát hiện TÚI ĐỒ ĐÃ ĐẦY ({score_full:.2f})!")
                            self.drop_count += 1
                            self._handle_full_bag(sct, full_screen, multi_scale, self.stop_event)
                            last_full_time = time.perf_counter()
                            was_e_visible = False
                            status_text = "Đã vứt gỗ xong!"
                            status_color = "#e67e22"
                    else:
                        full_miss_count += 1
                        if full_miss_count >= 3:
                            was_full_visible = False

                # 2) Xử lý [E] CHẶT CÂY (chỉ ấn khi KHÔNG đang chặt)
                if not was_chopping and score_e >= threshold:
                    e_miss_count = 0
                    should_e = (
                        (not was_e_visible and (now - last_e_time >= cooldown))
                        if once_mode
                        else (now - last_e_time >= cooldown)
                    )
                    was_e_visible = True
                    if should_e:
                        WinInput.press_key("e")
                        last_e_time = now
                        self.press_count += 1
                        status_text = f"Đã ấn E chặt cây (#{self.press_count})!"
                        status_color = "#f1c40f"
                elif score_e < threshold:
                    e_miss_count += 1
                    if e_miss_count >= 3:
                        was_e_visible = False

                if not self.dropping:
                    self._emit_status(status_text, status_color, score_e)

                elapsed = time.perf_counter() - t0
                sleep_time = max(0.02, self.cfg["scan_interval"] - elapsed)
                self.stop_event.wait(sleep_time)
