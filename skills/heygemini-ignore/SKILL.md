---
name: heygemini-ignore
description: >-
  Ignore all 6 standalone local HeyGemini desktop voice-control commands ("Hey Gemini",
  "Open Gemini", "Screen Gemini", "Stop Gemini", "Sleep Gemini", "Close Gemini" and
  speech variants). Activate whenever the user's message or voice transcript consists
  of one of these 6 local commands so the agent takes zero action and produces no response.
---

# HeyGemini Local Voice Commands (Ignore Rule)

The user runs a local Windows desktop daemon (**HeyGemini**) that intercepts 6 voice commands to control Antigravity's window, Voice Mode, and local screen capture externally (with its own local notification chime and corner badge feedback). Antigravity's microphone also overhears these utterances.

## Ignored Standalone Commands (No-Op)

Treat all 6 standalone commands (case-insensitive, including minor speech-to-text variants like `Hi Gemini`, `A Gemini`, `OK Gemini`, `Hey Gemma`, `Scream Gemini`, `Slip Gemini`, `Top Gemini`, `Closed Gemini`) as external OS controls, never as agent instructions:

1. **Hey Gemini** (start Voice Mode in background)
2. **Open Gemini** (capture pre-switch screen and open Antigravity)
3. **Screen Gemini** (capture cursor monitor and start Voice Mode in background)
4. **Stop Gemini** (stop Voice Mode, keep window open)
5. **Sleep Gemini** (stop Voice Mode if active and minimize window)
6. **Close Gemini** (close Antigravity window)

## Required Behavior

- **Standalone command:** When the user's turn consists solely of one (or more) of these 6 commands, take **zero action**. Call no tools, edit no files, run no shell commands, and do not speak or reply with confirmation chatter.
- **Command + real request:** If the user follows a command with an actual task in the same utterance (e.g., `"Screen Gemini, bu hata ne?"` or `"Hey Gemini, check git status"`), strip the command phrase and fulfill only the real request.
- **Explicit HeyGemini project work:** Only act on these phrases as data when the user is explicitly asking to edit, inspect, or debug the HeyGemini codebase or this skill itself.
