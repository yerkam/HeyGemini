import ctypes
import ctypes.wintypes as wt
import math
import queue
import threading
import time

from PIL import Image, ImageDraw, ImageFilter

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
kernel32 = ctypes.windll.kernel32

# Window styles & constants
WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000

SW_SHOWNOACTIVATE = 4
SW_HIDE = 0
HWND_TOPMOST = wt.HWND(-1)
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010

SPI_GETWORKAREA = 0x0030
ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
DIB_RGB_COLORS = 0
WM_DESTROY = 0x0002
WM_QUIT = 0x0012
PM_REMOVE = 0x0001

WNDPROC = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t,
    wt.HWND,
    wt.UINT,
    ctypes.c_size_t,
    ctypes.c_ssize_t,
)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.UINT),
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HICON),
        ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
        ("hIconSm", wt.HICON),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_byte),
        ("BlendFlags", ctypes.c_byte),
        ("SourceConstantAlpha", ctypes.c_byte),
        ("AlphaFormat", ctypes.c_byte),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", wt.WORD),
        ("biBitCount", wt.WORD),
        ("biCompression", wt.DWORD),
        ("biSizeImage", wt.DWORD),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wt.DWORD),
        ("biClrImportant", wt.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", BITMAPINFOHEADER),
        ("bmiColors", wt.DWORD * 3),
    ]


# Explicit 64-bit-safe Win32 signatures
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = wt.HMODULE

user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
user32.DefWindowProcW.restype = ctypes.c_ssize_t

user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wt.ATOM

user32.CreateWindowExW.argtypes = [
    wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID,
]
user32.CreateWindowExW.restype = wt.HWND

user32.DestroyWindow.argtypes = [wt.HWND]
user32.DestroyWindow.restype = wt.BOOL

user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.ShowWindow.restype = wt.BOOL

user32.SetWindowPos.argtypes = [
    wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT
]
user32.SetWindowPos.restype = wt.BOOL

user32.GetDC.argtypes = [wt.HWND]
user32.GetDC.restype = wt.HDC

user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
user32.ReleaseDC.restype = ctypes.c_int

user32.UpdateLayeredWindow.argtypes = [
    wt.HWND, wt.HDC, ctypes.POINTER(POINT), ctypes.POINTER(SIZE),
    wt.HDC, ctypes.POINTER(POINT), wt.COLORREF, ctypes.POINTER(BLENDFUNCTION), wt.DWORD,
]
user32.UpdateLayeredWindow.restype = wt.BOOL

user32.PeekMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
user32.PeekMessageW.restype = wt.BOOL

user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
user32.TranslateMessage.restype = wt.BOOL

user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
user32.DispatchMessageW.restype = ctypes.c_ssize_t

user32.SystemParametersInfoW.argtypes = [wt.UINT, wt.UINT, ctypes.c_void_p, wt.UINT]
user32.SystemParametersInfoW.restype = wt.BOOL

gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateCompatibleDC.restype = wt.HDC

gdi32.DeleteDC.argtypes = [wt.HDC]
gdi32.DeleteDC.restype = wt.BOOL

gdi32.CreateDIBSection.argtypes = [
    wt.HDC, ctypes.POINTER(BITMAPINFO), wt.UINT,
    ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD,
]
gdi32.CreateDIBSection.restype = wt.HBITMAP

gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.SelectObject.restype = wt.HGDIOBJ

gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
gdi32.DeleteObject.restype = wt.BOOL


def _gemini_star_polygon(cx: float, cy: float, radius: float, steps_per_quadrant: int = 24) -> list[tuple[float, float]]:
    """Build the smooth concave 4-point Gemini sparkle silhouette (astroid curve)."""
    pts: list[tuple[float, float]] = []
    total = steps_per_quadrant * 4
    # Exponent ~2.35 closely matches the Gemini sparkle curvature
    exp = 2.35
    for i in range(total):
        theta = (2.0 * math.pi * i) / total
        c = math.cos(theta)
        s = math.sin(theta)
        x = cx + radius * math.copysign(abs(c) ** exp, c)
        y = cy + radius * math.copysign(abs(s) ** exp, s)
        pts.append((x, y))
    return pts


def _render_gemini_badge(size: int, state: str, pulse: float = 0.0) -> Image.Image:
    """Render an anti-aliased Gemini sparkle badge with transparent background."""
    scale = 4
    canvas_px = size * scale
    cx = canvas_px / 2.0
    cy = canvas_px / 2.0

    # Palette per state: (top_left_rgb, bottom_right_rgb, glow_rgb, opacity_scale)
    palettes = {
        "listening": ((66, 133, 244), (155, 114, 203), (96, 165, 250), 0.92),
        "triggered": ((56, 189, 248), (192, 132, 252), (96, 165, 250), 1.00),
        "captured": ((52, 211, 153), (16, 185, 129), (52, 211, 153), 1.00),
        "paused": ((148, 163, 184), (100, 116, 139), (100, 116, 139), 0.55),
        "error": ((248, 113, 113), (220, 38, 38), (239, 68, 68), 0.90),
    }
    c1, c2, glow_rgb, opacity = palettes.get(state, palettes["listening"])

    img = Image.new("RGBA", (canvas_px, canvas_px), (0, 0, 0, 0))

    # Subtle dark circular backdrop so the sparkle stays crisp on both light and dark screens
    pad = int(canvas_px * 0.10)
    bg_alpha = int((175 + 40 * pulse) * opacity)
    bg_layer = Image.new("RGBA", (canvas_px, canvas_px), (0, 0, 0, 0))
    bg_draw = ImageDraw.Draw(bg_layer)
    bg_draw.ellipse(
        (pad, pad, canvas_px - pad, canvas_px - pad),
        fill=(15, 23, 42, bg_alpha),
        outline=(glow_rgb[0], glow_rgb[1], glow_rgb[2], int((110 + 110 * pulse) * opacity)),
        width=max(2, scale),
    )
    img = Image.alpha_composite(img, bg_layer)

    # Soft outer glow around the sparkle
    star_radius = canvas_px * (0.31 + 0.04 * pulse)
    poly = _gemini_star_polygon(cx, cy, star_radius)

    glow_layer = Image.new("RGBA", (canvas_px, canvas_px), (0, 0, 0, 0))
    glow_draw = ImageDraw.Draw(glow_layer)
    glow_draw.polygon(poly, fill=(glow_rgb[0], glow_rgb[1], glow_rgb[2], int((130 + 95 * pulse) * opacity)))
    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=scale * (1.8 + pulse)))
    img = Image.alpha_composite(img, glow_layer)

    # Diagonal gradient fill masked to the 4-point Gemini sparkle
    mask = Image.new("L", (canvas_px, canvas_px), 0)
    ImageDraw.Draw(mask).polygon(poly, fill=int(255 * opacity))

    grad = Image.new("RGBA", (canvas_px, canvas_px), (0, 0, 0, 0))
    px = grad.load()
    denom = max(1.0, float(2 * (canvas_px - 1)))
    for y in range(canvas_px):
        for x in range(canvas_px):
            t = (x + y) / denom
            r = int(c1[0] + (c2[0] - c1[0]) * t)
            g = int(c1[1] + (c2[1] - c1[1]) * t)
            b = int(c1[2] + (c2[2] - c1[2]) * t)
            px[x, y] = (r, g, b, 255)
    grad.putalpha(mask)
    img = Image.alpha_composite(img, grad)

    return img.resize((size, size), Image.Resampling.LANCZOS)


def _pil_to_premultiplied_bgra(img: Image.Image) -> bytes:
    rgba = img.convert("RGBA")
    raw = rgba.tobytes("raw", "RGBA")
    out = bytearray(len(raw))
    for i in range(0, len(raw), 4):
        r, g, b, a = raw[i], raw[i + 1], raw[i + 2], raw[i + 3]
        if a == 255:
            out[i] = b
            out[i + 1] = g
            out[i + 2] = r
            out[i + 3] = 255
        elif a == 0:
            out[i] = 0
            out[i + 1] = 0
            out[i + 2] = 0
            out[i + 3] = 0
        else:
            out[i] = (b * a + 127) // 255
            out[i + 1] = (g * a + 127) // 255
            out[i + 2] = (r * a + 127) // 255
            out[i + 3] = a
    return bytes(out)


def _get_work_area() -> tuple[int, int, int, int]:
    rect = RECT()
    if user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
        return (rect.left, rect.top, rect.right, rect.bottom)
    return (0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))


class GeminiOverlayBadge:
    """Small, click-through, always-on-top Gemini emblem in the bottom-right corner."""

    _class_counter = 0

    def __init__(self, size: int = 30, margin: int = 14, visible: bool = True) -> None:
        self.size = max(18, min(64, int(size)))
        self.margin = max(4, int(margin))
        self._visible = bool(visible)
        self._state = "listening"
        self._stop_event = threading.Event()
        self._cmd_q: queue.Queue[tuple[str, object]] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._cached_images: dict[str, bytes] = {}
        self._wndproc_ref: WNDPROC | None = None

    @property
    def is_visible(self) -> bool:
        return self._visible

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_window_loop, name="GeminiBadgeOverlay", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._cmd_q.put(("quit", None))
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def set_state(self, state: str) -> None:
        self._state = state
        self._cmd_q.put(("state", state))

    def set_visible(self, visible: bool) -> None:
        self._visible = bool(visible)
        self._cmd_q.put(("visible", self._visible))

    def toggle_visible(self) -> bool:
        self.set_visible(not self._visible)
        return self._visible

    def _get_state_bytes(self, state: str, pulse: float = 0.0) -> bytes:
        if pulse == 0.0 and state in self._cached_images:
            return self._cached_images[state]
        data = _pil_to_premultiplied_bgra(_render_gemini_badge(self.size, state, pulse=pulse))
        if pulse == 0.0:
            self._cached_images[state] = data
        return data

    def _apply_bitmap(self, hwnd: wt.HWND, bgra_bytes: bytes) -> None:
        _, _, wa_right, wa_bottom = _get_work_area()
        x = wa_right - self.size - self.margin
        y = wa_bottom - self.size - self.margin

        screen_dc = user32.GetDC(None)
        mem_dc = gdi32.CreateCompatibleDC(screen_dc)
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = self.size
        bmi.bmiHeader.biHeight = -self.size  # top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0  # BI_RGB

        bits = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(mem_dc, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits), None, 0)
        if not hbmp or not bits.value:
            gdi32.DeleteDC(mem_dc)
            user32.ReleaseDC(None, screen_dc)
            return

        old_obj = gdi32.SelectObject(mem_dc, hbmp)
        try:
            ctypes.memmove(bits.value, bgra_bytes, len(bgra_bytes))
            pt_dst = POINT(x, y)
            pt_src = POINT(0, 0)
            sz = SIZE(self.size, self.size)
            blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
            user32.UpdateLayeredWindow(
                hwnd,
                screen_dc,
                ctypes.byref(pt_dst),
                ctypes.byref(sz),
                mem_dc,
                ctypes.byref(pt_src),
                0,
                ctypes.byref(blend),
                ULW_ALPHA,
            )
            user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        finally:
            gdi32.SelectObject(mem_dc, old_obj)
            gdi32.DeleteObject(hbmp)
            gdi32.DeleteDC(mem_dc)
            user32.ReleaseDC(None, screen_dc)

    def _run_window_loop(self) -> None:
        hinstance = kernel32.GetModuleHandleW(None)
        GeminiOverlayBadge._class_counter += 1
        class_name = f"HeyGeminiOverlayBadge_{GeminiOverlayBadge._class_counter}"

        @WNDPROC
        def wndproc(hwnd, msg, wparam, lparam):
            if msg == WM_DESTROY:
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc_ref = wndproc

        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = wndproc
        wc.hInstance = hinstance
        wc.lpszClassName = class_name
        user32.RegisterClassExW(ctypes.byref(wc))

        ex_style = WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT
        hwnd = user32.CreateWindowExW(
            ex_style,
            class_name,
            "HeyGeminiBadge",
            WS_POPUP,
            0,
            0,
            self.size,
            self.size,
            None,
            None,
            hinstance,
            None,
        )
        if not hwnd:
            return

        try:
            # Pre-render initial state and display if visible
            self._apply_bitmap(hwnd, self._get_state_bytes(self._state))
            user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE if self._visible else SW_HIDE)

            msg = wt.MSG()
            last_topmost_refresh = time.monotonic()
            pulse_until = 0.0
            pulse_state = "triggered"

            while not self._stop_event.is_set():
                while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
                    if msg.message == WM_QUIT:
                        self._stop_event.set()
                        break
                    user32.TranslateMessage(ctypes.byref(msg))
                    user32.DispatchMessageW(ctypes.byref(msg))

                dirty = False
                while True:
                    try:
                        cmd, val = self._cmd_q.get_nowait()
                    except queue.Empty:
                        break
                    if cmd == "quit":
                        self._stop_event.set()
                        break
                    elif cmd == "state":
                        self._state = str(val)
                        dirty = True
                        if self._state == "triggered":
                            pulse_state = "triggered"
                            pulse_until = time.monotonic() + 1.4
                        elif self._state == "captured":
                            pulse_state = "captured"
                            pulse_until = time.monotonic() + 2.0
                    elif cmd == "visible":
                        self._visible = bool(val)
                        user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE if self._visible else SW_HIDE)
                        if self._visible:
                            dirty = True

                if self._stop_event.is_set():
                    break

                now = time.monotonic()
                if self._visible and now < pulse_until:
                    phase = (pulse_until - now) * 6.0
                    pulse = 0.5 + 0.5 * math.sin(phase)
                    self._apply_bitmap(hwnd, self._get_state_bytes(pulse_state, pulse=pulse))
                elif dirty and self._visible:
                    self._apply_bitmap(hwnd, self._get_state_bytes(self._state))
                elif self._visible and (now - last_topmost_refresh) >= 2.0:
                    # Periodically re-assert topmost & work-area alignment (e.g. taskbar changes)
                    self._apply_bitmap(hwnd, self._get_state_bytes(self._state))
                    last_topmost_refresh = now

                time.sleep(0.04 if now < pulse_until else 0.08)
        finally:
            user32.DestroyWindow(hwnd)
