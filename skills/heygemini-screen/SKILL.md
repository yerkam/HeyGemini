---
name: heygemini-screen
description: >-
  Capture and inspect the user's live Windows screen through the heygemini_screen
  MCP server (works across any desktop app and multi-monitor setups). Activate
  whenever the user asks a real question or task referencing their screen
  ("ekranıma bak", "buna bak", "burada ne var", "şu ne", "look at my screen",
  "what is this"), follows "Screen Gemini" with a request, or asks for help with
  whatever window they are viewing during Voice Mode (<talker_agent_context>).
---

# HeyGemini Screen Vision

Use the `heygemini_screen` MCP server silently whenever a real user request needs what is on screen.

## Steps

1. **Choose the right capture tool.** On the first call in a conversation, read the tool schema file under `<appDataDir>\mcp\heygemini_screen\` before calling `call_mcp_tool`.
   - **Fresh `"Screen Gemini"` or `"Open Gemini"` snapshot available:** Call `get_wake_screenshot` first to inspect the exact pre-switch capture. If none exists or it is older than 25 seconds, call `capture_screen`.
   - **Live screen question:** Call `capture_screen` (defaults to `cursor_monitor`, capturing the monitor under the mouse at native lossless PNG resolution; pass `mode: "active_window"` or `"all_monitors"` when requested).
2. **Read the image.** Inspect the returned image directly; if only a saved file path is surfaced, call `read_file` on the reported `file_path` inside `captures/`.
3. **Answer the user's actual request directly** based on what is visible on screen, with no unnecessary preamble.

## Scope & Guards

- **Standalone commands are silent no-ops:** Never respond to or call tools for standalone `"Hey Gemini"`, `"Open Gemini"`, `"Screen Gemini"`, `"Stop Gemini"`, `"Sleep Gemini"`, or `"Close Gemini"` utterances (handled locally by HeyGemini's notification chime and `heygemini-ignore`). Wait silently for the user's real request.
- **Skip** screen capture for purely text or repository questions whose full context is already in the workspace or prompt.
- If a tool reports Screen Vision is disabled (`screen_vision_enabled=false`) or blocked by the user's privacy blocklist, state that briefly and proceed without retrying capture.
