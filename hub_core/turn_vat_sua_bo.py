"""Auto Vắt Sữa Bò [E] turn worker (ported 1:1 from auto_vat_sua_bo/app.py)."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Callable, Optional

import cv2
import numpy as np
import pydirectinput
from PIL import Image, ImageDraw, ImageFont

from .win32_utils import BaseTurnWorker, create_mss

pydirectinput.PAUSE = 0
pydirectinput.FAILSAFE = False

ASSET_DIR = Path(__file__).resolve().parent.parent / "auto_vat_sua_bo"
TEMPLATE_PATH = ASSET_DIR / "template.png"
PRESS_TEMPLATE_PATH = ASSET_DIR / "template_press.png"
CONFIG_PATH = ASSET_DIR / "config.json"

DEFAULT_CONFIG = {
    "threshold": 0.72,
    "cooldown": 1.5,
    "scan_interval": 0.12,
    "once_per_appear": True,
    "multi_scale": True,
    "auto_minigame": True,
    "minigame_wait_timeout": 15.0,
    "always_on_top": True,
    "monitor_index": None,
    "region": None,
    "minigame_region": None,
}


def list_monitors() -> list[tuple[int, dict, bool]]:
    result = []
    with create_mss() as sct:
        for idx in range(1, len(sct.monitors)):
            m = dict(sct.monitors[idx])
            is_primary = bool(m.get("is_primary")) or (m["left"] == 0 and m["top"] == 0)
            result.append((idx, m, is_primary))
    return result


def get_game_monitor(sct, cfg: dict) -> dict:
    idx = cfg.get("monitor_index")
    if isinstance(idx, int) and 1 <= idx < len(sct.monitors):
        return sct.monitors[idx]
    for i in range(1, len(sct.monitors)):
        m = sct.monitors[i]
        if m.get("is_primary") or (m["left"] == 0 and m["top"] == 0):
            return m
    return sct.monitors[1]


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


def load_press_template() -> Optional[np.ndarray]:
    if PRESS_TEMPLATE_PATH.exists():
        tpl = cv2.imread(str(PRESS_TEMPLATE_PATH), cv2.IMREAD_GRAYSCALE)
        if tpl is not None:
            return tpl
    return None


def build_glyph_templates() -> dict[str, list[np.ndarray]]:
    templates: dict[str, list[np.ndarray]] = {}
    for ch in "WASD":
        variants: list[np.ndarray] = []
        p = ASSET_DIR / f"glyph_{ch}.png"
        if p.exists():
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


PRESS_TEMPLATE = load_press_template()
GLYPH_TEMPLATES = build_glyph_templates()

_RAY_ANGLES = np.arange(0.0, 360.0, 1.0)
_RAY_COS = np.cos(np.radians(_RAY_ANGLES))
_RAY_SIN = np.sin(np.radians(_RAY_ANGLES))
_CLOSE_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))


def _recognize_key(gray: np.ndarray, cx: float, cy: float, R: float) -> Optional[str]:
    half_w = max(14, int(0.25 * R))
    half_h = max(12, int(0.18 * R))
    x1 = max(0, int(cx - half_w))
    x2 = min(gray.shape[1], int(cx + half_w))
    y1 = max(0, int(cy - half_h))
    y2 = min(gray.shape[0], int(cy + half_h))
    if x2 <= x1 + 4 or y2 <= y1 + 4:
        return None

    roi = gray[y1:y2, x1:x2]
    _, lbin = cv2.threshold(roi, 165, 255, cv2.THRESH_BINARY)
    num_labels, _, stats, _ = cv2.connectedComponentsWithStats(lbin)
    valid = [i for i in range(1, num_labels) if stats[i, cv2.CC_STAT_AREA] >= 12]
    if not valid:
        return None

    gx1 = min(stats[i, cv2.CC_STAT_LEFT] for i in valid)
    gy1 = min(stats[i, cv2.CC_STAT_TOP] for i in valid)
    gx2 = max(stats[i, cv2.CC_STAT_LEFT] + stats[i, cv2.CC_STAT_WIDTH] for i in valid)
    gy2 = max(stats[i, cv2.CC_STAT_TOP] + stats[i, cv2.CC_STAT_HEIGHT] for i in valid)
    glyph = lbin[gy1:gy2, gx1:gx2]
    if glyph.shape[0] < 6 or glyph.shape[1] < 3:
        return None

    g_24 = cv2.resize(glyph, (24, 24), interpolation=cv2.INTER_AREA)

    best_ch, best_s = None, -1.0
    for ch, variants in GLYPH_TEMPLATES.items():
        for tpl_24 in variants:
            s = float(cv2.matchTemplate(g_24, tpl_24, cv2.TM_CCOEFF_NORMED)[0][0])
            if s > best_s:
                best_s, best_ch = s, ch
    return best_ch if best_s >= 0.45 else None


def detect_minigame(bgr: np.ndarray) -> Optional[dict]:
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)

    if PRESS_TEMPLATE is None:
        return None
    ph, pw = PRESS_TEMPLATE.shape
    if gray.shape[0] < ph + 20 or gray.shape[1] < pw + 20:
        return None

    res = cv2.matchTemplate(gray, PRESS_TEMPLATE, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(res)
    if max_val < 0.70:
        return None

    cx = float(max_loc[0] + pw / 2.0)
    cy = float(max_loc[1] - 16.0)
    R = 95.0

    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    Y_i, X_i = np.ogrid[: bgr.shape[0], : bgr.shape[1]]
    dist_map = np.sqrt((X_i - cx) ** 2 + (Y_i - cy) ** 2)
    ring_mask = (dist_map >= 0.78 * R) & (dist_map <= 1.15 * R)
    mag = (
        (hsv[:, :, 0] >= 150)
        & (hsv[:, :, 1] >= 45)
        & (hsv[:, :, 2] >= 120)
        & ring_mask
    ).astype(np.uint8)

    mag_bridged = cv2.morphologyEx(mag, cv2.MORPH_CLOSE, _CLOSE_KERNEL)
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(mag_bridged)
    if num_labels < 2:
        return None
    best_lbl = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    ys, xs = np.where((labels == best_lbl) & (mag > 0))
    if len(xs) < 60:
        return None

    angles_p = np.degrees(np.arctan2(ys - cy, xs - cx)) % 360.0
    rads_p = np.radians(angles_p)
    arc_cx = float(np.degrees(np.arctan2(np.sin(rads_p).mean(), np.cos(rads_p).mean())) % 360.0)
    arc_diffs = np.abs((angles_p - arc_cx + 180.0) % 360.0 - 180.0)
    arc_half = float(np.percentile(arc_diffs, 97))
    if arc_half > 75.0:
        return None

    min_bgr = bgr.min(axis=2).astype(np.float32)
    white_score = min_bgr - 2.0 * hsv[:, :, 1].astype(np.float32)
    rs = np.linspace(0.55 * R, 0.98 * R, 18)
    r_xs = np.clip((cx + np.outer(_RAY_COS, rs)).astype(int), 0, gray.shape[1] - 1)
    r_ys = np.clip((cy + np.outer(_RAY_SIN, rs)).astype(int), 0, gray.shape[0] - 1)
    ray_scores = white_score[r_ys, r_xs].mean(axis=1)
    if float(ray_scores.max()) < float(np.median(ray_scores)) + 40.0:
        return None
    a_needle = float(_RAY_ANGLES[int(np.argmax(ray_scores))])

    key = _recognize_key(gray, cx, cy, R)

    return {
        "key": key,
        "needle": a_needle,
        "arc_cx": arc_cx,
        "arc_half": arc_half,
        "cx": cx,
        "cy": cy,
        "R": R,
    }


class VatSuaBoTurnWorker(BaseTurnWorker):
    def __init__(
        self,
        on_log: Callable[[str], None],
        on_status: Callable[[str, str, str], None],
        cfg: dict,
    ):
        super().__init__(on_log, on_status)
        self.cfg = cfg
        self.press_count = 0
        self.minigame_count = 0
        self.template_gray: Optional[np.ndarray] = None
        self.template_has_pink = False
        self.template_size = (0, 0)
        self.reload_template()

    def reload_template(self) -> Optional[np.ndarray]:
        """Reload template.png and return BGR image for preview (or None)."""
        if not TEMPLATE_PATH.exists():
            self.template_gray = None
            self.template_has_pink = False
            self.template_size = (0, 0)
            return None
        bgr = cv2.imread(str(TEMPLATE_PATH))
        if bgr is None:
            return None
        self.template_gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        tpl_hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
        tpl_pink = int(((tpl_hsv[:, :, 0] >= 150) & (tpl_hsv[:, :, 1] >= 45) & (tpl_hsv[:, :, 2] >= 120)).sum())
        self.template_has_pink = tpl_pink >= 30
        h, w = self.template_gray.shape
        self.template_size = (w, h)
        return bgr

    def validate_before_start(self) -> Optional[str]:
        if self.template_gray is None:
            return "Chưa có mẫu template.png! Hãy bấm 'Chụp mẫu E'."
        r = self.cfg.get("region")
        if r and (r["width"] < self.template_size[0] or r["height"] < self.template_size[1]):
            return "Vùng quét E nhỏ hơn mẫu! Hãy bấm ↺ để đặt lại."
        return None

    def _match_template(
        self, screen_bgr: np.ndarray, screen_gray: np.ndarray, tpl: np.ndarray, multi_scale: bool
    ) -> float:
        sh, sw = screen_gray.shape
        th, tw = tpl.shape
        scales = (0.75, 0.85, 1.0, 1.15, 1.3) if multi_scale else (1.0,)

        best = 0.0
        best_box = None
        for scale in scales:
            nw, nh = int(tw * scale), int(th * scale)
            if nw < 10 or nh < 10 or nh > sh or nw > sw:
                continue
            resized = tpl if scale == 1.0 else cv2.resize(tpl, (nw, nh), interpolation=cv2.INTER_AREA)
            res = cv2.matchTemplate(screen_gray, resized, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            if max_val > best:
                best = float(max_val)
                best_box = (max_loc[0], max_loc[1], nw, nh)

        if best_box is not None and self.template_has_pink and best >= 0.45:
            bx, by, bw, bh = best_box
            patch = screen_bgr[by : by + bh, bx : bx + bw]
            hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
            pink_px = int(((hsv[:, :, 0] >= 150) & (hsv[:, :, 1] >= 45) & (hsv[:, :, 2] >= 120)).sum())
            if pink_px < 25:
                return 0.0

        return best

    @staticmethod
    def _press_key(key_name: str) -> None:
        k = key_name.lower()
        pydirectinput.keyDown(k, _pause=False)
        time.sleep(0.07)
        pydirectinput.keyUp(k, _pause=False)

    @staticmethod
    def _default_mg_region(monitor: dict) -> dict:
        w, h = min(560, monitor["width"]), min(560, monitor["height"])
        top = monitor["top"] + int(monitor["height"] * 0.56) - h // 2
        top = max(monitor["top"], min(monitor["top"] + monitor["height"] - h, top))
        return {
            "left": monitor["left"] + (monitor["width"] - w) // 2,
            "top": top,
            "width": w,
            "height": h,
        }

    def _emit_status(self, text: str, color: str, score_str: str = "--") -> None:
        self.on_status(text, color, f"Độ khớp: {score_str}  |  E: {self.press_count}  |  Minigame: {self.minigame_count}")

    def _run_minigame_phase(self, sct, mg_region: dict, already_active: bool = False) -> None:
        wait_deadline = time.perf_counter() + float(self.cfg.get("minigame_wait_timeout", 15.0))
        if not already_active:
            self._emit_status("Đang chờ thanh & minigame...", "#3498db")

        active = already_active
        last_seen_mg = time.perf_counter() if already_active else 0.0
        last_key_press = 0.0
        prev_angle = None
        prev_time = 0.0
        key_votes: dict[str, int] = {}

        while not self.stop_event.is_set():
            now = time.perf_counter()
            if not active and now > wait_deadline:
                return
            if active and (now - last_seen_mg) > 0.9:
                return

            try:
                bgr = np.array(sct.grab(mg_region))[:, :, :3]
                res = detect_minigame(bgr)
            except Exception:
                res = None

            if res is not None:
                active = True
                last_seen_mg = now
                a_needle = res["needle"]
                arc_cx = res["arc_cx"]
                arc_half = res["arc_half"]

                if prev_angle is not None:
                    jump = abs((a_needle - prev_angle + 180.0) % 360.0 - 180.0)
                    if jump > 80.0:
                        key_votes.clear()

                if res["key"]:
                    key_votes[res["key"]] = key_votes.get(res["key"], 0) + 1
                best_key = max(key_votes, key=key_votes.get) if key_votes else None

                eff_half = max(6.0, arc_half - 4.0)
                needle_dist = abs((a_needle - arc_cx + 180.0) % 360.0 - 180.0)
                in_arc_now = needle_dist <= eff_half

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
                    self._press_key(best_key)
                    last_key_press = now
                    self.minigame_count += 1
                    self.on_log(f"[Vắt Sữa] Minigame #{self.minigame_count}: Đã ấn [{best_key}] trúng vạch!")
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

            self.stop_event.wait(0.008 if active else 0.03)

    def _run(self) -> None:
        self.on_log("[Vắt Sữa Bò] Bắt đầu quét [E] & minigame...")
        self._emit_status("Đang quét [E]...", "#2ecc71")

        last_press_time = 0.0
        was_visible = False
        hit_streak = 0
        miss_count = 0

        with create_mss() as sct:
            while not self.stop_event.is_set():
                t0 = time.perf_counter()
                monitor = get_game_monitor(sct, self.cfg)
                region = self.cfg.get("region") or monitor
                mg_region = self.cfg.get("minigame_region") or self._default_mg_region(monitor)
                threshold = self.cfg["threshold"]
                cooldown = self.cfg["cooldown"]
                once_mode = self.cfg["once_per_appear"]
                multi_scale = self.cfg["multi_scale"]

                if self.cfg.get("auto_minigame", True):
                    try:
                        mg_bgr = np.array(sct.grab(mg_region))[:, :, :3]
                        if detect_minigame(mg_bgr) is not None:
                            self._run_minigame_phase(sct, mg_region, already_active=True)
                            was_visible = False
                            hit_streak = 0
                            miss_count = 0
                            last_press_time = time.perf_counter()
                            continue
                    except Exception:
                        pass

                try:
                    raw = np.array(sct.grab(region))
                    bgr = raw[:, :, :3]
                    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
                    score = self._match_template(bgr, gray, self.template_gray, multi_scale)
                except Exception:
                    score = 0.0

                now = time.perf_counter()
                if score >= threshold:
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
                    if hit_streak >= 2:
                        was_visible = True
                    if should_press:
                        self._press_key("e")
                        last_press_time = now
                        self.press_count += 1
                        self.on_log(f"[Vắt Sữa] Đã ấn E lần #{self.press_count} (khớp {score:.2f})")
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
                sleep_time = max(0.02, self.cfg["scan_interval"] - elapsed)
                self.stop_event.wait(sleep_time)
