"""Auto Nhấn Phím E (Mở Rác) turn worker (100% original logic + unified FiveM window & hardware key tap)."""
from __future__ import annotations

import time
from typing import Callable, Optional

import pydirectinput

from .win32_utils import (
    BaseTurnWorker,
    force_activate_window,
    hardware_key_tap,
    resolve_fivem_viewport,
    user32,
)

pydirectinput.FAILSAFE = False


class MoRacTurnWorker(BaseTurnWorker):
    def __init__(
        self,
        on_log: Callable[[str], None],
        on_status: Callable[[str, str, str], None],
        on_progress: Optional[Callable[[float, float], None]] = None,
    ):
        super().__init__(on_log, on_status)
        self.on_progress = on_progress  # (fraction 0..1, remain_seconds)
        self.interval_seconds = 5.0
        self.key_hold_time = 0.15
        self.press_count = 0

    def _cleanup(self) -> None:
        try:
            pydirectinput.keyUp("e", _pause=False)
        except Exception:
            pass
        if self.on_progress:
            self.on_progress(0.0, 0.0)

    def _press_e_direct(self, target_hwnd: int) -> bool:
        force_activate_window(target_hwnd, wait_sec=0.03)
        if self.stop_event.is_set() or user32.GetForegroundWindow() != target_hwnd:
            return False
        # Gửi đồng thời Virtual-Key + ScanCode cho phím E (VK=0x45, Scan=0x12) giữ đúng 0.15s
        return hardware_key_tap(0x45, 0x12, hold=self.key_hold_time)

    def _run(self) -> None:
        vp0 = resolve_fivem_viewport()
        target_hwnd = vp0["hwnd"]
        if target_hwnd:
            self.on_log(
                f"[Mở Rác] Đã kết nối FiveM ({vp0['title']}) | Màn {vp0['mon_idx']} {vp0['width']}x{vp0['height']}"
            )
        while not self.stop_event.is_set():
            target_hwnd = resolve_fivem_viewport()["hwnd"]
            if not target_hwnd:
                self.on_status("Đang chờ cửa sổ FiveM…", "#fbbf24", "")
                self.stop_event.wait(0.25)
                continue
            if not self._press_e_direct(target_hwnd):
                self.on_status("Gửi phím E chưa thành công", "#fbbf24", "Kiểm tra focus và quyền chạy của FiveM")
                self.stop_event.wait(0.25)
                continue

            # 1. Bấm phím E
            self.press_count += 1
            self.on_log(f"[LẦN {self.press_count}] -> ĐÃ BẤM PHÍM 'E'!")
            self.on_status(
                f"Đã bấm phím E (lần #{self.press_count})",
                "#f1c40f",
                f"Chu kỳ: {self.interval_seconds:.1f}s  |  Tổng lần bấm: {self.press_count}",
            )

            # 2. Đếm ngược tới lần bấm tiếp theo
            interval = max(0.3, float(self.interval_seconds))
            start_time = time.monotonic()
            while not self.stop_event.is_set():
                elapsed = time.monotonic() - start_time
                if elapsed >= interval:
                    break
                remain = max(0.0, interval - elapsed)
                frac = min(1.0, elapsed / interval)
                if self.on_progress:
                    self.on_progress(frac, remain)
                self.on_status(
                    f"Chờ {remain:.1f}s tới lần bấm E tiếp theo...",
                    "#2ecc71",
                    f"Chu kỳ: {interval:.1f}s  |  Tổng lần bấm: {self.press_count}",
                )
                self.stop_event.wait(min(0.08, remain))

            if self.on_progress and not self.stop_event.is_set():
                self.on_progress(1.0, 0.0)
