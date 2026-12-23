"""1-Command Live & Fast Smoke Test Harness for PHOENIX v2.

Usage:
  .\\phoenix_v2\\.venv\\Scripts\\python.exe -m phoenix_v2.tools.smoke_test
  .\\phoenix_v2\\.venv\\Scripts\\python.exe -m phoenix_v2.tools.smoke_test --live

Verifies the shared OS-level pipeline (zero-regex embedding router, Needle 3
structured intent extraction, native agent-desktop.exe resolution, zero-regex
ordinal/visible-ref selection, wait-step & single-tab web search handling) and
prints pass/fail + latency per check.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path
from typing import Callable

from phoenix_v2.brain.intent_router import TurnIntentRouter
from phoenix_v2.brain.router_julia import JuliaRouter
from phoenix_v2.config import MODELS_DIR, configure_cactus_env
from phoenix_v2.hands.agent_desktop_driver import AgentDesktopDriver
from phoenix_v2.hands.batch_executor import BatchExecutor
from phoenix_v2.hands.mirage_driver import MirageDriver


def _run_check(name: str, fn: Callable[[], str]) -> tuple[str, bool, float, str]:
    t0 = time.perf_counter()
    try:
        detail = fn()
        dt_ms = (time.perf_counter() - t0) * 1000.0
        return (name, True, dt_ms, detail)
    except Exception as exc:
        dt_ms = (time.perf_counter() - t0) * 1000.0
        return (name, False, dt_ms, str(exc))


def main() -> int:
    parser = argparse.ArgumentParser(description="PHOENIX v2 fast & live smoke harness")
    parser.add_argument("--live", action="store_true", help="Also run read-only live desktop checks (Z-order, list-windows, Mirage OCR)")
    args = parser.parse_args()

    configure_cactus_env()
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    router = TurnIntentRouter(dry_run=False)
    embed_dir = MODELS_DIR / "router_embed"
    julia = JuliaRouter(model_dir=None, embed_model_dir=embed_dir if embed_dir.is_dir() else None)
    drv = AgentDesktopDriver(dry_run=False)

    results: list[tuple[str, bool, float, str]] = []

    # 1. Zero-regex embedding turn routing
    route_cases = [
        ("route:math_chat", "The eccentricity of an ellipse is sqrt(3)/2. Find the distance between foci.", "CHAT_ONLY"),
        ("route:fast_click", "open the 2nd link on my screen", "FAST_ACTION"),
        ("route:fast_scroll", "scroll down 6 clicks", "FAST_ACTION"),
        ("route:turn_it_off", "so turn it off", "FAST_ACTION"),
        ("route:compound", "search for best local LLM agent harnesses in a new tab, then open notepad and type Phoenix test passed", "MULTI_STEP_TASK"),
    ]
    for label, prompt, expected in route_cases:
        def _check_route(p=prompt, exp=expected) -> str:
            r, conf = julia.route_turn(p)
            if r != exp:
                raise AssertionError(f"got {r} ({conf:.2f}), expected {exp}")
            return f"{r} (conf={conf:.2f})"
        results.append(_run_check(label, _check_route))

    # 2. Structured Needle 3 intent extraction
    intent_cases = [
        ("intent:click_named", "click on sdd-riper on my screen", lambda it: it and it.kind == "screen_click" and it.query.lower() == "sdd-riper"),
        ("intent:press_named", "press sdd-riper on my screen", lambda it: it and it.kind == "screen_click" and it.query.lower() == "sdd-riper"),
        ("intent:press_hotkey", "press win + ctrl + s", lambda it: it and it.kind == "press_hotkey" and it.query == "win+ctrl+s"),
        ("intent:ordinal_link", "open the 2nd link on my screen", lambda it: it and it.kind == "screen_click"),
        ("intent:screen_read", "tell me the answer of the question on my screen", lambda it: it and it.kind == "screen_read"),
        ("intent:whatsapp_unread", "check my unread whatsapp messages", lambda it: it and it.kind == "check_unread_whatsapp"),
        ("intent:volume", "set volume to 50%", lambda it: it and it.kind == "control_system" and it.action == "set_volume" and it.value == 50),
        ("intent:trim_ram", "free up ram", lambda it: it and it.kind == "control_system" and it.action == "trim_ram"),
        ("intent:compound_passthrough", "search for best local LLM agent harnesses in a new tab, then open notepad and type Phoenix test passed", lambda it: it is None),
    ]
    for label, prompt, pred in intent_cases:
        def _check_intent(p=prompt, fn=pred) -> str:
            it = router.classify(p)
            if not fn(it):
                raise AssertionError(f"unexpected intent: {it}")
            return repr(it) if it else "None (planner)"
        results.append(_run_check(label, _check_intent))

    # 3. Native agent-desktop.exe resolution (never .cmd shim)
    def _check_binary() -> str:
        bp = drv.binary_path or ""
        if not bp.lower().endswith(".exe"):
            raise AssertionError(f"expected native .exe, got {bp!r}")
        return Path(bp).name
    results.append(_run_check("driver:native_exe", _check_binary))

    # 4. Zero-regex ordinal + visible ref selection
    def _check_ordinal_picker() -> str:
        idx, noun = drv._extract_ordinal_and_role("open the 2nd link on my screen")
        if (idx, noun) != (2, "link"):
            raise AssertionError(f"got ({idx}, {noun})")
        sample_refs = [
            {"ref_id": "@s:e1", "role": "link", "name": "Skip to main content", "states": []},
            {"ref_id": "@s:e2", "role": "link", "name": "Offscreen Result One Longer", "states": ["offscreen"]},
            {"ref_id": "@s:e3", "role": "link", "name": "First Visible Search Result", "states": []},
            {"ref_id": "@s:e4", "role": "link", "name": "Second Visible Search Result", "states": []},
        ]
        pick = drv._pick_best_ref("open the 2nd link on my screen", sample_refs, ordinal=idx, element_type=noun)
        if not pick or pick["ref_id"] != "@s:e4":
            raise AssertionError(f"picked {pick}")
        return f"picked {pick['ref_id']} ({pick['name']})"
    results.append(_run_check("driver:ordinal_picker", _check_ordinal_picker))

    def _check_toggle_picker() -> str:
        toggle_refs = [
            {"ref_id": "@s:e15", "role": "listitem", "name": "Personalization", "value": "", "states": []},
            {"ref_id": "@s:e42", "role": "switch", "name": "Voice access", "value": "On", "states": ["checked"]},
        ]
        pick = drv._pick_best_ref("on", toggle_refs)
        if not pick or pick["ref_id"] != "@s:e42":
            raise AssertionError(f"picked {pick}")
        return f"picked {pick['ref_id']} ({pick['name']})"
    results.append(_run_check("driver:toggle_no_false_sub", _check_toggle_picker))

    # 5. BatchExecutor wait-step & single-tab search cleanup (dry-run)
    def _check_batch_helpers() -> str:
        ex = BatchExecutor.__new__(BatchExecutor)
        ex.dry_run = True
        ex.browser = None
        ex.youtube = None
        ex.agent_desktop = None
        ex.uia = None
        ex.vision_fn = None
        ex.notif_read_fn = None
        ex.mirage_read_fn = None
        ex.skill_packs = type("_SP", (), {"dispatch": lambda self, *a, **k: type("_R", (), {"handled": False})()})()
        ex._needle_router = None
        ex._needle_init_failed = True
        ex._tool_handlers = {}
        ok, msg = ex._dispatch_single_step("wait for results to load")
        if not ok:
            raise AssertionError(f"wait failed: {msg}")
        s_out = ex._do_web_search("a new tab in the browser best local LLM agent harnesses in a new tab")
        if "a new tab" in s_out.lower() or "best local llm agent harnesses" not in s_out.lower():
            raise AssertionError(f"dirty search query: {s_out}")
        return f"{msg} | {s_out}"
    results.append(_run_check("executor:wait_and_search", _check_batch_helpers))

    # 5b. Set-of-Mark LFV-2B overlay & zero-regex response parsing
    def _check_som_helpers() -> str:
        from PIL import Image
        from phoenix_v2.hands.vision_som import SomBox, draw_som_overlay, parse_box_number, parse_normalized_click

        if parse_box_number("Box #14", max_id=20) != 14:
            raise AssertionError("parse_box_number failed")
        if parse_box_number("0", max_id=20) is not None:
            raise AssertionError("0 should return None")
        if parse_normalized_click("click at 0.425 0.610") != (0.425, 0.61):
            raise AssertionError("parse_normalized_click failed")
        img = Image.new("RGB", (1920, 1080), (20, 24, 30))
        boxes = [SomBox(1, 100, 100, 260, 160, "Voice access", "ToggleSwitchControl")]
        png = draw_som_overlay(img, boxes, 0, 0, 1920, 1080, max_width=960)
        if not png.startswith(b"\x89PNG"):
            raise AssertionError("overlay did not produce PNG")
        return f"overlay_png={len(png)}B parse=OK"
    results.append(_run_check("vision:som_annotate_parse", _check_som_helpers))

    # 6. Optional read-only live desktop checks
    if args.live:
        def _check_live_zorder() -> str:
            pid, title = drv._get_top_visible_non_phoenix_window()
            wins = drv.list_windows()
            return f"top=({pid}, {title[:36]!r}) total_wins={len(wins)}"
        results.append(_run_check("live:zorder_windows", _check_live_zorder))

        def _check_live_ocr() -> str:
            txt = MirageDriver(dry_run=False).read_screen_text(max_chars=400)
            return f"ocr_chars={len(txt)}"
        results.append(_run_check("live:mirage_ocr", _check_live_ocr))

    passed = sum(1 for _, ok, _, _ in results if ok)
    total = len(results)
    print(f"\n=== PHOENIX v2 SMOKE HARNESS ({passed}/{total} passed) ===")
    for name, ok, dt_ms, detail in results:
        tag = "PASS" if ok else "FAIL"
        print(f"  [{tag}] {name:<28} {dt_ms:6.1f} ms  {detail[:90]}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
