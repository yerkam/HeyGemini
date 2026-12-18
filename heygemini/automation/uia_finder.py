import ctypes
import ctypes.wintypes as wt
import logging
from typing import Sequence

logger = logging.getLogger("HeyGemini")

ole32 = ctypes.windll.ole32
oleaut32 = ctypes.windll.oleaut32

COINIT_MULTITHREADED = 0x0
CLSCTX_ALL = 23
RPC_E_CHANGED_MODE = -2147417850  # 0x80010106

UIA_ControlTypePropertyId = 30003
UIA_ButtonControlTypeId = 50000
TreeScope_Descendants = 4
VT_I4 = 3

DEFAULT_START_BUTTON_NAMES: tuple[str, ...] = ("start voice mode",)
DEFAULT_STOP_BUTTON_NAMES: tuple[str, ...] = ("end voice mode", "stop voice mode")


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_ulong),
        ("Data2", ctypes.c_ushort),
        ("Data3", ctypes.c_ushort),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_str(cls, s: str) -> "GUID":
        s = s.strip("{}").replace("-", "")
        d1 = int(s[0:8], 16)
        d2 = int(s[8:12], 16)
        d3 = int(s[12:16], 16)
        d4 = (ctypes.c_ubyte * 8)(*[int(s[16 + i * 2 : 18 + i * 2], 16) for i in range(8)])
        return cls(d1, d2, d3, d4)


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class VARIANT(ctypes.Structure):
    """Minimal 24-byte Win64-safe VARIANT suitable for VT_I4 property conditions."""

    _fields_ = [
        ("vt", ctypes.c_ushort),
        ("wReserved1", ctypes.c_ushort),
        ("wReserved2", ctypes.c_ushort),
        ("wReserved3", ctypes.c_ushort),
        ("lVal", ctypes.c_longlong),
        ("pad", ctypes.c_longlong),
    ]


CLSID_CUIAutomation = GUID.from_str("FF48DBA4-60EF-4201-AA87-54103EEF594E")
IID_IUIAutomation = GUID.from_str("30CBE57D-D9D0-452A-AB13-7AC5AC4825EE")

oleaut32.SysFreeString.argtypes = [ctypes.c_void_p]
oleaut32.SysFreeString.restype = None


def _vtable_func(ptr: ctypes.c_void_p, index: int, restype, *argtypes):
    vtable = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    fn_type = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return fn_type(vtable[index])


def _release(ptr: ctypes.c_void_p | None) -> None:
    if ptr and ptr.value:
        try:
            _vtable_func(ptr, 2, ctypes.c_ulong)(ptr)
        except Exception:
            pass


def _normalize_label(text: str) -> str:
    return " ".join(text.strip().lower().split())


def find_button_by_uia(
    hwnd: int,
    target_names: Sequence[str],
    win_rect: tuple[int, int, int, int] | None = None,
) -> tuple[int, int, str] | None:
    """Locate a visible button inside hwnd via Windows UI Automation (zero external dependencies).

    Returns (center_x, center_y, matched_button_name) or None if not found.
    """
    if not hwnd or not target_names:
        return None

    targets = [_normalize_label(t) for t in target_names if t and t.strip()]
    if not targets:
        return None

    hr_init = ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
    if hr_init not in (0, 1, RPC_E_CHANGED_MODE):
        return None
    should_uninit = hr_init in (0, 1)

    uia = ctypes.c_void_p()
    root_el = ctypes.c_void_p()
    cond = ctypes.c_void_p()
    arr = ctypes.c_void_p()

    try:
        hr = ole32.CoCreateInstance(
            ctypes.byref(CLSID_CUIAutomation),
            None,
            CLSCTX_ALL,
            ctypes.byref(IID_IUIAutomation),
            ctypes.byref(uia),
        )
        if hr != 0 or not uia.value:
            return None

        # IUIAutomation::ElementFromHandle (vtable index 6)
        elem_from_hwnd = _vtable_func(
            uia, 6, ctypes.c_long, wt.HWND, ctypes.POINTER(ctypes.c_void_p)
        )
        if elem_from_hwnd(uia, hwnd, ctypes.byref(root_el)) != 0 or not root_el.value:
            return None

        # IUIAutomation::CreatePropertyCondition (vtable index 23)
        create_cond = _vtable_func(
            uia, 23, ctypes.c_long, ctypes.c_int, VARIANT, ctypes.POINTER(ctypes.c_void_p)
        )
        var = VARIANT()
        var.vt = VT_I4
        var.lVal = UIA_ButtonControlTypeId
        if create_cond(uia, UIA_ControlTypePropertyId, var, ctypes.byref(cond)) != 0 or not cond.value:
            return None

        # IUIAutomationElement::FindAll (vtable index 6)
        find_all = _vtable_func(
            root_el, 6, ctypes.c_long, ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
        )
        if find_all(root_el, TreeScope_Descendants, cond, ctypes.byref(arr)) != 0 or not arr.value:
            return None

        # IUIAutomationElementArray::get_Length (3), GetElement (4)
        get_len = _vtable_func(arr, 3, ctypes.c_long, ctypes.POINTER(ctypes.c_int))
        get_elem = _vtable_func(arr, 4, ctypes.c_long, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))

        length = ctypes.c_int(0)
        if get_len(arr, ctypes.byref(length)) != 0 or length.value <= 0:
            return None

        exact_hit: tuple[int, int, str] | None = None
        prefix_hit: tuple[int, int, str] | None = None

        for idx in range(length.value):
            item = ctypes.c_void_p()
            try:
                if get_elem(arr, idx, ctypes.byref(item)) != 0 or not item.value:
                    continue

                # IUIAutomationElement::get_CurrentName (vtable index 23)
                bstr = ctypes.c_void_p()
                get_name = _vtable_func(item, 23, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))
                if get_name(item, ctypes.byref(bstr)) != 0 or not bstr.value:
                    continue
                try:
                    raw_name = ctypes.wstring_at(bstr.value)
                finally:
                    oleaut32.SysFreeString(bstr)

                norm_name = _normalize_label(raw_name)
                if not norm_name:
                    continue

                is_exact = norm_name in targets
                is_prefix = not is_exact and any(norm_name.startswith(t) for t in targets)
                if not is_exact and not is_prefix:
                    continue

                # IUIAutomationElement::get_CurrentBoundingRectangle (vtable index 43)
                rect = RECT()
                get_rect = _vtable_func(item, 43, ctypes.c_long, ctypes.POINTER(RECT))
                if get_rect(item, ctypes.byref(rect)) != 0:
                    continue

                w = rect.right - rect.left
                h = rect.bottom - rect.top
                if w < 6 or h < 6:
                    continue

                cx = (rect.left + rect.right) // 2
                cy = (rect.top + rect.bottom) // 2

                if win_rect is not None:
                    wl, wt_y, wr, wb = win_rect
                    if not (wl <= cx <= wr and wt_y <= cy <= wb):
                        continue

                if is_exact:
                    exact_hit = (cx, cy, raw_name)
                    break
                if prefix_hit is None:
                    prefix_hit = (cx, cy, raw_name)
            finally:
                _release(item)

        return exact_hit or prefix_hit
    except Exception as exc:
        logger.debug("UI Automation button lookup failed: %s", exc)
        return None
    finally:
        _release(arr)
        _release(cond)
        _release(root_el)
        _release(uia)
        if should_uninit:
            ole32.CoUninitialize()
