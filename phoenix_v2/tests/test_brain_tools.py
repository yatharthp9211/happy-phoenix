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


if __name__ == "__main__":
    unittest.main()
