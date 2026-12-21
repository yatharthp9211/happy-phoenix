# PHOENIX v2 — Updated Unicorn Product Architecture & Strategy Plan

> **Vision**: A 100% local, zero-cloud autonomous desktop companion and OS operator engineered for the world's most common student & gaming GPU tier (6 GB RTX 3050/4050 laptops, 16 GB RAM) — combining real-time 60 FPS game-character presence, deterministic sub-50 ms PC control, 24/7 relationship-aware messaging, and hardware-aware auto-tuning.

## 1. Strategic Pivots (Original Blueprint → Updated Production Architecture)

| Pillar | Original Day-1 Idea | Updated Strategy Built in `phoenix_v2` | Why This Wins |
| :--- | :--- | :--- | :--- |
| **GPU Cortex Brain** | Qwen3.5-4B or 30B MoE CPU-offloaded (`--n-cpu-moe`) | **`TwIL-8B.i1-Q3_K_M` (4.35 GB, 16K ctx, Q8_0 KV, Flash-Attn)** pure-GPU + **Hardware Auto-Tuner** (`hardware_tuner.py`) | Measured **37.4 tok/s** (`194.7 t/s` prompt eval) on RTX 4050 6 GB with zero OOM, full 16K memory window, and automatic MoE/4B/12GB tiering for any user laptop. |
| **Battery & VRAM Hygiene** | Always-on CPU BitNet spinal cord | **Strict GPU-Guard (`require_gpu=True`)** + **Windows Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`)** | Zero models load on battery/Eco mode; closing the terminal or app instantly frees **100% VRAM (0 MiB)** with zero orphaned `llama-server.exe` processes. |
| **Eyes & PC Control** | Flip away from YOLO/OCR screenshots to UIA + MCP | **3-Tier Control Stack**: Tier 1 **Deterministic Skill Packs** (`skill_packs.py`) → Tier 2 **Windows UIA** (`uia_driver.py`) + **Playwright** → Tier 3 **Lazy Vision** (`Liquid-Fusion-VL-2B` on CPU) | Deterministic Skill Packs handle YouTube playback, direct web apps (Gemini, Gmail, GitHub, WhatsApp Web), and media controls in ~10–50 ms with zero vision latency. |
| **Routing & Safety** | Biased work judge / `<ACTION>` regex | **Typo-Tolerant CPU Router (`router_julia.py`)** + **SQLite Task State Machine** + **3-Tier Risk Gate** (`AUTO` / `APPROVAL` / `BLOCKED`) | Prevents accidental Start-Menu Bing searches on compound tasks (`open gemini and introduce yourself`, `play believer`), blocks destructive commands, and resumes cleanly after sleep. |
| **Companion Presence** | Static/GIF Dynamic Island | **60 FPS Procedural 2D Game-Character Rig (`phoenix_rig.py`)** + **Autonomous Mood Life Engine (`island_bridge.py`)** | Global cursor eye-tracking, 2.5D parallax, smooth continuous 7-mood blending, auto-sleepy after 90s, spontaneous idle wandering, sentiment reactions, and draggable compact pill (0 MB VRAM). |
| **Voice & Briefings** | Kokoro TTS wake-up briefings | **Zero-Cloud `LocalVoiceEngine` (`voice/tts_engine.py`)** (Kokoro ONNX primary + native Windows SAPI5 fallback) | Speaks crisp 20-second wake-up briefings out of the box today with 0 MB VRAM and zero cloud API bills. |

## 2. The 3-Tier Unicorn Control Stack

1. **Tier 1 — Deterministic Skill Packs (`hands/skill_packs.py` + `hands/app_scanner.py`, 0 GB VRAM, ~10–15 ms)**
   - **Option 1 (Primary)**: Auto-scans every installed Windows app via `Get-StartApps` (`python -m phoenix_v2.main --scan-apps`), generates per-app drivers in `data/installed_apps_skills.json` with aliases & category hotkeys, and launches them directly via `shell:AppsFolder\<AppID>` (zero Start-Menu Bing misses).
   - **Option 2 (Automatic Fallback)**: If an app is not installed locally, resolves its official web app URL via curated web map or live web auto-discovery and caches it in `data/web_fallback_skills.json` for instant future runs.
   - Built-in packs: `MediaControlSkillPack`, `YouTubeSkillPack`, `LocalInstalledAppSkillPack`, `WebAppSkillPack`, `WebDiscoverySkillPack`.
2. **Tier 2 — Windows UI Automation & Persistent Browser (`hands/uia_driver.py`, `hands/browser_driver.py`, 0 GB VRAM, ~50 ms)**
   - Reads live Windows Accessibility Trees (exact buttons, text inputs, chat history) and persistent Playwright Chromium sessions.
3. **Tier 3 — Lazy Vision Fallback (`Liquid-Fusion-VL-2B-Q4_K_M`, On-Demand CPU)**
   - Spins up strictly when an app uses a custom canvas or unlabeled icons; never occupies GPU VRAM.

## 3. 24/7 Unattended Messaging & 3-Layer Memory (`memory/db.py`, `daemon/notif_listener.py`)

- **Zero-Polling Windows Notification Hook**: Captures WhatsApp, Discord, Telegram, and Instagram toasts in real time.
- **Contact Trust Tiers**:
  - `TIER_1_FRIEND`: Auto-replies in your saved texting style (e.g., casual Hinglish) using recent chat history + relationship notes.
  - `TIER_2_BRIEF`: Sends a polite away notice and logs it.
  - `TIER_3_APPROVAL`: Drafts a reply into the editable Dynamic Island Approval Inbox (never auto-sends to parents/teachers/unknowns).
  - `IGNORE`: Silently filters OTPs, bank alerts, and spam.
- **Overnight Sleep Consolidation + Spoken Wake-Up Briefing**: Watchdog compresses daily events into `episodic_memories` and triggers `LocalVoiceEngine.speak_briefing(...)` when you return.

## 4. Product & Startup Roadmap (Next 3 Milestones)

1. **Milestone 1 — Public Beta Packaging**: One-click Windows installer (`.exe` / `winget`) powered by `hardware_tuner.py` that auto-benchmarks VRAM/RAM on first launch and downloads the exact optimal GGUF tier.
2. **Milestone 2 — Community Skill Pack Marketplace**: JSON/Python manifest format for `SkillPackRegistry` + MCP server bridge so power users can install verified app drivers (WhatsApp Desktop, VS Code, Notion, Gmail, Spotify).
3. **Milestone 3 — Companion Intelligence Upgrade**: Optional Kokoro-82M neural voice pack download, local vector recall (`BitNet-embedding-270M` / `bge-small`), and Gear-3 MoE swap (`Qwen3-30B-A3B` UD-Q2_K_XL) for 16 GB+ RAM laptops during deep reasoning sessions.
