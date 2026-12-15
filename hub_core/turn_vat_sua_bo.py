"""Auto Vắt Sữa Bò [E] turn worker (ported from updated auto_vat_sua_bo/app.py with multi-color theme minigame + real W/A/S/D glyphs)."""
from __future__ import annotations

import ctypes
import json
import time
from pathlib import Path
from typing import Callable, Optional

import cv2
import numpy as np
import pydirectinput
from PIL import Image, ImageDraw, ImageFont

from .win32_utils import (
    BaseTurnWorker,
    create_mss,
    find_fivem_window,
    list_all_monitors,
    resolve_fivem_viewport,
    user32,
    validate_custom_region,
)

pydirectinput.PAUSE = 0
pydirectinput.FAILSAFE = False

ASSET_DIR = Path(__file__).resolve().parent.parent / "auto_vat_sua_bo"
TEMPLATE_PATH = ASSET_DIR / "template.png"
PRESS_TEMPLATE_PATH = ASSET_DIR / "template_press.png"
PRESS_TEMPLATE_V2_PATH = ASSET_DIR / "template_press_v2.png"
CONFIG_PATH = ASSET_DIR / "config.json"
SCAN_CHECK_PATH = ASSET_DIR / "last_scan_check.png"

DEFAULT_CONFIG = {
    "threshold": 0.72,
    "cooldown": 1.0,
    "scan_interval": 0.08,
    "once_per_appear": True,
    "multi_scale": False,
    "auto_minigame": True,
    "minigame_wait_timeout": 15.0,
    "always_on_top": False,
    "monitor_index": 0,  # 0 = Tự động (theo FiveM), 1..N = Màn cụ thể
    "region": None,
    "minigame_region": None,
}


def send_game_key(key_name: str) -> None:
    """Gửi phím phần cứng chuẩn pydirectinput (giữ 70ms giống hệt bản auto_vat_sua_bo đã test chuẩn)."""
    k = key_name.lower()
    pydirectinput.keyDown(k)
    time.sleep(0.07)
    pydirectinput.keyUp(k)


def _hwnd_pid(hwnd: int) -> int:
    if not hwnd:
        return 0
    pid = ctypes.c_ulong(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def is_safe_to_press_key(hub_hwnd: int = 0) -> tuple[bool, bool]:
    """Chặn gõ nhầm phím E/WASD vào khung chat Discord/Trình duyệt/Hub khi người chơi Alt+Tab ra ngoài."""
    fg = int(user32.GetForegroundWindow() or 0)
    if not fg or (hub_hwnd and fg == hub_hwnd):
        return False, True

    game_hwnd = int(user32.FindWindowW("grcWindow", None) or 0)
    if not game_hwnd:
        found_hwnd, _ = find_fivem_window()
        game_hwnd = int(found_hwnd or 0)

    if game_hwnd:
        if fg == game_hwnd:
            return True, False
        g_pid = _hwnd_pid(game_hwnd)
        if g_pid and _hwnd_pid(fg) == g_pid:
            return True, False
        return False, True

    cls_buf = ctypes.create_unicode_buffer(128)
    user32.GetClassNameW(fg, cls_buf, 128)
    if cls_buf.value in {
        "Chrome_WidgetWin_1",
        "Chrome_WidgetWin_0",
        "MozillaWindowClass",
        "CASCADIA_HOSTING_WINDOW_CLASS",
        "ConsoleWindowClass",
    }:
        return False, True
    return True, False


def list_monitors(force_refresh: bool = True) -> list[tuple[int, dict, bool]]:
    return list_all_monitors(force_refresh=force_refresh)


def get_vsb_monitor_and_index(sct, cfg: dict) -> tuple[int, dict]:
    """Dùng chung bộ bắt cửa sổ FiveM Auto-Scale: tự lấy đúng khung vẽ FiveM trên mọi màn hình & độ phân giải."""
    vp = resolve_fivem_viewport(
        sct,
        monitor_idx=int(cfg.get("monitor_index") or 0),
        custom_region=cfg.get("region"),
    )
    return vp["mon_idx"], vp


def get_game_monitor(sct, cfg: dict) -> dict:
    _, mon = get_vsb_monitor_and_index(sct, cfg)
    return mon


def load_config() -> dict:
    if CONFIG_PATH.exists():
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            return {**DEFAULT_CONFIG, **data}
        except Exception:
            pass
    return DEFAULT_CONFIG.copy()


def save_config(cfg: dict) -> None:
    try:
        ASSET_DIR.mkdir(parents=True, exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


def _load_gray_tpl(path: Path) -> Optional[np.ndarray]:
    if path.exists():
        tpl = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        if tpl is not None:
            return tpl
    return None


def build_glyph_templates() -> dict[str, list[np.ndarray]]:
    """Nạp toàn bộ ảnh glyph thật trong game (glyph_W/A/S/D*.png gồm cả v1 & v2), dự phòng font nếu thiếu file."""
    templates: dict[str, list[np.ndarray]] = {}
    for ch in "WASD":
        variants: list[np.ndarray] = []
        for p in sorted(ASSET_DIR.glob(f"glyph_{ch}*.png")):
            img = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
            if img is not None:
                variants.append(cv2.resize(img, (24, 24), interpolation=cv2.INTER_AREA))
        if not variants:
            font_paths = ["C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf"]
            fonts = [ImageFont.truetype(fp, 64) for fp in font_paths if Path(fp).exists()] or [ImageFont.load_default()]
            for font in fonts:
                canvas = Image.new("L", (100, 100), 0)
                draw = ImageDraw.Draw(canvas)
                draw.text((20, 10), ch, fill=255, font=font)
                arr = np.array(canvas)
                ys, xs = np.where(arr > 128)
                if len(ys) > 0:
                    crop = arr[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
                    variants.append(cv2.resize(crop, (24, 24), interpolation=cv2.INTER_AREA))
        if variants:
            templates[ch] = variants
    return templates


PRESS_TEMPLATE = _load_gray_tpl(PRESS_TEMPLATE_PATH)
PRESS_TEMPLATE_V2 = _load_gray_tpl(PRESS_TEMPLATE_V2_PATH)
GLYPH_TEMPLATES = build_glyph_templates()

_RAY_ANGLES = np.arange(0.0, 360.0, 1.0)
_RAY_COS = np.cos(np.radians(_RAY_ANGLES))
_RAY_SIN = np.sin(np.radians(_RAY_ANGLES))
_PRESS_SCALE_CACHE: dict[tuple[int, float], np.ndarray] = {}
_CLOSE_KERNEL_CACHE: dict[int, np.ndarray] = {}


def _get_close_kernel(ksz: int) -> np.ndarray:
    k = _CLOSE_KERNEL_CACHE.get(ksz)
    if k is None:
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ksz, ksz))
        _CLOSE_KERNEL_CACHE[ksz] = k
    return k


def _scaled_press_tpl(tpl: np.ndarray, ratio: float) -> np.ndarray:
    if abs(ratio - 1.0) <= 0.03:
        return tpl
    key = (id(tpl), ratio)
    cached = _PRESS_SCALE_CACHE.get(key)
    if cached is not None:
        return cached
    ph0, pw0 = tpl.shape
    resized = cv2.resize(
        tpl,
        (max(12, int(round(pw0 * ratio))), max(6, int(round(ph0 * ratio)))),
        interpolation=cv2.INTER_AREA if ratio < 1.0 else cv2.INTER_LINEAR,
    )
    _PRESS_SCALE_CACHE[key] = resized
    return resized


def _extract_glyph_score(lbin: np.ndarray, min_area: int) -> tuple[Optional[str], float]:
    num_labels, _, stats, _ = cv2.connectedComponentsWithStats(lbin)
    valid = [i for i in range(1, num_labels) if stats[i, cv2.CC_STAT_AREA] >= min_area]
    if not valid:
        return None, -1.0

    gx1 = min(stats[i, cv2.CC_STAT_LEFT] for i in valid)
    gy1 = min(stats[i, cv2.CC_STAT_TOP] for i in valid)
    gx2 = max(stats[i, cv2.CC_STAT_LEFT] + stats[i, cv2.CC_STAT_WIDTH] for i in valid)
    gy2 = max(stats[i, cv2.CC_STAT_TOP] + stats[i, cv2.CC_STAT_HEIGHT] for i in valid)
    glyph = lbin[gy1:gy2, gx1:gx2]
    if glyph.shape[0] < 5 or glyph.shape[1] < 3:
        return None, -1.0

    g_24 = cv2.resize(glyph, (24, 24), interpolation=cv2.INTER_AREA)

    best_ch, best_s = None, -1.0
    for ch, variants in GLYPH_TEMPLATES.items():
        for tpl_24 in variants:
            s = float(cv2.matchTemplate(g_24, tpl_24, cv2.TM_CCOEFF_NORMED)[0][0])
            if s > best_s:
                best_s, best_ch = s, ch
    return best_ch, best_s


def _recognize_key(gray: np.ndarray, cx: float, cy: float, R: float) -> Optional[str]:
    half_w = max(10, int(round(0.25 * R)))
    half_h = max(9, int(round(0.18 * R)))
    x1 = max(0, int(cx - half_w))
    x2 = min(gray.shape[1], int(cx + half_w))
    y1 = max(0, int(cy - half_h))
    y2 = min(gray.shape[0], int(cy + half_h))
    if x2 <= x1 + 4 or y2 <= y1 + 4:
        return None

    roi = gray[y1:y2, x1:x2]
    min_area = max(5, int(12 * ((R / 95.0) ** 2)))

    # Ưu tiên ngưỡng chuẩn 165; nếu nền tâm sáng màu hoặc Reshade tối làm điểm khớp < 0.70 thì thử thêm Otsu & 142
    _, lbin1 = cv2.threshold(roi, 165, 255, cv2.THRESH_BINARY)
    best_ch, best_s = _extract_glyph_score(lbin1, min_area)
    if best_s >= 0.70:
        return best_ch

    _, lbin_otsu = cv2.threshold(roi, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    ch_o, s_o = _extract_glyph_score(lbin_otsu, min_area)
    if s_o > best_s:
        best_ch, best_s = ch_o, s_o

    if best_s < 0.65:
        _, lbin_lo = cv2.threshold(roi, 142, 255, cv2.THRESH_BINARY)
        ch_l, s_l = _extract_glyph_score(lbin_lo, min_area)
        if s_l > best_s:
            best_ch, best_s = ch_l, s_l

    return best_ch if best_s >= 0.45 else None


def _extract_best_arc(
    mask_bool: np.ndarray, cx: float, cy: float, ratio: float = 1.0
) -> Optional[tuple[float, float, int]]:
    """Nối liền khe hở kim trắng/chấm tròn đầu kim trên cung mục tiêu và trả về (arc_cx, arc_half, pixel_count)."""
    ksz = max(11, int(round(17 * ratio)) | 1)
    mag_bridged = cv2.morphologyEx(mask_bool.astype(np.uint8), cv2.MORPH_CLOSE, _get_close_kernel(ksz))
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(mag_bridged)
    if num_labels < 2:
        return None
    best_lbl = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    ys, xs = np.where((labels == best_lbl) & mask_bool)
    if len(xs) < max(28, int(60 * ratio * ratio)):
        return None

    angles_p = np.degrees(np.arctan2(ys - cy, xs - cx)) % 360.0
    rads_p = np.radians(angles_p)
    arc_cx = float(np.degrees(np.arctan2(np.sin(rads_p).mean(), np.cos(rads_p).mean())) % 360.0)
    arc_diffs = np.abs((angles_p - arc_cx + 180.0) % 360.0 - 180.0)
    arc_half = float(np.percentile(arc_diffs, 97))
    if arc_half < 5.0 or arc_half > 78.0:
        return None
    return arc_cx, arc_half, int(len(xs))


def detect_minigame(bgr: np.ndarray, screen_h: int = 1080) -> Optional[dict]:
    """
    Nhận diện vòng tròn Minigame Vắt Sữa Bò đa màu (ported 1:1 từ bản cập nhật auto_vat_sua_bo/app.py + Auto-Scale):
      1. Định vị tâm (cx, cy) & vị trí chữ qua mẫu chữ PRESS (hỗ trợ cả template_press.png & template_press_v2.png).
      2. Tự động bắt màu cung mục tiêu theo màu đĩa tròn trung tâm (xanh lá, hồng, vàng, cyan, tím, cam... mọi theme!)
         kèm bộ lọc màu dự phòng khi nền tâm màu xám/đen.
      3. Quét 360 tia tìm kim trắng tinh khiết [0.52*R, 0.98*R].
      4. Nhận diện chữ W/A/S/D phía trên chữ PRESS bằng bộ glyph thật trong game.
    """
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    ratio = round(max(0.55, min(2.2, screen_h / 1080.0)), 3)
    gh, gw = gray.shape[:2]

    # ── 1. Anchor exact circle center (cx, cy) & glyph center via static PRESS template ──
    cx = cy = glyph_cy = R = None
    for tpl_p, thr_p, dy_c, dy_g in (
        (PRESS_TEMPLATE, 0.66, 11.0, 16.0),
        (PRESS_TEMPLATE_V2, 0.63, 15.5, 20.5),
    ):
        if cx is not None or tpl_p is None:
            continue
        pt = _scaled_press_tpl(tpl_p, ratio)
        ph, pw = pt.shape
        if gh >= ph + 20 and gw >= pw + 20:
            res = cv2.matchTemplate(gray, pt, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            used_r = ratio
            # Bù lệch tỉ lệ khi chơi Windowed hoặc đổi sang màn phụ Laptop 125% / 150% DPI
            if max_val < thr_p:
                for alt_r in (
                    round(ratio * 0.80, 3),
                    round(ratio * 0.93, 3),
                    round(ratio * 1.07, 3),
                    round(ratio * 1.25, 3),
                    round(ratio * 1.50, 3),
                ):
                    pt_a = _scaled_press_tpl(tpl_p, alt_r)
                    pha, pwa = pt_a.shape
                    if gh >= pha + 16 and gw >= pwa + 16:
                        _, v_a, _, l_a = cv2.minMaxLoc(cv2.matchTemplate(gray, pt_a, cv2.TM_CCOEFF_NORMED))
                        if v_a > max_val:
                            max_val, max_loc, pw, used_r = v_a, l_a, pwa, alt_r
            if max_val >= thr_p:
                cx = float(max_loc[0] + pw / 2.0)
                cy = float(max_loc[1] - dy_c * used_r)
                glyph_cy = float(max_loc[1] - dy_g * used_r)
                R = 95.0 * used_r
                ratio = used_r

    if cx is None or cy is None or glyph_cy is None or R is None:
        return None

    # ── 2. Multi-color target arc in ring [0.80*R, 1.08*R] ──
    pad = int(np.ceil(1.08 * R)) + 1
    left, top = max(0, int(cx) - pad), max(0, int(cy) - pad)
    right, bottom = min(gw, int(cx) + pad + 1), min(gh, int(cy) + pad + 1)
    if left >= right or top >= bottom:
        return None
    ring_bgr = bgr[top:bottom, left:right]
    ring_x, ring_y = cx - left, cy - top
    hsv = cv2.cvtColor(ring_bgr, cv2.COLOR_BGR2HSV)
    H, S, V = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    Y_i, X_i = np.ogrid[: ring_bgr.shape[0], : ring_bgr.shape[1]]
    dist_map = np.sqrt((X_i - ring_x) ** 2 + (Y_i - ring_y) ** 2)
    ring_mask = (dist_map >= 0.80 * R) & (dist_map <= 1.08 * R)

    arc_found: Optional[tuple[float, float, int]] = None
    arc_color = "unknown"

    # 2a. Dynamic theme hue matching from the opaque dark center disk (handles green, pink, yellow & any new theme color)
    inner_mask = (dist_map <= 0.40 * R) & (S >= 70) & (V >= 18) & (V <= 120)
    if int(inner_mask.sum()) >= max(60, int(180 * ratio * ratio)):
        h_rad = np.radians(H[inner_mask].astype(np.float32) * 2.0)
        sin_m, cos_m = float(np.sin(h_rad).mean()), float(np.cos(h_rad).mean())
        if np.hypot(sin_m, cos_m) >= 0.70:
            c_hue = (float(np.degrees(np.arctan2(sin_m, cos_m))) % 360.0) / 2.0
            h_f = H.astype(np.float32)
            h_diff = np.minimum(np.abs(h_f - c_hue), 180.0 - np.abs(h_f - c_hue))
            min_s = 115 if 95.0 <= c_hue <= 130.0 else 55
            min_v = 145 if 12.0 <= c_hue <= 42.0 else 120
            dyn_mask = (h_diff <= 15.0) & (S >= min_s) & (V >= min_v) & ring_mask
            arc_found = _extract_best_arc(dyn_mask, ring_x, ring_y, ratio)
            if arc_found is not None:
                arc_color = f"hue:{c_hue:.0f}"

    # 2b. Fallback explicit color masks covering 100% of the 0..180 HSV wheel (if center disk is neutral dark grey/black)
    if arc_found is None:
        candidates = (
            ("green",   (H >= 39) & (H <= 95) & (S >= 80) & (V >= 125) & ring_mask),
            ("magenta", ((H >= 145) | (H <= 6)) & (S >= 45) & (V >= 120) & ring_mask),
            ("cyan",    (H >= 85) & (H <= 105) & (S >= 115) & (V >= 155) & ring_mask),
            ("blue",    (H >= 102) & (H <= 126) & (S >= 105) & (V >= 140) & ring_mask),
            ("yellow",  (H >= 14) & (H <= 39) & (S >= 120) & (V >= 165) & ring_mask),
            ("orange",  (H >= 5) & (H <= 20) & (S >= 115) & (V >= 145) & ring_mask),
            ("purple",  (H >= 125) & (H < 145) & (S >= 80) & (V >= 130) & ring_mask),
        )
        for cname, cmask in candidates:
            cand = _extract_best_arc(cmask, ring_x, ring_y, ratio)
            if cand is not None and (arc_found is None or cand[2] > arc_found[2]):
                arc_found = cand
                arc_color = cname

    if arc_found is None:
        return None
    arc_cx, arc_half, _ = arc_found

    # ── 3. Pure-white needle via 360 radial rays [0.52*R, 0.98*R] ──
    rs = np.linspace(0.52 * R, 0.98 * R, 18)
    r_xs = np.clip((cx + np.outer(_RAY_COS, rs)).astype(int), 0, gw - 1) - left
    r_ys = np.clip((cy + np.outer(_RAY_SIN, rs)).astype(int), 0, gh - 1) - top
    min_bgr = ring_bgr[r_ys, r_xs, :3].min(axis=2).astype(np.float32)
    ray_scores = (min_bgr - 2.0 * S[r_ys, r_xs].astype(np.float32)).mean(axis=1)
    if float(ray_scores.max()) < float(np.median(ray_scores)) + 36.0:
        return None
    pk = int(np.argmax(ray_scores))
    v_l = float(ray_scores[(pk - 1) % 360])
    v_m = float(ray_scores[pk])
    v_r = float(ray_scores[(pk + 1) % 360])
    denom = v_l - 2.0 * v_m + v_r
    sub_deg = max(-0.5, min(0.5, 0.5 * (v_l - v_r) / denom)) if abs(denom) > 1e-5 else 0.0
    a_needle = float((_RAY_ANGLES[pk] + sub_deg) % 360.0)

    # ── 4. Recognize key (W/A/S/D) above PRESS inside center disk ──
    key = _recognize_key(gray, cx, glyph_cy, R)

    return {
        "key": key,
        "needle": a_needle,
        "arc_cx": arc_cx,
        "arc_half": arc_half,
        "cx": cx,
        "cy": cy,
        "R": R,
        "color": arc_color,
    }


def _colored_icon_pixels(hsv: np.ndarray) -> int:
    """Đếm số pixel icon/nút có màu sắc (hồng, xanh, vàng, tím, cyan...) để loại bỏ khung chữ xám/trắng."""
    return int(((hsv[:, :, 1] >= 45) & (hsv[:, :, 2] >= 115)).sum())


class VatSuaBoTurnWorker(BaseTurnWorker):
    def __init__(
        self,
        on_log: Callable[[str], None],
        on_status: Callable[[str, str, str], None],
        cfg: dict,
        get_hub_hwnd: Optional[Callable[[], int]] = None,
        on_scan_preview: Optional[Callable[[np.ndarray, str], None]] = None,
    ):
        super().__init__(on_log, on_status)
        self.cfg = cfg
        self.get_hub_hwnd = get_hub_hwnd
        self.on_scan_preview = on_scan_preview

        self.press_count = 0
        self.minigame_count = 0
        self.template_gray: Optional[np.ndarray] = None
        self.template_core_gray: Optional[np.ndarray] = None
        self.template_has_accent = False
        self.template_size = (0, 0)
        self._scale_cache: dict[tuple[int, float], np.ndarray] = {}
        self.reload_template()

    @staticmethod
    def _extract_e_core(gray: np.ndarray) -> np.ndarray:
        """Tách sát phần chữ & icon sáng bên trong hộp [E] VẮT SỮA BÒ, bỏ viền nền chuồng bò/tuyết bên ngoài."""
        h, w = gray.shape[:2]
        if h < 28 or w < 80:
            return gray
        y_top = max(2, int(round(h * 0.16))) if h >= 46 else 2
        y_bot = min(h - 2, int(round(h * 0.88))) if h >= 46 else h - 2
        x_pad = 3
        mid = gray[y_top:y_bot, x_pad : max(x_pad + 1, w - 4)]
        if mid.size == 0:
            return gray
        bright_thr = max(95.0, float(np.percentile(mid, 88)))
        ys, xs = np.where(mid >= bright_thr)
        if len(ys) < 25:
            return gray
        cy1 = max(0, y_top + int(ys.min()) - 4)
        cy2 = min(h, y_top + int(ys.max()) + 5)
        cx1 = max(0, x_pad + int(xs.min()) - 4)
        cx2 = min(w, x_pad + int(xs.max()) + 5)
        if (cy2 - cy1) >= 16 and (cx2 - cx1) >= 50:
            return gray[cy1:cy2, cx1:cx2].copy()
        return gray

    def _get_scaled_tpl(self, tpl: np.ndarray, screen_h: int) -> np.ndarray:
        ratio = round(max(0.5, min(2.2, screen_h / 1080.0)), 3)
        if abs(ratio - 1.0) <= 0.03:
            return tpl
        key = (id(tpl), ratio)
        cached = self._scale_cache.get(key)
        if cached is not None:
            return cached
        th, tw = tpl.shape[:2]
        nw, nh = max(10, int(round(tw * ratio))), max(10, int(round(th * ratio)))
        interp = cv2.INTER_AREA if ratio < 1.0 else cv2.INTER_LINEAR
        resized = cv2.resize(tpl, (nw, nh), interpolation=interp)
        self._scale_cache[key] = resized
        return resized

    def reload_template(self) -> Optional[np.ndarray]:
        """Reload template.png and return BGR image for preview (or None)."""
        self._scale_cache.clear()
        if not TEMPLATE_PATH.exists():
            self.template_gray = None
            self.template_core_gray = None
            self.template_has_accent = False
            self.template_size = (0, 0)
            return None
        bgr = cv2.imread(str(TEMPLATE_PATH))
        if bgr is None:
            return None
        self.template_gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        self.template_core_gray = self._extract_e_core(self.template_gray)
        tpl_hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
        self.template_has_accent = _colored_icon_pixels(tpl_hsv) >= 25
        ch, cw = self.template_core_gray.shape
        self.template_size = (cw, ch)
        return bgr

    def templates_summary(self) -> str:
        ok_mg = "✓" if (PRESS_TEMPLATE is not None or PRESS_TEMPLATE_V2 is not None) else "✗"
        return f"MG:{ok_mg} ({len(GLYPH_TEMPLATES)}/4)"

    def validate_before_start(self) -> Optional[str]:
        if self.template_gray is None:
            return "Chưa có mẫu template.png! Hãy bấm 'Đổi mẫu'."
        r = self.cfg.get("region")
        if r and (r["width"] < self.template_size[0] or r["height"] < self.template_size[1]):
            return "Vùng quét E nhỏ hơn mẫu! Hãy bấm ↺ để đặt lại."
        return None

    def get_roi_e(self, monitor: dict, sct=None) -> dict:
        """Lấy vùng quét [E] người dùng đã chọn trên màn hiện tại, hoặc tự động co giãn góc phải cửa sổ FiveM."""
        valid_custom = validate_custom_region(self.cfg.get("region"), sct, active_vp=monitor)
        if valid_custom is not None:
            return valid_custom
        w, h = monitor["width"], monitor["height"]
        return {
            "left": monitor["left"] + int(w * 0.72),
            "top": monitor["top"] + int(h * 0.34),
            "width": max(40, int(w * 0.28)),
            "height": max(40, int(h * 0.34)),
        }

    @staticmethod
    def _default_mg_region(monitor: dict) -> dict:
        """Khớp chuẩn 560x560 ở 1080p của auto_vat_sua_bo/app.py và tự co giãn theo độ phân giải."""
        side = max(120, int(round(560 * (monitor["height"] / 1080.0))))
        w = min(side, monitor["width"])
        h = min(side, monitor["height"])
        top = monitor["top"] + int(monitor["height"] * 0.56) - h // 2
        top = max(monitor["top"], min(monitor["top"] + monitor["height"] - h, top))
        return {
            "left": monitor["left"] + (monitor["width"] - w) // 2,
            "top": top,
            "width": w,
            "height": h,
        }

    def get_mg_region(self, monitor: dict, sct=None) -> dict:
        valid_mg = validate_custom_region(self.cfg.get("minigame_region"), sct, active_vp=monitor)
        if valid_mg is not None and valid_mg["width"] >= 40 and valid_mg["height"] >= 40:
            return valid_mg
        return self._default_mg_region(monitor)

    def _match_e_prompt(
        self, screen_bgr: np.ndarray, screen_gray: np.ndarray, screen_h: int
    ) -> tuple[float, int, int, tuple[int, int]]:
        tpl_base = self.template_core_gray if self.template_core_gray is not None else self.template_gray
        if tpl_base is None:
            return 0.0, 0, 0, (0, 0)
        tpl = self._get_scaled_tpl(tpl_base, screen_h)
        th, tw = tpl.shape[:2]
        sh, sw = screen_gray.shape[:2]
        use_ms = bool(self.cfg.get("multi_scale", False))

        best = 0.0
        best_box = None
        if sh >= th and sw >= tw:
            res = cv2.matchTemplate(screen_gray, tpl, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            x0, y0 = max_loc
            if float(screen_gray[y0 : y0 + th, x0 : x0 + tw].mean()) <= 185.0:
                best = float(max_val)
                best_box = (x0, y0, tw, th)

        thr_cfg = float(self.cfg.get("threshold", 0.70))
        if use_ms and best < 0.78:
            extra_scales: tuple[float, ...] = (0.75, 0.80, 0.85, 0.93, 1.07, 1.15, 1.25, 1.35, 1.50)
        elif best < thr_cfg:
            # Tự bù tỉ lệ khi đổi qua lại giữa màn 100% DPI và màn phụ Laptop 125% / 150% DPI hoặc Windowed
            extra_scales = (0.80, 0.93, 1.07, 1.25, 1.50)
        else:
            extra_scales = ()

        for sc in extra_scales:
            nw, nh = int(round(tw * sc)), int(round(th * sc))
            if nw < 10 or nh < 10 or nh > sh or nw > sw:
                continue
            resized = self._scale_cache.get((id(tpl), sc))
            if resized is None:
                resized = cv2.resize(tpl, (nw, nh), interpolation=cv2.INTER_AREA if sc < 1.0 else cv2.INTER_LINEAR)
                self._scale_cache[(id(tpl), sc)] = resized
            res = cv2.matchTemplate(screen_gray, resized, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            sx0, sy0 = max_loc
            if float(screen_gray[sy0 : sy0 + nh, sx0 : sx0 + nw].mean()) <= 185.0 and max_val > best:
                best = float(max_val)
                best_box = (sx0, sy0, nw, nh)

        if best_box is None:
            return 0.0, 0, 0, (0, 0)

        bx, by, bw, bh = best_box
        if self.template_has_accent and best >= 0.45:
            patch = screen_bgr[by : by + bh, bx : bx + bw]
            hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
            if _colored_icon_pixels(hsv) < 16:
                return 0.0, 0, 0, (0, 0)

        return best, bx + bw // 2, by + bh // 2, (bw, bh)

    def capture_scan_preview(self, sct=None) -> Optional[np.ndarray]:
        """Chụp 1 tấm ảnh kiểm tra (vẽ khung Xanh cho Vùng [E] + khung Tím cho Vùng Minigame) & trả về ảnh cắt [E]."""
        own_sct = sct is None
        if own_sct:
            sct = create_mss()
        try:
            mon_idx, monitor = get_vsb_monitor_and_index(sct, self.cfg)
            roi_e = self.get_roi_e(monitor, sct)
            mg_reg = self.get_mg_region(monitor, sct)

            full_bgr = cv2.cvtColor(np.asarray(sct.grab(monitor)), cv2.COLOR_BGRA2BGR)
            roi_bgr = cv2.cvtColor(np.asarray(sct.grab(roi_e)), cv2.COLOR_BGRA2BGR)

            score_e = 0.0
            cx = cy = tw = th = 0
            if self.template_gray is not None:
                gray_e = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2GRAY)
                score_e, cx, cy, (tw, th) = self._match_e_prompt(roi_bgr, gray_e, monitor["height"])
                if score_e >= 0.45 and tw > 0 and th > 0:
                    tx1, ty1 = max(0, cx - tw // 2), max(0, cy - th // 2)
                    tx2, ty2 = min(roi_bgr.shape[1] - 1, tx1 + tw), min(roi_bgr.shape[0] - 1, ty1 + th)
                    cv2.rectangle(roi_bgr, (tx1, ty1), (tx2, ty2), (0, 230, 255), 2)

            fh, fw = full_bgr.shape[:2]

            # 1) Vẽ khung Tím cho Vùng Minigame
            mx1 = max(2, min(fw - 3, mg_reg["left"] - monitor["left"]))
            my1 = max(2, min(fh - 3, mg_reg["top"] - monitor["top"]))
            mx2 = max(mx1 + 4, min(fw - 2, mx1 + mg_reg["width"]))
            my2 = max(my1 + 4, min(fh - 2, my1 + mg_reg["height"]))
            cv2.rectangle(full_bgr, (mx1, my1), (mx2, my2), (255, 110, 220), 3)
            mg_txt = f"MINIGAME: {mg_reg['width']}x{mg_reg['height']}"
            cv2.putText(full_bgr, mg_txt, (mx1, max(28, my1 - 10)), cv2.FONT_HERSHEY_SIMPLEX, 0.62, (0, 0, 0), 4)
            cv2.putText(full_bgr, mg_txt, (mx1, max(28, my1 - 10)), cv2.FONT_HERSHEY_SIMPLEX, 0.62, (255, 130, 235), 2)

            # 2) Vẽ khung Xanh lá cho Vùng [E] VẮT SỮA BÒ
            rx1 = max(2, min(fw - 3, roi_e["left"] - monitor["left"]))
            ry1 = max(2, min(fh - 3, roi_e["top"] - monitor["top"]))
            rx2 = max(rx1 + 4, min(fw - 2, rx1 + roi_e["width"]))
            ry2 = max(ry1 + 4, min(fh - 2, ry1 + roi_e["height"]))
            cv2.rectangle(full_bgr, (rx1, ry1), (rx2, ry2), (0, 255, 110), 4)
            if score_e >= 0.45 and tw > 0 and th > 0:
                fx1 = max(0, rx1 + cx - tw // 2)
                fy1 = max(0, ry1 + cy - th // 2)
                cv2.rectangle(full_bgr, (fx1, fy1), (fx1 + tw, fy1 + th), (0, 230, 255), 3)

            banner = f"MAN {mon_idx} | VUNG [E]: {roi_e['width']}x{roi_e['height']} | KHOP E: {score_e:.2f}"
            bx = max(12, min(rx1, fw - 600))
            by = ry1 - 12 if ry1 > 44 else min(fh - 16, ry2 + 28)
            cv2.putText(full_bgr, banner, (bx, by), cv2.FONT_HERSHEY_SIMPLEX, 0.66, (0, 0, 0), 4)
            cv2.putText(full_bgr, banner, (bx, by), cv2.FONT_HERSHEY_SIMPLEX, 0.66, (0, 255, 110), 2)

            ASSET_DIR.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(SCAN_CHECK_PATH), full_bgr)

            pill_info = f"Màn {mon_idx} • Khớp:{score_e:.2f}"
            self.on_log(
                f"[Vắt Sữa Bò] Ảnh kiểm tra: Màn {mon_idx} ({monitor['width']}x{monitor['height']}) | "
                f"Vùng E={roi_e['width']}x{roi_e['height']} | MG={mg_reg['width']}x{mg_reg['height']} | Khớp={score_e:.2f}"
            )
            if self.on_scan_preview:
                self.on_scan_preview(roi_bgr, pill_info)
            return roi_bgr
        except Exception as exc:
            self.on_log(f"[!] Không chụp được ảnh kiểm tra: {exc}")
            return None
        finally:
            if own_sct:
                try:
                    sct.close()
                except Exception:
                    pass

    def _emit_status(self, text: str, color: str, score_str: str = "--") -> None:
        self.on_status(text, color, f"Độ khớp: {score_str}  |  E: {self.press_count}  |  Minigame: {self.minigame_count}")

    def _run_minigame_phase(self, sct, mg_region: dict, screen_h: int, first_detection: Optional[dict]) -> None:
        """Giải vòng tròn Minigame WASD tốc độ cao (125 FPS) giống hệt bản auto_vat_sua_bo/app.py."""
        last_seen_mg = time.perf_counter()
        last_key_press = 0.0
        prev_angle = None
        prev_time = 0.0
        key_votes: dict[str, int] = {}
        my_hwnd = self.get_hub_hwnd() if self.get_hub_hwnd else 0

        while not self.stop_event.is_set():
            now = time.perf_counter()
            if (now - last_seen_mg) > 0.9:
                return

            if first_detection is not None:
                res = first_detection
                first_detection = None
            else:
                try:
                    res = detect_minigame(np.asarray(sct.grab(mg_region)), screen_h)
                except Exception:
                    res = None

            if res is not None:
                last_seen_mg = now
                a_needle = res["needle"]
                arc_cx = res["arc_cx"]
                arc_half = res["arc_half"]

                # Reset key votes ngay lập tức nếu kim nhảy về đầu vòng mới
                if prev_angle is not None:
                    jump = abs((a_needle - prev_angle + 180.0) % 360.0 - 180.0)
                    if jump > 80.0:
                        key_votes.clear()

                if res["key"]:
                    key_votes[res["key"]] = key_votes.get(res["key"], 0) + 1
                best_key = max(key_votes, key=key_votes.get) if key_votes else None

                # Co 4° từ rìa vạch để phím bấm rơi chắc chắn vào bên trong cung màu
                eff_half = max(6.0, arc_half - 4.0)
                needle_dist = abs((a_needle - arc_cx + 180.0) % 360.0 - 180.0)
                in_arc_now = needle_dist <= eff_half

                # Dự đoán vị trí kim trước ~25ms dựa trên vận tốc góc
                in_arc_pred = False
                if prev_angle is not None and (now - prev_time) < 0.15:
                    dt = max(0.005, now - prev_time)
                    da = (a_needle - prev_angle + 180.0) % 360.0 - 180.0
                    if abs(da) < 50.0:
                        a_pred = (a_needle + da * (0.025 / dt)) % 360.0
                        pred_dist = abs((a_pred - arc_cx + 180.0) % 360.0 - 180.0)
                        in_arc_pred = pred_dist <= eff_half

                prev_angle = a_needle
                prev_time = now

                if (in_arc_now or in_arc_pred) and best_key and (now - last_key_press >= 0.30):
                    can_press, _ = is_safe_to_press_key(my_hwnd)
                    if can_press and not self.stop_event.is_set():
                        send_game_key(best_key)
                        last_key_press = now
                        self.minigame_count += 1
                        color_tag = res.get("color", "")
                        self.on_log(
                            f"[Vắt Sữa] Minigame #{self.minigame_count}: Đã ấn [{best_key}] trúng vạch ({color_tag})!"
                        )
                        self._emit_status(f"Đã ấn [{best_key}] trúng vạch!", "#f1c40f")
                        key_votes.clear()
                        prev_angle = None
                        self.stop_event.wait(0.24)
                        continue
                else:
                    disp_key = best_key or "?"
                    self._emit_status(
                        f"Minigame [{disp_key}] kim={a_needle:.0f}° arc={arc_cx:.0f}°±{arc_half:.0f}°",
                        "#e056fd",
                    )

            self.stop_event.wait(0.008)

    def _run(self) -> None:
        self.on_log("[Vắt Sữa Bò] Bắt đầu Auto Vắt Sữa Bò (Đa màu + 8 glyph thật + chống hủy thao tác)...")
        self._emit_status("Đang quét [E]...", "#2ecc71")

        last_press_time = 0.0
        was_visible = False
        hit_streak = 0
        miss_count = 0

        with create_mss() as sct:
            # Chụp ngay 1 tấm kiểm tra cả Vùng [E] lẫn Vùng Minigame khi vừa bật phím nóng
            self.capture_scan_preview(sct)

            while not self.stop_event.is_set():
                t0 = time.perf_counter()
                monitor = get_game_monitor(sct, self.cfg)
                screen_h = monitor["height"]
                roi_e = self.get_roi_e(monitor, sct)
                mg_region = self.get_mg_region(monitor, sct)
                threshold = float(self.cfg["threshold"])
                cooldown = float(self.cfg["cooldown"])
                once_mode = bool(self.cfg["once_per_appear"])
                auto_mg = bool(self.cfg.get("auto_minigame", True))
                my_hwnd = self.get_hub_hwnd() if self.get_hub_hwnd else 0

                # 1) LUÔN KIỂM TRA MINIGAME TRƯỚC TIÊN (bắt ngay lập tức mọi vòng tròn mà không chặn quét E 15s, không bao giờ bấm nhầm E khi đang giải)
                if auto_mg:
                    try:
                        detection = detect_minigame(np.asarray(sct.grab(mg_region)), screen_h)
                    except Exception:
                        detection = None
                    if detection is not None:
                        self._run_minigame_phase(sct, mg_region, screen_h, detection)
                        was_visible = False
                        hit_streak = 0
                        miss_count = 0
                        last_press_time = time.perf_counter()
                        continue

                # 2) Quét bảng [E] VẮT SỮA BÒ (có lọc chống nhiễu 2 frame hit_streak & 3 frame miss_count giống hệt app.py để không bấm đúp E gây hủy thao tác!)
                score = 0.0
                try:
                    bgr_e = np.asarray(sct.grab(roi_e))[:, :, :3]
                    gray_e = cv2.cvtColor(bgr_e, cv2.COLOR_BGR2GRAY)
                    score, _, _, _ = self._match_e_prompt(bgr_e, gray_e, screen_h)
                except Exception:
                    score = 0.0

                now = time.perf_counter()
                if score >= threshold:
                    can_press, paused_outside = is_safe_to_press_key(my_hwnd)
                    if not can_press or self.stop_event.is_set():
                        hit_streak = 0
                        if paused_outside:
                            self._emit_status("Tạm nhường phím (Đang ở ngoài FiveM)...", "#fbbf24", f"{score:.2f}")
                    else:
                        miss_count = 0
                        hit_streak += 1
                        should_press = (
                            hit_streak >= 2
                            and (
                                (not was_visible and (now - last_press_time >= cooldown))
                                if once_mode
                                else (now - last_press_time >= cooldown)
                            )
                        )
                        if should_press:
                            send_game_key("e")
                            was_visible = True
                            last_press_time = now
                            self.press_count += 1
                            self.on_log(f"[Vắt Sữa] Đã ấn E lần #{self.press_count} (khớp {score:.2f}) -> chờ minigame...")
                            self._emit_status("Đã ấn E! Đang chờ minigame...", "#f1c40f", f"{score:.2f}")
                        else:
                            self._emit_status("Đang quét [E]...", "#2ecc71", f"{score:.2f}")
                else:
                    hit_streak = 0
                    miss_count += 1
                    if miss_count >= 3:
                        was_visible = False
                    self._emit_status("Đang quét [E]...", "#2ecc71", f"{score:.2f}")

                elapsed = time.perf_counter() - t0
                scan_iv = max(0.04, min(0.12, float(self.cfg.get("scan_interval", 0.08))))
                sleep_time = max(0.02, scan_iv - elapsed)
                self.stop_event.wait(sleep_time)
