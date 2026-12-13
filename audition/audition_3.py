"""
========================================================================================
   FIVEM AUTO AUDITION V3 (NHẬN DIỆN NÚT ĐỎ BẤM NGƯỢC + DELAY 0.2S LƯỢT ĐẦU TIÊN)
========================================================================================
Tính năng mới ở bản V3:
1. Nhận diện NÚT ĐỎ (Reverse Key - ô lục giác màu đỏ):
   - Ô đen bình thường : ↑ bấm ↑ | ↓ bấm ↓ | ← bấm ← | → bấm →
   - Ô ĐỎ đảo chiều    : ↑ bấm ↓ | ↓ bấm ↑ | ← bấm → | → bấm ←
   - Phân biệt chính xác ô lục giác đỏ thật (R cao, R-G >= 45, R-B >= 38) với vệt sơn đỏ
     dưới mặt sân hoặc phím hồng đã bấm, hỗ trợ nhiều nút đỏ bất kỳ trong cùng 1 dãy!
2. Xử lý chuẩn LƯỢT ĐẦU TIÊN khi mới vào nhảy:
   - Khi khung nhảy vừa xuất hiện ở lượt đầu tiên (hoặc vừa bật F3), tool tự động đợi viên bi
     bắt đầu lăn trên thanh nhịp + delay chuẩn 0.22s (FIRST_PLAY_DELAY_SEC) rồi mới nhấn phím
     để không bao giờ bấm sớm khi game chưa mở khóa lượt đầu!
3. Kế thừa toàn bộ bản vá V2:
   - Bắt đủ 100% phím trên cả sân bê tông trắng chói lẫn sàn tối (tương thích 0.5x -> 1.5x).
   - Dùng pydirectinput (_pause=False) chuẩn mã mở rộng 0xE0 khi bật NumLock + tự focus FiveM.
   - Tích hợp sẵn phím F4 nếu muốn bật/tắt chế độ giảm 50% tỷ lệ thắng ở mốc 12 phím.

Phím nóng điều khiển:
- F3    : BẬT / TẮT TOOL AUTO AUDITION V3
- F4    : Bật / Tắt chế độ giới hạn 50% thắng ở cấp >= 12 phím (mặc định: TẮT = thắng 100%)
- [ / ] : Giảm / Tăng độ bấm sớm SPACE (tinh chỉnh Perfect, mặc định 3px)
- F9    : Chụp ảnh màn hình lưu ra audition_debug.png (không đụng F8 Console FiveM)
- END   : Thoát hoàn toàn chương trình
========================================================================================
"""

import base64
import ctypes
import os
import random
import sys
import threading
import time
import zlib
from ctypes import wintypes

import cv2
import mss
import numpy as np
import pydirectinput

# ---------------- 1. KHẮC PHỤC LỆCH DPI WINDOWS ----------------
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

pydirectinput.FAILSAFE = False
pydirectinput.PAUSE = 0.0

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

# ---------------- 2. CẤU HÌNH THỜI GIAN & PHÍM NÓNG ----------------
FIRST_PLAY_DELAY_SEC = 0.22   # Delay 0.2s cho lượt đầu tiên khi mới bắt đầu nhảy (hoặc mới bật F3)
ROUND_SETTLE_SEC = 0.045      # Delay nhẹ 45ms ở các route tiếp theo (Cấp 2, 3, 4...)
ARROW_HOLD_SEC = 0.030        # Thời gian giữ mỗi phím mũi tên (30ms ăn chắc 100%)
ARROW_GAP_SEC = 0.028         # Khoảng nghỉ giữa 2 phím mũi tên liên tiếp (28ms)
SPACE_HOLD_SEC = 0.032        # Thời gian giữ phím SPACE (32ms)
space_lead_px = 3.0           # Độ bấm sớm SPACE trước tâm vạch sáng để đạt Perfect

# Tuỳ chọn giới hạn 50% cho cấp 12 phím (có thể bấm F4 để bật/tắt ngay lúc đang chạy)
limit_12key_50pct = False
auto_join_room = False
TARGET_KEY_COUNT = 12
HIGH_KEY_WIN_RATE = 0.50

VK_F3 = 0x72       # Bật / Tắt tool
VK_F4 = 0x73       # Bật / Tắt chế độ 50% ở cấp 12 phím
VK_F6 = 0x75       # Bật / Tắt tự động vào phòng có sẵn & Sẵn sàng
VK_F9 = 0x78       # Chụp ảnh debug (tránh F8 Console của FiveM)
VK_OEM_4 = 0xDB    # Phím '['
VK_OEM_6 = 0xDD    # Phím ']'
VK_END = 0x23      # Thoát tool

running = False
stop_event = threading.Event()
debug_request = threading.Event()

# ---------------- 3. MẪU CHUẨN NHÚNG TRỰC TIẾP ----------------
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


def _decode_raw_gray(b64_str, shape):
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

_BALL_KERNEL_CACHE = {}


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
        self._deck = []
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


# ---------------- 4. QUẢN LÝ CỬA SỔ FIVEM & GỬI PHÍM CHUẨN XÁC ----------------
def find_fivem_window():
    found = []

    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        t = buf.value.lower()
        if cls.value == "grcWindow" or "fivem" in t or "gta" in t:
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
    return found[0][2], found[0][3]


def get_game_rect(hwnd):
    if hwnd and user32.IsWindow(hwnd):
        r = wintypes.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(r))
        pt = wintypes.POINT(0, 0)
        user32.ClientToScreen(hwnd, ctypes.byref(pt))
        if r.right > 300 and r.bottom > 200:
            return pt.x, pt.y, r.right, r.bottom
    return (
        user32.GetSystemMetrics(76),
        user32.GetSystemMetrics(77),
        user32.GetSystemMetrics(78),
        user32.GetSystemMetrics(79),
    )


def ensure_fivem_focused(hwnd):
    if not hwnd or not user32.IsWindow(hwnd):
        return
    fg = user32.GetForegroundWindow()
    if fg == hwnd:
        return
    cur_tid = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg, None)
    if cur_tid != fg_tid:
        user32.AttachThreadInput(cur_tid, fg_tid, True)
    user32.ShowWindow(hwnd, 9)
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    if cur_tid != fg_tid:
        user32.AttachThreadInput(cur_tid, fg_tid, False)
    time.sleep(0.02)


def release_all_dance_keys():
    for k in ("up", "down", "left", "right", "space"):
        try:
            pydirectinput.keyUp(k, _pause=False)
        except Exception:
            pass


def tap_key(key_name: str, hold: float = ARROW_HOLD_SEC, hwnd=None):
    if hwnd:
        ensure_fivem_focused(hwnd)
    pydirectinput.keyDown(key_name, _pause=False)
    time.sleep(hold)
    pydirectinput.keyUp(key_name, _pause=False)


def grab_bgr(sct, region):
    try:
        return np.asarray(sct.grab(region))[:, :, :3]
    except Exception:
        return None


# ---------------- 5. THUẬT TOÁN NHẬN DIỆN KHUNG, NÚT ĐỎ ĐẢO CHIỀU & VIÊN BI ----------------
SCALES = [0.48, 0.53, 0.60, 0.67, 0.75, 0.85, 0.93, 1.00, 1.08, 1.17, 1.25, 1.33, 1.50]
_SCALED_SPACE_TMPLS = [
    (
        sc,
        cv2.resize(
            SPACE_TMPL,
            (max(12, int(round(SPACE_TMPL.shape[1] * sc))), max(5, int(round(SPACE_TMPL.shape[0] * sc)))),
            interpolation=cv2.INTER_AREA,
        ),
    )
    for sc in SCALES
]


def locate_audition_widget(gray_roi: np.ndarray, roi_left: int, roi_top: int):
    rh, rw = gray_roi.shape[:2]
    best_score = -1.0
    best_info = None

    for sc, tmpl in _SCALED_SPACE_TMPLS:
        th, tw = tmpl.shape[:2]
        if rh < th + 12 or rw < tw + 12:
            continue
        res = cv2.matchTemplate(gray_roi, tmpl, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        if max_val > best_score:
            best_score = float(max_val)
            best_info = (sc, max_loc[0], max_loc[1], tw, th)

    if best_info is None or best_score < 0.66:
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


def refresh_target_x(sct, widget: dict, scan_left: int, scan_right: int):
    sc = widget["scale"]
    tmpl = cv2.resize(
        SPACE_TMPL,
        (max(12, int(round(SPACE_TMPL.shape[1] * sc))), max(5, int(round(SPACE_TMPL.shape[0] * sc)))),
        interpolation=cv2.INTER_AREA,
    )
    th, tw = tmpl.shape[:2]
    top = widget["space_y"] - max(8, int(16 * sc))
    height = max(th + 8, int(34 * sc))
    reg = {"left": scan_left, "top": top, "width": max(tw + 10, scan_right - scan_left), "height": height}
    bgr = grab_bgr(sct, reg)
    if bgr is None:
        return
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    if gray.shape[0] < th or gray.shape[1] < tw:
        return
    res = cv2.matchTemplate(gray, tmpl, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(res)
    if max_val >= 0.66:
        widget["target_x"] = scan_left + int(round(max_loc[0] + 25.0 * sc))
        widget["track_y"] = top + int(round(max_loc[1] - 13.5 * sc))
        widget["space_y"] = top + int(round(max_loc[1] + 9.0 * sc))


def classify_single_arrow(binary_crop: np.ndarray):
    h, w = binary_crop.shape[:2]
    if h < 5 or w < 5:
        return None, 0.0

    resized = cv2.resize(binary_crop, (20, 20), interpolation=cv2.INTER_AREA)
    scores = {
        k: float(cv2.matchTemplate(resized, tmpl, cv2.TM_CCOEFF_NORMED)[0, 0])
        for k, tmpl in ARROW_TEMPLATES.items()
    }
    side = max(h, w)
    if side > 0 and abs(h - w) >= 2:
        pad_canvas = np.zeros((side, side), dtype=np.uint8)
        yo, xo = (side - h) // 2, (side - w) // 2
        pad_canvas[yo : yo + h, xo : xo + w] = binary_crop
        padded_20 = cv2.resize(pad_canvas, (20, 20), interpolation=cv2.INTER_AREA)
        for k, tmpl in ARROW_TEMPLATES.items():
            sc_p = float(cv2.matchTemplate(padded_20, tmpl, cv2.TM_CCOEFF_NORMED)[0, 0])
            if sc_p > scores[k]:
                scores[k] = sc_p

    best_dir = max(scores, key=scores.get)
    best_score = scores[best_dir]
    if best_score < 0.54:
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
    """
    Đọc toàn bộ dãy mũi tên và tự động phát hiện Ô MÀU ĐỎ (Reverse Key):
    - Ô lục giác bình thường (đen/xám): giữ nguyên hướng mũi tên.
    - Ô lục giác ĐỎ (nền xung quanh mũi tên có R cao vượt trội so với cả G và B:
      R_med >= 95, R-G >= 45, R-B >= 38): tự động ĐẢO NGƯỢC hướng phím cần nhấn!
    Trả về:
      - press_keys : danh sách phím thực tế cần nhấn (đã đảo ngược các ô đỏ)
      - details    : danh sách tuple (raw_dir, final_dir, is_red) để in log trực quan
      - center_x   : tọa độ X tâm hộp mũi tên cục bộ
    """
    if arrow_bgr is None or arrow_bgr.size == 0:
        return [], [], None

    gray = cv2.cvtColor(arrow_bgr, cv2.COLOR_BGR2GRAY)
    b = arrow_bgr[:, :, 0].astype(np.int16)
    g = arrow_bgr[:, :, 1].astype(np.int16)
    r = arrow_bgr[:, :, 2].astype(np.int16)
    cmax = np.maximum(np.maximum(r, g), b)
    cmin = np.minimum(np.minimum(r, g), b)

    # Tương phản cục bộ thích ứng cho mũi tên trắng (bắt nhạy trên Reshade tối & triệt tiêu nền mây/tuyết sáng)
    k_bg = max(15, int(round(27 * scale)) | 1)
    local_bg = cv2.GaussianBlur(gray, (k_bg, k_bg), 0).astype(np.int16)
    dyn_thr = np.maximum(148, local_bg + 38)
    bright_white = ((gray.astype(np.int16) >= dyn_thr) & ((cmax - cmin) < 78)).astype(np.uint8) * 255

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

        # Kiểm tra nền ô lục giác xung quanh mũi tên có phải Ô ĐỎ (Reverse) hay không:
        # Ô đỏ thực tế có BGR ~ [39, 20, 135] -> R=135, R-G=+115, R-B=+96
        # (khác hoàn toàn phím hồng #FF66FF có R-B ~ 0, và vệt sơn đỏ dưới ô đen có R < 75, R-B < 20)
        bg_r = r[y1:y2, x1:x2][~patch_fg]
        bg_g = g[y1:y2, x1:x2][~patch_fg]
        bg_b = b[y1:y2, x1:x2][~patch_fg]
        r_med = float(np.median(bg_r))
        rg_med = float(np.median(bg_r - bg_g))
        rb_med = float(np.median(bg_r - bg_b))

        is_red = (r_med >= 85.0) and (rg_med >= 40.0) and (rb_med >= 35.0) and (rb_med >= rg_med * 0.55)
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


# ---------------- 6. LUỒNG PHÍM NÓNG ----------------
def hotkey_listener():
    global running, space_lead_px, limit_12key_50pct, auto_join_room
    prev_f3 = prev_f4 = prev_f6 = prev_f9 = prev_l = prev_r = False

    while not stop_event.is_set():
        d3 = bool(user32.GetAsyncKeyState(VK_F3) & 0x8000)
        if d3 and not prev_f3:
            running = not running
            if running:
                print("\n" + "=" * 66)
                print(
                    f"[+] AUTO AUDITION V3 (NÚT ĐỎ NGƯỢC + DELAY ĐẦU {FIRST_PLAY_DELAY_SEC:.2f}s): ĐÃ BẬT"
                )
                print("=" * 66)
            else:
                release_all_dance_keys()
                print("\n" + "-" * 66)
                print("[-] AUTO AUDITION V3: ĐÃ TẠM DỪNG (Nhấn F3 để bật lại)")
                print("-" * 66)
        prev_f3 = d3

        d4 = bool(user32.GetAsyncKeyState(VK_F4) & 0x8000)
        if d4 and not prev_f4:
            limit_12key_50pct = not limit_12key_50pct
            mode_txt = f"BẬT (50% thắng ở >= {TARGET_KEY_COUNT} phím)" if limit_12key_50pct else "TẮT (Thắng 100% mọi cấp)"
            print(f"\n[!] Chế độ giới hạn {TARGET_KEY_COUNT} phím: {mode_txt}")
        prev_f4 = d4

        d6 = bool(user32.GetAsyncKeyState(VK_F6) & 0x8000)
        if d6 and not prev_f6:
            auto_join_room = not auto_join_room
            print(f"\n[!] Tự động vào phòng có sẵn & Sẵn sàng (F6): {'BẬT' if auto_join_room else 'TẮT'}")
        prev_f6 = d6

        dl = bool(user32.GetAsyncKeyState(VK_OEM_4) & 0x8000)
        if dl and not prev_l:
            space_lead_px = max(-6.0, round(space_lead_px - 1.0, 1))
            print(f"\n[-] Độ bấm sớm SPACE: {space_lead_px:+.1f} px")
        prev_l = dl

        dr = bool(user32.GetAsyncKeyState(VK_OEM_6) & 0x8000)
        if dr and not prev_r:
            space_lead_px = min(20.0, round(space_lead_px + 1.0, 1))
            print(f"\n[+] Độ bấm sớm SPACE: {space_lead_px:+.1f} px")
        prev_r = dr

        d9 = bool(user32.GetAsyncKeyState(VK_F9) & 0x8000)
        if d9 and not prev_f9:
            debug_request.set()
        prev_f9 = d9

        if bool(user32.GetAsyncKeyState(VK_END) & 0x8000):
            print("\n[!] Đang đóng tool Audition V3...")
            release_all_dance_keys()
            stop_event.set()
            break

        time.sleep(0.012)


# ---------------- 7. HÀM HỖ TRỢ BẤM PHÍM & FORMAT LOG ----------------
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


def press_arrow_list(arrows, hwnd=None):
    if hwnd:
        ensure_fivem_focused(hwnd)
    hold = 0.022 if len(arrows) >= 9 else ARROW_HOLD_SEC
    gap = 0.020 if len(arrows) >= 9 else ARROW_GAP_SEC

    for idx, key_name in enumerate(arrows):
        if not running or stop_event.is_set():
            return False
        tap_key(key_name, hold=hold)
        if idx + 1 < len(arrows):
            time.sleep(gap)
    return True


# ---------------- 8. VÒNG LẶP CHÍNH ----------------
def main():
    try:
        ctypes.windll.winmm.timeBeginPeriod(1)
    except Exception:
        pass

    hwnd, title = find_fivem_window()
    decider_12 = BalancedRateDecider(win_rate=HIGH_KEY_WIN_RATE, deck_size=4)
    room_helper = None
    try:
        root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if root_dir not in sys.path:
            sys.path.insert(0, root_dir)
        from hub_core.audition_room import QueenDanceRoomHelper
        room_helper = QueenDanceRoomHelper(on_log=print)
    except Exception:
        room_helper = None

    print("=" * 68)
    print("   FIVEM AUTO AUDITION V3 - NÚT ĐỎ BẤM NGƯỢC + DELAY ĐẦU 0.2S")
    print("=" * 68)
    print(f"-> Quyền Administrator : {'CÓ (Tối ưu)' if is_admin() else 'KHÔNG (Nên chạy Admin)'}")
    print(f"-> Nút đỏ đảo chiều    : BẬT (↑->↓, ↓->↑, ←->→, →->←)")
    print(f"-> Delay lượt đầu tiên : {FIRST_PLAY_DELAY_SEC:.2f}s (+ đợi bi bắt đầu lăn qua đếm ngược 3-2-1)")
    if hwnd:
        print(f"-> Đã kết nối FiveM    : {title} | Vùng game: {get_game_rect(hwnd)}")
    else:
        print(f"-> Chưa thấy FiveM     : Sẽ tự quét màn hình ({get_game_rect(None)})")
    print("-> Phím nóng           : F3 (Bật/Tắt) | F4 (50% 12 phím) | F6 (Auto Vào Phòng) | [ / ] (Space) | F9 (Debug) | END")
    print("-> LƯU Ý               : Nhớ đóng bảng Console F8 trong FiveM để game nhận phím!\n")

    threading.Thread(target=hotkey_listener, daemon=True).start()

    widget = None
    ui_center_x = None
    route_count = 0
    was_running = False

    # Trạng thái lượt đầu tiên của bài nhảy (đợi qua đếm ngược + delay 0.2s)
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
    ball_missing_since = None
    widget_lost_since = None
    last_idle_scan = 0.0
    last_full_fallback = 0.0
    post_dance_wait_until = 0.0

    prev_ball_x = None
    prev_ball_t = 0.0
    ball_vel = 0.0

    mss_factory = getattr(mss, "MSS", None) or mss.mss
    with mss_factory() as sct:
        while not stop_event.is_set():
            if not running:
                was_running = False
                widget = None
                is_first_route_of_session = True
                first_route_ball_start_x = None
                first_route_moving_since = None
                waiting_next_route = False
                arrows_done_this_route = False
                should_fail_this_route = False
                pending_seq = None
                time.sleep(0.025)
                continue

            if not was_running:
                was_running = True
                is_first_route_of_session = True
                first_route_ball_start_x = None
                first_route_moving_since = None
                if not hwnd or not user32.IsWindow(hwnd):
                    hwnd, _ = find_fivem_window()
                ensure_fivem_focused(hwnd)

            if not hwnd or not user32.IsWindow(hwnd):
                hwnd, _ = find_fivem_window()

            gx, gy, gw, gh = get_game_rect(hwnd)

            if debug_request.is_set():
                debug_request.clear()
                dbg = grab_bgr(sct, {"left": gx, "top": gy, "width": gw, "height": gh})
                if dbg is not None:
                    cv2.imwrite("audition_debug.png", dbg)
                    print(f"\n[DEBUG] Đã lưu audition_debug.png ({dbg.shape[1]}x{dbg.shape[0]})")

            now = time.time()

            # ================= PHA 1: DÒ TÌM KHUNG AUDITION (ƯU TIÊN AUTO PHÒNG NẾU ĐANG BẬT) =================
            if widget is None:
                if now - last_idle_scan < 0.035:
                    time.sleep(0.008)
                    continue
                last_idle_scan = now

                full_bgr = None
                if auto_join_room and room_helper is not None and (now - last_full_fallback >= 0.28):
                    last_full_fallback = now
                    full_bgr = grab_bgr(sct, {"left": gx, "top": gy, "width": gw, "height": gh})
                    if full_bgr is not None:
                        room_act = room_helper.step(full_bgr, gx, gy, hwnd=hwnd)
                        if room_act in ("pressed_e", "joined", "clicked_ready"):
                            post_dance_wait_until = 0.0
                            continue
                        if room_act == "ready_wait":
                            continue

                if auto_join_room and now < post_dance_wait_until:
                    continue

                sub_reg = {
                    "left": gx + int(gw * 0.12),
                    "top": gy + int(gh * 0.45),
                    "width": int(gw * 0.76),
                    "height": int(gh * 0.53),
                }
                bgr = grab_bgr(sct, sub_reg)
                if bgr is not None:
                    widget = locate_audition_widget(
                        cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY), sub_reg["left"], sub_reg["top"]
                    )

                if widget is None and full_bgr is not None:
                    widget = locate_audition_widget(cv2.cvtColor(full_bgr, cv2.COLOR_BGR2GRAY), gx, gy)
                elif widget is None and not auto_join_room and (now - last_full_fallback >= 0.6):
                    last_full_fallback = now
                    full_bgr = grab_bgr(sct, {"left": gx, "top": gy, "width": gw, "height": gh})
                    if full_bgr is not None:
                        widget = locate_audition_widget(cv2.cvtColor(full_bgr, cv2.COLOR_BGR2GRAY), gx, gy)

                if widget is not None:
                    if room_helper is not None:
                        room_helper.on_dance_started()
                    sc = widget["scale"]
                    ui_center_x = int(round(widget["target_x"] - 43.5 * sc))
                    is_first_route_of_session = True
                    first_route_ball_start_x = None
                    first_route_moving_since = None
                    waiting_next_route = False
                    arrows_done_this_route = False
                    should_fail_this_route = False
                    pending_seq = None
                    route_ready_after = now + FIRST_PLAY_DELAY_SEC
                    prev_ball_x = None
                    ball_vel = 0.0
                    widget_lost_since = None
                    print(
                        f"\n[OK] Đã khóa khung Audition | Vạch SPACE X={widget['target_x']}, "
                        f"Thanh nhịp Y={widget['track_y']} (tỉ lệ {sc:.2f}x) -> Chờ {FIRST_PLAY_DELAY_SEC:.2f}s lượt đầu..."
                    )
                continue

            # ================= PHA 2: THEO DÕI THANH NHỊP & XỬ LÝ MŨI TÊN =================
            sc = widget["scale"]
            center_ref = ui_center_x if ui_center_x is not None else int(round(widget["target_x"] - 43.5 * sc))

            strip_left = max(gx, min(widget["target_x"] - int(235 * sc), center_ref - int(175 * sc)))
            strip_right = min(gx + gw, max(widget["target_x"] + int(125 * sc), center_ref + int(175 * sc)))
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
                ball_missing_since = None
                widget_lost_since = None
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
                if ball_missing_since is None:
                    ball_missing_since = now
                if now - ball_missing_since > 1.2:
                    refresh_target_x(sct, widget, strip_left, strip_right)
                    check_reg = {
                        "left": max(gx, widget["target_x"] - int(45 * sc)),
                        "top": max(gy, widget["space_y"] - int(18 * sc)),
                        "width": max(30, int(90 * sc)),
                        "height": max(18, int(36 * sc)),
                    }
                    chk = grab_bgr(sct, check_reg)
                    still_there = (
                        chk is not None
                        and locate_audition_widget(
                            cv2.cvtColor(chk, cv2.COLOR_BGR2GRAY), check_reg["left"], check_reg["top"]
                        )
                        is not None
                    )
                    if not still_there:
                        if widget_lost_since is None:
                            widget_lost_since = now
                        elif now - widget_lost_since > 0.8:
                            if auto_join_room:
                                print("\n[*] Hết bài nhảy -> Đang chờ thoát ra & hiện [E] MỞ QUEEN DANCE...")
                                post_dance_wait_until = now + 25.0
                            else:
                                print("\n[*] Hết bài nhảy -> Tự động đặt lại chế độ chờ lượt đầu cho bài mới...")
                            if room_helper is not None:
                                room_helper.on_dance_ended()
                            widget = None
                            last_full_fallback = 0.0
                            is_first_route_of_session = True
                            continue
                    time.sleep(0.015)
                    continue

            # --- XỬ LÝ CHUYỂN GIAO SANG ROUTE MỚI ---
            if waiting_next_route:
                if now - space_pressed_at < 0.18:
                    time.sleep(0.004)
                    continue

                if ball_x is not None and ball_x < widget["target_x"] - int(40 * sc):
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

            # --- KIỂM TRA LƯỢT ĐẦU TIÊN (ĐỢI QUA ĐẾM NGƯỢC 3-2-1 + DELAY 0.2S) ---
            if is_first_route_of_session and not arrows_done_this_route:
                if ball_x is None:
                    # Lúc đang đếm ngược 3-2-1 mà chưa hiện viên bi -> tiếp tục chờ
                    time.sleep(0.008)
                    continue
                if first_route_ball_start_x is None:
                    first_route_ball_start_x = ball_x
                # Nếu bi đang đứng yên chờ hết đếm ngược 3-2-1, đợi đến khi bi nhích >= 2px (hoặc đã ở giữa thanh)
                moved = (ball_x - first_route_ball_start_x) >= max(2, int(2.5 * sc))
                already_mid_bar = ball_x > (strip_left + int(65 * sc))
                if not (moved or already_mid_bar):
                    time.sleep(0.005)
                    continue
                if first_route_moving_since is None:
                    first_route_moving_since = now
                    route_ready_after = max(route_ready_after, now + FIRST_PLAY_DELAY_SEC)

            # --- BƯỚC A: ĐỌC MŨI TÊN (CÓ ĐẢO NGƯỢC NÚT ĐỎ) & NHẤN PHÍM ---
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
                        red_tag = f" (có {red_cnt} nút ĐỎ đảo chiều!)" if red_cnt else ""

                        if limit_12key_50pct and len(seq) >= TARGET_KEY_COUNT:
                            win_this_12 = decider_12.next_decision()
                            pct = (decider_12.wins_12 / decider_12.total_12) * 100.0
                            if win_this_12:
                                should_fail_this_route = False
                                print(
                                    f"\n[ROUTE #{route_count + 1} | {len(seq)}P -> THẮNG ✅ "
                                    f"({decider_12.wins_12}/{decider_12.total_12}={pct:.0f}%)]{red_tag} {arrows_log}"
                                )
                                if not press_arrow_list(seq, hwnd=hwnd):
                                    continue
                            else:
                                should_fail_this_route = True
                                fail_space_offset_px = float(random.randint(45, 65))
                                fake_seq = build_human_fail_arrows(seq)
                                fake_str = " ".join(ARROW_SYMBOLS[k] for k in fake_seq)
                                print(
                                    f"\n[ROUTE #{route_count + 1} | {len(seq)}P -> GIẢ TRƯỢT ❌ "
                                    f"({decider_12.wins_12}/{decider_12.total_12}={pct:.0f}%)] Giả bấm: {fake_str}"
                                )
                                if not press_arrow_list(fake_seq, hwnd=hwnd):
                                    continue
                        else:
                            should_fail_this_route = False
                            first_tag = " [LƯỢT ĐẦU +0.2s]" if is_first_route_of_session else ""
                            print(
                                f"\n[ROUTE #{route_count + 1}{first_tag} | {len(seq)} phím{red_tag}] "
                                f"{arrows_log} -> Đang bấm..."
                            )
                            if not press_arrow_list(seq, hwnd=hwnd):
                                continue

                            # Dự phòng an toàn duy nhất khi CẢ DÃY 100% chưa ăn phím nào và bi còn rất xa vạch
                            if ball_x is not None and ball_x < widget["target_x"] - int(80 * sc):
                                time.sleep(0.160)
                                rem_bgr = grab_bgr(sct, arr_reg)
                                _, rem_details, _ = detect_arrows_with_red_reverse(rem_bgr, sc)
                                if rem_details == details:
                                    print(f" -> UI mở khóa trễ, bấm lại nguyên dãy: {arrows_log}")
                                    press_arrow_list(seq, hwnd=hwnd)

                        is_first_route_of_session = False
                        arrows_done_this_route = True
                        pending_seq = None
                        continue

            # --- BƯỚC B: CANH VIÊN BI & NHẤN SPACE ---
            if ball_x is not None:
                target_x = widget["target_x"]

                if should_fail_this_route:
                    fail_trigger_x = target_x - fail_space_offset_px * sc
                    if ball_x >= fail_trigger_x:
                        tap_key("space", hold=SPACE_HOLD_SEC, hwnd=hwnd)
                        route_count += 1
                        print(f" -> [GIẢ MISS SPACE] Bấm lệch tại X={ball_x} / Đích X={target_x}")
                        is_first_route_of_session = False
                        waiting_next_route = True
                        arrows_done_this_route = False
                        should_fail_this_route = False
                        pending_seq = None
                        space_pressed_at = time.time()
                        continue
                else:
                    dynamic_lead = space_lead_px * sc + min(10.0 * sc, max(0.0, ball_vel * 0.008))
                    trigger_x = target_x - dynamic_lead

                    if trigger_x <= ball_x <= target_x + max(8, int(16 * sc)):
                        tap_key("space", hold=SPACE_HOLD_SEC, hwnd=hwnd)
                        route_count += 1
                        err_px = ball_x - target_x
                        print(
                            f" -> [SPACE!] Route #{route_count} hoàn tất | Bi X={ball_x} / Đích X={target_x} "
                            f"(lệch {err_px:+d}px, tốc độ {ball_vel:.0f}px/s)"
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

    release_all_dance_keys()
    print("\nĐã thoát chương trình Auto Audition V3.")


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


if __name__ == "__main__":
    if not is_admin() and "--no-admin" not in sys.argv:
        params = " ".join(f'"{a}"' for a in [os.path.abspath(__file__)] + sys.argv[1:])
        r = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, params, os.path.dirname(os.path.abspath(__file__)), 1
        )
        if r > 32:
            sys.exit(0)
        print("[!] Không nâng được quyền Admin, tiếp tục chạy ở chế độ thường.")
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
    input("Nhấn Enter để đóng...")
