"""Unit tests for phoenix_v2.hands.gemini_driver.GeminiDriver."""

from __future__ import annotations

import unittest
from unittest import mock

from phoenix_v2.brain.intent_router import TurnIntentRouter
from phoenix_v2.hands.gemini_driver import GeminiDriver


class TestGeminiDriver(unittest.TestCase):
    def test_dry_run_actions(self) -> None:
        drv = GeminiDriver(dry_run=True)
        self.assertIn("DRY_RUN", drv.send_message("hello gemini"))
        self.assertIn("DRY_RUN", drv.take_and_upload_screenshot("status check"))
        self.assertIn("DRY_RUN", drv.read_latest_reply())
        self.assertIn("DRY_RUN", drv.execute_action("screenshot", message="test"))
        self.assertIn("DRY_RUN", drv.run_qa_loop(mock.Mock(), max_turns=3))

    def test_qa_loop_executes_command_uploads_screenshot_and_stops_on_stop_qa(self) -> None:
        drv = GeminiDriver(dry_run=False)
        orch = mock.Mock()
        orch.handle_user_turn.return_value = "Searched YouTube for rotational motion."

        replies = [
            "search rotational motion on youtube",
            "take a screenshot so I can check it",
            "Looks great! STOP_QA",
        ]
        sent: list[str] = []
        shots: list[str] = []

        with (
            mock.patch.object(drv, "is_gemini_visible", return_value=True),
            mock.patch.object(drv, "read_latest_reply", return_value="initial"),
            mock.patch.object(drv, "wait_for_new_reply", side_effect=replies),
            mock.patch.object(drv, "send_message", side_effect=lambda m: sent.append(m) or "ok"),
            mock.patch.object(drv, "take_and_upload_screenshot", side_effect=lambda caption="", include_phoenix=True: shots.append(caption) or "ok"),
        ):
            summary = drv.run_qa_loop(orch, max_turns=5)

        self.assertIn("STOP_QA", summary)
        self.assertIn("2 turn(s)", summary)
        orch.handle_user_turn.assert_called_once_with("search rotational motion on youtube", _from_gemini_qa=True)
        self.assertGreaterEqual(len(sent), 2)
        self.assertIn("Searched YouTube for rotational motion.", sent[1])
        self.assertEqual(len(shots), 1)

    def test_qa_loop_respects_stop_check(self) -> None:
        drv = GeminiDriver(dry_run=False)
        orch = mock.Mock()
        with (
            mock.patch.object(drv, "is_gemini_visible", return_value=True),
            mock.patch.object(drv, "read_latest_reply", return_value="prev"),
            mock.patch.object(drv, "send_message", return_value="ok"),
        ):
            summary = drv.run_qa_loop(orch, max_turns=5, stop_check=lambda: True)
        self.assertIn("user aborted", summary)
        orch.handle_user_turn.assert_not_called()

    def test_intent_router_gemini_chat_routes_cleanly(self) -> None:
        router = TurnIntentRouter(dry_run=False)
        fake_agent = mock.Mock()
        fake_agent.complete.return_value = {
            "function_calls": [
                {"name": "gemini_chat", "arguments": {"action": "screenshot", "message": "current state"}}
            ],
            "confidence": 0.91,
        }
        router._agent = fake_agent
        intent = router.classify("send a screenshot to gemini")
        self.assertIsNotNone(intent)
        assert intent is not None
        self.assertEqual(intent.kind, "gemini_action")
        self.assertEqual(intent.action, "screenshot")
        self.assertEqual(intent.message, "current state")

    def test_gemini_window_filter_and_oneshot_question(self) -> None:
        self.assertFalse(GeminiDriver._is_gemini_app_window("gemini_live_bot - File Explorer", "CabinetWClass"))
        self.assertFalse(GeminiDriver._is_gemini_app_window(r"C:\python projects\gemini_live_bot", "CASCADIA_HOSTING_WINDOW_CLASS"))
        self.assertFalse(GeminiDriver._is_gemini_app_window("gemini_live_bot - Search", "Chrome_WidgetWin_1"))
        self.assertTrue(GeminiDriver._is_gemini_app_window("Gemini", "Chrome_WidgetWin_1"))
        self.assertTrue(GeminiDriver._is_gemini_app_window("Google Gemini - Google Chrome", "Chrome_WidgetWin_1"))

        router = TurnIntentRouter(dry_run=False)
        fake_agent = mock.Mock()
        fake_agent.complete.return_value = {
            "function_calls": [{"name": "gemini_chat", "arguments": {"action": "start_loop", "message": ""}}],
            "confidence": 0.88,
        }
        router._agent = fake_agent
        intent = router.classify("open gemini and search for what is quantum computing and tell me the output")
        self.assertIsNotNone(intent)
        assert intent is not None
        self.assertEqual(intent.kind, "gemini_action")
        self.assertEqual(intent.action, "send")
        self.assertEqual(intent.message, "what is quantum computing")


if __name__ == "__main__":
    unittest.main()
