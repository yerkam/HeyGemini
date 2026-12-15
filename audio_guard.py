import ctypes
import ctypes.wintypes
import os

ole32 = ctypes.windll.ole32
kernel32 = ctypes.windll.kernel32

COINIT_MULTITHREADED = 0x0
CLSCTX_ALL = 23
E_CAPTURE = 1
E_CONSOLE = 0
E_COMMUNICATIONS = 2
AUDIO_SESSION_STATE_ACTIVE = 1
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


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


CLSID_MMDeviceEnumerator = GUID.from_str("BCDE0395-E52F-467C-8E3D-C4579291692E")
IID_IMMDeviceEnumerator = GUID.from_str("A95664D2-9614-4F35-A746-DE8DB63617E6")
IID_IAudioSessionManager2 = GUID.from_str("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F")
IID_IAudioSessionControl2 = GUID.from_str("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D")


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


def _query_interface(ptr: ctypes.c_void_p, iid: GUID) -> ctypes.c_void_p | None:
    out = ctypes.c_void_p()
    qi = _vtable_func(ptr, 0, ctypes.c_long, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p))
    if qi(ptr, ctypes.byref(iid), ctypes.byref(out)) == 0 and out.value:
        return out
    return None


def _get_process_name(pid: int) -> str:
    if not pid:
        return ""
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


def get_active_mic_processes() -> set[str]:
    """Return lowercase executable names currently holding an active Windows mic capture session."""
    active: set[str] = set()
    hr_init = ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
    should_uninit = hr_init in (0, 1)  # S_OK or S_FALSE

    enumerator = ctypes.c_void_p()
    try:
        hr = ole32.CoCreateInstance(
            ctypes.byref(CLSID_MMDeviceEnumerator),
            None,
            CLSCTX_ALL,
            ctypes.byref(IID_IMMDeviceEnumerator),
            ctypes.byref(enumerator),
        )
        if hr != 0 or not enumerator.value:
            return active

        # IMMDeviceEnumerator::GetDefaultAudioEndpoint is vtable index 4
        get_default = _vtable_func(
            enumerator, 4, ctypes.c_long, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)
        )

        seen_devices: set[int] = set()
        for role in (E_CONSOLE, E_COMMUNICATIONS):
            device = ctypes.c_void_p()
            if get_default(enumerator, E_CAPTURE, role, ctypes.byref(device)) != 0 or not device.value:
                continue
            if device.value in seen_devices:
                _release(device)
                continue
            seen_devices.add(device.value)

            mgr = ctypes.c_void_p()
            session_enum = ctypes.c_void_p()
            try:
                # IMMDevice::Activate is vtable index 3
                activate = _vtable_func(
                    device,
                    3,
                    ctypes.c_long,
                    ctypes.POINTER(GUID),
                    ctypes.c_uint32,
                    ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_void_p),
                )
                if activate(device, ctypes.byref(IID_IAudioSessionManager2), CLSCTX_ALL, None, ctypes.byref(mgr)) != 0:
                    continue

                # IAudioSessionManager2::GetSessionEnumerator is vtable index 5
                get_enum = _vtable_func(mgr, 5, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))
                if get_enum(mgr, ctypes.byref(session_enum)) != 0 or not session_enum.value:
                    continue

                # IAudioSessionEnumerator::GetCount (3), GetSession (4)
                get_count = _vtable_func(session_enum, 3, ctypes.c_long, ctypes.POINTER(ctypes.c_int))
                get_session = _vtable_func(
                    session_enum, 4, ctypes.c_long, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)
                )

                count = ctypes.c_int(0)
                if get_count(session_enum, ctypes.byref(count)) != 0:
                    continue

                for idx in range(count.value):
                    ctrl = ctypes.c_void_p()
                    ctrl2 = None
                    try:
                        if get_session(session_enum, idx, ctypes.byref(ctrl)) != 0 or not ctrl.value:
                            continue
                        ctrl2 = _query_interface(ctrl, IID_IAudioSessionControl2)
                        if not ctrl2:
                            continue

                        # IAudioSessionControl::GetState is vtable index 3
                        get_state = _vtable_func(ctrl2, 3, ctypes.c_long, ctypes.POINTER(ctypes.c_int))
                        state = ctypes.c_int(0)
                        if get_state(ctrl2, ctypes.byref(state)) != 0 or state.value != AUDIO_SESSION_STATE_ACTIVE:
                            continue

                        # IAudioSessionControl2::GetProcessId is vtable index 14
                        get_pid = _vtable_func(ctrl2, 14, ctypes.c_long, ctypes.POINTER(ctypes.c_uint32))
                        pid = ctypes.c_uint32(0)
                        if get_pid(ctrl2, ctypes.byref(pid)) == 0 and pid.value:
                            name = _get_process_name(pid.value)
                            if name:
                                active.add(name)
                    finally:
                        _release(ctrl2)
                        _release(ctrl)
            finally:
                _release(session_enum)
                _release(mgr)
                _release(device)
    except Exception:
        return active
    finally:
        _release(enumerator)
        if should_uninit:
            ole32.CoUninitialize()

    return active


def is_antigravity_voice_active() -> bool:
    """Return True while Antigravity.exe is actively capturing microphone audio (Voice Mode on)."""
    return "antigravity.exe" in get_active_mic_processes()
