"""Auto Nhấn Phím E (Mở Rác) turn worker (ported 1:1 from mo rac/auto_e.py)."""
from __future__ import annotations

import time
from typing import Callable, Optional

import pydirectinput

from .win32_utils import (
    BaseTurnWorker,
    find_fivem_window,
    force_activate_window,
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

    def _press_e_direct(self, target_hwnd: Optional[int]) -> None:
        if target_hwnd:
            force_activate_window(target_hwnd, wait_sec=0.03)
        pydirectinput.keyDown("e", _pause=False)
        time.sleep(self.key_hold_time)
        pydirectinput.keyUp("e", _pause=False)

    def _run(self) -> None:
        target_hwnd, title = find_fivem_window()
        if target_hwnd:
            self.on_log(f"[Mở Rác] Đã kết nối FiveM: {title}")
        else:
            self.on_log("[Mở Rác] Chưa thấy FiveM -> gửi phím vào cửa sổ đang mở.")

        while not self.stop_event.is_set():
            if not target_hwnd or not user32.IsWindow(target_hwnd):
                target_hwnd, _ = find_fivem_window()

            # 1. Bấm phím E
            self.press_count += 1
            self._press_e_direct(target_hwnd)
            self.on_log(f"[LẦN {self.press_count}] -> ĐÃ BẤM PHÍM 'E'!")
            self.on_status(
                f"Đã bấm phím E (lần #{self.press_count})",
                "#f1c40f",
                f"Chu kỳ: {self.interval_seconds:.1f}s  |  Tổng lần bấm: {self.press_count}",
            )

            # 2. Đếm ngược tới lần bấm tiếp theo
            interval = max(0.3, float(self.interval_seconds))
            start_time = time.time()
            while not self.stop_event.is_set():
                elapsed = time.time() - start_time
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
                self.stop_event.wait(0.08)

            if self.on_progress:
                self.on_progress(1.0, 0.0)
