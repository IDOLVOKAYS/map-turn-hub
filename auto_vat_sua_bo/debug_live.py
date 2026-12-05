"""
Debug tool - chạy khi đang ở màn hình minigame trong game.
Nhấn F5 để chụp + phân tích ngay. Nhấn F6 để thoát.
Kết quả lưu vào debug_output/ để kiểm tra.
"""
import os, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import cv2
import mss
import numpy as np
import keyboard
from app import detect_minigame, get_game_monitor, load_config

OUT_DIR = Path(__file__).parent / "debug_output"
OUT_DIR.mkdir(exist_ok=True)

def grab_game_screen():
    cfg = load_config()
    with mss.MSS() as sct:
        mon = get_game_monitor(sct, cfg)
        mg_region = cfg.get("minigame_region")
        full = np.array(sct.grab(mon))[:, :, :3]
        crop = np.array(sct.grab(mg_region))[:, :, :3] if mg_region else None
        return full, crop, mon, mg_region

def draw_debug(bgr, cx, cy, R, arc_cx, arc_half, needle, key):
    out = bgr.copy()
    # Outer circle
    cv2.circle(out, (int(cx), int(cy)), int(R), (0, 255, 0), 2)
    # Arc zone (magenta sector)
    for a in np.arange(arc_cx - arc_half, arc_cx + arc_half, 2):
        ax = int(cx + R * np.cos(np.radians(a)))
        ay = int(cy + R * np.sin(np.radians(a)))
        cv2.circle(out, (ax, ay), 3, (255, 0, 255), -1)
    # Needle direction
    nx = int(cx + R * 0.85 * np.cos(np.radians(needle)))
    ny = int(cy + R * 0.85 * np.sin(np.radians(needle)))
    cv2.line(out, (int(cx), int(cy)), (nx, ny), (0, 255, 255), 2)
    # Center cross
    cv2.drawMarker(out, (int(cx), int(cy)), (255, 255, 0), cv2.MARKER_CROSS, 20, 2)
    # Text
    cv2.putText(out, f"Key={key} Needle={needle:.0f} Arc={arc_cx:.0f}+-{arc_half:.0f}",
                (int(cx)-120, int(cy)+int(R)+30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0,255,0), 2)
    nd = abs((needle - arc_cx + 180) % 360 - 180)
    in_arc = nd <= arc_half
    status = "IN ARC -> PRESS!" if in_arc else f"not in arc (dist={nd:.0f})"
    color = (0,255,0) if in_arc else (0,0,255)
    cv2.putText(out, status, (int(cx)-120, int(cy)+int(R)+60), cv2.FONT_HERSHEY_SIMPLEX, 0.8, color, 2)
    return out

def save_raw_analysis(bgr, idx):
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)

    # Save raw screenshot
    cv2.imwrite(str(OUT_DIR / f"shot_{idx:03d}.jpg"), bgr)

    # Magenta mask
    magenta = (
        (hsv[:,:,0] >= 150)
        & (hsv[:,:,1] >= 45)
        & (hsv[:,:,2] >= 120)
    ).astype(np.uint8) * 255
    cv2.imwrite(str(OUT_DIR / f"magenta_{idx:03d}.png"), magenta)

    # HoughCircles result
    blurred = cv2.GaussianBlur(gray, (5,5), 1)
    circles = cv2.HoughCircles(blurred, cv2.HOUGH_GRADIENT, dp=1, minDist=40,
                                param1=80, param2=22, minRadius=35, maxRadius=130)
    hough_img = bgr.copy()
    if circles is not None:
        for c in circles[0]:
            cv2.circle(hough_img, (int(c[0]), int(c[1])), int(c[2]), (0,255,0), 2)
            cv2.circle(hough_img, (int(c[0]), int(c[1])), 3, (0,0,255), -1)
            # dark check
            rcx, rcy, rR = float(c[0]), float(c[1]), float(c[2])
            rc_d = max(8, int(rR * 0.30))
            med = float(np.median(gray[max(0,int(rcy-rc_d)):int(rcy+rc_d)+1,
                                        max(0,int(rcx-rc_d)):int(rcx+rc_d)+1]))
            cv2.putText(hough_img, f"dark={med:.0f}", (int(c[0]), int(c[1])-int(c[2])-5),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0,255,255), 1)
    else:
        cv2.putText(hough_img, "NO CIRCLES FOUND", (50, 50),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0,0,255), 3)
    cv2.imwrite(str(OUT_DIR / f"hough_{idx:03d}.jpg"), hough_img)
    return circles

shot_idx = 0

def on_f5():
    global shot_idx
    shot_idx += 1
    print(f"\n[F5] Chụp màn hình #{shot_idx}...")
    full, crop, mon, mg_region = grab_game_screen()
    print(f"  Game monitor: {mon} | shape={full.shape}")
    if mg_region:
        print(f"  minigame_region: {mg_region}")

    target = crop if crop is not None else full
    result = detect_minigame(target)
    print(f"  detect_minigame() -> {result}")

    cv2.imwrite(str(OUT_DIR / f"shot_{shot_idx:03d}.jpg"), target)
    hsv = cv2.cvtColor(target, cv2.COLOR_BGR2HSV)
    H, S, V = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    arc_vis = (
        ((((H >= 145) | (H <= 6)) & (S >= 45)) | ((H >= 42) & (H <= 95) & (S >= 85)))
        & (V >= 120)
    ).astype(np.uint8) * 255
    cv2.imwrite(str(OUT_DIR / f"arc_mask_{shot_idx:03d}.png"), arc_vis)

    if result:
        dbg = draw_debug(
            target, result["cx"], result["cy"], result["R"],
            result["arc_cx"], result["arc_half"], result["needle"], result["key"] or "?"
        )
        cv2.imwrite(str(OUT_DIR / f"debug_{shot_idx:03d}.jpg"), dbg)
        print(f"  OK! Đã lưu debug_output/debug_{shot_idx:03d}.jpg (color={result.get('color')})")
    else:
        print("  Trả None - xem debug_output/shot_xxx.jpg và arc_mask_xxx.png")

def _get_circle(gray):
    blurred = cv2.GaussianBlur(gray, (5,5), 1)
    circles = cv2.HoughCircles(blurred, cv2.HOUGH_GRADIENT, dp=1, minDist=40,
                                param1=80, param2=22, minRadius=35, maxRadius=130)
    if circles is None:
        return 0,0,1
    best = None; best_dark = 999
    for c in circles[0]:
        cx_, cy_, R_ = float(c[0]), float(c[1]), float(c[2])
        rc_d = max(8, int(R_*0.3))
        med = float(np.median(gray[max(0,int(cy_-rc_d)):int(cy_+rc_d)+1,
                                    max(0,int(cx_-rc_d)):int(cx_+rc_d)+1]))
        if med < best_dark:
            best_dark, best = med, (cx_, cy_, R_)
    return best if best else (0,0,1)

print("=" * 55)
print("  DEBUG TOOL - AUTO VẮT SỮA BÒ")
print("=" * 55)
print("  F5  = Chụp màn hình & phân tích ngay")
print("  F6  = Thoát")
print(f"  Output: {OUT_DIR}")
print("  Hãy vào game, đứng gần bò, để minigame hiện ra")
print("  rồi nhấn F5 (không cần minimize tool này)")
print("=" * 55)

keyboard.add_hotkey("f5", on_f5)
keyboard.add_hotkey("f6", lambda: os.kill(os.getpid(), 9))

keyboard.wait("f6")
