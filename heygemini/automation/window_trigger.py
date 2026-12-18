import ctypes
import ctypes.wintypes
import json
import os
import subprocess
import time
from pathlib import Path

import cv2
import numpy as np
import pyautogui
from PIL import ImageGrab

from heygemini.automation.uia_finder import (
    DEFAULT_START_BUTTON_NAMES,
    DEFAULT_STOP_BUTTON_NAMES,
    find_button_by_uia,
)
from heygemini.screen.capture import capture_wake_snapshot

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

# Enable DPI awareness so coordinates and screenshots match 1:1 on Windows scaling (125%, 150%, etc.)
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

SW_MINIMIZE = 6
SW_SHOWMINNOACTIVE = 7
SW_RESTORE = 9
SW_SHOW = 5
GA_ROOT = 2
WM_CLOSE = 0x0010
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

_IGNORED_SHELL_CLASSES = {
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "Progman",
    "WorkerW",
    "NotifyIconOverflowWindow",
    "TopLevelOverflowWindow",
    "Windows.UI.Core.CoreWindow",
    "MultitaskingViewFrame",
    "ForegroundStaging",
    "TaskListThumbnailWnd",
}

pyautogui.FAILSAFE = False


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


def _get_process_name(pid: int) -> str:
    h_proc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h_proc:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = ctypes.wintypes.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(h_proc, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
    finally:
        kernel32.CloseHandle(h_proc)
    return ""


def _get_class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    length = user32.GetClassNameW(hwnd, buf, len(buf))
    return buf.value[:length] if length else ""


def _get_window_title(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    length = user32.GetWindowTextW(hwnd, buf, len(buf))
    return buf.value[:length] if length else ""


def _get_window_process_name(hwnd: int) -> str:
    pid = ctypes.wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return _get_process_name(pid.value)


def _is_normal_app_window(hwnd: int, exclude_antigravity: bool = True) -> bool:
    if not hwnd or not user32.IsWindow(hwnd) or not user32.IsWindowVisible(hwnd):
        return False
    if user32.GetWindow(hwnd, 4):  # GW_OWNER -> skip popups/tooltips
        return False
    ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    if ex_style & WS_EX_TOOLWINDOW:
        return False
    cls = _get_class_name(hwnd)
    if cls in _IGNORED_SHELL_CLASSES:
        return False
    if exclude_antigravity and _get_window_process_name(hwnd) == "antigravity.exe":
        return False
    rect = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    if (rect.right - rect.left) < 120 or (rect.bottom - rect.top) < 80:
        return False
    return True


def find_previous_app_window() -> int | None:
    """Return the active user app window to return to, or None if Antigravity is already visible & focused."""
    fg = user32.GetForegroundWindow()
    if fg:
        root = user32.GetAncestor(fg, GA_ROOT) or fg
        # If Antigravity is already visible and focused in front of the user, stay on Antigravity!
        # (If Antigravity is minimized/iconic, ignore it and fall through to the topmost visible app.)
        if _get_window_process_name(root) == "antigravity.exe":
            if not user32.IsIconic(root):
                return None
        elif _is_normal_app_window(root, exclude_antigravity=True):
            return root

    # Fallback (e.g. taskbar was clicked): inspect the topmost visible app window in Z-order
    topmost: list[int] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
    def enum_cb(hwnd, _lparam):
        if not user32.IsIconic(hwnd) and _is_normal_app_window(hwnd, exclude_antigravity=False):
            topmost.append(hwnd)
            return False  # Stop at the single topmost non-minimized app window
        return True

    user32.EnumWindows(enum_cb, 0)
    if not topmost:
        return None
    if _get_window_process_name(topmost[0]) == "antigravity.exe":
        return None
    return topmost[0]


def find_all_antigravity_hwnds(include_hidden: bool = False) -> list[int]:
    """Return main top-level window handles for Antigravity.exe (including minimized windows)."""
    candidates: list[tuple[int, int]] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
    def enum_cb(hwnd, _lparam):
        visible = bool(user32.IsWindowVisible(hwnd))
        if not visible and not include_hidden:
            return True
        # Skip tool/owned popup windows
        if user32.GetWindow(hwnd, 4):  # GW_OWNER
            return True
        ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if ex_style & WS_EX_TOOLWINDOW:
            return True
        pid = ctypes.wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if _get_process_name(pid.value) == "antigravity.exe":
            is_iconic = bool(user32.IsIconic(hwnd))
            rect = RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            area = max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top)
            title = _get_window_title(hwnd)
            if visible and (is_iconic or area > 10000):
                # Prefer larger visible windows first, keep minimized windows included
                score = area if not is_iconic else 50000
                candidates.append((score, hwnd))
            elif include_hidden and title and _get_class_name(hwnd).startswith("Chrome_WidgetWin"):
                candidates.append((1000, hwnd))
        return True

    user32.EnumWindows(enum_cb, 0)
    candidates.sort(key=lambda item: item[0], reverse=True)
    return [hwnd for _, hwnd in candidates]


def find_antigravity_hwnd() -> int | None:
    """Return the main visible top-level window handle for Antigravity.exe."""
    hwnds = find_all_antigravity_hwnds()
    return hwnds[0] if hwnds else None


def focus_window(hwnd: int, push_behind_hwnd: int | None = None) -> bool:
    """Restore (if minimized) and reliably bring hwnd to the foreground on Windows 11."""
    if not hwnd or not user32.IsWindow(hwnd):
        return False

    try:
        user32.AllowSetForegroundWindow(-1)  # ASFW_ANY
    except Exception:
        pass

    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    else:
        user32.ShowWindow(hwnd, SW_SHOW)

    cur_tid = kernel32.GetCurrentThreadId()
    target_tid = user32.GetWindowThreadProcessId(hwnd, None)

    for attempt in range(3):
        fg_hwnd = user32.GetForegroundWindow()
        if fg_hwnd == hwnd:
            break

        fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
        attached_fg = False
        attached_target = False
        try:
            if fg_tid and fg_tid != cur_tid:
                attached_fg = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
            if target_tid and target_tid != cur_tid:
                attached_target = bool(user32.AttachThreadInput(cur_tid, target_tid, True))

            if attempt >= 1:
                # Brief Alt tap unlocks Windows foreground restrictions reliably
                user32.keybd_event(0x12, 0, 0, 0)  # VK_MENU down
                user32.keybd_event(0x12, 0, 2, 0)  # VK_MENU up

            user32.SwitchToThisWindow(hwnd, True)
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            user32.SetFocus(hwnd)
        finally:
            if attached_target:
                user32.AttachThreadInput(cur_tid, target_tid, False)
            if attached_fg:
                user32.AttachThreadInput(cur_tid, fg_tid, False)

        if user32.GetForegroundWindow() != hwnd:
            # Force Z-order promotion via temporary TOPMOST toggle
            flags = SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW
            user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)
            user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, flags)
            user32.SetForegroundWindow(hwnd)

        if user32.GetForegroundWindow() == hwnd:
            break
        time.sleep(0.06)

    if push_behind_hwnd and push_behind_hwnd != hwnd and user32.IsWindow(push_behind_hwnd):
        user32.SetWindowPos(
            push_behind_hwnd,
            hwnd,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
        )

    return user32.GetForegroundWindow() == hwnd


def get_window_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return (rect.left, rect.top, rect.right, rect.bottom)


def ensure_antigravity_focused(config: dict) -> tuple[int | None, bool]:
    """Find Antigravity (launching it if closed) and bring it to front.

    Returns (hwnd, launched_fresh).
    """
    launched_fresh = False
    hwnd = find_antigravity_hwnd()
    if hwnd is None:
        raw_exe = config.get("antigravity_exe") or r"%LOCALAPPDATA%\Programs\antigravity\Antigravity.exe"
        exe = os.path.expandvars(raw_exe)
        if exe and os.path.exists(exe):
            launched_fresh = True
            subprocess.Popen([exe], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(30):
                time.sleep(0.4)
                hwnd = find_antigravity_hwnd()
                if hwnd is not None:
                    break
    if hwnd is None:
        return None, launched_fresh

    was_iconic = bool(user32.IsIconic(hwnd))
    focus_window(hwnd)
    time.sleep(0.40 if was_iconic else 0.15)
    return hwnd, launched_fresh


def _find_button_by_template(
    hwnd: int, template_file: Path, threshold: float, search_full_window: bool = False
) -> tuple[int, int, float] | None:
    if not template_file.exists():
        return None

    template = cv2.imread(str(template_file), cv2.IMREAD_COLOR)
    if template is None:
        return None

    left, top, right, bottom = get_window_rect(hwnd)
    width = right - left
    height = bottom - top
    if width < 100 or height < 100:
        return None

    # Search full window for stop-voice button, or lower 55% for start-voice prompt bar button
    search_top = top if search_full_window else top + int(height * 0.45)
    bbox = (left, search_top, right, bottom)
    pil_img = ImageGrab.grab(bbox=bbox, all_screens=True)
    frame = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)

    th, tw = template.shape[:2]
    if frame.shape[0] < th or frame.shape[1] < tw:
        return None

    res = cv2.matchTemplate(frame, template, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(res)
    if max_val < threshold:
        return (0, 0, float(max_val))

    click_x = left + max_loc[0] + tw // 2
    click_y = search_top + max_loc[1] + th // 2
    return (click_x, click_y, float(max_val))


def _click_at(x: int, y: int, restore_mouse: bool = True) -> None:
    prev_pos = pyautogui.position() if restore_mouse else None
    pyautogui.click(x, y)
    if restore_mouse and prev_pos is not None:
        time.sleep(0.05)
        pyautogui.moveTo(prev_pos.x, prev_pos.y)


def _wait_for_button(
    hwnd: int,
    template_file: Path,
    threshold: float,
    timeout: float,
    poll_interval: float,
    search_full_window: bool = False,
    use_uia: bool = True,
    uia_names: tuple[str, ...] | list[str] = (),
) -> tuple[int | None, int | None, str | None, float | None]:
    """Poll UI Automation first (zero-calibration), falling back to OpenCV template matching.

    Returns (cx, cy, method_description, best_opencv_score).
    """
    deadline = time.monotonic() + max(0.0, timeout)
    best_opencv_score: float | None = None
    has_template = template_file.exists()

    while True:
        if use_uia and uia_names:
            uia_hit = find_button_by_uia(hwnd, uia_names, win_rect=get_window_rect(hwnd))
            if uia_hit is not None:
                cx, cy, matched_name = uia_hit
                return (cx, cy, f"UIA: '{matched_name}'", best_opencv_score)

        if has_template:
            match = _find_button_by_template(
                hwnd, template_file, threshold, search_full_window=search_full_window
            )
            if match is not None:
                cx, cy, score = match
                if best_opencv_score is None or score > best_opencv_score:
                    best_opencv_score = score
                if score >= threshold:
                    return (cx, cy, f"OpenCV match: {score:.2f}", best_opencv_score)

        if time.monotonic() >= deadline:
            return (None, None, None, best_opencv_score)
        time.sleep(poll_interval)


def trigger_antigravity_voice(
    config: dict,
    base_dir: Path,
    keep_open: bool = False,
    capture_screen_first: bool = False,
    capture_prefix: str = "wake",
    capture_source: str = "open_gemini",
) -> tuple[bool, str]:
    """Briefly focus Antigravity, start Voice Mode, and return to previous window unless keep_open is True.

    When capture_screen_first is True (used by 'Open Gemini' and 'Screen Gemini'), captures the screen
    BEFORE switching focus to Antigravity. 'Hey Gemini' leaves capture_screen_first=False.
    """
    if capture_screen_first:
        capture_wake_snapshot(base_dir, config, prefix=capture_prefix, source=capture_source)
    prev_hwnd = None if keep_open else find_previous_app_window()
    prev_title = _get_window_title(prev_hwnd) if prev_hwnd else ""
    existing_hwnd = find_antigravity_hwnd()
    was_minimized = bool(existing_hwnd and user32.IsIconic(existing_hwnd))

    hwnd, launched_fresh = ensure_antigravity_focused(config)
    if hwnd is None:
        return False, "Antigravity window not found."

    return_to_prev = False if keep_open else bool(config.get("return_to_previous_window", True))
    minimize_when_returning = False if keep_open else bool(config.get("minimize_when_returning", True))
    should_restore_prev = return_to_prev and prev_hwnd and prev_hwnd != hwnd
    should_minimize_only = (
        (not keep_open)
        and (not should_restore_prev)
        and minimize_when_returning
        and (was_minimized or launched_fresh)
    )

    def _restore_user_context() -> None:
        if should_restore_prev:
            time.sleep(0.25)
            focus_window(prev_hwnd, push_behind_hwnd=hwnd)
            if minimize_when_returning:
                time.sleep(0.08)
                user32.ShowWindow(hwnd, SW_SHOWMINNOACTIVE)
                # Ensure previous window still holds foreground after minimizing Antigravity
                if user32.GetForegroundWindow() != prev_hwnd:
                    focus_window(prev_hwnd)
        elif should_minimize_only:
            time.sleep(0.25)
            user32.ShowWindow(hwnd, SW_MINIMIZE)

    mode = config.get("trigger_mode", "auto").lower()
    restore_mouse = bool(config.get("restore_mouse_position", True))

    if mode == "shortcut":
        keys = config.get("shortcut", ["ctrl", "m"])
        pyautogui.hotkey(*keys)
        _restore_user_context()
        if keep_open or not should_restore_prev:
            return True, f"Sent shortcut and kept Antigravity open: {'+'.join(keys)}"
        return True, f"Sent shortcut and returned to previous window: {'+'.join(keys)}"

    # Auto mode: 1) Poll via Windows UI Automation first (calibration-free), falling back to OpenCV template matching
    use_uia = bool(config.get("use_uia", True))
    start_names = config.get("start_button_names") or DEFAULT_START_BUTTON_NAMES
    template_path = base_dir / config.get("template_path", "assets/voice_button.png")
    threshold = float(config.get("template_threshold", 0.78))
    poll_interval = float(config.get("poll_interval_seconds", 0.25))
    wait_timeout = float(
        config.get("launch_wait_seconds", 15.0)
        if launched_fresh
        else config.get("ready_wait_seconds", 3.0)
    )

    if use_uia or template_path.exists():
        cx, cy, method, best_score = _wait_for_button(
            hwnd,
            template_path,
            threshold=threshold,
            timeout=wait_timeout,
            poll_interval=poll_interval,
            search_full_window=False,
            use_uia=use_uia,
            uia_names=start_names,
        )
        if cx is not None and cy is not None:
            focus_window(hwnd)
            time.sleep(0.05)
            _click_at(cx, cy, restore_mouse=restore_mouse)
            _restore_user_context()
            if should_restore_prev:
                dest = f"'{prev_title}'" if prev_title else "previous window"
                return True, f"Voice Mode started and returned to {dest} ({method})."
            if should_minimize_only:
                return True, f"Voice Mode started and Antigravity minimized ({method})."
            if keep_open:
                return True, f"Voice Mode started and kept Antigravity open (open command, {method})."
            return True, f"Voice Mode started; kept Antigravity focused ({method})."
        # Button not found within timeout: likely Voice Mode is ALREADY active (or prompt box has text)
        if not config.get("fallback_to_offset", False):
            _restore_user_context()
            detail = f"best OpenCV score: {best_score:.2f} < {threshold:.2f}" if best_score is not None else "UIA"
            return (
                False,
                f"'Start Voice mode' button not found within {wait_timeout:.1f}s ({detail}). "
                "Voice Mode may already be active or the prompt box contains text.",
            )

    # 2) Optional relative offset fallback
    calib = config.get("button_calibration", {})
    dx = calib.get("dx_from_right")
    dy = calib.get("dy_from_bottom")
    if dx is not None and dy is not None and (
        not template_path.exists() or config.get("fallback_to_offset", False)
    ):
        left, top, right, bottom = get_window_rect(hwnd)
        cx = right - int(dx)
        cy = bottom - int(dy)
        _click_at(cx, cy, restore_mouse=restore_mouse)
        _restore_user_context()
        if keep_open or not should_restore_prev:
            return True, f"Clicked Voice Mode fallback offset and kept Antigravity open ({cx}, {cy})."
        return True, f"Clicked Voice Mode fallback offset and returned to previous window ({cx}, {cy})."

    _restore_user_context()
    return (
        False,
        "Voice Mode button is not calibrated yet. "
        "Enable UI Automation or click 'Calibrate Start Button' under Settings & Commands in the Control Panel.",
    )


def calibrate_voice_button(config_path: Path, base_dir: Path, countdown: int = 5) -> tuple[bool, str]:
    """Capture the 'Start Voice mode' button template and window-relative position."""
    with open(config_path, "r", encoding="utf-8") as f:
        config = json.load(f)

    hwnd, _ = ensure_antigravity_focused(config)
    if hwnd is None:
        return False, "Antigravity window is not open. Please open Antigravity first."

    print("\n=== Voice Mode Button Calibration ===")
    print("1) Make sure Voice Mode is OFF in Antigravity and the prompt input is EMPTY.")
    print("2) Hover your mouse directly over the circular 'Start Voice mode' (soundwave) button.")
    print(f"3) Capturing mouse position and button template in {countdown} seconds...\n")

    for i in range(countdown, 0, -1):
        print(f"   Capturing in {i}s...", flush=True)
        time.sleep(1)

    pos = pyautogui.position()
    left, top, right, bottom = get_window_rect(hwnd)
    if not (left <= pos.x <= right and top <= pos.y <= bottom):
        return False, f"Mouse appears to be outside the Antigravity window: ({pos.x}, {pos.y})."

    size = int(config.get("button_calibration", {}).get("template_size", 36))
    half = size // 2
    crop_bbox = (pos.x - half, pos.y - half, pos.x + half, pos.y + half)

    # Move mouse briefly away so hover highlight doesn't distort the resting button icon!
    pyautogui.moveTo(max(left + 20, pos.x - 140), max(top + 20, pos.y - 80))
    time.sleep(0.25)

    pil_crop = ImageGrab.grab(bbox=crop_bbox, all_screens=True)
    template_path = base_dir / config.get("template_path", "assets/voice_button.png")
    template_path.parent.mkdir(parents=True, exist_ok=True)
    pil_crop.save(template_path)

    # Move mouse back nicely
    pyautogui.moveTo(pos.x, pos.y)

    config.setdefault("button_calibration", {})
    config["button_calibration"]["dx_from_right"] = int(right - pos.x)
    config["button_calibration"]["dy_from_bottom"] = int(bottom - pos.y)
    config["button_calibration"]["template_size"] = size

    with open(config_path, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)

    # Verify immediately
    match = _find_button_by_template(hwnd, template_path, 0.5)
    score = match[2] if match else 0.0
    return (
        True,
        f"Calibration complete! Saved template: {template_path.name} (verification score: {score:.2f}).",
    )


def _is_antigravity_running() -> bool:
    """Return True if any Antigravity.exe process is currently running."""
    res = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq Antigravity.exe", "/NH"],
        capture_output=True,
        text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return "antigravity.exe" in (res.stdout or "").lower()


def is_antigravity_foreground() -> bool:
    """Return True if Antigravity is currently visible (not minimized) and holds foreground focus."""
    fg = user32.GetForegroundWindow()
    if not fg:
        return False
    root = user32.GetAncestor(fg, GA_ROOT) or fg
    return _get_window_process_name(root) == "antigravity.exe" and not bool(user32.IsIconic(root))


def show_antigravity_window(
    config: dict,
    base_dir: Path | None = None,
    capture_screen_first: bool = False,
) -> tuple[bool, str]:
    """Bring Antigravity to the foreground without toggling Voice Mode."""
    if capture_screen_first and base_dir is not None:
        capture_wake_snapshot(base_dir, config, prefix="wake", source="open_gemini")
    hwnd, _ = ensure_antigravity_focused(config)
    if hwnd is None:
        return False, "Antigravity window not found."
    return True, "Brought Antigravity to the foreground (Voice Mode already active)."


def get_antigravity_state() -> tuple[bool, bool]:
    """Return (app_running, has_open_window) where has_open_window means visible & not minimized."""
    hwnds = find_all_antigravity_hwnds(include_hidden=True)
    if hwnds:
        has_open = any(bool(user32.IsWindowVisible(h)) and not bool(user32.IsIconic(h)) for h in hwnds)
        return True, has_open
    return _is_antigravity_running(), False


def stop_antigravity_voice(
    config: dict, base_dir: Path, keep_open: bool = True, voice_active: bool = True
) -> tuple[bool, str]:
    """Stop active Antigravity Voice Mode; keep visible if keep_open=True, or minimize immediately if False."""
    hwnd = find_antigravity_hwnd()
    if hwnd is None:
        return False, "Antigravity is not running."

    prev_hwnd = None if keep_open else find_previous_app_window()
    prev_title = _get_window_title(prev_hwnd) if prev_hwnd else ""
    was_iconic = bool(user32.IsIconic(hwnd))
    should_restore_prev = (not keep_open) and bool(prev_hwnd and prev_hwnd != hwnd)

    def _hide_antigravity(delay: float = 0.20) -> None:
        if keep_open:
            return
        if delay > 0:
            time.sleep(delay)
        if should_restore_prev:
            focus_window(prev_hwnd, push_behind_hwnd=hwnd)
            time.sleep(0.08)
            user32.ShowWindow(hwnd, SW_SHOWMINNOACTIVE)
            if user32.GetForegroundWindow() != prev_hwnd:
                focus_window(prev_hwnd)
        else:
            # Use SW_MINIMIZE so Windows hands foreground focus to the next visible window underneath
            user32.ShowWindow(hwnd, SW_MINIMIZE)

    # Sleep Gemini while Voice Mode is already OFF: minimize immediately without searching for Stop button
    if not keep_open and not voice_active:
        if was_iconic:
            return True, "Antigravity is already minimized."
        _hide_antigravity(delay=0.0)
        return True, "Voice Mode was off; minimized Antigravity immediately."

    focus_window(hwnd)
    time.sleep(0.40 if was_iconic else 0.15)

    restore_mouse = bool(config.get("restore_mouse_position", True))
    use_uia = bool(config.get("use_uia", True))
    stop_names = config.get("stop_button_names") or DEFAULT_STOP_BUTTON_NAMES
    template_path = base_dir / config.get("stop_template_path", "assets/stop_voice_button.png")
    threshold = float(config.get("template_threshold", 0.78))
    poll_interval = float(config.get("poll_interval_seconds", 0.25))
    wait_timeout = float(config.get("ready_wait_seconds", 3.0))

    if use_uia or template_path.exists():
        cx, cy, method, best_score = _wait_for_button(
            hwnd,
            template_path,
            threshold=threshold,
            timeout=wait_timeout,
            poll_interval=poll_interval,
            search_full_window=True,
            use_uia=use_uia,
            uia_names=stop_names,
        )
        if cx is not None and cy is not None:
            focus_window(hwnd)
            time.sleep(0.05)
            _click_at(cx, cy, restore_mouse=restore_mouse)
            _hide_antigravity()
            if keep_open:
                return True, f"Voice Mode stopped and kept Antigravity open ({method})."
            if should_restore_prev:
                dest = f"'{prev_title}'" if prev_title else "previous window"
                return True, f"Voice Mode stopped, Antigravity hidden, returned to {dest} ({method})."
            return True, f"Voice Mode stopped and Antigravity minimized ({method})."
        _hide_antigravity()
        detail = f"best OpenCV score: {best_score:.2f}" if best_score is not None else "UIA"
        if not keep_open:
            return True, f"Voice Mode already off; Antigravity minimized ({detail})."
        return (
            False,
            f"Stop Voice button not found within {wait_timeout:.1f}s ({detail}). "
            "Voice Mode may already be off.",
        )

    _hide_antigravity()
    if not keep_open:
        return True, "Antigravity minimized (Stop Voice button is not calibrated yet)."
    return (
        False,
        "Stop Voice button is not calibrated yet. "
        "Enable UI Automation or click 'Calibrate Stop Button' under Settings & Commands while Voice Mode is active.",
    )


def close_antigravity_app() -> tuple[bool, str]:
    """Close Antigravity windows (even if minimized/background), falling back to taskkill if hidden."""
    hwnds = find_all_antigravity_hwnds(include_hidden=True)
    if hwnds:
        for hwnd in hwnds:
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        # Wait briefly for graceful shutdown
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            if not _is_antigravity_running():
                count = len(hwnds)
                label = "window" if count == 1 else "windows"
                return True, f"Closed {count} Antigravity {label} gracefully."
            time.sleep(0.2)

    if not _is_antigravity_running():
        return False, "Antigravity is not running."

    # Fallback if Antigravity stayed resident in the background/tray without a normal window
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.run(
        ["taskkill", "/IM", "Antigravity.exe"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
    )
    time.sleep(0.8)
    if _is_antigravity_running():
        subprocess.run(
            ["taskkill", "/T", "/F", "/IM", "Antigravity.exe"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
    return True, "Closed Antigravity background process."


def calibrate_stop_voice_button(
    config_path: Path, base_dir: Path, countdown: int = 5
) -> tuple[bool, str]:
    """Capture the active Voice Mode stop/end button template and window-relative position."""
    with open(config_path, "r", encoding="utf-8") as f:
        config = json.load(f)

    hwnd, _ = ensure_antigravity_focused(config)
    if hwnd is None:
        return False, "Antigravity window is not open. Please open Antigravity first."

    print("\n=== Stop Voice Mode Button Calibration ===")
    print("1) Make sure Voice Mode is currently ACTIVE (ON) in Antigravity.")
    print("2) Hover your mouse directly over the 'Stop / End Voice mode' button.")
    print(f"3) Capturing mouse position and stop-button template in {countdown} seconds...\n")

    for i in range(countdown, 0, -1):
        print(f"   Capturing in {i}s...", flush=True)
        time.sleep(1)

    pos = pyautogui.position()
    left, top, right, bottom = get_window_rect(hwnd)
    if not (left <= pos.x <= right and top <= pos.y <= bottom):
        return False, f"Mouse appears to be outside the Antigravity window: ({pos.x}, {pos.y})."

    size = int(config.get("stop_button_calibration", {}).get("template_size", 36))
    half = size // 2
    crop_bbox = (pos.x - half, pos.y - half, pos.x + half, pos.y + half)

    # Move mouse briefly away so hover highlight doesn't distort the resting icon
    pyautogui.moveTo(max(left + 20, pos.x - 140), max(top + 20, pos.y - 80))
    time.sleep(0.25)

    pil_crop = ImageGrab.grab(bbox=crop_bbox, all_screens=True)
    template_path = base_dir / config.get("stop_template_path", "assets/stop_voice_button.png")
    template_path.parent.mkdir(parents=True, exist_ok=True)
    pil_crop.save(template_path)

    pyautogui.moveTo(pos.x, pos.y)

    config.setdefault("stop_button_calibration", {})
    config["stop_button_calibration"]["dx_from_right"] = int(right - pos.x)
    config["stop_button_calibration"]["dy_from_bottom"] = int(bottom - pos.y)
    config["stop_button_calibration"]["template_size"] = size

    with open(config_path, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)

    match = _find_button_by_template(hwnd, template_path, 0.5, search_full_window=True)
    score = match[2] if match else 0.0
    return (
        True,
        f"Stop-button calibration complete! Saved template: {template_path.name} (verification score: {score:.2f}).",
    )
