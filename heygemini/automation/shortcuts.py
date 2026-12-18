import ctypes
import ctypes.wintypes as wt
import os
import subprocess
from pathlib import Path

from PIL import Image

from heygemini.ui.overlay_badge import _render_gemini_badge

CSIDL_DESKTOPDIRECTORY = 0x0010
CSIDL_STARTUP = 0x0007
SHGFP_TYPE_CURRENT = 0


def _get_shell_folder(csidl: int, fallback: Path) -> Path:
    try:
        buf = ctypes.create_unicode_buffer(wt.MAX_PATH)
        hr = ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, SHGFP_TYPE_CURRENT, buf)
        if hr == 0 and buf.value:
            return Path(buf.value)
    except Exception:
        pass
    return fallback


def get_startup_shortcut_path() -> Path:
    default_dir = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    return _get_shell_folder(CSIDL_STARTUP, default_dir) / "HeyGemini.lnk"


def get_desktop_shortcut_path() -> Path:
    default_dir = Path.home() / "Desktop"
    return _get_shell_folder(CSIDL_DESKTOPDIRECTORY, default_dir) / "HeyGemini.lnk"


def ensure_app_icon(base_dir: Path) -> Path:
    """Generate a crisp multi-size Windows .ico emblem under assets/heygemini.ico if missing."""
    ico_path = base_dir / "assets" / "heygemini.ico"
    if ico_path.exists():
        return ico_path
    ico_path.parent.mkdir(parents=True, exist_ok=True)
    # Render high-res Gemini sparkle badge and save multi-resolution ICO
    hi_res = _render_gemini_badge(256, "listening", pulse=0.35)
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    hi_res.save(ico_path, format="ICO", sizes=sizes)
    return ico_path


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _create_shortcut(
    shortcut_path: Path,
    target_path: str,
    arguments: str,
    working_dir: Path,
    icon_path: Path | None = None,
    description: str = "Hey Gemini — Hands-Free Antigravity Voice Controller",
) -> tuple[bool, str]:
    shortcut_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "$ws = New-Object -ComObject WScript.Shell",
        f"$sc = $ws.CreateShortcut({_ps_quote(str(shortcut_path))})",
        f"$sc.TargetPath = {_ps_quote(target_path)}",
        f"$sc.Arguments = {_ps_quote(arguments)}",
        f"$sc.WorkingDirectory = {_ps_quote(str(working_dir))}",
        f"$sc.Description = {_ps_quote(description)}",
    ]
    if icon_path and icon_path.exists():
        lines.append(f"$sc.IconLocation = {_ps_quote(str(icon_path) + ',0')}")
    lines.append("$sc.Save()")

    cmd = "; ".join(lines)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    res = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd],
        capture_output=True,
        text=True,
        creationflags=flags,
    )
    if res.returncode != 0:
        err = (res.stderr or res.stdout or "Unknown error").strip()
        return False, f"Failed to create shortcut: {err}"
    return True, f"Created shortcut at {shortcut_path}"


def is_startup_enabled() -> bool:
    return get_startup_shortcut_path().exists()


def set_startup_enabled(base_dir: Path, enabled: bool) -> tuple[bool, str]:
    shortcut_path = get_startup_shortcut_path()
    if not enabled:
        if shortcut_path.exists():
            try:
                shortcut_path.unlink()
            except OSError as exc:
                return False, f"Could not remove startup shortcut: {exc}"
        return True, "Removed Hey Gemini from Windows Startup."

    launcher = base_dir / "HeyGemini.vbs"
    ico_path = ensure_app_icon(base_dir)
    ok, msg = _create_shortcut(
        shortcut_path=shortcut_path,
        target_path="wscript.exe",
        arguments=f'"{launcher}" --background',
        working_dir=base_dir,
        icon_path=ico_path,
    )
    if ok:
        return True, "Added Hey Gemini to Windows Startup (launches silently in system tray)."
    return False, msg


def is_desktop_shortcut_enabled() -> bool:
    return get_desktop_shortcut_path().exists()


def set_desktop_shortcut_enabled(base_dir: Path, enabled: bool) -> tuple[bool, str]:
    shortcut_path = get_desktop_shortcut_path()
    if not enabled:
        if shortcut_path.exists():
            try:
                shortcut_path.unlink()
            except OSError as exc:
                return False, f"Could not remove desktop shortcut: {exc}"
        return True, "Removed Desktop shortcut."

    launcher = base_dir / "HeyGemini.vbs"
    ico_path = ensure_app_icon(base_dir)
    ok, msg = _create_shortcut(
        shortcut_path=shortcut_path,
        target_path="wscript.exe",
        arguments=f'"{launcher}"',
        working_dir=base_dir,
        icon_path=ico_path,
    )
    if ok:
        return True, "Created Hey Gemini Desktop shortcut."
    return False, msg
