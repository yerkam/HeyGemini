import io
import logging
import threading
import wave
import winsound
from pathlib import Path

import numpy as np

logger = logging.getLogger("HeyGemini")

SAMPLE_RATE = 44100
SOUNDS_SUBDIR = Path("assets") / "sounds"

ACTION_TO_SOUND: dict[str, str] = {
    "wake": "activate",
    "open": "activate",
    "screen": "screen",
    "stop_voice": "deactivate",
    "sleep_voice": "deactivate",
    "close_app": "close",
}


def _raised_cosine_fade(n_samples: int, fade_in: int, fade_out: int) -> np.ndarray:
    env = np.ones(n_samples, dtype=np.float64)
    fi = min(fade_in, n_samples // 2)
    fo = min(fade_out, n_samples - fi)
    if fi > 0:
        t = np.linspace(0.0, np.pi, fi, endpoint=False)
        env[:fi] = 0.5 * (1.0 - np.cos(t))
    if fo > 0:
        t = np.linspace(0.0, np.pi, fo, endpoint=True)
        env[n_samples - fo :] *= 0.5 * (1.0 + np.cos(t))
    return env


def _synth_glass_note(freq: float, duration_s: float, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Synthesize a warm, non-harsh sine-based glass chime note with gentle harmonics."""
    n = int(round(duration_s * sample_rate))
    t = np.arange(n, dtype=np.float64) / sample_rate

    # Fundamental + 2 soft harmonics with faster high-partial decay for a glassy, rounded tone
    sig = (
        1.00 * np.sin(2.0 * np.pi * freq * t) * np.exp(-t * 7.5)
        + 0.22 * np.sin(2.0 * np.pi * (freq * 2.0) * t) * np.exp(-t * 14.0)
        + 0.06 * np.sin(2.0 * np.pi * (freq * 3.0) * t) * np.exp(-t * 22.0)
    )
    sig *= _raised_cosine_fade(
        n,
        fade_in=int(0.012 * sample_rate),
        fade_out=int(0.035 * sample_rate),
    )
    return sig


def _build_two_note_chime(f1: float, f2: float, note_dur_s: float = 0.16, gap_s: float = 0.095) -> np.ndarray:
    """Blend two overlapping soft chime notes into a smooth ~275 ms cue."""
    n1 = _synth_glass_note(f1, note_dur_s)
    n2 = _synth_glass_note(f2, note_dur_s + 0.02)
    offset = int(round(gap_s * SAMPLE_RATE))
    total = max(len(n1), offset + len(n2))
    mix = np.zeros(total, dtype=np.float64)
    mix[: len(n1)] += n1 * 0.85
    mix[offset : offset + len(n2)] += n2 * 1.00
    mix *= _raised_cosine_fade(total, fade_in=int(0.008 * SAMPLE_RATE), fade_out=int(0.030 * SAMPLE_RATE))
    peak = float(np.max(np.abs(mix))) or 1.0
    return (mix / peak) * 0.90


def _build_soft_thud(duration_s: float = 0.19, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Synthesize a warm, muted single-note downward pop/thud for Close Gemini."""
    n = int(round(duration_s * sample_rate))
    t = np.arange(n, dtype=np.float64) / sample_rate

    # Gentle pitch glide from 460 Hz down to 240 Hz (smooth phase integration, zero clicks)
    f_start = 460.0
    f_end = 240.0
    tau = 0.055
    inst_freq = f_end + (f_start - f_end) * np.exp(-t / tau)
    phase = 2.0 * np.pi * np.cumsum(inst_freq) / sample_rate

    sig = (
        1.00 * np.sin(phase) * np.exp(-t * 14.5)
        + 0.14 * np.sin(2.0 * phase) * np.exp(-t * 28.0)
    )
    sig *= _raised_cosine_fade(
        n,
        fade_in=int(0.010 * sample_rate),
        fade_out=int(0.045 * sample_rate),
    )
    peak = float(np.max(np.abs(sig))) or 1.0
    return (sig / peak) * 0.90


def _build_shutter_chime(sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Synthesize a distinct, crisp camera-shutter double click + bright two-note confirm chime (~260 ms)."""
    click_dur = 0.028
    n_click = int(round(click_dur * sample_rate))
    t_click = np.arange(n_click, dtype=np.float64) / sample_rate
    tap1 = (
        0.85 * np.sin(2.0 * np.pi * 1500.0 * t_click) * np.exp(-t_click * 130.0)
        + 0.55 * np.sin(2.0 * np.pi * 2700.0 * t_click) * np.exp(-t_click * 180.0)
    ) * _raised_cosine_fade(n_click, fade_in=int(0.0015 * sample_rate), fade_out=int(0.008 * sample_rate))

    tap2 = (
        0.85 * np.sin(2.0 * np.pi * 1950.0 * t_click) * np.exp(-t_click * 135.0)
        + 0.50 * np.sin(2.0 * np.pi * 3200.0 * t_click) * np.exp(-t_click * 185.0)
    ) * _raised_cosine_fade(n_click, fade_in=int(0.0015 * sample_rate), fade_out=int(0.008 * sample_rate))

    c1 = _synth_glass_note(880.0, 0.13, sample_rate=sample_rate)   # A5
    c2 = _synth_glass_note(1174.66, 0.16, sample_rate=sample_rate) # D6

    off2 = int(round(0.042 * sample_rate))
    off_c1 = int(round(0.082 * sample_rate))
    off_c2 = int(round(0.145 * sample_rate))
    total = max(off_c2 + len(c2), off_c1 + len(c1))
    mix = np.zeros(total, dtype=np.float64)
    mix[: len(tap1)] += tap1 * 0.85
    mix[off2 : off2 + len(tap2)] += tap2 * 0.90
    mix[off_c1 : off_c1 + len(c1)] += c1 * 0.95
    mix[off_c2 : off_c2 + len(c2)] += c2 * 1.00
    mix *= _raised_cosine_fade(total, fade_in=int(0.002 * sample_rate), fade_out=int(0.025 * sample_rate))
    peak = float(np.max(np.abs(mix))) or 1.0
    return (mix / peak) * 0.96


def _encode_wav_bytes(samples: np.ndarray, sample_rate: int = SAMPLE_RATE) -> bytes:
    clipped = np.clip(samples, -1.0, 1.0)
    pcm16 = (clipped * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


def _write_wav(path: Path, samples: np.ndarray, sample_rate: int = SAMPLE_RATE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_encode_wav_bytes(samples, sample_rate=sample_rate))


def ensure_sound_assets(base_dir: Path, force: bool = False) -> dict[str, Path]:
    """Generate and save soft WAV notification sounds under assets/sounds/ if missing."""
    sounds_dir = base_dir / SOUNDS_SUBDIR
    builders = {
        # Ascending warm perfect fifth: C5 (523 Hz) -> G5 (784 Hz), ~275 ms
        "activate": lambda: _build_two_note_chime(523.25, 783.99, note_dur_s=0.16, gap_s=0.095),
        # Descending calm major third: E5 (659 Hz) -> C5 (523 Hz), ~275 ms
        "deactivate": lambda: _build_two_note_chime(659.25, 523.25, note_dur_s=0.16, gap_s=0.095),
        # Soft camera-shutter tap + bright A5 confirm tone (~165 ms) for Screen Gemini
        "screen": lambda: _build_shutter_chime(),
        # Single soft low pop/thud (~190 ms)
        "close": lambda: _build_soft_thud(duration_s=0.19),
    }
    paths: dict[str, Path] = {}
    for name, builder in builders.items():
        wav_path = sounds_dir / f"{name}.wav"
        if force or not wav_path.exists():
            _write_wav(wav_path, builder())
        paths[name] = wav_path
    return paths


def _load_wav_float64(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    data = np.frombuffer(raw, dtype=np.int16).astype(np.float64) / 32768.0
    return data, sr


class SoundPlayer:
    """Non-blocking, pre-loaded WAV cue player with adjustable volume via WinMM (safe alongside PortAudio)."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir
        self._paths: dict[str, Path] = {}
        self._samples_cache: dict[str, tuple[np.ndarray, int]] = {}
        self._scaled_wav_cache: dict[tuple[str, int], bytes] = {}
        self._play_lock = threading.Lock()
        self.reload()

    def reload(self) -> None:
        self._paths = ensure_sound_assets(self.base_dir, force=False)
        self._samples_cache.clear()
        self._scaled_wav_cache.clear()
        for name, path in self._paths.items():
            try:
                self._samples_cache[name] = _load_wav_float64(path)
            except Exception as exc:
                logger.warning("Failed to preload sound '%s': %s", name, exc)

    def _get_scaled_wav(self, sound_name: str, volume: float) -> bytes | None:
        vol_key = int(round(volume * 100))
        cache_key = (sound_name, vol_key)
        cached = self._scaled_wav_cache.get(cache_key)
        if cached is not None:
            return cached

        entry = self._samples_cache.get(sound_name)
        if entry is None:
            self.reload()
            entry = self._samples_cache.get(sound_name)
        if entry is None:
            return None

        samples, sr = entry
        wav_bytes = _encode_wav_bytes(samples * (vol_key / 100.0), sample_rate=sr)
        if len(self._scaled_wav_cache) > 24:
            self._scaled_wav_cache.clear()
        self._scaled_wav_cache[cache_key] = wav_bytes
        return wav_bytes

    def play(self, action: str = "wake", volume: float = 0.3, enabled: bool = True) -> None:
        if not enabled:
            return
        vol = max(0.0, min(1.0, float(volume)))
        if vol <= 0.0:
            return

        sound_name = ACTION_TO_SOUND.get(action, "activate")
        wav_bytes = self._get_scaled_wav(sound_name, vol)
        if not wav_bytes:
            return

        def _worker() -> None:
            with self._play_lock:
                try:
                    winsound.PlaySound(wav_bytes, winsound.SND_MEMORY | winsound.SND_NODEFAULT)
                except Exception as exc:
                    logger.debug("Sound playback failed for '%s': %s", sound_name, exc)

        threading.Thread(target=_worker, name=f"SoundCue-{sound_name}", daemon=True).start()


_DEFAULT_PLAYER: SoundPlayer | None = None
_DEFAULT_LOCK = threading.Lock()


def play_sound_cue(
    action: str = "wake",
    base_dir: Path | None = None,
    enabled: bool = True,
    volume: float = 0.3,
) -> None:
    """Play a pre-generated soft chime asynchronously without blocking the caller."""
    global _DEFAULT_PLAYER
    if not enabled:
        return
    resolved_dir = base_dir or Path(__file__).resolve().parents[2]
    with _DEFAULT_LOCK:
        if _DEFAULT_PLAYER is None or _DEFAULT_PLAYER.base_dir != resolved_dir:
            _DEFAULT_PLAYER = SoundPlayer(resolved_dir)
        player = _DEFAULT_PLAYER
    player.play(action=action, volume=volume, enabled=enabled)
