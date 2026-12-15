"""Shared Win32, DPI, FiveM window, and MSS helpers for Map Turn Hub."""
from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes
from typing import Callable, Optional

import mss
import numpy as np

# Để Qt6 tự thiết lập DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2;
# chỉ fallback thiết lập DPI nếu chạy không có PySide6.
if "PySide6" not in __import__("sys").modules:
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

VK_F3 = 0x72
VK_F4 = 0x73
VK_F9 = 0x78
VK_F10 = 0x79
VK_OEM_4 = 0xDB  # '['
VK_OEM_6 = 0xDD  # ']'
VK_END = 0x23
VK_ESCAPE = 0x1B

# Các phím mà bản thân 6 turn tự bấm vào game -> chặn gán làm phím Bật/Tắt để không bị tự tắt vòng lặp
RESERVED_BOT_VKS: dict[int, str] = {
    0x45: "E",
    0x57: "W",
    0x41: "A",
    0x53: "S",
    0x44: "D",
    0x51: "Q",
    0x31: "1",
    0x32: "2",
    0x34: "4",
    0x20: "SPACE",
    0x09: "TAB",
    0x26: "UP",
    0x28: "DOWN",
    0x25: "LEFT",
    0x27: "RIGHT",
}

HOTKEY_VK_NAMES: dict[int, str] = {
    0x04: "MouseGiữa",
    0x05: "Mouse4",
    0x06: "Mouse5",
    0x13: "Pause",
    0x14: "CapsLock",
    0x21: "PageUp",
    0x22: "PageDown",
    0x23: "END",
    0x24: "HOME",
    0x2D: "INSERT",
    0x2E: "DELETE",
    0x60: "Num0",
    0x61: "Num1",
    0x62: "Num2",
    0x63: "Num3",
    0x64: "Num4",
    0x65: "Num5",
    0x66: "Num6",
    0x67: "Num7",
    0x68: "Num8",
    0x69: "Num9",
    0x6A: "Num*",
    0x6B: "Num+",
    0x6D: "Num-",
    0x6E: "Num.",
    0x6F: "Num/",
    0x70: "F1",
    0x71: "F2",
    0x72: "F3",
    0x73: "F4",
    0x74: "F5",
    0x75: "F6",
    0x76: "F7",
    0x77: "F8",
    0x78: "F9",
    0x79: "F10",
    0x7A: "F11",
    0x7B: "F12",
    0xBA: ";",
    0xBB: "=",
    0xBC: ",",
    0xBD: "-",
    0xBE: ".",
    0xBF: "/",
    0xC0: "~",
    0xDB: "[",
    0xDC: "\\",
    0xDD: "]",
    0xDE: "'",
}
for _vk_num in range(0x30, 0x3A):
    if _vk_num not in RESERVED_BOT_VKS:
        HOTKEY_VK_NAMES[_vk_num] = chr(_vk_num)
for _vk_chr in range(0x41, 0x5B):
    if _vk_chr not in RESERVED_BOT_VKS:
        HOTKEY_VK_NAMES[_vk_chr] = chr(_vk_chr)


def vk_to_name(vk: int, fallback: str = "F3") -> str:
    key = int(vk)
    return HOTKEY_VK_NAMES.get(key, RESERVED_BOT_VKS.get(key, fallback))


def poll_hotkey_capture() -> tuple[str, int, str]:
    """
    Quét phím/nút chuột người dùng vừa bấm trong hộp thoại Đổi Phím Nóng.
    Trả về:
      - ("cancel", 0, "") nếu bấm ESC
      - ("reserved", vk, key_name) nếu bấm trúng phím đang dùng bởi game/bot
      - ("ok", vk, key_name) nếu hợp lệ
      - ("none", 0, "") nếu chưa bấm gì
    """
    if user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000:
        return "cancel", 0, ""
    for r_vk, r_name in RESERVED_BOT_VKS.items():
        if user32.GetAsyncKeyState(r_vk) & 0x8000:
            return "reserved", r_vk, r_name
    for vk, name in HOTKEY_VK_NAMES.items():
        if user32.GetAsyncKeyState(vk) & 0x8000:
            return "ok", vk, name
    return "none", 0, ""


def set_window_exclude_from_capture(hwnd: int, exclude: bool = True) -> bool:
    """Ẩn cửa sổ khỏi ảnh chụp MSS/BitBlt (chỉ bật trên Windows 10 2004+ build >= 19041 để tránh bị đen khung trên Win cũ)."""
    if not hwnd:
        return False
    try:
        import sys as _sys
        if _sys.getwindowsversion().build < 19041:
            return False
        # WDA_EXCLUDEFROMCAPTURE = 0x00000011, WDA_NONE = 0x00000000
        return bool(user32.SetWindowDisplayAffinity(int(hwnd), 0x00000011 if exclude else 0x00000000))
    except Exception:
        return False


def make_window_clickthrough(hwnd: int, exclude_from_capture: bool = True) -> None:
    """Biến cửa sổ Mini HUD thành lớp phủ trong suốt xuyên chuột 100%, không cướp focus và tàng hình với MSS."""
    if not hwnd:
        return
    try:
        GWL_EXSTYLE = -20
        WS_EX_LAYERED = 0x00080000
        WS_EX_TRANSPARENT = 0x00000020
        WS_EX_TOOLWINDOW = 0x00000080
        WS_EX_NOACTIVATE = 0x08000000
        cur_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(
            hwnd,
            GWL_EXSTYLE,
            cur_style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
        )
        if exclude_from_capture:
            set_window_exclude_from_capture(hwnd, True)
    except Exception:
        pass


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def create_mss():
    factory = getattr(mss, "MSS", None) or mss.mss
    return factory()


def grab_bgra(sct, region: dict) -> Optional[np.ndarray]:
    """Return a view over the MSS screenshot buffer."""
    try:
        return np.asarray(sct.grab(region))
    except Exception:
        return None


def grab_bgr(sct, region: dict) -> Optional[np.ndarray]:
    bgra = grab_bgra(sct, region)
    return bgra[:, :, :3] if bgra is not None else None


_NON_GAME_CLASSES = {
    "Chrome_WidgetWin_1",
    "Chrome_WidgetWin_0",
    "MozillaWindowClass",
    "CabinetWClass",
    "ConsoleWindowClass",
    "CASCADIA_HOSTING_WINDOW_CLASS",
    "ApplicationFrameWindow",
    "Qt662QWindowIcon",
    "Qt670QWindowIcon",
    "Qt672QWindowIcon",
    "Qt680QWindowIcon",
}


_LAST_ENUM_TIME = 0.0
_LAST_ENUM_RESULT: tuple[Optional[int], str] = (None, "")
_LAST_GRC_TIME = 0.0
_LAST_GRC_HWND = 0
_LAST_GRC_TITLE = ""
_VP_CACHE: dict[tuple, tuple[float, dict]] = {}
_GLOBAL_MONITOR_IDX: int = 0  # 0 = Tự động (bám theo cửa sổ FiveM), 1..N = Ép cứng Màn 1..N
_LAST_DISPLAY_TOPOLOGY: tuple[int, ...] = ()
_CACHED_MONITORS_FALLBACK: list[dict] = []


def _current_display_topology() -> tuple[int, ...]:
    """Đọc nhanh cấu hình màn hình từ bảng RAM của user32 (<0.001ms) để phát hiện cắm/rút/đổi màn nóng."""
    return (
        int(user32.GetSystemMetrics(76)),  # SM_XVIRTUALSCREEN
        int(user32.GetSystemMetrics(77)),  # SM_YVIRTUALSCREEN
        int(user32.GetSystemMetrics(78)),  # SM_CXVIRTUALSCREEN
        int(user32.GetSystemMetrics(79)),  # SM_CYVIRTUALSCREEN
        int(user32.GetSystemMetrics(80)),  # SM_CMONITORS
        int(user32.GetSystemMetrics(0)),   # SM_CXSCREEN
        int(user32.GetSystemMetrics(1)),   # SM_CYSCREEN
    )


def ensure_fresh_monitors(sct=None, force: bool = False) -> list[dict]:
    """
    Đảm bảo danh sách màn hình của MSS luôn mới nhất khi người dùng cắm thêm màn, rút màn,
    đổi độ phân giải hoặc bấm Win+P chuyển màn hình mà không cần khởi động lại Hub!
    """
    global _LAST_DISPLAY_TOPOLOGY, _CACHED_MONITORS_FALLBACK, _LAST_GRC_TIME, _LAST_ENUM_TIME
    topo = _current_display_topology()
    changed = force or (topo != _LAST_DISPLAY_TOPOLOGY)
    if changed:
        _LAST_DISPLAY_TOPOLOGY = topo
        _VP_CACHE.clear()
        _LAST_GRC_TIME = 0.0
        _LAST_ENUM_TIME = 0.0

    if sct is not None:
        if changed and hasattr(sct, "_monitors"):
            try:
                sct._monitors.clear()
            except Exception:
                pass
        mons = [dict(m) for m in sct.monitors[1:]] if len(sct.monitors) > 1 else []
        if mons:
            _CACHED_MONITORS_FALLBACK = mons
        return mons

    if changed or not _CACHED_MONITORS_FALLBACK:
        try:
            with create_mss() as tmp_sct:
                _CACHED_MONITORS_FALLBACK = [dict(m) for m in tmp_sct.monitors[1:]] if len(tmp_sct.monitors) > 1 else []
        except Exception:
            pass
    return list(_CACHED_MONITORS_FALLBACK)


def list_all_monitors(sct=None, force_refresh: bool = False) -> list[tuple[int, dict, bool]]:
    """Trả về danh sách [(mon_idx_1based, mon_dict, is_primary), ...] luôn cập nhật mới nhất."""
    mons = ensure_fresh_monitors(sct, force=force_refresh)
    result: list[tuple[int, dict, bool]] = []
    for idx, m in enumerate(mons, start=1):
        is_pri = bool(m.get("is_primary")) or (int(m.get("left", 0)) == 0 and int(m.get("top", 0)) == 0)
        result.append((idx, dict(m), is_pri))
    return result


def set_global_monitor_idx(mon_idx: int) -> None:
    """Thiết lập màn hình mục tiêu dùng chung cho toàn bộ Hub (0 = Tự động theo FiveM, 1..N = Màn cụ thể)."""
    global _GLOBAL_MONITOR_IDX
    new_val = max(0, int(mon_idx or 0))
    if new_val != _GLOBAL_MONITOR_IDX:
        _GLOBAL_MONITOR_IDX = new_val
        _VP_CACHE.clear()


def get_global_monitor_idx() -> int:
    return _GLOBAL_MONITOR_IDX


def find_fivem_window() -> tuple[Optional[int], str]:
    """Find FiveM / GTA game window handle and title reliably in <0.005ms (never matching Discord/Chrome/Hub)."""
    global _LAST_ENUM_TIME, _LAST_ENUM_RESULT, _LAST_GRC_TIME, _LAST_GRC_HWND, _LAST_GRC_TITLE

    now = time.perf_counter()
    if _LAST_GRC_HWND and (now - _LAST_GRC_TIME) < 0.25:
        if user32.IsWindowVisible(_LAST_GRC_HWND) and not user32.IsIconic(_LAST_GRC_HWND):
            return _LAST_GRC_HWND, _LAST_GRC_TITLE

    # Fast-path (<0.01ms): FiveM / GTA V engine always uses class 'grcWindow'
    grc = int(user32.FindWindowW("grcWindow", None) or 0)
    if grc and user32.IsWindowVisible(grc) and not user32.IsIconic(grc):
        r = wintypes.RECT()
        if user32.GetWindowRect(grc, ctypes.byref(r)) and (r.right - r.left) > 300 and (r.bottom - r.top) > 200:
            if grc != _LAST_GRC_HWND or not _LAST_GRC_TITLE:
                n = user32.GetWindowTextLengthW(grc)
                buf = ctypes.create_unicode_buffer(n + 1)
                if n > 0:
                    user32.GetWindowTextW(grc, buf, n + 1)
                _LAST_GRC_TITLE = buf.value or "FiveM (grcWindow)"
            _LAST_GRC_HWND = grc
            _LAST_GRC_TIME = now
            return grc, _LAST_GRC_TITLE

    # Throttled EnumWindows fallback (at most 2x/sec when game is closed so fast scan loops use 0% CPU)
    if (now - _LAST_ENUM_TIME) < 0.45:
        cached_hwnd, cached_title = _LAST_ENUM_RESULT
        if cached_hwnd and user32.IsWindowVisible(cached_hwnd) and not user32.IsIconic(cached_hwnd):
            return cached_hwnd, cached_title
        if cached_hwnd is None:
            return None, ""

    found = []
    cur_pid = kernel32.GetCurrentProcessId()

    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True

        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == cur_pid:
            return True

        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        cname = cls.value

        n = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        if n > 0:
            user32.GetWindowTextW(hwnd, buf, n + 1)
        title = buf.value
        t = title.lower()

        is_grc = cname == "grcWindow"
        is_fivem_title = (
            ("fivem" in t)
            and cname not in _NON_GAME_CLASSES
            and not cname.startswith("Qt6")
        )
        if is_grc or is_fivem_title:
            r = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            w = r.right - r.left
            h = r.bottom - r.top
            if w > 300 and h > 200:
                found.append((is_grc, w * h, int(hwnd), title or "FiveM (grcWindow)"))
        return True

    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows(proc(cb), 0)
    _LAST_ENUM_TIME = now
    if not found:
        _LAST_ENUM_RESULT = (None, "")
        return None, ""
    found.sort(reverse=True)
    _LAST_ENUM_RESULT = (found[0][2], found[0][3])
    return _LAST_ENUM_RESULT


def get_client_screen_rect(hwnd: Optional[int]) -> Optional[tuple[int, int, int, int]]:
    """Return exact inner client canvas (left, top, width, height) of hwnd, excluding Windowed titlebars/borders."""
    if hwnd and user32.IsWindow(hwnd) and not user32.IsIconic(hwnd):
        r = wintypes.RECT()
        if user32.GetClientRect(hwnd, ctypes.byref(r)) and r.right > 300 and r.bottom > 200:
            pt = wintypes.POINT()
            if user32.ClientToScreen(hwnd, ctypes.byref(pt)):
                return int(pt.x), int(pt.y), int(r.right), int(r.bottom)
    return None


def get_game_rect(hwnd: Optional[int]) -> tuple[int, int, int, int]:
    """Return (left, top, width, height) of the FiveM client area, or Primary Monitor fallback (never 2-screen span)."""
    crect = get_client_screen_rect(hwnd)
    if crect is not None:
        return crect
    # Fallback to primary monitor (0, 0, SM_CXSCREEN, SM_CYSCREEN) rather than multi-monitor virtual span
    pw = max(640, int(user32.GetSystemMetrics(0)))
    ph = max(480, int(user32.GetSystemMetrics(1)))
    return 0, 0, pw, ph


def resolve_fivem_viewport(
    sct=None,
    monitor_idx: int = 0,
    custom_region: Optional[dict] = None,
) -> dict:
    """
    Bộ định vị & Auto-Scale cửa sổ FiveM dùng chung cho TẤT CẢ 8 turn:
    - Tự phát hiện cắm/rút/đổi màn hình nóng (<0.001ms) và xóa cache MSS cũ ngay lập tức.
    - Hỗ trợ chọn màn hình toàn cục (_GLOBAL_MONITOR_IDX) hoặc từng turn (monitor_idx).
    - Có bộ đệm TTL 45ms giúp các vòng quét tốc độ cao (300-1000Hz) đạt 0% CPU overhead mà vẫn bám cửa sổ tức thì.
    """
    topo = _current_display_topology()
    if topo != _LAST_DISPLAY_TOPOLOGY:
        ensure_fresh_monitors(sct, force=True)

    eff_idx = int(monitor_idx) if int(monitor_idx or 0) > 0 else _GLOBAL_MONITOR_IDX
    now_vp = time.perf_counter()
    c_key = (
        eff_idx,
        topo,
        (
            int(custom_region["left"]),
            int(custom_region["top"]),
            int(custom_region["width"]),
            int(custom_region["height"]),
        )
        if (custom_region and custom_region.get("width", 0) >= 15 and custom_region.get("height", 0) >= 15)
        else None,
        sct is not None,
    )
    cached_entry = _VP_CACHE.get(c_key)
    if cached_entry is not None and (now_vp - cached_entry[0]) < 0.045:
        return cached_entry[1]

    vp = _resolve_fivem_viewport_uncached(sct, eff_idx, custom_region)
    if len(_VP_CACHE) > 24:
        _VP_CACHE.clear()
    _VP_CACHE[c_key] = (now_vp, vp)
    return vp


def get_monitor_dpi_scale(px: int, py: int) -> float:
    """Đọc tỉ lệ DPI thực của màn hình chứa điểm (px, py) (VD: 1.0 cho 100%, 1.25 cho màn Laptop 125%, 1.5 cho 150%)."""
    try:
        pt = wintypes.POINT(int(px), int(py))
        hmon = user32.MonitorFromPoint(pt, 2)  # MONITOR_DEFAULTTONEAREST = 2
        if hmon:
            dpi_x = ctypes.c_uint(96)
            dpi_y = ctypes.c_uint(96)
            if ctypes.windll.shcore.GetDpiForMonitor(hmon, 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y)) == 0:
                return round(max(1.0, min(2.5, float(dpi_x.value) / 96.0)), 3)
    except Exception:
        pass
    return 1.0


def _resolve_fivem_viewport_uncached(
    sct=None,
    monitor_idx: int = 0,
    custom_region: Optional[dict] = None,
) -> dict:
    mons = ensure_fresh_monitors(sct, force=False)
    virt = None
    if sct is not None and len(sct.monitors) > 0:
        virt = sct.monitors[0]
    elif mons:
        vx1 = min(m["left"] for m in mons)
        vy1 = min(m["top"] for m in mons)
        vx2 = max(m["left"] + m["width"] for m in mons)
        vy2 = max(m["top"] + m["height"] for m in mons)
        virt = {"left": vx1, "top": vy1, "width": vx2 - vx1, "height": vy2 - vy1}

    hwnd, title = find_fivem_window()
    crect = get_client_screen_rect(hwnd)

    def _clamp_to_virt(l: int, t: int, w: int, h: int) -> tuple[int, int, int, int]:
        if virt is None:
            return l, t, max(64, w), max(64, h)
        vx1, vy1 = virt["left"], virt["top"]
        vx2, vy2 = vx1 + virt["width"], vy1 + virt["height"]
        cl = max(vx1, min(vx2 - 64, l))
        ct = max(vy1, min(vy2 - 64, t))
        cw = max(64, min(vx2 - cl, w - (cl - l)))
        ch = max(64, min(vy2 - ct, h - (ct - t)))
        return cl, ct, cw, ch

    def _mon_index_for_point(px: int, py: int) -> int:
        for i, m in enumerate(mons, start=1):
            if m["left"] <= px < m["left"] + m["width"] and m["top"] <= py < m["top"] + m["height"]:
                return i
        return 1

    def _make_vp(l: int, t: int, w: int, h: int, m_idx: int, hw: Optional[int], tt: str) -> dict:
        dpr = get_monitor_dpi_scale(int(l) + int(w) // 2, int(t) + int(h) // 2)
        return {
            "left": int(l),
            "top": int(t),
            "width": int(w),
            "height": int(h),
            "hwnd": hw,
            "title": tt,
            "mon_idx": int(m_idx),
            "mon_count": max(1, len(mons)),
            "dpr": dpr,
            "sx": w / 1920.0,
            "sy": h / 1080.0,
            "ui_scale": max(0.45, min(2.5, h / 1080.0)),
        }

    # 1) Nếu người dùng ÉP CỨNG Màn hình 1..N (khi đổi sang màn phụ / stream / Parsec / nhiều màn)
    idx = int(monitor_idx or 0)
    if 1 <= idx <= len(mons):
        m = mons[idx - 1]
        # Nếu cửa sổ FiveM cũng đang nằm trên đúng màn hình này (ví dụ Windowed 1280x720) -> lấy sát khung FiveM!
        if crect is not None:
            gx, gy, gw, gh = crect
            gcx, gcy = gx + gw // 2, gy + gh // 2
            if m["left"] <= gcx < m["left"] + m["width"] and m["top"] <= gcy < m["top"] + m["height"]:
                gx, gy, gw, gh = _clamp_to_virt(gx, gy, gw, gh)
                return _make_vp(gx, gy, gw, gh, idx, hwnd, title)
        return _make_vp(m["left"], m["top"], m["width"], m["height"], idx, hwnd, title)

    # 2) Chế độ Tự động (monitor_idx == 0): LUÔN ưu tiên bám theo cửa sổ FiveM thực tế dù kéo sang bất kỳ màn nào!
    #    (Khắc phục triệt để lỗi vùng chọn cũ ở Màn 1 giữ chân tool không chịu nhảy theo FiveM sang Màn 2)
    if crect is not None:
        gx, gy, gw, gh = _clamp_to_virt(*crect)
        m_idx = _mon_index_for_point(gx + gw // 2, gy + gh // 2)
        return _make_vp(gx, gy, gw, gh, m_idx, hwnd, title)

    # 3) Nếu chưa tìm thấy HWND FiveM nhưng có vùng chọn thủ công hợp lệ trên 1 màn hình cụ thể
    if custom_region and custom_region.get("width", 0) >= 15 and custom_region.get("height", 0) >= 15:
        rcx = int(custom_region["left"] + custom_region["width"] // 2)
        rcy = int(custom_region["top"] + custom_region["height"] // 2)
        for i, m in enumerate(mons, start=1):
            if m["left"] <= rcx < m["left"] + m["width"] and m["top"] <= rcy < m["top"] + m["height"]:
                return _make_vp(m["left"], m["top"], m["width"], m["height"], i, None, "")

    # 4) Khi chưa mở FiveM: lấy màn hình chính (Primary Monitor)
    for i, m in enumerate(mons, start=1):
        if m.get("is_primary") or (m["left"] == 0 and m["top"] == 0):
            return _make_vp(m["left"], m["top"], m["width"], m["height"], i, None, "")

    if mons:
        m = mons[0]
        return _make_vp(m["left"], m["top"], m["width"], m["height"], 1, None, "")

    pw = max(640, int(user32.GetSystemMetrics(0)))
    ph = max(480, int(user32.GetSystemMetrics(1)))
    return _make_vp(0, 0, pw, ph, 1, None, "")


def scale_point_1080(vp: dict, x_1080: float, y_1080: float) -> tuple[int, int]:
    """Quy đổi tọa độ điểm gốc 1920x1080 sang đúng vị trí thực tế trên cửa sổ FiveM hiện tại."""
    return (
        int(vp["left"] + round(x_1080 * vp["sx"])),
        int(vp["top"] + round(y_1080 * vp["sy"])),
    )


def scale_nui_point_1080(vp: dict, x_1080: float, y_1080: float) -> tuple[int, int]:
    """
    Quy đổi điểm UI trung tâm NUI/CEF (Câu Cá Confirm, Hồ nước...) chuẩn xác trên MỌI tỷ lệ màn hình:
    - Màn 16:9 (720p, 900p, 1080p, 2K, 4K): khớp 100% như scale_point_1080.
    - Màn Ultrawide 21:9 / 32:9 (2560x1080, 3440x1440): giữ khung 16:9 căn giữa theo chiều cao (không bị kéo dạt ra mép).
    - Màn Laptop 16:10 / 4:3 (1920x1200, 2560x1600, 1280x1024): giữ khung 16:9 căn giữa theo chiều ngang.
    """
    vw = max(1, int(vp["width"]))
    vh = max(1, int(vp["height"]))
    aspect = vw / float(vh)
    if aspect > 1.85:
        s = vh / 1080.0
        cx = vp["left"] + vw * 0.5 + (x_1080 - 960.0) * s
        cy = vp["top"] + y_1080 * s
        return int(round(cx)), int(round(cy))
    if aspect < 1.70:
        s = vw / 1920.0
        cx = vp["left"] + x_1080 * s
        cy = vp["top"] + vh * 0.5 + (y_1080 - 540.0) * s
        return int(round(cx)), int(round(cy))
    return scale_point_1080(vp, x_1080, y_1080)


def scale_nui_rect_1080(
    vp: dict, left_1080: float, top_1080: float, right_1080: float, bottom_1080: float
) -> dict:
    """Quy đổi vùng chữ nhật NUI gốc 1920x1080 chuẩn cho cả màn 16:9, Laptop 16:10 và Ultrawide 21:9."""
    x1, y1 = scale_nui_point_1080(vp, left_1080, top_1080)
    x2, y2 = scale_nui_point_1080(vp, right_1080, bottom_1080)
    vx1, vy1 = vp["left"], vp["top"]
    vx2, vy2 = vx1 + vp["width"], vy1 + vp["height"]
    cl = max(vx1, min(vx2 - 16, x1))
    ct = max(vy1, min(vy2 - 16, y1))
    cw = max(16, min(vx2 - cl, x2 - cl))
    ch = max(16, min(vy2 - ct, y2 - ct))
    return {"left": cl, "top": ct, "width": cw, "height": ch}


def scale_rect_1080(
    vp: dict, left_1080: float, top_1080: float, right_1080: float, bottom_1080: float
) -> dict:
    """Quy đổi hình chữ nhật gốc 1920x1080 sang vùng quét thực tế trên cửa sổ FiveM hiện tại."""
    x1, y1 = scale_point_1080(vp, left_1080, top_1080)
    x2, y2 = scale_point_1080(vp, right_1080, bottom_1080)
    vx1, vy1 = vp["left"], vp["top"]
    vx2, vy2 = vx1 + vp["width"], vy1 + vp["height"]
    cl = max(vx1, min(vx2 - 16, x1))
    ct = max(vy1, min(vy2 - 16, y1))
    cw = max(16, min(vx2 - cl, x2 - cl))
    ch = max(16, min(vy2 - ct, y2 - ct))
    return {"left": cl, "top": ct, "width": cw, "height": ch}


def validate_custom_region(
    custom_reg: Optional[dict],
    sct=None,
    active_vp: Optional[dict] = None,
) -> Optional[dict]:
    """
    Đảm bảo vùng custom người dùng lưu vẫn nằm trong màn hình đang chơi hiện tại:
    - Tránh lỗi khi rút màn phụ / sang máy khác.
    - Nếu truyền active_vp: tự động bỏ qua vùng custom cũ nằm ở màn hình khác khi người chơi đã dời FiveM sang màn mới!
    """
    if not custom_reg or custom_reg.get("width", 0) < 15 or custom_reg.get("height", 0) < 15:
        return None
    rl, rt = int(custom_reg["left"]), int(custom_reg["top"])
    rw, rh = int(custom_reg["width"]), int(custom_reg["height"])
    if sct is not None and len(sct.monitors) > 0:
        ensure_fresh_monitors(sct, force=False)
        v = sct.monitors[0]
        vx1, vy1 = v["left"], v["top"]
        vx2, vy2 = vx1 + v["width"], vy1 + v["height"]
        if rl < vx1 or rt < vy1 or (rl + rw) > vx2 or (rt + rh) > vy2:
            return None
    if active_vp is not None:
        rcx = rl + rw // 2
        rcy = rt + rh // 2
        ax1, ay1 = int(active_vp["left"]), int(active_vp["top"])
        ax2, ay2 = ax1 + int(active_vp["width"]), ay1 + int(active_vp["height"])
        # Tâm vùng custom phải nằm bên trong màn hình/cửa sổ FiveM đang hoạt động (cho phép biên sai số 24px)
        if not (ax1 - 24 <= rcx <= ax2 + 24 and ay1 - 24 <= rcy <= ay2 + 24):
            return None
    return {
        "left": rl,
        "top": rt,
        "width": rw,
        "height": rh,
    }


# ── Shared Hardware SendInput Click & Key Tap (multi-monitor & mixed-DPI safe) ──
_ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class _WIN_MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _WIN_KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _WIN_INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", _WIN_MOUSEINPUT), ("ki", _WIN_KEYBDINPUT)]


class _WIN_INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("union", _WIN_INPUT_UNION)]


def hardware_move_abs(x: int, y: int) -> None:
    vx = user32.GetSystemMetrics(76)
    vy = user32.GetSystemMetrics(77)
    vw = max(1, user32.GetSystemMetrics(78))
    vh = max(1, user32.GetSystemMetrics(79))
    nx = int((x - vx) * 65535 / max(1, vw - 1))
    ny = int((y - vy) * 65535 / max(1, vh - 1))
    inp = _WIN_INPUT(type=0)
    inp.union.mi = _WIN_MOUSEINPUT(dx=nx, dy=ny, mouseData=0, dwFlags=0x0001 | 0x8000 | 0x4000, time=0, dwExtraInfo=0)
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_WIN_INPUT))


def hardware_click(x: int, y: int) -> bool:
    """Click chuột phần cứng chuẩn xác trên mọi màn hình (kể cả tọa độ âm Màn phụ & lệch DPI)."""
    hardware_move_abs(x - 2, y)
    time.sleep(0.025)
    hardware_move_abs(x, y)
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.035)
    down = _WIN_INPUT(type=0)
    down.union.mi = _WIN_MOUSEINPUT(0, 0, 0, 0x0002, 0, 0)
    up = _WIN_INPUT(type=0)
    up.union.mi = _WIN_MOUSEINPUT(0, 0, 0, 0x0004, 0, 0)
    sent_down = user32.SendInput(1, ctypes.byref(down), ctypes.sizeof(_WIN_INPUT))
    try:
        time.sleep(0.045)
    finally:
        sent_up = user32.SendInput(1, ctypes.byref(up), ctypes.sizeof(_WIN_INPUT))
    return bool(sent_down and sent_up)


def hardware_key_tap(vk: int, scan: int, hold: float = 0.05) -> bool:
    """Gửi cặp nhấn và nhả phím kèm Virtual-Key và scan code."""
    down = _WIN_INPUT(type=1)
    down.union.ki = _WIN_KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=0, time=0, dwExtraInfo=0)
    up = _WIN_INPUT(type=1)
    up.union.ki = _WIN_KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=0x0002, time=0, dwExtraInfo=0)
    sent_down = user32.SendInput(1, ctypes.byref(down), ctypes.sizeof(_WIN_INPUT))
    try:
        time.sleep(hold)
    finally:
        sent_up = user32.SendInput(1, ctypes.byref(up), ctypes.sizeof(_WIN_INPUT))
    return bool(sent_down and sent_up)


def force_activate_window(hwnd: Optional[int], wait_sec: float = 0.025) -> None:
    """Safely bring FiveM window to foreground without un-maximizing borderless windows."""
    if not hwnd or not user32.IsWindow(hwnd):
        return
    fg_hwnd = user32.GetForegroundWindow()
    if fg_hwnd == hwnd:
        return

    cur_tid = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None)
    target_tid = user32.GetWindowThreadProcessId(hwnd, None)

    if fg_tid and cur_tid != fg_tid:
        user32.AttachThreadInput(cur_tid, fg_tid, True)
    if target_tid and cur_tid != target_tid:
        user32.AttachThreadInput(cur_tid, target_tid, True)

    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE only if actually minimized
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)

    if target_tid and cur_tid != target_tid:
        user32.AttachThreadInput(cur_tid, target_tid, False)
    if fg_tid and cur_tid != fg_tid:
        user32.AttachThreadInput(cur_tid, fg_tid, False)

    if wait_sec > 0:
        time.sleep(wait_sec)


def restore_user_context(orig_hwnd: Optional[int], orig_x: int, orig_y: int) -> None:
    """Restore previous foreground window and mouse cursor position."""
    if orig_hwnd and user32.IsWindow(orig_hwnd):
        cur_tid = kernel32.GetCurrentThreadId()
        fg_hwnd = user32.GetForegroundWindow()
        fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None)
        if cur_tid != fg_tid:
            user32.AttachThreadInput(cur_tid, fg_tid, True)

        user32.SetForegroundWindow(orig_hwnd)

        if cur_tid != fg_tid:
            user32.AttachThreadInput(cur_tid, fg_tid, False)

    user32.SetCursorPos(orig_x, orig_y)


class BaseTurnWorker:
    """Common lifecycle for all turn workers managed by the unified hub."""

    def __init__(
        self,
        on_log: Callable[[str], None],
        on_status: Callable[[str, str, str], None],
    ):
        self.on_log = on_log
        self.on_status = on_status  # (status_text, color_hex, detail_text)
        self.stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lifecycle_lock = threading.Lock()

    @property
    def is_running(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive()

    def validate_before_start(self) -> Optional[str]:
        """Return an error string if unable to start, otherwise None."""
        return None

    def start(self) -> tuple[bool, str]:
        return self._start_task(self._run, self.validate_before_start)

    def _start_task(
        self, run: Callable[[], None], validate: Optional[Callable[[], Optional[str]]] = None
    ) -> tuple[bool, str]:
        with self._lifecycle_lock:
            if self.is_running:
                if self.stop_event.is_set():
                    return False, "Turn đang dừng."
                return True, ""
            if validate is not None:
                err = validate()
                if err:
                    return False, err
            self.stop_event.clear()
            self._thread = threading.Thread(target=self._wrapped_run, args=(run,), daemon=True)
            self._thread.start()
            return True, ""

    def stop(self) -> None:
        with self._lifecycle_lock:
            self.stop_event.set()

    def _wrapped_run(self, run: Callable[[], None]) -> None:
        timer_boosted = False
        try:
            try:
                timer_boosted = ctypes.windll.winmm.timeBeginPeriod(1) == 0
            except Exception:
                pass
            run()
        except Exception as exc:
            self.on_log(f"[LỖI] {exc}")
            self.on_status(f"Lỗi: {exc}", "#ff5555", "")
        finally:
            try:
                self._cleanup()
            except Exception as exc:
                self.on_log(f"[LỖI] Khi dừng turn: {exc}")
            finally:
                if timer_boosted:
                    ctypes.windll.winmm.timeEndPeriod(1)

    def _run(self) -> None:
        raise NotImplementedError

    def _cleanup(self) -> None:
        pass
