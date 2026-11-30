"""
TOOL TẬP ĐẤM BỐC (BAO ĐẤM) - FiveM
------------------------------------------------
- F6  : BẬT / DỪNG
- F8  : Lưu ảnh vùng quét (debug) ra file dambot_debug.png
- END : Thoát tool

Luồng:
  1. Thấy nút "Bắt đầu" (thanh hồng dài)      -> tự click
  2. Đang tập: ô Q hoặc D sáng hồng           -> bấm ngay phím tương ứng
  3. Hết hiệp: thấy nút "Tập tiếp" (hồng)     -> tự click -> lặp lại vô hạn
"""

import ctypes
import os
import threading
import time
from ctypes import wintypes

import cv2
import mss
import numpy as np

# ---------------- DPI ----------------
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

VK_F6, VK_F8, VK_END = 0x75, 0x77, 0x23
SCAN = {"q": 0x10, "d": 0x20}

running = False
stop_event = threading.Event()
debug_request = threading.Event()

# ---------------- SendInput (nhanh, không có delay như pydirectinput) ----------------
PUL = ctypes.POINTER(ctypes.c_ulong)


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", PUL)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long), ("mouseData", ctypes.c_ulong),
                ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong), ("dwExtraInfo", PUL)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("u", _INPUTUNION)]


def _send(inp):
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))


def key_tap(key, hold=0.025):
    sc = SCAN[key]
    down = INPUT(type=1, u=_INPUTUNION(ki=KEYBDINPUT(0, sc, 0x0008, 0, None)))
    up = INPUT(type=1, u=_INPUTUNION(ki=KEYBDINPUT(0, sc, 0x0008 | 0x0002, 0, None)))
    _send(down)
    time.sleep(hold)
    _send(up)


def _mouse(flags, dx=0, dy=0):
    _send(INPUT(type=0, u=_INPUTUNION(mi=MOUSEINPUT(dx, dy, 0, flags, 0, None))))


def _move_abs(x, y):
    """Di chuột tuyệt đối bằng SendInput (game nhận được sự kiện di chuột thật)."""
    vx, vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    vw, vh = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
    ax = int((x - vx) * 65535 / max(1, vw - 1))
    ay = int((y - vy) * 65535 / max(1, vh - 1))
    _mouse(0x0001 | 0x8000 | 0x4000, ax, ay)  # MOVE | ABSOLUTE | VIRTUALDESK


def mouse_click(x, y):
    _move_abs(x - 3, y)
    time.sleep(0.04)
    _move_abs(x, y)
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.06)
    _mouse(0x0002)  # LEFTDOWN
    time.sleep(0.06)
    _mouse(0x0004)  # LEFTUP


# ---------------- Cửa sổ FiveM ----------------
def find_fivem_window():
    found = []

    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        t = buf.value.lower()
        if cls.value == "grcWindow" or "fivem" in t:
            r = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            if r.right - r.left > 300 and r.bottom - r.top > 200:
                found.append((cls.value == "grcWindow", hwnd))
        return True

    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows(proc(cb), 0)
    if not found:
        return None
    found.sort(reverse=True)
    return found[0][1]


def get_game_rect(hwnd):
    """Trả về (left, top, width, height) vùng client của game trên màn hình."""
    if hwnd and user32.IsWindow(hwnd):
        r = wintypes.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(r))
        pt = wintypes.POINT(0, 0)
        user32.ClientToScreen(hwnd, ctypes.byref(pt))
        if r.right > 300 and r.bottom > 200:
            return pt.x, pt.y, r.right, r.bottom
    # Không thấy cửa sổ: quét toàn bộ màn hình ảo (cả 2 màn hình)
    return (user32.GetSystemMetrics(76), user32.GetSystemMetrics(77),
            user32.GetSystemMetrics(78), user32.GetSystemMetrics(79))


def activate(hwnd):
    if not hwnd or user32.GetForegroundWindow() == hwnd:
        return
    fg = user32.GetForegroundWindow()
    a, b = kernel32.GetCurrentThreadId(), user32.GetWindowThreadProcessId(fg, None)
    user32.AttachThreadInput(a, b, True)
    user32.SetForegroundWindow(hwnd)
    user32.AttachThreadInput(a, b, False)
    time.sleep(0.05)


# ---------------- Nhận diện ----------------
def pink_mask(bgr):
    b = bgr[..., 0].astype(np.int16)
    g = bgr[..., 1].astype(np.int16)
    r = bgr[..., 2].astype(np.int16)
    # Màu hồng tím của UI: #FF66FF (255,102,255), cho phép lệch do nén ảnh / hover sáng hơn
    return (r > 170) & (b > 170) & (np.abs(r - b) < 45) & (r - g > 60)


def bar_mask(bgr):
    """Thanh năng lượng/tiến độ mảnh: hồng nhạt hơn, có gradient -> ngưỡng lỏng hơn."""
    b = bgr[..., 0].astype(np.int16)
    g = bgr[..., 1].astype(np.int16)
    r = bgr[..., 2].astype(np.int16)
    m = ((r > 150) & (b > 150) & (np.abs(r - b) < 60) & (r - g > 35)).astype(np.uint8)
    # nối các đoạn đứt theo chiều ngang
    return cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((1, 15), np.uint8))


def analyze_panel(bgr, min_h):
    """
    Phân tích vùng góc dưới phải. Trả về:
      ("start", (cx, cy))            nút Bắt đầu
      ("continue", (cx, cy))         nút Tập tiếp
      ("play", key, row_box)         ô Q/D đang sáng, row_box = (x1, y1, x2, y2) hàng nút
      ("none",)
    """
    m = pink_mask(bgr).astype(np.uint8)
    _, _, st, _ = cv2.connectedComponentsWithStats(m)
    big, thin = [], []
    for x, y, w, h, area in st[1:]:
        if h >= min_h and area >= 0.6 * w * h:
            big.append((x, y, w, h, w / h))
    _, _, st2, _ = cv2.connectedComponentsWithStats(bar_mask(bgr))
    for x, y, w, h, area in st2[1:]:
        if h <= max(4, min_h // 6) and w >= min_h * 3:
            thin.append((x, y, w, h))

    # 1. Bắt đầu: thanh hồng rất dài
    for x, y, w, h, asp in big:
        if asp >= 6.0:
            return ("start", (int(x + w // 2), int(y + h // 2)))
    # 2. Tập tiếp: nút hồng tỉ lệ ~4
    for x, y, w, h, asp in big:
        if 3.4 <= asp < 6.0:
            return ("continue", (int(x + w // 2), int(y + h // 2)))
    # 3. Ô Q / D sáng: tỉ lệ ~2.6, phía trên có thanh năng lượng mảnh
    for x, y, w, h, asp in big:
        if 1.8 <= asp < 3.4:
            bars = [t for t in thin if t[1] < y and y - t[1] < h * 2.5 and t[2] > w * 1.5]
            if not bars:
                continue
            bx, _, bw, _ = max(bars, key=lambda t: t[2])
            center = bx + bw / 2
            key = "q" if (x + w / 2) < center else "d"
            return ("play", key, (int(bx), int(y), int(bx + bw), int(y + h)))
    return ("none",)


def lit_side(bgr_row):
    """Trên hàng nút (đã cắt), trả về 'q' / 'd' / None."""
    m = pink_mask(bgr_row)
    half = m.shape[1] // 2
    lq = m[:, :half].mean()
    ld = m[:, half:].mean()
    if lq > 0.35 and lq > ld:
        return "q"
    if ld > 0.35 and ld > lq:
        return "d"
    return None


# ---------------- Phím nóng ----------------
def hotkeys():
    global running
    prev6 = prev8 = False
    while not stop_event.is_set():
        d6 = bool(user32.GetAsyncKeyState(VK_F6) & 0x8000)
        if d6 and not prev6:
            running = not running
            print("\n[+] ĐÃ BẬT tool đấm bốc" if running else "\n[-] ĐÃ DỪNG (F6 để chạy lại)")
        prev6 = d6
        d8 = bool(user32.GetAsyncKeyState(VK_F8) & 0x8000)
        if d8 and not prev8:
            debug_request.set()
        prev8 = d8
        if user32.GetAsyncKeyState(VK_END) & 0x8000:
            stop_event.set()
        time.sleep(0.01)


# ---------------- Main ----------------
def grab(sct, region):
    try:
        return np.array(sct.grab(region))[:, :, :3]
    except Exception:
        return None


def main():
    global running
    try:
        ctypes.windll.winmm.timeBeginPeriod(1)  # sleep chính xác 1ms
    except Exception:
        pass

    hwnd = find_fivem_window()
    print("=" * 55)
    print("  TOOL TẬP ĐẤM BỐC - F6 bật/dừng | F8 debug | END thoát")
    print("=" * 55)
    print(f"Quyền Admin: {'CÓ' if is_admin() else 'KHÔNG (game có thể chặn phím/chuột!)'}")
    if hwnd:
        print(f"[OK] Đã thấy cửa sổ FiveM, vùng game: {get_game_rect(hwnd)}")
    else:
        print(f"[!] Không thấy cửa sổ FiveM -> quét toàn bộ màn hình: {get_game_rect(None)}")
    print("Mở bảng BAO ĐẤM trong game rồi nhấn F6.")

    threading.Thread(target=hotkeys, daemon=True).start()

    row_box = None          # hàng nút Q/D (toạ độ trong vùng quét) - học được lần đầu
    last_press = {"q": 0.0, "d": 0.0}
    pressed_waiting = None  # phím vừa bấm, chờ ô tắt
    last_lit_time = 0.0
    last_full_scan = 0.0
    last_status = 0.0
    hits = 0
    rounds = 0
    was_running = False

    mss_factory = getattr(mss, "MSS", None) or mss.mss
    with mss_factory() as sct:
        while not stop_event.is_set():
            if not running:
                was_running = False
                time.sleep(0.03)
                continue
            if not was_running:
                was_running = True
                if not hwnd:
                    hwnd = find_fivem_window()
                activate(hwnd)

            gx, gy, gw, gh = get_game_rect(hwnd)
            area = {"left": gx, "top": gy, "width": gw, "height": gh}
            min_h = max(14, int(min(gh, 1440) * 0.025))

            if debug_request.is_set():
                debug_request.clear()
                img = grab(sct, area)
                if img is not None:
                    cv2.imwrite("dambot_debug.png", img)
                    print(f"\n[DEBUG] Đã lưu dambot_debug.png ({img.shape[1]}x{img.shape[0]})")

            now = time.time()

            # ---------- QUÉT NHANH hàng nút Q/D (mỗi ~1ms) ----------
            if row_box is not None and now - last_lit_time < 0.9:
                x1, y1, x2, y2 = row_box
                pad = max(2, (y2 - y1) // 5)
                reg = {"left": gx + x1, "top": gy + y1 + pad,
                       "width": x2 - x1, "height": max(2, (y2 - y1) - 2 * pad)}
                img = grab(sct, reg)
                side = lit_side(img) if img is not None else None

                if side is None:
                    pressed_waiting = None
                else:
                    last_lit_time = now
                    # bấm khi ô vừa sáng; nếu sáng mãi không tắt thì bấm lại sau 0.3s
                    if side != pressed_waiting or now - last_press[side] > 0.3:
                        key_tap(side)
                        last_press[side] = time.time()
                        pressed_waiting = side
                        hits += 1
                        print(f"\r[ĐẤM] Bấm {side.upper()}  | tổng: {hits}  | hiệp xong: {rounds}   ",
                              end="", flush=True)
                time.sleep(0.001)
                continue

            # ---------- QUÉT TOÀN MÀN HÌNH GAME (xác định đang ở màn nào) ----------
            if now - last_full_scan < 0.05:
                time.sleep(0.005)
                continue
            last_full_scan = now
            bgr = grab(sct, area)
            if bgr is None:
                if now - last_status > 2:
                    last_status = now
                    print("\n[!] Không chụp được màn hình (màn hình khoá / game chặn?)")
                continue
            res = analyze_panel(bgr, min_h)

            if now - last_status > 1.5 and res[0] == "none":
                last_status = now
                pink_px = int(pink_mask(bgr).sum())
                bright = int(bgr.mean())
                print(f"\r[QUÉT] Chưa thấy nút | điểm hồng: {pink_px} | độ sáng TB: {bright}"
                      f"{'  <- ẢNH ĐEN: chuyển game sang Borderless/Windowed!' if bright < 5 else ''}   ",
                      end="", flush=True)

            if res[0] == "start":
                cx, cy = res[1]
                print(f"\n[BẮT ĐẦU] Click nút Bắt đầu tại ({gx + cx}, {gy + cy})")
                mouse_click(gx + cx, gy + cy)
                last_lit_time = time.time()
                time.sleep(0.6)
            elif res[0] == "continue":
                rounds += 1
                cx, cy = res[1]
                print(f"\n[HẾT HIỆP {rounds}] Click Tập tiếp tại ({gx + cx}, {gy + cy})")
                mouse_click(gx + cx, gy + cy)
                pressed_waiting = None
                last_lit_time = time.time()
                time.sleep(0.6)
            elif res[0] == "play":
                key, box = res[1], res[2]
                if row_box is None:
                    print(f"\n[OK] Đã tìm thấy hàng nút Q/D: {box}")
                row_box = box
                last_lit_time = time.time()
                if pressed_waiting != key:
                    key_tap(key)
                    last_press[key] = time.time()
                    pressed_waiting = key
                    hits += 1
                    print(f"\r[ĐẤM] Bấm {key.upper()}  | tổng: {hits}  | hiệp xong: {rounds}   ",
                          end="", flush=True)
            else:
                # đang chờ (giữa 2 lần đấm): nếu đã biết hàng nút thì tiếp tục quét nhanh
                if row_box is not None:
                    last_lit_time = time.time() - 0.5

    print("\nĐã thoát.")


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


if __name__ == "__main__":
    import sys
    if not is_admin() and "--no-admin" not in sys.argv:
        # Tự chạy lại với quyền Admin (FiveM chạy quyền cao sẽ chặn phím/chuột từ tool thường)
        params = " ".join(f'"{a}"' for a in [os.path.abspath(__file__)] + sys.argv[1:])
        r = ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params,
                                                os.path.dirname(os.path.abspath(__file__)), 1)
        if r > 32:
            sys.exit(0)
        print("[!] Không xin được quyền Admin, chạy chế độ thường.")
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
    input("Nhấn Enter để đóng...")
