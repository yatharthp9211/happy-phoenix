"""Unit tests for the main 8B brain native tool-calling loop."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from phoenix_v2.brain.brain_tools import BRAIN_TOOLS, TOOL_LABELS
from phoenix_v2.config import PhoenixConfig
from phoenix_v2.main import PhoenixOrchestrator


class TestBrainNativeToolLoop(unittest.TestCase):
    def _make_orch(self) -> PhoenixOrchestrator:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = PhoenixConfig(db_path=Path(tmp.name) / "test.db")
        orch = PhoenixOrchestrator(cfg=cfg, dry_run=False)
        self.addCleanup(orch.db.close)
        orch.servers.brain.is_healthy = MagicMock(return_value=True)
        return orch

    def test_tool_registry_schema_is_valid(self) -> None:
        self.assertGreaterEqual(len(BRAIN_TOOLS), 10)
        names = set()
        for t in BRAIN_TOOLS:
            self.assertEqual(t.get("type"), "function")
            fn = t["function"]
            self.assertTrue(fn["name"])
            self.assertTrue(fn["description"])
            self.assertEqual(fn["parameters"]["type"], "object")
            names.add(fn["name"])
            self.assertIn(fn["name"], TOOL_LABELS)
        self.assertIn("read_screen", names)
        self.assertIn("click_on_screen", names)
        self.assertIn("control_system", names)

    def test_direct_chat_without_tool_calls(self) -> None:
        orch = self._make_orch()
        orch.servers.chat_with_tools = MagicMock(
            return_value=("Paris is the capital of France.", [], {"role": "assistant", "content": "Paris is the capital of France."})
        )
        reply = orch._brain_agent_call("sys", "What is the capital of France?")
        self.assertEqual(reply, "Paris is the capital of France.")
        self.assertEqual(orch.servers.chat_with_tools.call_count, 1)

    def test_brain_calls_read_screen_then_solves_with_thinking(self) -> None:
        orch = self._make_orch()
        orch._capture_universal_screen_context = MagicMock(
            return_value="[SCREEN VISION]\nQuestion: Compute 2+2. Options: A) 3 B) 4"
        )
        tc_msg = {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "call_1", "type": "function", "function": {"name": "read_screen", "arguments": '{"question": "solve"}'}}
            ],
        }
        orch.servers.chat_with_tools = MagicMock(
            side_effect=[
                ("", [{"id": "call_1", "name": "read_screen", "arguments": {"question": "solve"}}], tc_msg),
                ("The answer is B) 4.", [], {"role": "assistant", "content": "The answer is B) 4."}),
            ]
        )
        reply = orch._brain_agent_call("sys", "solve the questio on screen and explain how")
        self.assertEqual(reply, "The answer is B) 4.")
        self.assertEqual(orch.servers.chat_with_tools.call_count, 2)
        # Second call should have enabled thinking and 4096 tokens after read_screen
        second_kwargs = orch.servers.chat_with_tools.call_args_list[1].kwargs
        self.assertTrue(second_kwargs["enable_thinking"])
        self.assertEqual(second_kwargs["max_tokens"], 4096)

    def test_unknown_tool_returns_error_string(self) -> None:
        orch = self._make_orch()
        out = orch._dispatch_brain_tool("nonexistent_tool", {})
        self.assertIn("Unknown tool", out)

    def test_whatsapp_draft_and_send_use_real_driver_methods(self) -> None:
        orch = self._make_orch()
        orch.whatsapp.open_and_select_chat = MagicMock(return_value="Opened WhatsApp chat: Udisha")
        orch.whatsapp.type_draft = MagicMock(return_value="Typed draft")
        orch.whatsapp.confirm_and_send = MagicMock(return_value="Sent to Udisha")

        draft_res = orch._dispatch_brain_tool(
            "whatsapp_action",
            {"action": "draft_reply", "contact": "Udisha", "message": "Hey Udisha, I'm Phoenix!"},
        )
        self.assertIn("Opened WhatsApp chat: Udisha", draft_res)
        self.assertIn("Approvals", draft_res)
        orch.whatsapp.open_and_select_chat.assert_called_once_with("Udisha")
        orch.whatsapp.type_draft.assert_called_once_with("Hey Udisha, I'm Phoenix!", send=False)

        send_res = orch._dispatch_brain_tool(
            "whatsapp_action",
            {"action": "send_message", "contact": "Udisha"},
        )
        self.assertEqual(send_res, "Sent to Udisha")
        orch.whatsapp.confirm_and_send.assert_called_once()

    def test_ask_user_quick_replies_and_resume_flow(self) -> None:
        from phoenix_v2.daemon.event_bus import EventType
        from phoenix_v2.ui.phoenix_rig import MOOD_PRESETS

        self.assertIn("waiting_user", MOOD_PRESETS)
        self.assertIn("loading_app", MOOD_PRESETS)

        orch = self._make_orch()
        events: list[tuple[EventType, dict]] = []
        orch.bus.subscribe(EventType.STATUS_CHANGE, lambda ev: events.append((ev.type, ev.payload)))
        orch.bus.subscribe(EventType.QUICK_REPLIES, lambda ev: events.append((ev.type, ev.payload)))

        ask_msg = {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_ask",
                    "type": "function",
                    "function": {
                        "name": "ask_user",
                        "arguments": '{"question": "Who should I message on WhatsApp?", "quick_replies": ["Udisha", "Aarav"]}',
                    },
                }
            ],
        }
        orch.servers.chat_with_tools = MagicMock(
            return_value=(
                "",
                [
                    {
                        "id": "call_ask",
                        "name": "ask_user",
                        "arguments": {
                            "question": "Who should I message on WhatsApp?",
                            "quick_replies": ["Udisha", "Aarav"],
                        },
                    }
                ],
                ask_msg,
            )
        )

        reply = orch._brain_agent_call("sys", "send a hi on whatsapp")
        self.assertEqual(reply, "Who should I message on WhatsApp?")
        self.assertIsNotNone(orch._pending_clarification)
        self.assertTrue(any(t == EventType.STATUS_CHANGE and p.get("state") == "waiting_user" for t, p in events))
        self.assertTrue(any(t == EventType.QUICK_REPLIES and p.get("options") == ["Udisha", "Aarav"] for t, p in events))

    def test_wait_for_app_emits_loading_app_mood(self) -> None:
        from phoenix_v2.daemon.event_bus import EventType

        orch = self._make_orch()
        statuses: list[str] = []
        orch.bus.subscribe(EventType.STATUS_CHANGE, lambda ev: statuses.append(str(ev.payload.get("state"))))
        orch.executor._wait_and_focus_last_opened_app = MagicMock(return_value=True)
        out = orch._dispatch_brain_tool("wait_for_app", {"app_name": "WhatsApp", "timeout_sec": 5})
        self.assertIn("loaded and focused", out)
        self.assertIn("loading_app", statuses)


    def test_clean_spotify_target_strips_noise_phrases(self) -> None:
        from phoenix_v2.main import PhoenixOrchestrator

        self.assertEqual(
            PhoenixOrchestrator._clean_spotify_target("click on sapphire on spotify on my screen"),
            "sapphire",
        )
        self.assertEqual(
            PhoenixOrchestrator._clean_spotify_target("play Sapphire on my screen."),
            "Sapphire",
        )
        self.assertEqual(
            PhoenixOrchestrator._clean_spotify_target("DtMF on spotify"),
            "DtMF",
        )

    def test_spotify_on_screen_never_hijacked_by_background_youtube(self) -> None:
        from unittest.mock import patch
        from phoenix_v2.brain.intent_router import TurnIntentRouter

        router = TurnIntentRouter(min_confidence=0.6)
        fake_agent = MagicMock()
        fake_agent.complete.return_value = {
            "function_calls": [{"name": "youtube_control", "arguments": {"action": "play", "query": "Sapphire"}}],
            "confidence": 0.92,
        }
        router._agent = fake_agent
        with patch(
            "phoenix_v2.daemon.windows_sense.get_top_user_window_info",
            return_value={"process_name": "spotify.exe", "title": "Spotify", "is_self": False},
        ):
            intent = router.classify("play Sapphire on my screen.", youtube_active=True)
        self.assertIsNotNone(intent)
        self.assertEqual(intent.kind, "screen_click")
        self.assertEqual(intent.query, "Sapphire")

    def test_consecutive_notifications_coalesced_into_single_reply(self) -> None:
        import time
        from phoenix_v2.daemon.event_bus import EventType

        orch = self._make_orch()
        orch.dry_run = True
        orch.cfg.notif_debounce_sec = 0.15
        orch.cfg.notif_max_batch_wait_sec = 1.0
        orch.whatsapp.open_and_select_chat = MagicMock(return_value="Opened Avika")
        orch.whatsapp.read_chat_context = MagicMock(return_value="")
        orch.whatsapp.type_draft = MagicMock(return_value="Typed draft")
        prompts_seen: list[str] = []

        def fake_brain(_sys: str, user_p: str, **_kw: object) -> str:
            prompts_seen.append(user_p)
            return "Haan ho gaya, tumhara hua?"

        orch._brain_call = fake_brain  # type: ignore[method-assign]
        orch.bus.emit(
            EventType.NOTIFICATION,
            {"sender": "Avika", "app": "whatsapp", "body": "Hlo", "_force_debounce": True},
        )
        time.sleep(0.05)
        orch.bus.emit(
            EventType.NOTIFICATION,
            {"sender": "Avika", "app": "whatsapp", "body": "Bhojan hua", "_force_debounce": True},
        )
        deadline = time.monotonic() + 1.5
        while not prompts_seen and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(len(prompts_seen), 1)
        self.assertIn("- Hlo", prompts_seen[0])
        self.assertIn("- Bhojan hua", prompts_seen[0])

    def test_late_followup_during_generation_triggers_re_draft(self) -> None:
        from phoenix_v2.daemon.event_bus import Event, EventType

        orch = self._make_orch()
        orch.dry_run = True
        orch.whatsapp.open_and_select_chat = MagicMock(return_value="Opened Avika")
        orch.whatsapp.read_chat_context = MagicMock(return_value="")
        orch.whatsapp.type_draft = MagicMock(return_value="Typed draft")
        prompts_seen: list[str] = []

        def fake_brain(_sys: str, user_p: str, **_kw: object) -> str:
            prompts_seen.append(user_p)
            if len(prompts_seen) == 1:
                with orch._notif_batch_lock:
                    orch._notif_batches[("whatsapp", "avika")] = {
                        "bodies": ["Bhojan hua"],
                        "latest_ev": Event(type=EventType.NOTIFICATION, payload={"sender": "Avika", "app": "whatsapp", "body": "Bhojan hua"}),
                        "first_ts": 0.0,
                        "timer": None,
                    }
            return "Haan ho gaya!"

        orch._brain_call = fake_brain  # type: ignore[method-assign]
        orch._handle_notification_locked(
            Event(type=EventType.NOTIFICATION, payload={"sender": "Avika", "app": "whatsapp", "body": "Hlo"})
        )
        self.assertEqual(len(prompts_seen), 2)
        self.assertIn("- Hlo", prompts_seen[1])
        self.assertIn("- Bhojan hua", prompts_seen[1])


if __name__ == "__main__":
    unittest.main()
