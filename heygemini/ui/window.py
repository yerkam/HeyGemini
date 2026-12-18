import ctypes
import ctypes.wintypes
import json
import logging
import os
import subprocess
import threading
from datetime import datetime
from pathlib import Path
from typing import Callable

import sounddevice as sd
from PIL import Image
from PySide6.QtCore import (
    QEasingCurve,
    Property,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QButtonGroup,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from heygemini.automation.shortcuts import (
    ensure_app_icon,
    is_desktop_shortcut_enabled,
    is_startup_enabled,
    set_desktop_shortcut_enabled,
    set_startup_enabled,
)
from heygemini.ui.overlay_badge import _render_gemini_badge
from heygemini.voice.audio_guard import is_antigravity_voice_active
from heygemini.voice.listener import (
    DEFAULT_CLOSE_PHRASES,
    DEFAULT_ENABLED_COMMANDS,
    DEFAULT_OPEN_PHRASES,
    DEFAULT_SCREEN_PHRASES,
    DEFAULT_SLEEP_PHRASES,
    DEFAULT_STOP_PHRASES,
    play_chime,
)

logger = logging.getLogger("HeyGemini")

DWMWA_USE_IMMERSIVE_DARK_MODE = 20

COMMAND_META: list[tuple[str, str, str, str, tuple[str, ...]]] = [
    ("wake", "wake_phrases", "Hey Gemini", "Start Voice Mode and return to your previous window", ("hey gemini",)),
    ("open", "open_phrases", "Open Gemini", "Start Voice Mode and keep Antigravity open (optional pre-switch screenshot)", DEFAULT_OPEN_PHRASES),
    ("screen", "screen_phrases", "Screen Gemini", "Capture native PNG screenshot and start Voice Mode in background (or refresh mid-call)", DEFAULT_SCREEN_PHRASES),
    ("stop_voice", "stop_phrases", "Stop Gemini", "End active Voice Mode and keep Antigravity visible", DEFAULT_STOP_PHRASES),
    ("sleep_voice", "sleep_phrases", "Sleep Gemini", "End Voice Mode (if active) and minimize Antigravity", DEFAULT_SLEEP_PHRASES),
    ("close_app", "close_phrases", "Close Gemini", "Gracefully close Antigravity when running", DEFAULT_CLOSE_PHRASES),
]


def _set_windows_titlebar_theme(hwnd: int, dark: bool) -> None:
    try:
        val = ctypes.c_int(1 if dark else 0)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.wintypes.HWND(hwnd),
            ctypes.c_uint(DWMWA_USE_IMMERSIVE_DARK_MODE),
            ctypes.byref(val),
            ctypes.sizeof(val),
        )
    except Exception:
        pass


def pil_to_qpixmap(img: Image.Image) -> QPixmap:
    rgba = img.convert("RGBA")
    raw = rgba.tobytes("raw", "RGBA")
    qimg = QImage(raw, rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888)
    return QPixmap.fromImage(qimg.copy())


def make_qt_tray_icon(state: str = "listening") -> QIcon:
    badge = _render_gemini_badge(64, state, pulse=0.3 if state == "triggered" else 0.0)
    return QIcon(pil_to_qpixmap(badge))


class ToggleSwitch(QAbstractButton):
    """Smooth pill-shaped Windows 11-style toggle switch."""

    def __init__(self, parent: QWidget | None = None, checked: bool = False) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(44, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._offset = 1.0 if checked else 0.0
        self._dark = True

        self._anim = QPropertyAnimation(self, b"offset", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animate_toggle)

    def get_offset(self) -> float:
        return self._offset

    def set_offset(self, value: float) -> None:
        self._offset = float(value)
        self.update()

    offset = Property(float, get_offset, set_offset)

    def set_dark_mode(self, dark: bool) -> None:
        self._dark = dark
        self.update()

    def set_checked_silent(self, checked: bool) -> None:
        self.blockSignals(True)
        self.setChecked(checked)
        self._offset = 1.0 if checked else 0.0
        self.blockSignals(False)
        self.update()

    def _animate_toggle(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        radius = h / 2.0

        if self.isChecked():
            track_color = QColor("#3b82f6") if self._dark else QColor("#2563eb")
            border_color = track_color
            knob_color = QColor("#ffffff")
        else:
            track_color = QColor("#272c38") if self._dark else QColor("#d1d5db")
            border_color = QColor("#3b4254") if self._dark else QColor("#cbd5e1")
            knob_color = QColor("#9ca3af") if self._dark else QColor("#ffffff")

        if not self.isEnabled():
            track_color.setAlpha(110)
            knob_color.setAlpha(140)

        p.setPen(QPen(border_color, 1.0))
        p.setBrush(track_color)
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), radius, radius)

        margin = 3.0
        knob_d = h - 2.0 * margin
        knob_x = margin + self._offset * (w - knob_d - 2.0 * margin)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(knob_color)
        p.drawEllipse(QRectF(knob_x, margin, knob_d, knob_d))
        p.end()


DARK_PALETTE = {
    "bg": "#0f1117",
    "sidebar": "#141720",
    "card": "#181c26",
    "card_hover": "#1f2432",
    "input": "#12151d",
    "border": "#262c3a",
    "border_strong": "#374151",
    "text": "#f1f5f9",
    "muted": "#94a3b8",
    "accent": "#3b82f6",
    "accent_hover": "#2563eb",
    "accent_soft": "rgba(59, 130, 246, 0.16)",
    "danger": "#ef4444",
    "danger_soft": "rgba(239, 68, 68, 0.14)",
    "success": "#22c55e",
    "success_soft": "rgba(34, 197, 94, 0.15)",
    "warning": "#f59e0b",
    "log_bg": "#0b0d12",
}

LIGHT_PALETTE = {
    "bg": "#f4f6f9",
    "sidebar": "#ffffff",
    "card": "#ffffff",
    "card_hover": "#f8fafc",
    "input": "#f8fafc",
    "border": "#e2e8f0",
    "border_strong": "#cbd5e1",
    "text": "#0f172a",
    "muted": "#64748b",
    "accent": "#2563eb",
    "accent_hover": "#1d4ed8",
    "accent_soft": "rgba(37, 99, 235, 0.10)",
    "danger": "#dc2626",
    "danger_soft": "rgba(220, 38, 38, 0.10)",
    "success": "#16a34a",
    "success_soft": "rgba(22, 163, 74, 0.12)",
    "warning": "#d97706",
    "log_bg": "#f8fafc",
}


def build_stylesheet(dark: bool) -> str:
    c = DARK_PALETTE if dark else LIGHT_PALETTE
    return f"""
    QMainWindow, QWidget#CentralRoot {{
        background-color: {c["bg"]};
        color: {c["text"]};
        font-family: "Segoe UI", system-ui, sans-serif;
        font-size: 13px;
    }}
    QWidget {{
        color: {c["text"]};
        font-family: "Segoe UI", system-ui, sans-serif;
    }}
    QFrame#Sidebar {{
        background-color: {c["sidebar"]};
        border-right: 1px solid {c["border"]};
    }}
    QFrame#Card {{
        background-color: {c["card"]};
        border: 1px solid {c["border"]};
        border-radius: 12px;
    }}
    QFrame#Divider {{
        background-color: {c["border"]};
        max-height: 1px;
        min-height: 1px;
    }}
    QLabel#AppTitle {{
        font-size: 16px;
        font-weight: 700;
        color: {c["text"]};
    }}
    QLabel#PageTitle {{
        font-size: 20px;
        font-weight: 700;
        color: {c["text"]};
    }}
    QLabel#SectionTitle {{
        font-size: 14px;
        font-weight: 600;
        color: {c["text"]};
    }}
    QLabel#Muted {{
        color: {c["muted"]};
        font-size: 12px;
    }}
    QLabel#StatusHeadline {{
        font-size: 16px;
        font-weight: 600;
        color: {c["text"]};
    }}
    QLabel#CmdTag {{
        background-color: {c["accent_soft"]};
        color: {c["accent"]};
        border-radius: 6px;
        padding: 3px 8px;
        font-weight: 600;
        font-size: 12px;
    }}
    QLabel#CmdTagDisabled {{
        background-color: {c["input"]};
        color: {c["muted"]};
        border-radius: 6px;
        padding: 3px 8px;
        font-weight: 600;
        font-size: 12px;
    }}
    QPushButton#NavBtn {{
        background-color: transparent;
        border: none;
        border-radius: 8px;
        padding: 10px 12px;
        text-align: left;
        font-size: 13px;
        font-weight: 500;
        color: {c["muted"]};
    }}
    QPushButton#NavBtn:hover {{
        background-color: {c["card_hover"]};
        color: {c["text"]};
    }}
    QPushButton#NavBtn:checked {{
        background-color: {c["accent_soft"]};
        color: {c["accent"]};
        font-weight: 600;
    }}
    QPushButton#PrimaryBtn {{
        background-color: {c["accent"]};
        color: #ffffff;
        border: none;
        border-radius: 8px;
        padding: 8px 16px;
        font-weight: 600;
    }}
    QPushButton#PrimaryBtn:hover {{
        background-color: {c["accent_hover"]};
    }}
    QPushButton#SecondaryBtn {{
        background-color: {c["input"]};
        color: {c["text"]};
        border: 1px solid {c["border"]};
        border-radius: 8px;
        padding: 7px 14px;
        font-weight: 500;
    }}
    QPushButton#SecondaryBtn:hover {{
        background-color: {c["card_hover"]};
        border-color: {c["border_strong"]};
    }}
    QPushButton#PillBtn {{
        background-color: {c["input"]};
        color: {c["muted"]};
        border: 1px solid {c["border"]};
        border-radius: 7px;
        padding: 5px 11px;
        font-size: 12px;
        font-weight: 500;
    }}
    QPushButton#PillBtn:hover {{
        color: {c["text"]};
        border-color: {c["border_strong"]};
    }}
    QPushButton#PillBtn:checked {{
        background-color: {c["accent_soft"]};
        color: {c["accent"]};
        border-color: {c["accent"]};
        font-weight: 600;
    }}
    QPushButton#DangerBtn {{
        background-color: {c["danger_soft"]};
        color: {c["danger"]};
        border: 1px solid transparent;
        border-radius: 8px;
        padding: 8px 12px;
        font-weight: 600;
    }}
    QPushButton#DangerBtn:hover {{
        background-color: {c["danger"]};
        color: #ffffff;
    }}
    QComboBox, QDoubleSpinBox, QSpinBox {{
        background-color: {c["input"]};
        color: {c["text"]};
        border: 1px solid {c["border"]};
        border-radius: 8px;
        padding: 6px 10px;
        min-height: 22px;
    }}
    QComboBox:hover, QDoubleSpinBox:hover, QSpinBox:hover {{
        border-color: {c["border_strong"]};
    }}
    QComboBox::drop-down {{
        border: none;
        width: 24px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {c["card"]};
        color: {c["text"]};
        border: 1px solid {c["border"]};
        selection-background-color: {c["accent_soft"]};
        selection-color: {c["accent"]};
        outline: 0;
    }}
    QPlainTextEdit {{
        background-color: {c["log_bg"]};
        color: {c["text"]};
        border: 1px solid {c["border"]};
        border-radius: 8px;
        padding: 8px;
        font-family: "Cascadia Mono", "Consolas", monospace;
        font-size: 12px;
    }}
    QListWidget#CaptureList {{
        background-color: {c["card"]};
        color: {c["text"]};
        border: 1px solid {c["border"]};
        border-radius: 10px;
        padding: 6px;
        outline: 0;
    }}
    QListWidget#CaptureList::item {{
        border-radius: 7px;
        padding: 8px 10px;
        margin: 2px 0px;
    }}
    QListWidget#CaptureList::item:hover {{
        background-color: {c["card_hover"]};
    }}
    QListWidget#CaptureList::item:selected {{
        background-color: {c["accent_soft"]};
        color: {c["accent"]};
    }}
    QLabel#CapturePreview {{
        background-color: {c["log_bg"]};
        border: 1px solid {c["border"]};
        border-radius: 8px;
        color: {c["muted"]};
    }}
    QSlider::groove:horizontal {{
        height: 6px;
        background: {c["border"]};
        border-radius: 3px;
    }}
    QSlider::sub-page:horizontal {{
        background: {c["accent"]};
        border-radius: 3px;
    }}
    QSlider::handle:horizontal {{
        background: #ffffff;
        border: 2px solid {c["accent"]};
        width: 14px;
        height: 14px;
        margin: -5px 0;
        border-radius: 8px;
    }}
    QScrollArea {{
        border: none;
        background: transparent;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 8px;
        margin: 2px;
    }}
    QScrollBar::handle:vertical {{
        background: {c["border_strong"]};
        border-radius: 4px;
        min-height: 28px;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}
    """


class ControlPanelWindow(QMainWindow):
    """Unified Qt 6 desktop control panel for Hey Gemini."""

    status_signal = Signal(str)
    config_reloaded_signal = Signal(dict)
    toast_signal = Signal(str, bool)
    voice_state_signal = Signal(bool)

    def __init__(
        self,
        base_dir: Path,
        config_path: Path,
        log_file: Path,
        load_config_fn: Callable[[], dict],
        listener,
        badge,
        on_test_start: Callable[[], None],
        on_test_stop: Callable[[], None],
        on_calibrate_start: Callable[[], None],
        on_calibrate_stop: Callable[[], None],
        on_quit: Callable[[], None],
    ) -> None:
        super().__init__()
        self.base_dir = base_dir
        self.config_path = config_path
        self.log_file = log_file
        self._load_config = load_config_fn
        self.listener = listener
        self.badge = badge
        self._on_test_start = on_test_start
        self._on_test_stop = on_test_stop
        self._on_calibrate_start = on_calibrate_start
        self._on_calibrate_stop = on_calibrate_stop
        self._on_quit = on_quit

        cfg = self._load_config()
        self._dark = str(cfg.get("ui_theme", "dark")).lower() != "light"
        self._state = "paused" if self.listener.is_paused else "listening"
        self._voice_active = False
        self._toggles: list[ToggleSwitch] = []
        self._cmd_toggles: dict[str, ToggleSwitch] = {}
        self._cmd_tags: dict[str, QLabel] = {}
        self._phrase_buffers: dict[str, list[str]] = {}
        self._active_phrase_key = "wake_phrases"
        self._log_lines_all: list[str] = []
        self._log_offset = 0
        self._log_filter = "all"
        self._voice_poll_busy = False
        self._captures_dir = self.base_dir / "captures"
        self._capture_items: list[dict] = []
        self._captures_signature: tuple | None = None
        self._selected_capture_pixmap: QPixmap | None = None
        self._selected_capture_path: Path | None = None

        self.setWindowTitle("Hey Gemini")
        self.resize(1080, 760)
        self.setMinimumSize(940, 640)
        try:
            ico = ensure_app_icon(self.base_dir)
            if ico.exists():
                self.setWindowIcon(QIcon(str(ico)))
        except Exception:
            pass

        self._build_ui()
        self._apply_theme()
        self._populate_settings_from_config(cfg)
        self._update_status_display(self._state)

        # Cross-thread signals
        self.status_signal.connect(self._update_status_display)
        self.config_reloaded_signal.connect(self._on_external_config_reload)
        self.toast_signal.connect(self._show_toast)
        self.voice_state_signal.connect(self._update_voice_badge)

        # Live log & Antigravity voice-state timers (active only while window is visible)
        self._log_timer = QTimer(self)
        self._log_timer.setInterval(600)
        self._log_timer.timeout.connect(self._poll_logs)

        self._voice_timer = QTimer(self)
        self._voice_timer.setInterval(1500)
        self._voice_timer.timeout.connect(self._poll_voice_active)

    def _register_toggle(self, checked: bool = False) -> ToggleSwitch:
        sw = ToggleSwitch(checked=checked)
        sw.set_dark_mode(self._dark)
        self._toggles.append(sw)
        return sw

    def _make_card(self) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)
        return card, lay

    def _make_divider(self) -> QFrame:
        line = QFrame()
        line.setObjectName("Divider")
        return line

    def _make_toggle_row(self, title: str, subtitle: str, toggle: ToggleSwitch) -> QWidget:
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(12)

        text_box = QVBoxLayout()
        text_box.setSpacing(2)
        lbl = QLabel(title)
        lbl.setStyleSheet("font-weight: 500;")
        sub = QLabel(subtitle)
        sub.setObjectName("Muted")
        sub.setWordWrap(True)
        text_box.addWidget(lbl)
        text_box.addWidget(sub)

        lay.addLayout(text_box, 1)
        lay.addWidget(toggle, 0, Qt.AlignmentFlag.AlignVCenter)
        return row

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("CentralRoot")
        self.setCentralWidget(root)

        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # --- Sidebar ---
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(215)
        side_lay = QVBoxLayout(sidebar)
        side_lay.setContentsMargins(14, 18, 14, 16)
        side_lay.setSpacing(6)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        self._brand_icon_lbl = QLabel()
        self._brand_icon_lbl.setFixedSize(30, 30)
        self._brand_icon_lbl.setPixmap(pil_to_qpixmap(_render_gemini_badge(30, "listening", pulse=0.2)))
        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        app_title = QLabel("Hey Gemini")
        app_title.setObjectName("AppTitle")
        self._side_status_lbl = QLabel("Listening")
        self._side_status_lbl.setObjectName("Muted")
        brand_text.addWidget(app_title)
        brand_text.addWidget(self._side_status_lbl)
        brand_row.addWidget(self._brand_icon_lbl)
        brand_row.addLayout(brand_text, 1)
        side_lay.addLayout(brand_row)
        side_lay.addSpacing(14)

        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        nav_items = [
            ("Dashboard", 0),
            ("Settings && Commands", 1),
            ("Live Logs", 2),
            ("Captures", 3),
        ]
        for label, idx in nav_items:
            btn = QPushButton(label)
            btn.setObjectName("NavBtn")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            if idx == 0:
                btn.setChecked(True)
            self._nav_group.addButton(btn, idx)
            side_lay.addWidget(btn)
        self._nav_group.idClicked.connect(self._switch_page)

        side_lay.addStretch(1)

        self._theme_btn = QPushButton("Switch to Light Theme")
        self._theme_btn.setObjectName("SecondaryBtn")
        self._theme_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._theme_btn.clicked.connect(self._toggle_theme)
        side_lay.addWidget(self._theme_btn)

        quit_btn = QPushButton("Quit Hey Gemini")
        quit_btn.setObjectName("DangerBtn")
        quit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        quit_btn.clicked.connect(self._on_quit)
        side_lay.addWidget(quit_btn)

        # --- Main Stack ---
        main_col = QVBoxLayout()
        main_col.setContentsMargins(0, 0, 0, 0)
        main_col.setSpacing(0)

        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_dashboard_page())
        self._stack.addWidget(self._build_settings_page())
        self._stack.addWidget(self._build_logs_page())
        self._stack.addWidget(self._build_captures_page())
        main_col.addWidget(self._stack, 1)

        # Subtle bottom toast bar
        self._toast_lbl = QLabel("")
        self._toast_lbl.setVisible(False)
        self._toast_lbl.setContentsMargins(20, 7, 20, 7)
        main_col.addWidget(self._toast_lbl)

        outer.addWidget(sidebar)
        outer.addLayout(main_col, 1)

    def _wrap_scroll(self, content: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(content)
        return area

    def _build_dashboard_page(self) -> QWidget:
        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(24, 22, 24, 22)
        lay.setSpacing(16)

        header = QLabel("Dashboard")
        header.setObjectName("PageTitle")
        lay.addWidget(header)

        # 1) Live Status Hero Card
        hero_card, hero_lay = self._make_card()
        top_row = QHBoxLayout()
        top_row.setSpacing(14)

        self._status_dot = QLabel("●")
        self._status_dot.setStyleSheet("font-size: 20px; color: #22c55e;")

        status_col = QVBoxLayout()
        status_col.setSpacing(2)
        self._status_headline = QLabel("Listening for wake words")
        self._status_headline.setObjectName("StatusHeadline")
        self._status_sub = QLabel("Offline Vosk engine active")
        self._status_sub.setObjectName("Muted")
        status_col.addWidget(self._status_headline)
        status_col.addWidget(self._status_sub)

        self._pause_btn = QPushButton("Pause Listening")
        self._pause_btn.setObjectName("PrimaryBtn")
        self._pause_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pause_btn.clicked.connect(self._toggle_pause)

        top_row.addWidget(self._status_dot, 0, Qt.AlignmentFlag.AlignVCenter)
        top_row.addLayout(status_col, 1)
        top_row.addWidget(self._pause_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        hero_lay.addLayout(top_row)

        hero_lay.addWidget(self._make_divider())

        action_row = QHBoxLayout()
        action_row.setSpacing(10)

        self._voice_pill = QLabel("Antigravity Voice: Idle")
        self._voice_pill.setObjectName("Muted")
        action_row.addWidget(self._voice_pill)
        action_row.addStretch(1)

        test_start_btn = QPushButton("Test Start Voice")
        test_start_btn.setObjectName("SecondaryBtn")
        test_start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        test_start_btn.clicked.connect(self._on_test_start)

        test_stop_btn = QPushButton("Test Stop Voice")
        test_stop_btn.setObjectName("SecondaryBtn")
        test_stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        test_stop_btn.clicked.connect(self._on_test_stop)

        open_dir_btn = QPushButton("Open Folder")
        open_dir_btn.setObjectName("SecondaryBtn")
        open_dir_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_dir_btn.clicked.connect(lambda: os.startfile(str(self.base_dir)))

        action_row.addWidget(test_start_btn)
        action_row.addWidget(test_stop_btn)
        action_row.addWidget(open_dir_btn)
        hero_lay.addLayout(action_row)
        lay.addWidget(hero_card)

        # 2) System Integration Toggles Card
        sys_card, sys_lay = self._make_card()
        sys_title = QLabel("System & Visibility")
        sys_title.setObjectName("SectionTitle")
        sys_lay.addWidget(sys_title)

        self._startup_toggle = self._register_toggle(is_startup_enabled())
        self._startup_toggle.toggled.connect(self._on_startup_toggled)
        sys_lay.addWidget(
            self._make_toggle_row(
                "Run at Windows Startup",
                "Launch Hey Gemini silently in the system tray when you sign in",
                self._startup_toggle,
            )
        )
        sys_lay.addWidget(self._make_divider())

        self._badge_toggle = self._register_toggle(self.badge.is_visible)
        self._badge_toggle.toggled.connect(self._on_badge_toggled)
        sys_lay.addWidget(
            self._make_toggle_row(
                "Show Corner Gemini Badge",
                "Keep the small click-through status sparkle above the bottom-right taskbar",
                self._badge_toggle,
            )
        )
        sys_lay.addWidget(self._make_divider())

        self._desktop_toggle = self._register_toggle(is_desktop_shortcut_enabled())
        self._desktop_toggle.toggled.connect(self._on_desktop_toggled)
        sys_lay.addWidget(
            self._make_toggle_row(
                "Desktop Shortcut",
                "Place a Hey Gemini shortcut on your Desktop for quick one-click access",
                self._desktop_toggle,
            )
        )
        sys_lay.addWidget(self._make_divider())

        self._screen_vision_toggle = self._register_toggle(True)
        self._screen_vision_toggle.toggled.connect(self._on_screen_vision_toggled)
        sys_lay.addWidget(
            self._make_toggle_row(
                "Screen Vision",
                "Allow Screen Gemini and Antigravity MCP to capture screenshots (configure area, limit, and blocklist in Settings)",
                self._screen_vision_toggle,
            )
        )
        lay.addWidget(sys_card)

        # 3) Voice Commands Card with per-command enable/disable switches
        cmd_card, cmd_lay = self._make_card()
        cmd_hdr = QHBoxLayout()
        cmd_title = QLabel("Voice Commands")
        cmd_title.setObjectName("SectionTitle")
        cmd_hint = QLabel("Enable or disable individual commands anytime")
        cmd_hint.setObjectName("Muted")
        cmd_hdr.addWidget(cmd_title)
        cmd_hdr.addStretch(1)
        cmd_hdr.addWidget(cmd_hint)
        cmd_lay.addLayout(cmd_hdr)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        for row_idx, (action_key, _, title, desc, _) in enumerate(COMMAND_META):
            tag = QLabel(f'"{title}"')
            tag.setObjectName("CmdTag")
            tag.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            desc_lbl = QLabel(desc)
            desc_lbl.setObjectName("Muted")
            sw = self._register_toggle(True)
            sw.toggled.connect(lambda checked, ak=action_key, tl=title: self._on_command_toggled(ak, tl, checked))
            self._cmd_toggles[action_key] = sw
            self._cmd_tags[action_key] = tag
            grid.addWidget(tag, row_idx, 0)
            grid.addWidget(desc_lbl, row_idx, 1)
            grid.addWidget(sw, row_idx, 2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        grid.setColumnStretch(1, 1)
        cmd_lay.addLayout(grid)
        lay.addWidget(cmd_card)

        lay.addStretch(1)
        return self._wrap_scroll(content)

    def _build_settings_page(self) -> QWidget:
        wrapper = QWidget()
        wrapper_lay = QVBoxLayout(wrapper)
        wrapper_lay.setContentsMargins(0, 0, 0, 0)
        wrapper_lay.setSpacing(0)

        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(24, 22, 24, 16)
        lay.setSpacing(16)

        header = QLabel("Settings & Commands")
        header.setObjectName("PageTitle")
        lay.addWidget(header)

        # 1) Audio & Detection Card
        audio_card, audio_lay = self._make_card()
        audio_title = QLabel("Audio & Detection")
        audio_title.setObjectName("SectionTitle")
        audio_lay.addWidget(audio_title)

        mic_row = QHBoxLayout()
        mic_row.setSpacing(10)
        mic_lbl = QLabel("Input Microphone")
        mic_lbl.setFixedWidth(150)
        self._mic_combo = QComboBox()
        self._mic_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        refresh_mic_btn = QPushButton("Refresh")
        refresh_mic_btn.setObjectName("SecondaryBtn")
        refresh_mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_mic_btn.clicked.connect(self._refresh_microphones)
        mic_row.addWidget(mic_lbl)
        mic_row.addWidget(self._mic_combo, 1)
        mic_row.addWidget(refresh_mic_btn)
        audio_lay.addLayout(mic_row)

        cd_row = QHBoxLayout()
        cd_row.setSpacing(10)
        cd_lbl = QLabel("Trigger Cooldown (s)")
        cd_lbl.setFixedWidth(150)
        self._cooldown_spin = QDoubleSpinBox()
        self._cooldown_spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self._cooldown_spin.setRange(0.5, 30.0)
        self._cooldown_spin.setSingleStep(0.5)
        self._cooldown_spin.setDecimals(1)
        self._cooldown_spin.setFixedWidth(96)
        cd_hint = QLabel("Minimum seconds between consecutive voice triggers")
        cd_hint.setObjectName("Muted")
        cd_hint.setWordWrap(True)
        cd_row.addWidget(cd_lbl)
        cd_row.addWidget(self._cooldown_spin)
        cd_row.addWidget(cd_hint, 1)
        audio_lay.addLayout(cd_row)

        audio_lay.addWidget(self._make_divider())

        vol_row = QHBoxLayout()
        vol_row.setSpacing(10)
        vol_lbl = QLabel("Notification Volume")
        vol_lbl.setFixedWidth(150)
        self._vol_slider = QSlider(Qt.Orientation.Horizontal)
        self._vol_slider.setRange(0, 100)
        self._vol_slider.valueChanged.connect(lambda v: self._vol_val_lbl.setText(f"{v}%"))
        self._vol_val_lbl = QLabel("30%")
        self._vol_val_lbl.setFixedWidth(38)
        self._vol_val_lbl.setObjectName("Muted")
        preview_btn = QPushButton("Preview")
        preview_btn.setObjectName("SecondaryBtn")
        preview_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        preview_btn.clicked.connect(self._preview_sound)
        vol_row.addWidget(vol_lbl)
        vol_row.addWidget(self._vol_slider, 1)
        vol_row.addWidget(self._vol_val_lbl)
        vol_row.addWidget(preview_btn)
        audio_lay.addLayout(vol_row)

        audio_lay.addWidget(self._make_divider())

        self._near_miss_toggle = self._register_toggle(True)
        audio_lay.addWidget(
            self._make_toggle_row(
                "Log Near-Miss Phrases",
                "Write similar phrases to heygemini.log to help tune custom wake phrases. Warning: adding too many custom variations increases mishear / false-trigger risk.",
                self._near_miss_toggle,
            )
        )
        lay.addWidget(audio_card)

        # 2) Button Detection Card
        win_card, win_lay = self._make_card()
        win_title = QLabel("Button Detection")
        win_title.setObjectName("SectionTitle")
        win_lay.addWidget(win_title)

        self._uia_toggle = self._register_toggle(True)
        win_lay.addWidget(
            self._make_toggle_row(
                "Calibration-Free UI Automation",
                "Locate Start/End Voice Mode buttons automatically via Windows UIA (recommended)",
                self._uia_toggle,
            )
        )
        win_lay.addWidget(self._make_divider())

        cal_row = QHBoxLayout()
        cal_row.setSpacing(10)
        cal_info = QLabel("Optional OpenCV visual fallback:")
        cal_info.setObjectName("Muted")
        cal_start_btn = QPushButton("Calibrate Start Button")
        cal_start_btn.setObjectName("SecondaryBtn")
        cal_start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cal_start_btn.clicked.connect(self._on_calibrate_start)
        cal_stop_btn = QPushButton("Calibrate Stop Button")
        cal_stop_btn.setObjectName("SecondaryBtn")
        cal_stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cal_stop_btn.clicked.connect(self._on_calibrate_stop)
        cal_row.addWidget(cal_info)
        cal_row.addStretch(1)
        cal_row.addWidget(cal_start_btn)
        cal_row.addWidget(cal_stop_btn)
        win_lay.addLayout(cal_row)
        lay.addWidget(win_card)

        # 3) Voice Command Phrases Editor Card
        phrase_card, phrase_lay = self._make_card()
        phrase_hdr = QHBoxLayout()
        phrase_title = QLabel("Voice Command Phrases")
        phrase_title.setObjectName("SectionTitle")
        self._phrase_count_lbl = QLabel("0 phrases")
        self._phrase_count_lbl.setObjectName("Muted")
        phrase_hdr.addWidget(phrase_title)
        phrase_hdr.addStretch(1)
        phrase_hdr.addWidget(self._phrase_count_lbl)
        phrase_lay.addLayout(phrase_hdr)

        pills_row = QHBoxLayout()
        pills_row.setSpacing(6)
        self._phrase_btn_group = QButtonGroup(self)
        self._phrase_btn_group.setExclusive(True)
        for idx, (_, key, title, _, _) in enumerate(COMMAND_META):
            pb = QPushButton(title)
            pb.setObjectName("PillBtn")
            pb.setCheckable(True)
            pb.setCursor(Qt.CursorShape.PointingHandCursor)
            pb.setProperty("phrase_key", key)
            if idx == 0:
                pb.setChecked(True)
            self._phrase_btn_group.addButton(pb, idx)
            pills_row.addWidget(pb)
        pills_row.addStretch(1)
        self._phrase_btn_group.idClicked.connect(self._on_phrase_tab_changed)
        phrase_lay.addLayout(pills_row)

        phrase_hint = QLabel("One phrase per line (lowercase recommended). Saving applies immediately via hot-reload.")
        phrase_hint.setObjectName("Muted")
        phrase_hint.setWordWrap(True)
        phrase_lay.addWidget(phrase_hint)

        self._phrase_editor = QPlainTextEdit()
        self._phrase_editor.setFixedHeight(145)
        self._phrase_editor.textChanged.connect(self._on_phrase_editor_changed)
        phrase_lay.addWidget(self._phrase_editor)
        lay.addWidget(phrase_card)

        # 4) Screen Vision & Privacy Card
        sv_card, sv_lay = self._make_card()
        sv_title = QLabel("Screen Vision & Privacy")
        sv_title.setObjectName("SectionTitle")
        sv_lay.addWidget(sv_title)

        self._open_capture_toggle = self._register_toggle(True)
        sv_lay.addWidget(
            self._make_toggle_row(
                'Capture Pre-Screenshot on "Open Gemini"',
                'Take a screenshot right before "Open Gemini" brings Antigravity to the foreground',
                self._open_capture_toggle,
            )
        )
        sv_lay.addWidget(self._make_divider())

        mode_row = QHBoxLayout()
        mode_row.setSpacing(10)
        mode_lbl = QLabel("Capture Area")
        mode_lbl.setFixedWidth(150)
        self._capture_mode_combo = QComboBox()
        self._capture_mode_combo.addItem("Monitor Under Mouse Cursor (Recommended)", "cursor_monitor")
        self._capture_mode_combo.addItem("Monitor With Active Window", "active_monitor")
        self._capture_mode_combo.addItem("All Connected Monitors", "all_monitors")
        self._capture_mode_combo.addItem("Active Window Only", "active_window")
        mode_row.addWidget(mode_lbl)
        mode_row.addWidget(self._capture_mode_combo, 1)
        sv_lay.addLayout(mode_row)

        max_row = QHBoxLayout()
        max_row.setSpacing(10)
        max_lbl = QLabel("Max Saved Captures")
        max_lbl.setFixedWidth(150)
        self._max_captures_spin = QSpinBox()
        self._max_captures_spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self._max_captures_spin.setRange(1, 100)
        self._max_captures_spin.setValue(15)
        self._max_captures_spin.setFixedWidth(96)
        max_hint = QLabel("Oldest PNG captures are automatically deleted once this limit is exceeded")
        max_hint.setObjectName("Muted")
        max_hint.setWordWrap(True)
        max_row.addWidget(max_lbl)
        max_row.addWidget(self._max_captures_spin)
        max_row.addWidget(max_hint, 1)
        sv_lay.addLayout(max_row)

        sv_lay.addWidget(self._make_divider())

        block_grid = QGridLayout()
        block_grid.setHorizontalSpacing(14)
        block_grid.setVerticalSpacing(6)

        titles_lbl = QLabel("Blocked Sites / Window Titles")
        titles_lbl.setStyleSheet("font-weight: 500;")
        titles_hint = QLabel("One keyword per line (case-insensitive, matches browser tab/window titles)")
        titles_hint.setObjectName("Muted")
        titles_hint.setWordWrap(True)
        self._blocked_titles_edit = QPlainTextEdit()
        self._blocked_titles_edit.setFixedHeight(96)
        self._blocked_titles_edit.setPlaceholderText("InPrivate\nIncognito\nGaranti BBVA\n1Password")

        apps_lbl = QLabel("Blocked Apps (Process Names)")
        apps_lbl.setStyleSheet("font-weight: 500;")
        apps_hint = QLabel("One process name per line (e.g. 1password.exe, keepass.exe)")
        apps_hint.setObjectName("Muted")
        apps_hint.setWordWrap(True)
        self._blocked_apps_edit = QPlainTextEdit()
        self._blocked_apps_edit.setFixedHeight(96)
        self._blocked_apps_edit.setPlaceholderText("1password.exe\nkeepass.exe\nbitwarden.exe")

        block_grid.addWidget(titles_lbl, 0, 0)
        block_grid.addWidget(apps_lbl, 0, 1)
        block_grid.addWidget(titles_hint, 1, 0)
        block_grid.addWidget(apps_hint, 1, 1)
        block_grid.addWidget(self._blocked_titles_edit, 2, 0)
        block_grid.addWidget(self._blocked_apps_edit, 2, 1)
        block_grid.setColumnStretch(0, 1)
        block_grid.setColumnStretch(1, 1)
        sv_lay.addLayout(block_grid)

        lay.addWidget(sv_card)

        lay.addStretch(1)

        # Sticky Save Footer Bar
        footer = QFrame()
        footer.setObjectName("Card")
        footer.setStyleSheet("QFrame#Card { border-radius: 0px; border-left: none; border-right: none; border-bottom: none; }")
        foot_lay = QHBoxLayout(footer)
        foot_lay.setContentsMargins(24, 12, 24, 12)
        foot_lay.setSpacing(10)

        open_json_btn = QPushButton("Open config.json")
        open_json_btn.setObjectName("SecondaryBtn")
        open_json_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_json_btn.clicked.connect(lambda: os.startfile(str(self.config_path)))

        revert_btn = QPushButton("Revert")
        revert_btn.setObjectName("SecondaryBtn")
        revert_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        revert_btn.clicked.connect(self._revert_settings)

        save_btn = QPushButton("Save & Apply")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.clicked.connect(self._save_settings)

        foot_lay.addWidget(open_json_btn)
        foot_lay.addStretch(1)
        foot_lay.addWidget(revert_btn)
        foot_lay.addWidget(save_btn)

        wrapper_lay.addWidget(self._wrap_scroll(content), 1)
        wrapper_lay.addWidget(footer)
        return wrapper

    def _build_logs_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(12)

        hdr = QHBoxLayout()
        title = QLabel("Live Logs")
        title.setObjectName("PageTitle")
        hdr.addWidget(title)
        hdr.addStretch(1)

        open_log_btn = QPushButton("Open Log File")
        open_log_btn.setObjectName("SecondaryBtn")
        open_log_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_log_btn.clicked.connect(self._open_log_file)

        clear_log_btn = QPushButton("Clear Log")
        clear_log_btn.setObjectName("SecondaryBtn")
        clear_log_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_log_btn.clicked.connect(self._clear_log_file)

        hdr.addWidget(open_log_btn)
        hdr.addWidget(clear_log_btn)
        lay.addLayout(hdr)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)
        self._log_filter_group = QButtonGroup(self)
        self._log_filter_group.setExclusive(True)
        for idx, (fid, flabel) in enumerate([("all", "All"), ("commands", "Commands"), ("near_miss", "Near-Miss")]):
            btn = QPushButton(flabel)
            btn.setObjectName("PillBtn")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setProperty("filter_id", fid)
            if idx == 0:
                btn.setChecked(True)
            self._log_filter_group.addButton(btn, idx)
            filter_row.addWidget(btn)
        self._log_filter_group.idClicked.connect(self._on_log_filter_changed)

        filter_row.addStretch(1)
        auto_lbl = QLabel("Auto-scroll")
        auto_lbl.setObjectName("Muted")
        self._autoscroll_toggle = self._register_toggle(True)
        filter_row.addWidget(auto_lbl)
        filter_row.addWidget(self._autoscroll_toggle)
        lay.addLayout(filter_row)

        self._log_view = QPlainTextEdit()
        self._log_view.setReadOnly(True)
        self._log_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        lay.addWidget(self._log_view, 1)
        return page

    def _build_captures_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(12)

        hdr = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("Captures")
        title.setObjectName("PageTitle")
        self._captures_count_lbl = QLabel("0 / 15 saved")
        self._captures_count_lbl.setObjectName("Muted")
        title_col.addWidget(title)
        title_col.addWidget(self._captures_count_lbl)
        hdr.addLayout(title_col)
        hdr.addStretch(1)

        refresh_btn = QPushButton("Refresh")
        refresh_btn.setObjectName("SecondaryBtn")
        refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_btn.clicked.connect(lambda: self._refresh_captures(force=True))

        open_dir_btn = QPushButton("Open Folder")
        open_dir_btn.setObjectName("SecondaryBtn")
        open_dir_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_dir_btn.clicked.connect(self._open_captures_folder)

        self._clear_captures_btn = QPushButton("Clear All")
        self._clear_captures_btn.setObjectName("DangerBtn")
        self._clear_captures_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear_captures_btn.clicked.connect(self._clear_all_captures)

        hdr.addWidget(refresh_btn)
        hdr.addWidget(open_dir_btn)
        hdr.addWidget(self._clear_captures_btn)
        lay.addLayout(hdr)

        body = QHBoxLayout()
        body.setSpacing(14)

        self._capture_list = QListWidget()
        self._capture_list.setObjectName("CaptureList")
        self._capture_list.setFixedWidth(250)
        self._capture_list.currentRowChanged.connect(self._on_capture_selected)
        self._capture_list.itemDoubleClicked.connect(lambda _item: self._open_selected_capture())
        body.addWidget(self._capture_list)

        preview_card, preview_lay = self._make_card()
        self._capture_preview_lbl = QLabel("No screenshots captured yet.\nSay \"Screen Gemini\" or \"Open Gemini\" to capture your screen.")
        self._capture_preview_lbl.setObjectName("CapturePreview")
        self._capture_preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._capture_preview_lbl.setWordWrap(True)
        self._capture_preview_lbl.setMinimumHeight(240)
        self._capture_preview_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        preview_lay.addWidget(self._capture_preview_lbl, 1)

        self._capture_meta_lbl = QLabel("Select a capture from the list to inspect or open it.")
        self._capture_meta_lbl.setObjectName("Muted")
        self._capture_meta_lbl.setWordWrap(True)
        preview_lay.addWidget(self._capture_meta_lbl)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self._open_img_btn = QPushButton("Open Image")
        self._open_img_btn.setObjectName("PrimaryBtn")
        self._open_img_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_img_btn.clicked.connect(self._open_selected_capture)

        self._reveal_img_btn = QPushButton("Show in Explorer")
        self._reveal_img_btn.setObjectName("SecondaryBtn")
        self._reveal_img_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._reveal_img_btn.clicked.connect(self._reveal_selected_capture)

        self._delete_img_btn = QPushButton("Delete")
        self._delete_img_btn.setObjectName("DangerBtn")
        self._delete_img_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._delete_img_btn.clicked.connect(self._delete_selected_capture)

        btn_row.addWidget(self._open_img_btn)
        btn_row.addWidget(self._reveal_img_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self._delete_img_btn)
        preview_lay.addLayout(btn_row)

        body.addWidget(preview_card, 1)
        lay.addLayout(body, 1)
        self._set_capture_actions_enabled(False)
        return page

    # --- Theme & Navigation ---

    def _apply_theme(self) -> None:
        self.setStyleSheet(build_stylesheet(self._dark))
        for sw in self._toggles:
            sw.set_dark_mode(self._dark)
        self._theme_btn.setText("Switch to Light Theme" if self._dark else "Switch to Dark Theme")
        try:
            _set_windows_titlebar_theme(int(self.winId()), self._dark)
        except Exception:
            pass

    def _toggle_theme(self) -> None:
        self._dark = not self._dark
        self._apply_theme()
        try:
            cfg = self._load_config()
            cfg["ui_theme"] = "dark" if self._dark else "light"
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2, ensure_ascii=False)
        except Exception as exc:
            logger.debug("Could not persist theme setting: %s", exc)

    def _switch_page(self, idx: int) -> None:
        self._stack.setCurrentIndex(idx)
        if idx == 2:
            self._poll_logs(force=True)
        elif idx == 3:
            self._refresh_captures(force=True)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._selected_capture_pixmap is not None and self._stack.currentIndex() == 3:
            self._render_selected_capture_pixmap()

    # --- Window Show / Hide ---

    def show_and_focus(self) -> None:
        self._startup_toggle.set_checked_silent(is_startup_enabled())
        self._desktop_toggle.set_checked_silent(is_desktop_shortcut_enabled())
        self._badge_toggle.set_checked_silent(self.badge.is_visible)
        try:
            cfg = self._load_config()
            self._screen_vision_toggle.set_checked_silent(bool(cfg.get("screen_vision_enabled", True)))
        except Exception:
            pass
        self.showNormal()
        self.raise_()
        self.activateWindow()
        _set_windows_titlebar_theme(int(self.winId()), self._dark)
        self._log_timer.start()
        self._voice_timer.start()
        self._poll_logs(force=True)
        self._poll_voice_active()
        if self._stack.currentIndex() == 3:
            self._refresh_captures(force=True)

    def closeEvent(self, event) -> None:
        # Clicking 'X' hides the panel to system tray while keeping wake-word listening alive
        event.ignore()
        self._log_timer.stop()
        self._voice_timer.stop()
        self.hide()

    # --- Live Status & Dashboard Actions ---

    def _update_status_display(self, state: str) -> None:
        self._state = state
        palette = DARK_PALETTE if self._dark else LIGHT_PALETTE
        meta = {
            "listening": ("Listening for wake words", "Listening", palette["success"]),
            "triggered": ("Command triggered...", "Running...", palette["accent"]),
            "captured": ("Screenshot captured", "Captured", palette["success"]),
            "paused": ("Listening paused", "Paused", palette["muted"]),
            "error": ("Waiting for microphone...", "Mic error", palette["danger"]),
        }
        headline, short, color = meta.get(state, meta["listening"])
        self._status_headline.setText(headline)
        self._side_status_lbl.setText(short)
        self._status_dot.setStyleSheet(f"font-size: 20px; color: {color};")
        self._brand_icon_lbl.setPixmap(pil_to_qpixmap(_render_gemini_badge(30, state, pulse=0.2)))
        self._pause_btn.setText("Resume Listening" if state == "paused" else "Pause Listening")

    def _update_voice_badge(self, active: bool) -> None:
        self._voice_active = active
        palette = DARK_PALETTE if self._dark else LIGHT_PALETTE
        if active:
            self._voice_pill.setText("● Antigravity Voice Mode: ACTIVE")
            self._voice_pill.setStyleSheet(f"color: {palette['accent']}; font-weight: 600; font-size: 12px;")
        else:
            self._voice_pill.setText("Antigravity Voice Mode: Idle")
            self._voice_pill.setStyleSheet(f"color: {palette['muted']}; font-size: 12px;")

    def _poll_voice_active(self) -> None:
        if self.isVisible() and self._stack.currentIndex() == 3:
            self._refresh_captures(force=False)
        if not self.isVisible() or self._voice_poll_busy:
            return
        self._voice_poll_busy = True

        def _worker():
            try:
                active = is_antigravity_voice_active()
                self.voice_state_signal.emit(active)
            finally:
                self._voice_poll_busy = False

        threading.Thread(target=_worker, daemon=True).start()

    def _toggle_pause(self) -> None:
        self.listener.toggle_pause()

    def _on_startup_toggled(self, checked: bool) -> None:
        ok, msg = set_startup_enabled(self.base_dir, checked)
        if not ok:
            self._startup_toggle.set_checked_silent(not checked)
        self._show_toast(msg, is_error=not ok)

    def _on_desktop_toggled(self, checked: bool) -> None:
        ok, msg = set_desktop_shortcut_enabled(self.base_dir, checked)
        if not ok:
            self._desktop_toggle.set_checked_silent(not checked)
        self._show_toast(msg, is_error=not ok)

    def _update_command_tag_style(self, action_key: str, enabled: bool) -> None:
        tag = self._cmd_tags.get(action_key)
        if tag is not None:
            tag.setObjectName("CmdTag" if enabled else "CmdTagDisabled")
            tag.style().unpolish(tag)
            tag.style().polish(tag)

    def _on_command_toggled(self, action_key: str, title: str, checked: bool) -> None:
        self._update_command_tag_style(action_key, checked)
        try:
            cfg = self._load_config()
            enabled_map = dict(DEFAULT_ENABLED_COMMANDS)
            enabled_map.update(cfg.get("enabled_commands") or {})
            enabled_map[action_key] = bool(checked)
            cfg["enabled_commands"] = enabled_map
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2, ensure_ascii=False)
            state_txt = "Enabled" if checked else "Disabled"
            self._show_toast(f'{state_txt} "{title}" command (applied via hot-reload).', is_error=False)
        except Exception as exc:
            self._cmd_toggles[action_key].set_checked_silent(not checked)
            self._update_command_tag_style(action_key, not checked)
            self._show_toast(f"Failed to update command state: {exc}", is_error=True)

    def _on_badge_toggled(self, checked: bool) -> None:
        self.badge.set_visible(checked)
        try:
            cfg = self._load_config()
            cfg["show_overlay_badge"] = bool(checked)
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2, ensure_ascii=False)
        except Exception as exc:
            logger.debug("Could not persist show_overlay_badge: %s", exc)
        self._show_toast("Corner badge shown." if checked else "Corner badge hidden.", is_error=False)

    def _on_screen_vision_toggled(self, checked: bool) -> None:
        try:
            cfg = self._load_config()
            cfg["screen_vision_enabled"] = bool(checked)
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2, ensure_ascii=False)
            self._show_toast(
                "Screen Vision enabled (applied immediately)." if checked else "Screen Vision paused (captures blocked).",
                is_error=False,
            )
        except Exception as exc:
            self._screen_vision_toggle.set_checked_silent(not checked)
            self._show_toast(f"Failed to update Screen Vision: {exc}", is_error=True)

    # --- Settings & Phrases ---

    def _refresh_microphones(self, selected_index: int | None = None) -> None:
        if selected_index is None and self._mic_combo.count() > 0:
            selected_index = self._mic_combo.currentData()
        self._mic_combo.blockSignals(True)
        self._mic_combo.clear()
        self._mic_combo.addItem("System Default Microphone", None)
        try:
            for idx, dev in enumerate(sd.query_devices()):
                if dev["max_input_channels"] > 0 and dev["hostapi"] == 0:
                    label = f"[{idx}] {dev['name']} ({int(dev['default_samplerate'])} Hz)"
                    self._mic_combo.addItem(label, idx)
        except Exception as exc:
            logger.warning("Failed to list microphones: %s", exc)

        chosen_row = 0
        if selected_index is not None:
            for i in range(self._mic_combo.count()):
                if self._mic_combo.itemData(i) == selected_index:
                    chosen_row = i
                    break
        self._mic_combo.setCurrentIndex(chosen_row)
        self._mic_combo.blockSignals(False)

        # Update subtitle on dashboard
        self._status_sub.setText(f"Microphone: {self._mic_combo.currentText()}")

    def _populate_settings_from_config(self, cfg: dict) -> None:
        self._refresh_microphones(selected_index=cfg.get("device_index", None))
        self._cooldown_spin.setValue(float(cfg.get("cooldown_seconds", 6.0)))
        sounds_on = bool(cfg.get("sounds_enabled", cfg.get("play_sound", True)))
        vol_pct = int(round(max(0.0, min(1.0, float(cfg.get("sound_volume", 0.3)))) * 100)) if sounds_on else 0
        self._vol_slider.setValue(vol_pct)
        self._vol_val_lbl.setText(f"{vol_pct}%")
        self._near_miss_toggle.set_checked_silent(bool(cfg.get("log_near_misses", True)))
        self._uia_toggle.set_checked_silent(bool(cfg.get("use_uia", True)))
        self._badge_toggle.set_checked_silent(bool(cfg.get("show_overlay_badge", True)))
        self._screen_vision_toggle.set_checked_silent(bool(cfg.get("screen_vision_enabled", True)))
        self._open_capture_toggle.set_checked_silent(bool(cfg.get("open_gemini_capture_screen", True)))

        desired_mode = str(cfg.get("screen_vision_mode", "cursor_monitor")).strip().lower()
        mode_idx = self._capture_mode_combo.findData(desired_mode)
        self._capture_mode_combo.setCurrentIndex(mode_idx if mode_idx >= 0 else 0)
        self._max_captures_spin.setValue(max(1, min(100, int(cfg.get("screen_vision_max_captures", 15)))))
        blocked_titles = [str(x).strip() for x in (cfg.get("screen_vision_blocked_titles") or []) if str(x).strip()]
        blocked_apps = [str(x).strip() for x in (cfg.get("screen_vision_blocked_apps") or []) if str(x).strip()]
        self._blocked_titles_edit.setPlainText("\n".join(blocked_titles))
        self._blocked_apps_edit.setPlainText("\n".join(blocked_apps))

        enabled_map = dict(DEFAULT_ENABLED_COMMANDS)
        enabled_map.update(cfg.get("enabled_commands") or {})
        for action_key, phrase_key, _, _, defaults in COMMAND_META:
            is_on = bool(enabled_map.get(action_key, True))
            if action_key in self._cmd_toggles:
                self._cmd_toggles[action_key].set_checked_silent(is_on)
                self._update_command_tag_style(action_key, is_on)
            self._phrase_buffers[phrase_key] = [str(p) for p in cfg.get(phrase_key, list(defaults))]
        self._load_active_phrase_into_editor()

    def _load_active_phrase_into_editor(self) -> None:
        phrases = self._phrase_buffers.get(self._active_phrase_key, [])
        self._phrase_editor.blockSignals(True)
        self._phrase_editor.setPlainText("\n".join(phrases))
        self._phrase_editor.blockSignals(False)
        self._phrase_count_lbl.setText(f"{len(phrases)} phrase{'s' if len(phrases) != 1 else ''}")

    def _on_phrase_tab_changed(self, idx: int) -> None:
        self._active_phrase_key = COMMAND_META[idx][1]
        self._load_active_phrase_into_editor()

    def _on_phrase_editor_changed(self) -> None:
        lines = [ln.strip() for ln in self._phrase_editor.toPlainText().splitlines() if ln.strip()]
        self._phrase_buffers[self._active_phrase_key] = lines
        self._phrase_count_lbl.setText(f"{len(lines)} phrase{'s' if len(lines) != 1 else ''}")

    def _preview_sound(self) -> None:
        play_chime(
            "wake",
            base_dir=self.base_dir,
            enabled=True,
            volume=self._vol_slider.value() / 100.0,
        )

    def _revert_settings(self) -> None:
        try:
            self._populate_settings_from_config(self._load_config())
            self._show_toast("Reverted unsaved changes from config.json.", is_error=False)
        except Exception as exc:
            self._show_toast(f"Failed to reload config: {exc}", is_error=True)

    def _save_settings(self) -> None:
        try:
            cfg = self._load_config()
            cfg["device_index"] = self._mic_combo.currentData()
            cfg["cooldown_seconds"] = round(float(self._cooldown_spin.value()), 2)
            vol_pct = self._vol_slider.value()
            cfg["sounds_enabled"] = vol_pct > 0
            cfg["sound_volume"] = round(vol_pct / 100.0, 2)
            cfg["log_near_misses"] = bool(self._near_miss_toggle.isChecked())
            cfg["use_uia"] = bool(self._uia_toggle.isChecked())
            cfg["show_overlay_badge"] = bool(self._badge_toggle.isChecked())
            cfg["screen_vision_enabled"] = bool(self._screen_vision_toggle.isChecked())
            cfg["open_gemini_capture_screen"] = bool(self._open_capture_toggle.isChecked())
            cfg["screen_vision_mode"] = str(self._capture_mode_combo.currentData() or "cursor_monitor")
            cfg["screen_vision_max_captures"] = int(self._max_captures_spin.value())
            cfg["screen_vision_blocked_titles"] = [
                ln.strip() for ln in self._blocked_titles_edit.toPlainText().splitlines() if ln.strip()
            ]
            cfg["screen_vision_blocked_apps"] = [
                ln.strip() for ln in self._blocked_apps_edit.toPlainText().splitlines() if ln.strip()
            ]
            cfg["ui_theme"] = "dark" if self._dark else "light"

            enabled_map = {
                ak: bool(self._cmd_toggles[ak].isChecked())
                for ak, _, _, _, _ in COMMAND_META
                if ak in self._cmd_toggles
            }
            if enabled_map:
                cfg["enabled_commands"] = enabled_map

            for _, phrase_key, _, _, _ in COMMAND_META:
                phrases = [p.strip() for p in self._phrase_buffers.get(phrase_key, []) if p.strip()]
                if phrases:
                    cfg[phrase_key] = phrases

            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2, ensure_ascii=False)

            self._status_sub.setText(f"Microphone: {self._mic_combo.currentText()}")
            if self._stack.currentIndex() == 3:
                self._refresh_captures(force=True)
            self._show_toast("Settings saved — live hot-reload applied.", is_error=False)
        except Exception as exc:
            self._show_toast(f"Failed to save config.json: {exc}", is_error=True)

    def _on_external_config_reload(self, new_cfg: dict) -> None:
        if "show_overlay_badge" in new_cfg:
            desired = bool(new_cfg["show_overlay_badge"])
            self._badge_toggle.set_checked_silent(desired)
        if "screen_vision_enabled" in new_cfg:
            self._screen_vision_toggle.set_checked_silent(bool(new_cfg["screen_vision_enabled"]))
        if "open_gemini_capture_screen" in new_cfg:
            self._open_capture_toggle.set_checked_silent(bool(new_cfg["open_gemini_capture_screen"]))
        if "screen_vision_mode" in new_cfg:
            mode_idx = self._capture_mode_combo.findData(str(new_cfg["screen_vision_mode"]).strip().lower())
            if mode_idx >= 0:
                self._capture_mode_combo.setCurrentIndex(mode_idx)
        if "screen_vision_max_captures" in new_cfg:
            try:
                self._max_captures_spin.setValue(max(1, min(100, int(new_cfg["screen_vision_max_captures"]))))
            except Exception:
                pass
            if self._stack.currentIndex() == 3:
                self._refresh_captures(force=True)
        if "screen_vision_blocked_titles" in new_cfg and isinstance(new_cfg["screen_vision_blocked_titles"], list):
            self._blocked_titles_edit.setPlainText(
                "\n".join(str(x).strip() for x in new_cfg["screen_vision_blocked_titles"] if str(x).strip())
            )
        if "screen_vision_blocked_apps" in new_cfg and isinstance(new_cfg["screen_vision_blocked_apps"], list):
            self._blocked_apps_edit.setPlainText(
                "\n".join(str(x).strip() for x in new_cfg["screen_vision_blocked_apps"] if str(x).strip())
            )
        if "enabled_commands" in new_cfg and isinstance(new_cfg["enabled_commands"], dict):
            for action_key, _, _, _, _ in COMMAND_META:
                if action_key in new_cfg["enabled_commands"] and action_key in self._cmd_toggles:
                    is_on = bool(new_cfg["enabled_commands"][action_key])
                    self._cmd_toggles[action_key].set_checked_silent(is_on)
                    self._update_command_tag_style(action_key, is_on)

    # --- Live Logs ---

    def _poll_logs(self, force: bool = False) -> None:
        if not self.isVisible() and not force:
            return
        if not self.log_file.exists():
            if force:
                self._log_lines_all.clear()
                self._log_offset = 0
                self._log_view.setPlainText("(No log entries yet)")
            return

        try:
            size = self.log_file.stat().st_size
            if size < self._log_offset or force:
                raw = self.log_file.read_text(encoding="utf-8", errors="replace")
                self._log_offset = size
                self._log_lines_all = raw.splitlines()[-600:]
                self._render_log_view()
            elif size > self._log_offset:
                with open(self.log_file, "rb") as f:
                    f.seek(self._log_offset)
                    chunk = f.read().decode("utf-8", errors="replace")
                self._log_offset = size
                new_lines = chunk.splitlines()
                if new_lines:
                    self._log_lines_all.extend(new_lines)
                    if len(self._log_lines_all) > 800:
                        self._log_lines_all = self._log_lines_all[-600:]
                    self._render_log_view()
        except Exception:
            pass

    def _filter_log_lines(self) -> list[str]:
        if self._log_filter == "commands":
            return [ln for ln in self._log_lines_all if "Command " in ln or "ignored '" in ln or "hot-reloaded" in ln]
        if self._log_filter == "near_miss":
            return [ln for ln in self._log_lines_all if "Near-miss" in ln]
        return self._log_lines_all

    def _render_log_view(self) -> None:
        filtered = self._filter_log_lines()
        text = "\n".join(filtered) if filtered else "(No matching log entries)"
        sb = self._log_view.verticalScrollBar()
        prev_val = sb.value()
        self._log_view.setPlainText(text)
        if self._autoscroll_toggle.isChecked():
            sb.setValue(sb.maximum())
        else:
            sb.setValue(min(prev_val, sb.maximum()))

    def _on_log_filter_changed(self, idx: int) -> None:
        btn = self._log_filter_group.button(idx)
        if btn is not None:
            self._log_filter = str(btn.property("filter_id") or "all")
            self._render_log_view()

    def _open_log_file(self) -> None:
        if self.log_file.exists():
            os.startfile(str(self.log_file))

    def _clear_log_file(self) -> None:
        try:
            self.log_file.write_text("", encoding="utf-8")
            self._log_lines_all.clear()
            self._log_offset = 0
            self._render_log_view()
            self._show_toast("Log file cleared.", is_error=False)
        except Exception as exc:
            self._show_toast(f"Could not clear log: {exc}", is_error=True)

    # --- Captures Gallery ---

    def _set_capture_actions_enabled(self, enabled: bool) -> None:
        self._open_img_btn.setEnabled(enabled)
        self._reveal_img_btn.setEnabled(enabled)
        self._delete_img_btn.setEnabled(enabled)

    def _format_capture_source(self, path: Path, meta: dict) -> str:
        src = str(meta.get("source") or "").lower()
        if src == "screen_gemini" or path.name.startswith("screen_cmd_"):
            return "Screen Gemini"
        if src == "open_gemini" or path.name.startswith("wake_"):
            return "Open Gemini"
        if src == "mcp":
            return "MCP Live"
        if src == "cli_test":
            return "Test Capture"
        return "Capture"

    def _refresh_captures(self, force: bool = False) -> None:
        image_exts = {".png", ".jpg", ".jpeg"}
        files: list[Path] = []
        if self._captures_dir.exists():
            files = [
                p for p in self._captures_dir.iterdir()
                if p.is_file() and p.suffix.lower() in image_exts
            ]
            files.sort(key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True)

        sig = tuple((p.name, p.stat().st_mtime_ns, p.stat().st_size) for p in files)
        if not force and sig == self._captures_signature:
            return
        self._captures_signature = sig

        try:
            max_cap = int(self._load_config().get("screen_vision_max_captures", 15))
        except Exception:
            max_cap = 15

        self._captures_count_lbl.setText(f"{len(files)} / {max_cap} saved")
        self._clear_captures_btn.setEnabled(bool(files))

        prev_selected_name = self._selected_capture_path.name if self._selected_capture_path else None
        self._capture_items = []
        self._capture_list.blockSignals(True)
        self._capture_list.clear()

        selected_row = 0
        for idx, img_path in enumerate(files):
            meta: dict = {}
            meta_path = img_path.with_suffix(".json")
            if meta_path.exists():
                try:
                    meta = json.loads(meta_path.read_text(encoding="utf-8"))
                except Exception:
                    meta = {}
            stat = img_path.stat()
            dt = datetime.fromtimestamp(stat.st_mtime)
            source_lbl = self._format_capture_source(img_path, meta)
            out_size = meta.get("output_size")
            res_txt = f"{out_size[0]}x{out_size[1]}" if isinstance(out_size, list) and len(out_size) == 2 else ""
            size_kb = max(1, stat.st_size // 1024)
            win = meta.get("cursor_window") or meta.get("active_window") or {}
            proc = str(win.get("process") or "")
            detail_parts = [p for p in (res_txt, f"{size_kb} KB", proc) if p]
            item_text = f"{source_lbl}  ({dt.strftime('%H:%M:%S')})\n" + " · ".join(detail_parts)

            entry = {
                "path": img_path,
                "meta": meta,
                "source": source_lbl,
                "time_str": dt.strftime("%Y-%m-%d %H:%M:%S"),
                "res_txt": res_txt,
                "size_kb": size_kb,
            }
            self._capture_items.append(entry)
            item = QListWidgetItem(item_text)
            item.setToolTip(str(img_path))
            self._capture_list.addItem(item)
            if prev_selected_name and img_path.name == prev_selected_name:
                selected_row = idx

        self._capture_list.blockSignals(False)

        if self._capture_items:
            self._capture_list.setCurrentRow(selected_row)
            self._on_capture_selected(selected_row)
        else:
            self._selected_capture_pixmap = None
            self._selected_capture_path = None
            self._capture_preview_lbl.setPixmap(QPixmap())
            self._capture_preview_lbl.setText(
                'No screenshots captured yet.\nSay "Screen Gemini" or "Open Gemini" to capture your screen.'
            )
            self._capture_meta_lbl.setText(
                f"Captures are stored locally in captures/ (auto-pruned after {max_cap})."
            )
            self._set_capture_actions_enabled(False)

    def _render_selected_capture_pixmap(self) -> None:
        if self._selected_capture_pixmap is None or self._selected_capture_pixmap.isNull():
            return
        avail = self._capture_preview_lbl.contentsRect().size()
        target_w = max(240, avail.width() - 12)
        target_h = max(160, avail.height() - 12)
        scaled = self._selected_capture_pixmap.scaled(
            QSize(target_w, target_h),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._capture_preview_lbl.setText("")
        self._capture_preview_lbl.setPixmap(scaled)

    def _on_capture_selected(self, row: int) -> None:
        if row < 0 or row >= len(self._capture_items):
            self._selected_capture_pixmap = None
            self._selected_capture_path = None
            self._set_capture_actions_enabled(False)
            return

        entry = self._capture_items[row]
        img_path: Path = entry["path"]
        meta: dict = entry["meta"]
        self._selected_capture_path = img_path

        pix = QPixmap(str(img_path))
        if pix.isNull():
            self._selected_capture_pixmap = None
            self._capture_preview_lbl.setPixmap(QPixmap())
            self._capture_preview_lbl.setText(f"Could not load image preview for {img_path.name}.")
        else:
            self._selected_capture_pixmap = pix
            self._render_selected_capture_pixmap()

        win = meta.get("cursor_window") or meta.get("active_window") or {}
        title = str(win.get("title") or "").strip()
        proc = str(win.get("process") or "").strip()
        mode = str(meta.get("mode") or "")
        info_parts = [
            img_path.name,
            entry["source"],
            entry["time_str"],
            entry["res_txt"] or f"{pix.width()}x{pix.height()}" if not pix.isNull() else "",
            f"{entry['size_kb']} KB",
            mode,
        ]
        line1 = " · ".join(p for p in info_parts if p)
        line2 = f'Window: "{title}" ({proc})' if (title or proc) else ""
        self._capture_meta_lbl.setText(f"{line1}\n{line2}".strip())
        self._set_capture_actions_enabled(True)

    def _open_captures_folder(self) -> None:
        self._captures_dir.mkdir(parents=True, exist_ok=True)
        os.startfile(str(self._captures_dir))

    def _open_selected_capture(self) -> None:
        if self._selected_capture_path and self._selected_capture_path.exists():
            os.startfile(str(self._selected_capture_path))

    def _reveal_selected_capture(self) -> None:
        if self._selected_capture_path and self._selected_capture_path.exists():
            subprocess.Popen(
                ["explorer", f"/select,{self._selected_capture_path}"],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )

    def _delete_selected_capture(self) -> None:
        if not self._selected_capture_path:
            return
        try:
            name = self._selected_capture_path.name
            self._selected_capture_path.unlink(missing_ok=True)
            self._selected_capture_path.with_suffix(".json").unlink(missing_ok=True)
            self._selected_capture_path = None
            self._refresh_captures(force=True)
            self._show_toast(f"Deleted {name}.", is_error=False)
        except Exception as exc:
            self._show_toast(f"Failed to delete capture: {exc}", is_error=True)

    def _clear_all_captures(self) -> None:
        if not self._captures_dir.exists():
            return
        removed = 0
        try:
            for p in list(self._captures_dir.iterdir()):
                if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".json"} and not p.name.startswith("."):
                    p.unlink(missing_ok=True)
                    if p.suffix.lower() in {".png", ".jpg", ".jpeg"}:
                        removed += 1
            self._selected_capture_path = None
            self._selected_capture_pixmap = None
            self._refresh_captures(force=True)
            self._show_toast(f"Cleared {removed} screenshot{'s' if removed != 1 else ''}.", is_error=False)
        except Exception as exc:
            self._show_toast(f"Failed to clear captures: {exc}", is_error=True)

    # --- Toast Feedback ---

    def _show_toast(self, message: str, is_error: bool = False) -> None:
        palette = DARK_PALETTE if self._dark else LIGHT_PALETTE
        bg = palette["danger_soft"] if is_error else palette["success_soft"]
        fg = palette["danger"] if is_error else palette["success"]
        self._toast_lbl.setText(message)
        self._toast_lbl.setStyleSheet(
            f"background-color: {bg}; color: {fg}; font-weight: 600; font-size: 12px; border-top: 1px solid {palette['border']};"
        )
        self._toast_lbl.setVisible(True)
        QTimer.singleShot(3500, lambda: self._toast_lbl.setVisible(False))
