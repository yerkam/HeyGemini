import argparse
import json
import logging
import os
import shutil
import signal
import sys
import threading
from pathlib import Path

import sounddevice as sd

from heygemini.antigravity import install_screen_vision, uninstall_screen_vision
from heygemini.automation.shortcuts import ensure_app_icon
from heygemini.automation.window_trigger import (
    calibrate_stop_voice_button,
    calibrate_voice_button,
    close_antigravity_app,
    show_antigravity_window,
    stop_antigravity_voice,
    trigger_antigravity_voice,
)
from heygemini.screen.capture import (
    DEFAULT_CAPTURE_MODE,
    CaptureBlockedError,
    capture_screen,
    capture_wake_snapshot,
)
from heygemini.ui.overlay_badge import GeminiOverlayBadge
from heygemini.voice.audio_guard import is_antigravity_voice_active
from heygemini.voice.listener import WakeWordListener, play_chime

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config.json"
CONFIG_EXAMPLE_PATH = BASE_DIR / "config.example.json"
LOG_DIR = BASE_DIR / "logs"
LOG_FILE = LOG_DIR / "heygemini.log"
SINGLE_INSTANCE_KEY = "HeyGemini_SingleInstance_v1"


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


def run_gui_calibration() -> tuple[bool, str]:
    """Run Start Voice button calibration with a simple Windows popup."""
    import ctypes

    MB_OKCANCEL = 0x01
    MB_ICONINFORMATION = 0x40
    MB_TOPMOST = 0x40000
    IDOK = 1

    msg = (
        "Optional Start Voice Button Calibration (OpenCV Fallback)\n\n"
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
        "Optional Stop Voice Button Calibration (OpenCV Fallback)\n\n"
        "1. Make sure Voice Mode is currently ACTIVE (ON) in Antigravity.\n"
        "2. After clicking OK, you have 5 seconds to hover your mouse directly over the "
        "'End Voice mode' button and hold still.\n\n"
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


def _notify_running_instance(show_panel: bool) -> bool:
    """If another Hey Gemini instance is already running, notify it and return True."""
    from PySide6.QtNetwork import QLocalSocket

    sock = QLocalSocket()
    sock.connectToServer(SINGLE_INSTANCE_KEY)
    if not sock.waitForConnected(250):
        return False
    payload = b"SHOW\n" if show_panel else b"PING\n"
    sock.write(payload)
    sock.flush()
    sock.waitForBytesWritten(250)
    sock.disconnectFromServer()
    return True


def run_desktop_app(console: bool = False, start_in_background: bool = False) -> None:
    import ctypes

    # Set explicit Windows AppUserModelID BEFORE QApplication so the taskbar uses Hey Gemini's icon instead of pythonw.exe
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("HeyGemini.DesktopApp.1")
    except Exception:
        pass

    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QAction, QIcon
    from PySide6.QtNetwork import QLocalServer
    from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

    from heygemini.ui.window import ControlPanelWindow, make_qt_tray_icon

    logger = logging.getLogger("HeyGemini")

    qt_app = QApplication(sys.argv)
    qt_app.setApplicationName("Hey Gemini")
    qt_app.setQuitOnLastWindowClosed(False)

    # Single-instance check: focus running control panel instead of launching a duplicate listener
    if _notify_running_instance(show_panel=not start_in_background):
        logger.info("Another Hey Gemini instance is already running; forwarded focus request.")
        return

    ico_path = ensure_app_icon(BASE_DIR)
    if ico_path.exists():
        qt_app.setWindowIcon(QIcon(str(ico_path)))

    # Set up local IPC server for single-instance focus requests
    QLocalServer.removeServer(SINGLE_INSTANCE_KEY)
    ipc_server = QLocalServer()
    ipc_server.listen(SINGLE_INSTANCE_KEY)

    initial_cfg = load_config()
    badge = GeminiOverlayBadge(
        size=int(initial_cfg.get("overlay_badge_size", 30)),
        margin=int(initial_cfg.get("overlay_badge_margin", 14)),
        visible=bool(initial_cfg.get("show_overlay_badge", True)),
    )

    window_ref: dict[str, ControlPanelWindow | None] = {"win": None}
    tray_ref: dict[str, QSystemTrayIcon | None] = {"tray": None}
    tray_actions: dict[str, QAction] = {}
    shutting_down = {"flag": False}

    def on_command(action: str, matched: str) -> None:
        cfg = load_config()
        if action == "open":
            capture_on_open = bool(cfg.get("open_gemini_capture_screen", True))
            if is_antigravity_voice_active():
                ok, msg = show_antigravity_window(cfg, base_dir=BASE_DIR, capture_screen_first=capture_on_open)
            else:
                ok, msg = trigger_antigravity_voice(
                    cfg,
                    BASE_DIR,
                    keep_open=True,
                    capture_screen_first=capture_on_open,
                    capture_prefix="wake",
                    capture_source="open_gemini",
                )
        elif action == "screen":
            if is_antigravity_voice_active():
                ok, _, msg = capture_wake_snapshot(
                    BASE_DIR, cfg, prefix="screen_cmd", source="screen_gemini"
                )
            else:
                ok, msg = trigger_antigravity_voice(
                    cfg,
                    BASE_DIR,
                    keep_open=False,
                    capture_screen_first=True,
                    capture_prefix="screen_cmd",
                    capture_source="screen_gemini",
                )
            on_status("captured" if ok else "error")
        elif action == "stop_voice":
            ok, msg = stop_antigravity_voice(cfg, BASE_DIR, keep_open=True, voice_active=True)
        elif action == "sleep_voice":
            ok, msg = stop_antigravity_voice(
                cfg, BASE_DIR, keep_open=False, voice_active=is_antigravity_voice_active()
            )
        elif action == "close_app":
            ok, msg = close_antigravity_app()
        else:
            ok, msg = trigger_antigravity_voice(
                cfg, BASE_DIR, keep_open=False, capture_screen_first=False
            )
        logger.info("Command [%s] result (%s): %s", action, "OK" if ok else "WARN", msg)

    def on_status(state: str) -> None:
        badge.set_state(state)
        win = window_ref.get("win")
        if win is not None:
            win.status_signal.emit(state)

    def on_config_reload(new_cfg: dict) -> None:
        if "show_overlay_badge" in new_cfg:
            desired = bool(new_cfg["show_overlay_badge"])
            if badge.is_visible != desired:
                badge.set_visible(desired)
        win = window_ref.get("win")
        if win is not None:
            win.config_reloaded_signal.emit(new_cfg)

    listener = WakeWordListener(
        CONFIG_PATH,
        BASE_DIR,
        on_wake=on_command,
        on_status=on_status,
        on_config_reload=on_config_reload,
    )

    def _run_paused_worker(fn, label: str) -> None:
        def _worker():
            was_paused = listener.is_paused
            if not was_paused:
                listener.pause()
            try:
                ok, msg = fn()
                logger.info("%s: %s", label, msg)
                win = window_ref.get("win")
                if win is not None:
                    win.toast_signal.emit(msg, not ok)
            finally:
                if not was_paused:
                    listener.resume()

        threading.Thread(target=_worker, daemon=True).start()

    def do_test_start() -> None:
        threading.Thread(target=on_command, args=("wake", "manual test"), daemon=True).start()

    def do_test_stop() -> None:
        threading.Thread(target=on_command, args=("stop_voice", "manual test"), daemon=True).start()

    def do_calibrate_start() -> None:
        _run_paused_worker(run_gui_calibration, "Start calibration")

    def do_calibrate_stop() -> None:
        _run_paused_worker(run_gui_stop_calibration, "Stop calibration")

    def quit_app() -> None:
        if shutting_down["flag"]:
            return
        shutting_down["flag"] = True
        logger.info("Shutting down Hey Gemini...")
        ipc_server.close()
        listener.stop()
        badge.stop()
        tray = tray_ref.get("tray")
        if tray is not None:
            tray.hide()
        qt_app.quit()

    window = ControlPanelWindow(
        base_dir=BASE_DIR,
        config_path=CONFIG_PATH,
        log_file=LOG_FILE,
        load_config_fn=load_config,
        listener=listener,
        badge=badge,
        on_test_start=do_test_start,
        on_test_stop=do_test_stop,
        on_calibrate_start=do_calibrate_start,
        on_calibrate_stop=do_calibrate_stop,
        on_quit=quit_app,
    )
    window_ref["win"] = window

    # Handle incoming single-instance IPC connections on Qt main thread
    def _on_ipc_connection() -> None:
        while ipc_server.hasPendingConnections():
            client = ipc_server.nextPendingConnection()
            if client is None:
                continue
            client.waitForReadyRead(200)
            data = bytes(client.readAll()).decode("utf-8", errors="ignore").strip().upper()
            client.disconnectFromServer()
            client.deleteLater()
            if data == "SHOW":
                window.show_and_focus()

    ipc_server.newConnection.connect(_on_ipc_connection)

    # --- Native Qt System Tray Icon ---
    tray = QSystemTrayIcon(make_qt_tray_icon("listening"), qt_app)
    tray.setToolTip('Hey Gemini — Listening ("Hey / Open / Stop / Sleep / Close Gemini")')
    tray_ref["tray"] = tray

    menu = QMenu()

    open_panel_act = QAction("Open Control Panel", menu)
    bold_font = open_panel_act.font()
    bold_font.setBold(True)
    open_panel_act.setFont(bold_font)
    open_panel_act.triggered.connect(window.show_and_focus)
    menu.addAction(open_panel_act)

    status_act = QAction('Status: Listening ("Hey Gemini")', menu)
    status_act.setEnabled(False)
    menu.addAction(status_act)
    tray_actions["status"] = status_act

    menu.addSeparator()

    pause_act = QAction("Pause Listening", menu)
    pause_act.triggered.connect(lambda: listener.toggle_pause())
    menu.addAction(pause_act)
    tray_actions["pause"] = pause_act

    badge_act = QAction("Show Corner Badge", menu)
    badge_act.setCheckable(True)
    badge_act.setChecked(badge.is_visible)

    def _tray_toggle_badge(checked: bool) -> None:
        badge.set_visible(checked)
        window._badge_toggle.set_checked_silent(checked)
        try:
            cfg = load_config()
            cfg["show_overlay_badge"] = bool(checked)
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

    badge_act.triggered.connect(_tray_toggle_badge)
    menu.addAction(badge_act)
    tray_actions["badge"] = badge_act

    screen_vision_act = QAction("Screen Vision", menu)
    screen_vision_act.setCheckable(True)
    screen_vision_act.setChecked(bool(initial_cfg.get("screen_vision_enabled", True)))

    def _tray_toggle_screen_vision(checked: bool) -> None:
        window._screen_vision_toggle.set_checked_silent(checked)
        try:
            cfg = load_config()
            cfg["screen_vision_enabled"] = bool(checked)
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

    screen_vision_act.triggered.connect(_tray_toggle_screen_vision)
    menu.addAction(screen_vision_act)
    tray_actions["screen_vision"] = screen_vision_act

    menu.addSeparator()

    test_start_act = QAction("Test Start Voice", menu)
    test_start_act.triggered.connect(do_test_start)
    menu.addAction(test_start_act)

    test_stop_act = QAction("Test Stop Voice", menu)
    test_stop_act.triggered.connect(do_test_stop)
    menu.addAction(test_stop_act)

    menu.addSeparator()

    open_cfg_act = QAction("Open Settings (config.json)", menu)
    open_cfg_act.triggered.connect(lambda: os.startfile(str(CONFIG_PATH)))
    menu.addAction(open_cfg_act)

    open_log_act = QAction("Open Log File", menu)
    open_log_act.triggered.connect(lambda: os.startfile(str(LOG_FILE)) if LOG_FILE.exists() else None)
    menu.addAction(open_log_act)

    menu.addSeparator()

    quit_act = QAction("Quit", menu)
    quit_act.triggered.connect(quit_app)
    menu.addAction(quit_act)

    tray.setContextMenu(menu)

    def _on_tray_activated(reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            window.show_and_focus()

    tray.activated.connect(_on_tray_activated)

    def _sync_tray_on_status(state: str) -> None:
        tray.setIcon(make_qt_tray_icon(state))
        tooltips = {
            "listening": 'Hey Gemini: Listening ("Hey / Open / Screen / Stop / Sleep / Close Gemini")',
            "triggered": "Hey Gemini: Running command...",
            "captured": "Hey Gemini: Screenshot captured",
            "paused": "Hey Gemini: Paused",
            "error": "Hey Gemini: Waiting for microphone...",
        }
        tray.setToolTip(tooltips.get(state, "Hey Gemini"))
        status_act.setText("Status: Paused" if state == "paused" else 'Status: Listening ("Hey Gemini")')
        pause_act.setText("Resume Listening" if state == "paused" else "Pause Listening")

    def _sync_tray_on_config(new_cfg: dict) -> None:
        if "show_overlay_badge" in new_cfg:
            badge_act.setChecked(bool(new_cfg["show_overlay_badge"]))
        if "screen_vision_enabled" in new_cfg:
            screen_vision_act.setChecked(bool(new_cfg["screen_vision_enabled"]))

    window.status_signal.connect(_sync_tray_on_status)
    window.config_reloaded_signal.connect(_sync_tray_on_config)
    tray.show()

    # Allow Ctrl+C in --console mode to exit cleanly
    signal.signal(signal.SIGINT, lambda *_: quit_app())
    sig_timer = QTimer()
    sig_timer.start(250)
    sig_timer.timeout.connect(lambda: None)

    badge.start()
    listener.start()
    logger.info(
        'Hey Gemini started. Commands: "Hey Gemini", "Open Gemini", "Screen Gemini", "Stop Gemini", "Sleep Gemini", "Close Gemini".'
    )

    if console:
        print('Hey Gemini is active! Commands: "Hey Gemini", "Open Gemini", "Screen Gemini", "Stop Gemini", "Sleep Gemini", "Close Gemini"')
        print("Click the system tray icon or launch HeyGemini.vbs to open the Control Panel.")

    if not start_in_background:
        window.show_and_focus()

    qt_app.exec()


def main() -> None:
    parser = argparse.ArgumentParser(description="Hey Gemini: Hands-free voice controller and Screen Vision for Antigravity")
    parser.add_argument("--background", action="store_true", help="Start silently in the system tray without opening the Control Panel.")
    parser.add_argument("--console", action="store_true", help="Also print logs to the console.")
    parser.add_argument("--calibrate", action="store_true", help="Calibrate the Start Voice mode button (OpenCV fallback).")
    parser.add_argument("--calibrate-stop", action="store_true", help="Calibrate the Stop Voice mode button (OpenCV fallback).")
    parser.add_argument("--test-trigger", action="store_true", help="Immediately test starting Antigravity Voice Mode.")
    parser.add_argument("--keep-open", action="store_true", help="With --test-trigger, keep Antigravity focused.")
    parser.add_argument("--test-stop", action="store_true", help="Immediately test stopping Antigravity Voice Mode.")
    parser.add_argument(
        "--test-screen-capture",
        action="store_true",
        help="Test capturing a screenshot using configured Screen Vision settings.",
    )
    parser.add_argument(
        "--install-screen-vision",
        action="store_true",
        help="Register the heygemini_screen MCP server, PreInvocation hook, global rule, and skills in Antigravity.",
    )
    parser.add_argument(
        "--uninstall-screen-vision",
        action="store_true",
        help="Remove the heygemini_screen MCP server, PreInvocation hook, global rule, and screen skill from Antigravity.",
    )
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
        console=(
            args.console
            or args.calibrate
            or args.calibrate_stop
            or args.test_trigger
            or args.test_stop
            or args.test_screen_capture
            or args.install_screen_vision
            or args.uninstall_screen_vision
        ),
        max_mb=float(cfg_for_log.get("log_max_mb", 5.0)),
        keep_mb=float(cfg_for_log.get("log_keep_mb", 1.0)),
    )

    if args.install_screen_vision:
        ok, msg = install_screen_vision(BASE_DIR)
        print(("\n[OK] " if ok else "\n[ERROR] ") + msg)
        sys.exit(0 if ok else 1)

    if args.uninstall_screen_vision:
        ok, msg = uninstall_screen_vision()
        print(("\n[OK] " if ok else "\n[ERROR] ") + msg)
        sys.exit(0 if ok else 1)

    if args.test_screen_capture:
        cfg = load_config()
        cfg_width = cfg.get("screen_vision_max_width", None)
        try:
            _, meta = capture_screen(
                BASE_DIR,
                mode=str(cfg.get("screen_vision_mode", DEFAULT_CAPTURE_MODE)),
                max_width=int(cfg_width) if cfg_width else None,
                image_format=str(cfg.get("screen_vision_format", "png")),
                jpeg_quality=int(cfg.get("screen_vision_jpeg_quality", 95)),
                max_captures=int(cfg.get("screen_vision_max_captures", 15)),
                prefix="live",
                source="cli_test",
                config=cfg,
            )
        except CaptureBlockedError as exc:
            print(f"\n[BLOCKED] {exc}")
            sys.exit(1)
        win = meta.get("cursor_window") if meta.get("mode") == "cursor_monitor" else meta.get("active_window")
        win = win or meta.get("active_window") or {}
        print(
            f"\n[OK] Captured {meta['mode']} ({meta['output_size'][0]}x{meta['output_size'][1]} "
            f"{meta.get('format', 'png').upper()}, {meta['bytes']} bytes) -> {meta['file_path']} "
            f"| Target window: \"{win.get('title', '')}\" ({win.get('process', '')})"
        )
        sys.exit(0)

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

    run_desktop_app(console=args.console, start_in_background=args.background)


if __name__ == "__main__":
    main()
