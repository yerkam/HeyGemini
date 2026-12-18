# Configuration Reference (`config.json`)

Hey Gemini loads settings from `config.json` (created from `config.example.json` during setup) and applies most edits automatically via live hot-reload without restarting.

## Voice Commands

- `enabled_commands`: Per-command enable switches (`wake`, `open`, `screen`, `stop_voice`, `sleep_voice`, `close_app`, all default `true`).
- `wake_phrases`: Phrases that start Voice Mode and return to your previous window (default: `["hey gemini", ...]`).
- `open_phrases`: Phrases that capture a pre-switch screenshot (when enabled), start Voice Mode, and keep Antigravity open on screen (default: `["open gemini", ...]`).
- `screen_phrases`: Phrases that capture the cursor monitor at native PNG resolution and start Voice Mode in the background, or capture a fresh screenshot if Voice Mode is already active (default: `["screen gemini", ...]`).
- `stop_phrases`: Phrases that end active Voice Mode and keep Antigravity visible on screen; ignored while Voice Mode is off (default: `["stop gemini", ...]`).
- `sleep_phrases`: Phrases that end active Voice Mode (if on) and minimize Antigravity immediately (default: `["sleep gemini", ...]`).
- `close_phrases`: Phrases that gracefully close Antigravity when it is running (default: `["close gemini", ...]`).

## Audio & Detection

- `model_path`: Path to the offline Vosk speech model directory (default: `"models/vosk-model-small-en-us-0.15"`).
- `device_index`: Specific microphone index (`null` = Windows default). List available mics with `.venv\Scripts\python.exe app.py --list-mics`.
- `sample_rate`: Audio capture sample rate in Hz (default: `16000`).
- `cooldown_seconds`: Minimum seconds between consecutive voice triggers (default: `6.0`).
- `sounds_enabled`: Play soft WAV chimes (`assets/sounds/`) when a voice command is recognized (default: `true`).
- `sound_volume`: Playback volume for command chimes from `0.0` to `1.0` (default: `0.3`).
- `skip_if_voice_active`: Ignore `Hey Gemini` / focused `Open Gemini` start triggers while Antigravity is already capturing microphone audio (default: `true`).

## Window Automation & UI Automation

- `antigravity_exe`: Path used to launch Antigravity if it isn't running (default: `%LOCALAPPDATA%\Programs\antigravity\Antigravity.exe`).
- `use_uia`: Find Antigravity's Start/End Voice Mode buttons automatically via Windows UI Automation before falling back to OpenCV templates (default: `true`).
- `start_button_names` / `stop_button_names`: Accessible button labels searched by UI Automation (defaults: `["Start Voice mode"]` and `["End Voice mode", "Stop Voice mode"]`).
- `return_to_previous_window`: Return focus to your previous app after clicking Voice Mode (default: `true`).
- `minimize_when_returning`: Minimize Antigravity when returning to your previous window (default: `true`).
- `restore_mouse_position`: Restore cursor position after clicking Antigravity's Voice Mode button (default: `true`).
- `ready_wait_seconds` / `launch_wait_seconds` / `poll_interval_seconds`: Timing thresholds while waiting for Antigravity UI buttons to appear.

### OpenCV Fallback & Shortcut Options

- `trigger_mode`: `"auto"` (UIA first, then OpenCV template fallback) or `"shortcut"` (send `shortcut` hotkey directly).
- `shortcut`: Key sequence sent when `trigger_mode` is `"shortcut"` (default: `["ctrl", "m"]`).
- `template_path` / `stop_template_path`: Paths to optional OpenCV button templates (`assets/voice_button.png`, `assets/stop_voice_button.png`).
- `template_threshold`: Minimum OpenCV match confidence from `0.0` to `1.0` (default: `0.78`).
- `fallback_to_offset`: Allow clicking saved window-relative offsets when UIA/OpenCV matching fails (default: `false`).
- `button_calibration` / `stop_button_calibration`: Window-relative offsets (`dx_from_right`, `dy_from_bottom`, `template_size`) saved by `--calibrate` / `--calibrate-stop`.

## Screen Vision & Privacy

- `screen_vision_enabled`: Allow Antigravity and `"Screen Gemini"` to capture your screen (default: `true`). Toggle anytime from the Dashboard, system tray, or `config.json`.
- `open_gemini_capture_screen`: Take a pre-switch screenshot when `"Open Gemini"` is triggered (default: `true`). Configurable from **Settings & Commands > Screen Vision & Privacy**.
- `screen_vision_mode`: Default capture region: `"cursor_monitor"` (monitor under mouse cursor, default), `"active_monitor"`, `"active_window"`, or `"all_monitors"`.
- `screen_vision_max_width`: Optional maximum output width in pixels (`null` = full native monitor resolution, e.g., `2560x1440`, default: `null`).
- `screen_vision_format`: Screenshot image format: lossless `"png"` (default) or `"jpeg"`.
- `screen_vision_jpeg_quality`: JPEG compression quality when `screen_vision_format` is `"jpeg"` (default: `95`).
- `screen_vision_max_captures`: Maximum number of screenshots retained in `captures/` before oldest captures are automatically deleted (default: `15`).
- `screen_vision_blocked_apps`: Optional list of process names/substrings (e.g. `["1password.exe", "keepass"]`) that block screen capture when active or under the cursor (default: `[]`).
- `screen_vision_blocked_titles`: Optional list of case-insensitive window title substrings (e.g. `["InPrivate", "Incognito"]`) that block screen capture when matched (default: `[]`).

## Interface & Logging

- `ui_theme`: Control Panel theme (`"dark"` or `"light"`, default: `"dark"`).
- `show_overlay_badge`: Show the small floating Gemini emblem in the bottom-right corner while running (default: `true`).
- `overlay_badge_size`: Size of the corner Gemini emblem in pixels (default: `30`).
- `log_max_mb`: Maximum size of `logs/heygemini.log` in MB before older entries are trimmed (default: `5`).
- `log_keep_mb`: Amount of newest log entries in MB kept when trimming (default: `1`).
- `log_near_misses`: Record near-miss speech phrases in `logs/heygemini.log` to help tune recognition (default: `true`).
