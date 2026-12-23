"""Unit tests for BatchExecutor desktop safety lock and fail-fast step checks."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from phoenix_v2.config import PhoenixConfig
from phoenix_v2.daemon.event_bus import EventBus
from phoenix_v2.hands.batch_executor import BatchExecutor
from phoenix_v2.memory.db import PhoenixDB


class TestBatchExecutorSafety(unittest.TestCase):
    def _make_exec(self) -> BatchExecutor:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = PhoenixConfig(db_path=Path(tmp.name) / "test.db")
        db = PhoenixDB(cfg.db_path)
        self.addCleanup(db.close)
        bus = EventBus()
        uia = MagicMock()
        julia = MagicMock()
        ex = BatchExecutor(cfg=cfg, db=db, bus=bus, uia=uia, browser=MagicMock(), julia=julia, dry_run=False)
        ex._focus_last_opened_app_if_needed = MagicMock()
        ex._focus_top_non_phoenix_window_if_self_focused = MagicMock(return_value=(0, None))
        return ex

    def test_refuses_to_type_on_windows_desktop(self) -> None:
        ex = self._make_exec()
        ex.uia.get_foreground_title.return_value = "Program Manager"
        with patch("phoenix_v2.hands.batch_executor.pyautogui") as mock_gui:
            out = ex._do_type("hi", press_enter=True)
            self.assertTrue(out.startswith("ABORTED:"))
            mock_gui.write.assert_not_called()
            mock_gui.press.assert_not_called()

    def test_refuses_to_type_into_phoenix_itself(self) -> None:
        ex = self._make_exec()
        ex.uia.get_foreground_title.return_value = "PHOENIX — Companion Hub"
        with patch("phoenix_v2.hands.batch_executor.pyautogui") as mock_gui:
            out = ex._do_type("hi", press_enter=True)
            self.assertTrue(out.startswith("ABORTED:"))
            mock_gui.write.assert_not_called()

    def test_allows_typing_when_real_app_is_focused(self) -> None:
        ex = self._make_exec()
        ex.uia.get_foreground_title.return_value = "Snapchat"
        with patch("phoenix_v2.hands.batch_executor.pyautogui") as mock_gui:
            out = ex._do_type("hi", press_enter=True)
            self.assertEqual(out, "Typed 'hi' + Enter")
            mock_gui.write.assert_called_once_with("hi", interval=0.02)
            mock_gui.press.assert_called_once_with("enter")

    def test_output_indicates_failure_catches_missed_clicks_and_aborts(self) -> None:
        self.assertTrue(BatchExecutor._output_indicates_failure("ABORTED: Refusing to type"))
        self.assertTrue(BatchExecutor._output_indicates_failure("Element 'Ana Didi' not found in UIA tree"))
        self.assertTrue(BatchExecutor._output_indicates_failure("Could not find 'Ana Didi' on screen"))
        self.assertFalse(BatchExecutor._output_indicates_failure("Clicked 'Ana Didi' at (400, 300)"))


if __name__ == "__main__":
    unittest.main()
