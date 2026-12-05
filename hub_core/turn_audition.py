"""Audition V3 turn worker (ported 1:1 from audition/audition_3.py)."""
from __future__ import annotations

import base64
import ctypes
import os
import random
import threading
import time
import zlib
from pathlib import Path
from typing import Callable, Optional

import cv2
import numpy as np
import pydirectinput

from .win32_utils import (
    BaseTurnWorker,
    create_mss,
    force_activate_window,
    grab_bgr,
    resolve_fivem_viewport,
    user32,
)

pydirectinput.FAILSAFE = False
pydirectinput.PAUSE = 0.0

FIRST_PLAY_DELAY_SEC = 0.22
ROUND_SETTLE_SEC = 0.045
ARROW_HOLD_SEC = 0.030
ARROW_GAP_SEC = 0.028
SPACE_HOLD_SEC = 0.032
TARGET_KEY_COUNT = 12
HIGH_KEY_WIN_RATE = 0.50

_SPACE_ZLIB_B64 = (
    "eNo1k8+LHUUQx/8FQTS+N9M9013VVdU/ZuZld+NND55ED0pIxIsHPYhG0GhAPOSkIoRcFBIFz7kp"
    "OayRkIOQTYiioAiiuIuevAgiBNxk3+6+N8+e9zYFfamZT32ru75ViRuCmGl5iIIXCbHpQiK2Afwy"
    "maMzthMr9YbzMuRYZDjMnLMEHByw+AStkYEZPlXrBOKSgOMsw4KYKNWccp4hcawbH4wTBhGxnW8B"
    "umXBHIQUkksQospl6ogKc+0EG2BgktB1jmxXaTwRiweIOO8qMklxdOtjojXb5cIEJk6YdUDGJOw5"
    "od3go4gTx4m6xkzGqubgH4U6Pda4Jilr7ERKtparjnWs9JGGsCNvqK5J/dPvHnxmN/vp/cUZZz/e"
    "m56r/Oi9+eGif/7FftbPrxwR0tYxRd+4cGl3WxOUX9z/4PWDvzn8O59dVend/i4U3p3u9yoNwxAG"
    "JLRCOthWfbKYnsaqur5/4ZXDv9Rr853ZrC53/rscGojP7fXKuNUoxCsMA0rgf+93Fy/Blf3ZdHFy"
    "dGP6/s/3LsPd/g2FZE/1075/5wGyFiMGb/P4StiZbpvNg4sV4Ojw3sF8/4/it8Vbil18tj9U5FZE"
    "vr5p173fWCfD47M/XtXn/zwLcuzVHz7vTnz1zZNvb28qLvHpm9cKbZ1b3oYoQxpcGc9t/XLn2uOj"
    "D78/Uxr/6e2PCrr03ZvVy9/e2vr6qWe+3Prp1/OISzc6K3CcLZHJL21jEdXDAhP7kEmoDBxLpIKu"
    "qCwsPpJWCKIVW4AXtICGKiaxIeMJSpV9LLU+rg0ECK7VZqXhsOY6EaADilGgxYItUENOgrbZQ9kU"
    "a+hMHFcSh1emjIyy0a11mWJjdNVky8XCjhsdfKiLSI7r3HXIY6iXS5Mba54Ayz6L5F3AhDUQwrB0"
    "lMWwBYOc/+Jcl1aNIcIL/wM5SOSK"
)
_ARROW_DOWN_ZLIB_B64 = "eNpjYACB/0DAgAQGEf8/Eh9IwBgg6j8UQPn/EeR/hBQDGhdZAMk2FBegcTHdxwDnAgBJwX6C"


def _decode_raw_gray(b64_str: str, shape: tuple[int, int]) -> np.ndarray:
    raw = zlib.decompress(base64.b64decode(b64_str))
    return np.frombuffer(raw, dtype=np.uint8).reshape(shape).copy()


SPACE_TMPL = _decode_raw_gray(_SPACE_ZLIB_B64, (18, 51))
_DOWN_RAW = cv2.resize(_decode_raw_gray(_ARROW_DOWN_ZLIB_B64, (20, 16)), (20, 20), interpolation=cv2.INTER_AREA)

ARROW_TEMPLATES = {
    "down": _DOWN_RAW,
    "up": cv2.rotate(_DOWN_RAW, cv2.ROTATE_180),
    "right": cv2.rotate(_DOWN_RAW, cv2.ROTATE_90_COUNTERCLOCKWISE),
    "left": cv2.rotate(_DOWN_RAW, cv2.ROTATE_90_CLOCKWISE),
}

ARROW_SYMBOLS = {"up": "↑", "down": "↓", "left": "←", "right": "→"}
OPPOSITE_DIR = {"up": "down", "down": "up", "left": "right", "right": "left"}

SCALES = [0.48, 0.53, 0.60, 0.67, 0.75, 0.85, 0.93, 1.00, 1.08, 1.17, 1.25, 1.33, 1.50, 1.67, 1.85, 2.00]
_SCALED_SPACE_TMPLS = [
    (
        sc,
        cv2.resize(
            SPACE_TMPL,
            (max(12, int(round(SPACE_TMPL.shape[1] * sc))), max(5, int(round(SPACE_TMPL.shape[0] * sc)))),
            interpolation=cv2.INTER_AREA if sc <= 1.0 else cv2.INTER_LINEAR,
        ),
    )
    for sc in SCALES
]

_BALL_KERNEL_CACHE: dict[int, np.ndarray] = {}


def get_ball_kernel(r_outer: int) -> np.ndarray:
    r_outer = max(4, int(r_outer))
    if r_outer in _BALL_KERNEL_CACHE:
        return _BALL_KERNEL_CACHE[r_outer]

    sz = r_outer * 2 + 3
    yy, xx = np.ogrid[:sz, :sz]
    c = sz // 2
    dist = np.hypot(xx - c, yy - c)

    k = np.zeros((sz, sz), dtype=np.float32)
    k[dist <= r_outer * 0.33] = 2.2
    k[(dist >= r_outer * 0.44) & (dist <= r_outer * 0.78)] = -1.6
    k[(dist >= r_outer * 0.85) & (dist <= r_outer * 1.08)] = 1.2
    k -= k.mean()

    _BALL_KERNEL_CACHE[r_outer] = k
    return k


class BalancedRateDecider:
    def __init__(self, win_rate: float = 0.50, deck_size: int = 4):
        self.win_rate = max(0.0, min(1.0, win_rate))
        self.deck_size = max(2, deck_size)
        self._deck: list[bool] = []
        self.total_12 = 0
        self.wins_12 = 0

    def next_decision(self) -> bool:
        if not self._deck:
            wins = int(round(self.deck_size * self.win_rate))
            self._deck = [True] * wins + [False] * (self.deck_size - wins)
            random.shuffle(self._deck)
        decision = self._deck.pop()
        self.total_12 += 1
        if decision:
            self.wins_12 += 1
        return decision


# ── Hardware SendInput (simultaneous Virtual-Key + ScanCode + ExtendedKey for Arrow/Space) ──
_ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("union", _INPUT_UNION)]


# (wVk, wScan, is_extended)
_DANCE_KEY_MAP = {
    "up": (0x26, 0x48, True),
    "down": (0x28, 0x50, True),
    "left": (0x25, 0x4B, True),
    "right": (0x27, 0x4D, True),
    "space": (0x20, 0x39, False),
}


def _send_dance_key(key_name: str, is_up: bool = False) -> None:
    info = _DANCE_KEY_MAP.get(key_name)
    if info is None:
        if is_up:
            pydirectinput.keyUp(key_name, _pause=False)
        else:
            pydirectinput.keyDown(key_name, _pause=False)
        return
    vk, scan, ext = info
    flags = (0x0001 if ext else 0) | (0x0002 if is_up else 0)
    inp = _INPUT(type=1)
    inp.union.ki = _KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))


def release_all_dance_keys() -> None:
    for k in ("up", "down", "left", "right", "space"):
        try:
            _send_dance_key(k, is_up=True)
        except Exception:
            pass


def tap_key(key_name: str, hold: float = ARROW_HOLD_SEC, hwnd: Optional[int] = None) -> None:
    if hwnd and user32.GetForegroundWindow() != hwnd:
        force_activate_window(hwnd, wait_sec=0.015)
    _send_dance_key(key_name, is_up=False)
    time.sleep(hold)
    _send_dance_key(key_name, is_up=True)


def locate_audition_widget(gray_roi: np.ndarray, roi_left: int, roi_top: int, expected_scale: float = 1.0):
    rh, rw = gray_roi.shape[:2]
    best_score = -1.0
    best_info = None

    # Chỉ dò các tỷ lệ hợp lý quanh độ phân giải thực của FiveM (loại bỏ hoàn toàn bắt nhầm icon nhỏ 0.48x ở minimap/menu!)
    min_sc = max(0.46, expected_scale * 0.72)
    max_sc = min(2.10, expected_scale * 1.35)
    candidates = [item for item in _SCALED_SPACE_TMPLS if min_sc <= item[0] <= max_sc] or _SCALED_SPACE_TMPLS
    ordered = sorted(candidates, key=lambda item: abs(item[0] - expected_scale))

    for sc, tmpl in ordered:
        th, tw = tmpl.shape[:2]
        if rh < th + 12 or rw < tw + 12:
            continue
        res = cv2.matchTemplate(gray_roi, tmpl, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        if max_val > best_score:
            best_score = float(max_val)
            best_info = (sc, max_loc[0], max_loc[1], tw, th)
            if best_score >= 0.84:
                break

    if best_info is None or best_score < 0.72:
        return None

    sc, lx, ly, tw, th = best_info
    local_target_x = int(round(lx + 25.0 * sc))
    local_track_y = int(round(ly - 13.5 * sc))
    local_space_y = int(round(ly + 9.0 * sc))

    if local_track_y < int(10 * sc) or local_target_x < 6 or local_target_x >= rw - 6:
        return None

    y1 = max(0, local_track_y - max(4, int(8 * sc)))
    y2 = min(rh, local_track_y + max(5, int(9 * sc)))
    x1 = max(0, local_target_x - max(4, int(6 * sc)))
    x2 = min(rw, local_target_x + max(5, int(7 * sc)))
    spike_patch = gray_roi[y1:y2, x1:x2]
    if spike_patch.size == 0 or spike_patch.max() < 135:
        return None

    return {
        "scale": sc,
        "target_x": roi_left + local_target_x,
        "track_y": roi_top + local_track_y,
        "space_y": roi_top + local_space_y,
        "score": best_score,
    }


def refresh_target_x(sct, widget: dict, scan_left: int, scan_right: int) -> bool:
    """
    Cập nhật lại tọa độ X/Y chính xác của chữ SPACE (kể cả khi thanh Audition vừa trượt hiệu ứng lên)
    và trả về True nếu thanh Audition thực sự đang hiển thị, False nếu đã biến mất / bắt nhầm.
    """
    sc = widget["scale"]
    tmpl = cv2.resize(
        SPACE_TMPL,
        (max(12, int(round(SPACE_TMPL.shape[1] * sc))), max(5, int(round(SPACE_TMPL.shape[0] * sc)))),
        interpolation=cv2.INTER_AREA if sc <= 1.0 else cv2.INTER_LINEAR,
    )
    th, tw = tmpl.shape[:2]
    top = max(0, widget["space_y"] - max(20, int(42 * sc)))
    height = max(th + 24, int(84 * sc))
    reg = {"left": scan_left, "top": top, "width": max(tw + 16, scan_right - scan_left), "height": height}
    bgr = grab_bgr(sct, reg)
    if bgr is None:
        return False
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    if gray.shape[0] < th or gray.shape[1] < tw:
        return False
    res = cv2.matchTemplate(gray, tmpl, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(res)
    if max_val >= 0.70:
        widget["target_x"] = scan_left + int(round(max_loc[0] + 25.0 * sc))
        widget["track_y"] = top + int(round(max_loc[1] - 13.5 * sc))
        widget["space_y"] = top + int(round(max_loc[1] + 9.0 * sc))
        return True
    return False


def classify_single_arrow(binary_crop: np.ndarray):
    h, w = binary_crop.shape[:2]
    if h < 5 or w < 5:
        return None, 0.0

    resized = cv2.resize(binary_crop, (20, 20), interpolation=cv2.INTER_AREA)
    scores = {
        k: float(cv2.matchTemplate(resized, tmpl, cv2.TM_CCOEFF_NORMED)[0, 0])
        for k, tmpl in ARROW_TEMPLATES.items()
    }
    best_dir = max(scores, key=scores.get)
    best_score = scores[best_dir]
    if best_score < 0.56:
        return None, best_score

    top_mass = int((binary_crop[: h // 2, :] > 0).sum())
    bot_mass = int((binary_crop[h - h // 2 :, :] > 0).sum())
    left_mass = int((binary_crop[:, : w // 2] > 0).sum())
    right_mass = int((binary_crop[:, w - w // 2 :] > 0).sum())

    if best_dir == "down" and bot_mass < top_mass:
        return None, best_score
    if best_dir == "up" and top_mass < bot_mass:
        return None, best_score
    if best_dir == "right" and right_mass < left_mass:
        return None, best_score
    if best_dir == "left" and left_mass < right_mass:
        return None, best_score

    return best_dir, best_score


def detect_arrows_with_red_reverse(arrow_bgr: np.ndarray, scale: float = 1.0):
    if arrow_bgr is None or arrow_bgr.size == 0:
        return [], [], None

    gray = cv2.cvtColor(arrow_bgr, cv2.COLOR_BGR2GRAY)
    b = arrow_bgr[:, :, 0].astype(np.int16)
    g = arrow_bgr[:, :, 1].astype(np.int16)
    r = arrow_bgr[:, :, 2].astype(np.int16)
    cmax = np.maximum(np.maximum(r, g), b)
    cmin = np.minimum(np.minimum(r, g), b)

    bright_white = ((gray > 170) & ((cmax - cmin) < 72)).astype(np.uint8) * 255

    min_dim = max(5, int(round(10 * scale)))
    max_dim = max(20, int(round(36 * scale)))
    min_area = max(12, int(round(40 * (scale ** 2))))
    max_area = max(200, int(round(560 * (scale ** 2))))

    num_labels, _, stats, _ = cv2.connectedComponentsWithStats(bright_white)
    detected = []

    for i in range(1, num_labels):
        x, y, w, h, area = stats[i]
        if not (min_dim <= w <= max_dim and min_dim <= h <= max_dim):
            continue
        if not (min_area <= area <= max_area):
            continue
        aspect = w / max(1.0, float(h))
        if not (0.56 <= aspect <= 1.78):
            continue

        pad = max(3, min(w, h) // 3)
        x1, y1 = max(0, x - pad), max(0, y - pad)
        x2, y2 = min(gray.shape[1], x + w + pad), min(gray.shape[0], y + h + pad)
        patch_fg = bright_white[y1:y2, x1:x2] > 0
        bg_gray = gray[y1:y2, x1:x2][~patch_fg]
        fg_gray = gray[y1:y2, x1:x2][patch_fg]
        if bg_gray.size == 0 or fg_gray.size == 0:
            continue

        bg_med = float(np.median(bg_gray))
        fg_med = float(np.median(fg_gray))
        if bg_med > 138.0 or (fg_med - bg_med) < 75.0:
            continue
        if float((bg_gray < min(145.0, fg_med - 65.0)).mean()) < 0.65:
            continue

        raw_dir, _ = classify_single_arrow(bright_white[y : y + h, x : x + w])
        if raw_dir is None:
            continue

        bg_r = r[y1:y2, x1:x2][~patch_fg]
        bg_g = g[y1:y2, x1:x2][~patch_fg]
        bg_b = b[y1:y2, x1:x2][~patch_fg]
        r_med = float(np.median(bg_r))
        rg_med = float(np.median(bg_r - bg_g))
        rb_med = float(np.median(bg_r - bg_b))

        is_red = (r_med >= 95.0) and (rg_med >= 45.0) and (rb_med >= 38.0)
        final_dir = OPPOSITE_DIR[raw_dir] if is_red else raw_dir

        detected.append((x + w * 0.5, y + h * 0.5, raw_dir, final_dir, is_red))

    if not detected:
        return [], [], None

    detected.sort(key=lambda item: item[1])
    rows = []
    row_tol = max(10.0, 22.0 * scale)
    for item in detected:
        cy = item[1]
        if not rows or abs(cy - rows[-1]["mean_y"]) > row_tol:
            rows.append({"mean_y": cy, "items": [item]})
        else:
            rows[-1]["items"].append(item)
            rows[-1]["mean_y"] = sum(it[1] for it in rows[-1]["items"]) / len(rows[-1]["items"])

    press_keys = []
    details = []
    all_xs = []
    for row in rows:
        row["items"].sort(key=lambda item: item[0])
        for cx, _, raw_dir, final_dir, is_red in row["items"]:
            press_keys.append(final_dir)
            details.append((raw_dir, final_dir, is_red))
            all_xs.append(cx)

    center_x = 0.5 * (min(all_xs) + max(all_xs))
    return press_keys, details, center_x


def detect_ball_x_in_strip(strip_bgr: np.ndarray, scale: float = 1.0):
    if strip_bgr is None or strip_bgr.size == 0:
        return None, 0.0

    gray = cv2.cvtColor(strip_bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
    r_outer = max(4, int(round(11.0 * scale)))
    kernel = get_ball_kernel(r_outer)
    kh, kw = kernel.shape[:2]
    if gray.shape[0] < kh or gray.shape[1] < kw:
        return None, 0.0

    mid_y = gray.shape[0] // 2
    y1 = max(0, mid_y - 2)
    y2 = min(gray.shape[0], mid_y + 3)

    filtered = cv2.filter2D(gray, cv2.CV_32F, kernel)
    band = filtered[y1:y2, :]
    margin = r_outer
    if band.shape[1] <= 2 * margin:
        return None, 0.0
    valid = band[:, margin:-margin]
    max_val = float(valid.max())

    area_factor = (r_outer / 11.0) ** 2
    if max_val < 11500.0 * area_factor:
        return None, max_val

    _, best_col = np.unravel_index(int(np.argmax(valid)), valid.shape)
    return margin + int(best_col), max_val


def format_arrow_details(details) -> str:
    parts = []
    for raw_d, final_d, is_red in details:
        if is_red:
            parts.append(f"[ĐỎ:{ARROW_SYMBOLS[raw_d]}->{ARROW_SYMBOLS[final_d]}]")
        else:
            parts.append(ARROW_SYMBOLS[final_d])
    return " ".join(parts)


def build_human_fail_arrows(seq):
    n = len(seq)
    cutoff = random.randint(max(1, n - 4), max(1, n - 2))
    human_seq = list(seq[:cutoff])
    human_seq.append(OPPOSITE_DIR[seq[min(cutoff, n - 1)]])
    return human_seq


class AuditionTurnWorker(BaseTurnWorker):
    def __init__(
        self,
        on_log: Callable[[str], None],
        on_status: Callable[[str, str, str], None],
    ):
        super().__init__(on_log, on_status)
        self.space_lead_px = 3.0
        self.limit_12key_50pct = False
        self.debug_request = threading.Event()
        self.route_count = 0
        self.debug_dir = Path(__file__).resolve().parent.parent / "audition"

    def request_debug_capture(self) -> None:
        self.debug_request.set()

    def _press_arrow_list(self, arrows: list[str], hwnd: Optional[int] = None) -> bool:
        if hwnd and user32.GetForegroundWindow() != hwnd:
            force_activate_window(hwnd, wait_sec=0.02)
        hold = 0.022 if len(arrows) >= 9 else ARROW_HOLD_SEC
        gap = 0.020 if len(arrows) >= 9 else ARROW_GAP_SEC

        for idx, key_name in enumerate(arrows):
            if self.stop_event.is_set():
                return False
            tap_key(key_name, hold=hold)
            if idx + 1 < len(arrows):
                time.sleep(gap)
        return True

    def _cleanup(self) -> None:
        release_all_dance_keys()

    def _run(self) -> None:
        with create_mss() as sct:
            vp0 = resolve_fivem_viewport(sct)
            hwnd = vp0["hwnd"]
            decider_12 = BalancedRateDecider(win_rate=HIGH_KEY_WIN_RATE, deck_size=4)

            if hwnd:
                self.on_log(
                    f"[Audition] Đã kết nối FiveM ({vp0['title']}) | Màn {vp0['mon_idx']} {vp0['width']}x{vp0['height']}"
                )
                force_activate_window(hwnd, wait_sec=0.02)
            else:
                self.on_log(f"[Audition] Chưa thấy FiveM -> tự quét Màn {vp0['mon_idx']} ({vp0['width']}x{vp0['height']}).")

            self.on_status("Đang dò khung Audition...", "#2ecc71", f"Route: {self.route_count} | Space sớm: {self.space_lead_px:+.1f}px")

            widget = None
            widget_locked_at = 0.0
            last_widget_verify = 0.0
            verify_fail_streak = 0
            ui_center_x = None
            is_first_route_of_session = True
            first_route_ball_start_x = None
            first_route_moving_since = None

            waiting_next_route = False
            arrows_done_this_route = False
            should_fail_this_route = False
            fail_space_offset_px = 0.0
            pending_seq = None
            route_ready_after = 0.0
            space_pressed_at = 0.0
            last_idle_scan = 0.0

            prev_ball_x = None
            prev_ball_t = 0.0
            ball_vel = 0.0

            while not self.stop_event.is_set():
                vp = resolve_fivem_viewport(sct)
                hwnd = vp["hwnd"]
                gx, gy, gw, gh = vp["left"], vp["top"], vp["width"], vp["height"]
                exp_sc = vp["ui_scale"]

                if self.debug_request.is_set():
                    self.debug_request.clear()
                    dbg = grab_bgr(sct, {"left": gx, "top": gy, "width": gw, "height": gh})
                    if dbg is not None:
                        out_path = self.debug_dir / "audition_debug.png"
                        os.makedirs(self.debug_dir, exist_ok=True)
                        cv2.imwrite(str(out_path), dbg)
                        self.on_log(f"[DEBUG] Đã lưu {out_path.name} ({dbg.shape[1]}x{dbg.shape[0]})")

                now = time.time()

                # PHA 1: Dò tìm khung Audition ở vùng giữa-dưới màn hình (không quét nhầm minimap/chat ở góc!)
                if widget is None:
                    if now - last_idle_scan < 0.08:
                        time.sleep(0.015)
                        continue
                    last_idle_scan = now

                    sub_reg = {
                        "left": gx + int(gw * 0.22),
                        "top": gy + int(gh * 0.48),
                        "width": int(gw * 0.56),
                        "height": int(gh * 0.50),
                    }
                    bgr = grab_bgr(sct, sub_reg)
                    if bgr is not None:
                        widget = locate_audition_widget(
                            cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY), sub_reg["left"], sub_reg["top"], exp_sc
                        )

                    if widget is not None:
                        # Đợi ngắn 120ms cho hiệu ứng trượt mở bảng Audition đứng yên hẳn rồi canh lại tâm X/Y chuẩn xác!
                        time.sleep(0.12)
                        sc = widget["scale"]
                        s_left = max(gx, widget["target_x"] - int(180 * sc))
                        s_right = min(gx + gw, widget["target_x"] + int(140 * sc))
                        if not refresh_target_x(sct, widget, s_left, s_right):
                            # Nếu chỉ là khung hình lướt qua tạm thời -> hủy khóa để dò tiếp, không bị kẹt!
                            widget = None
                            continue

                        if hwnd and user32.GetForegroundWindow() != hwnd:
                            force_activate_window(hwnd, wait_sec=0.02)

                        widget_locked_at = time.time()
                        last_widget_verify = widget_locked_at
                        verify_fail_streak = 0
                        ui_center_x = int(round(widget["target_x"] - 43.5 * sc))
                        is_first_route_of_session = True
                        first_route_ball_start_x = None
                        first_route_moving_since = None
                        waiting_next_route = False
                        arrows_done_this_route = False
                        should_fail_this_route = False
                        pending_seq = None
                        route_ready_after = widget_locked_at + FIRST_PLAY_DELAY_SEC
                        prev_ball_x = None
                        ball_vel = 0.0
                        self.on_log(
                            f"[OK] Đã khóa khung Audition | Đích X={widget['target_x']}, "
                            f"Y={widget['track_y']} (tỉ lệ {sc:.2f}x)"
                        )
                        self.on_status(
                            "Đã khóa khung Audition - Đang nhảy!",
                            "#2ecc71",
                            f"Route: {self.route_count} | Tỉ lệ: {sc:.2f}x | Space sớm: {self.space_lead_px:+.1f}px",
                        )
                    continue

                # PHA 2: Theo dõi thanh nhịp & xử lý mũi tên (có Watchdog tự hồi phục chống kẹt 100%)
                sc = widget["scale"]
                center_ref = ui_center_x if ui_center_x is not None else int(round(widget["target_x"] - 43.5 * sc))

                strip_left = max(gx, min(widget["target_x"] - int(235 * sc), center_ref - int(175 * sc)))
                strip_right = min(gx + gw, max(widget["target_x"] + int(125 * sc), center_ref + int(175 * sc)))

                # Watchdog định kỳ mỗi 0.55s: vừa tự nắn lại tọa độ Y nếu UI dịch chuyển, vừa phát hiện hết bài ngay lập tức!
                if now - last_widget_verify >= 0.55:
                    last_widget_verify = now
                    if refresh_target_x(sct, widget, strip_left, strip_right):
                        verify_fail_streak = 0
                    else:
                        verify_fail_streak += 1
                        if verify_fail_streak >= 2:
                            self.on_log("[*] Khung Audition đã đóng / hết bài -> Tự động chờ bài mới...")
                            self.on_status(
                                "Đang dò khung Audition...",
                                "#2ecc71",
                                f"Route: {self.route_count} | Space sớm: {self.space_lead_px:+.1f}px",
                            )
                            widget = None
                            waiting_next_route = False
                            arrows_done_this_route = False
                            is_first_route_of_session = True
                            continue

                r_outer = max(4, int(round(11.0 * sc)))
                strip_half_h = r_outer + 3

                track_reg = {
                    "left": strip_left,
                    "top": max(gy, widget["track_y"] - strip_half_h),
                    "width": max(40, strip_right - strip_left),
                    "height": strip_half_h * 2 + 1,
                }

                strip_bgr = grab_bgr(sct, track_reg)
                local_bx, _ = detect_ball_x_in_strip(strip_bgr, sc)
                ball_x = (strip_left + local_bx) if local_bx is not None else None

                if ball_x is not None:
                    if prev_ball_x is not None and (now - prev_ball_t) > 0.0005:
                        dx = ball_x - prev_ball_x
                        dt = now - prev_ball_t
                        if 0 <= dx <= max(8, int(45 * sc)) and dt < 0.15:
                            inst_vel = dx / dt
                            ball_vel = inst_vel if ball_vel <= 0 else (0.7 * ball_vel + 0.3 * inst_vel)
                    prev_ball_x = ball_x
                    prev_ball_t = now
                else:
                    prev_ball_x = None

                # Chuyển giao sang route mới (có cơ chế tự mở khóa nếu quá 2.8s mà đã sang bài/lượt mới)
                if waiting_next_route:
                    if now - space_pressed_at < 0.18:
                        time.sleep(0.004)
                        continue

                    if (ball_x is not None and ball_x < widget["target_x"] - int(40 * sc)) or (now - space_pressed_at > 2.8):
                        refresh_target_x(sct, widget, strip_left, strip_right)
                        waiting_next_route = False
                        arrows_done_this_route = False
                        should_fail_this_route = False
                        pending_seq = None
                        route_ready_after = time.time() + ROUND_SETTLE_SEC
                        ball_vel = 0.0
                    else:
                        time.sleep(0.004)
                        continue

                # Kiểm tra lượt đầu tiên (đợi qua 3-2-1 + delay 0.22s; tự mở khóa sau 3.1s phòng khi bi ở mép trái tối màu)
                if is_first_route_of_session and not arrows_done_this_route:
                    countdown_elapsed = (now - widget_locked_at) >= 3.1
                    if not countdown_elapsed:
                        if ball_x is None:
                            time.sleep(0.008)
                            continue
                        if first_route_ball_start_x is None:
                            first_route_ball_start_x = ball_x
                        moved = (ball_x - first_route_ball_start_x) >= max(2, int(2.5 * sc))
                        already_mid_bar = ball_x > (strip_left + int(50 * sc))
                        if not (moved or already_mid_bar):
                            time.sleep(0.005)
                            continue
                    if first_route_moving_since is None:
                        first_route_moving_since = now
                        if not countdown_elapsed:
                            route_ready_after = max(route_ready_after, now + FIRST_PLAY_DELAY_SEC)

                # Bước A: Đọc mũi tên & nhấn phím
                if not arrows_done_this_route and now >= route_ready_after:
                    if ball_x is None or ball_x < widget["target_x"] - int(22 * sc):
                        arr_left = max(gx, center_ref - int(430 * sc))
                        arr_right = min(gx + gw, center_ref + int(430 * sc))
                        arr_top = max(gy, widget["track_y"] - int(140 * sc))
                        arr_bot = max(arr_top + 16, widget["track_y"] - max(6, int(11 * sc)))
                        arr_reg = {
                            "left": arr_left,
                            "top": arr_top,
                            "width": max(40, arr_right - arr_left),
                            "height": arr_bot - arr_top,
                        }

                        arr_bgr = grab_bgr(sct, arr_reg)
                        seq, details, local_arr_cx = detect_arrows_with_red_reverse(arr_bgr, sc)

                        if seq:
                            if local_arr_cx is not None:
                                ui_center_x = int(round(arr_left + local_arr_cx))
                            if pending_seq != details:
                                pending_seq = details
                                time.sleep(0.020)
                                continue

                            refresh_target_x(sct, widget, strip_left, strip_right)
                            arrows_log = format_arrow_details(details)
                            red_cnt = sum(1 for _, _, is_r in details if is_r)
                            red_tag = f" ({red_cnt} ĐỎ)" if red_cnt else ""

                            if self.limit_12key_50pct and len(seq) >= TARGET_KEY_COUNT:
                                win_this_12 = decider_12.next_decision()
                                pct = (decider_12.wins_12 / decider_12.total_12) * 100.0
                                if win_this_12:
                                    should_fail_this_route = False
                                    self.on_log(
                                        f"[ROUTE #{self.route_count + 1} | {len(seq)}P THẮNG "
                                        f"({decider_12.wins_12}/{decider_12.total_12}={pct:.0f}%)]{red_tag} {arrows_log}"
                                    )
                                    if not self._press_arrow_list(seq, hwnd=hwnd):
                                        continue
                                else:
                                    should_fail_this_route = True
                                    fail_space_offset_px = float(random.randint(45, 65))
                                    fake_seq = build_human_fail_arrows(seq)
                                    fake_str = " ".join(ARROW_SYMBOLS[k] for k in fake_seq)
                                    self.on_log(
                                        f"[ROUTE #{self.route_count + 1} | {len(seq)}P GIẢ TRƯỢT "
                                        f"({decider_12.wins_12}/{decider_12.total_12}={pct:.0f}%)] {fake_str}"
                                    )
                                    if not self._press_arrow_list(fake_seq, hwnd=hwnd):
                                        continue
                            else:
                                should_fail_this_route = False
                                first_tag = " [ĐẦU +0.2s]" if is_first_route_of_session else ""
                                self.on_log(
                                    f"[ROUTE #{self.route_count + 1}{first_tag} | {len(seq)}P{red_tag}] {arrows_log}"
                                )
                                if not self._press_arrow_list(seq, hwnd=hwnd):
                                    continue

                                if ball_x is not None and ball_x < widget["target_x"] - int(80 * sc):
                                    time.sleep(0.160)
                                    rem_bgr = grab_bgr(sct, arr_reg)
                                    _, rem_details, _ = detect_arrows_with_red_reverse(rem_bgr, sc)
                                    if rem_details == details:
                                        self.on_log(f" -> UI mở khóa trễ, bấm lại: {arrows_log}")
                                        self._press_arrow_list(seq, hwnd=hwnd)

                            is_first_route_of_session = False
                            arrows_done_this_route = True
                            pending_seq = None
                            continue

                # Bước B: Canh viên bi & nhấn SPACE
                if ball_x is not None:
                    target_x = widget["target_x"]

                    if should_fail_this_route:
                        fail_trigger_x = target_x - fail_space_offset_px * sc
                        if ball_x >= fail_trigger_x:
                            tap_key("space", hold=SPACE_HOLD_SEC, hwnd=hwnd)
                            self.route_count += 1
                            self.on_log(f" -> [GIẢ MISS SPACE] Bi X={ball_x} / Đích X={target_x}")
                            self.on_status(
                                "Đã khóa khung Audition - Đang nhảy!",
                                "#2ecc71",
                                f"Route: {self.route_count} | Space sớm: {self.space_lead_px:+.1f}px",
                            )
                            is_first_route_of_session = False
                            waiting_next_route = True
                            arrows_done_this_route = False
                            should_fail_this_route = False
                            pending_seq = None
                            space_pressed_at = time.time()
                            continue
                    else:
                        dynamic_lead = self.space_lead_px * sc + min(10.0 * sc, max(0.0, ball_vel * 0.008))
                        trigger_x = target_x - dynamic_lead

                        if trigger_x <= ball_x <= target_x + max(8, int(16 * sc)):
                            tap_key("space", hold=SPACE_HOLD_SEC, hwnd=hwnd)
                            self.route_count += 1
                            err_px = ball_x - target_x
                            self.on_log(
                                f" -> [SPACE!] Route #{self.route_count} | lệch {err_px:+d}px, v={ball_vel:.0f}px/s"
                            )
                            self.on_status(
                                "Đã khóa khung Audition - Đang nhảy!",
                                "#2ecc71",
                                f"Route: {self.route_count} | Lệch gần nhất: {err_px:+d}px | Space sớm: {self.space_lead_px:+.1f}px",
                            )
                            is_first_route_of_session = False
                            waiting_next_route = True
                            arrows_done_this_route = False
                            pending_seq = None
                            space_pressed_at = time.time()
                            continue

                        if ball_x > target_x + max(10, int(18 * sc)):
                            is_first_route_of_session = False
                            waiting_next_route = True
                            arrows_done_this_route = False
                            pending_seq = None
                            space_pressed_at = time.time()
                            continue

                time.sleep(0.001)
