"""Tool Tập Đấm Bốc (Bao Đấm) turn worker (ported & hardened from dam_bot/dambot.py)."""
from __future__ import annotations

import ctypes
import os
import threading
import time
from pathlib import Path
from typing import Callable, Optional

import cv2
import numpy as np
import pydirectinput

from .win32_utils import (
    BaseTurnWorker,
    create_mss,
    force_activate_window,
    grab_bgr,
    is_admin,
    resolve_fivem_viewport,
    user32,
)

pydirectinput.FAILSAFE = False
pydirectinput.PAUSE = 0.0

SCAN = {"q": 0x10, "d": 0x20}

PUL = ctypes.POINTER(ctypes.c_ulong)


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", PUL),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", PUL),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("u", _INPUTUNION)]


def _send(inp: INPUT) -> int:
    return int(user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp)))


def key_tap(key: str, hold: float = 0.025, hwnd: Optional[int] = None) -> bool:
    if hwnd and user32.GetForegroundWindow() != hwnd:
        return False
    sc = SCAN[key]
    down = INPUT(type=1, u=_INPUTUNION(ki=KEYBDINPUT(0, sc, 0x0008, 0, None)))
    up = INPUT(type=1, u=_INPUTUNION(ki=KEYBDINPUT(0, sc, 0x0008 | 0x0002, 0, None)))
    sent_d = _send(down)
    time.sleep(hold)
    sent_u = _send(up)
    if sent_d == 0 or sent_u == 0:
        # Fallback to pydirectinput if raw SendInput returned 0
        try:
            fallback_down = pydirectinput.keyDown(key, _pause=False)
            time.sleep(hold)
            fallback_up = pydirectinput.keyUp(key, _pause=False)
            return bool(fallback_down and fallback_up)
        except Exception:
            pass
        return False
    return True


def _mouse(flags: int, dx: int = 0, dy: int = 0) -> int:
    return _send(INPUT(type=0, u=_INPUTUNION(mi=MOUSEINPUT(dx, dy, 0, flags, 0, None))))


def _move_abs(x: int, y: int) -> None:
    vx, vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    vw, vh = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
    ax = int((x - vx) * 65535 / max(1, vw - 1))
    ay = int((y - vy) * 65535 / max(1, vh - 1))
    _mouse(0x0001 | 0x8000 | 0x4000, ax, ay)


def mouse_click(x: int, y: int, hwnd: Optional[int] = None) -> bool:
    if hwnd and user32.GetForegroundWindow() != hwnd:
        return False
    _move_abs(x - 3, y)
    time.sleep(0.04)
    _move_abs(x, y)
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.06)
    s1 = _mouse(0x0002)
    time.sleep(0.06)
    s2 = _mouse(0x0004)
    return s1 > 0 and s2 > 0


def pink_mask(bgr: np.ndarray) -> np.ndarray:
    """Nhận diện nút UI sáng (Xanh Mint/Cyan-Mint #90E0AE & Hồng/Tím Neon #FF66FF, bền vững cả khi bật Reshade/NVE)."""
    b = bgr[..., 0]
    g = bgr[..., 1]
    r = bgr[..., 2]
    pink = (r > 158) & (b > 152) & (cv2.absdiff(r, b) < 56) & (cv2.subtract(r, g) > 48)
    gb = cv2.subtract(g, b)
    mint = (g > 142) & (b > 92) & (cv2.subtract(g, r) > 22) & (g >= b) & (gb <= 105)
    return pink | mint


def bar_mask(bgr: np.ndarray, sy: float = 1.0) -> np.ndarray:
    """Thanh năng lượng/tiến độ mảnh phía trên ô Q/D (uint8 SIMD, tự co giãn theo độ phân giải & shader)."""
    b = bgr[..., 0]
    g = bgr[..., 1]
    r = bgr[..., 2]
    pink_bar = (r > 142) & (b > 140) & (cv2.absdiff(r, b) < 65) & (cv2.subtract(r, g) > 32)
    mint_bar = (g > 128) & (b > 80) & (cv2.subtract(g, r) > 18) & (g >= b) & (cv2.subtract(g, b) <= 115)
    m = (pink_bar | mint_bar).astype(np.uint8)
    kw = max(9, int(round(15 * sy)))
    return cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((1, kw), np.uint8))


def analyze_panel(bgr: np.ndarray, min_h: int, sy: float = 1.0):
    # Pre-check nhanh trên lưới thưa 2x2 (~4x ít điểm ảnh hơn) khi chưa mở bảng Bao Đấm
    sub_m = pink_mask(bgr[::2, ::2])
    approx_px = int(np.count_nonzero(sub_m)) * 4
    if approx_px < min_h * 2:
        return ("none", approx_px)

    m = pink_mask(bgr).astype(np.uint8)
    pink_px = int(cv2.countNonZero(m))
    if pink_px < min_h * 2:
        return ("none", pink_px)
    _, _, st, _ = cv2.connectedComponentsWithStats(m)
    big, thin = [], []
    for x, y, w, h, area in st[1:]:
        if h >= min_h and area >= 0.6 * w * h:
            big.append((x, y, w, h, w / h))
    if not big:
        return ("none", pink_px)

    for x, y, w, h, asp in big:
        if asp >= 6.0:
            return ("start", (int(x + w // 2), int(y + h // 2)))
    for x, y, w, h, asp in big:
        if 3.4 <= asp < 6.0:
            return ("continue", (int(x + w // 2), int(y + h // 2)))

    play_candidates = [box for box in big if 1.8 <= box[4] < 3.4]
    if not play_candidates:
        return ("none", pink_px)
    _, _, st2, _ = cv2.connectedComponentsWithStats(bar_mask(bgr, sy))
    for x, y, w, h, area in st2[1:]:
        if h <= max(4, min_h // 6) and w >= min_h * 3:
            thin.append((x, y, w, h))

    for x, y, w, h, _asp in play_candidates:
        bars = [t for t in thin if t[1] < y and y - t[1] < h * 2.5 and t[2] > w * 1.5]
        if not bars:
            continue
        bx, _, bw, _ = max(bars, key=lambda t: t[2])
        center = bx + bw / 2
        key = "q" if (x + w / 2) < center else "d"
        return ("play", key, (int(bx), int(y), int(bx + bw), int(y + h)))
    return ("none", pink_px)


def lit_side(bgr_row: np.ndarray):
    if bgr_row is None or bgr_row.size == 0 or bgr_row.shape[1] < 12:
        return None
    m = pink_mask(bgr_row)
    w = m.shape[1]
    # Cắt bỏ rìa ngoài & khe giữa 2 nút Q / D để đo tập trung đúng lõi từng nút
    q_slice = m[:, max(0, int(w * 0.04)) : max(2, int(w * 0.46))]
    d_slice = m[:, min(w - 2, int(w * 0.54)) : min(w, int(w * 0.96))]
    lq = float(q_slice.mean()) if q_slice.size else 0.0
    ld = float(d_slice.mean()) if d_slice.size else 0.0
    if lq >= 0.24 and lq >= ld * 1.8 + 0.08:
        return "q"
    if ld >= 0.24 and ld >= lq * 1.8 + 0.08:
        return "d"
    return None


class DamBocTurnWorker(BaseTurnWorker):
    def __init__(
        self,
        on_log: Callable[[str], None],
        on_status: Callable[[str, str, str], None],
    ):
        super().__init__(on_log, on_status)
        self.debug_request = threading.Event()
        self.hits = 0
        self.rounds = 0
        self.debug_dir = Path(__file__).resolve().parent.parent / "dam_bot"

    def request_debug_capture(self) -> None:
        self.debug_request.set()

    def _run(self) -> None:
        # Chờ ngắn 80ms nếu người dùng vừa bấm nút BẬT trên giao diện Hub để trả focus sạch về FiveM
        self.stop_event.wait(0.08)
        if self.stop_event.is_set():
            return

        with create_mss() as sct:
            vp0 = resolve_fivem_viewport(sct)
            hwnd = vp0["hwnd"]
            admin_ok = is_admin()
            rect0 = (vp0["left"], vp0["top"], vp0["width"], vp0["height"])
            if hwnd:
                self.on_log(
                    f"[Đấm Bốc] Kết nối FiveM ({vp0['title']}) | Màn {vp0['mon_idx']} {vp0['width']}x{vp0['height']} | "
                    f"Admin: {'CÓ' if admin_ok else 'KHÔNG'}"
                )
                force_activate_window(hwnd, wait_sec=0.05)
            else:
                self.on_log(
                    f"[Đấm Bốc] Chưa thấy FiveM -> quét Màn {vp0['mon_idx']} {rect0} | Admin: {'CÓ' if admin_ok else 'KHÔNG'}"
                )
            if not admin_ok:
                self.on_log("[!] Cảnh báo: Chưa chạy quyền Admin, FiveM có thể chặn phím/chuột!")

            self.on_status("Đang quét bảng Bao Đấm...", "#2ecc71", f"Đấm: {self.hits}  |  Hiệp: {self.rounds}")

            row_box = None
            row_viewport = None
            last_press = {"q": 0.0, "d": 0.0}
            pressed_waiting = None
            last_lit_time = 0.0
            last_full_scan = 0.0
            last_status = 0.0
            warned_send_fail = False

            while not self.stop_event.is_set():
                vp = resolve_fivem_viewport(sct)
                if vp["hwnd"] and vp["hwnd"] != hwnd:
                    hwnd = vp["hwnd"]
                    self.on_log(f"[Đấm Bốc] Đã đồng bộ cửa sổ FiveM: {vp['width']}x{vp['height']} (Màn {vp['mon_idx']})")
                else:
                    hwnd = vp["hwnd"]

                gx, gy, gw, gh = vp["left"], vp["top"], vp["width"], vp["height"]
                sy = vp["ui_scale"]
                area = {"left": gx, "top": gy, "width": gw, "height": gh}
                min_h = max(12, int(round(gh * 0.025)))
                viewport = (hwnd, gx, gy, gw, gh)
                if viewport != row_viewport:
                    row_box = pressed_waiting = None
                    row_viewport = viewport

                if self.debug_request.is_set():
                    self.debug_request.clear()
                    img = grab_bgr(sct, area)
                    if img is not None:
                        os.makedirs(self.debug_dir, exist_ok=True)
                        out_path = self.debug_dir / "dambot_debug.png"
                        cv2.imwrite(str(out_path), img)
                        pink_px = int(pink_mask(img).sum())
                        self.on_log(
                            f"[DEBUG] Đã lưu dam_bot/{out_path.name} ({img.shape[1]}x{img.shape[0]}, điểm hồng={pink_px})"
                        )

                if not hwnd or user32.GetForegroundWindow() != hwnd:
                    row_box = pressed_waiting = None
                    self.on_status("Đang chờ FiveM ở cửa sổ hiện tại…", "#fbbf24", "")
                    self.stop_event.wait(0.10)
                    continue

                now = time.monotonic()

                # Quét nhanh hàng nút Q/D (mỗi ~1ms)
                if row_box is not None and now - last_lit_time < 0.9:
                    x1, y1, x2, y2 = row_box
                    pad = max(2, (y2 - y1) // 5)
                    reg = {
                        "left": gx + x1,
                        "top": gy + y1 + pad,
                        "width": x2 - x1,
                        "height": max(2, (y2 - y1) - 2 * pad),
                    }
                    img = grab_bgr(sct, reg)
                    side = lit_side(img) if img is not None else None

                    if side is None:
                        pressed_waiting = None
                    else:
                        last_lit_time = now
                        if side != pressed_waiting or now - last_press[side] > 0.3:
                            ok_send = key_tap(side, hwnd=hwnd)
                            if not ok_send and not warned_send_fail:
                                warned_send_fail = True
                                self.on_log("[!] Windows chặn SendInput -> hãy chạy run_hub.bat bằng quyền Admin!")
                            last_press[side] = time.monotonic()
                            pressed_waiting = side
                            if not ok_send:
                                continue
                            self.hits += 1
                            self.on_status(
                                f"Đang đấm: Bấm {side.upper()}!",
                                "#f1c40f",
                                f"Số cú đấm: {self.hits}  |  Hiệp xong: {self.rounds}",
                            )
                    self.stop_event.wait(0.001)
                    continue

                # Quét toàn màn hình game (12.5 FPS khi chờ nút Bắt đầu / Tập tiếp để nhẹ CPU)
                if now - last_full_scan < 0.08:
                    self.stop_event.wait(0.08 - (now - last_full_scan))
                    continue
                last_full_scan = now
                bgr = grab_bgr(sct, area)
                if bgr is None:
                    if now - last_status > 2:
                        last_status = now
                        self.on_log("[!] Không chụp được màn hình (chuyển game sang Borderless/Windowed).")
                    continue
                res = analyze_panel(bgr, min_h, sy)

                if now - last_status > 1.5 and res[0] == "none":
                    last_status = now
                    pink_px = int(res[1]) if len(res) > 1 else 0
                    bright = int(bgr[::8, ::8].mean())
                    warn = " (ẢNH ĐEN: chọn Borderless!)" if bright < 5 else ""
                    self.on_status(
                        f"Đang tìm nút Bao Đấm...{warn}",
                        "#2ecc71",
                        f"Điểm nút UI: {pink_px} | Đấm: {self.hits} | Hiệp: {self.rounds}",
                    )

                if res[0] == "start":
                    cx, cy = res[1]
                    self.on_log(f"[BẮT ĐẦU] Click nút Bắt đầu tại ({gx + cx}, {gy + cy})")
                    self.on_status("Click nút Bắt đầu...", "#3498db", f"Đấm: {self.hits}  |  Hiệp: {self.rounds}")
                    ok_click = mouse_click(gx + cx, gy + cy, hwnd=hwnd)
                    if not ok_click and not warned_send_fail:
                        warned_send_fail = True
                        self.on_log("[!] Windows chặn click chuột -> hãy chạy tool bằng quyền Admin!")
                    last_lit_time = time.monotonic()
                    self.stop_event.wait(0.6)
                elif res[0] == "continue":
                    cx, cy = res[1]
                    if mouse_click(gx + cx, gy + cy, hwnd=hwnd):
                        self.rounds += 1
                        self.on_log(f"[HẾT HIỆP {self.rounds}] Click Tập tiếp tại ({gx + cx}, {gy + cy})")
                        self.on_status(f"Hết hiệp {self.rounds} -> Tập tiếp!", "#3498db", f"Đấm: {self.hits}  |  Hiệp: {self.rounds}")
                    pressed_waiting = None
                    last_lit_time = time.monotonic()
                    self.stop_event.wait(0.6)
                elif res[0] == "play":
                    key, box = res[1], res[2]
                    if row_box is None:
                        self.on_log(f"[OK] Đã tìm thấy hàng nút Q/D: {box}")
                    row_box = box
                    last_lit_time = time.monotonic()
                    if pressed_waiting != key:
                        ok_send = key_tap(key, hwnd=hwnd)
                        last_press[key] = time.monotonic()
                        pressed_waiting = key
                        if not ok_send:
                            continue
                        self.hits += 1
                        self.on_status(
                            f"Đang đấm: Bấm {key.upper()}!",
                            "#f1c40f",
                            f"Số cú đấm: {self.hits}  |  Hiệp xong: {self.rounds}",
                        )
                else:
                    if row_box is not None:
                        last_lit_time = time.monotonic() - 0.5
