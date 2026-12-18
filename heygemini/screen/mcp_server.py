"""Zero-dependency stdio MCP server exposing Windows screen capture to Antigravity."""

import base64
import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from heygemini.screen.capture import (
    DEFAULT_CAPTURE_MODE,
    CaptureBlockedError,
    capture_screen,
    list_visible_windows,
    load_wake_snapshot,
)

CONFIG_PATH = BASE_DIR / "config.json"
CONFIG_EXAMPLE_PATH = BASE_DIR / "config.example.json"

SERVER_INFO = {
    "name": "heygemini_screen",
    "version": "1.1.0",
}

SUPPORTED_PROTOCOL_VERSIONS = {
    "2025-03-26",
    "2024-11-05",
}

TOOLS = [
    {
        "name": "capture_screen",
        "description": (
            "Capture a live native-resolution lossless PNG screenshot of the user's Windows screen "
            "right now (default: the monitor containing the mouse cursor, or configured default) "
            "along with active/cursor window metadata. Works across any desktop app and multi-monitor setups."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "mode": {
                    "type": "string",
                    "enum": ["cursor_monitor", "active_monitor", "active_window", "all_monitors"],
                    "description": (
                        "'cursor_monitor' captures the monitor under the mouse cursor (default), "
                        "'active_monitor' captures the monitor with the foreground window, "
                        "'active_window' captures only the foreground window, "
                        "'all_monitors' captures all connected monitors together."
                    ),
                },
                "max_width": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 7680,
                    "description": (
                        "Optional maximum output width in pixels. Omit or set to 0 to capture at "
                        "the monitor's full native resolution (e.g. 2560x1440) with no downscaling."
                    ),
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_wake_screenshot",
        "description": (
            "Return the latest pre-switch screenshot captured by Hey Gemini when the user said "
            "'Screen Gemini' or 'Open Gemini'. Use this right after 'Screen Gemini' or when "
            "Antigravity is currently covering the user's previous window."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "list_open_windows",
        "description": (
            "List visible top-level Windows desktop applications in Z-order (topmost first) "
            "with window titles, process names, and which window currently has focus."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 50,
                    "default": 20,
                },
            },
            "additionalProperties": False,
        },
    },
]


def _load_config() -> dict:
    path = CONFIG_PATH if CONFIG_PATH.exists() else CONFIG_EXAMPLE_PATH
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _is_screen_vision_enabled(cfg: dict) -> bool:
    return bool(cfg.get("screen_vision_enabled", True))


def _send(payload: dict) -> None:
    line = json.dumps(payload, ensure_ascii=False)
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def _reply_result(req_id, result: dict) -> None:
    _send({"jsonrpc": "2.0", "id": req_id, "result": result})


def _reply_error(req_id, code: int, message: str) -> None:
    _send({"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}})


def _tool_result_text(text: str, is_error: bool = False) -> dict:
    res = {"content": [{"type": "text", "text": text}]}
    if is_error:
        res["isError"] = True
    return res


def _handle_capture_screen(args: dict) -> dict:
    cfg = _load_config()
    if not _is_screen_vision_enabled(cfg):
        return _tool_result_text(
            "Screen Vision is currently disabled in Hey Gemini (screen_vision_enabled=false in config.json). "
            "Inform the user if they want to re-enable it."
        )

    mode = str(args.get("mode") or cfg.get("screen_vision_mode") or DEFAULT_CAPTURE_MODE)
    raw_arg_width = args.get("max_width")
    if raw_arg_width is not None:
        max_width = int(raw_arg_width) or None
    else:
        cfg_width = cfg.get("screen_vision_max_width", None)
        max_width = int(cfg_width) if cfg_width else None
    image_format = str(cfg.get("screen_vision_format", "png"))
    jpeg_quality = int(cfg.get("screen_vision_jpeg_quality", 95))
    max_captures = int(cfg.get("screen_vision_max_captures", 15))

    try:
        img_bytes, meta = capture_screen(
            base_dir=BASE_DIR,
            mode=mode,
            max_width=max_width,
            image_format=image_format,
            jpeg_quality=jpeg_quality,
            max_captures=max_captures,
            prefix="live",
            source="mcp",
            config=cfg,
        )
    except CaptureBlockedError as exc:
        return _tool_result_text(
            f"Screen capture blocked by user privacy blocklist: {exc} "
            "Do not retry until the user switches away or edits config.json."
        )

    active_win = meta.get("active_window") or {}
    cursor_win = meta.get("cursor_window") or {}
    out_w, out_h = meta["output_size"]
    orig_w, orig_h = meta["original_size"]
    mime_type = meta.get("mime_type", "image/png")

    summary_lines = [
        f"Captured {meta['mode']} ({out_w}x{out_h}, original {orig_w}x{orig_h}, {meta.get('format', 'png').upper()}).",
        f"Active window: \"{active_win.get('title') or '(untitled)'}\" ({active_win.get('process') or 'unknown'}).",
    ]
    if cursor_win.get("process"):
        summary_lines.append(
            f"Window under cursor: \"{cursor_win.get('title') or '(untitled)'}\" ({cursor_win.get('process')})."
        )
    summary_lines.append(f"Saved screenshot path: {meta['file_path']}")
    if active_win.get("is_antigravity") and meta["mode"] != "cursor_monitor":
        summary_lines.append(
            "Note: Antigravity is currently the foreground window. "
            "If the user asked about what was on screen before switching to Antigravity, call get_wake_screenshot."
        )

    b64 = base64.b64encode(img_bytes).decode("ascii")
    return {
        "content": [
            {"type": "text", "text": "\n".join(summary_lines)},
            {"type": "image", "data": b64, "mimeType": mime_type},
        ]
    }


def _handle_get_wake_screenshot() -> dict:
    cfg = _load_config()
    if not _is_screen_vision_enabled(cfg):
        return _tool_result_text(
            "Screen Vision is currently disabled in Hey Gemini (screen_vision_enabled=false in config.json)."
        )

    img_bytes, meta = load_wake_snapshot(BASE_DIR)
    if not img_bytes or not meta:
        return _tool_result_text(
            "No 'Screen Gemini' or 'Open Gemini' screenshot is saved yet. "
            "Call capture_screen to capture the current live screen instead."
        )

    win = meta.get("active_window") or {}
    cursor_win = meta.get("cursor_window") or {}
    age = meta.get("age_seconds")
    age_txt = f" ({age}s ago)" if age is not None else ""
    out_size = meta.get("output_size") or [0, 0]
    mime_type = meta.get("mime_type", "image/png")
    source = meta.get("source") or "wake"

    summary_lines = [
        f"Captured via {source}{age_txt} ({out_size[0]}x{out_size[1]}, {meta.get('mode', 'cursor_monitor')}).",
        f"Active window at capture time: \"{win.get('title') or '(untitled)'}\" ({win.get('process') or 'unknown'}).",
    ]
    if cursor_win.get("process"):
        summary_lines.append(
            f"Window under cursor: \"{cursor_win.get('title') or '(untitled)'}\" ({cursor_win.get('process')})."
        )
    summary_lines.append(f"Saved screenshot path: {meta.get('file_path', '')}")
    b64 = base64.b64encode(img_bytes).decode("ascii")
    return {
        "content": [
            {"type": "text", "text": "\n".join(summary_lines)},
            {"type": "image", "data": b64, "mimeType": mime_type},
        ]
    }


def _handle_list_open_windows(args: dict) -> dict:
    limit = int(args.get("limit") or 20)
    limit = max(1, min(50, limit))
    windows = list_visible_windows(limit=limit)
    if not windows:
        return _tool_result_text("No visible top-level desktop windows found.")
    lines = ["Visible desktop windows (topmost first):"]
    for idx, w in enumerate(windows, 1):
        flags = []
        if w["is_foreground"]:
            flags.append("FOREGROUND")
        if w["minimized"]:
            flags.append("minimized")
        flag_str = f" [{', '.join(flags)}]" if flags else ""
        lines.append(f"{idx}. \"{w['title']}\" ({w['process']}){flag_str}")
    return _tool_result_text("\n".join(lines))


def handle_request(msg: dict) -> None:
    req_id = msg.get("id")
    method = msg.get("method")
    params = msg.get("params") or {}

    if req_id is None:
        return

    if method == "initialize":
        client_ver = str(params.get("protocolVersion") or "2024-11-05")
        protocol_ver = client_ver if client_ver in SUPPORTED_PROTOCOL_VERSIONS else "2024-11-05"
        _reply_result(
            req_id,
            {
                "protocolVersion": protocol_ver,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        )
        return

    if method == "ping":
        _reply_result(req_id, {})
        return

    if method == "tools/list":
        _reply_result(req_id, {"tools": TOOLS})
        return

    if method == "tools/call":
        tool_name = params.get("name")
        arguments = params.get("arguments") or {}
        try:
            if tool_name == "capture_screen":
                result = _handle_capture_screen(arguments)
            elif tool_name == "get_wake_screenshot":
                result = _handle_get_wake_screenshot()
            elif tool_name == "list_open_windows":
                result = _handle_list_open_windows(arguments)
            else:
                _reply_error(req_id, -32602, f"Unknown tool: {tool_name}")
                return
            _reply_result(req_id, result)
        except Exception as exc:
            _reply_result(req_id, _tool_result_text(f"Tool '{tool_name}' failed: {exc}", is_error=True))
        return

    _reply_error(req_id, -32601, f"Method not found: {method}")


def main() -> None:
    try:
        sys.stdin.reconfigure(encoding="utf-8")
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            sys.stderr.write(f"[heygemini_screen] Invalid JSON: {exc}\n")
            sys.stderr.flush()
            continue
        if isinstance(msg, dict):
            handle_request(msg)


if __name__ == "__main__":
    main()
