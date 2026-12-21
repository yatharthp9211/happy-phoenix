# PHOENIX v2 Sandbox Audit Report (No Source Edits)

**Scope:** `phoenix_v2` (brain/router/planner/server_manager, hands/batch_executor/skill_packs/pinned_apps/app_scanner/pro_docs/whatsapp/uia/browser, daemon/event_bus/notif_listener/watchdog, memory/db, voice/tts, ui/island_bridge+rig, main orchestrator)  
**Mode:** 100% isolated sandbox (mocked OS actions, temp DBs/caches, no real pyautogui/subprocess/os.startfile/webbrowser/clipboard/UIA/Playwright/TTS/network side effects in tests).  
**Constraint honored:** No existing source files modified. Only new audit artifacts added under `phoenix_v2/tests/`.

## Commands Run
- `phoenix_v2\.venv\Scripts\python.exe -m compileall -q phoenix_v2` (pass)
- `phoenix_v2\.venv\Scripts\python.exe -m unittest phoenix_v2.tests.test_sandbox_audit -v` (19 tests, OK)
- `phoenix_v2\.venv\Scripts\python.exe -m unittest discover -s phoenix_v2/tests -v` (33 tests total, OK)

## Summary Table

| Component | Tests Added | Bugs / Risks Found | Probable Root-Cause Fix (not applied) | Status |
|---|---:|---|---|---|
| `brain/router_julia.py` | 30+ adversarial routing prompts, UI element selection cases | Heuristic misroutes on some action-like phrases (`how do I scroll in Excel?` -> MULTI_STEP_TASK; `pause music`/`open settings bluetooth`/`click submit`/`take screenshot` inconsistent with intended fast/multi split). Non-ASCII UI names (`設定`) not matchable. | Add intent guard: question-form "how do I..." => CHAT_ONLY unless explicit imperative+target; normalize action taxonomy (media controls/scroll/click as FAST_ACTION when single-step). For UI matching, add Unicode-aware tokenization/fallback (`casefold`, char n-grams) instead of `[a-z0-9]+` only. | Audited; known gaps documented |
| `brain/planner.py` | think-block strip, checkpoint stop, malformed input, unclosed think | Malformed lines (`not a list`, `???`) can be accepted as steps. Unclosed `<think>` is not stripped (regex only matches closed tags). | In parser: ignore lines that don't match step prefixes unless they look like imperative commands; treat unclosed `<think>` as "drop until first step/blank line" or fail closed; optionally require verb/known action pattern. | Audited; known gaps documented |
| `hands/batch_executor.py` | Action-spy for launch/type/hotkey/click/scroll/surf, risk gate, Needle fallback/conf gate, stop behavior | Natural scroll phrasing (`scroll down`, `scroll up 3 clicks`, typos like `srcoll`) not parsed by regex (falls to Needle/UNPARSED). `execute_batch()` calls `reset_stop()` so a pre-set stop flag is cleared (stop only reliable via in-flight STOP event). No explicit allowlist for destructive shell payloads beyond basic patterns. | Add deterministic scroll parser (`scroll (up|down) [N]`, typo-tolerant token, page up/down/bottom/top) mapping to signed amount with bounds; handle before skill/needle. Remove `reset_stop()` from `execute_batch()` or only reset on explicit "new task" API; keep STOP sticky until consumed. Extend risk rules for shell metacharacters/credential/payment selectors. | Audited; known gaps documented |
| `hands/skill_packs.py` + `pinned_apps_pack.py` + `app_scanner.py` | Priority/typo/false-positive dispatch, settings/notepad/downloads workflows | Natural phrasing gap: "open bluetooth settings" not matched (expects "open settings bluetooth"). Conversational false positives avoided for tested cases. | Add symmetric settings regexes (`open <section> settings`, `bluetooth settings`) and shared normalizer; keep conservative guard for conversational sentences containing app names. | Audited; gap documented |
| `hands/pro_docs_fetcher.py` | detection, cache hit/miss, corrupted cache, allow_network=False | No crash on corrupted cache/missing cache; network disabled returns None. (No fix needed.) | Keep current defensive behavior; optionally log cache corruption and auto-reset bad file. | Pass |
| `hands/whatsapp_driver.py` | Action-spy exact sequence, Unicode/emoji/Hindi/phone, multiline draft, empty draft | **Critical focus risk:** no verification that WhatsApp search selected the intended chat/message box before typing draft. If contact not found/search focus lost, draft could go to search box or wrong surface. Draft clear/confirm also assume focus. | After selecting chat: verify via UIA focused control/name contains sender or message-edit box is focused; retry/abort safely if not found. Before typing draft, explicitly focus message input (UIA/click known box) and fail closed with approval/error when not confirmed. Add idempotent "chat selected" guard. | Audited; critical risk documented |
| `daemon/notif_listener.py` | toast parsing (WA/emoji/chrome labels), WPN XML parse (valid/malformed/empty/bytes/AUMID), OTP/noise, dedup TTL | Dedup is process-local only; cross-process/cross-restart duplicates possible (by design). AUMID normalization works for tested WA case. | Persist recent dedup signatures in DB with TTL for cross-watcher/process dedup; include stable notif IDs where available. | Pass / minor hardening noted |
| `main.py` approval lifecycle | TIER_3 draft flow, Approve edited, Deny clears, ALWAYS_APPROVE promotes, idempotency | **Duplicate-send bug:** emitting same `APPROVAL_DECISION` twice sends the WhatsApp message twice (no resolved/already-handled guard). | In `_on_approval_decision`, atomically check approval status is PENDING before acting; ignore/log if already resolved. Also make WhatsApp send path idempotent per approval id. | Audited; real bug documented |
| `brain/server_manager.py` | GPU guard, SSE UTF-8/think split parsing, malformed JSON skip, connection error | Current SSE parser handled tested UTF-8/`<think>` split and malformed JSON lines. Real-network disconnect/HTTP500 behavior depends on requests exceptions (propagates). | Add explicit handling for HTTP 500/timeout/mid-stream disconnect with user-safe error return + UI status event; keep current UTF-8 byte decode path. | Pass for tested cases |
| `daemon/event_bus.py` | subscriber exception isolation, concurrent emits | No bug found. | None. | Pass |
| `memory/db.py` | concurrent writes, case-insensitive contact lookup, approval resolve idempotency, briefing counters | No crash/data corruption observed in sandbox. Resolve called twice overwrites content/status (acceptable but should be guarded at caller). | Add optional `resolve_if_pending` DB method for atomic idempotency. | Pass |
| `daemon/watchdog.py` + `voice/tts_engine.py` | briefing formatting, watchdog briefing emit | No bug found in offline logic. | None. | Pass |
| `ui/island_bridge.py` / `ui/phoenix_rig.py` | mood inference mapping (happy/celebrate/alert/listening/sleepy/thinking) | UI rendering not runtime-tested (PyQt6/GUI not launched in sandbox). | Add Qt widget smoke test under offscreen platform in CI/dev machine with PyQt6; keep logic tests headless. | Partial (logic-only) |

## Key Findings (Evidence)

1. **Duplicate approval send (real bug):** `test_trust_tier_approval_lifecycle_and_idempotency` shows the same `APPROVAL_DECISION` sent twice results in two `confirm_send` actions (documented in test).  
   - Probable fix: guard on approval status (`PENDING` only) before sending/clearing; make decision handling idempotent.

2. **WhatsApp contact-vs-message focus risk (critical):** sequence is deterministic in spy (`ctrl+f` -> clear -> type sender -> down -> enter -> boundary -> clear -> type draft), but there is no UIA/focus confirmation that the chat opened and message box is focused.  
   - Probable fix: verify focused control / window text after chat selection; abort or retry before draft typing.

3. **Planner parser accepts junk lines / unclosed think edge:** malformed text can produce junk steps (`"not a list"`, `"???"`); unclosed `<think>` is not stripped by current regex.  
   - Probable fix: stricter step filtering + unclosed-think handling.

4. **Router heuristic misroutes (safety/UX):** question-form "how do I scroll..." is routed as action; some single actions classified as MULTI_STEP and vice versa.  
   - Probable fix: question-intent detector + clearer single-action whitelist.

5. **Batch executor natural-language scroll gap:** only `scroll -?\d+` is parsed deterministically; "scroll down/up a bit / 3 clicks / srcoll" will not map to bounded scroll tool.  
   - Probable fix: natural scroll parser with typo normalization and bounds.

6. **Pinned settings phrasing gap:** "open settings bluetooth" works; "open bluetooth settings" does not.  
   - Probable fix: add reverse phrasing regex.

## Sandbox Safety Notes
- Tests use `tempfile.TemporaryDirectory()` for DBs/caches and never touch `phoenix_v2/data/phoenix.db`.
- No real mouse/keyboard/app launch/send/browser/clipboard/UIA/Playwright/TTS calls are executed by the audit tests; OS-facing handlers are mocked/spied.
- Existing source files were not edited.

## Remaining Manual-Only / Live Checks
- Real WhatsApp Desktop UIA focus behavior (chat selected vs search box focused) on live Windows 11.
- Real PyQt6 Dynamic Island rendering/drag/animation/approval-card interaction (offscreen or desktop session).
- Real `llama-server.exe` streaming over actual sockets/process lifecycle and GPU VRAM behavior.
- Real WinRT/WPN/UIA toast capture against live Windows notifications.
- Real Playwright/browser navigation and app launch AUMIDs on the target machine.
