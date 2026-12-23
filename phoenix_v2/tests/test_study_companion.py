"""Comprehensive unit & offscreen PyQt6 tests for Phoenix v2 Study Companion Suite."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from phoenix_v2.brain.brain_tools import BRAIN_TOOLS, TOOL_LABELS
from phoenix_v2.daemon.event_bus import Event, EventBus, EventType
from phoenix_v2.daemon.study_guard import StudyCompanionDaemon, clean_lecture_title, format_duration_hms
from phoenix_v2.memory.db import PhoenixDB


class TestStudyCompanionDBAndDaemon(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "study_test.db"
        self.db = PhoenixDB(self.db_path)
        self.bus = EventBus()
        self.events: list[Event] = []
        self.bus.subscribe(None, self.events.append)

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def test_study_guard_uses_zero_regex(self) -> None:
        src = (Path(__file__).resolve().parents[1] / "daemon" / "study_guard.py").read_text(encoding="utf-8")
        self.assertNotIn("import re", src)
        self.assertNotIn("re.compile", src)

    def test_clean_lecture_title_and_duration_format(self) -> None:
        self.assertEqual(
            clean_lecture_title("(3) Electrostatics One Shot JEE Main - YouTube - Google Chrome"),
            "Electrostatics One Shot JEE Main",
        )
        self.assertEqual(format_duration_hms(65), "01:05")
        self.assertEqual(format_duration_hms(3661), "01:01:01")

    def test_db_todos_sessions_videos_and_overrides(self) -> None:
        t1 = self.db.add_todo("Solve 25 Electrostatics PYQs", subject="Physics")
        t2 = self.db.add_todo("Revise Aldehydes NCERT", subject="Chemistry")
        todos = self.db.list_todos()
        self.assertEqual(len(todos), 2)
        toggled = self.db.toggle_todo(t1["id"], completed=True)
        self.assertEqual(toggled["completed"], 1)
        self.assertTrue(self.db.delete_todo(t2["id"]))
        self.assertEqual(len(self.db.list_todos()), 1)

        sess = self.db.start_study_session("Physics", "Electrostatics")
        self.db.update_study_session(sess["id"], focused_sec=1200, distracted_sec=30)
        stats = self.db.get_today_study_stats()
        self.assertEqual(stats["sessions"], 1)
        self.assertEqual(stats["focused_sec"], 1200)
        self.assertEqual(stats["distracted_sec"], 30)

        self.db.record_video_activity("Rotational Motion Lecture", "chrome.exe", "lecture", 600)
        self.db.record_video_activity("Funny Valorant Montage", "chrome.exe", "distraction", 240)
        vstats = self.db.get_today_video_stats()
        self.assertEqual(vstats["lecture_sec"], 600)
        self.assertEqual(vstats["wasted_sec"], 240)

        self.db.set_study_override("Mystery Video Title", "lecture")
        self.assertEqual(self.db.get_study_override("  mystery video title "), "lecture")

    def test_coding_app_and_tab_switch_guard_with_video_waste_and_override(self) -> None:
        clock = [1_700_000_000.0]
        cur_win = [{"title": "Electrostatics Lecture Class 12 - YouTube - Google Chrome", "process_name": "chrome.exe", "is_self": False}]

        guard = StudyCompanionDaemon(
            db=self.db,
            bus=self.bus,
            dry_run=True,
            alert_cooldown_sec=20.0,
            lecture_qa_min_sec=12,
            window_info_fn=lambda: dict(cur_win[0]),
            now_playing_fn=lambda: None,
            now_fn=lambda: clock[0],
        )

        guard.start_session(subject="Physics", topic="Electrostatics")
        # Study for 15 seconds on lecture
        for _ in range(3):
            clock[0] += 5.0
            guard.poll_once()

        st = guard.get_status()
        self.assertTrue(st["active"])
        self.assertEqual(st["focused_sec"], 15)
        self.assertEqual(st["today_videos"]["lecture_sec"], 15)

        # Switch to VS Code -> coding distraction alert + thought bubble + lecture Q&A offered!
        cur_win[0] = {"title": "main.py - Visual Studio Code", "process_name": "code.exe", "is_self": False}
        clock[0] += 5.0
        guard.poll_once()

        alerts = [e for e in self.events if e.type == EventType.STUDY_ALERT]
        thoughts = [e for e in self.events if e.type == EventType.THOUGHT_BUBBLE]
        self.assertTrue(any(a.payload.get("kind") == "coding" for a in alerts))
        self.assertTrue(any("Code" in t.payload.get("text", "") for t in thoughts))
        self.assertTrue(any(a.payload.get("kind") == "lecture_qa" for a in alerts))

        # Switch to non-lecture YouTube video -> tab-switch alert + wasted video time logged
        cur_win[0] = {"title": "Epic Gaming Roast Shorts - YouTube - Google Chrome", "process_name": "chrome.exe", "is_self": False}
        clock[0] += 25.0
        guard.poll_once()
        st2 = guard.get_status()
        self.assertGreater(st2["today_videos"]["wasted_sec"], 0)
        self.assertTrue(
            any("don't switch tabs" in t.payload.get("text", "").lower() for t in self.events if t.type == EventType.THOUGHT_BUBBLE)
        )

        # 1-tap override marks current video as lecture and reclassifies today's log
        guard.mark_current_video("lecture")
        st3 = guard.get_status()
        self.assertEqual(st3["today_videos"]["wasted_sec"], 0)

        # Dry-run Gemini Q&A handoff
        qa_msg = guard.launch_gemini_qa("Electrostatics")
        self.assertIn("Electrostatics", qa_msg)

        # Stop session
        guard.stop_session()
        self.assertFalse(guard.get_status()["active"])

    def test_break_and_water_alarms(self) -> None:
        clock = [1_700_000_000.0]
        cur_win = [{"title": "Organic Chemistry Revision NCERT - Google Chrome", "process_name": "chrome.exe", "is_self": False}]
        guard = StudyCompanionDaemon(
            db=self.db,
            bus=self.bus,
            dry_run=True,
            window_info_fn=lambda: dict(cur_win[0]),
            now_playing_fn=lambda: None,
            now_fn=lambda: clock[0],
        )
        guard.update_alarm_settings(study_block_min=5, break_min=5, water_interval_min=5)
        guard.start_session("Chemistry")

        # Advance 5 minutes in 10s ticks (dt is capped at 15s per tick)
        for _ in range(31):
            clock[0] += 10.0
            guard.poll_once()

        kinds = {e.payload.get("kind") for e in self.events if e.type == EventType.STUDY_ALERT}
        self.assertIn("break", kinds)
        self.assertIn("water", kinds)

    def test_study_brain_tools_registered(self) -> None:
        names = {t["function"]["name"] for t in BRAIN_TOOLS}
        for expected in ("study_timer", "manage_todo", "study_qa", "study_stats"):
            self.assertIn(expected, names)
            self.assertIn(expected, TOOL_LABELS)


class TestStudyCompanionUI(unittest.TestCase):
    def test_thought_bubble_and_study_hub_page_offscreen(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication  # type: ignore
        from phoenix_v2.ui.island_bridge import create_island_window
        from phoenix_v2.ui.main_app import create_main_app_window

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            db = PhoenixDB(Path(tmp) / "ui_study.db")
            bus = EventBus()
            received_cmds: list[Event] = []
            bus.subscribe(EventType.STUDY_COMMAND, received_cmds.append)

            island = create_island_window(bus, db, demo_mode=False)
            island.show()
            app.processEvents()

            # Emit floating mascot thought bubble when minimized/docked
            bus.emit(
                EventType.THOUGHT_BUBBLE,
                {
                    "text": "Back to study! Close VS Code.",
                    "mood": "alert",
                    "severity": "alert",
                    "duration_sec": 5.0,
                    "action_label": "Mark Study",
                    "action_cmd": "mark_study",
                    "action_payload": {"title": "Test"},
                },
                source="study_guard",
            )
            app.processEvents()
            self.assertTrue(island.thought_bubble.isVisible())
            self.assertIn("Back to study", island.thought_bubble.msg_lbl.text())
            self.assertTrue(island.thought_bubble.action_btn.isVisible())
            island.thought_bubble.action_btn.click()
            app.processEvents()
            self.assertTrue(any(e.payload.get("cmd") == "mark_study" for e in received_cmds))

            # Companion Hub Study & Focus page (index 5) in Light & Dark modes
            hub = create_main_app_window(bus, db)
            hub.show()
            hub._switch_page(5)
            app.processEvents()
            hub.todo_title_input.setText("Finish Rotational Motion PYQs")
            hub._on_add_todo()
            app.processEvents()
            self.assertEqual(len(db.list_todos()), 1)

            bus.emit(
                EventType.STUDY_STATUS,
                {
                    "active": True,
                    "paused": False,
                    "formatted_timer": "12:34",
                    "status_label": "Studying · 12:34",
                    "today_study": {"sessions": 1, "focused_sec": 754, "distracted_sec": 10},
                    "today_videos": {
                        "lecture_sec": 700,
                        "wasted_sec": 120,
                        "recent": [{"title": "Physics One Shot", "category": "lecture", "duration_sec": 700}],
                    },
                    "todos": db.list_todos(),
                },
                source="study_guard",
            )
            app.processEvents()
            self.assertEqual(hub.study_timer_lbl.text(), "12:34")
            self.assertIn("02:00", hub.stat_wasted_lbl.text())

            hub._apply_theme("dark")
            app.processEvents()

            # Closing Main App must hide it cleanly without closing the Island
            island._main_window = hub
            hub.close()
            app.processEvents()
            self.assertFalse(hub.isVisible())
            self.assertTrue(island.isVisible())

            # Re-opening Main App from Island must restore it cleanly
            island._open_main_app()
            app.processEvents()
            self.assertTrue(hub.isVisible())

            hub.hide()
            island.close()
            app.processEvents()
            db.close()


if __name__ == "__main__":
    unittest.main()
