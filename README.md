# Hey Gemini — Hands-Free Wake Word for Antigravity Voice Mode

Listens locally and offline to your microphone on Windows using [Vosk](https://alphacephei.com/vosk/) to control the Antigravity desktop app hands-free:

- **"Hey Gemini"** — Starts Voice Mode and returns you to your previous window in under a second (minimizing Antigravity; audio only, no screenshot).
- **"Open Gemini"** — Captures a pre-switch screenshot, starts Voice Mode, and keeps Antigravity open in the foreground; if Voice Mode is already active while Antigravity is minimized or in the background, captures the screen and brings Antigravity back to the front without interrupting Voice Mode.
- **"Screen Gemini"** — Captures the monitor under your mouse cursor at full native lossless PNG resolution right before switching windows, starts Voice Mode in the background (returning to your window), and plays a soft shutter chime + corner badge flash. If Voice Mode is already active, captures a fresh screenshot immediately without interrupting Voice Mode.
- **"Stop Gemini"** — Ends the active Voice Mode session and keeps Antigravity visible on screen *(only active during Voice Mode)*.
- **"Sleep Gemini"** — If Voice Mode is active, ends it and minimizes Antigravity; if Voice Mode is off and Antigravity is open, minimizes it immediately.
- **"Close Gemini"** — Gracefully closes the Antigravity app *(ignored if Antigravity isn't running)*.

## Features

- **100% offline wake-word detection** — Runs locally with `vosk-model-small-en-us-0.15`; no API keys or cloud speech services required.
- **Full hands-free lifecycle** — Start in background (`Hey Gemini`), start on screen (`Open Gemini`), stop voice on screen (`Stop Gemini`), stop & minimize (`Sleep Gemini`), or close Antigravity (`Close Gemini`).
- **Active voice & app guard** — Inspects Windows WASAPI microphone sessions (`heygemini/voice/audio_guard.py`) and Antigravity window state so `Hey` / `Open` are ignored while Voice Mode is already active, `Stop` only runs during Voice Mode, `Sleep` stops voice (if on) and minimizes open windows, and `Close` only runs when Antigravity is actually open.
- **Zero-calibration UI Automation + OpenCV fallback** — Locates the `Start Voice mode` and `End Voice mode` buttons directly via Windows UI Automation (`heygemini/automation/uia_finder.py`) with no setup required, automatically falling back to DPI-aware OpenCV template matching if calibrated.
- **Live config hot-reload** — Changes saved to `config.json` (phrases, cooldown, volume, badge visibility, microphone) take effect automatically without restarting Hey Gemini.
- **Unified Desktop Control Panel & System Tray** — Native Qt 6 control panel (`PySide6-Essentials`, `heygemini/ui/window.py`) with Dark/Light themes, single-instance protection, live status & voice-mode indicator, microphone picker, voice-command phrase editor, live log viewer, Captures gallery, and one-click Windows Startup & Desktop shortcut toggles.
- **Corner Gemini emblem & soft audio cues** — Displays a small, click-through Gemini sparkle emblem in the bottom-right corner while active and plays gentle non-blocking WAV chimes (`assets/sounds/`).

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
5. Register the `heygemini_screen` MCP server and install both global Antigravity skills (`heygemini-screen` and `heygemini-ignore`)
6. Automatically remove `setup.bat` once installation succeeds so no one-time installer clutter remains

### 2. Launch Hey Gemini

- Double-click **`HeyGemini.vbs`** to open the **Hey Gemini Control Panel** and start listening.
- Closing the window (`X`) minimizes Hey Gemini to the **system tray** so wake-word listening keeps running in the background; click the tray icon (or run `HeyGemini.vbs` again) to reopen the panel.
- Enable **Run at Windows Startup** or create a **Desktop Shortcut** directly from the **Dashboard** tab (Windows Startup launches silently in the tray with `--background`).

### 3. Optional OpenCV Button Calibration (Fallback)

Hey Gemini finds Antigravity's **Start Voice mode** and **End Voice mode** buttons automatically via **Windows UI Automation** (`use_uia: true`), so no calibration is required. If you ever want an OpenCV visual fallback, use the **Calibrate Start Button** / **Calibrate Stop Button** actions under **Settings & Commands**.

## Control Panel, Corner Emblem & System Tray

The native Qt 6 Control Panel includes four tabs:
- **Dashboard:** Live listening & Antigravity Voice Mode status, Pause/Resume, quick Start/Stop test triggers, switches for Windows Startup, Corner Badge, Desktop Shortcut, and Screen Vision, plus per-command enable toggles for all 6 voice commands.
- **Settings & Commands:** Live microphone selector, cooldown, chime toggle & volume preview, UIA/window behavior switches, editable phrase lists for all 6 commands (applied immediately via hot-reload), and Dark/Light theme toggle.
- **Live Logs:** Real-time `logs/heygemini.log` viewer with All / Commands / Near-Miss filters and auto-scroll.
- **Captures:** Live screenshot gallery showing saved native PNG captures (newest first) with inline preview, metadata, Open Image, Show in Explorer, Delete, Open Folder, and Clear All actions.

While Hey Gemini is running, a small click-through Gemini sparkle emblem stays visible in the bottom-right corner above the taskbar (glowing when active/triggered and dimmed when paused). Left-click the system tray icon to open the Control Panel, or right-click for quick controls and **Quit**.

## Configuration (`config.json`)

- `wake_phrases`: Phrases that start Voice Mode and return to your previous window (default: `["hey gemini", ...]`).
- `open_phrases`: Phrases that capture a pre-switch screenshot, start Voice Mode, and keep Antigravity open on screen (default: `["open gemini", ...]`).
- `screen_phrases`: Phrases that capture the cursor monitor at native PNG resolution and start Voice Mode in background (or capture a fresh screenshot if Voice Mode is already active, default: `["screen gemini", ...]`).
- `stop_phrases`: Phrases that end active Voice Mode and keep Antigravity visible on screen; ignored while Voice Mode is off (default: `["stop gemini", ...]`).
- `sleep_phrases`: Phrases that end active Voice Mode (if on) and minimize Antigravity immediately (default: `["sleep gemini", ...]`).
- `close_phrases`: Phrases that gracefully close Antigravity when it is running (default: `["close gemini", ...]`).
- `use_uia`: Find Antigravity's Start/End Voice Mode buttons automatically via Windows UI Automation before falling back to OpenCV templates (default: `true`).
- `start_button_names` / `stop_button_names`: Accessible button labels searched by UI Automation (defaults: `["Start Voice mode"]` and `["End Voice mode", "Stop Voice mode"]`).
- `cooldown_seconds`: Minimum seconds between triggers (default: `6.0`).
- `device_index`: Specific microphone index (`null` = Windows default). List available mics with `.venv\Scripts\python.exe app.py --list-mics`.
- `sounds_enabled`: Play soft WAV chimes (`assets/sounds/`) when a voice command is recognized (default: `true`).
- `sound_volume`: Playback volume for command chimes from `0.0` to `1.0` (default: `0.3`).
- `show_overlay_badge`: Show the small floating Gemini emblem in the bottom-right corner while running (default: `true`).
- `overlay_badge_size`: Size of the corner Gemini emblem in pixels (default: `30`).
- `ui_theme`: Control Panel theme (`"dark"` or `"light"`, default: `"dark"`).
- `log_max_mb`: Maximum size of the single `logs/heygemini.log` file in MB before older entries are automatically trimmed (default: `5`).
- `log_keep_mb`: Amount of newest log entries in MB kept when trimming at `log_max_mb` (default: `1`).
- `log_near_misses`: Record near-miss speech phrases in `logs/heygemini.log` to help tune recognition (default: `true`).
- `skip_if_voice_active`: Ignore start triggers while Antigravity is already capturing microphone audio (default: `true`).
- `antigravity_exe`: Path used to launch Antigravity if it isn't running (default: `%LOCALAPPDATA%\Programs\antigravity\Antigravity.exe`).
- `return_to_previous_window`: Return focus to your previous app after clicking Voice Mode (default: `true`).
- `minimize_when_returning`: Minimize Antigravity when returning to your previous window (default: `true`).
- `screen_vision_enabled`: Allow Antigravity and `"Screen Gemini"` to capture your screen (default: `true`). Toggle anytime from the Dashboard, system tray, or `config.json`.
- `open_gemini_capture_screen`: Take a pre-switch screenshot when `"Open Gemini"` is triggered (default: `true`). Configurable from **Settings & Commands > Screen Vision & Privacy**.
- `screen_vision_mode`: Default capture region: `"cursor_monitor"` (monitor under mouse cursor, default), `"active_monitor"`, `"active_window"`, or `"all_monitors"`.
- `screen_vision_max_width`: Optional maximum output width in pixels (`null` = full native monitor resolution, e.g., 2K `2560x1440`, default: `null`).
- `screen_vision_format`: Screenshot image format: lossless `"png"` (default) or `"jpeg"`.
- `screen_vision_jpeg_quality`: JPEG compression quality when `screen_vision_format` is `"jpeg"` (default: `95`).
- `screen_vision_max_captures`: Maximum number of screenshots retained in `captures/` before oldest captures are automatically deleted (default: `15`).
- `screen_vision_blocked_apps`: Optional list of process names/substrings (e.g. `["1password.exe", "keepass"]`) that block screen capture when active or under the cursor (default: `[]`).
- `screen_vision_blocked_titles`: Optional list of case-insensitive window title substrings (e.g. `["InPrivate", "Incognito"]`) that block screen capture when matched (default: `[]`).

## Screen Vision for Antigravity (Any Desktop Window)

Hey Gemini includes a zero-dependency local MCP server (`heygemini/screen/mcp_server.py`) and global skill ([`heygemini-screen`](skills/heygemini-screen/SKILL.md)) so Antigravity can see whatever monitor you point at across any application:

1. Say **"Screen Gemini"** to capture the monitor under your mouse cursor at native lossless PNG resolution before switching windows and starting Voice Mode in the background (or grab a fresh screenshot mid-call without interrupting Voice Mode).
2. **"Open Gemini"** also captures a pre-switch screenshot before bringing Antigravity to the foreground, while **"Hey Gemini"** stays audio-only.
3. Exposes `capture_screen`, `get_wake_screenshot`, and `list_open_windows` tools to Antigravity via `~/.gemini/config/mcp_config.json`, keeping at most 15 captures on disk (FIFO).
4. Installed automatically by `setup.bat`, or anytime via:

```bat
.venv\Scripts\python.exe app.py --install-screen-vision
```

## Recommended Antigravity Skill (Prevent Voice Overlap)

While Antigravity Voice Mode is active, Antigravity's microphone can also hear your local Hey Gemini commands (`"Open Gemini"`, `"Stop Gemini"`, `"Sleep Gemini"`, `"Close Gemini"`, `"Hey Gemini"`) and mistake them for agent instructions.

To tell Antigravity to ignore those 5 standalone commands across all projects, install the included [`heygemini-ignore`](skills/heygemini-ignore/SKILL.md) skill into your global Antigravity skills folder:

```powershell
New-Item -ItemType Directory -Force "$env:USERPROFILE\.gemini\config\skills" | Out-Null
Copy-Item -Recurse -Force "skills\heygemini-ignore" "$env:USERPROFILE\.gemini\config\skills\"
```

The skill takes effect automatically in new Antigravity conversations.

## CLI Options

```bat
.venv\Scripts\python.exe app.py --background       :: Launch silently in the system tray
.venv\Scripts\python.exe app.py --console          :: Run with live console logs
.venv\Scripts\python.exe app.py --calibrate        :: Calibrate the Start Voice button (OpenCV fallback)
.venv\Scripts\python.exe app.py --calibrate-stop   :: Calibrate the Stop Voice button (OpenCV fallback)
.venv\Scripts\python.exe app.py --test-trigger     :: Trigger Antigravity Voice Mode immediately
.venv\Scripts\python.exe app.py --test-stop        :: Test stopping active Voice Mode immediately
.venv\Scripts\python.exe app.py --test-screen-capture :: Test capturing the active monitor for Screen Vision
.venv\Scripts\python.exe app.py --install-screen-vision :: Register heygemini_screen MCP & global skills in Antigravity
.venv\Scripts\python.exe app.py --uninstall-screen-vision :: Remove heygemini_screen MCP & skill from Antigravity
.venv\Scripts\python.exe app.py --list-mics        :: Print available Windows input microphones
```

## License

[MIT](LICENSE)
