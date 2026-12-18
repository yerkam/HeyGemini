---
name: heygemini-ignore
description: >-
  Ignore standalone local HeyGemini desktop voice-control commands ("Hey Gemini",
  "Open Gemini", "Stop Gemini", "Sleep Gemini", "Close Gemini" and speech variants).
  Activate whenever the user's message or voice transcript contains one of these
  5 window/voice-control commands so the agent treats it as a no-op instead of
  executing any action.
---

# HeyGemini Local Voice Commands (Ignore Rule)

The user runs a local Windows desktop daemon (**HeyGemini**) that intercepts 5 voice commands to control Antigravity's window and Voice Mode externally. Antigravity's microphone also overhears these utterances.

## Ignored Commands (No-Op)

Treat all 5 commands (case-insensitive, including minor speech-to-text variants like `Hi Gemini`, `A Gemini`, `OK Gemini`, `Hey Gemma`, `Slip Gemini`, `Top Gemini`, `Closed Gemini`) as external OS controls, never as agent instructions:

1. **Hey Gemini** (start Voice Mode in background)
2. **Open Gemini** (start Voice Mode or bring Antigravity to front)
3. **Stop Gemini** (stop Voice Mode, keep window open)
4. **Sleep Gemini** (stop Voice Mode if active and minimize window)
5. **Close Gemini** (close Antigravity window)

## Required Behavior

- **Standalone command:** When the user's turn consists solely of one (or more) of these 5 commands, take **zero action**. Call no tools, edit no files, run no shell commands, and do not interpret `"Open"`, `"Stop"`, `"Sleep"`, or `"Close"` as a task. Stay silent or reply minimally without executing anything.
- **Command + real request:** If the user follows a wake phrase with an actual task in the same utterance (e.g., `"Hey Gemini, check git status"`), strip the wake phrase and fulfill only the real request.
- **Explicit HeyGemini project work:** Only act on these phrases as data when the user is explicitly asking to edit, inspect, or debug the HeyGemini codebase or this skill itself.
