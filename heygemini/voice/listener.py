import difflib
import json
import logging
import os
import queue
import re
import threading
import time
from pathlib import Path
from typing import Callable

import sounddevice as sd
import vosk

from heygemini.automation.window_trigger import get_antigravity_state, is_antigravity_foreground
from heygemini.voice.audio_guard import is_antigravity_voice_active
from heygemini.voice.sound_fx import SoundPlayer, play_sound_cue

vosk.SetLogLevel(-1)

logger = logging.getLogger("HeyGemini")


_WAKE_PREFIXES = {
    "hey", "he", "hi", "a", "eh", "ay", "ey", "oh",
    "ok", "okay", "the", "they", "say", "way", "pay", "may",
}
_OPEN_PREFIXES = {"open", "opened", "opening", "upon"}
_SCREEN_PREFIXES = {"screen", "screens", "scream", "screening", "screaming"}
_STOP_PREFIXES = {"stop", "stopped", "stopping", "top"}
_SLEEP_PREFIXES = {"sleep", "sleeping", "slept", "slip", "asleep"}
_CLOSE_PREFIXES = {"close", "closed", "closing", "clothes", "clause"}

_WAKE_FUZZY_TARGETS = ("hey gemini", "hey gem in i", "hey jim and i")
_OPEN_FUZZY_TARGETS = ("open gemini", "open gem in i", "open jim and i")
_SCREEN_FUZZY_TARGETS = ("screen gemini", "screen gem in i", "screen jim and i")
_STOP_FUZZY_TARGETS = ("stop gemini", "stop gem in i", "stop jim and i")
_SLEEP_FUZZY_TARGETS = ("sleep gemini", "sleep gem in i", "sleep jim and i")
_CLOSE_FUZZY_TARGETS = ("close gemini", "close gem in i", "close jim and i")

DEFAULT_OPEN_PHRASES = (
    "open gemini",
    "open gem in i",
    "open gem and i",
    "open gem in eye",
    "open gem an eye",
    "open gemma nigh",
    "open gemma nine",
    "open gemma",
    "open jim in i",
    "open jim and i",
    "open jimmy",
    "open germany",
)

DEFAULT_SCREEN_PHRASES = (
    "screen gemini",
    "scream gemini",
    "screen gem in i",
    "screen gem and i",
    "screen gem in eye",
    "screen gem an eye",
    "screen gemma nigh",
    "screen gemma nine",
    "screen gemma",
    "screen jim in i",
    "screen jim and i",
    "screen jimmy",
    "screen germany",
)

DEFAULT_STOP_PHRASES = (
    "stop gemini",
    "stop gem in i",
    "stop gem and i",
    "stop gem in eye",
    "stop gem an eye",
    "stop gemma nigh",
    "stop gemma nine",
    "stop gemma",
    "stop jim in i",
    "stop jim and i",
    "stop jimmy",
    "stop germany",
    "top gemini",
)

DEFAULT_SLEEP_PHRASES = (
    "sleep gemini",
    "slip gemini",
    "sleep gem in i",
    "sleep gem and i",
    "sleep gem in eye",
    "sleep gem an eye",
    "sleep gemma nigh",
    "sleep gemma nine",
    "sleep gemma",
    "sleep jim in i",
    "sleep jim and i",
    "sleep jimmy",
    "sleep germany",
)

DEFAULT_CLOSE_PHRASES = (
    "close gemini",
    "closed gemini",
    "close gem in i",
    "close gem and i",
    "close gem in eye",
    "close gem an eye",
    "close gemma nigh",
    "close gemma nine",
    "close gemma",
    "close jim in i",
    "close jim and i",
    "close jimmy",
    "close germany",
    "clothes gemini",
)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip()


def _matches_phrase_group(
    text: str,
    phrases: list[str],
    prefixes: set[str],
    fuzzy_targets: tuple[str, ...],
) -> str | None:
    norm = _normalize(text)
    if not norm:
        return None
    padded = f" {norm} "
    for phrase in phrases:
        p = _normalize(phrase)
        if p and f" {p} " in padded:
            return p

    words = norm.split()
    # 1) Prefix + fuzzy "gemini"
    for i in range(len(words) - 1):
        if words[i] in prefixes:
            w2 = words[i + 1]
            if w2 == "gemini" or (len(w2) >= 5 and difflib.SequenceMatcher(None, w2, "gemini").ratio() >= 0.78):
                return f"{words[i]} {w2}"

    # 2) Sliding window fuzzy match for 2..4 word chunks (guarded by group prefix so commands never collide)
    for win_size in (2, 3, 4):
        if len(words) < win_size:
            continue
        for i in range(len(words) - win_size + 1):
            if words[i] not in prefixes:
                continue
            chunk = " ".join(words[i : i + win_size])
            for target in fuzzy_targets:
                if difflib.SequenceMatcher(None, chunk, target).ratio() >= 0.83:
                    return chunk

    return None


def _matches_wake_phrase(text: str, phrases: list[str]) -> str | None:
    return _matches_phrase_group(text, phrases, _WAKE_PREFIXES, _WAKE_FUZZY_TARGETS)


def _matches_open_phrase(text: str, phrases: list[str]) -> str | None:
    return _matches_phrase_group(text, phrases, _OPEN_PREFIXES, _OPEN_FUZZY_TARGETS)


def _matches_screen_phrase(text: str, phrases: list[str]) -> str | None:
    return _matches_phrase_group(text, phrases, _SCREEN_PREFIXES, _SCREEN_FUZZY_TARGETS)


def _matches_stop_phrase(text: str, phrases: list[str]) -> str | None:
    return _matches_phrase_group(text, phrases, _STOP_PREFIXES, _STOP_FUZZY_TARGETS)


def _matches_sleep_phrase(text: str, phrases: list[str]) -> str | None:
    return _matches_phrase_group(text, phrases, _SLEEP_PREFIXES, _SLEEP_FUZZY_TARGETS)


def _matches_close_phrase(text: str, phrases: list[str]) -> str | None:
    return _matches_phrase_group(text, phrases, _CLOSE_PREFIXES, _CLOSE_FUZZY_TARGETS)


DEFAULT_ENABLED_COMMANDS: dict[str, bool] = {
    "wake": True,
    "open": True,
    "screen": True,
    "stop_voice": True,
    "sleep_voice": True,
    "close_app": True,
}


def detect_command(
    text: str,
    wake_phrases: list[str],
    open_phrases: list[str],
    stop_phrases: list[str],
    close_phrases: list[str],
    sleep_phrases: list[str] | None = None,
    screen_phrases: list[str] | None = None,
    enabled_commands: dict[str, bool] | None = None,
) -> tuple[str, str] | None:
    """Return (action, matched_phrase) or None.

    Actions: 'close_app', 'sleep_voice', 'stop_voice', 'screen', 'open', 'wake'.
    """
    enabled = enabled_commands or DEFAULT_ENABLED_COMMANDS
    if enabled.get("close_app", True):
        matched = _matches_close_phrase(text, close_phrases)
        if matched:
            return ("close_app", matched)
    if sleep_phrases and enabled.get("sleep_voice", True):
        matched = _matches_sleep_phrase(text, sleep_phrases)
        if matched:
            return ("sleep_voice", matched)
    if enabled.get("stop_voice", True):
        matched = _matches_stop_phrase(text, stop_phrases)
        if matched:
            return ("stop_voice", matched)
    if screen_phrases and enabled.get("screen", True):
        matched = _matches_screen_phrase(text, screen_phrases)
        if matched:
            return ("screen", matched)
    if enabled.get("open", True):
        matched = _matches_open_phrase(text, open_phrases)
        if matched:
            return ("open", matched)
    if enabled.get("wake", True):
        matched = _matches_wake_phrase(text, wake_phrases)
        if matched:
            return ("wake", matched)
    return None


def is_action_allowed(
    action: str,
    voice_active: bool,
    skip_if_voice_active: bool = True,
    app_running: bool = True,
    has_open_window: bool = True,
    is_foreground: bool = False,
    screen_vision_enabled: bool = True,
) -> tuple[bool, str]:
    """Enforce Voice Mode, Screen Vision, and app-state guards for all 6 voice commands."""
    if action == "wake":
        if skip_if_voice_active and voice_active:
            return False, "Antigravity Voice Mode is already active"
        return True, ""
    if action == "open":
        if skip_if_voice_active and voice_active and is_foreground:
            return False, "Antigravity is already open and focused with Voice Mode active"
        return True, ""
    if action == "screen":
        if not screen_vision_enabled:
            return False, "Screen Vision is currently disabled"
        return True, ""
    if action == "stop_voice":
        if not voice_active:
            return False, "Antigravity Voice Mode is not active"
        return True, ""
    if action == "sleep_voice":
        if not app_running:
            return False, "Antigravity is not running"
        if not voice_active and not has_open_window:
            return False, "Antigravity is already minimized and Voice Mode is off"
        return True, ""
    if action == "close_app":
        if not app_running:
            return False, "Antigravity is not running"
        return True, ""
    return True, ""


def play_chime(
    action: str = "wake",
    base_dir: Path | None = None,
    enabled: bool = True,
    volume: float = 0.3,
) -> None:
    play_sound_cue(action=action, base_dir=base_dir, enabled=enabled, volume=volume)


class WakeWordListener:
    def __init__(
        self,
        config_path: Path,
        base_dir: Path,
        on_wake: Callable[[str, str], None],
        on_status: Callable[[str], None] | None = None,
        on_config_reload: Callable[[dict], None] | None = None,
    ) -> None:
        self.config_path = config_path
        self.base_dir = base_dir
        self.on_wake = on_wake
        self.on_status = on_status
        self.on_config_reload = on_config_reload

        self._stop_event = threading.Event()
        self._paused_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_trigger_ts = 0.0
        self._model: vosk.Model | None = None
        self._loaded_model_path: Path | None = None
        self._sound_player = SoundPlayer(base_dir)

    @property
    def is_paused(self) -> bool:
        return self._paused_event.is_set()

    def pause(self) -> None:
        self._paused_event.set()
        logger.info("Listening paused.")
        if self.on_status:
            self.on_status("paused")

    def resume(self) -> None:
        self._paused_event.clear()
        logger.info("Listening resumed.")
        if self.on_status:
            self.on_status("listening")

    def toggle_pause(self) -> bool:
        if self.is_paused:
            self.resume()
            return False
        self.pause()
        return True

    def load_config(self) -> dict:
        with open(self.config_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="WakeWordLoop", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def _get_config_signature(self) -> tuple[int, int] | None:
        try:
            st = os.stat(self.config_path)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def _extract_runtime_settings(self, config: dict) -> dict:
        raw_enabled = config.get("enabled_commands") or {}
        enabled_commands = {
            k: bool(raw_enabled.get(k, default_val))
            for k, default_val in DEFAULT_ENABLED_COMMANDS.items()
        }
        return {
            "model_path": str(config.get("model_path", "models/vosk-model-small-en-us-0.15")),
            "sample_rate": int(config.get("sample_rate", 16000)),
            "device_index": config.get("device_index", None),
            "wake_phrases": list(config.get("wake_phrases", ["hey gemini"])),
            "open_phrases": list(config.get("open_phrases", DEFAULT_OPEN_PHRASES)),
            "screen_phrases": list(config.get("screen_phrases", DEFAULT_SCREEN_PHRASES)),
            "stop_phrases": list(config.get("stop_phrases", DEFAULT_STOP_PHRASES)),
            "sleep_phrases": list(config.get("sleep_phrases", DEFAULT_SLEEP_PHRASES)),
            "close_phrases": list(config.get("close_phrases", DEFAULT_CLOSE_PHRASES)),
            "enabled_commands": enabled_commands,
            "cooldown": float(config.get("cooldown_seconds", 6.0)),
            "sounds_enabled": bool(config.get("sounds_enabled", config.get("play_sound", True))),
            "sound_volume": float(config.get("sound_volume", 0.3)),
            "skip_if_voice_active": bool(config.get("skip_if_voice_active", True)),
            "screen_vision_enabled": bool(config.get("screen_vision_enabled", True)),
            "log_near_misses": bool(config.get("log_near_misses", True)),
        }

    def _ensure_model(self, config: dict) -> vosk.Model:
        model_path = (self.base_dir / config.get("model_path", "models/vosk-model-small-en-us-0.15")).resolve()
        if self._model is not None and self._loaded_model_path == model_path:
            return self._model
        if not model_path.exists():
            raise FileNotFoundError(
                f"Vosk model not found: {model_path}. Run setup.bat first to download it."
            )
        logger.info("Loading speech model: %s", model_path)
        self._model = vosk.Model(str(model_path))
        self._loaded_model_path = model_path
        logger.info("Speech model ready.")
        return self._model

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                config = self.load_config()
                config_sig = self._get_config_signature()
                last_failed_sig: tuple[int, int] | None = None
                settings = self._extract_runtime_settings(config)
                model = self._ensure_model(config)
                sample_rate = settings["sample_rate"]
                device_index = settings["device_index"]

                rec = vosk.KaldiRecognizer(model, sample_rate)
                audio_q: queue.Queue[bytes] = queue.Queue(maxsize=40)

                def callback(indata, frames, time_info, status):
                    if status:
                        logger.debug("Audio stream warning: %s", status)
                    if not self._paused_event.is_set():
                        try:
                            audio_q.put_nowait(bytes(indata))
                        except queue.Full:
                            pass

                dev_info = sd.query_devices(device_index, "input")
                logger.info("Listening on microphone: %s (sr=%d)", dev_info["name"], sample_rate)
                if self.on_status and not self.is_paused:
                    self.on_status("listening")

                last_config_check = time.monotonic()

                with sd.RawInputStream(
                    samplerate=sample_rate,
                    blocksize=4000,
                    device=device_index,
                    dtype="int16",
                    channels=1,
                    callback=callback,
                ):
                    while not self._stop_event.is_set():
                        # Hot-reload config.json periodically without interrupting listening
                        now_check = time.monotonic()
                        if now_check - last_config_check >= 0.75:
                            last_config_check = now_check
                            cur_sig = self._get_config_signature()
                            if cur_sig is not None and cur_sig != config_sig and cur_sig != last_failed_sig:
                                try:
                                    new_cfg = self.load_config()
                                    new_settings = self._extract_runtime_settings(new_cfg)
                                except Exception as exc:
                                    last_failed_sig = cur_sig
                                    logger.warning(
                                        "Config file changed but could not be parsed (%s); keeping active settings.",
                                        exc,
                                    )
                                else:
                                    config_sig = cur_sig
                                    last_failed_sig = None
                                    if self.on_config_reload:
                                        try:
                                            self.on_config_reload(new_cfg)
                                        except Exception as exc:
                                            logger.warning("Config reload callback failed: %s", exc)

                                    stream_changed = (
                                        new_settings["device_index"] != settings["device_index"]
                                        or new_settings["sample_rate"] != settings["sample_rate"]
                                        or new_settings["model_path"] != settings["model_path"]
                                    )
                                    if stream_changed:
                                        logger.info(
                                            "Config hot-reloaded (mic/model changed); restarting audio stream..."
                                        )
                                        break

                                    settings = new_settings
                                    logger.info(
                                        "Config hot-reloaded from config.json (cooldown=%.1fs, volume=%.2f).",
                                        settings["cooldown"],
                                        settings["sound_volume"],
                                    )

                        try:
                            data = audio_q.get(timeout=0.3)
                        except queue.Empty:
                            continue

                        if self._paused_event.is_set():
                            continue

                        is_final = rec.AcceptWaveform(data)
                        if is_final:
                            res = json.loads(rec.Result())
                            text = res.get("text", "")
                        else:
                            partial = json.loads(rec.PartialResult())
                            text = partial.get("partial", "")

                        detected = detect_command(
                            text,
                            wake_phrases=settings["wake_phrases"],
                            open_phrases=settings["open_phrases"],
                            screen_phrases=settings["screen_phrases"],
                            stop_phrases=settings["stop_phrases"],
                            sleep_phrases=settings["sleep_phrases"],
                            close_phrases=settings["close_phrases"],
                            enabled_commands=settings["enabled_commands"],
                        )

                        if settings["log_near_misses"] and is_final and text and not detected:
                            low = text.lower()
                            if any(
                                tok in low
                                for tok in (
                                    "gem", "jim", "hey", "open", "screen", "scream",
                                    "stop", "sleep", "slip", "close", "germ",
                                )
                            ):
                                logger.info("Near-miss phrase heard: '%s'", text)

                        if detected:
                            action, matched = detected
                            now = time.monotonic()
                            if now - self._last_trigger_ts >= settings["cooldown"]:
                                rec.Reset()
                                # Drain queued audio so the same utterance doesn't re-trigger
                                while not audio_q.empty():
                                    try:
                                        audio_q.get_nowait()
                                    except queue.Empty:
                                        break

                                voice_active = is_antigravity_voice_active()
                                app_running, has_open_window = (
                                    get_antigravity_state()
                                    if action in ("sleep_voice", "close_app")
                                    else (True, True)
                                )
                                is_fg = is_antigravity_foreground() if action == "open" and voice_active else False
                                allowed, reason = is_action_allowed(
                                    action,
                                    voice_active=voice_active,
                                    skip_if_voice_active=settings["skip_if_voice_active"],
                                    app_running=app_running,
                                    has_open_window=has_open_window,
                                    is_foreground=is_fg,
                                    screen_vision_enabled=settings["screen_vision_enabled"],
                                )
                                if not allowed:
                                    logger.info(
                                        "%s; ignored '%s' (%s) trigger.",
                                        reason,
                                        matched,
                                        action,
                                    )
                                    continue

                                self._last_trigger_ts = now
                                logger.info(
                                    "Command detected [%s]: '%s' (heard: '%s')",
                                    action,
                                    matched,
                                    text,
                                )
                                if settings["sounds_enabled"]:
                                    self._sound_player.play(
                                        action=action,
                                        volume=settings["sound_volume"],
                                        enabled=settings["sounds_enabled"],
                                    )
                                if self.on_status:
                                    self.on_status("triggered")
                                threading.Thread(
                                    target=self._fire_callback,
                                    args=(action, matched),
                                    daemon=True,
                                ).start()

            except Exception as exc:
                logger.warning("Microphone error or disconnected: %s. Retrying in 3s...", exc)
                if self.on_status:
                    self.on_status("error")
                for _ in range(30):
                    if self._stop_event.is_set():
                        break
                    time.sleep(0.1)

    def _fire_callback(self, action: str, matched: str) -> None:
        try:
            self.on_wake(action, matched)
        except Exception as exc:
            logger.exception("Command callback failed: %s", exc)
        finally:
            time.sleep(1.5)
            if self.on_status and not self._stop_event.is_set():
                self.on_status("paused" if self.is_paused else "listening")
