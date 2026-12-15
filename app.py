import argparse
import json
import logging
import os
import shutil
import sys
import threading
from pathlib import Path

import pystray
import sounddevice as sd
from PIL import Image, ImageDraw

from audio_guard import is_antigravity_voice_active
from listener import WakeWordListener, play_chime
from overlay_badge import GeminiOverlayBadge
from window_trigger import (
    calibrate_stop_voice_button,
    calibrate_voice_button,
    close_antigravity_app,
    stop_antigravity_voice,
    trigger_antigravity_voice,
)

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
CONFIG_EXAMPLE_PATH = BASE_DIR / "config.example.json"
LOG_DIR = BASE_DIR / "logs"
LOG_FILE = LOG_DIR / "heygemini.log"


class TailTrimFileHandler(logging.FileHandler):
    """Single log file handler that trims oldest lines once max_bytes is exceeded, keeping newest keep_bytes."""

    def __init__(
        self,
        filename: str | os.PathLike[str],
        max_bytes: int = 5 * 1024 * 1024,
        keep_bytes: int = 1 * 1024 * 1024,
        encoding: str = "utf-8",
    ) -> None:
        self.max_bytes = max(0, int(max_bytes))
        self.keep_bytes = max(0, min(int(keep_bytes), self.max_bytes))
        super().__init__(filename, mode="a", encoding=encoding)
        self._trim_if_needed()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            super().emit(record)
            self._trim_if_needed()
        except Exception:
            self.handleError(record)

    def _trim_if_needed(self) -> None:
        if self.max_bytes <= 0:
            return
        try:
            if not os.path.exists(self.baseFilename):
                return
            size = os.path.getsize(self.baseFilename)
            if size <= self.max_bytes:
                return
            if self.stream:
                self.stream.flush()
                self.stream.close()
                self.stream = None
            tail = b""
            if self.keep_bytes > 0:
                with open(self.baseFilename, "rb") as rf:
                    rf.seek(max(0, size - self.keep_bytes))
                    tail = rf.read()
                nl = tail.find(b"\n")
                if nl != -1 and nl + 1 < len(tail):
                    tail = tail[nl + 1 :]
            with open(self.baseFilename, "wb") as wf:
                wf.write(tail)
            self.stream = self._open()
        except Exception:
            if self.stream is None:
                self.stream = self._open()


def setup_logging(console: bool = False, max_mb: float = 5.0, keep_mb: float = 1.0) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    max_bytes = max(1024, int(float(max_mb) * 1024 * 1024))
    keep_bytes = max(0, min(int(float(keep_mb) * 1024 * 1024), max_bytes // 2))
    handlers: list[logging.Handler] = [
        TailTrimFileHandler(LOG_FILE, max_bytes=max_bytes, keep_bytes=keep_bytes, encoding="utf-8"),
    ]
    if console:
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
        handlers=handlers,
    )


def ensure_config_exists() -> Path:
    if not CONFIG_PATH.exists():
        if CONFIG_EXAMPLE_PATH.exists():
            shutil.copyfile(CONFIG_EXAMPLE_PATH, CONFIG_PATH)
        else:
            raise FileNotFoundError(
                f"Neither {CONFIG_PATH.name} nor {CONFIG_EXAMPLE_PATH.name} was found in {BASE_DIR}."
            )
    return CONFIG_PATH


def load_config() -> dict:
    ensure_config_exists()
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def make_icon(state: str = "listening") -> Image.Image:
    colors = {
        "listening": (22, 163, 74, 255),   # Green
        "triggered": (37, 99, 235, 255),   # Blue
        "paused": (115, 115, 115, 255),    # Gray
        "error": (220, 38, 38, 255),       # Red
    }
    bg = colors.get(state, colors["listening"])
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((4, 4, 60, 60), fill=bg)
    # Minimal 3-bar soundwave icon in white
    draw.rounded_rectangle((18, 25, 24, 39), radius=3, fill=(255, 255, 255, 255))
    draw.rounded_rectangle((29, 16, 35, 48), radius=3, fill=(255, 255, 255, 255))
    draw.rounded_rectangle((40, 22, 46, 42), radius=3, fill=(255, 255, 255, 255))
    return img


def run_gui_calibration() -> tuple[bool, str]:
    """Run Start Voice button calibration with a simple Windows popup."""
    import ctypes

    MB_OKCANCEL = 0x01
    MB_ICONINFORMATION = 0x40
    MB_TOPMOST = 0x40000
    IDOK = 1

    msg = (
        "One-Time Start Voice Button Calibration\n\n"
        "1. Make sure Voice Mode is OFF in Antigravity and the prompt input is EMPTY.\n"
        "2. After clicking OK, you have 5 seconds to hover your mouse directly over the circular "
        "'Start Voice mode' (soundwave) button and hold still.\n\n"
        "Ready to begin?"
    )
    res = ctypes.windll.user32.MessageBoxW(
        0, msg, "Hey Gemini — Start Button Calibration", MB_OKCANCEL | MB_ICONINFORMATION | MB_TOPMOST
    )
    if res != IDOK:
        return False, "Start-button calibration cancelled."

    ensure_config_exists()
    cfg = load_config()
    ok, detail = calibrate_voice_button(CONFIG_PATH, BASE_DIR, countdown=5)
    play_chime(
        "wake",
        base_dir=BASE_DIR,
        enabled=bool(cfg.get("sounds_enabled", cfg.get("play_sound", True))),
        volume=float(cfg.get("sound_volume", 0.3)),
    )
    ctypes.windll.user32.MessageBoxW(
        0,
        detail,
        "Hey Gemini — Calibration Result",
        MB_ICONINFORMATION | MB_TOPMOST,
    )
    return ok, detail


def run_gui_stop_calibration() -> tuple[bool, str]:
    """Run Stop Voice button calibration with a simple Windows popup."""
    import ctypes

    MB_OKCANCEL = 0x01
    MB_ICONINFORMATION = 0x40
    MB_TOPMOST = 0x40000
    IDOK = 1

    msg = (
        "One-Time Stop Voice Button Calibration (for 'Stop Gemini')\n\n"
        "1. Make sure Voice Mode is currently ACTIVE (ON) in Antigravity.\n"
        "2. After clicking OK, you have 5 seconds to hover your mouse directly over the "
        "'Stop / End Voice mode' button and hold still.\n\n"
        "Ready to begin?"
    )
    res = ctypes.windll.user32.MessageBoxW(
        0, msg, "Hey Gemini — Stop Button Calibration", MB_OKCANCEL | MB_ICONINFORMATION | MB_TOPMOST
    )
    if res != IDOK:
        return False, "Stop-button calibration cancelled."

    ensure_config_exists()
    cfg = load_config()
    ok, detail = calibrate_stop_voice_button(CONFIG_PATH, BASE_DIR, countdown=5)
    play_chime(
        "stop_voice",
        base_dir=BASE_DIR,
        enabled=bool(cfg.get("sounds_enabled", cfg.get("play_sound", True))),
        volume=float(cfg.get("sound_volume", 0.3)),
    )
    ctypes.windll.user32.MessageBoxW(
        0,
        detail,
        "Hey Gemini — Stop Calibration Result",
        MB_ICONINFORMATION | MB_TOPMOST,
    )
    return ok, detail


def run_tray_app(console: bool = False) -> None:
    logger = logging.getLogger("HeyGemini")
    initial_cfg = load_config()
    icon_ref: dict[str, pystray.Icon | None] = {"icon": None}
    badge = GeminiOverlayBadge(
        size=int(initial_cfg.get("overlay_badge_size", 30)),
        margin=int(initial_cfg.get("overlay_badge_margin", 14)),
        visible=bool(initial_cfg.get("show_overlay_badge", True)),
    )

    def on_command(action: str, matched: str) -> None:
        cfg = load_config()
        if action == "open":
            ok, msg = trigger_antigravity_voice(cfg, BASE_DIR, keep_open=True)
        elif action == "stop_voice":
            ok, msg = stop_antigravity_voice(cfg, BASE_DIR, keep_open=True, voice_active=True)
        elif action == "sleep_voice":
            ok, msg = stop_antigravity_voice(
                cfg, BASE_DIR, keep_open=False, voice_active=is_antigravity_voice_active()
            )
        elif action == "close_app":
            ok, msg = close_antigravity_app()
        else:
            ok, msg = trigger_antigravity_voice(cfg, BASE_DIR, keep_open=False)
        logger.info("Command [%s] result (%s): %s", action, "OK" if ok else "WARN", msg)

    def on_status(state: str) -> None:
        badge.set_state(state)
        ic = icon_ref.get("icon")
        if ic is not None:
            ic.icon = make_icon(state)
            labels = {
                "listening": 'Hey Gemini — Listening ("Hey / Open / Stop / Sleep / Close Gemini")',
                "triggered": "Hey Gemini — Running command...",
                "paused": "Hey Gemini — Paused",
                "error": "Hey Gemini — Waiting for microphone...",
            }
            ic.title = labels.get(state, "Hey Gemini")

    listener = WakeWordListener(CONFIG_PATH, BASE_DIR, on_wake=on_command, on_status=on_status)

    def toggle_pause(icon, _item):
        listener.toggle_pause()
        icon.update_menu()

    def toggle_badge(icon, _item):
        badge.toggle_visible()
        icon.update_menu()

    def _run_paused_worker(fn, label: str) -> None:
        def _worker():
            was_paused = listener.is_paused
            if not was_paused:
                listener.pause()
            try:
                _ok, msg = fn()
                logger.info("%s: %s", label, msg)
            finally:
                if not was_paused:
                    listener.resume()

        threading.Thread(target=_worker, daemon=True).start()

    def do_calibrate(_icon, _item):
        _run_paused_worker(run_gui_calibration, "Start calibration")

    def do_calibrate_stop(_icon, _item):
        _run_paused_worker(run_gui_stop_calibration, "Stop calibration")

    def do_test_trigger(_icon, _item):
        threading.Thread(target=on_command, args=("wake", "manual test"), daemon=True).start()

    def open_config(_icon, _item):
        ensure_config_exists()
        os.startfile(str(CONFIG_PATH))

    def open_log(_icon, _item):
        if LOG_FILE.exists():
            os.startfile(str(LOG_FILE))

    def quit_app(icon, _item):
        logger.info("Shutting down Hey Gemini...")
        listener.stop()
        badge.stop()
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem(
            lambda _item: "Status: Paused" if listener.is_paused else 'Status: Listening ("Hey Gemini")',
            None,
            enabled=False,
        ),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(
            lambda _item: "Resume Listening" if listener.is_paused else "Pause Listening",
            toggle_pause,
        ),
        pystray.MenuItem(
            "Show Corner Badge",
            toggle_badge,
            checked=lambda _item: badge.is_visible,
        ),
        pystray.MenuItem("Calibrate Start Voice Button", do_calibrate),
        pystray.MenuItem("Calibrate Stop Voice Button", do_calibrate_stop),
        pystray.MenuItem("Test Trigger Now (Start Voice)", do_test_trigger),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Open Settings (config.json)", open_config),
        pystray.MenuItem("Open Log File", open_log),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit", quit_app),
    )

    icon = pystray.Icon(
        "HeyGemini",
        make_icon("listening"),
        'Hey Gemini — Listening ("Hey / Open / Stop / Sleep / Close Gemini")',
        menu,
    )
    icon_ref["icon"] = icon

    badge.start()
    listener.start()
    logger.info(
        'Hey Gemini started. Commands: "Hey Gemini", "Open Gemini", "Stop Gemini", "Sleep Gemini", "Close Gemini".'
    )

    if console:
        print('Hey Gemini is active! Commands: "Hey Gemini", "Open Gemini", "Stop Gemini", "Sleep Gemini", "Close Gemini"')
        print("Use the system tray icon to pause, toggle the corner badge, calibrate, or quit.")

    try:
        icon.run()
    except KeyboardInterrupt:
        listener.stop()
        badge.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description="Hey Gemini — Hands-free wake word for Antigravity Voice Mode")
    parser.add_argument("--console", action="store_true", help="Also print logs to the console.")
    parser.add_argument("--calibrate", action="store_true", help="Calibrate the Start Voice mode button.")
    parser.add_argument("--calibrate-stop", action="store_true", help="Calibrate the Stop Voice mode button.")
    parser.add_argument("--test-trigger", action="store_true", help="Immediately test starting Antigravity Voice Mode.")
    parser.add_argument("--keep-open", action="store_true", help="With --test-trigger, keep Antigravity focused.")
    parser.add_argument("--test-stop", action="store_true", help="Immediately test stopping Antigravity Voice Mode.")
    parser.add_argument("--list-mics", action="store_true", help="List available input microphone devices.")
    args = parser.parse_args()

    if args.list_mics:
        print("Default input device:", sd.default.device[0])
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0 and d["hostapi"] == 0:
                print(f"  [{i}] {d['name']} (sr={int(d['default_samplerate'])})")
        return

    ensure_config_exists()
    cfg_for_log = load_config()
    setup_logging(
        console=args.console or args.calibrate or args.calibrate_stop or args.test_trigger or args.test_stop,
        max_mb=float(cfg_for_log.get("log_max_mb", 5.0)),
        keep_mb=float(cfg_for_log.get("log_keep_mb", 1.0)),
    )

    if args.calibrate:
        ok, msg = calibrate_voice_button(CONFIG_PATH, BASE_DIR, countdown=5)
        print(("\n[OK] " if ok else "\n[ERROR] ") + msg)
        sys.exit(0 if ok else 1)

    if args.calibrate_stop:
        ok, msg = calibrate_stop_voice_button(CONFIG_PATH, BASE_DIR, countdown=5)
        print(("\n[OK] " if ok else "\n[ERROR] ") + msg)
        sys.exit(0 if ok else 1)

    if args.test_trigger:
        cfg = load_config()
        ok, msg = trigger_antigravity_voice(cfg, BASE_DIR, keep_open=args.keep_open)
        print(("\n[OK] " if ok else "\n[ERROR] ") + msg)
        sys.exit(0 if ok else 1)

    if args.test_stop:
        cfg = load_config()
        ok, msg = stop_antigravity_voice(cfg, BASE_DIR)
        print(("\n[OK] " if ok else "\n[ERROR] ") + msg)
        sys.exit(0 if ok else 1)

    run_tray_app(console=args.console)


if __name__ == "__main__":
    main()
