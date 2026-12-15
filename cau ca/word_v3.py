"""
========================================================================================
  FIVEM AUTO CÂU CÁ TOÀN DIỆN - PHIÊN BẢN V3 PRO (ĐA MÀN HÌNH + AUTO-SCALE + LIVE XEM)
========================================================================================
Tác giả / Bản quyền: Antigravity IDE

Tính năng nổi bật:
1. HỖ TRỢ ĐA MÀN HÌNH & ĐA ĐỘ PHÂN GIẢI (Multi-Monitor & Auto-Scale):
   - Tự động bám theo cửa sổ FiveM dù kéo sang Màn 1, Màn 2, Màn 3 (hỗ trợ cả màn phụ tọa độ âm,
     màn 2K/4K, màn Laptop 16:10, Ultrawide 21:9, chế độ Windowed & lệch DPI 125%/150%).
   - Tự động làm mới danh sách màn hình ngay cả khi vừa cắm/rút màn hình nóng hoặc bấm Win+P.
   - Phím F7 đổi nhanh màn hình mục tiêu (Tự động theo FiveM -> Màn 1 -> Màn 2...) ngay khi đang chạy.
2. CỬA SỔ 🔴 LIVE XEM TRỰC TIẾP (Phím F8):
   - Xem trực tiếp màn hình tool đang nhìn theo thời gian thực: thấy rõ dấu + CONFIRM, khung VÙNG HỒ
     và vòng tròn tâm CÁ MỤC TIÊU đang bắt.
   - Tương tác trực tiếp ngay trên cửa sổ LIVE XEM:
     * Click CHUỘT TRÁI lên hình Live Xem -> Đặt ngay tọa độ nút CONFIRM mới!
     * Nhấn giữ & kéo CHUỘT PHẢI trên hình Live Xem -> Chọn ngay khung VÙNG HỒ mới!
3. THUẬT TOÁN V3 CHUẨN XÁC 100%:
   - Nhận diện hồ nước qua Vạch Xanh Lá Cây (Green Marker), không bao giờ nhầm nước biển ngoài game.
   - Dùng cv2.RETR_TREE + xóa viền xanh để khóa chính xác vòng tròn tâm ngắm rỗng trên con cá.

Phím nóng điều khiển:
  F6  : BẬT / TẠM DỪNG AUTO CÂU CÁ
  F7  : ĐỔI MÀN HÌNH QUÉT (Tự động theo FiveM / Màn 1 / Màn 2...)
  F8  : BẬT / TẮT CỬA SỔ LIVE XEM TRỰC TIẾP
  F9  : ĐẶT LẠI TỌA ĐỘ VỀ AUTO-SCALE TỰ ĐỘNG
  END : THOÁT TOOL HOÀN TOÀN
========================================================================================
"""
from __future__ import annotations

import ctypes
import sys
import threading
import time
from ctypes import wintypes
from functools import lru_cache
from typing import Optional

import cv2
import mss
import numpy as np
import pyautogui
import pydirectinput

# ================= 1. KHẮC PHỤC LỆCH DPI ĐA MÀN HÌNH TRÊN WINDOWS =================
if "PySide6" not in sys.modules:
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 (-4)
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass

pydirectinput.FAILSAFE = False
pyautogui.FAILSAFE = False

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

# ================= 2. CẤU HÌNH CHUẨN GỐC (ĐO TRÊN 1920x1080) =================
BASE_CONFIRM_X = 1090
BASE_CONFIRM_Y = 645
BASE_ROI = (1186, 396, 1500, 689)  # (left, top, right, bottom), cao gốc = 293px

WAIT_AFTER_4 = 1.0
WAIT_AFTER_CONFIRM = 1.0
WAIT_FOR_LAKE_TIMEOUT = 20.0
WAIT_BETWEEN_CYCLES = 3.0

OFFSET_X = 0
OFFSET_Y = 0

# Mã phím nóng
VK_F6 = 0x75
VK_F7 = 0x76
VK_F8 = 0x77
VK_F9 = 0x78
VK_END = 0x23

LIVE_WIN_NAME = "LIVE XEM CAU CA V3 [Click Trai=Confirm | Keo Phai=Vung Ho | F8=Dong]"

# Trạng thái toàn cục
running = False
live_enabled = False
stop_event = threading.Event()
state_lock = threading.Lock()

selected_monitor_idx = 0  # 0 = Tự động bám theo FiveM, 1..N = Ép cứng Màn 1..N
custom_confirm_rel: Optional[tuple[float, float]] = None
custom_roi_rel: Optional[tuple[float, float, float, float]] = None
_last_topology: tuple[int, ...] = ()

# ================= 3. WIN32 HARDWARE INPUT ĐA MÀN HÌNH (HỖ TRỢ TỌA ĐỘ ÂM) =================
_ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("union", _INPUT_UNION)]


def hardware_move_abs(x: int, y: int) -> None:
    """Di chuyển chuột chuẩn xác trên toàn bộ Virtual Desktop (mọi màn phụ & tọa độ âm)."""
    vx = user32.GetSystemMetrics(76)
    vy = user32.GetSystemMetrics(77)
    vw = max(1, user32.GetSystemMetrics(78))
    vh = max(1, user32.GetSystemMetrics(79))
    nx = int((int(x) - vx) * 65535 / max(1, vw - 1))
    ny = int((int(y) - vy) * 65535 / max(1, vh - 1))
    inp = _INPUT(type=0)
    inp.union.mi = _MOUSEINPUT(dx=nx, dy=ny, mouseData=0, dwFlags=0x0001 | 0x8000 | 0x4000, time=0, dwExtraInfo=0)
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))


def hardware_click(x: int, y: int) -> None:
    ix, iy = int(x), int(y)
    hardware_move_abs(ix - 2, iy)
    time.sleep(0.025)
    hardware_move_abs(ix, iy)
    user32.SetCursorPos(ix, iy)
    time.sleep(0.035)
    down = _INPUT(type=0)
    down.union.mi = _MOUSEINPUT(0, 0, 0, 0x0002, 0, 0)
    up = _INPUT(type=0)
    up.union.mi = _MOUSEINPUT(0, 0, 0, 0x0004, 0, 0)
    s1 = user32.SendInput(1, ctypes.byref(down), ctypes.sizeof(_INPUT))
    time.sleep(0.045)
    s2 = user32.SendInput(1, ctypes.byref(up), ctypes.sizeof(_INPUT))
    if not (s1 and s2):
        pyautogui.click(ix, iy)


def press_key_4() -> None:
    down = _INPUT(type=1)
    down.union.ki = _KEYBDINPUT(wVk=0x34, wScan=0x05, dwFlags=0, time=0, dwExtraInfo=0)
    up = _INPUT(type=1)
    up.union.ki = _KEYBDINPUT(wVk=0x34, wScan=0x05, dwFlags=0x0002, time=0, dwExtraInfo=0)
    s1 = user32.SendInput(1, ctypes.byref(down), ctypes.sizeof(_INPUT))
    time.sleep(0.06)
    s2 = user32.SendInput(1, ctypes.byref(up), ctypes.sizeof(_INPUT))
    if not (s1 and s2):
        pydirectinput.press("4")


def move_mouse_hover(x: int, y: int) -> None:
    """Di chuyển chuột mượt và kích hoạt sự kiện hover trong game NUI / CEF trên mọi màn hình."""
    ix, iy = int(x), int(y)
    hardware_move_abs(ix, iy)
    user32.SetCursorPos(ix, iy)
    user32.mouse_event(0x0001, 0, 0, 0, 0)


# ================= 4. ĐỊNH VỊ CỬA SỔ FIVEM & ĐA MÀN HÌNH TỰ ĐỘNG =================
def _display_topology() -> tuple[int, ...]:
    return (
        int(user32.GetSystemMetrics(76)),
        int(user32.GetSystemMetrics(77)),
        int(user32.GetSystemMetrics(78)),
        int(user32.GetSystemMetrics(79)),
        int(user32.GetSystemMetrics(80)),
        int(user32.GetSystemMetrics(0)),
        int(user32.GetSystemMetrics(1)),
    )


def ensure_fresh_monitors(sct, force: bool = False) -> list[dict]:
    """Tự động làm mới danh sách màn hình của MSS khi cắm/rút màn phụ hoặc đổi độ phân giải."""
    global _last_topology
    topo = _display_topology()
    if force or topo != _last_topology:
        _last_topology = topo
        if hasattr(sct, "_monitors"):
            try:
                sct._monitors.clear()
            except Exception:
                pass
    return [dict(m) for m in sct.monitors[1:]] if len(sct.monitors) > 1 else []


def find_fivem_window() -> tuple[Optional[int], str]:
    """Tìm chính xác HWND cửa sổ FiveM (ưu tiên class grcWindow)."""
    grc = int(user32.FindWindowW("grcWindow", None) or 0)
    if grc and user32.IsWindowVisible(grc) and not user32.IsIconic(grc):
        r = wintypes.RECT()
        if user32.GetWindowRect(grc, ctypes.byref(r)) and (r.right - r.left) > 300 and (r.bottom - r.top) > 200:
            n = user32.GetWindowTextLengthW(grc)
            buf = ctypes.create_unicode_buffer(n + 1)
            if n > 0:
                user32.GetWindowTextW(grc, buf, n + 1)
            return grc, (buf.value or "FiveM (grcWindow)")

    found = []
    cur_pid = kernel32.GetCurrentProcessId()

    def enum_cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == cur_pid:
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        buff = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buff, length + 1)
        title = buff.value
        cname_buff = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cname_buff, 256)
        cname = cname_buff.value
        if cname == "grcWindow" or (
            "fivem" in title.lower()
            and not cname.startswith(("Chrome", "Mozilla", "Console", "CASCADIA", "Cabinet", "Qt"))
        ):
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            w, h = rect.right - rect.left, rect.bottom - rect.top
            if w > 300 and h > 200:
                found.append((cname == "grcWindow", w * h, int(hwnd), title))
        return True

    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
    if not found:
        return None, ""
    found.sort(reverse=True)
    return found[0][2], found[0][3]


def get_client_screen_rect(hwnd: Optional[int]) -> Optional[tuple[int, int, int, int]]:
    if hwnd and user32.IsWindow(hwnd) and not user32.IsIconic(hwnd):
        r = wintypes.RECT()
        if user32.GetClientRect(hwnd, ctypes.byref(r)) and r.right > 300 and r.bottom > 200:
            pt = wintypes.POINT()
            if user32.ClientToScreen(hwnd, ctypes.byref(pt)):
                return int(pt.x), int(pt.y), int(r.right), int(r.bottom)
    return None


def scale_nui_point_1080(vp: dict, x_1080: float, y_1080: float) -> tuple[int, int]:
    """Co giãn chuẩn xác tọa độ NUI 1920x1080 cho cả màn 16:9, Laptop 16:10 và Ultrawide 21:9."""
    vw, vh = max(1, int(vp["width"])), max(1, int(vp["height"]))
    aspect = vw / float(vh)
    if aspect > 1.85:
        s = vh / 1080.0
        return int(round(vp["left"] + vw * 0.5 + (x_1080 - 960.0) * s)), int(round(vp["top"] + y_1080 * s))
    if aspect < 1.70:
        s = vw / 1920.0
        return int(round(vp["left"] + x_1080 * s)), int(round(vp["top"] + vh * 0.5 + (y_1080 - 540.0) * s))
    return (
        int(round(vp["left"] + x_1080 * (vw / 1920.0))),
        int(round(vp["top"] + y_1080 * (vh / 1080.0))),
    )


def resolve_targets(sct) -> tuple[Optional[int], tuple[int, int], dict, float, dict]:
    """Xác định (hwnd, (confirm_x, confirm_y), roi_dict, fish_scale, viewport) theo màn hình hiện tại."""
    mons = ensure_fresh_monitors(sct)
    hwnd, title = find_fivem_window()
    crect = get_client_screen_rect(hwnd)

    with state_lock:
        mon_choice = selected_monitor_idx
        c_rel = custom_confirm_rel
        r_rel = custom_roi_rel

    vp = None
    if 1 <= mon_choice <= len(mons):
        m = mons[mon_choice - 1]
        if crect is not None:
            gx, gy, gw, gh = crect
            if m["left"] <= gx + gw // 2 < m["left"] + m["width"] and m["top"] <= gy + gh // 2 < m["top"] + m["height"]:
                vp = {"left": gx, "top": gy, "width": gw, "height": gh, "mon_idx": mon_choice, "hwnd": hwnd, "title": title}
        if vp is None:
            vp = {
                "left": int(m["left"]),
                "top": int(m["top"]),
                "width": int(m["width"]),
                "height": int(m["height"]),
                "mon_idx": mon_choice,
                "hwnd": hwnd,
                "title": title,
            }
    elif crect is not None:
        gx, gy, gw, gh = crect
        m_idx = 1
        for i, m in enumerate(mons, start=1):
            if m["left"] <= gx + gw // 2 < m["left"] + m["width"] and m["top"] <= gy + gh // 2 < m["top"] + m["height"]:
                m_idx = i
                break
        vp = {"left": gx, "top": gy, "width": gw, "height": gh, "mon_idx": m_idx, "hwnd": hwnd, "title": title}
    else:
        for i, m in enumerate(mons, start=1):
            if m.get("is_primary") or (m["left"] == 0 and m["top"] == 0):
                vp = {"left": int(m["left"]), "top": int(m["top"]), "width": int(m["width"]), "height": int(m["height"]), "mon_idx": i, "hwnd": None, "title": ""}
                break
        if vp is None:
            if mons:
                m = mons[0]
                vp = {"left": int(m["left"]), "top": int(m["top"]), "width": int(m["width"]), "height": int(m["height"]), "mon_idx": 1, "hwnd": None, "title": ""}
            else:
                vp = {"left": 0, "top": 0, "width": max(640, user32.GetSystemMetrics(0)), "height": max(480, user32.GetSystemMetrics(1)), "mon_idx": 1, "hwnd": None, "title": ""}

    vx, vy, vw, vh = vp["left"], vp["top"], vp["width"], vp["height"]

    if c_rel is not None:
        cx = int(round(vx + c_rel[0] * vw))
        cy = int(round(vy + c_rel[1] * vh))
    else:
        cx, cy = scale_nui_point_1080(vp, BASE_CONFIRM_X, BASE_CONFIRM_Y)

    if r_rel is not None:
        x1 = max(vx, min(vx + vw - 20, int(round(vx + r_rel[0] * vw))))
        y1 = max(vy, min(vy + vh - 20, int(round(vy + r_rel[1] * vh))))
        x2 = max(x1 + 20, min(vx + vw, int(round(vx + r_rel[2] * vw))))
        y2 = max(y1 + 20, min(vy + vh, int(round(vy + r_rel[3] * vh))))
    else:
        x1, y1 = scale_nui_point_1080(vp, BASE_ROI[0], BASE_ROI[1])
        x2, y2 = scale_nui_point_1080(vp, BASE_ROI[2], BASE_ROI[3])
        x1 = max(vx, min(vx + vw - 20, x1))
        y1 = max(vy, min(vy + vh - 20, y1))
        x2 = max(x1 + 20, min(vx + vw, x2))
        y2 = max(y1 + 20, min(vy + vh, y2))

    roi_mon = {"left": x1, "top": y1, "width": x2 - x1, "height": y2 - y1}
    fish_scale = max(0.5, min(2.4, roi_mon["height"] / 293.0))
    return hwnd, (cx, cy), roi_mon, fish_scale, vp


def force_activate_window(hwnd: Optional[int]) -> None:
    if not hwnd or not user32.IsWindow(hwnd):
        return
    fg_hwnd = user32.GetForegroundWindow()
    if fg_hwnd == hwnd:
        return
    cur_tid = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None)
    if fg_tid and cur_tid != fg_tid:
        user32.AttachThreadInput(cur_tid, fg_tid, True)
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    if fg_tid and cur_tid != fg_tid:
        user32.AttachThreadInput(cur_tid, fg_tid, False)
    time.sleep(0.03)


def restore_user_context(orig_hwnd: Optional[int], orig_x: int, orig_y: int) -> None:
    if orig_hwnd and user32.IsWindow(orig_hwnd):
        cur_tid = kernel32.GetCurrentThreadId()
        fg_hwnd = user32.GetForegroundWindow()
        fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None)
        if fg_tid and cur_tid != fg_tid:
            user32.AttachThreadInput(cur_tid, fg_tid, True)
        user32.SetForegroundWindow(orig_hwnd)
        if fg_tid and cur_tid != fg_tid:
            user32.AttachThreadInput(cur_tid, fg_tid, False)
    user32.SetCursorPos(orig_x, orig_y)


def smart_sleep(seconds: float) -> bool:
    steps = int(seconds / 0.03)
    for _ in range(steps):
        if not running or stop_event.is_set():
            return False
        time.sleep(0.03)
    rem = seconds - (steps * 0.03)
    if rem > 0:
        if not running or stop_event.is_set():
            return False
        time.sleep(rem)
    return running and not stop_event.is_set()


def execute_step_with_blink(target_hwnd: Optional[int], action_func) -> None:
    if not running or stop_event.is_set():
        return
    orig_hwnd = user32.GetForegroundWindow()
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    orig_x, orig_y = pt.x, pt.y

    is_different = bool(target_hwnd and orig_hwnd != target_hwnd)
    try:
        if is_different and target_hwnd:
            force_activate_window(target_hwnd)
        if not running or stop_event.is_set():
            return
        action_func()
    finally:
        if is_different:
            time.sleep(0.02)
            restore_user_context(orig_hwnd, orig_x, orig_y)


# ================= 5. THUẬT TOÁN THỊ GIÁC MÁY TÍNH V3 CHUẨN GỐC =================
@lru_cache(maxsize=16)
def _lake_kernel(size: int) -> np.ndarray:
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))


def is_minigame_active(img_bgr: np.ndarray, scale: float = 1.0) -> bool:
    """Bắt vạch màu xanh lá cây tiến trình (Hue 35-85, Sat 75-255, Val 75-255) ở rìa hồ nước."""
    if img_bgr is None or img_bgr.size == 0:
        return False
    bgr = img_bgr[:, :, :3] if img_bgr.ndim == 3 and img_bgr.shape[2] > 3 else img_bgr
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    green_mask = cv2.inRange(hsv, np.array([35, 75, 75]), np.array([85, 255, 255]))
    green_count = cv2.countNonZero(green_mask)
    return green_count > max(18, int(round(60.0 * (scale ** 2))))


def find_target_fish(
    img_bgr: np.ndarray,
    roi_left: int,
    roi_top: int,
    roi_width: int,
    roi_height: int,
    scale: float = 1.0,
) -> Optional[tuple[int, int]]:
    """Dùng cv2.RETR_TREE tìm chính xác vòng tròn tâm ngắm con cá bên trong lòng hồ."""
    if img_bgr is None or img_bgr.size == 0:
        return None
    bgr = img_bgr[:, :, :3] if img_bgr.ndim == 3 and img_bgr.shape[2] > 3 else img_bgr
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)

    mask = cv2.inRange(gray, 88, 145)

    green_mask = cv2.inRange(hsv, np.array([28, 35, 35]), np.array([90, 255, 255]))
    k_sz = max(3, int(round(5 * scale)) | 1)
    green_mask_dilated = cv2.dilate(green_mask, _lake_kernel(k_sz), iterations=1)
    mask[green_mask_dilated > 0] = 0

    cnts, _ = cv2.findContours(mask, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)

    valid_candidates = []
    lake_cx = roi_width / 2.0
    lake_cy = roi_height / 2.0
    max_radius_from_lake_center = min(roi_width, roi_height) * 0.42

    min_r = max(2.8, 4.5 * scale)
    max_r = max(10.0, 18.0 * scale)
    min_area = max(14.0, 42.0 * (scale ** 2))

    for cnt in cnts:
        (center_x, center_y), radius = cv2.minEnclosingCircle(cnt)
        area = cv2.contourArea(cnt)
        if not (min_r <= radius <= max_r and area > min_area):
            continue

        dist_from_center = np.hypot(center_x - lake_cx, center_y - lake_cy)
        if dist_from_center > max_radius_from_lake_center:
            continue

        cx_int, cy_int = int(center_x), int(center_y)
        if 0 <= cy_int < bgr.shape[0] and 0 <= cx_int < bgr.shape[1]:
            y1, y2 = max(0, cy_int - 2), min(bgr.shape[0], cy_int + 3)
            x1, x2 = max(0, cx_int - 2), min(bgr.shape[1], cx_int + 3)
            patch = bgr[y1:y2, x1:x2]
            avg_b, avg_g, avg_r = np.mean(patch, axis=(0, 1))
            if avg_g > avg_r + 15 and avg_g > avg_b + 15:
                continue

        valid_candidates.append((center_x, center_y, area, radius, dist_from_center))

    if valid_candidates:
        valid_candidates.sort(key=lambda c: c[2], reverse=True)
        cx, cy, _, _, _ = valid_candidates[0]
        return int(roi_left + cx + OFFSET_X), int(roi_top + cy + OFFSET_Y)

    return None


def fishing_minigame_loop(sct) -> None:
    print("[*] Bắt đầu theo dõi và bám cá mục tiêu...")
    start_track_time = time.time()
    last_seen_time = time.time()

    target_hwnd, _, roi_mon, fish_scale, _ = resolve_targets(sct)
    if target_hwnd:
        force_activate_window(target_hwnd)

    while not stop_event.is_set() and running:
        _, _, roi_mon, fish_scale, _ = resolve_targets(sct)
        frame = np.asarray(sct.grab(roi_mon))[:, :, :3]

        if not is_minigame_active(frame, fish_scale):
            if time.time() - last_seen_time > 0.8:
                print("[OK] Minigame đã kết thúc (Đã xong 2 lượt câu)!")
                break
            time.sleep(0.05)
            continue

        last_seen_time = time.time()

        fish_pos = find_target_fish(
            frame,
            roi_mon["left"],
            roi_mon["top"],
            roi_mon["width"],
            roi_mon["height"],
            scale=fish_scale,
        )
        if fish_pos:
            move_mouse_hover(fish_pos[0], fish_pos[1])

        if time.time() - start_track_time > 45.0:
            print("[!] Hết thời gian chờ minigame, chuyển sang chu kỳ mới.")
            break

        time.sleep(0.015)


# ================= 6. LUỒNG 🔴 LIVE XEM TRỰC TIẾP (PHÍM F8) =================
def live_preview_worker() -> None:
    """Hiển thị cửa sổ LIVE XEM trực tiếp màn hình đang quét + click/kéo chọn tọa độ trực tiếp."""
    global custom_confirm_rel, custom_roi_rel, live_enabled

    drag_state = {"active": False, "x0": 0, "y0": 0, "x1": 0, "y1": 0, "disp_w": 1, "disp_h": 1}
    window_open = False
    exclude_applied = False

    def _on_mouse(event, x, y, _flags, _param):
        global custom_confirm_rel, custom_roi_rel
        dw = max(1, drag_state["disp_w"])
        dh = max(1, drag_state["disp_h"])
        rx = max(0.0, min(1.0, x / float(dw)))
        ry = max(0.0, min(1.0, y / float(dh)))

        if event == cv2.EVENT_LBUTTONDOWN:
            with state_lock:
                custom_confirm_rel = (rx, ry)
            print(f"\n[LIVE XEM] Đã chấm nút CONFIRM mới (tỷ lệ {rx:.3f}, {ry:.3f})!")
        elif event == cv2.EVENT_RBUTTONDOWN:
            drag_state["active"] = True
            drag_state["x0"] = drag_state["x1"] = x
            drag_state["y0"] = drag_state["y1"] = y
        elif event == cv2.EVENT_MOUSEMOVE and drag_state["active"]:
            drag_state["x1"], drag_state["y1"] = x, y
        elif event == cv2.EVENT_RBUTTONUP and drag_state["active"]:
            drag_state["active"] = False
            x_a, x_b = sorted((drag_state["x0"], x))
            y_a, y_b = sorted((drag_state["y0"], y))
            if (x_b - x_a) >= 16 and (y_b - y_a) >= 16:
                with state_lock:
                    custom_roi_rel = (
                        max(0.0, min(0.98, x_a / float(dw))),
                        max(0.0, min(0.98, y_a / float(dh))),
                        max(0.02, min(1.0, x_b / float(dw))),
                        max(0.02, min(1.0, y_b / float(dh))),
                    )
                print("\n[LIVE XEM] Đã khoanh VÙNG HỒ mới thành công!")

    mss_factory = getattr(mss, "MSS", None) or mss.mss
    with mss_factory() as sct:
        while not stop_event.is_set():
            if not live_enabled:
                if window_open:
                    try:
                        cv2.destroyWindow(LIVE_WIN_NAME)
                        cv2.waitKey(1)
                    except Exception:
                        pass
                    window_open = False
                    exclude_applied = False
                time.sleep(0.08)
                continue

            if not window_open:
                cv2.namedWindow(LIVE_WIN_NAME, cv2.WINDOW_NORMAL)
                cv2.resizeWindow(LIVE_WIN_NAME, 860, 484)
                cv2.setMouseCallback(LIVE_WIN_NAME, _on_mouse)
                window_open = True
                exclude_applied = False

            try:
                hwnd, (cx, cy), roi_mon, fish_scale, vp = resolve_targets(sct)
                vx, vy, vw, vh = vp["left"], vp["top"], vp["width"], vp["height"]
                raw = np.asarray(sct.grab({"left": vx, "top": vy, "width": vw, "height": vh}))[:, :, :3]

                disp_s = min(1.0, 960.0 / float(max(1, vw)))
                dw = max(64, int(round(vw * disp_s)))
                dh = max(64, int(round(vh * disp_s)))
                vis = cv2.resize(raw, (dw, dh), interpolation=cv2.INTER_AREA) if disp_s < 0.99 else raw.copy()
                drag_state["disp_w"], drag_state["disp_h"] = dw, dh

                rx0 = max(0, roi_mon["left"] - vx)
                ry0 = max(0, roi_mon["top"] - vy)
                rx1 = min(vw, rx0 + roi_mon["width"])
                ry1 = min(vh, ry0 + roi_mon["height"])
                roi_patch = raw[ry0:ry1, rx0:rx1] if (rx1 > rx0 + 10 and ry1 > ry0 + 10) else None
                lake_on = is_minigame_active(roi_patch, fish_scale) if roi_patch is not None else False
                fish_pt = (
                    find_target_fish(roi_patch, vx + rx0, vy + ry0, rx1 - rx0, ry1 - ry0, scale=fish_scale)
                    if (lake_on and roi_patch is not None)
                    else None
                )

                vcx, vcy = int(round((cx - vx) * disp_s)), int(round((cy - vy) * disp_s))
                cv2.circle(vis, (vcx, vcy), 10, (220, 60, 255), 2, cv2.LINE_AA)
                cv2.drawMarker(vis, (vcx, vcy), (120, 255, 255), cv2.MARKER_CROSS, 20, 2)
                cv2.putText(vis, f"CONFIRM ({cx},{cy})", (vcx + 12, max(18, vcy - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (220, 60, 255), 2)

                bx1, by1 = int(round((roi_mon["left"] - vx) * disp_s)), int(round((roi_mon["top"] - vy) * disp_s))
                bx2, by2 = int(round((roi_mon["left"] + roi_mon["width"] - vx) * disp_s)), int(round((roi_mon["top"] + roi_mon["height"] - vy) * disp_s))
                l_col = (0, 255, 110) if lake_on else (255, 210, 40)
                cv2.rectangle(vis, (bx1, by1), (bx2, by2), l_col, 2)
                cv2.putText(vis, "HO NUOC: CO!" if lake_on else "VUNG HO", (bx1, max(18, by1 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.52, l_col, 2)

                if fish_pt is not None:
                    vfx, vfy = int(round((fish_pt[0] - vx) * disp_s)), int(round((fish_pt[1] - vy) * disp_s))
                    cv2.circle(vis, (vfx, vfy), 10, (0, 255, 255), 2, cv2.LINE_AA)
                    cv2.drawMarker(vis, (vfx, vfy), (0, 70, 255), cv2.MARKER_CROSS, 18, 2)

                if drag_state["active"]:
                    cv2.rectangle(vis, (drag_state["x0"], drag_state["y0"]), (drag_state["x1"], drag_state["y1"]), (0, 255, 136), 2)

                hdr = f"MAN {vp['mon_idx']} ({vw}x{vh}) | {'AUTO: ON' if running else 'AUTO: PAUSED'} | F7: Doi Man | F9: Reset"
                cv2.putText(vis, hdr, (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 3, cv2.LINE_AA)
                cv2.putText(vis, hdr, (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (80, 240, 255), 1, cv2.LINE_AA)

                cv2.imshow(LIVE_WIN_NAME, vis)
                if not exclude_applied and sys.getwindowsversion().build >= 19041:
                    live_hwnd = int(user32.FindWindowW(None, LIVE_WIN_NAME) or 0)
                    if live_hwnd:
                        user32.SetWindowDisplayAffinity(live_hwnd, 0x00000011)
                        exclude_applied = True

                if cv2.waitKey(1) & 0xFF == 27:
                    live_enabled = False
                if cv2.getWindowProperty(LIVE_WIN_NAME, cv2.WND_PROP_VISIBLE) < 1:
                    live_enabled = False
            except Exception:
                pass

            time.sleep(0.075)

    if window_open:
        try:
            cv2.destroyAllWindows()
        except Exception:
            pass


# ================= 7. LẮNG NGHE PHÍM NÓNG (F6 / F7 / F8 / F9 / END) =================
def hotkey_listener() -> None:
    global running, live_enabled, selected_monitor_idx, custom_confirm_rel, custom_roi_rel
    prev_f6 = prev_f7 = prev_f8 = prev_f9 = False

    mss_factory = getattr(mss, "MSS", None) or mss.mss
    with mss_factory() as hk_sct:
        while not stop_event.is_set():
            d6 = bool(user32.GetAsyncKeyState(VK_F6) & 0x8000)
            if d6 and not prev_f6:
                running = not running
                if running:
                    print("\n[+] AUTO CÂU CÁ V3: ĐÃ BẬT -> Bắt đầu quy trình tự động...")
                else:
                    print("\n[-] AUTO CÂU CÁ V3: ĐÃ TẠM DỪNG (Nhấn F6 để tiếp tục)...")
            prev_f6 = d6

            d7 = bool(user32.GetAsyncKeyState(VK_F7) & 0x8000)
            if d7 and not prev_f7:
                mons = ensure_fresh_monitors(hk_sct, force=True)
                with state_lock:
                    selected_monitor_idx = (selected_monitor_idx + 1) % (len(mons) + 1)
                    cur_m = selected_monitor_idx
                if cur_m == 0:
                    print("\n[ĐA MÀN HÌNH] Chế độ: TỰ ĐỘNG BÁM THEO CỬA SỔ FIVEM")
                else:
                    mi = mons[cur_m - 1]
                    print(f"\n[ĐA MÀN HÌNH] Đã chuyển sang: MÀN {cur_m} ({mi['width']}x{mi['height']} tại {mi['left']},{mi['top']})")
            prev_f7 = d7

            d8 = bool(user32.GetAsyncKeyState(VK_F8) & 0x8000)
            if d8 and not prev_f8:
                live_enabled = not live_enabled
                state_txt = "ĐÃ MỞ cửa sổ LIVE XEM" if live_enabled else "ĐÃ ĐÓNG cửa sổ LIVE XEM"
                print(f"\n[LIVE XEM] {state_txt}!")
            prev_f8 = d8

            d9 = bool(user32.GetAsyncKeyState(VK_F9) & 0x8000)
            if d9 and not prev_f9:
                with state_lock:
                    custom_confirm_rel = None
                    custom_roi_rel = None
                print("\n[AUTO-SCALE] Đã đặt lại tọa độ Confirm & Vùng Hồ về tự động theo màn hình!")
            prev_f9 = d9

            if bool(user32.GetAsyncKeyState(VK_END) & 0x8000):
                print("\n[!] Đang đóng tool hoàn toàn...")
                stop_event.set()
                break

            time.sleep(0.025)


def main() -> None:
    print("==========================================================================")
    print("  FIVEM AUTO CÂU CÁ TOÀN DIỆN - V3 PRO (ĐA MÀN HÌNH + AUTO-SCALE + LIVE)")
    print("==========================================================================")

    mss_factory = getattr(mss, "MSS", None) or mss.mss
    with mss_factory() as sct:
        mons = ensure_fresh_monitors(sct, force=True)
        print(f"[*] Phát hiện {len(mons)} màn hình:")
        for idx, m in enumerate(mons, start=1):
            pri = " (Màn Chính)" if (m.get("is_primary") or (m["left"] == 0 and m["top"] == 0)) else ""
            print(f"    - Màn {idx}: {m['width']}x{m['height']} tại ({m['left']}, {m['top']}){pri}")

        hwnd0, (cx0, cy0), roi0, _sc0, vp0 = resolve_targets(sct)
        if hwnd0:
            print(f"[OK] Đã kết nối FiveM: {vp0['title']} | Màn {vp0['mon_idx']} ({vp0['width']}x{vp0['height']})")
        else:
            print(f"[!] Chưa mở FiveM -> Tạm dùng Màn {vp0['mon_idx']} ({vp0['width']}x{vp0['height']})")
        print(f"    -> Confirm Auto-Scale : ({cx0}, {cy0})")
        print(f"    -> Vùng hồ Auto-Scale : ({roi0['left']}, {roi0['top']}) [{roi0['width']}x{roi0['height']}]")

        print("\n----------------------- PHÍM NÓNG ĐIỀU KHIỂN -----------------------")
        print("  F6  : BẬT / DỪNG AUTO CÂU CÁ")
        print("  F7  : ĐỔI MÀN HÌNH QUÉT (Tự động theo FiveM -> Màn 1 -> Màn 2...)")
        print("  F8  : BẬT / TẮT CỬA SỔ LIVE XEM (Click Trái=Confirm, Kéo Phải=Hồ)")
        print("  F9  : ĐẶT LẠI TỌA ĐỘ VỀ AUTO-SCALE MẶC ĐỊNH")
        print("  END : THOÁT TOOL HOÀN TOÀN")
        print("--------------------------------------------------------------------")
        print("Nhấn F8 để xem LIVE màn hình đang quét, hoặc nhấn F6 để bắt đầu câu!\n")

        threading.Thread(target=hotkey_listener, daemon=True).start()
        threading.Thread(target=live_preview_worker, daemon=True).start()

        while not stop_event.is_set():
            if not running:
                time.sleep(0.05)
                continue

            target_hwnd, (cx, cy), roi_mon, fish_scale, vp = resolve_targets(sct)

            print(f"\n[1] Bấm phím '4' (Màn {vp['mon_idx']} {vp['width']}x{vp['height']})...")
            execute_step_with_blink(target_hwnd, press_key_4)
            if not smart_sleep(WAIT_AFTER_4):
                continue

            target_hwnd, (cx, cy), roi_mon, fish_scale, _ = resolve_targets(sct)
            print(f"[2] Click nút CONFIRM tại ({cx}, {cy})...")
            execute_step_with_blink(target_hwnd, lambda x=cx, y=cy: hardware_click(x, y))
            if not smart_sleep(WAIT_AFTER_CONFIRM):
                continue

            print(f"[3] Chờ hồ nước xuất hiện (tối đa {int(WAIT_FOR_LAKE_TIMEOUT)}s)...")
            lake_detected = False
            check_start = time.time()

            while time.time() - check_start < WAIT_FOR_LAKE_TIMEOUT and running and not stop_event.is_set():
                _, _, roi_mon, fish_scale, _ = resolve_targets(sct)
                frame = np.asarray(sct.grab(roi_mon))[:, :, :3]
                if is_minigame_active(frame, fish_scale):
                    lake_detected = True
                    break
                time.sleep(0.1)

            if lake_detected and running and not stop_event.is_set():
                print("[!] Phát hiện hồ nước câu cá! Bắt đầu bám cá...")
                fishing_minigame_loop(sct)
            elif running and not stop_event.is_set():
                print("[-] Chưa thấy hồ nước trong thời gian chờ, thử lại chu kỳ tiếp...")

            if running and not stop_event.is_set():
                print(f"[4] Nghỉ {WAIT_BETWEEN_CYCLES}s trước chu kỳ câu tiếp theo...")
                smart_sleep(WAIT_BETWEEN_CYCLES)

    print("\nĐã thoát chương trình.")


if __name__ == "__main__":
    main()
