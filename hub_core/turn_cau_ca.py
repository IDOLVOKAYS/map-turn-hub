"""Auto Câu Cá V3 turn worker (ported 1:1 from cau ca/word_v3.py)."""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from typing import Callable, Optional

import cv2
import numpy as np
import pyautogui
import pydirectinput

from .win32_utils import (
    BaseTurnWorker,
    create_mss,
    find_fivem_window,
    force_activate_window,
    restore_user_context,
    user32,
)

pydirectinput.FAILSAFE = False
pyautogui.FAILSAFE = False


def is_minigame_active(img_bgr: np.ndarray) -> bool:
    hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
    green_mask = cv2.inRange(hsv, np.array([35, 75, 75]), np.array([85, 255, 255]))
    green_count = np.count_nonzero(green_mask)
    return green_count > 60


def find_target_fish(
    img_bgr: np.ndarray,
    roi_left: int,
    roi_top: int,
    roi_width: int,
    roi_height: int,
    offset_x: int = 0,
    offset_y: int = 0,
) -> Optional[tuple[int, int]]:
    hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)

    mask = cv2.inRange(gray, 88, 145)

    green_mask = cv2.inRange(hsv, np.array([28, 35, 35]), np.array([90, 255, 255]))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    green_mask_dilated = cv2.dilate(green_mask, kernel, iterations=1)
    mask[green_mask_dilated > 0] = 0

    cnts, _ = cv2.findContours(mask, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)

    valid_candidates = []
    lake_cx = roi_width / 2.0
    lake_cy = roi_height / 2.0
    max_radius_from_lake_center = min(roi_width, roi_height) * 0.42

    for cnt in cnts:
        (center_x, center_y), radius = cv2.minEnclosingCircle(cnt)
        area = cv2.contourArea(cnt)

        if not (5.0 <= radius <= 14.0 and area > 45):
            continue

        dist_from_center = np.hypot(center_x - lake_cx, center_y - lake_cy)
        if dist_from_center > max_radius_from_lake_center:
            continue

        cx_int, cy_int = int(center_x), int(center_y)
        if 0 <= cy_int < img_bgr.shape[0] and 0 <= cx_int < img_bgr.shape[1]:
            y1, y2 = max(0, cy_int - 2), min(img_bgr.shape[0], cy_int + 3)
            x1, x2 = max(0, cx_int - 2), min(img_bgr.shape[1], cx_int + 3)
            patch = img_bgr[y1:y2, x1:x2]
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
    user32.SetCursorPos(x, y)
    user32.mouse_event(0x0001, 0, 0, 0, 0)


class CauCaTurnWorker(BaseTurnWorker):
    def __init__(
        self,
        on_log: Callable[[str], None],
        on_status: Callable[[str, str, str], None],
    ):
        super().__init__(on_log, on_status)
        self.confirm_x = 1090
        self.confirm_y = 645
        self.wait_after_4 = 1.0
        self.wait_after_confirm = 1.0
        self.wait_for_lake_timeout = 25.0
        self.wait_between_cycles = 3.0
        self.roi_left = 1186
        self.roi_top = 396
        self.roi_right = 1500
        self.roi_bottom = 689
        self.offset_x = 0
        self.offset_y = 0
        self.cycle_count = 0
        self.caught_count = 0

    def _smart_sleep(self, seconds: float) -> bool:
        return not self.stop_event.wait(seconds)

    def _press_4(self) -> None:
        pydirectinput.keyDown("4", _pause=False)
        time.sleep(0.06)
        pydirectinput.keyUp("4", _pause=False)

    def _execute_step_with_blink(self, target_hwnd: Optional[int], action_func) -> None:
        if self.stop_event.is_set():
            return

        orig_hwnd = user32.GetForegroundWindow()
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        orig_x, orig_y = pt.x, pt.y

        is_different_window = orig_hwnd != target_hwnd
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

    def _fishing_minigame_loop(self, sct, target_hwnd: Optional[int], roi_monitor: dict) -> bool:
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
            sct_img = sct.grab(roi_monitor)
            frame = np.array(sct_img)[:, :, :3]

            if not is_minigame_active(frame):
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
            )
            if fish_pos:
                move_mouse_hover(fish_pos[0], fish_pos[1])

            if time.time() - start_track_time > 45.0:
                self.on_log("[Câu Cá] Hết thời gian chờ minigame, chuyển chu kỳ mới.")
                break

            time.sleep(0.015)

        return completed

    def _run(self) -> None:
        target_hwnd, title = find_fivem_window()
        if target_hwnd:
            self.on_log(f"[Câu Cá] Đã kết nối FiveM: {title}")
        else:
            self.on_log("[Câu Cá] Chưa thấy FiveM -> dùng tọa độ màn hình.")

        with create_mss() as sct:
            while not self.stop_event.is_set():
                roi_w = max(20, self.roi_right - self.roi_left)
                roi_h = max(20, self.roi_bottom - self.roi_top)
                roi_monitor = {
                    "left": self.roi_left,
                    "top": self.roi_top,
                    "width": roi_w,
                    "height": roi_h,
                }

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
                self.on_log(f"[Chu kỳ #{self.cycle_count}] Click Confirm ({self.confirm_x}, {self.confirm_y})...")
                self.on_status(
                    f"Bước 2: Click Confirm ({self.confirm_x}, {self.confirm_y})...",
                    "#2ecc71",
                    f"Chu kỳ: {self.cycle_count}  |  Câu xong: {self.caught_count}",
                )
                cx, cy = self.confirm_x, self.confirm_y
                self._execute_step_with_blink(target_hwnd, lambda x=cx, y=cy: pyautogui.click(x, y))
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
                check_start = time.time()

                while time.time() - check_start < self.wait_for_lake_timeout and not self.stop_event.is_set():
                    sct_img = sct.grab(roi_monitor)
                    frame = np.array(sct_img)[:, :, :3]
                    if is_minigame_active(frame):
                        lake_detected = True
                        break
                    self.stop_event.wait(0.1)

                if lake_detected and not self.stop_event.is_set():
                    self.on_log("[!] Phát hiện hồ nước câu cá! Bắt đầu bám cá...")
                    if self._fishing_minigame_loop(sct, target_hwnd, roi_monitor):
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
