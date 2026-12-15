"""Auto Câu Cá V3 turn worker (chuẩn 100% thuật toán V3 gốc: RETR_TREE tìm vòng tròn tâm ngắm + Auto-Scale)."""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from functools import lru_cache
from typing import Callable, Optional

import cv2
import numpy as np
import pyautogui
import pydirectinput

from .win32_utils import (
    BaseTurnWorker,
    create_mss,
    force_activate_window,
    grab_bgr,
    hardware_click,
    hardware_key_tap,
    hardware_move_abs,
    resolve_fivem_viewport,
    restore_user_context,
    scale_nui_point_1080,
    scale_nui_rect_1080,
    user32,
    validate_custom_region,
)

pydirectinput.FAILSAFE = False
pyautogui.FAILSAFE = False


@lru_cache(maxsize=16)
def _lake_kernel(size: int) -> np.ndarray:
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))


def is_minigame_active(img_bgr: np.ndarray, scale: float = 1.0) -> bool:
    """
    Nhận diện chính xác minigame hồ nước xuất hiện (chuẩn V3):
    - Bắt vạch màu xanh lá cây tiến trình (Green Marker: Hue 35-85, Sat 75-255, Val 75-255) ở rìa hồ nước.
    - Màu xanh lá cây này đặc trưng cho minigame NUI, không bao giờ nhận nhầm cảnh biển ngoài game.
    """
    if img_bgr is None or img_bgr.size == 0:
        return False
    bgr = img_bgr[:, :, :3] if img_bgr.ndim == 3 and img_bgr.shape[2] > 3 else img_bgr
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    green_mask = cv2.inRange(hsv, np.array([35, 75, 75]), np.array([85, 255, 255]))
    green_count = cv2.countNonZero(green_mask)
    min_green = max(18, int(round(60.0 * (scale ** 2))))
    return green_count > min_green


def find_target_fish(
    img_bgr: np.ndarray,
    roi_left: int,
    roi_top: int,
    roi_width: int,
    roi_height: int,
    offset_x: int = 0,
    offset_y: int = 0,
    scale: float = 1.0,
) -> Optional[tuple[int, int]]:
    """
    Xác định chính xác tọa độ tâm (screen_x, screen_y) của vòng tròn mục tiêu trên con cá (chuẩn V3):
    - Lọc độ sáng vòng tròn tâm ngắm [88..145].
    - Xóa triệt để viền xanh lá cây quanh hồ để chuột không bao giờ bị kéo lệch.
    - Dùng cv2.RETR_TREE để tìm đúng đường nét vòng tròn bên trong lòng hồ.
    """
    if img_bgr is None or img_bgr.size == 0:
        return None
    bgr = img_bgr[:, :, :3] if img_bgr.ndim == 3 and img_bgr.shape[2] > 3 else img_bgr
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)

    # 1. Lọc các pixel có độ sáng của vòng tròn mục tiêu con cá (từ 88 đến 145)
    mask = cv2.inRange(gray, 88, 145)

    # 2. Loại bỏ toàn bộ vùng màu xanh lá cây (viền xanh, vạch tiến trình)
    green_mask = cv2.inRange(hsv, np.array([28, 35, 35]), np.array([90, 255, 255]))
    k_sz = max(3, int(round(5 * scale)) | 1)
    green_mask_dilated = cv2.dilate(green_mask, _lake_kernel(k_sz), iterations=1)
    mask[green_mask_dilated > 0] = 0

    # 3. BẮT BUỘC dùng RETR_TREE để tìm các đường nét vòng tròn bên trong lòng hồ
    cnts, _ = cv2.findContours(mask, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)

    valid_candidates = []
    lake_cx = roi_width / 2.0
    lake_cy = roi_height / 2.0
    max_radius_from_lake_center = min(roi_width, roi_height) * 0.42

    # Co giãn kích thước vòng tròn ngắm theo tỷ lệ chiều cao hồ & bù DPI màn Laptop 125%/150% (gốc 1080p: 5.0..18.0px)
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
        screen_x = int(roi_left + cx + offset_x)
        screen_y = int(roi_top + cy + offset_y)
        return screen_x, screen_y

    return None


def move_mouse_hover(x: int, y: int) -> None:
    """Di chuyển chuột mượt và kích hoạt sự kiện hover trong game NUI / CEF."""
    ix, iy = int(x), int(y)
    hardware_move_abs(ix, iy)
    user32.SetCursorPos(ix, iy)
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
        self.monitor_idx = 0         # 0 = Tự động theo FiveM / Màn chung, 1..N = Ép cứng Màn 1..N
        self.confirm_x = self.BASE_CONFIRM_X
        self.confirm_y = self.BASE_CONFIRM_Y
        self.custom_confirm = False  # False = Tự động nhân tỷ lệ theo cửa sổ FiveM
        self.confirm_rel: Optional[tuple[float, float]] = None
        self.confirm_vp_rect: Optional[tuple[int, int, int, int]] = None

        self.roi_left, self.roi_top, self.roi_right, self.roi_bottom = self.BASE_ROI
        self.custom_roi = False      # False = Tự động nhân tỷ lệ vùng hồ theo cửa sổ FiveM
        self.roi_rel: Optional[tuple[float, float, float, float]] = None
        self.roi_vp_rect: Optional[tuple[int, int, int, int]] = None

        self.wait_after_4 = 1.0
        self.wait_after_confirm = 1.0
        self.wait_for_lake_timeout = 20.0
        self.wait_between_cycles = 3.0
        self.offset_x = 0
        self.offset_y = 0
        self.cycle_count = 0
        self.caught_count = 0

    def set_custom_confirm(self, x: int, y: int, vp: Optional[dict] = None) -> None:
        self.confirm_x = int(x)
        self.confirm_y = int(y)
        self.custom_confirm = True
        if vp and vp.get("width", 0) > 100 and vp.get("height", 0) > 100:
            vx, vy, vw, vh = int(vp["left"]), int(vp["top"]), int(vp["width"]), int(vp["height"])
            if vx - 24 <= self.confirm_x <= vx + vw + 24 and vy - 24 <= self.confirm_y <= vy + vh + 24:
                self.confirm_vp_rect = (vx, vy, vw, vh)
                self.confirm_rel = (
                    max(0.0, min(1.0, (self.confirm_x - vx) / float(vw))),
                    max(0.0, min(1.0, (self.confirm_y - vy) / float(vh))),
                )

    def set_custom_roi(
        self, left: int, top: int, right: int, bottom: int, vp: Optional[dict] = None
    ) -> None:
        self.roi_left = int(left)
        self.roi_top = int(top)
        self.roi_right = int(right)
        self.roi_bottom = int(bottom)
        self.custom_roi = True
        if vp and vp.get("width", 0) > 100 and vp.get("height", 0) > 100:
            vx, vy, vw, vh = int(vp["left"]), int(vp["top"]), int(vp["width"]), int(vp["height"])
            rcx = (self.roi_left + self.roi_right) // 2
            rcy = (self.roi_top + self.roi_bottom) // 2
            if vx - 24 <= rcx <= vx + vw + 24 and vy - 24 <= rcy <= vy + vh + 24:
                self.roi_vp_rect = (vx, vy, vw, vh)
                self.roi_rel = (
                    max(0.0, min(0.98, (self.roi_left - vx) / float(vw))),
                    max(0.0, min(0.98, (self.roi_top - vy) / float(vh))),
                    max(0.02, min(1.0, (self.roi_right - vx) / float(vw))),
                    max(0.02, min(1.0, (self.roi_bottom - vy) / float(vh))),
                )

    def reset_to_auto(self) -> None:
        self.confirm_x, self.confirm_y = self.BASE_CONFIRM_X, self.BASE_CONFIRM_Y
        self.custom_confirm = False
        self.confirm_rel = None
        self.confirm_vp_rect = None
        self.roi_left, self.roi_top, self.roi_right, self.roi_bottom = self.BASE_ROI
        self.custom_roi = False
        self.roi_rel = None
        self.roi_vp_rect = None

    def resolve_targets(self, sct) -> tuple[Optional[int], tuple[int, int], dict, float, dict]:
        """
        Trả về (hwnd, (cx, cy), roi_dict, fish_scale, viewport) tự động thích ứng ĐA MÀN HÌNH & ĐA ĐỘ PHÂN GIẢI:
        - Nếu đổi sang màn hình khác, tự động chiếu tỷ lệ tương đối hoặc dùng Auto-Scale NUI cho màn hình mới
          (không bao giờ bị kẹt click ở màn hình cũ!).
        """
        vp = resolve_fivem_viewport(sct, monitor_idx=self.monitor_idx)
        hwnd = vp["hwnd"]
        vx, vy, vw, vh = int(vp["left"]), int(vp["top"]), int(vp["width"]), int(vp["height"])
        cur_vp_rect = (vx, vy, vw, vh)

        # 1) Giải tọa độ nút CONFIRM
        cx, cy = scale_nui_point_1080(vp, self.BASE_CONFIRM_X, self.BASE_CONFIRM_Y)
        if self.custom_confirm:
            pt_in_vp = (vx - 20 <= self.confirm_x <= vx + vw + 20) and (vy - 20 <= self.confirm_y <= vy + vh + 20)
            same_vp = self.confirm_vp_rect is None or self.confirm_vp_rect == cur_vp_rect
            if pt_in_vp and same_vp:
                cx, cy = int(self.confirm_x), int(self.confirm_y)
            elif self.confirm_rel is not None and len(self.confirm_rel) == 2:
                cx = int(round(vx + float(self.confirm_rel[0]) * vw))
                cy = int(round(vy + float(self.confirm_rel[1]) * vh))

        # 2) Giải vùng hồ nước (ROI)
        roi_monitor = scale_nui_rect_1080(vp, *self.BASE_ROI)
        if self.custom_roi:
            raw_custom = {
                "left": self.roi_left,
                "top": self.roi_top,
                "width": max(20, self.roi_right - self.roi_left),
                "height": max(20, self.roi_bottom - self.roi_top),
            }
            same_roi_vp = self.roi_vp_rect is None or self.roi_vp_rect == cur_vp_rect
            valid_custom = validate_custom_region(raw_custom, sct, active_vp=vp) if same_roi_vp else None
            if valid_custom is not None:
                roi_monitor = valid_custom
            elif self.roi_rel is not None and len(self.roi_rel) == 4:
                rl, rt, rr, rb = [float(v) for v in self.roi_rel]
                x1 = max(vx, min(vx + vw - 20, int(round(vx + rl * vw))))
                y1 = max(vy, min(vy + vh - 20, int(round(vy + rt * vh))))
                x2 = max(x1 + 20, min(vx + vw, int(round(vx + rr * vw))))
                y2 = max(y1 + 20, min(vy + vh, int(round(vy + rb * vh))))
                roi_monitor = {"left": x1, "top": y1, "width": x2 - x1, "height": y2 - y1}

        fish_scale = max(0.5, min(2.4, roi_monitor["height"] / 293.0))
        return hwnd, (cx, cy), roi_monitor, fish_scale, vp

    def _smart_sleep(self, seconds: float) -> bool:
        return not self.stop_event.wait(seconds)

    @staticmethod
    def _press_4() -> None:
        # Gửi phím '4' chuẩn phần cứng (VK_4=0x34, Scan=0x05), fallback pydirectinput nếu bị chặn
        if not hardware_key_tap(0x34, 0x05, hold=0.06):
            pydirectinput.press("4")

    @staticmethod
    def _click_confirm(x: int, y: int) -> None:
        if not hardware_click(x, y):
            pyautogui.click(x, y)

    def _execute_step_with_blink(self, target_hwnd: Optional[int], action_func: Callable[[], None]) -> None:
        if self.stop_event.is_set():
            return

        orig_hwnd = user32.GetForegroundWindow()
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        orig_x, orig_y = pt.x, pt.y

        is_different_window = bool(target_hwnd and orig_hwnd != target_hwnd)
        try:
            if is_different_window and target_hwnd:
                force_activate_window(target_hwnd, wait_sec=0.03)
            if self.stop_event.is_set():
                return
            action_func()
        finally:
            if is_different_window:
                time.sleep(0.02)
                restore_user_context(orig_hwnd, orig_x, orig_y)

    def _fishing_minigame_loop(
        self, sct, target_hwnd: Optional[int], roi_monitor: dict, fish_scale: float
    ) -> bool:
        self.on_log("[Câu Cá] Bắt đầu theo dõi và bám cá mục tiêu...")
        self.on_status(
            "Đang bám cá mục tiêu...",
            "#f1c40f",
            f"Chu kỳ: {self.cycle_count}  |  Câu xong: {self.caught_count}",
        )
        start_track_time = time.time()
        last_seen_time = time.time()

        if target_hwnd:
            force_activate_window(target_hwnd, wait_sec=0.03)

        completed = False
        while not self.stop_event.is_set():
            target_hwnd, _, roi_monitor, fish_scale, _ = self.resolve_targets(sct)
            frame = grab_bgr(sct, roi_monitor)
            if frame is None:
                self.stop_event.wait(0.05)
                continue

            if not is_minigame_active(frame, fish_scale):
                if time.time() - last_seen_time > 0.8:
                    self.on_log("[Câu Cá] Minigame đã kết thúc (xong 2 lượt câu)!")
                    completed = True
                    break
                self.stop_event.wait(0.05)
                continue

            last_seen_time = time.time()

            fish_pos = find_target_fish(
                frame,
                roi_monitor["left"],
                roi_monitor["top"],
                roi_monitor["width"],
                roi_monitor["height"],
                self.offset_x,
                self.offset_y,
                scale=fish_scale,
            )
            if fish_pos:
                move_mouse_hover(fish_pos[0], fish_pos[1])

            if time.time() - start_track_time > 45.0:
                self.on_log("[Câu Cá] Hết thời gian chờ minigame, chuyển chu kỳ mới.")
                break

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
                    f"[Câu Cá] Chưa thấy FiveM -> dùng Màn {vp0['mon_idx']} ({vp0['width']}x{vp0['height']}) "
                    f"Confirm=({cx0},{cy0})"
                )

            while not self.stop_event.is_set():
                target_hwnd, (cx, cy), roi_monitor, fish_scale, _vp = self.resolve_targets(sct)

                self.cycle_count += 1
                # Bước 1: Bấm phím 4
                self.on_log(f"[Chu kỳ #{self.cycle_count}] Bấm phím '4' (Bắt đầu câu)...")
                self.on_status(
                    "Bước 1: Đang bấm phím 4...",
                    "#2ecc71",
                    f"Chu kỳ: {self.cycle_count}  |  Câu xong: {self.caught_count}",
                )
                self._execute_step_with_blink(target_hwnd, self._press_4)
                if not self._smart_sleep(self.wait_after_4):
                    break

                # Bước 2: Click Confirm
                target_hwnd, (cx, cy), roi_monitor, fish_scale, _vp = self.resolve_targets(sct)
                self.on_log(f"[Chu kỳ #{self.cycle_count}] Click Confirm ({cx}, {cy})...")
                self.on_status(
                    f"Bước 2: Click Confirm ({cx}, {cy})...",
                    "#2ecc71",
                    f"Chu kỳ: {self.cycle_count}  |  Câu xong: {self.caught_count}",
                )
                self._execute_step_with_blink(target_hwnd, lambda x=cx, y=cy: self._click_confirm(x, y))
                if not self._smart_sleep(self.wait_after_confirm):
                    break

                # Bước 3: Chờ hồ nước & bám cá (tối đa 20s)
                self.on_log(f"[Chu kỳ #{self.cycle_count}] Chờ hồ nước (tối đa {int(self.wait_for_lake_timeout)}s)...")
                self.on_status(
                    "Bước 3: Đang chờ hồ nước xuất hiện...",
                    "#3498db",
                    f"Chu kỳ: {self.cycle_count}  |  Câu xong: {self.caught_count}",
                )
                lake_detected = False
                check_start = time.time()

                while time.time() - check_start < self.wait_for_lake_timeout and not self.stop_event.is_set():
                    target_hwnd, _, roi_monitor, fish_scale, _ = self.resolve_targets(sct)
                    frame = grab_bgr(sct, roi_monitor)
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
