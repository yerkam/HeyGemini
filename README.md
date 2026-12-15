# Hey Gemini — Hands-Free Wake Word for Antigravity Voice Mode

Listens locally and offline to your microphone on Windows using [Vosk](https://alphacephei.com/vosk/) to control the Antigravity desktop app hands-free:

- **"Hey Gemini"** — Starts Voice Mode and returns you to your previous window in under a second (minimizing Antigravity).
- **"Open Gemini"** — Starts Voice Mode and keeps Antigravity open in the foreground.
- **"Stop Gemini"** — Ends the active Voice Mode session and keeps Antigravity visible on screen *(only active during Voice Mode)*.
- **"Sleep Gemini"** — If Voice Mode is active, ends it and minimizes Antigravity; if Voice Mode is off and Antigravity is open, minimizes it immediately.
- **"Close Gemini"** — Gracefully closes the Antigravity app *(ignored if Antigravity isn't running)*.

## Features

- **100% offline wake-word detection** — Runs locally with `vosk-model-small-en-us-0.15`; no API keys or cloud speech services required.
- **Full hands-free lifecycle** — Start in background (`Hey Gemini`), start on screen (`Open Gemini`), stop voice on screen (`Stop Gemini`), stop & minimize (`Sleep Gemini`), or close Antigravity (`Close Gemini`).
- **Active voice & app guard** — Inspects Windows WASAPI microphone sessions (`audio_guard.py`) and Antigravity window state so `Hey` / `Open` are ignored while Voice Mode is already active, `Stop` only runs during Voice Mode, `Sleep` stops voice (if on) and minimizes open windows, and `Close` only runs when Antigravity is actually open.
- **DPI-aware OpenCV button matching** — Works even if you move or resize the Antigravity window.
- **Corner Gemini emblem & soft audio cues** — Displays a small, click-through Gemini sparkle emblem in the bottom-right corner while active, plays gentle non-blocking WAV chimes (`assets/sounds/`), and provides full controls in the Windows system tray.

## Requirements

- **Windows 10 / 11**
- **Python 3.10+** (added to `PATH`)
- **Antigravity** desktop app installed

## Quick Start

### 1. Run One-Click Setup

Double-click **`setup.bat`** (or run it from a terminal). It will automatically:
1. Create a local `.venv` virtual environment
2. Install dependencies from `requirements.txt`
3. Create your local `config.json` from `config.example.json`
4. Download and extract the offline Vosk model (`vosk-model-small-en-us-0.15`, ~40 MB) into `models/`

### 2. One-Time Button Calibration

1. Open **Antigravity**, make sure Voice Mode is **OFF**, and leave the prompt input **empty** (so the circular **Start Voice mode** soundwave button is visible).
2. Double-click **`calibrate.bat`**.
3. Within 5 seconds, hover your mouse directly over the **Start Voice mode** button and hold still to save `assets/voice_button.png`.
4. When prompted, turn Voice Mode **ON** and hover over the **Stop / End Voice mode** button to save `assets/stop_voice_button.png` (needed for **"Stop Gemini"** and **"Sleep Gemini"**). You can also run stop-button calibration separately from the system tray or via `calibrate.bat --stop`.

### 3. Start Listening

- **With console logs (for testing):** double-click **`start.bat`**
- **Silent background mode (system tray only):** double-click **`start_background.vbs`**
- **Auto-start with Windows:** double-click **`toggle_startup.bat`** (run it again to remove from Startup)

## Corner Emblem & System Tray

While Hey Gemini is running, a small click-through Gemini sparkle emblem stays visible in the bottom-right corner above the taskbar (glowing when active/triggered and dimmed when paused) so you always know at a glance that wake-word listening is on.

Right-click the system tray icon to pause/resume listening, toggle the corner badge, recalibrate the Start or Stop voice button, run a manual test trigger, open `config.json`, or inspect `logs/heygemini.log`.

## Configuration (`config.json`)

- `wake_phrases`: Phrases that start Voice Mode and return to your previous window (default: `["hey gemini", ...]`).
- `open_phrases`: Phrases that start Voice Mode and keep Antigravity open on screen instead of minimizing (default: `["open gemini", ...]`).
- `stop_phrases`: Phrases that end active Voice Mode and keep Antigravity visible on screen; ignored while Voice Mode is off (default: `["stop gemini", ...]`).
- `sleep_phrases`: Phrases that end active Voice Mode (if on) and minimize Antigravity immediately (default: `["sleep gemini", ...]`).
- `close_phrases`: Phrases that gracefully close Antigravity when it is running (default: `["close gemini", ...]`).
- `cooldown_seconds`: Minimum seconds between triggers (default: `6.0`).
- `device_index`: Specific microphone index (`null` = Windows default). List available mics with `.venv\Scripts\python.exe app.py --list-mics`.
- `sounds_enabled`: Play soft WAV chimes (`assets/sounds/`) when a voice command is recognized (default: `true`).
- `sound_volume`: Playback volume for command chimes from `0.0` to `1.0` (default: `0.3`).
- `show_overlay_badge`: Show the small floating Gemini emblem in the bottom-right corner while running (default: `true`).
- `overlay_badge_size`: Size of the corner Gemini emblem in pixels (default: `30`).
- `log_max_mb`: Maximum size of the single `logs/heygemini.log` file in MB before older entries are automatically trimmed (default: `5`).
- `log_keep_mb`: Amount of newest log entries in MB kept when trimming at `log_max_mb` (default: `1`).
- `log_near_misses`: Record near-miss speech phrases in `logs/heygemini.log` to help tune recognition (default: `true`).
- `skip_if_voice_active`: Ignore start triggers while Antigravity is already capturing microphone audio (default: `true`).
- `antigravity_exe`: Path used to launch Antigravity if it isn't running (default: `%LOCALAPPDATA%\Programs\antigravity\Antigravity.exe`).
- `return_to_previous_window`: Return focus to your previous app after clicking Voice Mode (default: `true`).
- `minimize_when_returning`: Minimize Antigravity when returning to your previous window (default: `true`).

## CLI Options

```bat
.venv\Scripts\python.exe app.py --console          :: Run with live console logs
.venv\Scripts\python.exe app.py --calibrate        :: Calibrate the Start Voice button
.venv\Scripts\python.exe app.py --calibrate-stop   :: Calibrate the Stop Voice button
.venv\Scripts\python.exe app.py --test-trigger     :: Trigger Antigravity Voice Mode immediately
.venv\Scripts\python.exe app.py --test-stop        :: Test stopping active Voice Mode immediately
.venv\Scripts\python.exe app.py --list-mics        :: Print available Windows input microphones
```

## License

[MIT](LICENSE)
