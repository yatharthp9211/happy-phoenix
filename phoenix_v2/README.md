# PHOENIX v2 (`happy-phoenix`)

**Local-first autonomous Windows 11 OS agent and desktop companion.**

PHOENIX v2 runs entirely on your PC with zero cloud API fees, pairing a PyQt6 **Dynamic Island v2** overlay and **Companion Hub** app with a split GPU/CPU model architecture engineered to fit comfortably inside a **6 GB VRAM** laptop GPU (tested on NVIDIA RTX 4050 Laptop GPU) while keeping reflexes, OCR, routing, and vision sidecars at **0 GB VRAM**.

---

## Highlights

- **100% Local & Offline-Capable**: All reasoning, tool routing, OCR, voice synthesis, and SQLite memory run locally on Windows 11 (`HF_HUB_OFFLINE=1` at launch).
- **Split-VRAM Architecture**: Keeps the 8B–9B reasoning brain in ~5.2–5.6 GB VRAM with 16K context (`q8_0` KV cache + Flash Attention), while routing, OCR, and the lazy vision sidecar run strictly on CPU (0 GB VRAM).
- **Zero-Regex Semantic Routing**: Powered by **Cactus Needle 3** (~180 ms on CPU) and **Julia-1 Mind2Web** for natural-language tool dispatch instead of brittle regex chains.
- **Dynamic Island v2 + Companion Hub**: Always-on-top animated pill (`390 px` collapsed) with live step chips, approval queue, multi-chat hub, contact whitelist manager, memory viewer, and hot-swappable LLM settings.
- **Native Windows Integrations**: Live Windows Notification Watcher (WPN DB + UIA toasts), hardened WhatsApp Desktop driver with 4-tier contact trust, complete zero-VRAM YouTube driver (Playwright + native browser fallback), and 197+ auto-scanned local Windows app drivers.
- **Defense-in-Depth Safety**: Prompt-injection isolation, Tier-1 auto-reply guard, blocked destructive OS primitives, fail-closed foreground window checks, UIA occlusion checks, and pinned dependencies.

---

## Split-VRAM Architecture & Models

```text
User (Dynamic Island v2 / Companion Hub / CLI / Windows Notifications)
   │
   ├─► CPU Reflex Layer (0 GB VRAM)
   │     ├── Cactus Needle 3 (cactus-needle 3.2.10, ~180 ms) ──► Semantic Tool Routing
   │     ├── Julia-1 Mind2Web (torch+cpu) ─────────────────────► Turn Routing & UIA Picking
   │     ├── Cactus Mirage (~22 MB CPU OCR) ───────────────────► Screen Text & Coordinate Click
   │     └── Windows SAPI5 TTS (LocalVoiceEngine) ─────────────► Local Spoken Responses
   │
   ├─► GPU Brain Server (llama-server, Port 8123, ~5.2–5.6 GB VRAM, 16K ctx)
   │     └── TwIL-8B (default) | Dolphin 3.0 8B | Qwen3.5-9B  (hot-swappable in Settings)
   │
   ├─► CPU Vision Sidecar (llama-server, Port 8124, 0 GB VRAM, -ngl 0, lazy-loaded)
   │     └── Liquid-Fusion-VL-2B + mmproj-F16 ─────────────────► On-demand Screen Understanding
   │
   └─► Windows 11 Execution Layer ("Hands" & "Daemon")
         ├── WhatsApp Desktop Driver (UIA + Win32 Foreground Guard)
         ├── YouTube Driver (Playwright Persistent Profile + Native Browser Shortcuts)
         ├── 3-Tier PC Control (Skill Packs + 197+ App Drivers -> UIA -> Mirage OCR)
         ├── Windows Sense (Volume, Brightness, Battery, Media, Active Window Telemetry)
         └── SQLite WAL Memory (Conversations, Compaction, Contacts, Approvals)
```

### Models & Compute Budget

| Role | Model / Engine | Repo Slug / Package | Compute & Port | Notes |
| --- | --- | --- | --- | --- |
| **GPU Brain (Default)** | **TwIL-8B** (`-Brain twil`) | `mradermacher/TwIL-8B-i1-GGUF` (`TwIL-8B.i1-Q3_K_M.gguf`) | GPU, Port `8123` (~5.2–5.6 GB VRAM) | `--flash-attn on --cache-type-k q8_0 --cache-type-v q8_0`, 16,384 ctx |
| **GPU Brain (Alt 1)** | **Dolphin 3.0 Llama 3.1 8B** (`-Brain dolphin`) | `dphn/Dolphin3.0-Llama3.1-8B-GGUF` (`*Q3_K_M*.gguf`) | GPU, Port `8123` (~5.2–5.6 GB VRAM) | Hot-swappable via Companion Hub Settings (`DualServerManager.restart_brain`) |
| **GPU Brain (Alt 2)** | **Qwen3.5-9B** (`-Brain qwen35`) | `bartowski/Qwen_Qwen3.5-9B-GGUF` (`*IQ3_M*.gguf`) | GPU, Port `8123` (~5.4–5.6 GB VRAM) | `IQ3_M` quantization for 6 GB VRAM sweet spot |
| **CPU Vision Sidecar** | **Liquid-Fusion-VL-2B** | `adriandj3/Liquid-Fusion-VL-2B-GGUF` (`Q4_K_M` + `mmproj-F16`) | CPU (`-ngl 0`), Port `8124` (0 GB VRAM) | Lazy-loaded only when visual screen reasoning is needed |
| **Router & UIA Picker** | **Julia-1 Mind2Web** | `yp9211/julia-1-mind2web-finetuned` (`torch==2.16.0+cpu`) | CPU (0 GB VRAM) | Turn routing and UI Automation element selection |
| **Semantic Tool Router** | **Cactus Needle 3** | `cactus-needle==3.2.10`, `cactus-compute==4.4.0` | CPU (~180 ms, 0 GB VRAM) | Zero-regex tool calling for WhatsApp, YouTube, notifications, system & screen |
| **Screen OCR** | **Cactus Mirage** | `hands/mirage_driver.py` (~22 MB) | CPU (0 GB VRAM) | OCR text lookup and coordinate clicking for UIA-opaque / Electron apps |
| **Voice (TTS)** | **LocalVoiceEngine** | Windows SAPI5 (`voice/tts_engine.py`) | CPU (0 GB VRAM) | Offline native Windows speech synthesis |

### Hardware-Aware Auto-Tuner (`brain/hardware_tuner.py`)

Run `--tune` to inspect GPU VRAM, system RAM, and CPU core count. Phoenix automatically selects the right profile (such as `GPU_6GB_SWEET_SPOT` with `recommended_ctx: 16384`), KV-cache quantization, and server launch flags for your machine.

---

## Features

### 1. Dynamic Island v2 & Companion Hub (`ui/`)
- **Floating Dynamic Island (`island_bridge.py`)**: Compact `390 px` pill at the bottom/edge of the screen with an animated **Phoenix Rig** (`phoenix_rig.py`) mascot that reflects live state (`Chilling`, `Thinking`, `Acting`, `Alert`). Expands into an interactive drawer with Chat and Approvals tabs, live step-execution chips, and an immediate **STOP** abort button.
- **Companion Hub (`main_app.py`)**: Full desktop workspace with:
  - **Chat**: Multi-conversation sidebar with rename/clear/delete and quick-action chips.
  - **Approvals**: One-click Send / Approve / Deny queue for drafted messages and sensitive actions.
  - **Friends / Whitelist**: Manage per-contact trust tiers (`TIER_1_FRIEND` through `TIER_4_IGNORE`) and custom reply style notes.
  - **Memory**: Inspect stored facts, contacts, and conversation summaries.
  - **Settings & Mood**: Switch GPU brain models on the fly, tune companion mood/personality, and toggle voice output.

### 2. Live Windows Notification Watcher (`daemon/notif_listener.py`)
- Dual-engine notification capture combining **Windows Push Notification (`wpndatabase.db` WAL)** polling and **live UIA toast** interception.
- Strips Windows Segoe Fluent Icons PUA glyphs (`\ue000`–`\uf8ff`) and filters out empty/system noise so only real messages and alerts reach the brain and Approvals queue.

### 3. Hardened WhatsApp Desktop Driver & 4-Tier Trust (`hands/whatsapp_driver.py`, `memory/db.py`)
- **Fail-Closed Foreground Guard**: Verifies `_is_whatsapp_foreground()` via Win32 window title before focusing, searching, or typing drafts so replies never leak into Word, VS Code, or another active app.
- **Zero-Freeze Focus Handoff**: Uses clean `SetForegroundWindow` without `ShowWindow(SW_MINIMIZE)` or `AttachThreadInput` hacks (preventing WhatsApp WebView2/Chromium GPU blank-screen freezes), and restores the previous foreground window after sending so Windows continues firing notifications for incoming messages.
- **Reliable Chat & Compose Recovery**: Includes UIA Chats-tab recovery (`_ensure_chats_tab()`), first-search-result click fallback, and compose-box verification before `Ctrl+A`.
- **Smart Contact Aliasing**: Emoji-stripped and unique word-prefix matching in SQLite (`get_contact` / `upsert_contact`) so `"udisha"` and `"Udisha Mishra"` or `"Papa💫❤️💫"` and `"Papa"` resolve to the same contact without duplicate rows.
- **4-Tier Contact Trust Model**:
  - `TIER_1_FRIEND`: Trusted contacts eligible for guarded autonomous or one-tap replies in your style.
  - `TIER_2_BRIEF`: Short, polite draft-for-approval replies.
  - `TIER_3_APPROVAL`: Always drafts and waits in the Approvals tab before sending.
  - `TIER_4_IGNORE`: Silently ignored.

### 4. Complete Zero-VRAM YouTube Driver (`hands/youtube_driver.py`, `hands/browser_driver.py`)
- **Dual-Mode Control**: Controls YouTube cleanly via Playwright persistent-profile DOM/JS when a Phoenix browser page is active, and automatically falls back to Win32 native browser window focus + YouTube keyboard shortcuts for Chrome, Edge, Brave, Firefox, or Helium.
- **Supported Actions**:
  - Playback & Discovery: `play`, `search`, `play_url`, idempotent `pause`, `resume`, `play_pause`, `next_video`, `previous_video`, `skip_ad`.
  - Navigation & Speed: `seek_forward`, `seek_backward`, `seek_to`, `set_speed` (`0.25x`–`2.0x`).
  - Player Toggles & Engagement: `toggle_fullscreen`, `toggle_theater`, `toggle_captions`, `toggle_mute`, `toggle_miniplayer`, `like_video`, `subscribe_channel`, `read_now_playing`.
  - YouTube Sections: `open_section` (`home`, `subscriptions`, `history`, `watch_later`, `liked`, `shorts`, `trending`).
- Dispatched with zero regex via Cactus Needle 3 (`youtube_control(action, query, value)`), `BatchExecutor`, and `YouTubeSkillPack`.

### 5. 3-Tier PC Control Stack & App Scanner (`hands/`)
1. **Tier 1 — Skill Packs & Installed App Drivers**: Deterministic handlers (`skill_packs.py`, `pinned_apps_pack.py`) plus `app_scanner.py` (`--scan-apps`), which indexes installed Windows applications into `data/installed_apps_skills.json` (**197+ local app drivers**).
2. **Tier 2 — Windows UI Automation (`uia_driver.py`)**: Fast semantic accessibility-tree interaction with **occlusion checking** (`WindowFromPoint` + `GetAncestor(GA_ROOT)`) so Phoenix never clicks through overlapping windows.
3. **Tier 3 — Mirage CPU OCR & Playwright (`mirage_driver.py`, `browser_driver.py`)**: Falls back to CPU OCR coordinate clicking for canvas/Electron apps and persistent-profile Playwright for web automation, invoking the CPU Vision Sidecar only when true visual comprehension is required.

### 6. System Sense, Watchdog & Persistent Memory (`daemon/`, `memory/`)
- **Windows Sense (`daemon/windows_sense.py`)**: Native system controls and telemetry (volume, mute, brightness, battery, media transport, active window/process inspection, screenshots).
- **Event Bus & Watchdog (`daemon/event_bus.py`, `daemon/watchdog.py`)**: Decoupled async event routing and server health monitoring.
- **SQLite WAL Memory (`memory/db.py`)**: Persists conversations, rolling chat compaction summaries, contacts/aliases, trust tiers, notifications, and pending approvals in `phoenix_v2/data/phoenix.db`.

---

## Security & Safety Architecture

- **Prompt-Injection Isolation**: Incoming untrusted chat/notification text is wrapped in `<untrusted_chat_data>` delimiters before reaching the LLM, paired with `_is_safe_auto_reply()` validation on Tier-1 auto-replies.
- **3-Level Risk Policy**: Every action is classified into `AUTO`, `APPROVAL`, or `BLOCKED`. `_policy_check_step()` explicitly blocks destructive OS primitives (`Win+R`, `format`, `reg delete`, etc.).
- **URL & Host Allowlists**: `BrowserDriver` validates `http`/`https`-only URLs; `YouTubeDriver` enforces a YouTube host allowlist.
- **Window & Occlusion Guards**: Fail-closed Win32 foreground title checks for WhatsApp and `WindowFromPoint`/`GetAncestor` occlusion verification for UIA clicks.
- **Pinned Supply Chain**: All Python dependencies are exact-pinned in `phoenix_v2/requirements_v2.txt` alongside `torch==2.16.0+cpu`, and `setup_phoenix_v2.ps1` supports `-BrainRevision` / `-VisionRevision` commit-SHA pinning for Hugging Face downloads.

---

## Project Structure

```text
.
├── README.md                          # Project documentation
├── run_phoenix.bat                    # Production launcher (auto-UAC, HF_HUB_OFFLINE=1)
├── run_phoenix_demo.bat               # 0-model battery-safe UI preview launcher
├── .env.example                       # Optional environment variable template
└── phoenix_v2/
    ├── main.py                        # Orchestrator, CLI entry point, and action dispatcher
    ├── config.py                      # Paths, ports, model presets, trust & safety config
    ├── setup_phoenix_v2.ps1           # Automated venv, deps, Playwright & GGUF setup script
    ├── requirements_v2.txt            # Exact-pinned Python dependencies
    ├── brain/
    │   ├── hardware_tuner.py          # GPU/RAM/CPU profiler & llama-server auto-tuner
    │   ├── intent_router.py           # Zero-regex Cactus Needle 3 semantic tool router
    │   ├── planner.py                 # Multi-step task planner & prompt builder
    │   ├── router_julia.py            # Julia-1 Mind2Web CPU turn & UIA element router
    │   └── server_manager.py          # Dual llama-server manager (GPU 8123 + CPU 8124)
    ├── daemon/
    │   ├── event_bus.py               # Internal pub/sub event bus
    │   ├── notif_listener.py          # WPN DB WAL + live UIA toast notification watcher
    │   ├── watchdog.py                # Server & daemon health watchdog
    │   └── windows_sense.py           # Native Windows telemetry & system controls
    ├── hands/
    │   ├── app_scanner.py             # Installed Windows app indexer (197+ local drivers)
    │   ├── batch_executor.py          # Multi-step policy-checked action executor
    │   ├── browser_driver.py          # Thread-safe Playwright persistent-profile driver
    │   ├── mirage_driver.py           # Cactus Mirage CPU OCR screen parser & clicker
    │   ├── pinned_apps_pack.py        # Fast pinned-app launch & window control pack
    │   ├── pro_docs_fetcher.py        # Local documentation/helper fetcher
    │   ├── skill_packs.py             # Deterministic app skill packs (WhatsApp, YouTube, etc.)
    │   ├── uia_driver.py              # Windows UI Automation driver with occlusion guard
    │   ├── whatsapp_driver.py         # Hardened WhatsApp Desktop automation driver
    │   └── youtube_driver.py          # Complete zero-VRAM dual-mode YouTube driver
    ├── memory/
    │   └── db.py                      # SQLite WAL database (chats, contacts, approvals, memory)
    ├── ui/
    │   ├── island_bridge.py           # PyQt6 Dynamic Island v2 overlay
    │   ├── main_app.py                # PyQt6 Companion Hub desktop application
    │   └── phoenix_rig.py             # Animated Phoenix mascot renderer
    ├── voice/
    │   └── tts_engine.py              # Local Windows SAPI5 TTS engine
    └── tests/
        ├── test_phoenix_v2.py         # Core unit & integration tests
        ├── test_sandbox_audit.py      # Security, policy, foreground & occlusion tests
        └── test_youtube_driver.py     # Dual-mode YouTube driver & Needle routing tests
```

*(Runtime artifacts—`.venv/`, `models/`, `data/`, `logs/`, `*.gguf`, `*.db*`—are excluded from git via `.gitignore`.)*

---

## Prerequisites & Installation

### Prerequisites
- **OS**: Windows 11 (64-bit)
- **Python**: Python 3.11+
- **GPU**: NVIDIA GPU with 6 GB+ VRAM recommended (RTX 4050 6 GB tested); UI demo mode runs with 0 models on any PC
- **Inference Runtime**: `llama-server` (llama.cpp CUDA build) available on PATH or in `phoenix_v2/models/`
- **Storage**: Place the repository outside OneDrive-synced folders (e.g., `C:\python projects\gemini_live_bot`) since `.venv` and GGUF models use ~7–8 GB of disk space

### One-Step Setup (PowerShell)

```powershell
gh repo clone yatharthp9211/happy-phoenix
cd happy-phoenix

# Creates phoenix_v2\.venv, installs torch==2.16.0+cpu + requirements_v2.txt + Playwright Chromium,
# and downloads the GPU Brain (default: twil) + CPU Vision Sidecar (Liquid-Fusion-VL-2B)
powershell -ExecutionPolicy Bypass -File .\phoenix_v2\setup_phoenix_v2.ps1
```

#### Selecting a Different GPU Brain or Pinning Revisions

```powershell
# Choose brain preset: twil (default) | dolphin | qwen35
powershell -ExecutionPolicy Bypass -File .\phoenix_v2\setup_phoenix_v2.ps1 -Brain qwen35

# Optional: pin exact Hugging Face commit SHAs for reproducible model downloads
powershell -ExecutionPolicy Bypass -File .\phoenix_v2\setup_phoenix_v2.ps1 `
  -Brain twil `
  -BrainRevision <commit_sha> `
  -VisionRevision <commit_sha>
```

---

## Running PHOENIX v2

### Quick Launchers
- **Full Assistant (Dynamic Island v2 + Companion Hub + Local Models)**:
  ```powershell
  .\run_phoenix.bat
  ```
  *(Auto-elevates UAC for full Windows notification/UIA access and sets `HF_HUB_OFFLINE=1`. Pass `--no-admin` to skip UAC elevation.)*
- **UI Preview / Battery-Safe Demo Mode (0 models loaded)**:
  ```powershell
  .\run_phoenix_demo.bat
  ```

### CLI Reference (`phoenix_v2/main.py`)

```powershell
# Launch full UI (Dynamic Island v2 + Companion Hub)
.\phoenix_v2\.venv\Scripts\python.exe -m phoenix_v2.main --ui

# Launch 0-model UI demo mode
.\phoenix_v2\.venv\Scripts\python.exe -m phoenix_v2.main --ui-demo

# Run in headless CLI mode
.\phoenix_v2\.venv\Scripts\python.exe -m phoenix_v2.main --headless

# Run diagnostics & verify models, ports, DB, and drivers
.\phoenix_v2\.venv\Scripts\python.exe -m phoenix_v2.main --self-check

# Run Hardware-Aware Auto-Tuner
.\phoenix_v2\.venv\Scripts\python.exe -m phoenix_v2.main --tune

# Scan installed Windows apps and rebuild local app drivers (197+ apps)
.\phoenix_v2\.venv\Scripts\python.exe -m phoenix_v2.main --scan-apps

# Add a Tier-1 friend to the WhatsApp whitelist
.\phoenix_v2\.venv\Scripts\python.exe -m phoenix_v2.main --add-friend "Udisha" --app whatsapp --style "casual, warm, brief"
```

---

## Example Commands

- **WhatsApp**: *"Check unread WhatsApp notifications"*, *"Tell Udisha I'll be there in 10 mins"*, *"Send it"*
- **YouTube**: *"Play lofi hip hop on YouTube"*, *"Skip ad"*, *"Set playback speed to 1.5x"*, *"Turn on captions"*, *"Jump forward 30 seconds"*, *"Open Watch Later"*, *"What's playing on YouTube?"*
- **System & Apps**: *"Set volume to 40%"*, *"Check battery"*, *"Take a screenshot"*, *"Open VS Code"*
- **Screen Control**: *"Click Sign In"*, *"Type hello world and press enter"*

---

## Running Tests

Phoenix v2 includes **51 unit, security, and driver tests** verified with strict resource-warning checks:

```powershell
.\phoenix_v2\.venv\Scripts\python.exe -W error::ResourceWarning -m unittest discover -s phoenix_v2/tests -q
```

Test suites:
- `phoenix_v2/tests/test_phoenix_v2.py` — Core database, contact aliasing, memory compaction, router, and WhatsApp driver tests.
- `phoenix_v2/tests/test_sandbox_audit.py` — Prompt-injection guards, policy checks, URL allowlists, foreground guards, and UIA occlusion tests.
- `phoenix_v2/tests/test_youtube_driver.py` — Dual-mode YouTube driver, Playwright DOM/JS dispatch, native shortcut fallback, and Cactus Needle 3 routing tests.
