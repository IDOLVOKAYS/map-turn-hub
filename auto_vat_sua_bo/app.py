import ctypes
import json
import threading
import time
import tkinter as tk
from pathlib import Path

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

import customtkinter as ctk
import cv2
import keyboard
import mss
import numpy as np
import pydirectinput
from PIL import Image, ImageDraw, ImageFont

pydirectinput.PAUSE = 0
pydirectinput.FAILSAFE = False

APP_DIR = Path(__file__).resolve().parent
TEMPLATE_PATH = APP_DIR / "template.png"
PRESS_TEMPLATE_PATH = APP_DIR / "template_press.png"
CONFIG_PATH = APP_DIR / "config.json"

DEFAULT_CONFIG = {
    "threshold": 0.72,
    "cooldown": 1.5,
    "scan_interval": 0.12,
    "once_per_appear": True,
    "multi_scale": True,
    "auto_minigame": True,
    "minigame_wait_timeout": 15.0,
    "always_on_top": True,
    "monitor_index": None,    # None -> auto-pick primary monitor (left=0, top=0)
    "region": None,           # {"left": int, "top": int, "width": int, "height": int}
    "minigame_region": None,  # None -> center 560x560 of selected game monitor
}


def list_monitors() -> list[tuple[int, dict, bool]]:
    """Return [(idx, monitor_dict, is_primary), ...] for physical monitors (1-based)."""
    result = []
    with mss.MSS() as sct:
        for idx in range(1, len(sct.monitors)):
            m = dict(sct.monitors[idx])
            is_primary = bool(m.get("is_primary")) or (m["left"] == 0 and m["top"] == 0)
            result.append((idx, m, is_primary))
    return result


def get_game_monitor(sct: mss.MSS, cfg: dict) -> dict:
    """Return the configured game monitor, defaulting to the primary monitor."""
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
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


def load_press_template() -> np.ndarray | None:
    if PRESS_TEMPLATE_PATH.exists():
        tpl = cv2.imread(str(PRESS_TEMPLATE_PATH), cv2.IMREAD_GRAYSCALE)
        if tpl is not None:
            return tpl
    return None


def build_glyph_templates() -> dict[str, list[np.ndarray]]:
    """Load real in-game W/A/S/D glyphs (with font fallback) for fast exact OCR."""
    templates: dict[str, list[np.ndarray]] = {}
    for ch in "WASD":
        variants: list[np.ndarray] = []
        for p in sorted(APP_DIR.glob(f"glyph_{ch}*.png")):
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


def _recognize_key(gray: np.ndarray, cx: float, cy: float, R: float) -> str | None:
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


def _extract_best_arc(mask_bool: np.ndarray, cx: float, cy: float) -> tuple[float, float, int] | None:
    """Bridge ~4px needle gap on an arc mask and return (arc_cx, arc_half, pixel_count) if valid."""
    mag_bridged = cv2.morphologyEx(mask_bool.astype(np.uint8), cv2.MORPH_CLOSE, _CLOSE_KERNEL)
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(mag_bridged)
    if num_labels < 2:
        return None
    best_lbl = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    ys, xs = np.where((labels == best_lbl) & mask_bool)
    if len(xs) < 60:
        return None

    angles_p = np.degrees(np.arctan2(ys - cy, xs - cx)) % 360.0
    rads_p = np.radians(angles_p)
    arc_cx = float(np.degrees(np.arctan2(np.sin(rads_p).mean(), np.cos(rads_p).mean())) % 360.0)
    arc_diffs = np.abs((angles_p - arc_cx + 180.0) % 360.0 - 180.0)
    arc_half = float(np.percentile(arc_diffs, 97))
    if arc_half < 5.0 or arc_half > 75.0:
        return None
    return arc_cx, arc_half, int(len(xs))


def detect_minigame(bgr: np.ndarray) -> dict | None:
    """Detect circular skillcheck anchored by PRESS text, pure-white needle, and multi-color target arc."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)

    # ── 1. Anchor exact circle center (cx, cy) & glyph center via static PRESS template ──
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
    cy = float(max_loc[1] - 11.0)        # exact geometric center of circle, ring & needle
    glyph_cy = float(max_loc[1] - 16.0)  # vertical center of W/A/S/D glyph above PRESS
    R = 95.0                             # exact outer arc radius at 1080p

    # ── 2. Multi-color target arc in ring [0.80*R, 1.08*R] ──
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    H, S, V = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    Y_i, X_i = np.ogrid[: bgr.shape[0], : bgr.shape[1]]
    dist_map = np.sqrt((X_i - cx) ** 2 + (Y_i - cy) ** 2)
    ring_mask = (dist_map >= 0.80 * R) & (dist_map <= 1.08 * R)

    arc_found: tuple[float, float, int] | None = None
    arc_color = "unknown"

    # 2a. Dynamic theme hue matching from the opaque dark center disk (handles green, pink, & any new theme color)
    inner_mask = (dist_map <= 0.40 * R) & (S >= 70) & (V >= 18) & (V <= 120)
    if int(inner_mask.sum()) >= 180:
        h_rad = np.radians(H[inner_mask].astype(np.float32) * 2.0)
        sin_m, cos_m = float(np.sin(h_rad).mean()), float(np.cos(h_rad).mean())
        if np.hypot(sin_m, cos_m) >= 0.70:
            c_hue = (float(np.degrees(np.arctan2(sin_m, cos_m))) % 360.0) / 2.0
            h_f = H.astype(np.float32)
            h_diff = np.minimum(np.abs(h_f - c_hue), 180.0 - np.abs(h_f - c_hue))
            min_s = 115 if 95.0 <= c_hue <= 130.0 else 55
            min_v = 145 if 12.0 <= c_hue <= 42.0 else 120
            dyn_mask = (h_diff <= 15.0) & (S >= min_s) & (V >= min_v) & ring_mask
            arc_found = _extract_best_arc(dyn_mask, cx, cy)
            if arc_found is not None:
                arc_color = f"hue:{c_hue:.0f}"

    # 2b. Fallback explicit color masks (if center disk is neutral dark grey/black)
    if arc_found is None:
        candidates = (
            ("green",   (H >= 42) & (H <= 95) & (S >= 85) & (V >= 130) & ring_mask),
            ("magenta", ((H >= 145) | (H <= 6)) & (S >= 45) & (V >= 120) & ring_mask),
            ("cyan",    (H >= 85) & (H <= 105) & (S >= 120) & (V >= 165) & ring_mask),
            ("yellow",  (H >= 10) & (H <= 38) & (S >= 130) & (V >= 175) & ring_mask),
            ("purple",  (H >= 125) & (H < 145) & (S >= 85) & (V >= 135) & ring_mask),
        )
        for cname, cmask in candidates:
            cand = _extract_best_arc(cmask, cx, cy)
            if cand is not None and (arc_found is None or cand[2] > arc_found[2]):
                arc_found = cand
                arc_color = cname

    if arc_found is None:
        return None
    arc_cx, arc_half, _ = arc_found

    # ── 3. Pure-white needle via 360 radial rays [0.52*R, 0.98*R] ──
    # Pure white has high min(B,G,R) AND near-zero saturation (rejects colored arc & tan dirt)
    min_bgr = bgr.min(axis=2).astype(np.float32)
    white_score = min_bgr - 2.0 * S.astype(np.float32)
    rs = np.linspace(0.52 * R, 0.98 * R, 18)
    r_xs = np.clip((cx + np.outer(_RAY_COS, rs)).astype(int), 0, gray.shape[1] - 1)
    r_ys = np.clip((cy + np.outer(_RAY_SIN, rs)).astype(int), 0, gray.shape[0] - 1)
    ray_scores = white_score[r_ys, r_xs].mean(axis=1)
    if float(ray_scores.max()) < float(np.median(ray_scores)) + 40.0:
        return None
    a_needle = float(_RAY_ANGLES[int(np.argmax(ray_scores))])

    # ── 4. Recognize key (W/A/S/D) above PRESS inside center disk ──
    key = _recognize_key(gray, cx, glyph_cy, R)

    return {
        "key":      key,
        "needle":   a_needle,
        "arc_cx":   arc_cx,
        "arc_half": arc_half,
        "cx":       cx,
        "cy":       cy,
        "R":        R,
        "color":    arc_color,
    }


class ScreenSnipper(tk.Toplevel):
    """Transparent fullscreen overlay over a specific monitor to drag-select a region."""

    def __init__(self, master, title_text: str, monitor: dict, on_done, on_cancel=None):
        super().__init__(master)
        self.on_done = on_done
        self.on_cancel = on_cancel
        self.mon_left = int(monitor["left"])
        self.mon_top = int(monitor["top"])
        self.start_x = 0
        self.start_y = 0
        self.rect_id = None

        self.overrideredirect(True)
        self.geometry(f"{monitor['width']}x{monitor['height']}+{self.mon_left}+{self.mon_top}")
        self.attributes("-topmost", True)
        self.attributes("-alpha", 0.30)
        self.configure(bg="black", cursor="crosshair")

        self.canvas = tk.Canvas(self, bg="black", highlightthickness=0, cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)

        self.canvas.create_text(
            monitor["width"] // 2,
            40,
            text=f"{title_text}  (Kéo chuột để chọn, nhấn ESC để hủy)",
            fill="#00ff88",
            font=("Segoe UI", 16, "bold"),
        )

        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Escape>", lambda _e: self._cancel())
        self.focus_force()

    def _on_press(self, event):
        self.start_x = event.x
        self.start_y = event.y
        if self.rect_id:
            self.canvas.delete(self.rect_id)
        self.rect_id = self.canvas.create_rectangle(
            self.start_x, self.start_y, self.start_x, self.start_y,
            outline="#00ff88", width=2
        )

    def _on_drag(self, event):
        if self.rect_id:
            self.canvas.coords(self.rect_id, self.start_x, self.start_y, event.x, event.y)

    def _on_release(self, event):
        x1 = min(self.start_x, event.x)
        y1 = min(self.start_y, event.y)
        x2 = max(self.start_x, event.x)
        y2 = max(self.start_y, event.y)
        self.destroy()
        if x2 - x1 >= 10 and y2 - y1 >= 10:
            self.on_done({
                "left": self.mon_left + x1,
                "top": self.mon_top + y1,
                "width": x2 - x1,
                "height": y2 - y1,
            })
        elif self.on_cancel:
            self.on_cancel()

    def _cancel(self):
        self.destroy()
        if self.on_cancel:
            self.on_cancel()


class AutoMilkCowApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("green")

        self.cfg = load_config()
        self.running = False
        self.worker_thread = None
        self.stop_event = threading.Event()
        self.press_count = 0
        self.minigame_count = 0
        self.template_gray = None
        self.template_has_pink = False
        self.template_size = (0, 0)

        self.title("Auto Vắt Sữa Bò [E]")
        self.geometry("410x705")
        self.minsize(400, 690)
        self.configure(fg_color="#111317")
        self.attributes("-topmost", self.cfg["always_on_top"])

        self.monitors = list_monitors()
        if self.cfg.get("monitor_index") is None:
            primary = next((idx for idx, _m, pri in self.monitors if pri), 1)
            self.cfg["monitor_index"] = primary
            save_config(self.cfg)

        self._build_ui()
        self._load_template()
        self._register_hotkey()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self):
        container = ctk.CTkFrame(self, fg_color="transparent")
        container.pack(fill="both", expand=True, padx=16, pady=12)

        # Header
        header_row = ctk.CTkFrame(container, fg_color="transparent")
        header_row.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(
            header_row,
            text="AUTO VẮT SỮA BÒ [E]",
            font=("Segoe UI", 18, "bold"),
            text_color="#f5f6fa",
        ).pack(side="left")

        ctk.CTkLabel(
            header_row,
            text="  F10: Bật / Tắt  ",
            font=("Segoe UI", 11, "bold"),
            fg_color="#232833",
            text_color="#7bed9f",
            corner_radius=6,
            height=24,
        ).pack(side="right")

        # Status Card
        status_card = ctk.CTkFrame(
            container, fg_color="#1a1d24", border_width=1, border_color="#2a2f3a", corner_radius=10
        )
        status_card.pack(fill="x", pady=(0, 10))

        self.status_label = ctk.CTkLabel(
            status_card,
            text="Trạng thái: Đang dừng",
            font=("Segoe UI", 14, "bold"),
            text_color="#9aa0a6",
        )
        self.status_label.pack(pady=(10, 2))

        self.info_label = ctk.CTkLabel(
            status_card,
            text="Độ khớp: --  |  E: 0  |  Minigame: 0",
            font=("Segoe UI", 12),
            text_color="#7f8c8d",
        )
        self.info_label.pack(pady=(0, 10))

        # Main Toggle Button
        self.toggle_btn = ctk.CTkButton(
            container,
            text="BẬT AUTO (F10)",
            height=44,
            corner_radius=10,
            font=("Segoe UI", 15, "bold"),
            fg_color="#1f8b4c",
            hover_color="#186e3c",
            command=self.toggle_running,
        )
        self.toggle_btn.pack(fill="x", pady=(0, 12))

        # Template & Region Card
        tpl_card = ctk.CTkFrame(
            container, fg_color="#1a1d24", border_width=1, border_color="#2a2f3a", corner_radius=10
        )
        tpl_card.pack(fill="x", pady=(0, 12))

        ctk.CTkLabel(
            tpl_card, text="Mẫu nhận diện [E] VẮT SỮA BÒ", font=("Segoe UI", 12, "bold"), text_color="#dcdde1"
        ).pack(anchor="w", padx=12, pady=(10, 4))

        self.tpl_preview_label = ctk.CTkLabel(tpl_card, text="Chưa có mẫu", height=44)
        self.tpl_preview_label.pack(pady=(0, 8))

        btn_row = ctk.CTkFrame(tpl_card, fg_color="transparent")
        btn_row.pack(fill="x", padx=10, pady=(0, 6))
        btn_row.grid_columnconfigure((0, 1), weight=1)

        ctk.CTkButton(
            btn_row,
            text="Chụp mẫu E",
            height=32,
            corner_radius=8,
            fg_color="#2b5797",
            hover_color="#1e3f6e",
            command=self._capture_new_template,
        ).grid(row=0, column=0, sticky="ew", padx=(0, 5))

        region_row = ctk.CTkFrame(btn_row, fg_color="transparent")
        region_row.grid(row=0, column=1, sticky="ew", padx=(5, 0))
        region_row.grid_columnconfigure(0, weight=1)

        self.region_btn = ctk.CTkButton(
            region_row,
            text=self._region_btn_text(),
            height=32,
            corner_radius=8,
            fg_color="#2f3640",
            hover_color="#3d4653",
            command=self._select_scan_region,
        )
        self.region_btn.grid(row=0, column=0, sticky="ew", padx=(0, 4))

        ctk.CTkButton(
            region_row,
            text="↺",
            width=32,
            height=32,
            corner_radius=8,
            fg_color="#2f3640",
            hover_color="#3d4653",
            command=self._reset_region,
        ).grid(row=0, column=1)

        # Monitor selector row
        mon_row = ctk.CTkFrame(tpl_card, fg_color="transparent")
        mon_row.pack(fill="x", padx=10, pady=(0, 8))
        ctk.CTkLabel(mon_row, text="Màn hình game:", font=("Segoe UI", 12)).pack(side="left", padx=(2, 8))
        self.monitor_labels = [
            f"Màn {idx} ({m['width']}x{m['height']}{' - Chính' if pri else ''})"
            for idx, m, pri in self.monitors
        ]
        cur_idx = self.cfg.get("monitor_index", 1)
        cur_pos = next((i for i, (idx, _m, _p) in enumerate(self.monitors) if idx == cur_idx), 0)
        self.monitor_var = ctk.StringVar(value=self.monitor_labels[cur_pos])
        self.monitor_menu = ctk.CTkOptionMenu(
            mon_row,
            values=self.monitor_labels,
            variable=self.monitor_var,
            height=28,
            corner_radius=8,
            fg_color="#2f3640",
            button_color="#3d4653",
            command=self._on_monitor_change,
        )
        self.monitor_menu.pack(side="right", fill="x", expand=True)

        # Minigame region row
        mg_row = ctk.CTkFrame(tpl_card, fg_color="transparent")
        mg_row.pack(fill="x", padx=10, pady=(0, 10))
        mg_row.grid_columnconfigure(0, weight=1)

        self.mg_region_btn = ctk.CTkButton(
            mg_row,
            text=self._mg_region_btn_text(),
            height=30,
            corner_radius=8,
            fg_color="#3b2f4a",
            hover_color="#4e3d63",
            command=self._select_mg_region,
        )
        self.mg_region_btn.grid(row=0, column=0, sticky="ew", padx=(0, 4))

        ctk.CTkButton(
            mg_row,
            text="↺",
            width=32,
            height=30,
            corner_radius=8,
            fg_color="#3b2f4a",
            hover_color="#4e3d63",
            command=self._reset_mg_region,
        ).grid(row=0, column=1)

        # Settings Card
        settings = ctk.CTkFrame(
            container, fg_color="#1a1d24", border_width=1, border_color="#2a2f3a", corner_radius=10
        )
        settings.pack(fill="both", expand=True)

        thresh_row = ctk.CTkFrame(settings, fg_color="transparent")
        thresh_row.pack(fill="x", padx=12, pady=(10, 0))
        ctk.CTkLabel(thresh_row, text="Ngưỡng nhận diện", font=("Segoe UI", 12)).pack(side="left")
        self.thresh_label = ctk.CTkLabel(
            thresh_row, text=f"{self.cfg['threshold']:.2f}", font=("Segoe UI", 12, "bold"), text_color="#7bed9f"
        )
        self.thresh_label.pack(side="right")

        self.thresh_slider = ctk.CTkSlider(
            settings, from_=0.40, to=0.95, number_of_steps=55, command=self._on_thresh_change
        )
        self.thresh_slider.set(self.cfg["threshold"])
        self.thresh_slider.pack(fill="x", padx=12, pady=(2, 8))

        cd_row = ctk.CTkFrame(settings, fg_color="transparent")
        cd_row.pack(fill="x", padx=12, pady=(0, 0))
        ctk.CTkLabel(cd_row, text="Chờ giữa 2 lần ấn E", font=("Segoe UI", 12)).pack(side="left")
        self.cd_label = ctk.CTkLabel(
            cd_row, text=f"{self.cfg['cooldown']:.1f}s", font=("Segoe UI", 12, "bold"), text_color="#7bed9f"
        )
        self.cd_label.pack(side="right")

        self.cd_slider = ctk.CTkSlider(
            settings, from_=0.3, to=10.0, number_of_steps=97, command=self._on_cd_change
        )
        self.cd_slider.set(self.cfg["cooldown"])
        self.cd_slider.pack(fill="x", padx=12, pady=(2, 10))

        cb_frame = ctk.CTkFrame(settings, fg_color="transparent")
        cb_frame.pack(fill="x", padx=12, pady=(0, 10))

        self.auto_mg_var = ctk.BooleanVar(value=self.cfg["auto_minigame"])
        ctk.CTkCheckBox(
            cb_frame,
            text="Tự giải minigame sau khi ấn E",
            variable=self.auto_mg_var,
            font=("Segoe UI", 12),
            checkbox_height=18,
            checkbox_width=18,
            command=self._save_checkboxes,
        ).pack(anchor="w", pady=3)

        self.once_var = ctk.BooleanVar(value=self.cfg["once_per_appear"])
        ctk.CTkCheckBox(
            cb_frame,
            text="Chỉ ấn E 1 lần mỗi khi hiện chữ",
            variable=self.once_var,
            font=("Segoe UI", 12),
            checkbox_height=18,
            checkbox_width=18,
            command=self._save_checkboxes,
        ).pack(anchor="w", pady=3)

        self.multiscale_var = ctk.BooleanVar(value=self.cfg["multi_scale"])
        ctk.CTkCheckBox(
            cb_frame,
            text="Quét đa tỷ lệ (nếu khác độ phân giải)",
            variable=self.multiscale_var,
            font=("Segoe UI", 12),
            checkbox_height=18,
            checkbox_width=18,
            command=self._save_checkboxes,
        ).pack(anchor="w", pady=3)

        self.topmost_var = ctk.BooleanVar(value=self.cfg["always_on_top"])
        ctk.CTkCheckBox(
            cb_frame,
            text="Luôn hiện trên cùng (Always on Top)",
            variable=self.topmost_var,
            font=("Segoe UI", 12),
            checkbox_height=18,
            checkbox_width=18,
            command=self._save_checkboxes,
        ).pack(anchor="w", pady=3)

    def _region_btn_text(self) -> str:
        r = self.cfg.get("region")
        if r:
            return f"Vùng E: {r['width']}x{r['height']}"
        return "Chọn vùng quét E"

    def _mg_region_btn_text(self) -> str:
        r = self.cfg.get("minigame_region")
        if r:
            return f"Vùng Minigame: {r['width']}x{r['height']}"
        return "Vùng Minigame: Tự động (giữa màn game)"

    def _current_monitor(self) -> dict:
        idx = self.cfg.get("monitor_index", 1)
        for m_idx, m, _pri in self.monitors:
            if m_idx == idx:
                return m
        return self.monitors[0][1]

    def _on_monitor_change(self, choice: str):
        pos = self.monitor_labels.index(choice)
        self.cfg["monitor_index"] = self.monitors[pos][0]
        save_config(self.cfg)

    def _load_template(self):
        if not TEMPLATE_PATH.exists():
            self.template_gray = None
            self.tpl_preview_label.configure(image=None, text="Chưa có template.png")
            return

        bgr = cv2.imread(str(TEMPLATE_PATH))
        if bgr is None:
            return
        self.template_gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        tpl_hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
        th_h, th_s, th_v = tpl_hsv[:, :, 0], tpl_hsv[:, :, 1], tpl_hsv[:, :, 2]
        tpl_colored = int((
            ((((th_h >= 145) | (th_h <= 6)) & (th_s >= 45)) | ((th_h >= 42) & (th_h <= 95) & (th_s >= 80)))
            & (th_v >= 120)
        ).sum())
        self.template_has_pink = tpl_colored >= 30
        h, w = self.template_gray.shape
        self.template_size = (w, h)

        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        pil_img = Image.fromarray(rgb)
        scale = min(220 / w, 44 / h, 1.5)
        disp_w, disp_h = max(1, int(w * scale)), max(1, int(h * scale))
        ctk_img = ctk.CTkImage(light_image=pil_img, dark_image=pil_img, size=(disp_w, disp_h))
        self.tpl_preview_label.configure(image=ctk_img, text="")
        self.tpl_preview_label._ctk_img = ctk_img

    def _on_thresh_change(self, val):
        self.cfg["threshold"] = round(float(val), 2)
        self.thresh_label.configure(text=f"{self.cfg['threshold']:.2f}")
        save_config(self.cfg)

    def _on_cd_change(self, val):
        self.cfg["cooldown"] = round(float(val), 1)
        self.cd_label.configure(text=f"{self.cfg['cooldown']:.1f}s")
        save_config(self.cfg)

    def _save_checkboxes(self):
        self.cfg["auto_minigame"] = self.auto_mg_var.get()
        self.cfg["once_per_appear"] = self.once_var.get()
        self.cfg["multi_scale"] = self.multiscale_var.get()
        self.cfg["always_on_top"] = self.topmost_var.get()
        self.attributes("-topmost", self.cfg["always_on_top"])
        save_config(self.cfg)

    def _select_scan_region(self):
        self.withdraw()
        mon = self._current_monitor()
        self.after(
            150,
            lambda: ScreenSnipper(
                self, "Chọn vùng màn hình quét [E]", mon, self._on_region_selected, on_cancel=self.deiconify
            ),
        )

    def _on_region_selected(self, region: dict):
        self.cfg["region"] = region
        save_config(self.cfg)
        self.region_btn.configure(text=self._region_btn_text())
        self.deiconify()

    def _reset_region(self):
        self.cfg["region"] = None
        save_config(self.cfg)
        self.region_btn.configure(text=self._region_btn_text())

    def _select_mg_region(self):
        self.withdraw()
        mon = self._current_monitor()
        self.after(
            150,
            lambda: ScreenSnipper(
                self, "Chọn vùng chứa vòng tròn Minigame", mon, self._on_mg_region_selected, on_cancel=self.deiconify
            ),
        )

    def _on_mg_region_selected(self, region: dict):
        self.cfg["minigame_region"] = region
        save_config(self.cfg)
        self.mg_region_btn.configure(text=self._mg_region_btn_text())
        self.deiconify()

    def _reset_mg_region(self):
        self.cfg["minigame_region"] = None
        save_config(self.cfg)
        self.mg_region_btn.configure(text=self._mg_region_btn_text())

    def _capture_new_template(self):
        self.withdraw()
        mon = self._current_monitor()
        self.after(
            150,
            lambda: ScreenSnipper(
                self, "Kéo chọn đúng chữ [E] VẮT SỮA BÒ", mon, self._on_template_captured, on_cancel=self.deiconify
            ),
        )

    def _on_template_captured(self, region: dict):
        with mss.MSS() as sct:
            shot = sct.grab(region)
            img = np.array(shot)[:, :, :3]
            cv2.imwrite(str(TEMPLATE_PATH), img)
        self._load_template()
        self.deiconify()

    def _register_hotkey(self):
        try:
            keyboard.add_hotkey("f10", lambda: self.after(0, self.toggle_running))
        except Exception:
            pass

    def toggle_running(self):
        if self.running:
            self._stop()
        else:
            self._start()

    def _start(self):
        if self.template_gray is None:
            self.status_label.configure(text="Lỗi: Chưa có mẫu template!", text_color="#ff5555")
            return
        r = self.cfg.get("region")
        if r and (r["width"] < self.template_size[0] or r["height"] < self.template_size[1]):
            self.status_label.configure(
                text="Lỗi: Vùng quét nhỏ hơn mẫu! Hãy bấm ↺", text_color="#ff5555"
            )
            return
        self.running = True
        self.stop_event.clear()
        self.toggle_btn.configure(
            text="DỪNG AUTO (F10)", fg_color="#c0392b", hover_color="#962d22"
        )
        self.status_label.configure(text="Trạng thái: Đang quét [E]...", text_color="#2ecc71")
        self.worker_thread = threading.Thread(target=self._scan_loop, daemon=True)
        self.worker_thread.start()

    def _stop(self):
        self.running = False
        self.stop_event.set()
        self.toggle_btn.configure(
            text="BẬT AUTO (F10)", fg_color="#1f8b4c", hover_color="#186e3c"
        )
        self.status_label.configure(text="Trạng thái: Đang dừng", text_color="#9aa0a6")

    def _set_status_ui(self, text: str, color: str, score_str: str = "--"):
        self.after(
            0,
            lambda t=text, c=color, s=score_str, e=self.press_count, m=self.minigame_count: (
                self.status_label.configure(text=t, text_color=c) if self.running else None,
                self.info_label.configure(text=f"Độ khớp: {s}  |  E: {e}  |  Minigame: {m}"),
            ),
        )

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

        # Verify the colored cow icon (pink or green) is actually present inside the matched banner
        if best_box is not None and self.template_has_pink and best >= 0.45:
            bx, by, bw, bh = best_box
            patch = screen_bgr[by : by + bh, bx : bx + bw]
            hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
            ph_h, ph_s, ph_v = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
            icon_px = int((
                ((((ph_h >= 145) | (ph_h <= 6)) & (ph_s >= 45)) | ((ph_h >= 42) & (ph_h <= 95) & (ph_s >= 80)))
                & (ph_v >= 120)
            ).sum())
            if icon_px < 25:
                return 0.0

        return best

    @staticmethod
    def _press_key(key_name: str):
        k = key_name.lower()
        pydirectinput.keyDown(k)
        time.sleep(0.07)
        pydirectinput.keyUp(k)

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

    def _run_minigame_phase(self, sct: mss.MSS, mg_region: dict, already_active: bool = False):
        """Wait for progress bar to finish, then solve the circular skillcheck."""
        wait_deadline = time.perf_counter() + float(self.cfg.get("minigame_wait_timeout", 15.0))
        if not already_active:
            self._set_status_ui("Trạng thái: Đang chờ thanh & minigame...", "#3498db")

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

                # Reset key votes immediately if needle jumped back to start of a new round
                if prev_angle is not None:
                    jump = abs((a_needle - prev_angle + 180.0) % 360.0 - 180.0)
                    if jump > 80.0:
                        key_votes.clear()

                if res["key"]:
                    key_votes[res["key"]] = key_votes.get(res["key"], 0) + 1
                best_key = max(key_votes, key=key_votes.get) if key_votes else None

                # arc_half is 97th percentile; inset 4 deg more so keypress lands solidly inside
                eff_half = max(6.0, arc_half - 4.0)

                needle_dist = abs((a_needle - arc_cx + 180.0) % 360.0 - 180.0)
                in_arc_now = needle_dist <= eff_half

                # Predict needle position ~25ms ahead using angular velocity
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
                    self._set_status_ui(
                        f"Trạng thái: Đã ấn [{best_key}] trúng vạch!", "#f1c40f"
                    )
                    key_votes.clear()
                    prev_angle = None
                    self.stop_event.wait(0.24)
                    continue
                else:
                    disp_key = best_key or "?"
                    self._set_status_ui(
                        f"Trạng thái: Minigame [{disp_key}] kim={a_needle:.0f}° arc={arc_cx:.0f}°±{arc_half:.0f}°", "#e056fd"
                    )

            self.stop_event.wait(0.008 if active else 0.03)

    def _scan_loop(self):
        last_press_time = 0.0
        was_visible = False
        hit_streak = 0
        miss_count = 0

        with mss.MSS() as sct:
            while not self.stop_event.is_set():
                t0 = time.perf_counter()
                monitor = get_game_monitor(sct, self.cfg)
                region = self.cfg.get("region") or monitor
                mg_region = self.cfg.get("minigame_region") or self._default_mg_region(monitor)
                threshold = self.cfg["threshold"]
                cooldown = self.cfg["cooldown"]
                once_mode = self.cfg["once_per_appear"]
                multi_scale = self.cfg["multi_scale"]

                # Always check minigame first (catches immediately without blocking E scan for 15s)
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
                        self._set_status_ui("Trạng thái: Đã ấn E! Đang chờ minigame...", "#f1c40f", f"{score:.2f}")
                    else:
                        self._set_status_ui("Trạng thái: Đang quét [E]...", "#2ecc71", f"{score:.2f}")
                else:
                    hit_streak = 0
                    miss_count += 1
                    if miss_count >= 3:
                        was_visible = False
                    self._set_status_ui("Trạng thái: Đang quét [E]...", "#2ecc71", f"{score:.2f}")

                elapsed = time.perf_counter() - t0
                sleep_time = max(0.02, self.cfg["scan_interval"] - elapsed)
                self.stop_event.wait(sleep_time)

    def _on_close(self):
        self._stop()
        try:
            keyboard.unhook_all_hotkeys()
        except Exception:
            pass
        self.destroy()


if __name__ == "__main__":
    app = AutoMilkCowApp()
    app.mainloop()
