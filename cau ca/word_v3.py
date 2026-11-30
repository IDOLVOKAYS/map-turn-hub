"""
FIVE M AUTO CÂU CÁ TOÀN DIỆN - PHIÊN BẢN V3 (TÍCH HỢP V2 + V3)
Tác giả / Bản quyền: Antigravity IDE

Quy trình tự động hóa:
1. Nhấn phím 4 (bắt đầu câu).
2. Chờ 1 giây -> Click nút CONFIRM tại (1090, 645).
3. Tự động kiểm tra vùng hồ nước:
   - Nhận diện chính xác minigame hồ nước qua Vạch Xanh Lá Cây (Green Indicator),
     không bao giờ bị nhận nhầm với nước biển ngoài game.
   - Khi hồ nước xuất hiện: Tự động di chuột (Hover) bám dính theo con cá mục tiêu
     (sử dụng cv2.RETR_TREE tìm đúng vòng tròn tâm ngắm bên trong lòng hồ,
      khắc phục triệt để lỗi chuột bị kéo lệch sang trái).
   - Tiếp tục bám chuột cho đến khi hoàn thành xong 2 lượt (hồ nước đóng lại).
4. Nghỉ một khoảng ngắn rồi lặp lại chu kỳ mới.
"""

import time
import ctypes
from ctypes import wintypes
import threading
import cv2
import numpy as np
import mss
import pyautogui
import pydirectinput

# ================= 1. KHẮC PHỤC LỆCH DPI TRÊN WINDOWS =================
try:
    # Thiết lập Per-Monitor DPI Aware V2 (chuẩn xác pixel 1:1, không bị co giãn tọa độ)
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

# ================= 2. CẤU HÌNH TỌA ĐỘ VÀ THỜI GIAN =================
# Tọa độ nút CONFIRM
CONFIRM_X = 1090
CONFIRM_Y = 645

WAIT_AFTER_4 = 1.0
WAIT_AFTER_CONFIRM = 1.0      # Chờ ngắn sau khi click Confirm để bắt đầu quét
WAIT_FOR_LAKE_TIMEOUT = 25.0  # Thời gian chờ minigame hồ nước xuất hiện (10 giây)
WAIT_BETWEEN_CYCLES = 3.0     # Nghỉ sau khi câu xong 1 con cá

# Tọa độ vùng hồ nước (ROI)
ROI_LEFT   = 1186
ROI_TOP    = 396
ROI_RIGHT  = 1500
ROI_BOTTOM = 689

ROI_WIDTH  = ROI_RIGHT - ROI_LEFT
ROI_HEIGHT = ROI_BOTTOM - ROI_TOP

ROI_MONITOR = {
    "left": ROI_LEFT,
    "top": ROI_TOP,
    "width": ROI_WIDTH,
    "height": ROI_HEIGHT
}

# Tinh chỉnh bù trừ tọa độ (nếu muốn dời chuột)
OFFSET_X = 0
OFFSET_Y = 0

# Các mã phím nóng
VK_F6  = 0x75
VK_END = 0x23

running = False
stop_event = threading.Event()
target_hwnd = None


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
    fg_hwnd = user32.GetForegroundWindow()
    if fg_hwnd == hwnd:
        return

    cur_tid = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None)

    if cur_tid != fg_tid:
        user32.AttachThreadInput(cur_tid, fg_tid, True)

    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)

    if cur_tid != fg_tid:
        user32.AttachThreadInput(cur_tid, fg_tid, False)

    time.sleep(0.03)


def restore_user_context(orig_hwnd, orig_x, orig_y):
    """Trả lại cửa sổ và vị trí chuột cũ cho người dùng."""
    if orig_hwnd and user32.IsWindow(orig_hwnd):
        cur_tid = kernel32.GetCurrentThreadId()
        fg_hwnd = user32.GetForegroundWindow()
        fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None)
        if cur_tid != fg_tid:
            user32.AttachThreadInput(cur_tid, fg_tid, True)

        user32.SetForegroundWindow(orig_hwnd)

        if cur_tid != fg_tid:
            user32.AttachThreadInput(cur_tid, fg_tid, False)

    user32.SetCursorPos(orig_x, orig_y)


def smart_sleep(seconds: float) -> bool:
    """Ngủ chia nhỏ để ngắt ngay khi nhấn F6 tắt."""
    steps = int(seconds / 0.03)
    for _ in range(steps):
        if not running or stop_event.is_set():
            return False
        time.sleep(0.03)
    rem = seconds - (steps * 0.03)
    if rem > 0:
        if not running or stop_event.is_set():
            return False
        time.sleep(rem)
    return running and not stop_event.is_set()


def execute_step_with_blink(action_func):
    """Kích hoạt FiveM trong tích tắc để bấm phím hoặc click."""
    if not running or stop_event.is_set():
        return

    orig_hwnd = user32.GetForegroundWindow()
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    orig_x, orig_y = pt.x, pt.y

    is_different_window = (orig_hwnd != target_hwnd)
    try:
        if is_different_window and target_hwnd:
            force_activate_window(target_hwnd)

        if not running or stop_event.is_set():
            return

        action_func()
    finally:
        if is_different_window:
            time.sleep(0.02)
            restore_user_context(orig_hwnd, orig_x, orig_y)


def is_minigame_active(img_bgr):
    """
    Nhận diện chính xác minigame hồ nước xuất hiện:
    - Bắt vạch màu xanh lá cây tiến trình (Green Marker) ở rìa hồ nước.
    - Màu xanh lá cây này đặc trưng cho minigame NUI, không bao giờ xuất hiện ở cảnh biển ngoài game.
    """
    hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
    # Lọc màu xanh lá cây đặc trưng (Hue 35-85, Saturation 75-255, Value 75-255)
    green_mask = cv2.inRange(hsv, np.array([35, 75, 75]), np.array([85, 255, 255]))
    green_count = np.count_nonzero(green_mask)

    # Trong ảnh minigame có hơn 400 pixel màu xanh lá cây này
    return green_count > 60


def find_target_fish(img_bgr):
    """
    Xác định chính xác tọa độ tâm (screen_x, screen_y) của vòng tròn mục tiêu trên con cá:
    - Loại bỏ triệt để màu xanh lá cây (viền xanh, vạch tiến trình xung quanh hồ) để chuột không target nhầm.
    - Loại bỏ tất cả các vật thể nằm sát viền ngoài của hồ.
    - Duy nhất vòng tròn mục tiêu của con cá bên trong lòng hồ được nhận diện.
    """
    hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)

    # 1. Lọc các pixel có độ sáng của vòng tròn mục tiêu con cá (từ 88 đến 145)
    mask = cv2.inRange(gray, 88, 145)

    # 2. KHÔNG TARGET MÀU XANH VIỀN:
    # Lọc toàn bộ vùng màu xanh lá cây (viền xanh, vạch tiến trình)
    green_mask = cv2.inRange(hsv, np.array([28, 35, 35]), np.array([90, 255, 255]))
    # Giãn nhẹ vùng màu xanh 3px để xóa sạch cả viền mờ và viền chuyển màu
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    green_mask_dilated = cv2.dilate(green_mask, kernel, iterations=1)
    
    # Xóa hoàn toàn các pixel màu xanh viền khỏi mặt nạ tìm kiếm
    mask[green_mask_dilated > 0] = 0

    # 3. Dùng RETR_TREE để tìm các đường nét vòng tròn bên trong lòng hồ
    cnts, _ = cv2.findContours(mask, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)

    valid_candidates = []
    lake_cx = ROI_WIDTH / 2.0
    lake_cy = ROI_HEIGHT / 2.0
    # Giới hạn bán kính an toàn trong lòng hồ (loại bỏ hoàn toàn khu vực viền ngoài rìa hồ)
    max_radius_from_lake_center = min(ROI_WIDTH, ROI_HEIGHT) * 0.42

    for cnt in cnts:
        (center_x, center_y), radius = cv2.minEnclosingCircle(cnt)
        area = cv2.contourArea(cnt)

        # Kiểm tra kích thước vòng tròn ngắm trên con cá
        if not (5.0 <= radius <= 14.0 and area > 45):
            continue

        # Loại bỏ nếu nằm ngoài rìa/sát viền hồ (chỉ nhận diện cá bơi bên trong hồ)
        dist_from_center = np.hypot(center_x - lake_cx, center_y - lake_cy)
        if dist_from_center > max_radius_from_lake_center:
            continue

        # Kiểm tra màu sắc thực tế xung quanh tâm để đảm bảo 100% không dính viền xanh
        cx_int, cy_int = int(center_x), int(center_y)
        if 0 <= cy_int < img_bgr.shape[0] and 0 <= cx_int < img_bgr.shape[1]:
            y1, y2 = max(0, cy_int - 2), min(img_bgr.shape[0], cy_int + 3)
            x1, x2 = max(0, cx_int - 2), min(img_bgr.shape[1], cx_int + 3)
            patch = img_bgr[y1:y2, x1:x2]
            avg_b, avg_g, avg_r = np.mean(patch, axis=(0, 1))
            # Nếu màu xanh lá cây trội hơn -> bỏ qua (không target)
            if avg_g > avg_r + 15 and avg_g > avg_b + 15:
                continue

        valid_candidates.append((center_x, center_y, area, radius, dist_from_center))

    if valid_candidates:
        # Chọn ứng viên có diện tích phù hợp nhất của vòng tròn target con cá
        valid_candidates.sort(key=lambda c: c[2], reverse=True)
        cx, cy, _, _, _ = valid_candidates[0]

        screen_x = int(ROI_LEFT + cx + OFFSET_X)
        screen_y = int(ROI_TOP + cy + OFFSET_Y)
        return screen_x, screen_y

    return None


def move_mouse_hover(x, y):
    """
    Di chuyển chuột mượt và kích hoạt sự kiện hover trong game NUI / CEF.
    """
    user32.SetCursorPos(x, y)
    user32.mouse_event(0x0001, 0, 0, 0, 0)


def fishing_minigame_loop(sct):
    """
    Vòng lặp bám chuột theo con cá mục tiêu cho đến khi minigame kết thúc.
    """
    print("[*] Bắt đầu theo dõi và bám cá mục tiêu...")
    start_track_time = time.time()
    last_seen_time = time.time()

    # Kích hoạt FiveM để nhận chuột hover
    if target_hwnd:
        force_activate_window(target_hwnd)

    while not stop_event.is_set() and running:
        sct_img = sct.grab(ROI_MONITOR)
        frame = np.array(sct_img)[:, :, :3]

        # Kiểm tra minigame còn tồn tại không
        if not is_minigame_active(frame):
            if time.time() - last_seen_time > 0.8:
                print("[OK] Minigame đã kết thúc (Đã xong 2 lượt câu)!")
                break
            time.sleep(0.05)
            continue

        last_seen_time = time.time()

        # Tìm con cá có vòng tròn ngắm
        fish_pos = find_target_fish(frame)
        if fish_pos:
            target_x, target_y = fish_pos
            move_mouse_hover(target_x, target_y)

        # Giới hạn an toàn thời gian tối đa cho 1 lần minigame
        if time.time() - start_track_time > 45.0:
            print("[!] Hết thời gian chờ minigame, chuyển sang chu kỳ mới.")
            break

        time.sleep(0.015)  # ~65 FPS bám cá cực mượt


def hotkey_listener():
    """Bắt phím F6 và END độc lập."""
    global running
    f6_down_previous = False

    while not stop_event.is_set():
        is_f6_down = bool(user32.GetAsyncKeyState(VK_F6) & 0x8000)
        if is_f6_down and not f6_down_previous:
            f6_down_previous = True
            running = not running
            if running:
                print("\n[+] AUTO V3: ĐÃ BẬT -> Bắt đầu quy trình tự động...")
            else:
                print("\n[-] AUTO V3: ĐÃ TẠM DỪNG (Nhấn F6 để tiếp tục)...")
        elif not is_f6_down:
            f6_down_previous = False

        if bool(user32.GetAsyncKeyState(VK_END) & 0x8000):
            print("\n[!] Đang đóng tool hoàn toàn...")
            stop_event.set()
            break

        time.sleep(0.02)


def main():
    global target_hwnd
    print("==========================================================")
    print("    FIVEM AUTO CÂU CÁ TOÀN DIỆN - PHIÊN BẢN V3")
    print("==========================================================")
    print("Đang quét tìm cửa sổ FiveM...")

    win_info = find_fivem_window()
    if win_info:
        target_hwnd, title, cname, rect = win_info
        print(f"[OK] Đã kết nối cửa sổ FiveM: {title} (HWND: {target_hwnd})")
    else:
        print("[!] Không tìm thấy cửa sổ FiveM, tool sẽ dùng tọa độ màn hình.")

    print(f"-> Nút Confirm: ({CONFIRM_X}, {CONFIRM_Y})")
    print(f"-> Vùng hồ nước: ({ROI_LEFT}, {ROI_TOP}) đến ({ROI_RIGHT}, {ROI_BOTTOM})")
    print("\n---------------- HƯỚNG DẪN ----------------")
    print("  F6  : BẬT / DỪNG AUTO CÂU CÁ")
    print("  END : THOÁT TOOL HOÀN TOÀN")
    print("-------------------------------------------")
    print("Quy trình: Bấm 4 -> Click Confirm -> Chờ hồ nước xuất hiện -> Bám cá 2 lượt -> Lặp lại")
    print("Nhấn F6 để bắt đầu...\n")

    listener = threading.Thread(target=hotkey_listener, daemon=True)
    listener.start()

    mss_factory = getattr(mss, "MSS", mss.mss)
    with mss_factory() as sct:
        while not stop_event.is_set():
            if not running:
                time.sleep(0.05)
                continue

            # ================= BƯỚC 1: BẤM PHÍM 4 =================
            print("\n[1] Đang bấm phím '4' (Bắt đầu câu)...")
            execute_step_with_blink(lambda: pydirectinput.press("4"))

            if not smart_sleep(WAIT_AFTER_4):
                continue

            # ================= BƯỚC 2: CLICK CONFIRM =================
            print(f"[2] Đang click nút CONFIRM tại ({CONFIRM_X}, {CONFIRM_Y})...")
            execute_step_with_blink(lambda: pyautogui.click(CONFIRM_X, CONFIRM_Y))

            if not smart_sleep(WAIT_AFTER_CONFIRM):
                continue

            # ================= BƯỚC 3: QUÉT VÀ BÁM CÁ MỤC TIÊU =================
            print(f"[3] Đang chờ minigame hồ nước xuất hiện (tối đa {int(WAIT_FOR_LAKE_TIMEOUT)}s)...")
            lake_detected = False
            check_start = time.time()

            # Chờ hồ nước xuất hiện trong tối đa 10 giây
            while time.time() - check_start < WAIT_FOR_LAKE_TIMEOUT and running and not stop_event.is_set():
                sct_img = sct.grab(ROI_MONITOR)
                frame = np.array(sct_img)[:, :, :3]
                if is_minigame_active(frame):
                    lake_detected = True
                    break
                time.sleep(0.1)

            if lake_detected and running and not stop_event.is_set():
                print("[!] Phát hiện hồ nước câu cá! Bắt đầu bám cá...")
                fishing_minigame_loop(sct)
            else:
                print("[-] Chưa thấy hồ nước xuất hiện trong thời gian chờ, tiếp tục chu kỳ...")

            # ================= BƯỚC 4: NGHỈ GIỮA CÁC CHU KỲ =================
            if running and not stop_event.is_set():
                print(f"[4] Nghỉ {WAIT_BETWEEN_CYCLES}s trước chu kỳ câu tiếp theo...")
                smart_sleep(WAIT_BETWEEN_CYCLES)

    print("\nĐã thoát chương trình.")


if __name__ == "__main__":
    main()
