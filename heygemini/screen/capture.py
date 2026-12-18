import ctypes
import ctypes.wintypes
import io
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageGrab

logger = logging.getLogger("HeyGemini")

# Use private WinDLL instances so setting argtypes/restype never mutates global ctypes.windll.user32
# (which libraries like PyAutoGUI share for GetCursorPos/POINT).
user32 = ctypes.WinDLL("user32")
kernel32 = ctypes.WinDLL("kernel32")

# Ensure physical pixel coordinates match ImageGrab on scaled Windows displays (125%, 150%, etc.)
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

GA_ROOT = 2
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
MONITOR_DEFAULTTONEAREST = 2

DEFAULT_MAX_CAPTURES = 15
DEFAULT_CAPTURE_MODE = "cursor_monitor"
_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg"}
_TRIGGERED_PREFIXES = ("screen_cmd_", "wake_")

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


class CaptureBlockedError(RuntimeError):
    """Raised when Screen Vision capture is blocked by the user's privacy blocklist."""


POINT = ctypes.wintypes.POINT
RECT = ctypes.wintypes.RECT


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.wintypes.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", ctypes.wintypes.DWORD),
    ]


# Explicit 64-bit-safe signatures for Win32 monitor/cursor APIs
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.GetCursorPos.restype = ctypes.wintypes.BOOL
user32.WindowFromPoint.argtypes = [POINT]
user32.WindowFromPoint.restype = ctypes.wintypes.HWND
user32.MonitorFromPoint.argtypes = [POINT, ctypes.wintypes.DWORD]
user32.MonitorFromPoint.restype = ctypes.wintypes.HMONITOR
user32.MonitorFromWindow.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.DWORD]
user32.MonitorFromWindow.restype = ctypes.wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = [ctypes.wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
user32.GetMonitorInfoW.restype = ctypes.wintypes.BOOL


def _get_process_name(pid: int) -> str:
    h_proc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h_proc:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = ctypes.wintypes.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(h_proc, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value)
    finally:
        kernel32.CloseHandle(h_proc)
    return ""


def _get_class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    length = user32.GetClassNameW(hwnd, buf, len(buf))
    return buf.value[:length] if length else ""


def _get_window_title(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    length = user32.GetWindowTextW(hwnd, buf, len(buf))
    return buf.value[:length] if length else ""


def _get_window_process_name(hwnd: int) -> str:
    pid = ctypes.wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return _get_process_name(pid.value)


def _get_window_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return rect.left, rect.top, rect.right, rect.bottom


def _build_window_info(hwnd: int | None) -> dict:
    if not hwnd:
        return {
            "hwnd": 0,
            "title": "",
            "process": "",
            "rect": None,
            "is_antigravity": False,
        }
    root = user32.GetAncestor(hwnd, GA_ROOT) or hwnd
    title = _get_window_title(root)
    proc = _get_window_process_name(root)
    rect = _get_window_rect(root)
    return {
        "hwnd": int(root),
        "title": title,
        "process": proc,
        "rect": list(rect),
        "is_antigravity": proc.lower() == "antigravity.exe",
    }


def _rect_from_hmonitor(hmon) -> tuple[int, int, int, int] | None:
    if not hmon:
        return None
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(MONITORINFO)
    if not user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
        return None
    rc = info.rcMonitor
    if rc.right <= rc.left or rc.bottom <= rc.top:
        return None
    return rc.left, rc.top, rc.right, rc.bottom


def get_cursor_pos() -> tuple[int, int] | None:
    pt = POINT()
    if user32.GetCursorPos(ctypes.byref(pt)):
        return int(pt.x), int(pt.y)
    return None


def get_monitor_rect_for_cursor() -> tuple[int, int, int, int] | None:
    """Return physical (left, top, right, bottom) bounds of the monitor hosting the mouse cursor."""
    pt = POINT()
    if not user32.GetCursorPos(ctypes.byref(pt)):
        return None
    hmon = user32.MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST)
    return _rect_from_hmonitor(hmon)


def get_cursor_window_info() -> dict:
    """Return metadata about the top-level window currently under the mouse cursor."""
    pt = POINT()
    if not user32.GetCursorPos(ctypes.byref(pt)):
        return _build_window_info(0)
    hwnd = user32.WindowFromPoint(pt)
    return _build_window_info(hwnd)


def get_monitor_rect_for_hwnd(hwnd: int | None) -> tuple[int, int, int, int] | None:
    """Return physical (left, top, right, bottom) bounds of the monitor hosting hwnd."""
    if not hwnd:
        return None
    hmon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    return _rect_from_hmonitor(hmon)


def get_foreground_window_info() -> dict:
    """Return metadata about the current foreground Windows application."""
    return _build_window_info(user32.GetForegroundWindow())


def check_privacy_block(
    config: dict | None,
    windows: list[dict] | None = None,
) -> tuple[bool, str]:
    """Return (is_blocked, reason) if any inspected window matches user privacy blocklists."""
    if not config:
        return False, ""
    blocked_apps = [
        str(a).strip().lower()
        for a in (config.get("screen_vision_blocked_apps") or [])
        if str(a).strip()
    ]
    blocked_titles = [
        str(t).strip().lower()
        for t in (config.get("screen_vision_blocked_titles") or [])
        if str(t).strip()
    ]
    if not blocked_apps and not blocked_titles:
        return False, ""

    candidates = windows or [get_foreground_window_info(), get_cursor_window_info()]
    for win in candidates:
        if not win:
            continue
        proc = str(win.get("process") or "").lower()
        title = str(win.get("title") or "").lower()
        for pattern in blocked_apps:
            if proc and (proc == pattern or pattern in proc):
                return True, f"Blocked by screen_vision_blocked_apps ('{pattern}' matched '{win.get('process', '')}')."
        for pattern in blocked_titles:
            if title and pattern in title:
                return True, f"Blocked by screen_vision_blocked_titles ('{pattern}' matched '{win.get('title', '')}')."
    return False, ""


def list_visible_windows(limit: int = 25) -> list[dict]:
    """Return visible top-level desktop application windows in Z-order (topmost first)."""
    fg = user32.GetForegroundWindow()
    fg_root = (user32.GetAncestor(fg, GA_ROOT) or fg) if fg else 0
    windows: list[dict] = []

    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)

    def _cb(hwnd, _lparam):
        if len(windows) >= limit:
            return False
        if not user32.IsWindowVisible(hwnd):
            return True
        if user32.GetWindow(hwnd, 4):  # GW_OWNER -> skip popups/tooltips
            return True
        ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if ex_style & WS_EX_TOOLWINDOW:
            return True
        cls = _get_class_name(hwnd)
        if cls in _IGNORED_SHELL_CLASSES:
            return True
        title = _get_window_title(hwnd).strip()
        if not title:
            return True
        rect = _get_window_rect(hwnd)
        w = rect[2] - rect[0]
        h = rect[3] - rect[1]
        if w < 120 or h < 80:
            return True
        proc = _get_window_process_name(hwnd)
        windows.append(
            {
                "title": title,
                "process": proc,
                "minimized": bool(user32.IsIconic(hwnd)),
                "is_foreground": int(hwnd) == int(fg_root),
                "is_antigravity": proc.lower() == "antigravity.exe",
                "rect": list(rect),
            }
        )
        return True

    user32.EnumWindows(EnumWindowsProc(_cb), 0)
    return windows


def _encode_image(
    img: Image.Image,
    max_width: int | None = None,
    image_format: str = "png",
    jpeg_quality: int = 95,
) -> tuple[bytes, int, int, str, str]:
    """Encode PIL image at native resolution (unless max_width > 0) as lossless PNG or high-quality JPEG."""
    rgb = img.convert("RGB")
    w, h = rgb.size
    if max_width is not None and int(max_width) > 0 and w > int(max_width):
        target_w = max(320, int(max_width))
        scale = target_w / float(w)
        new_size = (target_w, max(1, int(round(h * scale))))
        rgb = rgb.resize(new_size, Image.Resampling.LANCZOS)
        w, h = rgb.size

    fmt = (image_format or "png").strip().lower()
    buf = io.BytesIO()
    if fmt in {"jpg", "jpeg"}:
        q = max(50, min(100, int(jpeg_quality)))
        rgb.save(buf, format="JPEG", quality=q, optimize=True)
        return buf.getvalue(), w, h, "jpg", "image/jpeg"

    # Lossless PNG with compress_level=3: fast (~50ms at 2K) and zero quality loss
    rgb.save(buf, format="PNG", compress_level=3)
    return buf.getvalue(), w, h, "png", "image/png"


def prune_old_captures(captures_dir: Path, max_captures: int = DEFAULT_MAX_CAPTURES) -> int:
    """Keep only the newest max_captures screenshots in captures_dir, deleting oldest ones and their JSON sidecars."""
    limit = max(1, int(max_captures))
    if not captures_dir.exists():
        return 0

    images = [
        p for p in captures_dir.iterdir()
        if p.is_file() and p.suffix.lower() in _IMAGE_SUFFIXES
    ]
    if len(images) <= limit:
        return 0

    images.sort(key=lambda p: (p.stat().st_mtime_ns, p.name))
    to_remove = images[: len(images) - limit]
    removed = 0
    for img_path in to_remove:
        try:
            img_path.unlink(missing_ok=True)
            img_path.with_suffix(".json").unlink(missing_ok=True)
            removed += 1
        except Exception as exc:
            logger.debug("Could not delete old capture %s: %s", img_path.name, exc)
    return removed


def _make_capture_filename(prefix: str, ext: str, captures_dir: Path) -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    candidate = f"{prefix}_{stamp}.{ext}"
    idx = 1
    while (captures_dir / candidate).exists():
        candidate = f"{prefix}_{stamp}_{idx}.{ext}"
        idx += 1
    return candidate


def capture_screen(
    base_dir: Path,
    mode: str = DEFAULT_CAPTURE_MODE,
    max_width: int | None = None,
    image_format: str = "png",
    jpeg_quality: int = 95,
    max_captures: int = DEFAULT_MAX_CAPTURES,
    prefix: str = "live",
    source: str = "mcp",
    config: dict | None = None,
) -> tuple[bytes, dict]:
    """Capture the Windows screen at native resolution, save timestamped file, and prune oldest beyond max_captures."""
    fg_info = get_foreground_window_info()
    cursor_win = get_cursor_window_info()
    cursor_pos = get_cursor_pos()

    blocked, block_reason = check_privacy_block(config, [fg_info, cursor_win])
    if blocked:
        raise CaptureBlockedError(block_reason)

    mode_norm = (mode or DEFAULT_CAPTURE_MODE).strip().lower()
    if mode_norm not in {"cursor_monitor", "active_monitor", "active_window", "all_monitors"}:
        mode_norm = DEFAULT_CAPTURE_MODE

    bbox = None
    effective_mode = mode_norm

    if mode_norm == "cursor_monitor":
        mon_rect = get_monitor_rect_for_cursor()
        if mon_rect is not None:
            bbox = mon_rect
        else:
            effective_mode = "active_monitor"

    if effective_mode == "active_window" and fg_info["hwnd"] and fg_info["rect"]:
        l, t, r, b = fg_info["rect"]
        if (r - l) >= 64 and (b - t) >= 64 and not bool(user32.IsIconic(fg_info["hwnd"])):
            bbox = (l, t, r, b)
        else:
            effective_mode = "active_monitor"

    if effective_mode == "active_monitor":
        mon_rect = get_monitor_rect_for_hwnd(fg_info["hwnd"])
        if mon_rect is not None:
            bbox = mon_rect
        else:
            effective_mode = "all_monitors"
            bbox = None

    if effective_mode == "all_monitors":
        bbox = None

    raw_img = ImageGrab.grab(bbox=bbox, all_screens=True)
    orig_w, orig_h = raw_img.size
    img_bytes, out_w, out_h, ext, mime_type = _encode_image(
        raw_img,
        max_width=max_width,
        image_format=image_format,
        jpeg_quality=jpeg_quality,
    )

    captures_dir = base_dir / "captures"
    captures_dir.mkdir(parents=True, exist_ok=True)
    filename = _make_capture_filename(prefix, ext, captures_dir)
    image_path = captures_dir / filename
    meta_path = image_path.with_suffix(".json")

    image_path.write_bytes(img_bytes)

    now_epoch = time.time()
    meta = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "captured_epoch": now_epoch,
        "source": source,
        "mode": effective_mode,
        "format": ext,
        "mime_type": mime_type,
        "original_size": [orig_w, orig_h],
        "output_size": [out_w, out_h],
        "bytes": len(img_bytes),
        "file_path": str(image_path),
        "cursor_pos": list(cursor_pos) if cursor_pos else None,
        "active_window": {
            "title": fg_info["title"],
            "process": fg_info["process"],
            "is_antigravity": fg_info["is_antigravity"],
        },
        "cursor_window": {
            "title": cursor_win["title"],
            "process": cursor_win["process"],
            "is_antigravity": cursor_win["is_antigravity"],
        },
    }
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    pruned = prune_old_captures(captures_dir, max_captures=max_captures)
    meta["pruned_old_captures"] = pruned
    return img_bytes, meta


def capture_wake_snapshot(
    base_dir: Path,
    config: dict,
    prefix: str = "wake",
    source: str = "open_gemini",
) -> tuple[bool, dict | None, str]:
    """Capture the user's screen before switching focus to Antigravity (used by Open Gemini and Screen Gemini)."""
    if not bool(config.get("screen_vision_enabled", True)):
        return False, None, "Screen Vision is disabled in config.json."
    try:
        mode = str(config.get("screen_vision_mode", DEFAULT_CAPTURE_MODE))
        max_width = config.get("screen_vision_max_width", None)
        image_format = str(config.get("screen_vision_format", "png"))
        quality = int(config.get("screen_vision_jpeg_quality", 95))
        max_captures = int(config.get("screen_vision_max_captures", DEFAULT_MAX_CAPTURES))
        _, meta = capture_screen(
            base_dir=base_dir,
            mode=mode,
            max_width=max_width,
            image_format=image_format,
            jpeg_quality=quality,
            max_captures=max_captures,
            prefix=prefix,
            source=source,
            config=config,
        )
        win = meta.get("cursor_window") if meta.get("mode") == "cursor_monitor" else meta.get("active_window")
        win = win or meta.get("active_window") or {}
        msg = (
            f"Captured {meta['mode']} ({meta['output_size'][0]}x{meta['output_size'][1]} "
            f"{meta.get('format', 'png').upper()}) -> {Path(meta['file_path']).name} "
            f"[{win.get('process', '')}]"
        )
        logger.info("Screen snapshot [%s]: %s", source, msg)
        return True, meta, msg
    except CaptureBlockedError as exc:
        logger.info("Screen snapshot [%s] skipped by privacy blocklist: %s", source, exc)
        return False, None, str(exc)
    except Exception as exc:
        logger.warning("Screen snapshot [%s] failed: %s", source, exc)
        return False, None, str(exc)


def load_wake_snapshot(base_dir: Path) -> tuple[bytes | None, dict | None]:
    """Load the newest screenshot triggered by 'Screen Gemini' or 'Open Gemini', if available."""
    captures_dir = base_dir / "captures"
    if not captures_dir.exists():
        return None, None

    candidates = [
        p for p in captures_dir.iterdir()
        if p.is_file()
        and p.suffix.lower() in _IMAGE_SUFFIXES
        and any(p.name.startswith(pref) for pref in _TRIGGERED_PREFIXES)
    ]
    if not candidates:
        return None, None

    candidates.sort(key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True)
    image_path = candidates[0]

    data = image_path.read_bytes()
    ext = image_path.suffix.lower().lstrip(".")
    default_mime = "image/png" if ext == "png" else "image/jpeg"
    meta: dict = {"file_path": str(image_path), "bytes": len(data), "mime_type": default_mime}
    meta_path = image_path.with_suffix(".json")
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    meta.setdefault("mime_type", default_mime)
    captured_epoch = meta.get("captured_epoch")
    if isinstance(captured_epoch, (int, float)):
        meta["age_seconds"] = round(max(0.0, time.time() - captured_epoch), 1)
    return data, meta
