"""Auto-Join & Ready Lobby Helper cho QUEEN Dance (Audition V3).

Quy trình lặp lại tự động mỗi khi đang không ở trong màn nhảy:
1. Thấy banner [E] MỞ QUEEN DANCE -> nhấn E mở danh sách phòng.
2. Trong danh sách phòng, tìm đúng phòng khớp ảnh mẫu thông tin (tpl_room_info.png)
   rồi click nút vàng THAM GIA ngay bên dưới thẻ phòng đó.
3. Trong PHÒNG CỦA TÔI, tìm nút vàng SẴN SÀNG -> click -> đợi 3.0s kiểm tra lại:
   - Nếu vẫn còn nút vàng SẴN SÀNG -> click lại.
   - Nếu nút vàng đã biến mất -> xác nhận đã sẵn sàng, ngồi đợi vào nhảy!
4. Khi hết bài nhảy và quay lại phòng / ra ngoài sân -> tự động lặp lại quy trình.
"""
from __future__ import annotations

import ctypes
import random
import time
from ctypes import wintypes
from pathlib import Path
from typing import Callable, Optional

import cv2
import numpy as np
import pydirectinput

from .win32_utils import force_activate_window, user32

ROOM_TPL_DIR = Path(__file__).resolve().parent.parent / "audition" / "room_templates"
TPL_OPEN_QUEEN = ROOM_TPL_DIR / "tpl_open_queen.png"
TPL_ROOM_INFO = ROOM_TPL_DIR / "tpl_room_info.png"
TPL_THAM_GIA = ROOM_TPL_DIR / "tpl_tham_gia.png"
TPL_SAN_SANG = ROOM_TPL_DIR / "tpl_san_sang.png"
TPL_LAM_MOI = ROOM_TPL_DIR / "tpl_lam_moi.png"
TPL_HUY_SAN_SANG = ROOM_TPL_DIR / "tpl_huy_san_sang.png"
TPL_ROI_PHONG = ROOM_TPL_DIR / "tpl_roi_phong.png"
TPL_SONG_INROOM = ROOM_TPL_DIR / "tpl_song_inroom.png"

PUL = ctypes.POINTER(ctypes.c_ulong)


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", PUL),
    ]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", PUL),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("u", _INPUTUNION)]


def _send_mouse(flags: int, dx: int = 0, dy: int = 0) -> int:
    inp = _INPUT(type=0, u=_INPUTUNION(mi=_MOUSEINPUT(dx, dy, 0, flags, 0, None)))
    return int(user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp)))


def _move_abs(x: int, y: int) -> None:
    vx, vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    vw, vh = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
    ax = int((x - vx) * 65535 / max(1, vw - 1))
    ay = int((y - vy) * 65535 / max(1, vh - 1))
    _send_mouse(0x0001 | 0x8000 | 0x4000, ax, ay)


def click_screen(x: int, y: int, hwnd: Optional[int] = None, move_away: bool = False) -> bool:
    """Click chuột trái vào tọa độ màn hình (tương thích FiveM NUI)."""
    if hwnd and user32.GetForegroundWindow() != hwnd:
        force_activate_window(hwnd, wait_sec=0.04)
    _move_abs(x - 3, y)
    time.sleep(0.03)
    _move_abs(x, y)
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.05)
    s1 = _send_mouse(0x0002)
    time.sleep(0.06)
    s2 = _send_mouse(0x0004)
    if move_away:
        time.sleep(0.04)
        _move_abs(x, y + 70)
        user32.SetCursorPos(int(x), int(y + 70))
    return s1 > 0 and s2 > 0


def press_e_key(hwnd: Optional[int] = None) -> None:
    """Gửi phím E bằng Win32 Hardware ScanCode (0x12) chuẩn FiveM, fallback pydirectinput."""
    if hwnd and user32.GetForegroundWindow() != hwnd:
        force_activate_window(hwnd, wait_sec=0.04)
    down = _INPUT(type=1, u=_INPUTUNION(ki=_KEYBDINPUT(0, 0x12, 0x0008, 0, None)))
    up = _INPUT(type=1, u=_INPUTUNION(ki=_KEYBDINPUT(0, 0x12, 0x0008 | 0x0002, 0, None)))
    s1 = int(user32.SendInput(1, ctypes.byref(down), ctypes.sizeof(down)))
    time.sleep(0.09)
    s2 = int(user32.SendInput(1, ctypes.byref(up), ctypes.sizeof(up)))
    if s1 == 0 or s2 == 0:
        pydirectinput.keyDown("e", _pause=False)
        time.sleep(0.09)
        pydirectinput.keyUp("e", _pause=False)


def _is_yellow_button(patch_bgr: np.ndarray, min_frac: float = 0.35) -> bool:
    """Xác nhận vùng khớp thực sự có màu vàng kem đặc trưng của nút THAM GIA / SẴN SÀNG."""
    if patch_bgr is None or patch_bgr.size == 0:
        return False
    b = patch_bgr[:, :, 0].astype(np.int16)
    g = patch_bgr[:, :, 1].astype(np.int16)
    r = patch_bgr[:, :, 2].astype(np.int16)
    yel = (r >= 180) & (g >= 145) & (b <= 175) & ((r - b) >= 38)
    return float(yel.mean()) >= min_frac


_RESIZED_TPL_CACHE: dict[tuple[int, int, int], np.ndarray] = {}


def match_multiscale(
    screen_gray: np.ndarray,
    tpl_gray: Optional[np.ndarray],
    scales: tuple[float, ...],
    threshold: float,
    screen_bgr: Optional[np.ndarray] = None,
    require_yellow: bool = False,
) -> Optional[tuple[int, int, int, int, float, float]]:
    """Trả về (x, y, w, h, score, scale) tốt nhất nếu vượt ngưỡng, ngược lại None."""
    if tpl_gray is None or screen_gray is None or screen_gray.size == 0:
        return None
    sh, sw = screen_gray.shape[:2]
    th, tw = tpl_gray.shape[:2]
    tid = id(tpl_gray)

    best = None
    best_score = threshold - 1e-6
    for sc in scales:
        nw = int(round(tw * sc))
        nh = int(round(th * sc))
        if nw < 14 or nh < 10 or nh >= sh or nw >= sw:
            continue
        if nw == tw and nh == th:
            resized = tpl_gray
        else:
            ckey = (tid, nw, nh)
            resized = _RESIZED_TPL_CACHE.get(ckey)
            if resized is None:
                if len(_RESIZED_TPL_CACHE) > 256:
                    _RESIZED_TPL_CACHE.clear()
                interp = cv2.INTER_AREA if sc < 1.0 else cv2.INTER_CUBIC
                resized = cv2.resize(tpl_gray, (nw, nh), interpolation=interp)
                _RESIZED_TPL_CACHE[ckey] = resized
        res = cv2.matchTemplate(screen_gray, resized, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        if max_val > best_score:
            if require_yellow and screen_bgr is not None:
                patch = screen_bgr[max_loc[1] : max_loc[1] + nh, max_loc[0] : max_loc[0] + nw]
                if not _is_yellow_button(patch):
                    continue
            best_score = float(max_val)
            best = (int(max_loc[0]), int(max_loc[1]), nw, nh, best_score, sc)
    return best




def _read_gray(path: Path) -> Optional[np.ndarray]:
    return cv2.imread(str(path), cv2.IMREAD_GRAYSCALE) if path.exists() else None


def extract_song_title(room_info_gray: Optional[np.ndarray]) -> Optional[np.ndarray]:
    """Cắt riêng dòng chữ TRẮNG tên bài hát (VD 'Anesthesia') khỏi ảnh mẫu thẻ phòng.

    Bỏ nốt nhạc hồng bên trái & dòng phụ đề xám '120 BPM • Maze Bank...' -> chỉ còn tên bài,
    nhờ vậy phòng 'Rock Paper Scissors' / 'FLIRT' không thể khớp nhầm (0.58 so với 1.00).
    """
    if room_info_gray is None or room_info_gray.size == 0:
        return None
    h, w = room_info_gray.shape[:2]
    top = room_info_gray[: max(12, int(round(h * 0.57))), :]
    mask = top > 165
    cols = np.where(mask.any(axis=0))[0]
    if cols.size == 0:
        return top.copy()
    # Gom các cột sáng thành cụm (khoảng trống <= 6px coi như cùng chữ) -> lấy cụm rộng nhất = tên bài
    clusters: list[list[int]] = [[int(cols[0]), int(cols[0])]]
    for c in cols[1:]:
        if c - clusters[-1][1] <= 6:
            clusters[-1][1] = int(c)
        else:
            clusters.append([int(c), int(c)])
    x1, x2 = max(clusters, key=lambda cl: cl[1] - cl[0])
    rows = np.where(mask[:, x1 : x2 + 1].any(axis=1))[0]
    y1, y2 = int(rows.min()), int(rows.max())
    x1, x2 = max(0, x1 - 3), min(w, x2 + 6)
    y1, y2 = max(0, y1 - 2), min(top.shape[0], y2 + 3)
    crop = top[y1:y2, x1:x2]
    if crop.shape[0] < 8 or crop.shape[1] < 24:
        return top.copy()
    return crop.copy()


class QueenDanceRoomHelper:
    """Tự động: [E] Mở Queen Dance -> tìm ĐÚNG phòng bài Anesthesia -> THAM GIA -> SẴN SÀNG.

    - Mỗi thao tác (nhấn E / THAM GIA / SẴN SÀNG / RỜI PHÒNG) đều chờ ngẫu nhiên 1-2s trước khi bấm,
      và chỉ bấm nếu sau thời gian chờ mục tiêu VẪN còn trên màn hình.
    - Phân biệt nút 'SẴN SÀNG' với 'HỦY SẴN SÀNG' -> không bao giờ tự hủy sẵn sàng.
    - Trong phòng mà bài hát không phải Anesthesia -> không bấm sẵn sàng, đợi 6s rồi tự RỜI PHÒNG.
    """

    READY_RECHECK_SEC = 3.0
    OPEN_E_COOLDOWN_SEC = 2.5
    JOIN_COOLDOWN_SEC = 3.0
    REFRESH_COOLDOWN_SEC = 4.0
    WRONG_SONG_LEAVE_SEC = 6.0
    SCAN_INTERVAL_SEC = 0.25

    LOBBY_SCALES = (0.68, 0.74, 0.80, 0.86, 0.92, 0.96, 1.00, 1.04, 1.09, 1.15, 1.22, 1.30, 1.40)
    BTN_SCALES = (0.67, 0.75, 0.83, 0.92, 1.00, 1.08, 1.17, 1.25, 1.33, 1.45, 1.60, 1.75, 1.90, 2.10)

    def __init__(self, on_log: Callable[[str], None], on_status: Optional[Callable[[str, str, str], None]] = None):
        self.on_log = on_log
        self.on_status = on_status
        self.action_delay_min = 1.0
        self.action_delay_max = 2.0

        self.tpl_open: Optional[np.ndarray] = None
        self.tpl_room_info: Optional[np.ndarray] = None
        self.tpl_song_title: Optional[np.ndarray] = None
        self.tpl_tham_gia: Optional[np.ndarray] = None
        self.tpl_san_sang: Optional[np.ndarray] = None
        self.tpl_huy_san_sang: Optional[np.ndarray] = None
        self.tpl_roi_phong: Optional[np.ndarray] = None
        self.tpl_song_inroom: Optional[np.ndarray] = None
        self.tpl_lam_moi: Optional[np.ndarray] = None

        self.last_scan_t = 0.0
        self.last_e_t = 0.0
        self.last_join_t = 0.0
        self.last_refresh_t = 0.0
        self.ready_clicked_at: Optional[float] = None
        self.ready_confirmed = False
        self.ready_click_count = 0
        self.wrong_song_since: Optional[float] = None
        self._pending: Optional[dict] = None
        self._want: Optional[str] = None
        self._scale_cache: dict[str, float] = {}
        self.reload_templates()

    # ───────────────────────── Templates ─────────────────────────
    def reload_templates(self) -> None:
        self._scale_cache.clear()
        _RESIZED_TPL_CACHE.clear()
        self.tpl_open = _read_gray(TPL_OPEN_QUEEN)
        self.tpl_room_info = _read_gray(TPL_ROOM_INFO)
        self.tpl_song_title = extract_song_title(self.tpl_room_info)
        self.tpl_tham_gia = _read_gray(TPL_THAM_GIA)
        self.tpl_san_sang = _read_gray(TPL_SAN_SANG)
        self.tpl_huy_san_sang = _read_gray(TPL_HUY_SAN_SANG)
        self.tpl_roi_phong = _read_gray(TPL_ROI_PHONG)
        self.tpl_lam_moi = _read_gray(TPL_LAM_MOI)
        # Mẫu tên bài trong phòng: nếu chưa có ảnh riêng -> dùng luôn tên bài cắt từ thẻ phòng
        self.tpl_song_inroom = _read_gray(TPL_SONG_INROOM)
        if self.tpl_song_inroom is None:
            self.tpl_song_inroom = self.tpl_song_title

    def set_action_delay(self, min_sec: float, max_sec: float) -> None:
        lo = max(0.0, float(min_sec))
        hi = max(lo, float(max_sec))
        self.action_delay_min, self.action_delay_max = lo, hi

    # ───────────────────────── Trạng thái ─────────────────────────
    def _reset_room_state(self) -> None:
        self.ready_clicked_at = None
        self.ready_confirmed = False
        self.ready_click_count = 0
        self.wrong_song_since = None
        self._pending = None

    def on_dance_started(self) -> None:
        """Đã vào màn nhảy -> reset trạng thái phòng cho lượt sau."""
        self._reset_room_state()

    def on_dance_ended(self) -> None:
        """Hết bài & thoát ra -> xóa cooldown để mở lại Queen Dance ngay."""
        self.last_scan_t = 0.0
        self.last_e_t = 0.0
        self.last_join_t = 0.0
        self._reset_room_state()

    def _status(self, text: str, color: str) -> None:
        if self.on_status:
            self.on_status(text, color, "")

    def _due(self, kind: str, now: float, label: str) -> bool:
        """Delay ngẫu nhiên 1-2s: lần đầu thấy mục tiêu -> hẹn giờ; hết giờ mà vẫn thấy -> cho phép bấm."""
        self._want = kind
        if self._pending is None or self._pending["kind"] != kind:
            wait = random.uniform(self.action_delay_min, self.action_delay_max)
            self._pending = {"kind": kind, "due": now + wait}
            if wait > 0.05:
                self._status(f"Auto Phòng: Chờ {wait:.1f}s rồi bấm {label}...", "#fbbf24")
                return False
        if now >= self._pending["due"]:
            self._pending = None
            return True
        return False

    # ───────────────────────── Nhận diện ─────────────────────────
    def _match(
        self,
        key: str,
        screen_gray: np.ndarray,
        tpl: Optional[np.ndarray],
        scales: tuple[float, ...],
        threshold: float,
        screen_bgr: Optional[np.ndarray] = None,
        require_yellow: bool = False,
    ):
        """Khớp đa tỉ lệ có nhớ tỉ lệ lần trước -> lần sau chỉ thử 3 tỉ lệ lân cận (nhanh gấp ~5 lần)."""
        if tpl is None:
            return None
        sc0 = self._scale_cache.get(key)
        if sc0 is not None:
            near = (sc0 * 0.95, sc0, sc0 * 1.05)
            hit = match_multiscale(screen_gray, tpl, near, threshold, screen_bgr, require_yellow)
            if hit is not None:
                return hit
        hit = match_multiscale(screen_gray, tpl, scales, threshold, screen_bgr, require_yellow)
        if hit is not None:
            self._scale_cache[key] = hit[5]
        return hit

    def _lobby_scales(self, sw: int) -> tuple[float, ...]:
        es = max(0.55, min(1.85, sw / 1920.0))
        return tuple(round(es * f, 3) for f in (0.86, 0.94, 1.00, 1.06, 1.14))

    def _btn_scales(self, sw: int) -> tuple[float, ...]:
        # Bao phủ cả mẫu cắt ở 1080p (1.0x) lẫn mẫu SẴN SÀNG cắt nhỏ (1.25x ở 1080p)
        es = max(0.55, min(1.85, sw / 1920.0))
        return tuple(round(es * f, 3) for f in (0.88, 0.96, 1.00, 1.06, 1.16, 1.25, 1.34))

    def _top_region(self, gray: np.ndarray) -> np.ndarray:
        return gray[: max(60, int(gray.shape[0] * 0.45)), :]

    def detect_in_room(self, gray: np.ndarray, bgr: Optional[np.ndarray] = None) -> Optional[tuple[int, int, int, int, float, float]]:
        """Đang ở màn PHÒNG CỦA TÔI (đã vào phòng) nếu thấy nút đỏ RỜI PHÒNG ở nửa phải phía trên."""
        top = self._top_region(gray)
        sh_t, sw = top.shape[:2]
        x1, x2 = int(sw * 0.48), int(sw * 0.96)
        y1, y2 = int(sh_t * 0.35), sh_t
        hit = self._match("roi", top[y1:y2, x1:x2], self.tpl_roi_phong, self._btn_scales(sw), threshold=0.84)
        if hit is None:
            return None
        hx, hy, hw, hh, hs, hsc = hit
        rx, ry = x1 + hx, y1 + hy
        if bgr is not None:
            patch = bgr[ry : ry + hh, rx : rx + hw].reshape(-1, 3).astype(np.float32)
            if patch.size:
                b, g, r = patch.mean(axis=0)
                if (r - g) < 55 or r < 100:
                    return None
        return rx, ry, hw, hh, hs, hsc

    def song_ok_in_room(self, gray: np.ndarray) -> bool:
        """Kiểm tra bài hát đã chọn trong phòng có đúng Anesthesia không."""
        if self.tpl_song_inroom is None:
            return True
        sh, sw = gray.shape[:2]
        x1, y1, x2, y2 = int(sw * 0.24), int(sh * 0.22), int(sw * 0.70), int(sh * 0.48)
        hit = self._match("song_in", gray[y1:y2, x1:x2], self.tpl_song_inroom, self._btn_scales(sw), threshold=0.80)
        return hit is not None

    def detect_ready_button(
        self, bgr: np.ndarray, gray: np.ndarray
    ) -> Optional[tuple[int, int, float, bool]]:
        """Trả về (cx, cy, score, is_huy). is_huy=True nghĩa là nút đang là 'HỦY SẴN SÀNG' (đã sẵn sàng)."""
        top = self._top_region(gray)
        sw = top.shape[1]
        x1 = int(sw * 0.45)
        top_r = top[:, x1:]
        top_bgr = bgr[: top.shape[0], x1:]
        b_sc = self._btn_scales(sw)
        rdy = self._match("rdy", top_r, self.tpl_san_sang, b_sc, threshold=0.66, screen_bgr=top_bgr, require_yellow=True)
        huy = self._match("huy", top_r, self.tpl_huy_san_sang, b_sc, threshold=0.86, screen_bgr=top_bgr, require_yellow=True)
        if huy is not None and (rdy is None or huy[4] >= rdy[4] - 0.02):
            hx, hy, hw, hh, hs, _ = huy
            return x1 + hx + hw // 2, hy + hh // 2, hs, True
        if rdy is None:
            return None
        rx, ry, rw, rh, rs, _ = rdy
        if huy is not None:
            # Nút SẴN SÀNG khớp nằm bên trong cụm chữ HỦY SẴN SÀNG -> thực ra đang ở trạng thái đã sẵn sàng
            hx, hy, hw, hh, _, _ = huy
            if hx - 4 <= rx + rw // 2 <= hx + hw + 4 and hy - 6 <= ry + rh // 2 <= hy + hh + 6:
                return x1 + hx + hw // 2, hy + hh // 2, huy[4], True
        return x1 + rx + rw // 2, ry + rh // 2, rs, False

    # Giữ tương thích cũ (audition_3.py / test)
    def detect_san_sang(self, bgr: np.ndarray, gray: np.ndarray):
        res = self.detect_ready_button(bgr, gray)
        if res is None or res[3]:
            return None
        top = self._top_region(gray)
        return match_multiscale(top, self.tpl_san_sang, self._btn_scales(gray.shape[1]), threshold=0.66, screen_bgr=bgr[: top.shape[0], :], require_yellow=True)

    def detect_target_room_and_join(
        self, bgr: np.ndarray, gray: np.ndarray, exact_scale_only: bool = False
    ) -> Optional[tuple[tuple[int, int, int, int, float, float], tuple[int, int]]]:
        """Tìm thẻ phòng có tên bài khớp mẫu (Anesthesia) -> trả về (song_box, (join_cx, join_cy))."""
        if self.tpl_song_title is None:
            return None
        sh, sw = gray.shape[:2]
        rx1, ry1 = int(sw * 0.24), int(sh * 0.20)
        rx2, ry2 = int(sw * 0.72), int(sh * 0.92)
        scales = (round(max(0.55, min(1.85, sw / 1920.0)), 3),) if exact_scale_only else self._lobby_scales(sw)
        hit = self._match("song_lobby", gray[ry1:ry2, rx1:rx2], self.tpl_song_title, scales, threshold=0.82)
        if hit is None:
            return None
        hx, hy, hw, hh, score, sc = hit
        song_box = (rx1 + hx, ry1 + hy, hw, hh, score, sc)
        sx, sy = song_box[0], song_box[1]

        # Nút THAM GIA nằm ngay bên dưới dòng tên bài, bên phải trong cùng thẻ phòng
        bx1 = max(0, sx - int(40 * sc))
        bx2 = min(sw, sx + int(820 * sc))
        by1 = min(sh - 1, sy + int(hh * 1.6))
        by2 = min(sh, sy + int(hh * 8.5))
        if bx2 - bx1 < 30 or by2 - by1 < 14:
            return None
        sub_g = gray[by1:by2, bx1:bx2]
        sub_b = bgr[by1:by2, bx1:bx2]
        join = self._match("join", sub_g, self.tpl_tham_gia, self._btn_scales(sw), threshold=0.62, screen_bgr=sub_b, require_yellow=True)
        if join is None:
            return None
        jx, jy, jw, jh, _, _ = join
        return song_box, (bx1 + jx + jw // 2, by1 + jy + jh // 2)

    def detect_open_queen(self, bgr: np.ndarray, gray: np.ndarray) -> Optional[tuple[int, int, int, int, float, float]]:
        sh, sw = gray.shape[:2]
        x1, x2 = 0, max(120, int(sw * 0.36))
        y1, y2 = int(sh * 0.30), int(sh * 0.70)
        hit = self._match("open_q", gray[y1:y2, x1:x2], self.tpl_open, self._lobby_scales(sw), threshold=0.62)
        if hit is None:
            return None
        hx, hy, ow, oh, hscore, sc = hit
        ox, oy = x1 + hx, y1 + hy
        left_patch = bgr[oy : oy + oh, ox : ox + max(12, int(ow * 0.22))]
        if left_patch.size == 0:
            return None
        b = left_patch[:, :, 0].astype(np.int16)
        g = left_patch[:, :, 1].astype(np.int16)
        r = left_patch[:, :, 2].astype(np.int16)
        gold_px = int(((r >= 160) & (g >= 125) & (b <= 180) & ((r - b) >= 32)).sum())
        if gold_px < max(12, int(25 * (sc ** 2))):
            return None
        return ox, oy, ow, oh, hscore, sc

    def detect_lam_moi(self, gray: np.ndarray) -> Optional[tuple[int, int]]:
        if self.tpl_lam_moi is None:
            return None
        sh, sw = gray.shape[:2]
        rx1, ry1 = int(sw * 0.58), int(sh * 0.14)
        rx2, ry2 = int(sw * 0.76), int(sh * 0.30)
        hit = self._match("lam_moi", gray[ry1:ry2, rx1:rx2], self.tpl_lam_moi, self._lobby_scales(sw), threshold=0.80)
        if hit is None:
            return None
        lx, ly, lw, lh, _, _ = hit
        return rx1 + lx + lw // 2, ry1 + ly + lh // 2

    # ───────────────────────── Vòng lặp ─────────────────────────
    def step(
        self,
        full_bgr: np.ndarray,
        gx: int,
        gy: int,
        hwnd: Optional[int] = None,
        *,
        can_open: Optional[Callable[[], bool]] = None,
    ) -> str:
        """1 bước kiểm tra sảnh. Trả về: none | wait_delay | pressed_e | joined | refreshed_list |
        clicked_ready | ready_wait | wrong_song_wait | left_room."""
        now = time.time()
        if now - self.last_scan_t < self.SCAN_INTERVAL_SEC:
            return "none" if self._pending is None else "wait_delay"
        self.last_scan_t = now
        if full_bgr is None or full_bgr.size == 0:
            return "none"

        self._want = None
        result = self._step_inner(full_bgr, gx, gy, hwnd, now, can_open)
        # Mục tiêu đang chờ đã biến mất (đổi màn hình) -> hủy hẹn giờ, lần sau thấy lại sẽ đếm lại 1-2s
        if self._pending is not None and self._pending["kind"] != self._want:
            self._pending = None
        return result

    def _step_inner(
        self, bgr: np.ndarray, gx: int, gy: int, hwnd: Optional[int], now: float,
        can_open: Optional[Callable[[], bool]] = None,
    ) -> str:
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)

        # ── NGOÀI SÂN (kiểm tra cực nhanh ~5ms trước): thấy [E] MỞ QUEEN DANCE màu vàng sáng -> chưa mở sảnh NUI ──
        if (now - self.last_e_t) >= self.OPEN_E_COOLDOWN_SEC:
            open_hit = self.detect_open_queen(bgr, gray)
            if open_hit is not None:
                self.wrong_song_since = None
                self.ready_clicked_at = None
                self.ready_confirmed = False
                if self._due("open_e", now, "[E] mở Queen Dance"):
                    if can_open is not None and not can_open():
                        return "wait_delay"
                    press_e_key(hwnd=hwnd)
                    self.last_e_t = now
                    self.on_log(f"[Auto Phòng] Thấy [E] MỞ QUEEN DANCE (khớp {open_hit[4]:.2f}) -> đã nhấn E!")
                    self._status("Auto Phòng: Đã nhấn E mở Queen Dance...", "#a78bfa")
                    return "pressed_e"
                return "wait_delay"

        # ── TRONG PHÒNG ──
        roi_hit = self.detect_in_room(gray, bgr)
        if roi_hit is not None:
            if not self.song_ok_in_room(gray):
                if self.wrong_song_since is None:
                    self.wrong_song_since = now
                    self.on_log("[Auto Phòng] Phòng này KHÔNG phải bài Anesthesia -> không bấm Sẵn sàng.")
                left = self.WRONG_SONG_LEAVE_SEC - (now - self.wrong_song_since)
                if left > 0:
                    self._status(f"Auto Phòng: Sai bài, đợi chủ phòng đổi ({left:.0f}s) rồi rời...", "#fb923c")
                    return "wrong_song_wait"
                if self._due("leave", now, "RỜI PHÒNG"):
                    rx, ry, rw, rh, _, _ = roi_hit
                    click_screen(gx + rx + rw // 2, gy + ry + rh // 2, hwnd=hwnd, move_away=True)
                    self.on_log("[Auto Phòng] Sai bài quá 6s -> đã bấm RỜI PHÒNG, quay lại tìm phòng Anesthesia.")
                    self._reset_room_state()
                    self.last_join_t = now
                    return "left_room"
                return "wait_delay"

            self.wrong_song_since = None
            rb = self.detect_ready_button(bgr, gray)
            if rb is None:
                return "ready_wait"
            cx, cy, score, is_huy = rb
            if is_huy:
                if not self.ready_confirmed:
                    self.ready_confirmed = True
                    self.on_log("[Auto Phòng] Đã SẴN SÀNG (nút đổi thành HỦY SẴN SÀNG) -> chờ chủ phòng bắt đầu...")
                    self._status("Auto Phòng: Đã SẴN SÀNG - Đang chờ nhảy...", "#4ade80")
                return "ready_wait"

            # Nút SẴN SÀNG (chưa sẵn sàng)
            self.ready_confirmed = False
            if self.ready_clicked_at is not None and (now - self.ready_clicked_at) < self.READY_RECHECK_SEC:
                return "ready_wait"
            if self._due("ready", now, "SẴN SÀNG"):
                click_screen(gx + cx, gy + cy, hwnd=hwnd, move_away=True)
                self.ready_clicked_at = now
                self.ready_click_count += 1
                tag = "" if self.ready_click_count == 1 else f" (lần #{self.ready_click_count})"
                self.on_log(f"[Auto Phòng] Đúng bài Anesthesia -> đã bấm [SẴN SÀNG]{tag} (khớp {score:.2f}).")
                self._status("Auto Phòng: Đã bấm SẴN SÀNG, kiểm tra lại sau 3s...", "#fbbf24")
                return "clicked_ready"
            return "wait_delay"

        self.wrong_song_since = None
        self.ready_clicked_at = None
        self.ready_confirmed = False

        # ── DANH SÁCH PHÒNG: kiểm tra nhanh nút LÀM MỚI rồi tìm đúng phòng Anesthesia ──
        if (now - self.last_join_t) >= self.JOIN_COOLDOWN_SEC:
            lm = self.detect_lam_moi(gray)
            room_res = self.detect_target_room_and_join(
                bgr, gray, exact_scale_only=(lm is None and self.tpl_lam_moi is not None)
            )
            if room_res is not None:
                song_box, (jcx, jcy) = room_res
                if self._due("join", now, "THAM GIA phòng Anesthesia"):
                    click_screen(gx + jcx, gy + jcy, hwnd=hwnd, move_away=True)
                    self.last_join_t = now
                    self.on_log(f"[Auto Phòng] Thấy phòng bài Anesthesia (khớp {song_box[4]:.2f}) -> đã bấm [THAM GIA]!")
                    self._status("Auto Phòng: Đã bấm THAM GIA phòng Anesthesia...", "#38bdf8")
                    return "joined"
                return "wait_delay"

            # Đang ở danh sách phòng nhưng chưa có phòng Anesthesia -> LÀM MỚI định kỳ
            if lm is not None:
                if (now - self.last_refresh_t) >= self.REFRESH_COOLDOWN_SEC:
                    click_screen(gx + lm[0], gy + lm[1], hwnd=hwnd, move_away=True)
                    self.last_refresh_t = now
                    self._status("Auto Phòng: Chưa có phòng Anesthesia - đang LÀM MỚI...", "#38bdf8")
                    return "refreshed_list"
                return "none"

        return "none"
