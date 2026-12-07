"""Speed Rhythm PRO V3 turn worker - dùng chung engine với audition/speed_rhythm.py."""
from __future__ import annotations

import importlib.util
import sys
import threading
from pathlib import Path
from typing import Callable, Optional

from .win32_utils import BaseTurnWorker, user32

_ENGINE_PATH = Path(__file__).resolve().parent.parent / "audition" / "speed_rhythm.py"
_spec = importlib.util.spec_from_file_location("speed_rhythm_engine", _ENGINE_PATH)
engine = importlib.util.module_from_spec(_spec)
sys.modules["speed_rhythm_engine"] = engine
_spec.loader.exec_module(engine)

# Re-export cho kiểm thử / tương thích
locate_speed_rhythm_bar = engine.locate_speed_rhythm_bar
detect_laser_local_x = engine.detect_laser_local_x
detect_active_notes = engine.detect_active_notes
is_bar_still_present = engine.is_bar_still_present
format_note_sequence = engine.format_note_sequence
classify_judgment = engine.classify_judgment
_classify_mid_red_arrow = engine._classify_mid_red_arrow
LaserFit = engine.LaserFit
DEFAULT_LATENCY_MS = engine.DEFAULT_LATENCY_MS


class SpeedRhythmTurnWorker(BaseTurnWorker):
    def __init__(
        self,
        on_log: Callable[[str], None],
        on_status: Callable[[str, str, str], None],
        get_hub_hwnd: Optional[Callable[[], int]] = None,
    ):
        super().__init__(on_log, on_status)
        self.get_hub_hwnd = get_hub_hwnd
        # Các thuộc tính cấu hình (engine đọc trực tiếp từ worker này, Auto-Tune ghi ngược lại)
        self.note_latency_ms = DEFAULT_LATENCY_MS
        self.space_latency_ms = DEFAULT_LATENCY_MS
        self.auto_tune = True
        self.limit_high_50pct = False
        self.debug_request = threading.Event()
        self.debug_dir = _ENGINE_PATH.parent
        self._engine = None

    @property
    def turn_count(self) -> int:
        return self._engine.turn_count if self._engine else 0

    def request_debug_capture(self) -> None:
        self.debug_request.set()

    def _cleanup(self) -> None:
        engine.release_all_dance_keys()

    def _is_hub_focused(self) -> bool:
        if not self.get_hub_hwnd:
            return False
        hub_h = self.get_hub_hwnd()
        return bool(hub_h and int(user32.GetForegroundWindow() or 0) == hub_h)

    def _run(self) -> None:
        self._engine = engine.SpeedRhythmEngine(
            settings=self,
            stop_event=self.stop_event,
            log=self.on_log,
            status=self.on_status,
            debug_request=self.debug_request,
            debug_dir=self.debug_dir,
            is_paused=self._is_hub_focused,
        )
        self._engine.run()
