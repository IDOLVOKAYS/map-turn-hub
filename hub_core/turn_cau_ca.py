"""Auto Câu Cá V3 turn worker (100% original V3 logic + automatic FiveM multi-res/multi-monitor Auto-Scale)."""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from functools import lru_cache
from typing import Callable, Optional

import cv2
import numpy as np

from .win32_utils import (
    BaseTurnWorker,
    create_mss,
    force_activate_window,
    grab_bgra,
    hardware_click,
    hardware_key_tap,
    hardware_move_abs,
    resolve_fivem_viewport,
    restore_user_context,
    scale_point_1080,
    scale_rect_1080,
    user32,
    validate_custom_region,
)


def is_minigame_active(img_bgr: np.ndarray, scale: float = 1.0) -> bool:
    hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
    return _has_lake_color(hsv, scale)


def _has_lake_color(hsv: np.ndarray, scale: float) -> bool:
    green_mask = cv2.inRange(hsv, (30, 58, 58), (92, 255, 255))
    green_count = cv2.countNonZero(green_mask)
    min_green = max(18, int(round(56.0 * (scale ** 2))))
    return green_count > min_green


@lru_cache(maxsize=16)
def _lake_kernel(size: int) -> np.ndarray:
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))


def find_target_fish(
    img_bgr: np.ndarray,
    roi_left: int,
    roi_top: int,
    roi_width: int,
    roi_height: int,
    offset_x: int = 0,
    offset_y: int = 0,
    scale: float = 1.0,
    prev_local_pos: Optional[tuple[float, float]] = None,
    *,
    hsv: Optional[np.ndarray] = None,
) -> Optional[tuple[int, int]]:
    if hsv is None:
        hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)

    # Kết hợp dải độ xám chuẩn [82..152] với tương phản bóng cá cục bộ (chống lóa nắng trưa & tối ban đêm)
    fixed_mask = cv2.inRange(gray, 82, 152)
    blur_k = max(15, int(round(25 * scale)) | 1)
    local_bg = cv2.GaussianBlur(gray, (blur_k, blur_k), 0)
    contrast_diff = cv2.subtract(local_bg, gray)
    adapt_mask = ((contrast_diff >= 15) & (gray >= 52) & (gray <= 172) & (hsv[:, :, 1] <= 125)).astype(np.uint8) * 255
    mask = cv2.bitwise_or(fixed_mask, adapt_mask)

    green_mask = cv2.inRange(hsv, (26, 35, 35), (92, 255, 255))
    k_sz = max(3, int(round(5 * scale)) | 1)
    green_mask_dilated = cv2.dilate(green_mask, _lake_kernel(k_sz))
    mask = cv2.subtract(mask, green_mask_dilated)

    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    valid_candidates = []
    lake_cx = roi_width / 2.0
    lake_cy = roi_height / 2.0
    max_radius_from_lake_center = min(roi_width, roi_height) * 0.43

    # Co giãn kích thước con cá chuẩn theo tỷ lệ chiều cao hồ (chuẩn 1080p: 4.8..14.5px, diện tích > 42)
    min_r = max(2.6, 4.8 * scale)
    max_r = max(8.0, 14.5 * scale)
    min_area = max(13.0, 42.0 * (scale ** 2))

    for cnt in cnts:
        area = cv2.contourArea(cnt)
        if area <= min_area:
            continue
        (center_x, center_y), radius = cv2.minEnclosingCircle(cnt)
        if not (min_r <= radius <= max_r):
            continue

        # Loại bỏ gợn sóng dài/mảnh: bóng cá có tỷ lệ lấp đầy hình tròn đủ đặc
        circle_area = max(1.0, 3.14159 * radius * radius)
        fill_ratio = area / circle_area
        if fill_ratio < 0.26:
            continue

        dist_from_center = np.hypot(center_x - lake_cx, center_y - lake_cy)
        if dist_from_center > max_radius_from_lake_center:
            continue

        cx_int, cy_int = int(center_x), int(center_y)
        if 0 <= cy_int < img_bgr.shape[0] and 0 <= cx_int < img_bgr.shape[1]:
            y1, y2 = max(0, cy_int - 2), min(img_bgr.shape[0], cy_int + 3)
            x1, x2 = max(0, cx_int - 2), min(img_bgr.shape[1], cx_int + 3)
            patch = img_bgr[y1:y2, x1:x2, :3]
            avg_b, avg_g, avg_r = np.mean(patch, axis=(0, 1))
            if avg_g > avg_r + 14 and avg_g > avg_b + 14:
                continue

        # Điểm ưu tiên: diện tích * độ tròn * ưu tiên bám sát vị trí cá ở frame ngay trước đó
        score = area * (0.65 + 0.35 * min(1.0, fill_ratio / 0.65))
        if prev_local_pos is not None:
            d_prev = np.hypot(center_x - prev_local_pos[0], center_y - prev_local_pos[1])
            if d_prev <= 46.0 * scale:
                score *= 1.45 - 0.35 * (d_prev / max(1.0, 46.0 * scale))

        valid_candidates.append((score, center_x, center_y))

    if valid_candidates:
        _, cx, cy = max(valid_candidates, key=lambda c: c[0])
        if prev_local_pos is not None and np.hypot(cx - prev_local_pos[0], cy - prev_local_pos[1]) <= 24.0 * scale:
            cx = 0.78 * cx + 0.22 * prev_local_pos[0]
            cy = 0.78 * cy + 0.22 * prev_local_pos[1]
        screen_x = int(round(roi_left + cx + offset_x))
        screen_y = int(round(roi_top + cy + offset_y))
        return screen_x, screen_y

    return None


def move_mouse_hover(x: int, y: int) -> None:
    hardware_move_abs(x, y)
    user32.SetCursorPos(int(x), int(y))
    user32.mouse_event(0x0001, 0, 0, 0, 0)


class CauCaTurnWorker(BaseTurnWorker):
    # Tọa độ chuẩn gốc đo trên màn hình 1920x1080
    BASE_CONFIRM_X = 1090
    BASE_CONFIRM_Y = 645
    BASE_ROI = (1186, 396, 1500, 689)  # (left, top, right, bottom), cao gốc = 293px

    def __init__(
        self,
        on_log: Callable[[str], None],
        on_status: Callable[[str, str, str], None],
    ):
        super().__init__(on_log, on_status)
        self.confirm_x = self.BASE_CONFIRM_X
        self.confirm_y = self.BASE_CONFIRM_Y
        self.custom_confirm = False  # False = Tự động nhân tỷ lệ theo cửa sổ FiveM

        self.roi_left, self.roi_top, self.roi_right, self.roi_bottom = self.BASE_ROI
        self.custom_roi = False      # False = Tự động nhân tỷ lệ vùng hồ theo cửa sổ FiveM

        self.wait_after_4 = 1.0
        self.wait_after_confirm = 1.0
        self.wait_for_lake_timeout = 25.0
        self.wait_between_cycles = 3.0
        self.offset_x = 0
        self.offset_y = 0
        self.cycle_count = 0
        self.caught_count = 0

    def resolve_targets(self, sct) -> tuple[Optional[int], tuple[int, int], dict, float, dict]:
        """Trả về (hwnd, (cx, cy), roi_dict, fish_scale, viewport) đã tự động co giãn theo cửa sổ FiveM."""
        vp = resolve_fivem_viewport(sct)
        hwnd = vp["hwnd"]

        if self.custom_confirm:
            cx, cy = int(self.confirm_x), int(self.confirm_y)
        else:
            cx, cy = scale_point_1080(vp, self.confirm_x, self.confirm_y)

        raw_custom = (
            {
                "left": self.roi_left,
                "top": self.roi_top,
                "width": max(20, self.roi_right - self.roi_left),
                "height": max(20, self.roi_bottom - self.roi_top),
            }
            if self.custom_roi
            else None
        )
        valid_custom = validate_custom_region(raw_custom, sct)
        if valid_custom is not None:
            roi_monitor = valid_custom
        else:
            roi_monitor = scale_rect_1080(vp, *self.BASE_ROI)

        fish_scale = max(0.5, min(2.4, roi_monitor["height"] / 293.0))
        return hwnd, (cx, cy), roi_monitor, fish_scale, vp

    def _smart_sleep(self, seconds: float) -> bool:
        return not self.stop_event.wait(seconds)

    @staticmethod
    def _press_4() -> bool:
        # Phím '4' chuẩn phần cứng: VK_4 = 0x34, ScanCode = 0x05
        return hardware_key_tap(0x34, 0x05, hold=0.06)

    def _execute_step_with_blink(self, target_hwnd: int, action_func: Callable[[], bool]) -> bool:
        if self.stop_event.is_set():
            return False
        orig_hwnd = user32.GetForegroundWindow()
        if orig_hwnd == target_hwnd:
            return action_func()

        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        force_activate_window(target_hwnd, wait_sec=0.03)
        if user32.GetForegroundWindow() != target_hwnd:
            return False
        try:
            if self.stop_event.is_set():
                return False
            return action_func()
        finally:
            self.stop_event.wait(0.02)
            if user32.GetForegroundWindow() == target_hwnd:
                restore_user_context(orig_hwnd, pt.x, pt.y)

    def _fishing_minigame_loop(
        self, sct, target_hwnd: int, roi_monitor: dict, fish_scale: float
    ) -> bool:
        self.on_log("[Câu Cá] Bắt đầu theo dõi và bám cá mục tiêu...")
        self.on_status(
            "Đang bám cá mục tiêu...",
            "#f1c40f",
            f"Chu kỳ: {self.cycle_count}  |  Câu xong: {self.caught_count}",
        )
        start_track_time = last_seen_time = time.monotonic()

        force_activate_window(target_hwnd, wait_sec=0.03)

        completed = False
        prev_local_fish: Optional[tuple[float, float]] = None
        last_fish_seen_t = 0.0
        while not self.stop_event.is_set():
            now_f = time.monotonic()
            if (now_f - start_track_time) > 45.0:
                self.on_log("[Câu Cá] Hết thời gian chờ minigame, chuyển chu kỳ mới.")
                break
            if user32.GetForegroundWindow() != target_hwnd:
                last_seen_time = now_f
                self.stop_event.wait(0.1)
                continue
            frame = grab_bgra(sct, roi_monitor)
            if frame is None:
                self.stop_event.wait(0.05)
                continue

            hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
            if not _has_lake_color(hsv, fish_scale):
                if now_f - last_seen_time > 0.8:
                    self.on_log("[Câu Cá] Minigame đã kết thúc (xong 2 lượt câu)!")
                    completed = True
                    break
                self.stop_event.wait(0.05)
                continue

            last_seen_time = now_f
            active_prev = prev_local_fish if (now_f - last_fish_seen_t) <= 0.30 else None

            fish_pos = find_target_fish(
                frame,
                roi_monitor["left"],
                roi_monitor["top"],
                roi_monitor["width"],
                roi_monitor["height"],
                self.offset_x,
                self.offset_y,
                scale=fish_scale,
                prev_local_pos=active_prev,
                hsv=hsv,
            )
            if fish_pos:
                prev_local_fish = (
                    float(fish_pos[0] - roi_monitor["left"] - self.offset_x),
                    float(fish_pos[1] - roi_monitor["top"] - self.offset_y),
                )
                last_fish_seen_t = now_f
                if not self.stop_event.is_set() and user32.GetForegroundWindow() == target_hwnd:
                    move_mouse_hover(fish_pos[0], fish_pos[1])

            self.stop_event.wait(0.015)

        return completed

    def _run(self) -> None:
        with create_mss() as sct:
            hwnd0, (cx0, cy0), roi0, _sc0, vp0 = self.resolve_targets(sct)
            if hwnd0:
                self.on_log(
                    f"[Câu Cá] Kết nối FiveM ({vp0['width']}x{vp0['height']} Màn {vp0['mon_idx']}) -> "
                    f"Auto-Scale Confirm=({cx0},{cy0}), Hồ=({roi0['left']},{roi0['top']} {roi0['width']}x{roi0['height']})"
                )
            else:
                self.on_log(
                    "[Câu Cá] Đang chờ cửa sổ FiveM."
                )

            while not self.stop_event.is_set():
                target_hwnd, _, _, _, _ = self.resolve_targets(sct)
                if target_hwnd is None:
                    self.on_status("Đang chờ cửa sổ FiveM…", "#fbbf24", "")
                    self.stop_event.wait(0.25)
                    continue

                self.cycle_count += 1
                # Bước 1: Bấm phím 4
                self.on_log(f"[Chu kỳ #{self.cycle_count}] Bấm phím '4' (Bắt đầu câu)...")
                self.on_status(
                    "Bước 1: Đang bấm phím 4...",
                    "#2ecc71",
                    f"Chu kỳ: {self.cycle_count}  |  Câu xong: {self.caught_count}",
                )
                if not self._execute_step_with_blink(target_hwnd, self._press_4):
                    if not self.stop_event.is_set():
                        self.on_status("Gửi phím 4 chưa thành công", "#fbbf24", "Kiểm tra focus và quyền chạy của FiveM")
                    self.stop_event.wait(0.25)
                    continue
                if not self._smart_sleep(self.wait_after_4):
                    break

                # Bước 2: Click Confirm (đã tự co giãn theo cửa sổ FiveM!)
                confirm_hwnd, (cx, cy), _, _, _ = self.resolve_targets(sct)
                if confirm_hwnd != target_hwnd:
                    continue
                self.on_log(f"[Chu kỳ #{self.cycle_count}] Click Confirm ({cx}, {cy})...")
                self.on_status(
                    f"Bước 2: Click Confirm ({cx}, {cy})...",
                    "#2ecc71",
                    f"Chu kỳ: {self.cycle_count}  |  Câu xong: {self.caught_count}",
                )
                if not self._execute_step_with_blink(target_hwnd, lambda: hardware_click(cx, cy)):
                    if not self.stop_event.is_set():
                        self.on_status("Click Confirm chưa thành công", "#fbbf24", "Kiểm tra focus và quyền chạy của FiveM")
                    self.stop_event.wait(0.25)
                    continue
                if not self._smart_sleep(self.wait_after_confirm):
                    break

                # Bước 3: Chờ hồ nước & bám cá
                self.on_log(f"[Chu kỳ #{self.cycle_count}] Chờ hồ nước (tối đa {int(self.wait_for_lake_timeout)}s)...")
                self.on_status(
                    "Bước 3: Đang chờ hồ nước xuất hiện...",
                    "#3498db",
                    f"Chu kỳ: {self.cycle_count}  |  Câu xong: {self.caught_count}",
                )
                lake_detected = False
                check_start = time.monotonic()

                while time.monotonic() - check_start < self.wait_for_lake_timeout and not self.stop_event.is_set():
                    lake_hwnd, _, roi_monitor, fish_scale, _ = self.resolve_targets(sct)
                    if lake_hwnd != target_hwnd:
                        break
                    frame = grab_bgra(sct, roi_monitor)
                    if frame is not None and is_minigame_active(frame, fish_scale):
                        lake_detected = True
                        break
                    self.stop_event.wait(0.1)

                if lake_detected and not self.stop_event.is_set():
                    self.on_log("[!] Phát hiện hồ nước câu cá! Bắt đầu bám cá...")
                    if self._fishing_minigame_loop(sct, target_hwnd, roi_monitor, fish_scale):
                        self.caught_count += 1
                elif not self.stop_event.is_set():
                    self.on_log("[-] Chưa thấy hồ nước trong thời gian chờ, thử lại chu kỳ mới...")

                # Bước 4: Nghỉ giữa các chu kỳ
                if not self.stop_event.is_set():
                    self.on_status(
                        f"Bước 4: Nghỉ {self.wait_between_cycles:.1f}s trước chu kỳ mới...",
                        "#7bed9f",
                        f"Chu kỳ: {self.cycle_count}  |  Câu xong: {self.caught_count}",
                    )
                    self._smart_sleep(self.wait_between_cycles)
