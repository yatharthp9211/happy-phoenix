"""Offline unit & integration test suite for PHOENIX v2 (runs with zero GPU/GUI)."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from phoenix_v2.brain.planner import parse_checkpoint_plan
from phoenix_v2.brain.router_julia import JuliaRouter
from phoenix_v2.config import PhoenixConfig, RiskTier, TrustTier
from phoenix_v2.daemon.event_bus import EventBus, EventType
from phoenix_v2.daemon.notif_listener import IncomingNotification, NotificationListenerDaemon
from phoenix_v2.hands.batch_executor import BatchExecutor, classify_action_risk
from phoenix_v2.hands.browser_driver import BrowserDriver
from phoenix_v2.hands.uia_driver import UIADriver
from phoenix_v2.memory.db import PhoenixDB


class TestPhoenixV2(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = PhoenixDB(Path(self._tmp.name) / "test.db")
        self.bus = EventBus()
        self.cfg = PhoenixConfig(db_path=Path(self._tmp.name) / "test.db")
        self.julia = JuliaRouter(model_dir=None)

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def test_julia_router_fixes_biased_judge(self) -> None:
        route_chat, _ = self.julia.route_turn("what is the capital of france?")
        route_open, _ = self.julia.route_turn("open notepad")
        route_multi, _ = self.julia.route_turn("open whatsapp and then reply to Rahul")
        route_multi_intro, _ = self.julia.route_turn("open gemini and introduce yourself")
        route_play, _ = self.julia.route_turn("play beliver")
        route_explain, _ = self.julia.route_turn("can you explain me about projectile motion for class 12th standard")
        route_cap_apps, _ = self.julia.route_turn("can you open apps?")
        route_cap_it, _ = self.julia.route_turn("can it open apps")
        route_cap_notif, _ = self.julia.route_turn("can you see notifications?")
        self.assertEqual(route_chat, "CHAT_ONLY")
        self.assertEqual(route_open, "FAST_ACTION")
        self.assertEqual(route_multi, "MULTI_STEP_TASK")
        self.assertEqual(route_multi_intro, "MULTI_STEP_TASK")
        self.assertEqual(route_play, "MULTI_STEP_TASK")
        self.assertEqual(route_explain, "CHAT_ONLY")
        self.assertEqual(route_cap_apps, "CHAT_ONLY")
        self.assertEqual(route_cap_it, "CHAT_ONLY")
        self.assertEqual(route_cap_notif, "CHAT_ONLY")

    def test_autonomous_mood_inference(self) -> None:
        from phoenix_v2.ui.island_bridge import infer_mood_from_text

        self.assertEqual(infer_mood_from_text("haha awesome thanks!")[0], "celebrate")
        self.assertEqual(infer_mood_from_text("error: failed to connect")[0], "alert")
        self.assertEqual(infer_mood_from_text("play lofi music on spotify")[0], "listening")
        self.assertEqual(infer_mood_from_text("goodnight, so tired")[0], "sleepy")
        self.assertEqual(infer_mood_from_text("how does this work?")[0], "thinking")

    def test_julia_ui_element_selection(self) -> None:
        candidates = [
            {"role": "button", "name": "Minimize"},
            {"role": "edit", "name": "Search or start new chat"},
            {"role": "button", "name": "Settings"},
        ]
        idx, score = self.julia.select_ui_element("click search chat box", candidates)
        self.assertEqual(idx, 1)
        self.assertGreater(score, 0.3)

    def test_checkpoint_plan_parser_strips_think_and_stops_at_checkpoint(self) -> None:
        raw = """<think>First open WhatsApp and search Rahul, then read chat.</think>
1. open whatsapp
2. click Search
3. type "Rahul" and press enter
4. READ_CHAT
5. type "should not run before observe"
"""
        plan = parse_checkpoint_plan(raw)
        self.assertEqual(plan.steps, ["open whatsapp", "click Search", 'type "Rahul" and press enter'])
        self.assertEqual(plan.checkpoint, "READ_CHAT")

    def test_risk_gate_blocks_and_queues_approvals(self) -> None:
        self.assertEqual(classify_action_risk("press win+r")[0], RiskTier.BLOCKED)
        self.assertEqual(classify_action_risk("delete folder Downloads/old")[0], RiskTier.APPROVAL)
        self.assertEqual(classify_action_risk("open notepad")[0], RiskTier.AUTO)

    def test_batch_executor_dry_run_and_approval_pause(self) -> None:
        executor = BatchExecutor(
            self.cfg, self.db, self.bus, self.julia, UIADriver(), BrowserDriver(Path(self._tmp.name) / "prof"), dry_run=True
        )
        plan = parse_checkpoint_plan("1. open notepad\n2. type \"hi\" and press enter\n3. DONE")
        res = executor.execute_batch("Test notepad", plan)
        self.assertEqual(res.status, "DONE")
        self.assertEqual(len(res.executed_steps), 2)

        risky_plan = parse_checkpoint_plan("1. open explorer\n2. delete file secret.txt\n3. DONE")
        res2 = executor.execute_batch("Delete file", risky_plan)
        self.assertEqual(res2.status, "WAITING_APPROVAL")
        self.assertIsNotNone(res2.pending_approval_id)
        self.assertEqual(len(self.db.list_pending_approvals()), 1)

    def test_notification_triage_and_briefing(self) -> None:
        start = time.time() - 1
        self.db.upsert_contact("Rahul", app="whatsapp", trust_tier=TrustTier.TIER_1_FRIEND, style_notes="Hinglish")
        daemon = NotificationListenerDaemon(self.bus, self.db)
        events = []
        self.bus.subscribe(EventType.NOTIFICATION, lambda e: events.append(e))

        # OTP should be silently ignored
        r_otp = daemon.handle_incoming(IncomingNotification(1, "whatsapp", "Bank", "Your OTP is 445566"))
        self.assertEqual(r_otp["action"], "IGNORE")

        # Friend should emit TIER_1_FRIEND
        r_friend = daemon.handle_incoming(IncomingNotification(2, "whatsapp", "Rahul", "bhai kaha hai?"))
        self.assertEqual(r_friend["tier"], TrustTier.TIER_1_FRIEND.value)

        # Unknown contact defaults to TIER_3_APPROVAL
        r_unknown = daemon.handle_incoming(IncomingNotification(3, "whatsapp", "Principal", "Submit form"))
        self.assertEqual(r_unknown["tier"], TrustTier.TIER_3_APPROVAL.value)
        self.assertEqual(len(events), 2)

        self.db.log_message("Rahul", "whatsapp", "out", "bas ghar pe hu bhai", auto_handled=True)
        briefing = self.db.get_briefing_since(start)
        self.assertEqual(briefing["auto_replies"], 1)

        # Generic WhatsApp placeholder banners & empty bodies must be ignored
        for idx, (snd, bdy) in enumerate(
            [
                ("You may have new messages", ""),
                ("Checking for new messages", ""),
                ("Yug Bhai", ""),
                ("Yug Bhai", "You may have new messages"),
            ],
            start=10,
        ):
            res = daemon.handle_incoming(IncomingNotification(idx, "whatsapp", snd, bdy))
            self.assertEqual(res["action"], "IGNORE", f"Expected IGNORE for ({snd!r}, {bdy!r})")

    def test_tier1_friend_reply_prompt_always_enforces_hinglish(self) -> None:
        from phoenix_v2.brain.planner import build_reply_system_prompt

        t1_prompt = build_reply_system_prompt(
            self.cfg,
            {"name": "Yug Bhai", "trust_tier": TrustTier.TIER_1_FRIEND.value},
            [],
        )
        self.assertIn("Always reply in natural, casual Hinglish", t1_prompt)
        self.assertIn("Roman/Latin script", t1_prompt)

        t3_prompt = build_reply_system_prompt(
            self.cfg,
            {"name": "Principal", "trust_tier": TrustTier.TIER_3_APPROVAL.value},
            [],
        )
        self.assertNotIn("Always reply in natural, casual Hinglish", t3_prompt)

    def test_gpu_guard_blocks_all_models_when_no_gpu(self) -> None:
        from phoenix_v2.brain.server_manager import DualServerManager, GPUNotAvailableError

        self.cfg.require_gpu = True
        mgr = DualServerManager(self.cfg, gpu_check_fn=lambda: (False, "GPU powered off (Eco mode)"))
        with self.assertRaises(GPUNotAvailableError):
            mgr.start_brain()
        with self.assertRaises(GPUNotAvailableError):
            mgr.ensure_vision()

    def test_tier1_skill_packs_dispatch_deterministically(self) -> None:
        from phoenix_v2.hands.app_scanner import InstalledAppDriver
        from phoenix_v2.hands.skill_packs import SkillPackRegistry

        fake_drivers = [
            InstalledAppDriver(name="Gemini", app_id="com.google.gemini.windows", category="ai", aliases=["gemini", "google gemini"]),
            InstalledAppDriver(name="WhatsApp", app_id="5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App", category="messaging", aliases=["whatsapp", "wa"]),
        ]
        reg = SkillPackRegistry(local_drivers=fake_drivers)
        r_local_gem = reg.dispatch("open gemini", {"dry_run": True})
        r_local_typo = reg.dispatch("openn whatsaap", {"dry_run": True})
        r_web_fallback = reg.dispatch("open leetcode", {"dry_run": True})
        r_yt = reg.dispatch("play beliver", {"dry_run": True})
        r_med = reg.dispatch("pause music", {"dry_run": True})
        r_basic = reg.dispatch("render", {"dry_run": True})
        r_tab = reg.dispatch("new tab", {"dry_run": True})
        self.assertTrue(r_local_gem.handled and r_local_gem.pack_name == "local_installed_apps")
        self.assertTrue(r_local_typo.handled and r_local_typo.pack_name == "local_installed_apps")
        self.assertTrue(r_web_fallback.handled and r_web_fallback.pack_name == "web_apps")
        self.assertTrue(r_yt.handled and r_yt.pack_name == "youtube_media")
        self.assertTrue(r_med.handled and r_med.pack_name == "media_controls")
        self.assertTrue(r_basic.handled and r_basic.pack_name == "universal_app_actions")
        self.assertTrue(r_tab.handled and r_tab.pack_name == "universal_app_actions")

    def test_pro_docs_fetcher_detection_and_cache(self) -> None:
        from phoenix_v2.hands.app_scanner import InstalledAppDriver
        from phoenix_v2.hands.pro_docs_fetcher import (
            detect_target_app,
            fetch_pro_instructions,
            is_professional_task,
        )

        self.assertTrue(is_professional_task("in blender add a subdivision surface modifier and glass shader"))
        self.assertFalse(is_professional_task("open notepad"))

        drivers = [
            InstalledAppDriver(name="Blender 4.4", app_id="blender.exe", category="creative", aliases=["blender", "blender 4.4"]),
            InstalledAppDriver(name="Excel", app_id="excel.exe", category="productivity", aliases=["excel"]),
        ]
        drv = detect_target_app("in blender add a subdivision modifier", "", drivers)
        self.assertIsNotNone(drv)
        self.assertEqual(drv.name, "Blender 4.4")

        cache_file = Path(self._tmp.name) / "pro_cache.json"
        import json
        cache_file.write_text(json.dumps({"blender 4 4::add subdivision modifier": "Press Ctrl+2 for Subsurf"}), encoding="utf-8")
        guide = fetch_pro_instructions("Blender 4.4", "add subdivision modifier", cache_path=cache_file, allow_network=False)
        self.assertEqual(guide, "Press Ctrl+2 for Subsurf")

    def test_hardware_tuner_and_voice_briefing(self) -> None:
        from phoenix_v2.brain.hardware_tuner import detect_hardware_profile
        from phoenix_v2.voice.tts_engine import LocalVoiceEngine

        hw = detect_hardware_profile()
        self.assertGreater(hw.recommended_ctx, 0)
        self.assertTrue(bool(hw.tier))

        voice = LocalVoiceEngine(enabled=False)
        msg = voice.format_briefing({"auto_replies": 3, "pending_approvals": 1, "completed_tasks": 2}, user_name="Yatharth")
        self.assertIn("3 friend messages handled", msg)
        self.assertIn("1 draft waiting", msg)
        self.assertIn("2 tasks completed", msg)

    def test_whatsapp_open_read_type_and_always_approve_flow(self) -> None:
        from phoenix_v2.main import PhoenixOrchestrator

        orch = PhoenixOrchestrator(cfg=self.cfg, dry_run=True)
        orch.bus.emit(
            EventType.NOTIFICATION,
            {"sender": "Aarav", "app": "whatsapp", "body": "yo coming to play?", "trust_tier": TrustTier.TIER_3_APPROVAL.value},
        )
        self.assertIn("open_chat:Aarav", orch.whatsapp.actions_log)
        self.assertIn("read_chat", orch.whatsapp.actions_log)
        self.assertTrue(any(a.startswith("typed_awaiting_approval:") for a in orch.whatsapp.actions_log))
        pending = orch.db.list_pending_approvals()
        self.assertEqual(len(pending), 1)

        orch.bus.emit(
            EventType.APPROVAL_DECISION,
            {"id": pending[0]["id"], "decision": "ALWAYS_APPROVE", "edited_content": "haan bhai 10 min me aata hu"},
        )
        self.assertTrue(any(a.startswith("confirm_send:Aarav:haan bhai 10 min me aata hu") for a in orch.whatsapp.actions_log))
        contact = orch.db.get_contact("Aarav", "whatsapp")
        self.assertIsNotNone(contact)
        self.assertEqual(contact["trust_tier"], TrustTier.TIER_1_FRIEND.value)

        orch.whatsapp.actions_log.clear()
        orch.bus.emit(
            EventType.NOTIFICATION,
            {"sender": "Aarav", "app": "whatsapp", "body": "jaldi aa"},
        )
        self.assertTrue(any(a.startswith("sent:") for a in orch.whatsapp.actions_log))
        self.assertEqual(len(orch.db.list_pending_approvals()), 0)
        orch.db.close()

    def test_pinned_start_menu_and_taskbar_workflows(self) -> None:
        from phoenix_v2.hands.app_scanner import InstalledAppDriver
        from phoenix_v2.hands.skill_packs import SkillPackRegistry

        pinned = [
            InstalledAppDriver(name="Gemini", app_id="com.google.gemini.windows", category="ai", aliases=["gemini", "google gemini"]),
            InstalledAppDriver(name="Spotify", app_id="SpotifyAB.SpotifyMusic!Spotify", category="media", aliases=["spotify"]),
            InstalledAppDriver(name="Notepad", app_id="Microsoft.WindowsNotepad!App", category="productivity", aliases=["notepad"]),
        ]
        reg = SkillPackRegistry(local_drivers=pinned)
        r_gem = reg.dispatch("open gemini and introduce yourself", {"dry_run": True})
        r_spot = reg.dispatch("play believer on spotify", {"dry_run": True})
        r_note = reg.dispatch("write buy milk in notepad", {"dry_run": True})
        r_set = reg.dispatch("open settings bluetooth", {"dry_run": True})
        r_dl = reg.dispatch("open downloads", {"dry_run": True})
        r_tm = reg.dispatch("open task manager", {"dry_run": True})
        for r in (r_gem, r_spot, r_note, r_set, r_dl, r_tm):
            self.assertTrue(r.handled and r.pack_name == "pinned_apps_workflows", f"Failed: {r}")

    def test_zero_permission_toast_and_wpn_xml_parsers_and_dedup(self) -> None:
        from phoenix_v2.daemon.notif_listener import parse_toast_texts, parse_wpn_xml

        parsed = parse_toast_texts(["WhatsApp", "Mummy Ji 🥰🥰", "Hi", "Type a reply", "Send"])
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.app, "whatsapp")
        self.assertEqual(parsed.sender, "Mummy Ji 🥰🥰")
        self.assertEqual(parsed.body, "Hi")

        # Non-messaging system toast must be ignored
        sys_toast = parse_toast_texts(["Windows Security", "Quick scan finished", "0 threats found"])
        self.assertIsNone(sys_toast)

        # WPN DB XML payload parsing
        xml = (
            "<toast><visual><binding template='ToastGeneric'>"
            "<text>Mummy Ji 🥰🥰</text><text>Hi</text>"
            "</binding></visual></toast>"
        )
        wpn = parse_wpn_xml("5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App", xml, notif_id=42)
        self.assertIsNotNone(wpn)
        self.assertEqual(wpn.app, "whatsapp")
        self.assertEqual(wpn.sender, "Mummy Ji 🥰🥰")
        self.assertEqual(wpn.body, "Hi")

        # Cross-watcher deduplication
        daemon = NotificationListenerDaemon(self.bus, self.db, dedup_ttl=45.0)
        self.assertFalse(daemon._is_duplicate_and_mark("whatsapp", "Mummy Ji 🥰🥰", "Hi", now=100.0))
        self.assertTrue(daemon._is_duplicate_and_mark("whatsapp", "Mummy Ji 🥰🥰", "Hi", now=110.0))
        self.assertFalse(daemon._is_duplicate_and_mark("whatsapp", "Mummy Ji 🥰🥰", "Hi", now=150.0))

    def test_multi_turn_chat_history_and_persistent_memory(self) -> None:
        from unittest.mock import patch
        from phoenix_v2.main import PhoenixOrchestrator

        orch = PhoenixOrchestrator(cfg=self.cfg, dry_run=True)
        captured_histories: list[list[dict[str, str]]] = []

        def fake_stream(sys_prompt: str, user_prompt: str, temperature: float = 0.7, history=None, session_id=None) -> str:
            captured_histories.append(list(history or []))
            return f"Got it: {user_prompt}"

        with patch.object(orch, "_brain_stream_call", side_effect=fake_stream):
            orch.handle_user_turn("remember that my favorite color is cyan")
            orch.handle_user_turn("what did I just tell you?")

        # Turn 2 must receive Turn 1's user + assistant messages in history
        self.assertEqual(len(captured_histories), 2)
        self.assertEqual(captured_histories[0], [])
        self.assertEqual(len(captured_histories[1]), 2)
        self.assertEqual(captured_histories[1][0]["role"], "user")
        self.assertIn("cyan", captured_histories[1][0]["content"])
        self.assertEqual(captured_histories[1][1]["role"], "assistant")

        # Persistent memory auto-captured & deduplicated
        mems = orch.db.recent_memories(limit=10)
        self.assertTrue(any("cyan" in m["summary"].lower() for m in mems))
        self.assertIsNone(orch.db.add_memory_unique("my favorite color is cyan", tags="explicit"))

        # Clear chat history does not delete persistent memories
        orch.db.clear_chat_history()
        self.assertEqual(orch.db.recent_chat_turns(limit=10), [])
        self.assertTrue(any("cyan" in m["summary"].lower() for m in orch.db.recent_memories(limit=10)))

        # Forget removes matching memory
        with patch.object(orch, "_brain_stream_call", side_effect=fake_stream):
            orch.handle_user_turn("forget cyan")
        self.assertFalse(any("cyan" in m["summary"].lower() for m in orch.db.recent_memories(limit=10)))
        orch.db.close()

    def test_conversation_compaction_maintains_context_window(self) -> None:
        from unittest.mock import patch
        from phoenix_v2.brain.planner import build_chat_system_prompt
        from phoenix_v2.main import PhoenixOrchestrator

        orch = PhoenixOrchestrator(cfg=self.cfg, dry_run=True)
        for i in range(12):
            orch.db.log_message("Yatharth", "island_chat", "in", f"User message {i} about project Phoenix")
            orch.db.log_message("Phoenix", "island_chat", "out", f"Assistant reply {i} with details")

        fake_compaction = (
            "- Discussed project Phoenix architecture and local GPU setup.\n"
            "MEMORY: User is building Phoenix v2 on an RTX 4050 laptop."
        )
        with patch.object(orch, "_brain_call", return_value=fake_compaction):
            did_compact = orch.maybe_compact_chat(keep_recent=10, max_uncompacted_turns=18)

        self.assertTrue(did_compact)
        summary_rec = orch.db.get_chat_summary("island_chat")
        self.assertIn("project Phoenix architecture", summary_rec["summary"])
        self.assertNotIn("MEMORY:", summary_rec["summary"])
        remaining = orch.db.uncompacted_chat_turns("island_chat", after_id=summary_rec["compacted_up_to_id"])
        self.assertEqual(len(remaining), 10)
        mems = orch.db.recent_memories(limit=10)
        self.assertTrue(any("RTX 4050" in m["summary"] for m in mems))
        sys_prompt = build_chat_system_prompt(self.cfg, mems, rolling_summary=summary_rec["summary"])
        self.assertIn("Earlier conversation summary (compacted):", sys_prompt)
        self.assertIn("project Phoenix architecture", sys_prompt)
        orch.db.clear_chat_history("island_chat")
        self.assertEqual(orch.db.get_chat_summary("island_chat")["summary"], "")
        self.assertTrue(any("RTX 4050" in m["summary"] for m in orch.db.recent_memories(limit=10)))
        orch.db.close()

    def test_mirage_ocr_summary_bbox_matching_and_observation_fallback(self) -> None:
        from phoenix_v2.hands.mirage_driver import MirageDriver

        sample = {
            "scene": {"background": "dark blue", "style": "desktop app"},
            "text": [
                {"string": "Send Message", "bbox": [92, 176, 197, 216], "score": 0.60},
                {"string": "Unread notification from Mom: Dinner at 8pm", "bbox": [90, 439, 427, 481], "score": 0.80},
            ],
        }
        summary = MirageDriver.format_ocr_summary(sample)
        self.assertIn("Send Message", summary)
        self.assertIn("Dinner at 8pm", summary)

        hit = MirageDriver.match_text_bbox("send message", sample)
        self.assertIsNotNone(hit)
        self.assertEqual(hit[0], "Send Message")
        self.assertEqual(hit[1], [92, 176, 197, 216])

        # Verify BatchExecutor falls back to mirage_read_fn when UIA returns unavailable
        class _EmptyUIA(UIADriver):
            def read_visible_text(self, max_chars: int = 1800) -> str:
                return "UIA_UNAVAILABLE"

            def get_foreground_title(self) -> str:
                return "WhatsApp"

        ex = BatchExecutor(
            cfg=self.cfg,
            db=self.db,
            bus=self.bus,
            julia=JuliaRouter(None),
            uia=_EmptyUIA(),
            browser=BrowserDriver(Path(self._tmp.name) / "profile"),
            mirage_read_fn=lambda: summary,
            dry_run=False,
        )
        obs = ex._collect_observation("READ_SCREEN")
        self.assertIn("[Mirage OCR]", obs)
        self.assertIn("Send Message", obs)

    def test_cactus_needle3_primary_multi_call_dispatch(self) -> None:
        class _FakeCactusAgent:
            def __init__(self) -> None:
                self.reset_count = 0

            def reset(self) -> None:
                self.reset_count += 1

            def complete(self, text: str) -> dict:
                return {
                    "confidence": 0.42,
                    "function_calls": [
                        {"name": "type_text", "arguments": {"text": "hello phoenix"}},
                        {"name": "press_hotkey", "arguments": {"keys": "enter"}},
                    ],
                }

        ex = BatchExecutor(
            cfg=self.cfg,
            db=self.db,
            bus=self.bus,
            julia=JuliaRouter(None),
            uia=UIADriver(),
            browser=BrowserDriver(Path(self._tmp.name) / "profile"),
            dry_run=False,
        )
        calls_log: list[str] = []
        ex._needle_router = _FakeCactusAgent()
        ex._tool_handlers = {
            "type_text": lambda text, press_enter=False: calls_log.append(f"type:{text}") or f"typed {text}",
            "press_hotkey": lambda keys: calls_log.append(f"key:{keys}") or f"pressed {keys}",
        }
        ok, out = ex._dispatch_single_step('type "hello phoenix" and press enter')
        self.assertTrue(ok)
        self.assertIn("Needle3", out)
        self.assertEqual(calls_log, ["type:hello phoenix", "key:enter"])
        self.assertEqual(ex._needle_router.reset_count, 1)

    def test_user_initiated_whatsapp_routes_through_driver_with_approval(self) -> None:
        from phoenix_v2.brain.intent_router import TurnIntent, TurnIntentRouter
        from phoenix_v2.main import PhoenixOrchestrator

        # Verify live Cactus Needle 3 zero-regex classification on real prompts
        live_router = TurnIntentRouter(dry_run=False)
        i_unread = live_router.classify("check the unread messages of whatsapp")
        self.assertIsNotNone(i_unread)
        self.assertEqual(i_unread.kind, "check_unread_whatsapp")
        i_notif = live_router.classify("can you see notifications")
        self.assertIsNotNone(i_notif)
        self.assertEqual(i_notif.kind, "check_notifications")
        # Non-messaging prompt must return None instantly
        self.assertIsNone(live_router.classify("what is photosynthesis?"))

        # Verify orchestrator wiring for send_whatsapp_message (with Approval gate) and read-only unread check
        orch = PhoenixOrchestrator(cfg=self.cfg, dry_run=True)
        orch.intent_router.classify = lambda _t: TurnIntent("send_whatsapp_message", contact="Avika", message="hey", confidence=0.8)  # type: ignore
        reply = orch.handle_user_turn("message Avika on whatsapp saying hey")
        self.assertIn("Approvals", reply)
        self.assertIn("open_chat:Avika", orch.whatsapp.actions_log)
        self.assertIn("typed_awaiting_approval:hey", orch.whatsapp.actions_log)
        self.assertFalse(any(a.startswith("sent:") for a in orch.whatsapp.actions_log))
        pending = orch.db.list_pending_approvals()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["target"], "whatsapp:Avika")
        self.assertEqual(pending[0]["proposed_content"], "hey")

        # Read-only unread check must NEVER search/type/send to any contact
        orch.whatsapp.actions_log.clear()
        orch.intent_router.classify = lambda _t: TurnIntent("check_unread_whatsapp", confidence=0.85)  # type: ignore
        unread_reply = orch.handle_user_turn("check the unread messages of whatsapp")
        self.assertTrue(bool(unread_reply))
        self.assertEqual(orch.whatsapp.actions_log, [])
        orch.db.close()

    def test_wpn_db_wal_snapshot_catches_live_uncheckpointed_toast(self) -> None:
        import sqlite3
        from pathlib import Path

        wpn_path = Path(self._tmp.name) / "wpndatabase.db"
        writer = sqlite3.connect(str(wpn_path))
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("CREATE TABLE NotificationHandler (RecordId INTEGER PRIMARY KEY, PrimaryId TEXT)")
        writer.execute("CREATE TABLE Notification (Id INTEGER PRIMARY KEY, HandlerId INTEGER, Type TEXT, Payload BLOB)")
        writer.execute("INSERT INTO NotificationHandler VALUES (1, '5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App')")
        writer.execute(
            "INSERT INTO Notification VALUES (10, 1, 'toast', ?)",
            (b"<toast><visual><binding><text>Old</text><text>Before start</text></binding></visual></toast>",),
        )
        writer.commit()

        bus = EventBus()
        daemon = NotificationListenerDaemon(bus, self.db)
        daemon._wpn_snap_dir = Path(self._tmp.name) / "wpn_snap"
        daemon._seed_wpn_db(wpn_path)
        self.assertEqual(daemon._poll_wpn_db(wpn_path), [])

        # Simulate live Windows Push Notification written into WAL while WpnUserService holds the DB open
        writer.execute(
            "INSERT INTO Notification VALUES (11, 1, 'toast', ?)",
            (b"<toast><visual><binding><text>Mummy Ji</text><text>Dinner ready</text></binding></visual></toast>",),
        )
        writer.commit()

        found = daemon._poll_wpn_db(wpn_path)
        writer.close()
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].app, "whatsapp")
        self.assertEqual(found[0].sender, "Mummy Ji")
        self.assertEqual(found[0].body, "Dinner ready")

    def test_silent_draft_mode_defers_whatsapp_until_approve(self) -> None:
        from phoenix_v2.daemon.event_bus import EventType
        from phoenix_v2.main import PhoenixOrchestrator

        self.cfg.silent_draft_mode = True
        orch = PhoenixOrchestrator(cfg=self.cfg, dry_run=True)
        orch.bus.emit(
            EventType.NOTIFICATION,
            {"app": "whatsapp", "sender": "Riya", "body": "Notes bhej de", "trust_tier": TrustTier.TIER_3_APPROVAL.value},
        )
        self.assertEqual(orch.whatsapp.actions_log, [])
        pending = orch.db.list_pending_approvals()
        self.assertEqual(len(pending), 1)
        aid = pending[0]["id"]

        orch.bus.emit(EventType.APPROVAL_DECISION, {"id": aid, "decision": "APPROVED"})
        self.assertTrue(any(a == "open_chat:Riya" for a in orch.whatsapp.actions_log))
        self.assertTrue(any(a.startswith("sent:") for a in orch.whatsapp.actions_log))

        orch.whatsapp.actions_log.clear()
        orch.bus.emit(
            EventType.NOTIFICATION,
            {"app": "whatsapp", "sender": "Spammer", "body": "hello", "trust_tier": TrustTier.TIER_3_APPROVAL.value},
        )
        pending2 = orch.db.list_pending_approvals()
        orch.bus.emit(EventType.APPROVAL_DECISION, {"id": pending2[0]["id"], "decision": "REJECTED"})
        self.assertEqual(orch.whatsapp.actions_log, [])
        orch.db.close()

    def test_windows_sense_snapshot_and_affinity_helpers(self) -> None:
        from phoenix_v2.daemon.windows_sense import (
            WDA_EXCLUDEFROMCAPTURE,
            ensure_self_windows_excluded,
            get_system_snapshot,
        )

        snap = get_system_snapshot()
        self.assertIn("do_not_disturb", snap)
        self.assertIn("fullscreen_or_busy", snap)
        self.assertIsInstance(snap["bluetooth_batteries"], list)
        self.assertEqual(WDA_EXCLUDEFROMCAPTURE, 0x11)
        self.assertIsInstance(ensure_self_windows_excluded(), list)

    def test_db_chat_sessions_and_settings_crud(self) -> None:
        s1 = self.db.create_session("Physics Notes")
        s2 = self.db.create_session("WhatsApp Helper")
        sessions = self.db.list_sessions(limit=10)
        self.assertEqual(len(sessions), 2)
        self.assertTrue(self.db.rename_session(s1["id"], "JEE Mechanics"))
        renamed = [s for s in self.db.list_sessions() if s["id"] == s1["id"]][0]
        self.assertEqual(renamed["title"], "JEE Mechanics")

        app_key = self.db.session_app_key(s1["id"])
        self.db.log_message("user", app_key, "in", "Explain COM")
        self.assertEqual(len(self.db.recent_chat_turns(limit=5, app=app_key)), 1)

        self.db.set_setting("theme", "light")
        self.assertEqual(self.db.get_setting("theme"), "light")
        self.assertEqual(self.db.get_setting("missing_key", "fallback"), "fallback")

        self.assertTrue(self.db.delete_session(s2["id"]))
        self.assertEqual(len(self.db.list_sessions()), 1)
        cleared = self.db.clear_all_sessions()
        self.assertGreaterEqual(cleared, 1)
        self.assertEqual(len(self.db.list_sessions()), 0)

    def test_orchestrator_system_control_and_session_routing(self) -> None:
        from phoenix_v2.brain.intent_router import TurnIntent
        from phoenix_v2.main import PhoenixOrchestrator

        orch = PhoenixOrchestrator(cfg=self.cfg, dry_run=True)
        sess = orch.db.create_session("Hardware Test")
        orch.intent_router.classify = lambda _t: TurnIntent(
            kind="control_system", action="set_volume", value=45, confidence=0.92
        )
        reply = orch.handle_user_turn("set volume to 45%", session_id=sess["id"])
        self.assertIn("set_volume", reply)
        self.assertIn("45", reply)

        turns = orch.db.recent_chat_turns(limit=5, app=orch.db.session_app_key(sess["id"]))
        self.assertEqual(len(turns), 2)
        self.assertEqual(turns[0]["role"], "user")
        self.assertEqual(turns[1]["role"], "assistant")
        orch.db.close()

    def test_ui_island_and_main_app_render_paint_and_interactions(self) -> None:
        """Real PyQt6 offscreen UI test: forces paintEvent, all 7 moods, bubbles, errors, and Main App."""
        import os
        import sys

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from phoenix_v2.ui.phoenix_rig import HAS_PYQT6, MOOD_PRESETS
        if not HAS_PYQT6:
            self.skipTest("PyQt6 not installed")

        from PyQt6.QtWidgets import QApplication
        from phoenix_v2.daemon.event_bus import EventBus, EventType
        from phoenix_v2.ui.island_bridge import create_island_window

        errors: list[BaseException] = []
        prev_hook = sys.excepthook

        def _capture_hook(t, v, tb):
            errors.append(v)

        sys.excepthook = _capture_hook
        try:
            app = QApplication.instance() or QApplication([])
            bus = EventBus()
            self.db.create_session("Past Session 1")
            self.db.create_session("Past Session 2")

            island = create_island_window(bus, self.db, demo_mode=False, cfg=self.cfg)
            island.show()
            app.processEvents()
            # Force actual paintEvent on Island + Mascot + Equalizer
            self.assertFalse(island.grab().isNull())

            # Exercise every mood preset (catches MoodTargets attribute bugs)
            for mood in MOOD_PRESETS:
                island._set_mood(mood, f"Testing {mood}")
                app.processEvents()
                self.assertFalse(island.grab().isNull())

            # Expand, start chat, verify auto-collapse during working task and auto-expand on reply/STOP
            island._animate_expand(True)
            self.assertTrue(island._expanded)
            island._start_new_chat()
            bus.emit(EventType.STATUS_CHANGE, {"state": "working", "label": "Typing on screen..."}, source="test")
            app.processEvents()
            self.assertFalse(island._expanded)
            bus.emit(EventType.ASSISTANT_REPLY, {"text": "Volume set to 50%."}, source="test")
            app.processEvents()
            self.assertTrue(island._expanded)
            # Verify STOP also restores collapsed Island
            bus.emit(EventType.STATUS_CHANGE, {"state": "working", "label": "Running action..."}, source="test")
            app.processEvents()
            self.assertFalse(island._expanded)
            island.btn_stop.click()
            app.processEvents()
            self.assertTrue(island._expanded)
            bus.emit(EventType.ERROR_OCCURRED, {"message": "Test error", "retry_prompt": "retry me"}, source="test")
            island.btn_home.click()
            app.processEvents()

            self.assertIsNotNone(island._main_window)
            main_win = island._main_window
            self.assertFalse(main_win.grab().isNull())

            # Exercise Main App v2.4 palettes, Friends/Memory/Approvals/Settings tabs,
            # Light <-> Dark quick toggle, Inspector toggle, and Autonomous/Assisted/Manual modes
            from phoenix_v2.config import TrustTier
            from phoenix_v2.ui.main_app import THEME_PALETTES

            self.assertEqual(THEME_PALETTES["light"]["card_bg"], "#ffffff")
            self.assertEqual(THEME_PALETTES["light"]["text_primary"], "#0f172a")
            self.assertEqual(THEME_PALETTES["dark"]["text_primary"], "#f8fafc")

            self.db.upsert_contact("Papa", app="whatsapp", trust_tier=TrustTier.TIER_3_APPROVAL, style_notes="Always use aap")
            self.db.add_memory_unique("Prefer concise Hinglish replies", tags="manual")

            for page_idx in (0, 1, 2, 3, 4, 0):
                main_win._switch_page(page_idx)
                app.processEvents()
                self.assertFalse(main_win.grab().isNull())

            main_win._on_theme_changed("light")
            app.processEvents()
            self.assertEqual(main_win._theme, "light")
            self.assertFalse(main_win.grab().isNull())

            main_win._toggle_theme_quick()
            app.processEvents()
            self.assertEqual(main_win._theme, "dark")

            # Custom accent color switching (auto-contrast + persistence)
            from phoenix_v2.ui.main_app import build_accent_tokens, normalize_hex_color

            self.assertEqual(normalize_hex_color("invalid"), "#f59e0b")
            violet_tokens = build_accent_tokens("#8b5cf6", "dark")
            self.assertEqual(violet_tokens["accent_text"], "#ffffff")
            amber_tokens = build_accent_tokens("#f59e0b", "light")
            self.assertEqual(amber_tokens["accent_text"], "#0f172a")

            main_win._on_accent_changed("#8b5cf6")
            app.processEvents()
            self.assertEqual(main_win._accent_color, "#8b5cf6")
            self.assertEqual(self.db.get_setting("accent_color"), "#8b5cf6")
            self.assertFalse(main_win.grab().isNull())

            from phoenix_v2.ui.ui_kit import hex_to_colorref, make_vector_icon

            self.assertEqual(hex_to_colorref("#112233"), 0x00332211)
            self.assertFalse(make_vector_icon("sliders", "#f8fafc", 16).isNull())
            main_win._on_backdrop_changed("mica")
            self.assertEqual(self.db.get_setting("window_backdrop"), "mica")

            main_win._set_agent_mode("assisted")
            self.assertTrue(self.cfg.silent_draft_mode)
            main_win._set_agent_mode("autonomous")
            self.assertFalse(self.cfg.silent_draft_mode)
            main_win._toggle_inspector()
            self.assertFalse(main_win.inspector_rail.isVisible())

            main_win.close()
            island.close()
            app.processEvents()
        finally:
            sys.excepthook = prev_hook

        self.assertEqual(errors, [], f"Qt callback exceptions raised during UI render: {errors}")

    def test_orchestrator_screen_click_and_screen_type_routing(self) -> None:
        from phoenix_v2.brain.intent_router import TurnIntent
        from phoenix_v2.main import PhoenixOrchestrator

        orch = PhoenixOrchestrator(cfg=self.cfg, dry_run=True)
        orch.intent_router.classify = lambda _t: TurnIntent(kind="screen_click", query="Complete", confidence=0.8)
        r1 = orch.handle_user_turn("click on Complete button")
        self.assertIn("Complete", r1)

        orch.intent_router.classify = lambda _t: TurnIntent(kind="screen_type", query="textbox", message="", confidence=0.8)
        r2 = orch.handle_user_turn("see the screen and write about yourself in the textbox")
        self.assertIn("textbox", r2)
        self.assertIn("Phoenix", r2)

        # Pasted error logs with "Press any key to continue" must route to CHAT_ONLY, never UI automation
        route, _ = orch.julia.route_turn(
            "QEventDispatcherWin32Private::registerTimer: Failed to create a precise timer with interval 20 ms\nPress any key to continue . . ."
        )
        self.assertEqual(route, "CHAT_ONLY")
        orch.db.close()

    def test_bug_bounty_9_fixes_regression(self) -> None:
        import time as _time
        from phoenix_v2.brain.intent_router import TurnIntent
        from phoenix_v2.daemon.event_bus import EventType
        from phoenix_v2.hands.browser_driver import BrowserDriver, _validate_http_url
        from phoenix_v2.main import PhoenixOrchestrator

        # Bug #6: URL scheme validation
        self.assertFalse(_validate_http_url("javascript:alert(1)")[0])
        self.assertFalse(_validate_http_url("file:///C:/Windows/win.ini")[0])
        self.assertFalse(_validate_http_url("ftp://example.com")[0])
        ok_u, norm_u = _validate_http_url("example.com/path")
        self.assertTrue(ok_u)
        self.assertEqual(norm_u, "https://example.com/path")
        bd = BrowserDriver(Path(self._tmp.name) / "chrome_test")
        self.assertTrue(bd.navigate("javascript:alert(1)").startswith("BLOCKED_URL:"))
        bd.close()

        # Bug #3: Startup settings hydration + live SETTINGS_CHANGED update
        dummy_gguf = Path(self._tmp.name) / "custom_model.gguf"
        dummy_gguf.write_bytes(b"GGUF")
        pre_db = PhoenixDB(self.cfg.db_path)
        pre_db.set_setting("selected_model", str(dummy_gguf))
        pre_db.set_setting("silent_draft_mode", "1")
        pre_db.close()

        orch = PhoenixOrchestrator(cfg=self.cfg, dry_run=True)
        self.assertEqual(orch.cfg.brain_model_path, dummy_gguf)
        self.assertTrue(orch.cfg.silent_draft_mode)
        orch.bus.emit(EventType.SETTINGS_CHANGED, {"silent_draft_mode": False})
        self.assertFalse(orch.cfg.silent_draft_mode)

        # Bug #4 & #5: check_notifications logs to session app_key & emits session_id
        sess = orch.db.create_session("Notif Test")
        sid = sess["id"]
        captured_replies: list[dict] = []
        orch.bus.subscribe(EventType.ASSISTANT_REPLY, lambda ev: captured_replies.append(ev.payload))
        orch.intent_router.classify = lambda _t: TurnIntent(kind="check_notifications", confidence=0.9)
        orch.handle_user_turn("check notifications", session_id=sid)
        self.assertTrue(any(p.get("session_id") == sid for p in captured_replies))
        turns = orch.db.recent_chat_turns(limit=5, app=orch.db.session_app_key(sid))
        self.assertEqual(len(turns), 2)

        # Bug #9: Pronoun follow-up ('replu her with greeting') resolves last WhatsApp contact
        orch.intent_router.classify = lambda _t: None
        orch._last_whatsapp_contact = "Mummy Ji"
        r_reply = orch.handle_user_turn("replu her with greeting", session_id=sid)
        self.assertIn("Mummy Ji", r_reply)
        self.assertIn("Approvals", r_reply)

        # Bug #1: Serialized FIFO _on_user_message queue preserves strict order
        order: list[str] = []
        orig_handle = orch.handle_user_turn
        def slow_handle(txt: str, session_id=None) -> str:
            order.append(f"start:{txt}")
            _time.sleep(0.05)
            order.append(f"end:{txt}")
            return "ok"
        orch.handle_user_turn = slow_handle  # type: ignore
        orch.bus.emit(EventType.USER_MESSAGE, {"text": "first", "session_id": sid})
        orch.bus.emit(EventType.USER_MESSAGE, {"text": "second", "session_id": sid})
        orch._turn_queue.join()
        self.assertEqual(order, ["start:first", "end:first", "start:second", "end:second"])
        orch.handle_user_turn = orig_handle  # type: ignore
        orch.db.close()


if __name__ == "__main__":
    unittest.main()
