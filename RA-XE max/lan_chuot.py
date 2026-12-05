"""
========================================================================================
   TOOL AUTO LĂN CHUỘT XUỐNG THEO NHỊP (LĂN NHANH -> NGƯNG 0.5S -> LẶP LẠI | BẬT/TẮT: F3)
========================================================================================
Cơ chế hoạt động:
- Mỗi chu kỳ: Thực hiện 1 cú lăn chuột xuống thật nhanh và mạnh (mặc định 15 nấc lăn),
  sau đó NGƯNG ĐÚNG 0.5 GIÂY rồi mới lăn tiếp lần tới!
- Khi nhấn F3 tạm dừng sẽ ngắt ngay lập tức (không phải chờ hết 0.5s).

Phím nóng điều khiển:
- F3    : BẬT / TẮT auto lăn chuột xuống
- [ / ] : Giảm / Tăng số nấc trong mỗi lần lăn (mặc định 15 nấc/lần)
- - / = : Giảm / Tăng thời gian nghỉ giữa 2 lần lăn (mặc định 0.50s)
- END   : Thoát hoàn toàn chương trình
========================================================================================
"""

import ctypes
import os
import sys
import threading
import time

user32 = ctypes.windll.user32

# Mã phím nóng
VK_F3 = 0x72        # Bật / Tắt lăn chuột
VK_OEM_4 = 0xDB     # Phím '[' giảm độ mạnh mỗi lần lăn
VK_OEM_6 = 0xDD     # Phím ']' tăng độ mạnh mỗi lần lăn
VK_OEM_MINUS = 0xBD # Phím '-' giảm thời gian ngưng
VK_OEM_PLUS = 0xBB  # Phím '=' tăng thời gian ngưng
VK_END = 0x23       # Thoát tool

MOUSEEVENTF_WHEEL = 0x0800
WHEEL_DOWN_ONE = (-120) & 0xFFFFFFFF  # -120 = 1 nấc lăn chuột xuống chuẩn Windows

# Cấu hình mặc định:
notches_per_roll = 15       # Số nấc lăn xuống cực nhanh trong 1 lần lăn
pause_between_rolls = 0.50  # Ngưng 0.5 giây sau mỗi lần lăn rồi mới lăn tiếp

running = False
stop_event = threading.Event()

# ---------------- CẤU TRÚC WIN32 SENDINPUT CHUẨN 64-BIT (40 BYTES) ----------------
PUL = ctypes.POINTER(ctypes.c_ulong)


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", PUL),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", PUL),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("u", _INPUTUNION)]


def _make_wheel_batch(count: int):
    arr_type = INPUT * count
    batch = arr_type()
    for i in range(count):
        batch[i].type = 0  # INPUT_MOUSE
        batch[i].u.mi = MOUSEINPUT(0, 0, WHEEL_DOWN_ONE, MOUSEEVENTF_WHEEL, 0, None)
    return batch


def smart_sleep(duration: float) -> bool:
    """Ngưng đúng thời gian quy định nhưng ngắt ngay tức thì nếu bấm F3 tắt."""
    end_t = time.perf_counter() + duration
    while running and not stop_event.is_set():
        rem = end_t - time.perf_counter()
        if rem <= 0:
            return True
        time.sleep(min(0.010, rem))
    return False


def do_fast_roll_down(total_notches: int):
    """Thực hiện 1 lần lăn chuột xuống thật nhanh (chia làm các xung 1ms để mọi game/UI đều ăn đủ)."""
    input_size = ctypes.sizeof(INPUT)
    remaining = max(1, total_notches)
    chunk = 5
    while remaining > 0 and running and not stop_event.is_set():
        n = min(chunk, remaining)
        batch = _make_wheel_batch(n)
        user32.SendInput(n, batch, input_size)
        remaining -= n
        if remaining > 0:
            time.sleep(0.002)


def hotkey_listener():
    global running, notches_per_roll, pause_between_rolls
    prev_f3 = prev_l = prev_r = prev_minus = prev_plus = False

    while not stop_event.is_set():
        d3 = bool(user32.GetAsyncKeyState(VK_F3) & 0x8000)
        if d3 and not prev_f3:
            running = not running
            if running:
                print(
                    f"\n[+] ĐÃ BẬT: Lăn nhanh {notches_per_roll} nấc -> Ngưng {pause_between_rolls:.2f}s (Nhấn F3 để dừng)"
                )
            else:
                print("\n[-] ĐÃ DỪNG lăn chuột (Nhấn F3 để bật lại)")
        prev_f3 = d3

        dl = bool(user32.GetAsyncKeyState(VK_OEM_4) & 0x8000)
        if dl and not prev_l:
            notches_per_roll = max(1, notches_per_roll - 3)
            print(f"\n[-] Số nấc mỗi lần lăn: {notches_per_roll} nấc")
        prev_l = dl

        dr = bool(user32.GetAsyncKeyState(VK_OEM_6) & 0x8000)
        if dr and not prev_r:
            notches_per_roll = min(100, notches_per_roll + 3)
            print(f"\n[+] Số nấc mỗi lần lăn: {notches_per_roll} nấc")
        prev_r = dr

        dm = bool(user32.GetAsyncKeyState(VK_OEM_MINUS) & 0x8000)
        if dm and not prev_minus:
            pause_between_rolls = max(0.05, round(pause_between_rolls - 0.05, 2))
            print(f"\n[-] Thời gian ngưng giữa 2 lần lăn: {pause_between_rolls:.2f}s")
        prev_minus = dm

        dp = bool(user32.GetAsyncKeyState(VK_OEM_PLUS) & 0x8000)
        if dp and not prev_plus:
            pause_between_rolls = min(5.00, round(pause_between_rolls + 0.05, 2))
            print(f"\n[+] Thời gian ngưng giữa 2 lần lăn: {pause_between_rolls:.2f}s")
        prev_plus = dp

        if bool(user32.GetAsyncKeyState(VK_END) & 0x8000):
            running = False
            print("\n[!] Đang đóng tool lăn chuột...")
            stop_event.set()
            break

        time.sleep(0.012)


def main():
    try:
        ctypes.windll.winmm.timeBeginPeriod(1)
    except Exception:
        pass

    print("=" * 64)
    print("   AUTO LĂN CHUỘT XUỐNG (LĂN NHANH -> NGƯNG 0.5S | BẬT/TẮT: F3)")
    print("=" * 64)
    print(f"-> Quyền Administrator : {'CÓ (Tối ưu)' if is_admin() else 'KHÔNG (Nên chạy Admin)'}")
    print(f"-> Mỗi lần lăn         : {notches_per_roll} nấc siêu tốc (Phím [ / ] để giảm/tăng)")
    print(f"-> Thời gian ngưng     : {pause_between_rolls:.2f} giây (Phím - / = để giảm/tăng)")
    print("-> Phím F3             : BẬT / TẮT lăn chuột")
    print("-> Phím END            : Thoát hoàn toàn chương trình\n")
    print("Đặt con trỏ chuột vào vùng cần lăn rồi nhấn F3!\n")

    threading.Thread(target=hotkey_listener, daemon=True).start()

    roll_count = 0
    while not stop_event.is_set():
        if not running:
            time.sleep(0.02)
            continue

        # 1. Thực hiện 1 cú lăn chuột xuống thật nhanh
        do_fast_roll_down(notches_per_roll)
        roll_count += 1
        print(
            f"\r -> [Lần #{roll_count}] Đã lăn {notches_per_roll} nấc | Đang ngưng {pause_between_rolls:.2f}s...   ",
            end="",
            flush=True,
        )

        # 2. Ngưng đúng 0.5s trước khi lăn lần kế tiếp
        smart_sleep(pause_between_rolls)

    print("\nĐã thoát chương trình.")


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


if __name__ == "__main__":
    if not is_admin() and "--no-admin" not in sys.argv:
        params = " ".join(f'"{a}"' for a in [os.path.abspath(__file__)] + sys.argv[1:])
        r = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, params, os.path.dirname(os.path.abspath(__file__)), 1
        )
        if r > 32:
            sys.exit(0)
        print("[!] Không nâng được quyền Admin, tiếp tục chạy ở chế độ thường.")
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
    input("Nhấn Enter để đóng...")
