"""Fast Antigravity PreInvocation hook for HeyGemini.

1. Hard-terminates turns whose sole input is one of the 6 standalone HeyGemini desktop
   voice-control commands ('Hey', 'Open', 'Screen', 'Stop', 'Sleep', 'Close Gemini' and
   common speech variants) BEFORE the model is called, preventing unwanted bot responses.
2. When a real user request arrives shortly after 'Screen Gemini' captured a screenshot
   (within 25s, not yet consumed by this conversation), injects a one-time systemMessage so
   Antigravity inspects the fresh capture via heygemini_screen.get_wake_screenshot.
"""

import json
import re
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
CAPTURES_DIR = BASE_DIR / "captures"
CONFIG_PATH = BASE_DIR / "config.json"
STATE_FILE = CAPTURES_DIR / ".hook_state.json"
FRESHNESS_SECONDS = 25.0
_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg"}

_DEFAULT_CONTROL_PHRASES = {
    "hey gemini", "hi gemini", "a gemini", "he gemini", "eh gemini", "ay gemini",
    "the gemini", "ok gemini", "okay gemini", "hey gemma", "hey jimmy", "hey germany",
    "open gemini", "open gemma", "open jimmy", "open germany",
    "screen gemini", "scream gemini", "screen gemma", "screen jimmy", "screen germany",
    "stop gemini", "top gemini", "stop gemma", "stop jimmy", "stop germany",
    "sleep gemini", "slip gemini", "sleep gemma", "sleep jimmy", "sleep germany",
    "close gemini", "closed gemini", "clothes gemini", "close gemma", "close jimmy", "close germany",
}

_PHRASE_KEYS = (
    "wake_phrases",
    "open_phrases",
    "screen_phrases",
    "stop_phrases",
    "sleep_phrases",
    "close_phrases",
)


def _load_config() -> dict:
    if not CONFIG_PATH.exists():
        return {}
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _normalize_text(text: str) -> str:
    cleaned = re.sub(r"[^\w\s]", " ", (text or "").lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _extract_effective_user_text(raw_input: str) -> str:
    """Extract the newest user utterance if wrapped in <talker_agent_context>, else return raw_input."""
    if not raw_input:
        return ""
    if "<talker_agent_context>" in raw_input:
        matches = re.findall(r'user:\s*"([^"]*)"', raw_input)
        if matches:
            return matches[-1]
    return raw_input


def _build_control_phrase_set(cfg: dict) -> set[str]:
    phrases = set(_DEFAULT_CONTROL_PHRASES)
    for key in _PHRASE_KEYS:
        for item in cfg.get(key) or []:
            norm = _normalize_text(str(item))
            if norm:
                phrases.add(norm)
    return phrases


def _is_standalone_control_command(raw_input: str, cfg: dict) -> bool:
    text = _extract_effective_user_text(raw_input)
    norm = _normalize_text(text)
    if not norm:
        return False
    phrases = _build_control_phrase_set(cfg)
    if norm in phrases:
        return True
    # Allow repeated standalone control commands in one utterance (e.g. "open gemini open gemini")
    remaining = norm
    matched_any = False
    for p in sorted(phrases, key=len, reverse=True):
        if not p:
            continue
        pattern = r"(?:^|\s)" + re.escape(p) + r"(?=\s|$)"
        if re.search(pattern, remaining):
            remaining = re.sub(pattern, " ", remaining).strip()
            matched_any = True
    return matched_any and not remaining


def _load_state() -> dict:
    if not STATE_FILE.exists():
        return {}
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_state(state: dict) -> None:
    try:
        CAPTURES_DIR.mkdir(parents=True, exist_ok=True)
        if len(state) > 30:
            state = dict(list(state.items())[-30:])
        STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _find_fresh_screen_cmd() -> tuple[Path, dict, float] | None:
    if not CAPTURES_DIR.exists():
        return None
    candidates = [
        p for p in CAPTURES_DIR.iterdir()
        if p.is_file() and p.name.startswith("screen_cmd_") and p.suffix.lower() in _IMAGE_SUFFIXES
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True)
    newest = candidates[0]
    meta: dict = {}
    meta_path = newest.with_suffix(".json")
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            meta = {}
    captured_epoch = meta.get("captured_epoch")
    if isinstance(captured_epoch, (int, float)):
        age = max(0.0, time.time() - captured_epoch)
    else:
        age = max(0.0, time.time() - newest.stat().st_mtime)
    if age > FRESHNESS_SECONDS:
        return None
    return newest, meta, age


def main() -> None:
    try:
        raw = sys.stdin.read().strip()
        payload = json.loads(raw) if raw else {}
    except Exception:
        sys.stdout.write("{}\n")
        return

    if int(payload.get("invocationNum", 0) or 0) != 0:
        sys.stdout.write("{}\n")
        return

    cfg = _load_config()
    last_user_input = str(payload.get("lastUserInput") or "")

    # 1) Hard-stop standalone HeyGemini control phrases before calling the model
    if _is_standalone_control_command(last_user_input, cfg):
        sys.stdout.write(json.dumps({"terminationBehavior": "terminate"}) + "\n")
        sys.stdout.flush()
        return

    # 2) On real requests shortly after 'Screen Gemini', silently surface the fresh capture
    if not bool(cfg.get("screen_vision_enabled", True)):
        sys.stdout.write("{}\n")
        return

    found = _find_fresh_screen_cmd()
    if not found:
        sys.stdout.write("{}\n")
        return

    img_path, meta, age = found
    conv_id = str(payload.get("conversationId") or "default")
    state = _load_state()
    if state.get(conv_id) == img_path.name:
        sys.stdout.write("{}\n")
        return

    state[conv_id] = img_path.name
    _save_state(state)

    win = meta.get("cursor_window") or meta.get("active_window") or {}
    title = win.get("title") or ""
    proc = win.get("process") or ""
    win_desc = f' ("{title}" / {proc})' if (title or proc) else ""
    msg = (
        f"HeyGemini 'Screen Gemini' captured a fresh native screenshot {age:.1f}s ago{win_desc} "
        f"at {img_path}. Call heygemini_screen's get_wake_screenshot tool right now to inspect "
        "this screenshot before answering the user's request."
    )

    out = {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": msg,
                }
            }
        ]
    }
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
