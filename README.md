# PHOENIX v2 — 6 GB VRAM Autonomous OS Agent & Companion

Unzip this `phoenix_v2/` folder directly inside your `gemini_live_bot/` repo so your existing `bot_mk9.py` stays untouched.

## Architecture
- **GPU Port 8123 (~5.3 GB VRAM):** 8B/9B text-only brain (`TwIL-8B`, `Qwen3.5-9B`, or `Dolphin 3.0 8B`) with `--flash-attn on --cache-type-k q8_0 --cache-type-v q8_0`. Never restarts.
- **CPU Port 8124 (0 GB VRAM):** Lazy `Liquid-Fusion-VL-2B` vision sidecar (`-ngl 0`) used only when Windows UIA cannot see a canvas.
- **CPU Reflexes (0 GB VRAM):** `yp9211/julia-1-mind2web-finetuned` (routing + UIA element picking) + Cactus Needle 3 (plain-text-to-tool-call parsing) + Windows `UserNotificationListener`.

## Quick Start
```powershell
# 1. Install deps + download models (choose: twil | dolphin | qwen35)
powershell -ExecutionPolicy Bypass -File .\phoenix_v2\setup_phoenix_v2.ps1 -Brain twil

# 2. Verify environment & run offline unit tests
python -m unittest phoenix_v2/tests/test_phoenix_v2.py
python -m phoenix_v2.main --self-check

# 3. Whitelist a close friend for natural 24/7 auto-replies
python -m phoenix_v2.main --add-friend "Rahul" --app whatsapp --style "casual Hinglish, short replies"

# 4. Launch Dynamic Island v2 overlay (or --headless for CLI)
python -m phoenix_v2.main --ui
```
