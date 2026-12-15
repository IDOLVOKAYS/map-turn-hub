"""Read the food and water counters beside their HUD icons."""
from __future__ import annotations

import base64
import os
import re
import subprocess
import threading
import time
from collections import Counter
from functools import lru_cache
from itertools import product

import cv2
import numpy as np


LOW_NEED = 40
MEAL_TARGET = 85
MEAL_HUD_INTERVAL_SECONDS = 10.0
MEAL_WAIT_SECONDS = 40.0
MEAL_SLOT_GAP_SECONDS = 20.0
MEAL_PROGRESS_POLL_SECONDS = 0.25
MEAL_HUD_SETTLE_SECONDS = 1.0
MEAL_PROGRESS_REGION = (1050, 955, 1230, 1025)
DEFAULT_MEAL_HUD_REGION = (77, 822, 193, 853)
# Hỗ trợ tự động cả vị trí HUD trên Minimap lẫn sát đáy màn hình (100% DPI & màn Laptop 125%/150% DPI)
FALLBACK_MEAL_HUD_REGIONS: tuple[tuple[float, float, float, float], ...] = (
    DEFAULT_MEAL_HUD_REGION,
    (77, 1026, 193, 1057),
    (96, 1027, 241, 1066),
    (96, 770, 241, 809),
)
MealHudRegion = tuple[float, float, float, float]
MealReading = tuple[int | None, int | None]
_OCR_DIGITS = str.maketrans({"O": "0", "I": "1"})
# Nine-row glyph masks sampled from the FiveM HUD. Unfamiliar shapes go to OCR.
_HUD_DIGITS = {
    "0": (
        "fcfccececececefcfc", "7cfccececececefe7c", "78fcccccccccccfc78", "7cfcccccccccccfc7c",
        "7c7ec6c6c6c6c67e7c", "f8fcccccccccccfcf8", "78dc8c8c8c8c8cfc78",
    ),
    "1": ("f0f0f0707070707070", "60e060606060606060", "60e060206060606060"),
    "2": ("7cfeee0e1c78f0fefe",),
    "3": ("fcfeee4e3c3eeefefc", "7cfcee0e3c1ccefe7c", "7cfccc0c3c1cccfc7c"),
    "4": ("3c3c7c7cecccfefe0c", "3c3c7c6cccccfcfc0c", "1c3c3c6c4cccfcfc0c"),
    "5": ("fcfce0fcfe0eeefe7c", "7e7ee0fcfe06e67e7c", "fcfcc0fcfc0cccfcfc"),
    "7": ("fcfc1c183838707060",),
    "8": ("7cfeeeee7efeeefe7c", "7efee6e67efee6fe7e", "3e7e67667e7ee7fe3e", "3e7e66663e7ee67e3e"),
    "9": ("fcfccecefefe0efcfc", "fcfcccccfcfc0cfcfc", "f8fcccccfcfc0cfcf8", "fcfececefefe0efefc"),
}

# Windows OCR runs for a confirmed Queen Dance prompt. It receives only the
# prepared counter images and never writes screenshots to disk.
_OCR_COMMAND = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$ocr = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]::TryCreateFromUserProfileLanguages()
if ($null -eq $ocr) { throw 'Windows OCR language unavailable' }
$resultType = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
$decoderType = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
$bitmapType = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Foundation, ContentType=WindowsRuntime]
$pixelFormat = [Windows.Graphics.Imaging.BitmapPixelFormat, Windows.Foundation, ContentType=WindowsRuntime]::Bgra8
$alpha = [Windows.Graphics.Imaging.BitmapAlphaMode, Windows.Foundation, ContentType=WindowsRuntime]::Ignore
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods().Where({
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1
})[0]
function Complete-Operation($operation, $type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($operation))
    return $task.GetAwaiter().GetResult()
}
foreach ($line in $env:MAP_TURN_AUDITION_COUNTERS.Split("`n")) {
    $memory = [IO.MemoryStream]::new([Convert]::FromBase64String($line))
    $stream = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($memory)
    try {
        $decoder = Complete-Operation ($decoderType::CreateAsync($stream)) $decoderType
        $bitmap = Complete-Operation ($decoder.GetSoftwareBitmapAsync($pixelFormat, $alpha)) $bitmapType
        try {
            $result = Complete-Operation ($ocr.RecognizeAsync($bitmap)) $resultType
            [Console]::WriteLine($result.Text)
        } finally {
            $bitmap.Dispose()
        }
    } finally {
        $stream.Dispose()
        $memory.Dispose()
    }
}
"""


def parse_meal_hud_region(value: object) -> MealHudRegion | None:
    if not isinstance(value, (tuple, list)) or len(value) != 4:
        return None
    try:
        left, top, right, bottom = map(float, value)
    except (TypeError, ValueError):
        return None
    if 0 <= left < right <= 1920 and 0 <= top < bottom <= 1080 and right - left >= 70 and bottom - top >= 10:
        return left, top, right, bottom
    return None


def meal_hud_region_from_screen(selection: dict, viewport: dict) -> MealHudRegion | None:
    sx, sy = viewport["width"] / 1920, viewport["height"] / 1080
    x = selection["left"] - viewport["left"]
    y = selection["top"] - viewport["top"]
    return parse_meal_hud_region((
        x / sx, y / sy, (x + selection["width"]) / sx, (y + selection["height"]) / sy,
    ))


def _repeat_counter(ink: np.ndarray) -> np.ndarray:
    x, y, w, h = cv2.boundingRect(ink)
    text = cv2.resize(255 - ink[y : y + h, x : x + w], None, fx=5, fy=5, interpolation=cv2.INTER_CUBIC)
    # The OCR engine often ignores an isolated digit. A repetition also lets us
    # reject inconsistent reads without relying on a vendor confidence score.
    gap = np.full((text.shape[0], 6), 255, np.uint8)
    text = np.hstack((text, gap, text, gap, text))
    return cv2.copyMakeBorder(text, 14, 14, 18, 18, cv2.BORDER_CONSTANT, value=255)


def _meal_hud_image(frame: np.ndarray, region: MealHudRegion) -> np.ndarray:
    height, width = frame.shape[:2]
    sx, sy = width / 1920, height / 1080
    left, top, right, bottom = region
    return frame[round(top * sy) : round(bottom * sy), round(left * sx) : round(right * sx)]


def detect_meal_progress(image: np.ndarray, *, cropped: bool = False) -> bool:
    """Detect the red ESC button and CANCEL label beside the in-game progress meter."""
    if not cropped:
        image = _meal_hud_image(image, MEAL_PROGRESS_REGION)
    if image.size == 0:
        return False
    image = cv2.resize(image, (180, 70), interpolation=cv2.INTER_LINEAR)
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    lower_red = cv2.inRange(hsv, (0, 130, 60), (12, 255, 255))
    upper_red = cv2.inRange(hsv, (155, 130, 60), (179, 255, 255))
    _, _, stats, _ = cv2.connectedComponentsWithStats(lower_red | upper_red)
    white = cv2.inRange(hsv, (0, 0, 173), (179, 95, 255))
    for x, y, w, h, area in stats[1:]:
        if 25 <= x <= 52 and 13 <= y <= 34 and 34 <= w <= 63 and 23 <= h <= 49 and area >= 650:
            esc = white[y + 5 : y + h - 5, x + 5 : x + w - 5]
            cancel = white[y + 5 : y + h - 5, x + w + 4 : x + w + 75]
            if cv2.countNonZero(esc) >= 30 and cv2.countNonZero(cancel) >= 55:
                return True
    return False


def _hud_icons(hsv: np.ndarray, lower: tuple[int, int, int], upper: tuple[int, int, int]) -> list[tuple[int, int]]:
    mask = cv2.inRange(hsv, lower, upper)
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    return [
        (int(x), int(y + h // 2)) for x, y, w, h, area in stats[1:]
        if 3 <= w <= 18 and 4 <= h <= 16 and area >= 8
    ]


def _counter_patches(
    frame: np.ndarray, region: MealHudRegion = DEFAULT_MEAL_HUD_REGION,
) -> list[np.ndarray]:
    """Find the two colored icons, then isolate the white number to their right."""
    hud = _meal_hud_image(frame, region)
    if hud.size == 0:
        return []

    left, top, right, bottom = region
    # Chuẩn hóa chiều cao HUD về ~31px (tỉ lệ 1.0x gốc) để cả màn 100% lẫn màn Laptop 125%/150% đều đọc thẳng <0.5ms!
    raw_w = max(1.0, float(right - left))
    raw_h = max(1.0, float(bottom - top))
    norm_scale = 31.0 / raw_h if 35.0 <= raw_h <= 52.0 and 130.0 <= raw_w <= 200.0 else 1.0
    hud = cv2.resize(
        hud,
        (max(1, round(raw_w * norm_scale)), max(1, round(raw_h * norm_scale))),
        interpolation=cv2.INTER_AREA if norm_scale < 1.0 else cv2.INTER_CUBIC,
    )
    hsv = cv2.cvtColor(hud, cv2.COLOR_BGR2HSV)
    food_icons = _hud_icons(hsv, (14, 90, 125), (45, 255, 255))
    water_icons = _hud_icons(hsv, (78, 90, 125), (114, 255, 255))
    pairs = [
        (abs(wx - fx - 59) + 2 * abs(wy - fy), fx, wx, (fy + wy) // 2)
        for fx, fy in food_icons for wx, wy in water_icons
        if 42 <= wx - fx <= 76 and abs(fy - wy) <= 4
    ]
    if not pairs:
        return []

    _, food_x, water_x, number_y = min(pairs)
    top, bottom = max(0, number_y - 7), min(hud.shape[0], number_y + 6)
    return [hsv[top:bottom, x + 12 : x + 38] for x in (food_x, water_x)]


def _number_vector(ink: np.ndarray) -> np.ndarray:
    vector = cv2.resize(ink, (28, 15), interpolation=cv2.INTER_AREA).astype(np.float32).ravel()
    return vector / max(1.0, float(np.linalg.norm(vector)))


@lru_cache(maxsize=1)
def _number_templates() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    glyphs = {}
    for digit, rows in _HUD_DIGITS.items():
        masks = []
        for row_bytes in rows:
            packed = np.frombuffer(bytes.fromhex(row_bytes), np.uint8).reshape(9, 1)
            mask = np.unpackbits(packed, axis=1) * 255
            _, _, width, _ = cv2.boundingRect(mask)
            masks.append(mask[:, :width])
        glyphs[digit] = masks

    vectors, labels, widths = [], [], []
    for value in range(101):
        text = str(value)
        if any(digit not in glyphs for digit in text):
            continue
        for pieces in product(*(glyphs[digit] for digit in text)):
            for gaps in product((-1, 0, 1), repeat=len(pieces) - 1):
                width = sum(piece.shape[1] for piece in pieces) + sum(gaps)
                merged = np.zeros((9, width), np.uint8)
                left = 0
                for piece, gap in zip(pieces, (*gaps, 0)):
                    right = left + piece.shape[1]
                    merged[:, left:right] = np.maximum(merged[:, left:right], piece)
                    left = right + gap
                vectors.append(_number_vector(merged))
                labels.append(value)
                widths.append(width)
    return np.stack(vectors), np.asarray(labels), np.asarray(widths)


def _match_hud_number(number: np.ndarray) -> int | None:
    if number.size == 0:
        return None
    templates, labels, widths = _number_templates()
    matches = set()
    for threshold in (120, 152, 175):
        ink = cv2.inRange(number, (0, 0, threshold), (179, 95, 255))
        x, y, w, h = cv2.boundingRect(ink)
        if not (8 <= h <= 10 and 2 <= w <= 21):
            continue
        distances = np.abs(widths - w)
        scores = np.einsum("ij,j->i", templates, _number_vector(ink[y : y + h, x : x + w]))
        scores = scores - 0.015 * distances - 0.02 * abs(9 - h)
        scores[distances > 2] = -1
        idx = int(np.argmax(scores))
        value = int(labels[idx])
        score = float(scores[idx])
        margin = score - float(scores[labels != value].max())
        if (score >= 0.965 and margin >= 0.012) or (score >= 0.945 and margin >= 0.065):
            matches.add(value)
    return matches.pop() if len(matches) == 1 else None


def _counter_images(number: np.ndarray) -> tuple[tuple[np.ndarray, ...], int, int] | None:
    if number.size == 0:
        return None
    ink = cv2.inRange(number, (0, 0, 152), (179, 68, 255))
    columns = np.any(ink, axis=0).astype(np.int8)
    digits = int(np.count_nonzero(np.diff(columns, prepend=0) == 1))
    _, _, w, h = cv2.boundingRect(ink)
    if not (1 <= digits <= 3 and 6 <= h <= 12 and 3 <= w <= 24):
        return None
    near_ink = cv2.dilate(ink, np.ones((3, 3), np.uint8))
    brightness = number[:, :, 2].astype(np.float32)
    background = max(35.0, float(np.median(brightness)) + 12.0)
    soft_ink = np.clip((brightness - background) * 1.3, 0, 255).astype(np.uint8)
    soft_ink[(near_ink == 0) | (number[:, :, 1] > 68)] = 0
    closed_ink = cv2.morphologyEx(soft_ink, cv2.MORPH_CLOSE, np.ones((2, 2), np.uint8))
    smoothed_ink = cv2.GaussianBlur(soft_ink, (3, 3), 0.55)
    variants = tuple(
        _repeat_counter(mask) for mask in (ink, soft_ink, closed_ink, smoothed_ink) if cv2.countNonZero(mask)
    )
    return variants, digits, w


def _read_number(text: str, min_digits: int, width: int) -> int | None:
    text = text.strip().replace(" ", "").upper().translate(_OCR_DIGITS)
    if len(text) % 3:
        return None
    digits = len(text) // 3
    if digits < min_digits or width > 10 * digits:
        return None
    copies = [text[start : start + digits] for start in range(0, len(text), digits)]
    for value in copies:
        if copies.count(value) >= 2 and re.fullmatch(r"100|[1-9][0-9]?|0", value) is not None:
            return int(value)
    return None


def _read_counter_ocr(counters, stop_event: threading.Event) -> dict[int, int]:
    lines = []
    for _, images, _, _ in counters:
        for image in images:
            ok, png = cv2.imencode(".png", image, [cv2.IMWRITE_PNG_COMPRESSION, 6])
            if not ok:
                return {}
            lines.append(base64.b64encode(png).decode("ascii"))
    payload = "\n".join(lines)
    if len(payload) > 30_000 or stop_event.is_set():
        return {}
    with subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _OCR_COMMAND],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        env={**os.environ, "MAP_TURN_AUDITION_COUNTERS": payload},
        text=True, creationflags=subprocess.CREATE_NO_WINDOW,
    ) as proc:
        deadline = time.monotonic() + 4.0
        while not stop_event.is_set() and time.monotonic() < deadline:
            try:
                output, _ = proc.communicate(timeout=0.08)
                break
            except subprocess.TimeoutExpired:
                continue
        else:
            proc.kill()
            proc.communicate()
            return {}
        if proc.returncode:
            return {}

    readings = output.splitlines()
    if len(readings) != len(lines):
        return {}
    values = {}
    offset = 0
    for idx, images, min_digits, width in counters:
        matches = Counter(
            value for text in readings[offset : offset + len(images)]
            if (value := _read_number(text, min_digits, width)) is not None
        )
        if matches:
            value, count = matches.most_common(1)[0]
            if 2 * count > matches.total():
                values[idx] = value
        offset += len(images)
    return values


def read_food_water(
    frame: np.ndarray,
    stop_event: threading.Event,
    region: MealHudRegion = DEFAULT_MEAL_HUD_REGION,
    *,
    allow_default: bool = True,
) -> MealReading | None:
    """Return each verified counter. An unreadable slot is represented by None."""
    if stop_event.is_set():
        return None

    patches = _counter_patches(frame, region)
    values = [_match_hud_number(patch) for patch in patches] if patches else [None, None]
    if all(value is not None for value in values):
        return values[0], values[1]

    fallback = []
    if allow_default:
        for cand_reg in FALLBACK_MEAL_HUD_REGIONS:
            if cand_reg == region:
                continue
            cand_patches = _counter_patches(frame, cand_reg)
            if cand_patches:
                fallback = cand_patches
                if all(_match_hud_number(p) is not None for p in cand_patches):
                    break
    counters = []
    for idx, value in enumerate(values):
        if value is not None:
            continue
        if fallback:
            values[idx] = _match_hud_number(fallback[idx])
            if values[idx] is not None:
                continue
        for pair in (patches, fallback):
            if pair and (counter := _counter_images(pair[idx])) is not None:
                counters.append((idx, *counter))
                break
    if counters:
        for idx, value in _read_counter_ocr(counters, stop_event).items():
            values[idx] = value
    if stop_event.is_set() or all(value is None for value in values):
        return None
    return values[0], values[1]
