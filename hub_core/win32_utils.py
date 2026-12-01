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


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def create_mss():
    factory = getattr(mss, "MSS", None) or mss.mss
    return factory()


def grab_bgr(sct, region: dict) -> Optional[np.ndarray]:
    try:
        return np.array(sct.grab(region))[:, :, :3]
    except Exception:
        return None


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


def find_fivem_window() -> tuple[Optional[int], str]:
    """Find FiveM / GTA game window handle and title reliably (never matching Discord/Chrome/Hub)."""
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
                found.append((is_grc, w * h, hwnd, title or "FiveM (grcWindow)"))
        return True

    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows(proc(cb), 0)
    if not found:
        return None, ""
    found.sort(reverse=True)
    return found[0][2], found[0][3]


def get_game_rect(hwnd: Optional[int]) -> tuple[int, int, int, int]:
    """Return (left, top, width, height) of the FiveM client area, or virtual screen fallback."""
    if hwnd and user32.IsWindow(hwnd) and not user32.IsIconic(hwnd):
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
        self._running = False

    @property
    def is_running(self) -> bool:
        return self._running and self._thread is not None and self._thread.is_alive()

    def validate_before_start(self) -> Optional[str]:
        """Return an error string if unable to start, otherwise None."""
        return None

    def start(self) -> tuple[bool, str]:
        if self.is_running:
            return True, ""
        err = self.validate_before_start()
        if err:
            return False, err
        self.stop_event.clear()
        self._running = True
        self._thread = threading.Thread(target=self._wrapped_run, daemon=True)
        self._thread.start()
        return True, ""

    def stop(self) -> None:
        self._running = False
        self.stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._cleanup()

    def _wrapped_run(self) -> None:
        timer_boosted = False
        try:
            try:
                ctypes.windll.winmm.timeBeginPeriod(1)
                timer_boosted = True
            except Exception:
                pass
            self._run()
        except Exception as exc:
            self.on_log(f"[LỖI] {exc}")
            self.on_status(f"Lỗi: {exc}", "#ff5555", "")
        finally:
            self._running = False
            self._cleanup()
            if timer_boosted:
                try:
                    ctypes.windll.winmm.timeEndPeriod(1)
                except Exception:
                    pass

    def _run(self) -> None:
        raise NotImplementedError

    def _cleanup(self) -> None:
        pass
