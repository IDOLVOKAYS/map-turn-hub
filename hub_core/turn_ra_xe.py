"""Auto Rã Xe Max (Auto Lăn Chuột Xuống Theo Nhịp) turn worker (ported 1:1 from RA-XE max/lan_chuot.py)."""
from __future__ import annotations

import ctypes
import time
from typing import Callable, Optional

from .win32_utils import BaseTurnWorker, resolve_fivem_viewport, user32

MOUSEEVENTF_WHEEL = 0x0800
WHEEL_DOWN_ONE = (-120) & 0xFFFFFFFF  # -120 = 1 nấc lăn chuột xuống chuẩn Windows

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


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("u", _INPUTUNION)]


def _make_wheel_batch(count: int):
    arr_type = _INPUT * count
    batch = arr_type()
    for i in range(count):
        batch[i].type = 0  # INPUT_MOUSE
        batch[i].u.mi = _MOUSEINPUT(0, 0, WHEEL_DOWN_ONE, MOUSEEVENTF_WHEEL, 0, 0)
    return batch


_INPUT_SIZE = ctypes.sizeof(_INPUT)
_WHEEL_BATCH_CACHE = {n: _make_wheel_batch(n) for n in range(1, 6)}


class RaXeTurnWorker(BaseTurnWorker):
    def __init__(
        self,
        on_log: Callable[[str], None],
        on_status: Callable[[str, str, str], None],
        get_hub_hwnd: Optional[Callable[[], int]] = None,
    ):
        super().__init__(on_log, on_status)
        self.get_hub_hwnd = get_hub_hwnd
        self.notches_per_roll: int = 15
        self.pause_between_rolls: float = 0.50
        self.roll_count: int = 0

    def _do_fast_roll_down(self, total_notches: int) -> None:
        """Thực hiện 1 cú lăn chuột xuống thật nhanh (chia xung 5 nấc / 2ms, dùng sẵn buffer pre-allocated)."""
        remaining = max(1, int(total_notches))
        while remaining > 0 and not self.stop_event.is_set():
            n = 5 if remaining >= 5 else remaining
            user32.SendInput(n, _WHEEL_BATCH_CACHE[n], _INPUT_SIZE)
            remaining -= n
            if remaining > 0:
                time.sleep(0.002)

    def _smart_sleep(self, duration: float) -> bool:
        """Ngưng đúng thời gian quy định nhưng ngắt ngay lập tức nếu bấm dừng."""
        end_t = time.perf_counter() + max(0.02, float(duration))
        while not self.stop_event.is_set():
            rem = end_t - time.perf_counter()
            if rem <= 0:
                return True
            self.stop_event.wait(min(0.010, rem))
        return False

    def _run(self) -> None:
        vp0 = resolve_fivem_viewport()
        if vp0["hwnd"]:
            self.on_log(
                f"[Rã Xe] Kết nối FiveM ({vp0['title']}) | Lăn {self.notches_per_roll} nấc -> "
                f"Ngưng {self.pause_between_rolls:.2f}s"
            )
        else:
            self.on_log(
                f"[Rã Xe] Bắt đầu Auto Lăn Chuột: {self.notches_per_roll} nấc/nhịp -> "
                f"Ngưng {self.pause_between_rolls:.2f}s"
            )

        while not self.stop_event.is_set():
            notches = max(1, int(self.notches_per_roll))
            pause_s = max(0.05, float(self.pause_between_rolls))

            # Nếu người dùng đang bấm chuột chỉnh thanh trượt ngay trên cửa sổ Hub thì tạm nhường, không lăn trúng Hub
            my_hwnd = self.get_hub_hwnd() if self.get_hub_hwnd else 0
            fg_hwnd = int(user32.GetForegroundWindow() or 0)
            if my_hwnd and fg_hwnd == my_hwnd:
                self.on_status(
                    "Tạm nhường chuột (Đang ở cửa sổ Hub)...",
                    "#fbbf24",
                    f"Mức lăn: {notches} nấc  |  Nghỉ: {pause_s:.2f}s  |  Tổng: {self.roll_count}",
                )
                self.stop_event.wait(0.08)
                continue

            # 1. Thực hiện 1 cú lăn chuột xuống siêu tốc
            self._do_fast_roll_down(notches)
            if self.stop_event.is_set():
                break
            self.roll_count += 1
            self.on_status(
                f"Đã lăn xuống {notches} nấc (Lần #{self.roll_count})!",
                "#f1c40f",
                f"Mức lăn: {notches} nấc  |  Nghỉ: {pause_s:.2f}s  |  Tổng: {self.roll_count}",
            )

            # 2. Ngưng đúng chu kỳ trước khi lăn nhịp kế tiếp
            if not self._smart_sleep(pause_s):
                break
            if not self.stop_event.is_set():
                self.on_status(
                    f"Đang lăn theo nhịp ({notches} nấc / {pause_s:.2f}s)...",
                    "#2ecc71",
                    f"Mức lăn: {notches} nấc  |  Nghỉ: {pause_s:.2f}s  |  Tổng: {self.roll_count}",
                )
