"""
========================================================================================
   FIVEM AUTO SPEED RHYTHM PRO V3 - AUDITION VERSION 2 (TIME-SCHEDULED PERFECT ENGINE)
========================================================================================
Cơ chế mới (sửa lỗi hụt nốt sát nhau / nốt thứ 2 của lượt):
1. LUỒNG BẤM PHÍM RIÊNG (độ ưu tiên TIME_CRITICAL):
   - Luồng quét hình chỉ việc đo tia Laser + đọc nốt. Luồng bấm phím tự tính THỜI ĐIỂM
     chính xác của từng nốt (t = t0 + (x_nốt - x0) / v - bù_trễ) rồi spin-wait bắn phím.
   - Không còn bị trễ do đang chụp cả khung hình -> 2 nốt sát nhau vẫn bấm đủ & đúng nhịp.
2. HỒI QUY TUYẾN TÍNH TRÊN CẢ LƯỢT + LỌC NHIỄU:
   - Laser chỉ được đo ở 2 KHE TRỐNG giữa các làn (nốt không bao giờ che cả 2 khe),
     loại hiệu ứng nổ sáng khi trúng nốt. Điểm lệch quỹ đạo bị loại (outlier).
   - Không dùng vận tốc cũ khi tia Laser đang đứng yên ở trạng thái READY (sửa lỗi bấm sớm).
3. TỰ ĐỘNG HIỆU CHỈNH PERFECT (Auto-Tune):
   - Đọc màu chữ đánh giá dưới COMBO (TRƯỢT đỏ / TỐT xanh dương / RẤT TỐT xanh lá / PERFECT)
     sau mỗi lượt và tự dò độ bù trễ (ms) tối ưu cho máy của bạn.

Phím nóng:
- F3    : BẬT / TẮT
- F4    : Bật / Tắt giới hạn 50% thắng ở cấp >= 11 nốt
- F6    : Bật / Tắt Tự động hiệu chỉnh Perfect (mặc định BẬT)
- [ / ] : Giảm / Tăng bù trễ 1ms (bấm sớm hơn = tăng)
- F9    : Chụp ảnh debug (speed_rhythm_debug.png + speed_rhythm_annotated.png)
- END   : Thoát
========================================================================================
"""

from __future__ import annotations

import ctypes
import os
import random
import sys
import threading
import time
from collections import deque
from ctypes import wintypes
from pathlib import Path
from typing import Callable, Optional

import cv2
import mss
import numpy as np

if "PySide6" not in sys.modules:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

APP_DIR = Path(__file__).resolve().parent

# ---------------- WIN32 HARDWARE SCANCODE SENDINPUT ----------------
ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32
INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008

SCANCODE_MAP: dict[str, tuple[int, bool]] = {
    "up": (0x48, True),
    "down": (0x50, True),
    "left": (0x4B, True),
    "right": (0x4D, True),
    "space": (0x39, False),
}


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUT_UNION)]


def _send_key_scancode(key_name: str, is_up: bool = False) -> None:
    sc_info = SCANCODE_MAP.get(key_name)
    if sc_info is None:
        return
    scan, is_ext = sc_info
    flags = KEYEVENTF_SCANCODE
    if is_ext:
        flags |= KEYEVENTF_EXTENDEDKEY
    if is_up:
        flags |= KEYEVENTF_KEYUP
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.union.ki = KEYBDINPUT(wVk=0, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def release_all_dance_keys() -> None:
    for k in SCANCODE_MAP:
        try:
            _send_key_scancode(k, is_up=True)
        except Exception:
            pass


# ---------------- CỬA SỔ FIVEM ----------------
def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def find_fivem_window():
    found = []
    cur_pid = kernel32.GetCurrentProcessId()

    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == cur_pid:
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        if n > 0:
            user32.GetWindowTextW(hwnd, buf, n + 1)
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        t = buf.value.lower()
        if cls.value == "grcWindow" or ("fivem" in t and not cls.value.startswith(("Chrome", "Qt"))):
            r = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            if r.right - r.left > 300 and r.bottom - r.top > 200:
                found.append((cls.value == "grcWindow", (r.right - r.left) * (r.bottom - r.top), hwnd, buf.value))
        return True

    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows(proc(cb), 0)
    if not found:
        return None, ""
    found.sort(reverse=True)
    return found[0][2], found[0][3] or "FiveM"


def get_game_rect(hwnd):
    if hwnd and user32.IsWindow(hwnd) and not user32.IsIconic(hwnd):
        r = wintypes.RECT()
        pt = wintypes.POINT(0, 0)
        if (user32.GetClientRect(hwnd, ctypes.byref(r)) and r.right > 300 and r.bottom > 200
                and user32.ClientToScreen(hwnd, ctypes.byref(pt))):
            return pt.x, pt.y, r.right, r.bottom
    return 0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


def grab_bgr(sct, region):
    try:
        return np.asarray(sct.grab(region))[:, :, :3]
    except Exception:
        return None


# ---------------- HẰNG SỐ ----------------
NOTE_HOLD_SEC = 0.022
SPACE_HOLD_SEC = 0.028
DEFAULT_LATENCY_MS = 14.0     # Bù trễ tổng (chụp màn hình DWM + game nhận phím)
LATE_WINDOW_SEC = 0.045       # Quá thời điểm này mới bấm thì coi như đã lỡ
TARGET_NOTE_COUNT = 11
HIGH_NOTE_WIN_RATE = 0.50

ARROW_SYMBOLS = {"up": "↑", "down": "↓", "left": "←", "right": "→", "space": "SPACE"}
OPPOSITE_DIR = {"up": "down", "down": "up", "left": "right", "right": "left"}
JUDGE_NAMES = ("TRƯỢT", "TỐT", "RẤT TỐT", "PERFECT")


class BalancedRateDecider:
    def __init__(self, win_rate: float = 0.50, deck_size: int = 4):
        self.win_rate = max(0.0, min(1.0, win_rate))
        self.deck_size = max(2, deck_size)
        self._deck: list[bool] = []

    def next_decision(self) -> bool:
        if not self._deck:
            wins = int(round(self.deck_size * self.win_rate))
            self._deck = [True] * wins + [False] * (self.deck_size - wins)
            random.shuffle(self._deck)
        return self._deck.pop()


# ---------------- THỊ GIÁC MÁY TÍNH ----------------
def _make_chubby_right_16() -> np.ndarray:
    t = np.zeros((16, 16), dtype=np.uint8)
    t[5:11, 2:9] = 255
    for dx, half_h in enumerate((7, 6, 5, 4, 3, 2, 1)):
        col = 8 + dx
        if col < 15:
            t[8 - half_h : 8 + half_h, col] = 255
    return t


_CHUBBY_RIGHT_16 = _make_chubby_right_16()
_CHUBBY_LEFT_16 = cv2.flip(_CHUBBY_RIGHT_16, 1)


def _classify_mid_red_arrow(patch_bgr: np.ndarray) -> str:
    """Phân biệt mũi tên trắng ← hay → bên trong nốt ĐỎ có vòng trên làn giữa (dùng min(G,B) + độ mở cánh tên)."""
    ph, pw = patch_bgr.shape[:2]
    yy, xx = np.ogrid[:ph, :pw]
    cy, cx = (ph - 1) * 0.5, (pw - 1) * 0.5
    inner = np.hypot(xx - cx, yy - cy) <= min(ph, pw) * 0.37
    # Nền đỏ có R rất cao nhưng G, B thấp -> dùng min(G, B) tách sạch lõi mũi tên trắng khỏi quầng sáng đỏ/cam
    wb_ch = np.minimum(patch_bgr[:, :, 1], patch_bgr[:, :, 0]).astype(np.float32)
    vals = wb_ch[inner]
    if vals.size < 9:
        return "right"
    thr = max(92.0, float(np.percentile(vals, 58)))
    mask = ((wb_ch >= thr) & inner).astype(np.uint8) * 255
    ys, xs = np.where(mask > 0)
    if len(xs) < 5:
        return "right"
    crop = mask[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
    ch_h, ch_w = crop.shape[:2]
    if ch_h < 3 or ch_w < 3:
        return "right"
    c16 = cv2.resize(crop, (16, 16), interpolation=cv2.INTER_AREA)
    s_r = float(cv2.matchTemplate(c16, _CHUBBY_RIGHT_16, cv2.TM_CCOEFF_NORMED)[0, 0])
    s_l = float(cv2.matchTemplate(c16, _CHUBBY_LEFT_16, cv2.TM_CCOEFF_NORMED)[0, 0])
    if abs(s_l - s_r) >= 0.06:
        return "left" if s_l > s_r else "right"
    # Phân giải phụ khi ảnh 720p nhỏ: đầu mũi tên luôn có bề rộng dọc lớn hơn đuôi cán tên
    mid_x = max(1, ch_w // 2)
    left_ys = np.where(crop[:, :mid_x] > 0)[0]
    right_ys = np.where(crop[:, ch_w - mid_x :] > 0)[0]
    l_span = (int(left_ys.max()) - int(left_ys.min())) if left_ys.size else 0
    r_span = (int(right_ys.max()) - int(right_ys.min())) if right_ys.size else 0
    if l_span != r_span:
        return "left" if l_span > r_span else "right"
    return "left" if s_l >= s_r else "right"


def format_note_sequence(notes: list[dict]) -> str:
    parts = []
    for n in notes:
        if n.get("kind") == "space":
            continue
        if n.get("is_rev"):
            raw_k = n.get("raw_key", OPPOSITE_DIR[n["key"]])
            parts.append(f"[ĐỎ:{ARROW_SYMBOLS[raw_k]}->{ARROW_SYMBOLS[n['key']]}]")
        else:
            parts.append(ARROW_SYMBOLS[n["key"]])
    return " ".join(parts)


def locate_speed_rhythm_bar(game_bgr: np.ndarray, roi_left: int = 0, roi_top: int = 0) -> Optional[dict]:
    """Định vị khung tím Speed Rhythm, 3 làn nốt, 2 khe đo Laser và tâm vạch SPACE."""
    if game_bgr is None or game_bgr.size == 0:
        return None
    gh, gw = game_bgr.shape[:2]
    return _locate_speed_rhythm_bar_in_strip(game_bgr[int(gh * 0.70):], (roi_left, roi_top, gw, gh))


def _locate_speed_rhythm_bar_in_strip(bgr: np.ndarray, game_rect: tuple[int, int, int, int]) -> Optional[dict]:
    roi_left, roi_top, gw, gh = game_rect
    y0 = int(gh * 0.70)
    search_height = int(gh * 0.96) - y0
    if search_height < 20 or gw < 200:
        return None

    mid_x1 = max(0, int(gw * 0.5 - 0.45 * gh))
    mid_x2 = min(gw, int(gw * 0.5 + 0.20 * gh))
    if mid_x2 - mid_x1 < 30:
        return None
    sub = bgr[:search_height, mid_x1:mid_x2]
    b_med = np.median(sub[:, :, 0], axis=1)
    g_med = np.median(sub[:, :, 1], axis=1)
    r_med = np.median(sub[:, :, 2], axis=1)

    purple_row = (
        (b_med >= 62) & (b_med <= 215)
        & (g_med <= 115)
        & ((b_med - g_med) >= 42)
        & ((r_med - g_med) >= 8)
    )
    bridged = purple_row.copy()
    for gap in (1, 2, 3):
        for i in range(len(bridged) - gap - 1):
            if bridged[i] and bridged[i + gap + 1]:
                bridged[i + 1 : i + gap + 1] = True

    best_s, best_e = 0, -1
    cur_s = None
    for idx, val in enumerate(bridged):
        if val:
            if cur_s is None:
                cur_s = idx
        elif cur_s is not None:
            if idx - 1 - cur_s > best_e - best_s:
                best_s, best_e = cur_s, idx - 1
            cur_s = None
    if cur_s is not None and len(bridged) - 1 - cur_s > best_e - best_s:
        best_s, best_e = cur_s, len(bridged) - 1

    box_h = best_e - best_s + 1
    if not (0.075 * gh <= box_h <= 0.160 * gh):
        return None

    local_top = y0 + best_s
    local_bot = y0 + best_e
    sc = gh / 1080.0

    hz_x1 = max(0, int(gw * 0.5 + 0.25 * gh))
    hz_x2 = min(gw, int(gw * 0.5 + 0.62 * gh))
    pad_y = max(2, int(round(6 * sc)))
    if hz_x2 - hz_x1 < 20 or local_bot - local_top <= 2 * pad_y + 4:
        return None

    hz_band = bgr[best_s + pad_y : best_e - pad_y + 1, hz_x1:hz_x2]
    hb = np.median(hz_band[:, :, 0], axis=0)
    hg = np.median(hz_band[:, :, 1], axis=0)
    hr = np.median(hz_band[:, :, 2], axis=0)

    outer_cols = np.where((hb >= 135) & ((hb - hr) >= 22) & ((hb - hg) >= 15))[0]
    if len(outer_cols) < max(6, int(round(35 * sc))):
        return None
    hz_left = hz_x1 + int(outer_cols[0])
    hz_right = hz_x1 + int(outer_cols[-1])

    centers = [0.5 * (hz_left + hz_right)]
    core_cols = np.where((hb >= 195) & (hg >= 120) & ((hb - hr) >= 28))[0]
    if len(core_cols) >= max(4, int(round(16 * sc))):
        centers.append(hz_x1 + 0.5 * (int(core_cols[0]) + int(core_cols[-1])))

    pill_y1 = min(gh, local_bot + max(1, int(round(2 * sc))))
    pill_y2 = min(gh, local_bot + max(6, int(round(36 * sc))))
    if pill_y2 - pill_y1 >= 4:
        pill_band = bgr[pill_y1 - y0 : pill_y2 - y0, hz_x1:hz_x2]
        pb = np.median(pill_band[:, :, 0], axis=0)
        pg = np.median(pill_band[:, :, 1], axis=0)
        pr = np.median(pill_band[:, :, 2], axis=0)
        p_cols = np.where((pb >= 195) & (pg >= 140) & ((pb - pr) >= 28))[0]
        if len(p_cols) >= max(5, int(round(24 * sc))):
            centers.append(hz_x1 + 0.5 * (int(p_cols[0]) + int(p_cols[-1])))

    space_target_local_x = float(np.median(centers))

    box_left = max(0, int(round(space_target_local_x - 1.086 * gh)))
    box_right = min(gw - 1, int(round(space_target_local_x + 0.208 * gh)))
    box_w = box_right - box_left + 1
    if box_w < int(0.8 * gh):
        return None

    center_local_y = 0.482 * (box_h - 1)
    lane_gap = gh * 0.0396
    lanes_local_y = (
        max(2, int(round(center_local_y - lane_gap))),
        int(round(center_local_y)),
        min(box_h - 3, int(round(center_local_y + lane_gap))),
    )
    gaps_local_y = (
        int(round(0.5 * (lanes_local_y[0] + lanes_local_y[1]))),
        int(round(0.5 * (lanes_local_y[1] + lanes_local_y[2]))),
    )
    gap_half = max(1, int(round(3 * sc)))
    band_local_top = max(0, gaps_local_y[0] - gap_half - 2)
    band_local_bot = min(box_h - 1, gaps_local_y[1] + gap_half + 2)

    return {
        "scale": sc,
        "box_left": roi_left + box_left,
        "box_right": roi_left + box_right,
        "box_top": roi_top + local_top,
        "box_bot": roi_top + local_bot,
        "box_w": box_w,
        "box_h": box_h,
        "lanes_local_y": lanes_local_y,
        "gaps_local_y": gaps_local_y,
        "gap_half": gap_half,
        "band_local_top": band_local_top,
        "band_h": band_local_bot - band_local_top + 1,
        "hz_local_left": float(hz_left - box_left),
        "hz_local_right": float(hz_right - box_left),
        "space_local_x": float(space_target_local_x - box_left),
        "space_target_x": float(roi_left + space_target_local_x),
        "game_rect": game_rect,
    }


def is_bar_still_present(strip_bgr: np.ndarray) -> bool:
    if strip_bgr is None or strip_bgr.size == 0:
        return False
    bh, bw = strip_bgr.shape[:2]
    y1, y2 = (int(bh * 0.2), int(bh * 0.8)) if bh >= 16 else (0, bh)
    sub = strip_bgr[y1:y2, int(bw * 0.12) : int(bw * 0.55)]
    if sub.size == 0:
        return False
    b_m = float(np.median(sub[:, :, 0]))
    g_m = float(np.median(sub[:, :, 1]))
    r_m = float(np.median(sub[:, :, 2]))
    return (55.0 <= b_m <= 210.0) and (g_m <= 115.0) and ((b_m - g_m) >= 34.0) and ((r_m - g_m) >= 8.0)


def detect_laser_local_x(img_bgr: np.ndarray, widget: dict, img_local_top: int = 0) -> Optional[float]:
    """Đo X dưới-pixel của tia Laser CHỈ tại 2 khe trống giữa các làn (nốt không che được cả 2)."""
    sc = widget["scale"]
    bh, bw = img_bgr.shape[:2]
    ml = max(6, int(round(18 * sc)))
    mr = max(5, int(round(12 * sc)))
    if bw <= ml + mr + 10:
        return None
    half = widget.get("gap_half", max(1, int(round(3 * sc))))

    combined = None
    for gy in widget["gaps_local_y"]:
        r = gy - img_local_top
        y1, y2 = max(0, r - half), min(bh, r + half + 1)
        if y2 - y1 < 1:
            return None
        seg = img_bgr[y1:y2, ml : bw - mr]
        b = np.median(seg[:, :, 0], axis=0).astype(np.float32)
        rr = np.median(seg[:, :, 2], axis=0).astype(np.float32)
        s = np.minimum(rr, b) - np.maximum(0.0, b - rr - 20.0) * 1.5
        combined = s if combined is None else np.minimum(combined, s)

    max_s = float(combined.max())
    med_s = float(np.median(combined))
    if max_s < 168.0 or max_s < med_s + 58.0:
        return None
    pk = int(np.argmax(combined))
    i1 = max(0, pk - 3)
    i2 = min(len(combined), pk + 4)
    base_w = max(130.0, min(165.0, max_s - 52.0))
    w = np.maximum(0.0, combined[i1:i2] - base_w)
    w_sum = float(w.sum())
    if w_sum <= 0.0:
        return float(ml + pk)
    xs = np.arange(i1, i2, dtype=np.float32)
    return float(ml + float((xs * w).sum()) / w_sum)


def detect_active_notes(bar_bgr: np.ndarray, widget: dict, laser_local_x: Optional[float] = None) -> list[dict]:
    """Đọc tất cả nốt sáng màu chưa qua trên 3 làn (khung đầy đủ)."""
    sc = widget["scale"]
    bh, bw = bar_bgr.shape[:2]
    r_y = max(5, int(round(15 * sc)))
    r_x = max(5, int(round(15 * sc)))
    win_w = 2 * r_x + 1
    min_sep = max(10, int(round(28 * sc)))

    base_start = max(8, int(round(22 * sc)))
    x_start = max(base_start, int(round(laser_local_x + 9 * sc))) if laser_local_x is not None else base_start
    x_end = min(bw - 6, int(round(widget["hz_local_left"] - 6 * sc)))
    if x_end - x_start < win_w + 4:
        return []

    kernel_1d = np.ones((1, win_w), dtype=np.float32) / float(win_w)
    lane_densities, lane_bright_fracs, lane_bounds = [], [], []
    for ly in widget["lanes_local_y"]:
        y1 = max(0, ly - r_y)
        y2 = min(bh, ly + r_y + 1)
        strip = bar_bgr[y1:y2, x_start:x_end]
        v_map = strip.max(axis=2)
        bright_frac = (v_map >= 166).astype(np.float32).mean(axis=0, keepdims=True)
        density = cv2.filter2D(bright_frac, cv2.CV_32F, kernel_1d, borderType=cv2.BORDER_CONSTANT)[0]
        lane_densities.append(density)
        lane_bright_fracs.append(bright_frac[0])
        lane_bounds.append((y1, y2))

    vertical_line_mask = (lane_densities[0] >= 0.30) & (lane_densities[1] >= 0.30) & (lane_densities[2] >= 0.30)

    notes = []
    for lane_idx in range(3):
        density = lane_densities[lane_idx].copy()
        density[vertical_line_mask] = 0.0
        bright_col = lane_bright_fracs[lane_idx]
        y1, y2 = lane_bounds[lane_idx]

        cand_xs = np.where(density >= 0.31)[0]
        peaks: list[int] = []
        for cx in cand_xs:
            lo = max(0, cx - r_x)
            hi = min(len(density), cx + r_x + 1)
            if density[cx] >= density[lo:hi].max():
                if not peaks or cx - peaks[-1] >= min_sep:
                    peaks.append(int(cx))
                elif density[cx] > density[peaks[-1]]:
                    peaks[-1] = int(cx)

        for pk in peaks:
            lo = max(0, pk - r_x)
            hi = min(len(bright_col), pk + r_x + 1)
            w_col = bright_col[lo:hi]
            w_sum = float(w_col.sum())
            if w_sum <= 0.0:
                continue
            local_nx = float(x_start + lo + float((np.arange(hi - lo, dtype=np.float32) * w_col).sum()) / w_sum)

            px1 = max(0, int(round(local_nx)) - r_x)
            px2 = min(bw, int(round(local_nx)) + r_x + 1)
            patch = bar_bgr[y1:y2, px1:px2]
            ph, pw = patch.shape[:2]
            if ph < 5 or pw < 5:
                continue

            yy, xx = np.ogrid[:ph, :pw]
            dist = np.hypot(xx - (pw - 1) * 0.5, yy - (ph - 1) * 0.5)
            cmax = patch.max(axis=2)
            cmin = patch.min(axis=2)
            ring = (dist >= 0.35 * r_x) & (dist <= 0.92 * r_x) & (cmax >= 155) & ((cmax - cmin) >= 32)
            if int(ring.sum()) < 4:
                ring = (dist <= 0.95 * r_x) & (cmax >= 155) & ((cmax - cmin) >= 25)
            if int(ring.sum()) < 3:
                ring = cmax >= 165
            if int(ring.sum()) == 0:
                continue

            b_m = float(np.median(patch[:, :, 0][ring]))
            g_m = float(np.median(patch[:, :, 1][ring]))
            r_m = float(np.median(patch[:, :, 2][ring]))

            # Nốt ĐỎ có vòng nét đứt -> đảo chiều
            is_rev = (r_m >= 152.0) and ((r_m - g_m) >= 75.0) and ((r_m - b_m) >= 48.0)

            if lane_idx == 0:
                raw_key = "up"
            elif lane_idx == 2:
                raw_key = "down"
            else:
                if is_rev:
                    raw_key = _classify_mid_red_arrow(patch)
                else:
                    # Làn giữa thường: Xanh lá/Lục lam = Trái (G vượt R hoặc G>=B cao), Cam/Vàng/Hồng = Phải
                    is_green_left = ((g_m - r_m) >= 8.0) or ((g_m >= 145.0) and (g_m >= r_m - 4.0) and ((g_m - b_m) >= 22.0))
                    raw_key = "left" if is_green_left else "right"

            final_key = OPPOSITE_DIR[raw_key] if is_rev else raw_key
            notes.append({"local_x": local_nx, "lane": lane_idx, "key": final_key, "raw_key": raw_key, "is_rev": is_rev})

    notes.sort(key=lambda n: n["local_x"])
    return notes


def judge_region(game_rect: tuple[int, int, int, int]) -> dict:
    gx, gy, gw, gh = game_rect
    return {
        "left": gx + int(0.465 * gw),
        "top": gy + int(0.745 * gh),
        "width": max(8, int(0.070 * gw)),
        "height": max(6, int(0.045 * gh)),
    }


def classify_judgment(roi_bgr: Optional[np.ndarray]) -> Optional[int]:
    """0=TRƯỢT(đỏ) 1=TỐT(xanh dương) 2=RẤT TỐT(xanh lá) 3=PERFECT(màu khác); None nếu không có chữ."""
    if roi_bgr is None or roi_bgr.size == 0:
        return None
    hsv = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2HSV)
    m = (hsv[:, :, 1] >= 92) & (hsv[:, :, 2] >= 135)
    h = hsv[:, :, 0][m]
    if h.size == 0:
        return None
    counts = [
        int(((h <= 10) | (h >= 170)).sum()),
        int(((h > 85) & (h <= 128)).sum()),
        int(((h > 35) & (h <= 85)).sum()),
        int((((h > 10) & (h <= 35)) | ((h > 128) & (h < 170))).sum()),
    ]
    best = int(np.argmax(counts))
    if counts[best] < 0.045 * roi_bgr.shape[0] * roi_bgr.shape[1]:
        return None
    return best


def save_debug_snapshot(full_bgr: np.ndarray, widget: Optional[dict], out_dir: Path) -> Path:
    os.makedirs(out_dir, exist_ok=True)
    raw_path = out_dir / "speed_rhythm_debug.png"
    cv2.imwrite(str(raw_path), full_bgr)
    if widget is not None:
        gx, gy = widget["game_rect"][0], widget["game_rect"][1]
        vis = full_bgr.copy()
        bx1, by1 = widget["box_left"] - gx, widget["box_top"] - gy
        bx2, by2 = widget["box_right"] - gx, widget["box_bot"] - gy
        cv2.rectangle(vis, (bx1, by1), (bx2, by2), (255, 0, 255), 2)
        bar = full_bgr[by1 : by2 + 1, bx1 : bx2 + 1]
        lx = detect_laser_local_x(bar, widget, 0)
        notes = detect_active_notes(bar, widget, lx)
        for ly in widget["lanes_local_y"]:
            cv2.line(vis, (bx1, by1 + ly), (bx2, by1 + ly), (140, 140, 140), 1)
        for gyl in widget["gaps_local_y"]:
            cv2.line(vis, (bx1, by1 + gyl), (bx2, by1 + gyl), (0, 140, 255), 1)
        sx = int(round(bx1 + widget["space_local_x"]))
        cv2.line(vis, (sx, by1), (sx, by2), (255, 255, 0), 2)
        if lx is not None:
            ilx = int(round(bx1 + lx))
            cv2.line(vis, (ilx, by1 - 6), (ilx, by2 + 6), (0, 255, 255), 2)
        for n in notes:
            nx = int(round(bx1 + n["local_x"]))
            ny = by1 + widget["lanes_local_y"][n["lane"]]
            col = (0, 0, 255) if n.get("is_rev") else (0, 255, 0)
            cv2.circle(vis, (nx, ny), max(6, int(round(14 * widget["scale"]))), col, 2)
            lbl = f"R->{n['key'][0].upper()}" if n.get("is_rev") else n["key"][0].upper()
            cv2.putText(vis, lbl, (nx - 10, max(12, ny - 12)), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (0, 255, 255), 2)
        jr = judge_region(widget["game_rect"])
        cv2.rectangle(vis, (jr["left"] - gx, jr["top"] - gy),
                      (jr["left"] - gx + jr["width"], jr["top"] - gy + jr["height"]), (0, 200, 255), 1)
        cv2.imwrite(str(out_dir / "speed_rhythm_annotated.png"), vis)
    return raw_path


# ---------------- ĐỊNH THỜI CHÍNH XÁC ----------------
def precise_wait_until(target_perf: float, stop_event: Optional[threading.Event] = None) -> bool:
    while True:
        if stop_event is not None and stop_event.is_set():
            return False
        rem = target_perf - time.perf_counter()
        if rem <= 0.0:
            return True
        if rem > 0.0022:
            if stop_event is None:
                time.sleep(rem - 0.0016)
            elif stop_event.wait(rem - 0.0016):
                return False
        else:
            while time.perf_counter() < target_perf:
                pass
            return stop_event is None or not stop_event.is_set()


class LaserFit:
    """Hồi quy tuyến tính x(t) của tia Laser trong 1 lượt, loại khung trùng & điểm nhiễu."""

    MAX_SAMPLES = 60

    def __init__(self):
        self.samples: deque[tuple[float, float]] = deque(maxlen=self.MAX_SAMPLES)
        self.outliers: list[tuple[float, float]] = []
        self.valid = False
        self.v = 0.0
        self.t_m = 0.0
        self.x_m = 0.0
        self.last_t = 0.0

    def reset(self) -> None:
        self.samples.clear()
        self.outliers.clear()
        self.valid = False
        self.v = 0.0

    def _fit(self, sc: float) -> None:
        n = len(self.samples)
        if n < 2:
            self.valid = False
            return
        ts = np.fromiter((p[0] for p in self.samples), dtype=np.float64, count=n)
        xs = np.fromiter((p[1] for p in self.samples), dtype=np.float64, count=n)
        span = float(ts[-1] - ts[0])
        if span < 0.010:
            self.valid = False
            return
        t_m = float(ts.mean())
        x_m = float(xs.mean())
        dt = ts - t_m
        denom = float((dt * dt).sum())
        if denom <= 1e-12:
            self.valid = False
            return
        v = float((dt * (xs - x_m)).sum() / denom)
        if not (100.0 * sc <= v <= 2400.0 * sc):
            self.valid = False
            return
        self.v, self.t_m, self.x_m = v, t_m, x_m
        self.valid = True

    def add(self, t: float, x: float, sc: float) -> str:
        if self.samples:
            lt, lx = self.samples[-1]
            if abs(x - lx) < 0.5:
                return "dup"  # khung hình trùng (game chưa vẽ khung mới) -> giữ mốc thời gian đầu tiên
            if t - lt > 0.12 or x < lx - 3.0 * sc:
                # Laser vừa rời trạng thái đứng yên (READY) hoặc nhảy lùi nhẹ -> bắt đầu đo lại
                self.samples.clear()
                self.outliers.clear()
                self.valid = False
            elif self.valid:
                pred = self.x_m + self.v * (t - self.t_m)
                tol = max(6.0 * sc, 0.012 * self.v)
                if abs(x - pred) > tol:
                    self.outliers.append((t, x))
                    if len(self.outliers) >= 3:
                        self.samples = deque(self.outliers, maxlen=self.MAX_SAMPLES)
                        self.outliers = []
                        self.last_t = t
                        self._fit(sc)
                        return "refit"
                    return "outlier"
            self.outliers.clear()
        self.samples.append((t, x))
        self.last_t = t
        self._fit(sc)
        return "ok"

    def time_at(self, x: float) -> float:
        return self.t_m + (x - self.x_m) / self.v

    def x_at(self, t: float) -> float:
        return self.x_m + self.v * (t - self.t_m)


class AutoTuner:
    """Dò bù trễ tối ưu theo điểm đánh giá trung bình mỗi lượt (leo đồi có đảo chiều)."""

    def __init__(self):
        self.step = 3.0
        self.direction = -1.0
        self.prev_score: Optional[float] = None

    def propose(self, score: float) -> float:
        if score >= 2.85:
            self.step = max(0.5, self.step * 0.5)
            self.prev_score = score
            return 0.0
        if self.prev_score is not None and score < self.prev_score - 0.04:
            self.direction = -self.direction
            self.step = max(1.0, self.step * 0.6)
        self.prev_score = score
        return self.direction * self.step


class EngineSettings:
    def __init__(self):
        self.note_latency_ms = DEFAULT_LATENCY_MS
        self.space_latency_ms = DEFAULT_LATENCY_MS
        self.auto_tune = True
        self.limit_high_50pct = False


# ---------------- ENGINE ----------------
class SpeedRhythmEngine:
    def __init__(
        self,
        settings,
        stop_event: threading.Event,
        log: Callable[[str], None] = print,
        status: Optional[Callable[[str, str, str], None]] = None,
        debug_request: Optional[threading.Event] = None,
        debug_dir: Path = APP_DIR,
        is_paused: Optional[Callable[[], bool]] = None,
        get_viewport: Optional[Callable[[object], dict]] = None,
    ):
        self.cfg = settings
        self.stop_event = stop_event
        self.log = log
        self.status = status or (lambda *_a: None)
        self.debug_request = debug_request or threading.Event()
        self.debug_dir = debug_dir
        self.is_paused = is_paused or (lambda: False)
        self.get_viewport = get_viewport

        self.lock = threading.Lock()
        self.fit = LaserFit()
        self.tuner = AutoTuner()
        self.decider = BalancedRateDecider(HIGH_NOTE_WIN_RATE, 4)

        self.hwnd: Optional[int] = None
        self.widget: Optional[dict] = None
        self.targets: list[dict] = []
        self.turn_id = 0
        self.turn_count = 0
        self.notes_hit = 0
        self.should_fail = False
        self.decided = False
        self.logged_plan = False
        self.full_scans = 0
        self.last_lx: Optional[float] = None
        self.judge_counts = [0, 0, 0, 0]
        self.turn_press_log: list[str] = []

    # ---------- trạng thái lượt ----------
    def _clear_widget_locked(self) -> None:
        self.widget = None
        self.targets.clear()
        self.fit.reset()

    def _finish_turn_locked(self) -> None:
        total = sum(self.judge_counts)
        if total >= 6:
            score = (self.judge_counts[1] + 2 * self.judge_counts[2] + 3 * self.judge_counts[3]) / float(total)
            pct = [int(round(100.0 * c / total)) for c in self.judge_counts]
            msg = (
                f"   Đánh giá lượt: PERFECT {pct[3]}% | RẤT TỐT {pct[2]}% | TỐT {pct[1]}% | TRƯỢT {pct[0]}% "
                f"(điểm {score:.2f}/3) | Bù trễ {self.cfg.note_latency_ms:.1f}ms"
            )
            if self.cfg.auto_tune and not self.should_fail:
                delta = self.tuner.propose(score)
                if abs(delta) > 1e-6:
                    self.cfg.note_latency_ms = max(-5.0, min(45.0, self.cfg.note_latency_ms + delta))
                    self.cfg.space_latency_ms = max(-5.0, min(45.0, self.cfg.space_latency_ms + delta))
                    msg += f" -> Auto-Tune {delta:+.1f}ms = {self.cfg.note_latency_ms:.1f}ms"
            self.log(msg)
        self.judge_counts = [0, 0, 0, 0]

    def _start_new_turn_locked(self) -> None:
        self._finish_turn_locked()
        self.targets = []
        self.turn_id += 1
        self.fit.reset()
        self.should_fail = False
        self.decided = False
        self.logged_plan = False
        self.full_scans = 0

    def _ensure_space_target_locked(self) -> None:
        if self.widget is None:
            return
        if not any(t["kind"] == "space" for t in self.targets):
            self.targets.append({
                "kind": "space", "key": "space", "local_x": self.widget["space_local_x"],
                "hit": False, "locked": True, "is_rev": False,
            })
        self.targets.sort(key=lambda t: t["local_x"])

    def _merge_notes_locked(self, detected: list[dict], laser_lx: Optional[float]) -> None:
        sc = self.widget["scale"]
        merge_tol = max(7.0, 17.0 * sc)
        halo = 36.0 * sc
        for d in detected:
            matched = None
            for t in self.targets:
                if t["kind"] == "note" and abs(t["local_x"] - d["local_x"]) <= merge_tol:
                    matched = t
                    break
            clean = laser_lx is None or (d["local_x"] - laser_lx) >= halo
            if matched is None:
                if laser_lx is not None and d["local_x"] < laser_lx + 4.0 * sc:
                    continue
                self.targets.append({
                    "kind": "note", "local_x": d["local_x"], "lane": d["lane"], "key": d["key"],
                    "raw_key": d["raw_key"], "is_rev": d["is_rev"], "hit": False, "locked": False,
                    "votes": {d["key"]: 1}, "rev_votes": 1 if d["is_rev"] else 0, "scans": 1,
                })
            elif not matched["hit"] and not matched["locked"] and clean:
                matched["local_x"] = 0.6 * matched["local_x"] + 0.4 * d["local_x"]
                matched["votes"][d["key"]] = matched["votes"].get(d["key"], 0) + 1
                matched["key"] = max(matched["votes"], key=matched["votes"].get)
                matched["scans"] += 1
                if d["is_rev"]:
                    matched["rev_votes"] += 1
                matched["is_rev"] = matched["rev_votes"] * 2 >= matched["scans"]
                matched["raw_key"] = OPPOSITE_DIR[matched["key"]] if matched["is_rev"] else matched["key"]
                if matched["scans"] >= 3:
                    matched["locked"] = True
        self._ensure_space_target_locked()

        notes = [t for t in self.targets if t["kind"] == "note"]
        if not self.decided and len(notes) >= TARGET_NOTE_COUNT and self.cfg.limit_high_50pct:
            self.decided = True
            self.should_fail = not self.decider.next_decision()
        if notes and not self.logged_plan and laser_lx is not None and self.full_scans >= 2:
            self.logged_plan = True
            rev_cnt = sum(1 for n in notes if n.get("is_rev"))
            rev_tag = f" ({rev_cnt} ĐỎ)" if rev_cnt else ""
            fail_tag = " [GIẢ TRƯỢT 50%]" if self.should_fail else ""
            self.log(f"[LƯỢT #{self.turn_count + 1} | {len(notes)} NỐT{rev_tag}]{fail_tag} {format_note_sequence(notes)}")

    # ---------- luồng bấm phím ----------
    def _fire_loop(self) -> None:
        try:
            kernel32.SetThreadPriority(kernel32.GetCurrentThread(), 15)  # THREAD_PRIORITY_TIME_CRITICAL
        except Exception:
            pass
        held: dict[str, float] = {}

        def release_due(force: bool = False):
            if not held:
                return
            now_r = time.perf_counter()
            for k in list(held.keys()):
                if force or now_r >= held[k]:
                    _send_key_scancode(k, is_up=True)
                    del held[k]

        try:
            while not self.stop_event.is_set():
                release_due()
                hwnd = self.hwnd
                if not hwnd or user32.GetForegroundWindow() != hwnd or self.is_paused():
                    release_due(force=True)
                    self.stop_event.wait(0.02)
                    continue

                with self.lock:
                    widget = self.widget
                    ok = widget is not None and self.fit.valid and (time.perf_counter() - self.fit.last_t) < 0.15
                    target = None
                    if ok:
                        for t in self.targets:
                            if not t["hit"]:
                                target = t
                                break
                    if target is not None:
                        sc = widget["scale"]
                        turn_id = self.turn_id
                        fail = self.should_fail
                        x_t = target["local_x"]
                        if target["kind"] == "space":
                            lat = self.cfg.space_latency_ms / 1000.0
                            if fail:
                                x_t -= 42.0 * sc
                        else:
                            lat = self.cfg.note_latency_ms / 1000.0
                        t_hit = self.fit.time_at(x_t) - lat
                        v_now = self.fit.v

                if target is None:
                    self.stop_event.wait(0.001)
                    continue

                now = time.perf_counter()
                dt = t_hit - now
                if dt > 0.006:
                    self.stop_event.wait(min(0.003, dt - 0.005))
                    continue
                if dt < -LATE_WINDOW_SEC:
                    with self.lock:
                        if self.turn_id == turn_id:
                            target["hit"] = True
                    continue
                if dt > 0 and not precise_wait_until(t_hit, self.stop_event):
                    break

                with self.lock:
                    if self.widget is not widget or self.turn_id != turn_id or target["hit"]:
                        continue
                    target["hit"] = True
                    key = target["key"]
                    if target["kind"] == "note" and fail:
                        notes = [t for t in self.targets if t["kind"] == "note"]
                        if target in notes[-2:]:
                            key = OPPOSITE_DIR[key]

                if key in held:
                    _send_key_scancode(key, is_up=True)
                    del held[key]
                    self.stop_event.wait(0.004)
                with self.lock:
                    if (self.stop_event.is_set() or self.widget is not widget or self.turn_id != turn_id
                            or self.hwnd != hwnd or user32.GetForegroundWindow() != hwnd or self.is_paused()):
                        continue
                    _send_key_scancode(key, is_up=False)
                fired_at = time.perf_counter()
                held[key] = fired_at + (SPACE_HOLD_SEC if key == "space" else NOTE_HOLD_SEC)
                late_ms = (fired_at - t_hit) * 1000.0

                if target["kind"] == "space":
                    with self.lock:
                        self.turn_count += 1
                        n_done = self.turn_count
                    self.log(f" -> [SPACE] Lượt #{n_done} | v={v_now / max(0.35, sc):.0f}px/s | trễ bấm {late_ms:+.2f}ms")
                    self.status(
                        "Đang bám nhịp - Chế độ Perfect",
                        "#38bdf8",
                        f"Lượt: {n_done} | Nốt: {self.notes_hit} | Bù trễ: {self.cfg.note_latency_ms:.1f}ms",
                    )
                else:
                    self.notes_hit += 1
        except Exception as exc:
            self.log(f"[LỖI] Speed Rhythm khi gửi phím: {exc}")
            self.stop_event.set()
        finally:
            release_due(force=True)

    # ---------- luồng quét hình ----------
    def run(self) -> None:
        old_switch = sys.getswitchinterval()
        fire_thread = None
        timer_boosted = False
        try:
            sys.setswitchinterval(0.0005)
            try:
                timer_boosted = ctypes.windll.winmm.timeBeginPeriod(1) == 0
            except Exception:
                pass

            self.hwnd, title = find_fivem_window()
            if self.hwnd:
                self.log(f"[Speed Rhythm] Đã kết nối FiveM: {title} | Engine V3 (luồng bấm riêng + Auto-Tune)")
            else:
                self.log("[Speed Rhythm] Đang chờ cửa sổ FiveM.")
            self.status("Đang dò khung Speed Rhythm...", "#2ecc71", f"Bù trễ: {self.cfg.note_latency_ms:.1f}ms")

            fire_thread = threading.Thread(target=self._fire_loop, daemon=True)
            fire_thread.start()

            last_idle = 0.0
            last_full = 0.0
            last_judge = 0.0
            missing_since: Optional[float] = None
            viewport = None
            next_viewport_check = 0.0
            mss_factory = getattr(mss, "MSS", None) or mss.mss

            with mss_factory() as sct:
                while not self.stop_event.is_set():
                    now = time.perf_counter()
                    if now >= next_viewport_check:
                        if self.get_viewport is not None:
                            vp_d = self.get_viewport(sct)
                            hwnd = vp_d.get("hwnd")
                            rect = (vp_d["left"], vp_d["top"], vp_d["width"], vp_d["height"])
                        else:
                            hwnd = self.hwnd
                            if not hwnd or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                                hwnd, _ = find_fivem_window()
                            rect = get_game_rect(hwnd)
                        current = (hwnd, *rect)
                        if viewport != current:
                            with self.lock:
                                self._clear_widget_locked()
                                self.hwnd = hwnd
                            viewport = current
                        next_viewport_check = now + (0.045 if hwnd else 0.45)
                    _, gx, gy, gw, gh = viewport

                    if self.debug_request.is_set():
                        self.debug_request.clear()
                        dbg = grab_bgr(sct, {"left": gx, "top": gy, "width": gw, "height": gh})
                        if dbg is not None:
                            dbg_c = np.ascontiguousarray(dbg)
                            w_dbg = self.widget or locate_speed_rhythm_bar(dbg_c, gx, gy)
                            out_p = save_debug_snapshot(dbg_c, w_dbg, self.debug_dir)
                            self.log(f"[DEBUG] Đã lưu {out_p} (+ speed_rhythm_annotated.png)")

                    if self.is_paused() or not self.hwnd or user32.GetForegroundWindow() != self.hwnd:
                        if self.widget is not None:
                            with self.lock:
                                self._clear_widget_locked()
                        self.status("Đang chờ FiveM ở cửa sổ hiện tại…", "#fbbf24", "")
                        self.stop_event.wait(0.05)
                        continue

                    # ===== PHA 1: TÌM KHUNG =====
                    if self.widget is None:
                        if now - last_idle < 0.07:
                            self.stop_event.wait(0.07 - (now - last_idle))
                            continue
                        last_idle = now
                        strip_top = int(gh * 0.70)
                        search_strip = grab_bgr(sct, {"left": gx, "top": gy + strip_top, "width": gw, "height": gh - strip_top})
                        w = _locate_speed_rhythm_bar_in_strip(search_strip, (gx, gy, gw, gh)) if search_strip is not None else None
                        if w is not None:
                            with self.lock:
                                self.widget = w
                                self.targets = []
                                self.fit.reset()
                                self.turn_id += 1
                                self.full_scans = 0
                                self.logged_plan = False
                                self.decided = False
                                self.should_fail = False
                                self.last_lx = None
                                self.judge_counts = [0, 0, 0, 0]
                            missing_since = None
                            self.log(
                                f"[OK] Đã khóa khung Speed Rhythm {w['box_w']}x{w['box_h']} | "
                                f"Vạch SPACE X={w['space_target_x']:.0f} (tỉ lệ {w['scale']:.2f}x)"
                            )
                            self.status("Đã khóa Speed Rhythm", "#38bdf8", f"Bù trễ: {self.cfg.note_latency_ms:.1f}ms")
                        continue

                    # ===== PHA 2: ĐO LASER + ĐỌC NỐT =====
                    w = self.widget
                    sc = w["scale"]
                    lx_prev = self.last_lx
                    need_full = (self.full_scans < 3 or now - last_full >= 0.040) and (
                        lx_prev is None or lx_prev < w["hz_local_left"] - 15.0 * sc
                    )
                    if need_full:
                        reg = {"left": w["box_left"], "top": w["box_top"], "width": w["box_w"], "height": w["box_h"]}
                        img_top = 0
                    else:
                        reg = {
                            "left": w["box_left"], "top": w["box_top"] + w["band_local_top"],
                            "width": w["box_w"], "height": w["band_h"],
                        }
                        img_top = w["band_local_top"]

                    t0 = time.perf_counter()
                    img = grab_bgr(sct, reg)
                    t1 = time.perf_counter()
                    if img is None:
                        self.stop_event.wait(0.002)
                        continue
                    ts = 0.5 * (t0 + t1)

                    if not is_bar_still_present(img):
                        if missing_since is None:
                            missing_since = t1
                        elif t1 - missing_since > 0.85:
                            with self.lock:
                                self._finish_turn_locked()
                                self._clear_widget_locked()
                            self.log("[*] Hết bài nhảy -> chờ khung Speed Rhythm tiếp theo...")
                            self.status("Đang dò khung Speed Rhythm...", "#2ecc71", f"Bù trễ: {self.cfg.note_latency_ms:.1f}ms")
                        self.stop_event.wait(0.01)
                        continue
                    missing_since = None

                    lx = detect_laser_local_x(img, w, img_top)

                    with self.lock:
                        if lx is not None:
                            if self.last_lx is not None and lx < self.last_lx - max(40.0, 90.0 * sc):
                                self._start_new_turn_locked()
                            self.last_lx = lx
                            self.fit.add(ts, lx, sc)
                            late_tol = 30.0 * sc
                            for t in self.targets:
                                if not t["hit"] and lx > t["local_x"] + late_tol:
                                    t["hit"] = True

                    if need_full:
                        last_full = t1
                        detected = detect_active_notes(img, w, lx)
                        with self.lock:
                            space_hit = any(t["kind"] == "space" and t["hit"] for t in self.targets)
                            if space_hit and len(detected) >= 2 and (lx is None or lx < w["box_w"] * 0.38):
                                self._start_new_turn_locked()
                            self.full_scans += 1
                            self._merge_notes_locked(detected, lx)

                    if t1 - last_judge >= 0.030:
                        last_judge = t1
                        jimg = grab_bgr(sct, judge_region(w["game_rect"]))
                        j = classify_judgment(jimg)
                        if j is not None:
                            with self.lock:
                                self.judge_counts[j] += 1
        finally:
            self.stop_event.set()
            try:
                if fire_thread is not None and fire_thread.ident is not None:
                    fire_thread.join()
                    release_all_dance_keys()
            finally:
                sys.setswitchinterval(old_switch)
                if timer_boosted:
                    ctypes.windll.winmm.timeEndPeriod(1)


# ---------------- CHẠY ĐỘC LẬP ----------------
VK_F3, VK_F4, VK_F6, VK_F9, VK_OEM_4, VK_OEM_6, VK_END = 0x72, 0x73, 0x75, 0x78, 0xDB, 0xDD, 0x23


def main():
    settings = EngineSettings()
    debug_req = threading.Event()
    state = {"engine_stop": None, "thread": None}

    def start():
        ev = threading.Event()
        eng = SpeedRhythmEngine(settings, ev, print, None, debug_req, APP_DIR)
        th = threading.Thread(target=eng.run, daemon=True)
        state["engine_stop"], state["thread"] = ev, th
        th.start()

    def stop():
        if state["engine_stop"] is not None:
            state["engine_stop"].set()
            state["thread"].join(timeout=1.5)
        state["engine_stop"] = state["thread"] = None
        release_all_dance_keys()

    print("=" * 74)
    print("   FIVEM AUTO SPEED RHYTHM PRO V3 - TIME-SCHEDULED PERFECT ENGINE")
    print("=" * 74)
    print(f"-> Quyền Administrator : {'CÓ' if is_admin() else 'KHÔNG (nên chạy Admin)'}")
    print(f"-> Bù trễ mặc định     : {settings.note_latency_ms:.1f}ms | Auto-Tune: BẬT")
    print("-> Phím nóng           : F3 Bật/Tắt | F4 50% | F6 Auto-Tune | [ / ] bù trễ ±1ms | F9 Debug | END\n")

    prev = {k: False for k in (VK_F3, VK_F4, VK_F6, VK_F9, VK_OEM_4, VK_OEM_6)}
    try:
        while True:
            if user32.GetAsyncKeyState(VK_END) & 0x8000:
                print("\n[!] Thoát.")
                break
            for vk in prev:
                down = bool(user32.GetAsyncKeyState(vk) & 0x8000)
                if down and not prev[vk]:
                    if vk == VK_F3:
                        if state["thread"] is None:
                            print("\n[+] SPEED RHYTHM PRO V3: ĐÃ BẬT")
                            start()
                        else:
                            stop()
                            print("\n[-] SPEED RHYTHM PRO V3: ĐÃ TẮT")
                    elif vk == VK_F4:
                        settings.limit_high_50pct = not settings.limit_high_50pct
                        print(f"\n[!] Giới hạn 50%: {'BẬT' if settings.limit_high_50pct else 'TẮT'}")
                    elif vk == VK_F6:
                        settings.auto_tune = not settings.auto_tune
                        print(f"\n[!] Auto-Tune Perfect: {'BẬT' if settings.auto_tune else 'TẮT'}")
                    elif vk in (VK_OEM_4, VK_OEM_6):
                        d = -1.0 if vk == VK_OEM_4 else 1.0
                        settings.note_latency_ms = max(-5.0, min(45.0, settings.note_latency_ms + d))
                        settings.space_latency_ms = max(-5.0, min(45.0, settings.space_latency_ms + d))
                        print(f"\n[~] Bù trễ: {settings.note_latency_ms:.1f}ms (tăng = bấm sớm hơn)")
                    elif vk == VK_F9:
                        debug_req.set()
                        if state["thread"] is None:
                            print("\n[DEBUG] Hãy bật F3 trước khi chụp.")
                prev[vk] = down
            if state["thread"] is not None and not state["thread"].is_alive():
                state["engine_stop"] = state["thread"] = None
            time.sleep(0.015)
    finally:
        stop()


if __name__ == "__main__":
    main()
