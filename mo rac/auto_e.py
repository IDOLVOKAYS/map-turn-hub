"""
FIVEM AUTO NHẤN PHÍM E - CHU KỲ 5 GIÂY
Tác giả / Bản quyền: Antigravity IDE

Chức năng:
- Tự động bấm phím E dứt khoát mỗi 5 giây 1 lần.
- Chuẩn DirectInput của FiveM (không bao giờ hụt phím hay văng phím).
- Có đếm ngược thời gian thực trên màn hình console.

Phím nóng:
- F6  : BẬT / TẮT (TẠM DỪNG) AUTO
- END : THOÁT TOOL HOÀN TOÀN
"""

import time
import ctypes
from ctypes import wintypes
import threading
import pydirectinput
import pyautogui

# ================= 1. KHẮC PHỤC LỆCH DPI TRÊN WINDOWS =================
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

pydirectinput.FAILSAFE = False
pyautogui.FAILSAFE = False

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

# ================= 2. CẤU HÌNH THỜI GIAN =================
INTERVAL_SECONDS = 5.0      # Khoảng cách giữa mỗi lần nhấn (5 giây)
KEY_HOLD_TIME = 0.15        # Thời gian giữ phím E dứt khoát (giây)

VK_F6  = 0x75
VK_END = 0x23

running = False
stop_event = threading.Event()
target_hwnd = None


# ================= 3. QUẢN LÝ CỬA SỔ VÀ BẤM PHÍM DIRECTINPUT =================
def find_fivem_window():
    """Tìm Handle của cửa sổ FiveM đang mở."""
    found_windows = []

    def enum_cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True

        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True

        buff = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buff, length + 1)
        title = buff.value

        cname_buff = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cname_buff, 256)
        cname = cname_buff.value

        lower_title = title.lower()
        if "fivem" in lower_title or "gta" in lower_title or cname == "grcWindow":
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            width = rect.right - rect.left
            height = rect.bottom - rect.top
            if width > 300 and height > 200:
                found_windows.append((hwnd, title, cname, rect))
        return True

    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows(WNDENUMPROC(enum_cb), 0)

    if not found_windows:
        return None

    for win in found_windows:
        if win[2] == "grcWindow":
            return win

    found_windows.sort(key=lambda w: (w[3].right - w[3].left) * (w[3].bottom - w[3].top), reverse=True)
    return found_windows[0]


def force_activate_window(hwnd):
    """Kích hoạt cửa sổ FiveM an toàn."""
    if not hwnd:
        return
    fg_hwnd = user32.GetForegroundWindow()
    if fg_hwnd == hwnd:
        return

    cur_tid = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None)

    if cur_tid != fg_tid:
        user32.AttachThreadInput(cur_tid, fg_tid, True)

    user32.ShowWindow(hwnd, 9)
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)

    if cur_tid != fg_tid:
        user32.AttachThreadInput(cur_tid, fg_tid, False)

    time.sleep(0.03)


def press_e_direct():
    """Bấm phím E dứt khoát chuẩn DirectInput."""
    if target_hwnd:
        force_activate_window(target_hwnd)
    pydirectinput.keyDown("e")
    time.sleep(KEY_HOLD_TIME)
    pydirectinput.keyUp("e")


# ================= 4. QUẢN LÝ PHÍM NÓNG =================
def hotkey_listener():
    """Bắt phím F6 và END độc lập."""
    global running
    f6_prev = False

    while not stop_event.is_set():
        f6_down = bool(user32.GetAsyncKeyState(VK_F6) & 0x8000)
        if f6_down and not f6_prev:
            f6_prev = True
            running = not running
            if running:
                print("\n" + "="*50)
                print("[+] AUTO NHẤN PHÍM E: ĐÃ BẬT -> Nhấn E mỗi 5s 1 lần...")
                print("="*50)
            else:
                print("\n" + "-"*50)
                print("[-] AUTO NHẤN PHÍM E: ĐÃ TẮT (TẠM DỪNG)")
                print("-"*50)
                try:
                    pydirectinput.keyUp("e")
                except Exception:
                    pass
        elif not f6_down:
            f6_prev = False

        if bool(user32.GetAsyncKeyState(VK_END) & 0x8000):
            print("\n[!] Đang đóng tool hoàn toàn...")
            try:
                pydirectinput.keyUp("e")
            except Exception:
                pass
            stop_event.set()
            break

        time.sleep(0.02)


# ================= 5. CHƯƠNG TRÌNH CHÍNH =================
def main():
    global target_hwnd
    print("==========================================================")
    print("       FIVEM AUTO NHẤN PHÍM E - CHU KỲ 5 GIÂY")
    print("==========================================================")
    print("Đang quét tìm cửa sổ FiveM...")

    win_info = find_fivem_window()
    if win_info:
        target_hwnd, title, cname, rect = win_info
        print(f"[OK] Đã kết nối cửa sổ FiveM: {title} (HWND: {target_hwnd})")
    else:
        print("[!] Không tìm thấy cửa sổ FiveM, tool sẽ dùng màn hình chính.")

    print(f"-> Chu kỳ: Nhấn phím 'E' mỗi {INTERVAL_SECONDS}s một lần")
    print("\n---------------- HƯỚNG DẪN SỬ DỤNG ----------------")
    print("  F6  : BẬT / TẮT (TẠM DỪNG) AUTO")
    print("  END : THOÁT TOOL HOÀN TOÀN")
    print("---------------------------------------------------\n")
    print("Nhấn F6 trong game để bắt đầu...\n")

    listener = threading.Thread(target=hotkey_listener, daemon=True)
    listener.start()

    press_count = 0

    while not stop_event.is_set():
        if not running:
            time.sleep(0.05)
            continue

        # 1. Bấm phím E
        press_count += 1
        press_e_direct()
        print(f"\n[LẦN {press_count}] -> ĐÃ BẤM PHÍM 'E'!")

        # 2. Đếm ngược 5 giây đến lần bấm tiếp theo
        start_time = time.time()
        while time.time() - start_time < INTERVAL_SECONDS:
            if not running or stop_event.is_set():
                break
            remain = max(0.0, INTERVAL_SECONDS - (time.time() - start_time))
            bar_len = min(20, int(((INTERVAL_SECONDS - remain) / INTERVAL_SECONDS) * 20))
            bar_str = "#" * bar_len + "-" * (20 - bar_len)
            print(f"\r -> [{bar_str}] Chờ {remain:3.1f}s tới lần bấm tiếp theo...", end="", flush=True)
            time.sleep(0.1)

    try:
        pydirectinput.keyUp("e")
    except Exception:
        pass
    print("\nĐã thoát chương trình.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        import traceback
        print("\n[!] LỖI NGOẠI LỆ:")
        traceback.print_exc()
        input("\nNhấn Enter để đóng cửa sổ...")
