import ctypes
import json
import os
import sys
import threading
import time
import tkinter as tk
from collections import deque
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
from PIL import Image

pydirectinput.PAUSE = 0
pydirectinput.FAILSAFE = False

APP_DIR = Path(__file__).resolve().parent
TEMPLATE_PATH = APP_DIR / "template.png"
FULL_TEMPLATE_PATH = APP_DIR / "template_full.png"
BAG_OPEN_TEMPLATE_PATH = APP_DIR / "template_bag_open.png"
CHOPPING_TEMPLATE_PATH = APP_DIR / "template_chopping.png"
WOOD1_TEMPLATE_PATH = APP_DIR / "template_wood1.png"
WOOD2_TEMPLATE_PATH = APP_DIR / "template_wood2.png"
CONFIG_PATH = APP_DIR / "config.json"
LOG_PATH = APP_DIR / "auto_chop.log"
PID_PATH = APP_DIR / "app.pid"

DEFAULT_CONFIG = {
    "threshold": 0.65,
    "cooldown": 0.35,
    "scan_interval": 0.025,
    "once_per_appear": True,
    "auto_drop_full": True,
    "multi_scale": False,
    "always_on_top": True,
    "monitor_idx": 0,  # 0 = Tự động (theo FiveM / Màn chính), 1..N = Màn cụ thể
    "region": None,  # Optional custom ROI for [E] CHẶT CÂY
}

# Exact 10x2 slot grid centers for ĐỒ DƯỚI ĐẤT (measured from native 1920x1080)
GROUND_SLOTS_X_PCT = (
    0.4620, 0.5135, 0.5651, 0.6172, 0.6687,
    0.7203, 0.7724, 0.8240, 0.8760, 0.9275,
)
GROUND_SLOTS_Y_PCT = (0.1920, 0.2850)


# ── Low-level Win32 SendInput (hardware-level mouse & focus helpers) ─────────
ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.c_ulong),
        ("wParamL", ctypes.c_ushort),
        ("wParamH", ctypes.c_ushort),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("union", _INPUT_UNION)]


INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000


class WinInput:
    @staticmethod
    def is_admin() -> bool:
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False

    @staticmethod
    def relaunch_as_admin() -> bool:
        try:
            params = f'"{Path(__file__).resolve()}"'
            rc = ctypes.windll.shell32.ShellExecuteW(
                None, "runas", sys.executable, params, str(APP_DIR), 1
            )
            return rc > 32
        except Exception:
            return False

    @staticmethod
    def _send_mouse(dx: int, dy: int, flags: int):
        inp = INPUT(type=INPUT_MOUSE)
        inp.union.mi = MOUSEINPUT(dx=dx, dy=dy, mouseData=0, dwFlags=flags, time=0, dwExtraInfo=0)
        ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    @classmethod
    def move_abs(cls, x: int, y: int):
        user32 = ctypes.windll.user32
        vx = user32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
        vy = user32.GetSystemMetrics(77)  # SM_YVIRTUALSCREEN
        vw = max(1, user32.GetSystemMetrics(78))  # SM_CXVIRTUALSCREEN
        vh = max(1, user32.GetSystemMetrics(79))  # SM_CYVIRTUALSCREEN
        nx = int((x - vx) * 65535 / max(1, vw - 1))
        ny = int((y - vy) * 65535 / max(1, vh - 1))
        cls._send_mouse(nx, ny, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK)

    @classmethod
    def drag_smooth(cls, x1: int, y1: int, x2: int, y2: int):
        """Hardware SendInput drag: move -> LEFTDOWN -> 5px dragstart nudge -> smooth ease -> LEFTUP."""
        cls.move_abs(x1, y1)
        time.sleep(0.09)
        cls._send_mouse(0, 0, MOUSEEVENTF_LEFTDOWN)
        time.sleep(0.09)

        # Nudge 6px to reliably trigger HTML5/React dragstart threshold
        cls.move_abs(x1 + 6, y1)
        time.sleep(0.05)

        steps = 20
        for i in range(1, steps + 1):
            t = i / steps
            # Smooth ease-in-out cubic
            ease = 3 * t * t - 2 * t * t * t
            nx = int(x1 + (x2 - x1) * ease)
            ny = int(y1 + (y2 - y1) * ease)
            cls.move_abs(nx, ny)
            time.sleep(0.014)

        cls.move_abs(x2, y2)
        time.sleep(0.12)
        cls._send_mouse(0, 0, MOUSEEVENTF_LEFTUP)
        time.sleep(0.10)

    @staticmethod
    def find_game_hwnd() -> int:
        # Chỉ tìm đúng class cửa sổ engine GTA V / FiveM (grcWindow), tuyệt đối không bắt nhầm Chrome/Discord!
        hwnd = ctypes.windll.user32.FindWindowW("grcWindow", None)
        return int(hwnd) if hwnd else 0

    @staticmethod
    def hwnd_info(hwnd: int) -> str:
        if not hwnd:
            return "0"
        user32 = ctypes.windll.user32
        cls = ctypes.create_unicode_buffer(128)
        tit = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(hwnd, cls, 128)
        user32.GetWindowTextW(hwnd, tit, 128)
        return f"{hwnd}({cls.value}:{tit.value[:28]})"

    @staticmethod
    def focus_window(hwnd: int):
        if not hwnd:
            return
        user32 = ctypes.windll.user32
        try:
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
        except Exception:
            pass

    @staticmethod
    def press_key(key: str):
        """Gửi đồng thời cả Virtual-Key (wVk) + Hardware ScanCode (wScan) qua SendInput."""
        key_map = {
            "tab": (0x09, 0x0F, 0.14),
            "esc": (0x1B, 0x01, 0.12),
            "e": (0x45, 0x12, 0.05),
        }
        if key not in key_map:
            pydirectinput.keyDown(key)
            time.sleep(0.08)
            pydirectinput.keyUp(key)
            return

        vk, scan, hold = key_map[key]
        KEYEVENTF_KEYUP = 0x0002
        inp_down = INPUT(type=1)
        inp_down.union.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=0, time=0, dwExtraInfo=0)
        inp_up = INPUT(type=1)
        inp_up.union.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)

        ctypes.windll.user32.SendInput(1, ctypes.byref(inp_down), ctypes.sizeof(INPUT))
        time.sleep(hold)
        ctypes.windll.user32.SendInput(1, ctypes.byref(inp_up), ctypes.sizeof(INPUT))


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


class ScreenSnipper(tk.Toplevel):
    """Transparent overlay covering the target monitor to drag-select a screen region."""

    def __init__(self, master, title_text: str, mon: dict, on_done):
        super().__init__(master)
        self.mon = mon
        self.on_done = on_done
        self.start_x = 0
        self.start_y = 0
        self.rect_id = None

        w, h, lx, ty = mon["width"], mon["height"], mon["left"], mon["top"]
        self.overrideredirect(True)
        self.geometry(f"{w}x{h}+{lx}+{ty}")
        self.attributes("-topmost", True)
        self.attributes("-alpha", 0.30)
        self.configure(bg="black", cursor="crosshair")

        self.canvas = tk.Canvas(self, bg="black", highlightthickness=0, cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)

        self.canvas.create_text(
            w // 2,
            40,
            text=f"{title_text}  (Kéo chuột để chọn, nhấn ESC để hủy)",
            fill="#00ff88",
            font=("Segoe UI", 16, "bold"),
        )

        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Escape>", lambda _e: self._cancel())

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
                "left": self.mon["left"] + x1,
                "top": self.mon["top"] + y1,
                "width": x2 - x1,
                "height": y2 - y1,
            })

    def _cancel(self):
        self.destroy()


class AutoChopApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("green")

        self.cfg = load_config()
        self.running = False
        self.dropping = False
        self.worker_thread = None
        self.stop_event = threading.Event()
        self.drop_lock = threading.Lock()

        self.press_count = 0
        self.tree_count = 0
        self.drop_count = 0
        self.log_lines = deque(maxlen=4)

        self.template_gray = None
        self.full_template_gray = None
        self.bag_open_template_gray = None
        self.chopping_template_gray = None
        self.wood_templates: list[tuple[str, np.ndarray]] = []
        self.template_size = (0, 0)

        self.title("Auto Chặt Cây PRO [E]")
        self.geometry("430x725")
        self.minsize(420, 715)
        self.configure(fg_color="#111317")
        self.attributes("-topmost", self.cfg["always_on_top"])

        self._build_ui()
        self._load_templates()
        self._register_hotkeys()
        self._log("Sẵn sàng. Bấm F3 để bật Auto, F10 để test kéo gỗ.")
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self):
        container = ctk.CTkFrame(self, fg_color="transparent")
        container.pack(fill="both", expand=True, padx=16, pady=12)

        # ── Header ──────────────────────────────────────────────────────────
        header_row = ctk.CTkFrame(container, fg_color="transparent")
        header_row.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(
            header_row,
            text="AUTO CHẶT CÂY PRO",
            font=("Segoe UI", 18, "bold"),
            text_color="#f5f6fa",
        ).pack(side="left")

        if WinInput.is_admin():
            ctk.CTkLabel(
                header_row,
                text=" Admin ✓ ",
                font=("Segoe UI", 11, "bold"),
                fg_color="#1b3a2a",
                text_color="#2ecc71",
                corner_radius=6,
                height=24,
            ).pack(side="right")
        else:
            ctk.CTkButton(
                header_row,
                text="⚠ Chạy Admin",
                width=96,
                height=24,
                corner_radius=6,
                font=("Segoe UI", 11, "bold"),
                fg_color="#7d3c11",
                hover_color="#a04000",
                command=self._elevate_admin,
            ).pack(side="right")

        self.mon_btn = ctk.CTkButton(
            header_row,
            text=self._mon_btn_text(),
            width=92,
            height=24,
            corner_radius=6,
            font=("Segoe UI", 11, "bold"),
            fg_color="#232833",
            hover_color="#323949",
            text_color="#7bed9f",
            command=self._cycle_monitor,
        )
        self.mon_btn.pack(side="right", padx=(0, 6))

        # ── Status & Stats Card ─────────────────────────────────────────────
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
        self.status_label.pack(pady=(9, 2))

        self.info_label = ctk.CTkLabel(
            status_card,
            text="E: --  |  Túi đầy: --  |  Cây: 0  |  Vứt: 0",
            font=("Segoe UI", 12),
            text_color="#7f8c8d",
        )
        self.info_label.pack(pady=(0, 9))

        # ── Action Buttons Row ──────────────────────────────────────────────
        action_row = ctk.CTkFrame(container, fg_color="transparent")
        action_row.pack(fill="x", pady=(0, 10))
        action_row.grid_columnconfigure(0, weight=3)
        action_row.grid_columnconfigure(1, weight=1)

        self.toggle_btn = ctk.CTkButton(
            action_row,
            text="BẬT AUTO (F3)",
            height=42,
            corner_radius=10,
            font=("Segoe UI", 15, "bold"),
            fg_color="#1f8b4c",
            hover_color="#186e3c",
            command=self.toggle_running,
        )
        self.toggle_btn.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        ctk.CTkButton(
            action_row,
            text="Test Vứt\n(F10)",
            height=42,
            corner_radius=10,
            font=("Segoe UI", 11, "bold"),
            fg_color="#b9770e",
            hover_color="#935116",
            command=self._test_drop_async,
        ).grid(row=0, column=1, sticky="ew")

        # ── Template & Region Card ──────────────────────────────────────────
        tpl_card = ctk.CTkFrame(
            container, fg_color="#1a1d24", border_width=1, border_color="#2a2f3a", corner_radius=10
        )
        tpl_card.pack(fill="x", pady=(0, 10))

        tpl_top = ctk.CTkFrame(tpl_card, fg_color="transparent")
        tpl_top.pack(fill="x", padx=12, pady=(8, 4))

        ctk.CTkLabel(
            tpl_top, text="Mẫu nhận diện [E]", font=("Segoe UI", 12, "bold"), text_color="#dcdde1"
        ).pack(side="left")

        self.tpl_status_label = ctk.CTkLabel(
            tpl_top, text="", font=("Segoe UI", 11), text_color="#7bed9f"
        )
        self.tpl_status_label.pack(side="right")

        self.tpl_preview_label = ctk.CTkLabel(tpl_card, text="Chưa có mẫu", height=40)
        self.tpl_preview_label.pack(pady=(0, 6))

        btn_row = ctk.CTkFrame(tpl_card, fg_color="transparent")
        btn_row.pack(fill="x", padx=10, pady=(0, 8))
        btn_row.grid_columnconfigure((0, 1), weight=1)

        ctk.CTkButton(
            btn_row,
            text="Chụp mẫu E",
            height=30,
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
            height=30,
            corner_radius=8,
            fg_color="#2f3640",
            hover_color="#3d4653",
            command=self._select_scan_region,
        )
        self.region_btn.grid(row=0, column=0, sticky="ew", padx=(0, 4))

        ctk.CTkButton(
            region_row,
            text="↺",
            width=30,
            height=30,
            corner_radius=8,
            fg_color="#2f3640",
            hover_color="#3d4653",
            command=self._reset_region,
        ).grid(row=0, column=1)

        # ── Settings Card ───────────────────────────────────────────────────
        settings = ctk.CTkFrame(
            container, fg_color="#1a1d24", border_width=1, border_color="#2a2f3a", corner_radius=10
        )
        settings.pack(fill="x", pady=(0, 10))

        thresh_row = ctk.CTkFrame(settings, fg_color="transparent")
        thresh_row.pack(fill="x", padx=12, pady=(8, 0))
        ctk.CTkLabel(thresh_row, text="Ngưỡng nhận diện", font=("Segoe UI", 12)).pack(side="left")
        self.thresh_label = ctk.CTkLabel(
            thresh_row, text=f"{self.cfg['threshold']:.2f}", font=("Segoe UI", 12, "bold"), text_color="#7bed9f"
        )
        self.thresh_label.pack(side="right")

        self.thresh_slider = ctk.CTkSlider(
            settings, from_=0.40, to=0.95, number_of_steps=55, command=self._on_thresh_change
        )
        self.thresh_slider.set(self.cfg["threshold"])
        self.thresh_slider.pack(fill="x", padx=12, pady=(2, 6))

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
        self.cd_slider.pack(fill="x", padx=12, pady=(2, 8))

        cb_frame = ctk.CTkFrame(settings, fg_color="transparent")
        cb_frame.pack(fill="x", padx=12, pady=(0, 8))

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

        self.auto_drop_var = ctk.BooleanVar(value=self.cfg.get("auto_drop_full", True))
        ctk.CTkCheckBox(
            cb_frame,
            text="Tự kéo gỗ vào ô trống ĐỒ DƯỚI ĐẤT khi túi đầy",
            variable=self.auto_drop_var,
            font=("Segoe UI", 12),
            checkbox_height=18,
            checkbox_width=18,
            command=self._save_checkboxes,
        ).pack(anchor="w", pady=3)

        self.multiscale_var = ctk.BooleanVar(value=self.cfg["multi_scale"])
        ctk.CTkCheckBox(
            cb_frame,
            text="Quét đa tỷ lệ (nếu khác 1920x1080)",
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

        # ── Built-in Live Mini Log ──────────────────────────────────────────
        log_card = ctk.CTkFrame(
            container, fg_color="#15181f", border_width=1, border_color="#232833", corner_radius=8
        )
        log_card.pack(fill="both", expand=True)

        self.log_label = ctk.CTkLabel(
            log_card,
            text="",
            justify="left",
            anchor="nw",
            font=("Consolas", 11),
            text_color="#95a5a6",
        )
        self.log_label.pack(fill="both", expand=True, padx=10, pady=7)

    def _log(self, msg: str):
        ts = time.strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        print(line, flush=True)
        try:
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass
        self.log_lines.append(line)
        text = "\n".join(self.log_lines)
        try:
            self.after(0, lambda t=text: self.log_label.configure(text=t))
        except Exception:
            pass

    def _set_status(self, text: str, color: str = "#e67e22"):
        try:
            self.after(0, lambda t=text, c=color: self.status_label.configure(text=t, text_color=c))
        except Exception:
            pass

    def _elevate_admin(self):
        if WinInput.relaunch_as_admin():
            self._on_close()
        else:
            self._log("Không mở được quyền Admin (đã hủy UAC).")

    def _region_btn_text(self) -> str:
        r = self.cfg.get("region")
        if r:
            return f"Vùng: {r['width']}x{r['height']}"
        return "Vùng mặc định (Phải)"

    def _load_templates(self):
        if TEMPLATE_PATH.exists():
            bgr = cv2.imread(str(TEMPLATE_PATH))
            if bgr is not None:
                self.template_gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
                h, w = self.template_gray.shape
                self.template_size = (w, h)
                rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                pil_img = Image.fromarray(rgb)
                scale = min(210 / w, 38 / h, 1.4)
                ctk_img = ctk.CTkImage(
                    light_image=pil_img,
                    dark_image=pil_img,
                    size=(max(1, int(w * scale)), max(1, int(h * scale))),
                )
                self.tpl_preview_label.configure(image=ctk_img, text="")
                self.tpl_preview_label._ctk_img = ctk_img
        else:
            self.template_gray = None
            self.tpl_preview_label.configure(image=None, text="Chưa có template.png")

        def _load_gray(path: Path):
            if path.exists():
                im = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
                return im
            return None

        self.full_template_gray = _load_gray(FULL_TEMPLATE_PATH)
        self.bag_open_template_gray = _load_gray(BAG_OPEN_TEMPLATE_PATH)
        self.chopping_template_gray = _load_gray(CHOPPING_TEMPLATE_PATH)

        self.wood_templates = []
        for label, path in (("Gỗ cứng", WOOD1_TEMPLATE_PATH), ("Gỗ quý", WOOD2_TEMPLATE_PATH)):
            im = _load_gray(path)
            if im is not None:
                self.wood_templates.append((label, im))

        ok_full = "✓" if self.full_template_gray is not None else "✗"
        ok_chop = "✓" if self.chopping_template_gray is not None else "✗"
        self.tpl_status_label.configure(
            text=f"Túi:{ok_full}  Chặt:{ok_chop}  Gỗ:{len(self.wood_templates)}/2"
        )

    def _on_thresh_change(self, val):
        self.cfg["threshold"] = round(float(val), 2)
        self.thresh_label.configure(text=f"{self.cfg['threshold']:.2f}")
        save_config(self.cfg)

    def _on_cd_change(self, val):
        self.cfg["cooldown"] = round(float(val), 1)
        self.cd_label.configure(text=f"{self.cfg['cooldown']:.1f}s")
        save_config(self.cfg)

    def _save_checkboxes(self):
        self.cfg["once_per_appear"] = self.once_var.get()
        self.cfg["auto_drop_full"] = self.auto_drop_var.get()
        self.cfg["multi_scale"] = self.multiscale_var.get()
        self.cfg["always_on_top"] = self.topmost_var.get()
        self.attributes("-topmost", self.cfg["always_on_top"])
        save_config(self.cfg)

    def _mon_btn_text(self) -> str:
        idx = int(self.cfg.get("monitor_idx", 0))
        return "Màn: Tự động" if idx == 0 else f"Màn hình {idx}"

    def _cycle_monitor(self):
        with mss.MSS() as sct:
            n_mons = max(1, len(sct.monitors) - 1)
            cur = int(self.cfg.get("monitor_idx", 0))
            nxt = (cur + 1) % (n_mons + 1)
            self.cfg["monitor_idx"] = nxt
            self.cfg["region"] = None
            save_config(self.cfg)
            self.mon_btn.configure(text=self._mon_btn_text())
            self.region_btn.configure(text=self._region_btn_text())
            mon = self._get_game_monitor(sct)
            self._log(f"Đổi sang {self._mon_btn_text()} ({mon['width']}x{mon['height']} tại x={mon['left']})")

    def _get_game_monitor(self, sct: mss.MSS) -> dict:
        mons = sct.monitors[1:]
        if not mons:
            return sct.monitors[0]
        idx = int(self.cfg.get("monitor_idx", 0))
        if 1 <= idx <= len(mons):
            return mons[idx - 1]

        # Tự động: ưu tiên màn hình đang chứa cửa sổ FiveM (grcWindow)
        hwnd = WinInput.find_game_hwnd()
        if hwnd:
            rect = (ctypes.c_long * 4)()
            if ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                cx = (rect[0] + rect[2]) // 2
                cy = (rect[1] + rect[3]) // 2
                for m in mons:
                    if m["left"] <= cx < m["left"] + m["width"] and m["top"] <= cy < m["top"] + m["height"]:
                        return m

        # Nếu FiveM chưa bật: ưu tiên màn hình chính (is_primary=True hoặc tọa độ 0,0)
        for m in mons:
            if m.get("is_primary") or (m["left"] == 0 and m["top"] == 0):
                return m
        return mons[0]

    def _select_scan_region(self):
        self.withdraw()
        with mss.MSS() as sct:
            mon = self._get_game_monitor(sct)
        self.after(150, lambda m=mon: ScreenSnipper(self, "Chọn vùng chứa chữ [E] CHẶT CÂY", m, self._on_region_selected))

    def _on_region_selected(self, region: dict):
        self.cfg["region"] = region
        save_config(self.cfg)
        self.region_btn.configure(text=self._region_btn_text())
        self.deiconify()

    def _reset_region(self):
        self.cfg["region"] = None
        save_config(self.cfg)
        self.region_btn.configure(text=self._region_btn_text())

    def _capture_new_template(self):
        self.withdraw()
        with mss.MSS() as sct:
            mon = self._get_game_monitor(sct)
        self.after(150, lambda m=mon: ScreenSnipper(self, "Kéo chọn sát chữ [E] CHẶT CÂY", m, self._on_template_captured))

    def _on_template_captured(self, region: dict):
        with mss.MSS() as sct:
            shot = sct.grab(region)
            img = np.array(shot)[:, :, :3]
            cv2.imwrite(str(TEMPLATE_PATH), img)
        self._load_templates()
        self.deiconify()

    def _register_hotkeys(self):
        # suppress=True chặn F10 kích hoạt thanh Menu ẩn của Windows làm đứng phím trong FiveM!
        for hk, cb in (("f3", self.toggle_running), ("f10", self._test_drop_async)):
            try:
                keyboard.add_hotkey(hk, lambda fn=cb: self.after(0, fn), suppress=True)
            except Exception:
                try:
                    keyboard.add_hotkey(hk, lambda fn=cb: self.after(0, fn))
                except Exception:
                    pass

    def _test_drop_async(self):
        if self.dropping:
            return

        def _run():
            time.sleep(0.35)  # Đợi nhả F10
            with mss.MSS() as sct:
                mon = self._get_game_monitor(sct)
                self._handle_full_bag(
                    sct, mon, self.cfg["multi_scale"], cancel_ev=threading.Event()
                )
            self._set_status(
                "Trạng thái: Đang quét..." if self.running else "Trạng thái: Test vứt xong!",
                "#2ecc71" if self.running else "#9aa0a6",
            )

        threading.Thread(target=_run, daemon=True).start()

    def toggle_running(self):
        if self.running:
            self._stop()
        else:
            self._start()

    def _start(self):
        if self.template_gray is None:
            self._set_status("Lỗi: Chưa có mẫu template.png!", "#ff5555")
            return
        r = self.cfg.get("region")
        if r and (r["width"] < self.template_size[0] or r["height"] < self.template_size[1]):
            self._set_status("Lỗi: Vùng quét nhỏ hơn mẫu! Hãy bấm ↺", "#ff5555")
            return
        self.running = True
        self.stop_event.clear()
        self.toggle_btn.configure(text="DỪNG AUTO (F3)", fg_color="#c0392b", hover_color="#962d22")
        self._set_status("Trạng thái: Đang quét...", "#2ecc71")
        self._log("Đã BẬT Auto Chặt Cây.")
        self.worker_thread = threading.Thread(target=self._scan_loop, daemon=True)
        self.worker_thread.start()

    def _stop(self):
        self.running = False
        self.stop_event.set()
        self.toggle_btn.configure(text="BẬT AUTO (F3)", fg_color="#1f8b4c", hover_color="#186e3c")
        self._set_status("Trạng thái: Đang dừng", "#9aa0a6")
        self._log("Đã DỪNG Auto.")

    @staticmethod
    def _match_pos(
        screen_gray: np.ndarray,
        tpl: np.ndarray,
        multi_scale: bool,
        max_bg_mean: float | None = None,
        fast_accept: float = 0.78,
    ) -> tuple[float, int, int]:
        sh, sw = screen_gray.shape
        th, tw = tpl.shape
        if sh >= th and sw >= tw:
            res = cv2.matchTemplate(screen_gray, tpl, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            x0, y0 = max_loc
            bg_ok = max_bg_mean is None or float(screen_gray[y0 : y0 + th, x0 : x0 + tw].mean()) <= max_bg_mean
            base_score = float(max_val) if bg_ok else 0.0
            if not multi_scale or base_score >= fast_accept:
                return base_score, x0 + tw // 2, y0 + th // 2
        elif not multi_scale:
            return 0.0, 0, 0
        else:
            base_score, x0, y0 = 0.0, 0, 0

        best = base_score
        best_cx = x0 + tw // 2 if base_score > 0 else 0
        best_cy = y0 + th // 2 if base_score > 0 else 0
        for scale in (0.75, 0.85, 1.15, 1.3):
            nw, nh = int(tw * scale), int(th * scale)
            if nw < 10 or nh < 10 or nh > sh or nw > sw:
                continue
            resized = cv2.resize(tpl, (nw, nh), interpolation=cv2.INTER_AREA)
            res = cv2.matchTemplate(screen_gray, resized, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            sx0, sy0 = max_loc
            if max_bg_mean is not None and float(screen_gray[sy0 : sy0 + nh, sx0 : sx0 + nw].mean()) > max_bg_mean:
                continue
            if max_val > best:
                best = float(max_val)
                best_cx = sx0 + nw // 2
                best_cy = sy0 + nh // 2
        return best, best_cx, best_cy

    def _bag_open_score(self, sct: mss.MSS, bag_region: dict, use_ms: bool) -> float:
        if self.bag_open_template_gray is None:
            return 0.0
        raw = np.array(sct.grab(bag_region))
        gray = cv2.cvtColor(raw, cv2.COLOR_BGRA2GRAY)
        score, _, _ = self._match_pos(gray, self.bag_open_template_gray, use_ms)
        return score

    def _is_bag_open(self, sct: mss.MSS, bag_region: dict, use_ms: bool) -> bool:
        return self._bag_open_score(sct, bag_region, use_ms) >= 0.58

    @staticmethod
    def _find_empty_ground_slot(
        sct: mss.MSS, full_screen: dict, skip_indices: set[int]
    ) -> tuple[int, int, int]:
        """Scan 2x10 ĐỒ DƯỚI ĐẤT slots using adaptive pixel std so snow/day/night all work."""
        raw = np.array(sct.grab(full_screen))
        gray = cv2.cvtColor(raw, cv2.COLOR_BGRA2GRAY)
        w, h = full_screen["width"], full_screen["height"]
        pad = max(14, int(w * 0.013))

        slots = []
        idx = 0
        for y_pct in GROUND_SLOTS_Y_PCT:
            cy = int(h * y_pct)
            for x_pct in GROUND_SLOTS_X_PCT:
                cx = int(w * x_pct)
                y1, y2 = max(0, cy - pad), min(h, cy + pad)
                x1, x2 = max(0, cx - pad), min(w, cx + pad)
                patch = gray[y1:y2, x1:x2]
                s_val = float(patch.std()) if patch.size > 0 else 99.0
                slots.append((idx, cx, cy, s_val))
                idx += 1

        min_std = min((s[3] for s in slots), default=0.0)
        empty_limit = max(9.0, min_std + 6.0)
        for s_idx, cx, cy, s_val in slots:
            if s_idx not in skip_indices and s_val <= empty_limit:
                return s_idx, full_screen["left"] + cx, full_screen["top"] + cy

        fallback_idx = next((i for i in range(20) if i not in skip_indices), 0)
        r, c = divmod(fallback_idx, 10)
        return (
            fallback_idx,
            full_screen["left"] + int(w * GROUND_SLOTS_X_PCT[c]),
            full_screen["top"] + int(h * GROUND_SLOTS_Y_PCT[r]),
        )

    def _handle_full_bag(
        self,
        sct: mss.MSS,
        full_screen: dict,
        multi_scale: bool,
        cancel_ev: threading.Event | None = None,
    ):
        if cancel_ev is None:
            cancel_ev = self.stop_event
        if not self.drop_lock.acquire(blocking=False):
            return
        self.dropping = True
        user32 = ctypes.windll.user32
        my_hwnd = user32.GetParent(self.winfo_id()) or self.winfo_id()
        prev_hwnd = user32.GetForegroundWindow()
        # Nếu người chơi ĐANG ở trong game (prev_hwnd != my_hwnd) thì giữ nguyên, không bao giờ cướp focus sang cửa sổ khác!
        if prev_hwnd and prev_hwnd != my_hwnd:
            game_hwnd = prev_hwnd
        else:
            game_hwnd = WinInput.find_game_hwnd()
            if game_hwnd:
                WinInput.focus_window(game_hwnd)

        self._set_status("Trạng thái: Chuyển vào game & kéo gỗ...", "#e67e22")
        self.after(0, self.withdraw)
        time.sleep(0.25)

        try:
            w, h = full_screen["width"], full_screen["height"]
            bag_region = {
                "left": full_screen["left"] + int(w * 0.12),
                "top": full_screen["top"] + int(h * 0.12),
                "width": int(w * 0.32),
                "height": int(h * 0.72),
            }
            use_ms = multi_scale or (w != 1920)
            wood_thresh = 0.62

            # 1) Kiểm tra TÚI QUẦN đã mở chưa; nếu chưa thì bấm Tab (thử tối đa 2 lần)
            last_bscore = self._bag_open_score(sct, bag_region, use_ms)
            bag_is_open = last_bscore >= 0.58
            for tab_try in range(2):
                if bag_is_open or cancel_ev.is_set():
                    break
                self._log(f"Bấm Tab mở túi (lần {tab_try + 1})...")
                WinInput.press_key("tab")
                deadline = time.perf_counter() + 1.5
                while time.perf_counter() < deadline and not cancel_ev.is_set():
                    last_bscore = self._bag_open_score(sct, bag_region, use_ms)
                    if last_bscore >= 0.58:
                        bag_is_open = True
                        break
                    cancel_ev.wait(0.12)

            if not bag_is_open:
                fg_now = user32.GetForegroundWindow()
                self._log(f"Lỗi: Túi chưa mở (khớp={last_bscore:.2f}, fg={WinInput.hwnd_info(fg_now)})")
                try:
                    dbg = np.array(sct.grab(bag_region))[:, :, :3]
                    cv2.imwrite(str(APP_DIR / "debug_last_fail.png"), dbg)
                except Exception:
                    pass
                self._set_status("Lỗi: Túi chưa mở! Xem dòng log bên dưới.", "#ff5555")
                return

            if cancel_ev.wait(0.20):
                return

            # 2) Quét & kéo từng loại gỗ sang ô TRỐNG ở ĐỒ DƯỚI ĐẤT, có xác minh sau khi kéo
            used_slots: set[int] = set()
            dropped_stacks = 0

            for _ in range(10):
                if cancel_ev.is_set():
                    break
                raw = np.array(sct.grab(bag_region))
                gray = cv2.cvtColor(raw, cv2.COLOR_BGRA2GRAY)

                best_match = None
                for w_name, w_tpl in self.wood_templates:
                    score, cx, cy = self._match_pos(gray, w_tpl, use_ms)
                    if score >= wood_thresh:
                        best_match = (w_name, score, bag_region["left"] + cx, bag_region["top"] + cy, w_tpl)
                        break

                if best_match is None:
                    break

                w_name, w_score, wx, wy, w_tpl = best_match
                moved = False
                for retry in range(2):
                    slot_idx, dx, dy = self._find_empty_ground_slot(sct, full_screen, used_slots)
                    self._log(f"Kéo {w_name} ({w_score:.2f}) → ô #{slot_idx + 1} ĐỒ DƯỚI ĐẤT")
                    WinInput.drag_smooth(wx, wy, dx, dy)
                    used_slots.add(slot_idx)
                    if cancel_ev.wait(0.35):
                        return

                    # Xác minh xem khúc gỗ tại vị trí cũ đã biến mất chưa
                    verify_raw = np.array(sct.grab(bag_region))
                    verify_gray = cv2.cvtColor(verify_raw, cv2.COLOR_BGRA2GRAY)
                    v_score, v_cx, v_cy = self._match_pos(verify_gray, w_tpl, use_ms)
                    same_spot = (
                        v_score >= wood_thresh
                        and abs((bag_region["left"] + v_cx) - wx) < 35
                        and abs((bag_region["top"] + v_cy) - wy) < 35
                    )
                    if not same_spot:
                        moved = True
                        dropped_stacks += 1
                        break
                    self._log(f"Thử kéo lại {w_name} sang ô khác (lần {retry + 2})...")

                if not moved:
                    self._log(f"Không kéo được {w_name} (kiểm tra quyền Admin!).")
                    break

            # 3) Đóng túi đồ bằng ESC (chỉ khi túi chắc chắn đang mở)
            if self._is_bag_open(sct, bag_region, use_ms):
                WinInput.press_key("esc")
                cancel_ev.wait(0.35)
            self._log(f"Xong! Đã vứt {dropped_stacks} ô gỗ và đóng túi.")
        finally:
            self.dropping = False
            self.drop_lock.release()
            self.after(0, self.deiconify)
            if game_hwnd:
                time.sleep(0.12)
                WinInput.focus_window(game_hwnd)

    def _scan_loop(self):
        last_e_time = 0.0
        was_e_visible = False

        was_chopping = False
        chop_miss_count = 0

        last_bot_scan = 0.0
        score_chop = 0.0
        score_full = 0.0

        last_full_time = 0.0
        was_full_visible = False
        full_miss_count = 0

        with mss.MSS() as sct:
            while not self.stop_event.is_set():
                t0 = time.perf_counter()
                full_screen = self._get_game_monitor(sct)
                w, h = full_screen["width"], full_screen["height"]
                threshold = self.cfg["threshold"]
                cooldown = max(0.18, float(self.cfg["cooldown"]))
                once_mode = self.cfg["once_per_appear"]
                multi_scale = self.cfg["multi_scale"]
                auto_drop = self.cfg.get("auto_drop_full", True)

                custom_reg = self.cfg.get("region")
                if custom_reg and custom_reg["width"] < int(w * 0.70) and custom_reg["height"] < int(h * 0.70):
                    roi_e = custom_reg
                else:
                    roi_e = {
                        "left": full_screen["left"] + int(w * 0.76),
                        "top": full_screen["top"] + int(h * 0.36),
                        "width": int(w * 0.24),
                        "height": int(h * 0.30),
                    }

                score_e = 0.0
                try:
                    gray_e = cv2.cvtColor(np.array(sct.grab(roi_e)), cv2.COLOR_BGRA2GRAY)
                    score_e, _, _ = self._match_pos(
                        gray_e, self.template_gray, multi_scale, max_bg_mean=120.0, fast_accept=threshold
                    )
                except Exception:
                    pass

                now = time.perf_counter()
                pressed_now = False

                if was_chopping and score_e >= threshold and (now - last_e_time >= 0.85):
                    try:
                        roi_chop_quick = {
                            "left": full_screen["left"] + int(w * 0.32),
                            "top": full_screen["top"] + int(h * 0.82),
                            "width": int(w * 0.36),
                            "height": int(h * 0.16),
                        }
                        if self.chopping_template_gray is not None:
                            g_cq = cv2.cvtColor(np.array(sct.grab(roi_chop_quick)), cv2.COLOR_BGRA2GRAY)
                            sc_q, _, _ = self._match_pos(
                                g_cq, self.chopping_template_gray, multi_scale, max_bg_mean=140.0
                            )
                            if sc_q < 0.65:
                                was_chopping = False
                                chop_miss_count = 0
                                self.tree_count += 1
                                self._log(f"Chặt xong cây #{self.tree_count}!")
                    except Exception:
                        pass

                if not was_chopping and score_e >= threshold:
                    should_e = (
                        (not was_e_visible and (now - last_e_time >= cooldown))
                        if once_mode
                        else (now - last_e_time >= cooldown)
                    )
                    was_e_visible = True
                    if should_e:
                        WinInput.press_key("e")
                        last_e_time = time.perf_counter()
                        self.press_count += 1
                        pressed_now = True
                elif score_e < (threshold - 0.06):
                    was_e_visible = False

                now2 = time.perf_counter()
                if now2 - last_bot_scan >= 0.16:
                    last_bot_scan = now2
                    roi_bottom = {
                        "left": full_screen["left"] + int(w * 0.25),
                        "top": full_screen["top"] + int(h * 0.50),
                        "width": int(w * 0.50),
                        "height": int(h * 0.50),
                    }
                    try:
                        gray_bot = cv2.cvtColor(np.array(sct.grab(roi_bottom)), cv2.COLOR_BGRA2GRAY)
                        if self.chopping_template_gray is not None:
                            score_chop, _, _ = self._match_pos(
                                gray_bot, self.chopping_template_gray, multi_scale, max_bg_mean=140.0
                            )
                        if auto_drop and self.full_template_gray is not None and self.wood_templates:
                            score_full, _, _ = self._match_pos(
                                gray_bot, self.full_template_gray, multi_scale, max_bg_mean=115.0
                            )
                    except Exception:
                        pass

                    is_chopping = score_chop >= 0.65
                    if is_chopping:
                        chop_miss_count = 0
                        was_chopping = True
                    elif was_chopping:
                        chop_miss_count += 1
                        if chop_miss_count >= 2:
                            was_chopping = False
                            self.tree_count += 1
                            self._log(f"Chặt xong cây #{self.tree_count}!")

                    if auto_drop and self.full_template_gray is not None and self.wood_templates:
                        if score_full >= 0.68:
                            full_miss_count = 0
                            should_drop = (not was_full_visible) and (now2 - last_full_time >= 3.5)
                            was_full_visible = True
                            if should_drop:
                                self._log(f"Phát hiện TÚI ĐỒ ĐÃ ĐẦY ({score_full:.2f})!")
                                self.drop_count += 1
                                self._handle_full_bag(sct, full_screen, multi_scale)
                                last_full_time = time.perf_counter()
                                was_e_visible = False
                        else:
                            full_miss_count += 1
                            if full_miss_count >= 2:
                                was_full_visible = False

                status_text = (
                    "Trạng thái: Đã ấn E chặt cây!"
                    if pressed_now
                    else ("Trạng thái: Đang chặt cây..." if was_chopping else "Trạng thái: Đang quét siêu tốc...")
                )
                status_color = "#f1c40f" if pressed_now else ("#3498db" if was_chopping else "#2ecc71")

                try:
                    self.after(
                        0,
                        lambda st=status_text, sc=status_color, se=score_e, sf=score_full, tc=self.tree_count, dc=self.drop_count: (
                            self.status_label.configure(text=st, text_color=sc)
                            if (self.running and not self.dropping)
                            else None,
                            self.info_label.configure(
                                text=f"E: {se:.2f}  |  Túi đầy: {sf:.2f}  |  Cây: {tc}  |  Vứt: {dc}"
                            ),
                        ),
                    )
                except Exception:
                    pass

                elapsed = time.perf_counter() - t0
                fast_interval = min(0.03, float(self.cfg.get("scan_interval", 0.025)))
                sleep_time = max(0.008, fast_interval - elapsed)
                self.stop_event.wait(sleep_time)

    def _on_close(self):
        self._stop()
        try:
            keyboard.unhook_all_hotkeys()
        except Exception:
            pass
        self.destroy()


def _ensure_single_instance():
    """Tự đóng bản Auto Chặt Cây cũ nếu đang chạy ngầm để tránh 2 cửa sổ đè nhau."""
    my_pid = os.getpid()
    if PID_PATH.exists():
        try:
            old_pid = int(PID_PATH.read_text(encoding="utf-8").strip())
            if old_pid and old_pid != my_pid:
                PROCESS_TERMINATE = 0x0001
                h_proc = ctypes.windll.kernel32.OpenProcess(PROCESS_TERMINATE, False, old_pid)
                if h_proc:
                    ctypes.windll.kernel32.TerminateProcess(h_proc, 0)
                    ctypes.windll.kernel32.CloseHandle(h_proc)
                    time.sleep(0.25)
        except Exception:
            pass
    try:
        PID_PATH.write_text(str(my_pid), encoding="utf-8")
    except Exception:
        pass


if __name__ == "__main__":
    _ensure_single_instance()
    app = AutoChopApp()
    app.mainloop()
