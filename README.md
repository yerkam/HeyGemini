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
- **Full hands-free lifecycle** — Start in background (`Hey Gemini`), start on screen (`Open Gemini`), capture screen & start (`Screen Gemini`), stop voice on screen (`Stop Gemini`), stop & minimize (`Sleep Gemini`), or close Antigravity (`Close Gemini`).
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
- **Settings & Commands:** Live microphone selector, cooldown, chime volume preview, UIA/OpenCV calibration, editable phrase lists for all 6 commands, **Screen Vision & Privacy** card (`Open Gemini` pre-screenshot toggle, capture area selector, max saved captures limit, blocked sites/titles & apps), and Dark/Light theme toggle.
- **Live Logs:** Real-time `logs/heygemini.log` viewer with All / Commands / Near-Miss filters and auto-scroll.
- **Captures:** Live screenshot gallery showing saved native PNG captures (newest first) with inline preview, metadata, Open Image, Show in Explorer, Delete, Open Folder, and Clear All actions.

While Hey Gemini is running, a small click-through Gemini sparkle emblem stays visible in the bottom-right corner above the taskbar (glowing when active/triggered, flashing emerald when a screenshot is captured, and dimmed when paused). Left-click the system tray icon to open the Control Panel, or right-click for quick controls and **Quit**.

> For a complete list of `config.json` keys and defaults, see **[Configuration Reference](docs/CONFIGURATION.md)**.

## Screen Vision for Antigravity (Any Desktop Window)

Hey Gemini includes a zero-dependency local MCP server (`heygemini/screen/mcp_server.py`), `PreInvocation` hook (`heygemini/screen/hook.py`), global rule (`~/.gemini/config/GEMINI.md`), and global skill ([`heygemini-screen`](skills/heygemini-screen/SKILL.md)) so Antigravity can inspect whatever monitor or window you point at across any desktop application:

1. Say **"Screen Gemini"** to capture your configured screen area (default: monitor under your mouse cursor) at full native lossless PNG resolution before switching windows and starting Voice Mode in the background (or grab a fresh screenshot mid-call without interrupting Voice Mode), with shutter chime + emerald corner badge confirmation.
2. **"Open Gemini"** optionally captures a pre-switch screenshot (configurable in **Settings & Commands > Screen Vision & Privacy**) before bringing Antigravity to the foreground, while **"Hey Gemini"** stays audio-only.
3. Exposes `capture_screen`, `get_wake_screenshot`, and `list_open_windows` tools to Antigravity via `~/.gemini/config/mcp_config.json`, respects your privacy blocklists (`screen_vision_blocked_titles` / `screen_vision_blocked_apps`), and retains the newest captures in `captures/` (default `15`, FIFO).
4. Installed automatically by `setup.bat`, or anytime via:

```bat
.venv\Scripts\python.exe app.py --install-screen-vision
```

## Recommended Antigravity Skill (Prevent Voice Overlap)

While Antigravity Voice Mode is active, Antigravity's microphone can also hear your local Hey Gemini commands (`"Hey Gemini"`, `"Open Gemini"`, `"Screen Gemini"`, `"Stop Gemini"`, `"Sleep Gemini"`, `"Close Gemini"`) and mistake them for agent instructions.

`setup.bat` (and `app.py --install-screen-vision`) installs the included [`heygemini-ignore`](skills/heygemini-ignore/SKILL.md) skill, global rule, and PreInvocation hook automatically. You can also copy the skill manually into your global Antigravity skills folder:

```powershell
New-Item -ItemType Directory -Force "$env:USERPROFILE\.gemini\config\skills" | Out-Null
Copy-Item -Recurse -Force "skills\heygemini-ignore" "$env:USERPROFILE\.gemini\config\skills\"
```

The skill takes effect automatically in new Antigravity conversations.

## Project Structure

```text
HeyGemini/
├── app.py                  # Thin CLI / desktop entrypoint
├── HeyGemini.vbs           # Windowless Windows launcher
├── setup.bat               # One-click installer (removes itself after successful setup)
├── config.example.json     # Default configuration template
├── docs/CONFIGURATION.md   # Full config.json reference
├── assets/                 # App icon and synthesized WAV chimes
├── skills/                 # Bundled Antigravity skills (heygemini-ignore, heygemini-screen)
└── heygemini/
    ├── main.py             # Application lifecycle, system tray, and CLI
    ├── antigravity.py      # MCP server, PreInvocation hook, global rule, and skill installer
    ├── voice/              # listener.py, audio_guard.py, sound_fx.py
    ├── screen/             # capture.py, mcp_server.py, hook.py
    ├── automation/         # window_trigger.py, uia_finder.py, shortcuts.py
    └── ui/                 # window.py, overlay_badge.py
```

## CLI Options

```bat
.venv\Scripts\python.exe app.py --background              :: Launch silently in the system tray
.venv\Scripts\python.exe app.py --console                 :: Run with live console logs
.venv\Scripts\python.exe app.py --calibrate               :: Calibrate the Start Voice button (OpenCV fallback)
.venv\Scripts\python.exe app.py --calibrate-stop          :: Calibrate the Stop Voice button (OpenCV fallback)
.venv\Scripts\python.exe app.py --test-trigger            :: Trigger Antigravity Voice Mode immediately
.venv\Scripts\python.exe app.py --test-stop               :: Test stopping active Voice Mode immediately
.venv\Scripts\python.exe app.py --test-screen-capture     :: Test capturing a screenshot using configured Screen Vision settings
.venv\Scripts\python.exe app.py --install-screen-vision   :: Register MCP server, PreInvocation hook, global rule & skills
.venv\Scripts\python.exe app.py --uninstall-screen-vision :: Remove MCP server, PreInvocation hook, global rule & screen skill
.venv\Scripts\python.exe app.py --list-mics               :: Print available Windows input microphones
```

## License

[MIT](LICENSE)
