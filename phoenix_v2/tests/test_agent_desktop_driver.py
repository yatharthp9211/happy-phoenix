"""Unit tests for phoenix_v2.hands.agent_desktop_driver.AgentDesktopDriver."""

from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from phoenix_v2.hands.agent_desktop_driver import AgentDesktopDriver


_SAMPLE_SNAPSHOT = {
    "version": "2.7",
    "ok": True,
    "command": "snapshot",
    "data": {
        "app": "Calculator",
        "snapshot_id": "s8f3k2p9",
        "ref_count": 2,
        "complete": True,
        "tree": {
            "role": "window",
            "name": "Calculator",
            "children": [
                {
                    "role": "button",
                    "name": "Seven",
                    "ref_id": "@s8f3k2p9:e1",
                    "available_actions": ["Click"],
                },
                {
                    "role": "edit",
                    "name": "Search",
                    "ref_id": "@s8f3k2p9:e2",
                    "available_actions": ["SetValue", "TypeText"],
                },
            ],
        },
    },
}


class TestAgentDesktopDriver(unittest.TestCase):
    def test_dry_run_and_flatten_refs(self) -> None:
        drv = AgentDesktopDriver(dry_run=True)
        self.assertIn("DRY_RUN", drv.find_and_click("Seven") or "")
        self.assertIn("DRY_RUN", drv.find_and_type("Search", "hello") or "")
        refs = AgentDesktopDriver.flatten_refs(_SAMPLE_SNAPSHOT["data"]["tree"])
        self.assertEqual(len(refs), 2)
        self.assertEqual(refs[0]["ref_id"], "@s8f3k2p9:e1")
        self.assertEqual(refs[1]["name"], "Search")

    def test_headless_click_auto_retries_headed_on_policy_denied(self) -> None:
        drv = AgentDesktopDriver(binary="agent-desktop.exe", state_home=Path("."), dry_run=False)
        snap_proc = subprocess.CompletedProcess(args=[], returncode=0, stdout=json.dumps(_SAMPLE_SNAPSHOT), stderr="")
        denied_proc = subprocess.CompletedProcess(
            args=[],
            returncode=1,
            stdout=json.dumps(
                {
                    "ok": False,
                    "error": {
                        "code": "POLICY_DENIED",
                        "message": "Requires --headed",
                        "details": {"foreground_effect": True},
                    },
                }
            ),
            stderr="",
        )
        ok_proc = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=json.dumps({"ok": True, "data": {"disposition": {"delivery": "delivered_verified"}}}),
            stderr="",
        )
        with mock.patch("subprocess.run", side_effect=[snap_proc, denied_proc, ok_proc]) as mock_run:
            out = drv.find_and_click("Seven")
        self.assertIsNotNone(out)
        assert out is not None
        self.assertIn("@s8f3k2p9:e1", out)
        self.assertIn("delivered_verified", out)
        self.assertEqual(mock_run.call_count, 3)
        self.assertNotIn("--headed", mock_run.call_args_list[1].args[0])
        self.assertIn("--headed", mock_run.call_args_list[2].args[0])

    def test_find_and_type_uses_set_value_stdin(self) -> None:
        drv = AgentDesktopDriver(binary="agent-desktop.exe", state_home=Path("."), dry_run=False)
        snap_proc = subprocess.CompletedProcess(args=[], returncode=0, stdout=json.dumps(_SAMPLE_SNAPSHOT), stderr="")
        set_proc = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=json.dumps({"ok": True, "data": {"disposition": {"delivery": "delivered_verified"}}}),
            stderr="",
        )
        with mock.patch("subprocess.run", side_effect=[snap_proc, set_proc]) as mock_run:
            out = drv.find_and_type("Search", "rotational motion")
        self.assertIsNotNone(out)
        assert out is not None
        self.assertIn("@s8f3k2p9:e2", out)
        self.assertEqual(mock_run.call_args_list[1].kwargs.get("input"), "rotational motion")

    def test_batch_executor_click_named_handles_str_and_none(self) -> None:
        from phoenix_v2.hands.batch_executor import BatchExecutor
        from phoenix_v2.hands.mirage_driver import MirageDriver

        ex = BatchExecutor.__new__(BatchExecutor)
        ex.julia = mock.MagicMock()
        ex.uia = mock.MagicMock()
        ex.uia.snapshot_elements.return_value = []
        ex._last_opened_app = "calculator"
        ex.vision_fn = lambda target: f"vision:{target}"

        hit_drv = mock.MagicMock()
        hit_drv.available = True
        hit_drv.find_and_click.return_value = "Clicked 'Seven' via agent-desktop (@s1:e1, delivered_verified)."
        ex.agent_desktop = hit_drv
        self.assertIn("Clicked 'Seven'", ex._do_click_named("seven"))

        miss_drv = mock.MagicMock()
        miss_drv.available = True
        miss_drv.find_and_click.return_value = None
        ex.agent_desktop = miss_drv
        self.assertEqual(ex._do_click_named("seven"), "vision:seven")

        # Digit-word aliasing: "7" matches "Seven" and Mirage rejects 2-char "VE" for "seven"
        refs = AgentDesktopDriver.flatten_refs(_SAMPLE_SNAPSHOT["data"]["tree"])
        picked = AgentDesktopDriver._pick_best_ref("7", refs)
        self.assertIsNotNone(picked)
        assert picked is not None
        self.assertEqual(picked["name"], "Seven")
        self.assertIsNone(
            MirageDriver.match_text_bbox("seven", {"text": [{"string": "VE", "bbox": [0, 0, 10, 10]}]})
        )

        # Win32 title-bar [menuitem] 'System' must be skipped in favor of Settings nav 'System'
        sys_refs = [
            {"ref_id": "@s2:e1", "role": "menuitem", "name": "System"},
            {"ref_id": "@s2:e2", "role": "listitem", "name": "System"},
        ]
        picked_sys = AgentDesktopDriver._pick_best_ref("System", sys_refs)
        self.assertIsNotNone(picked_sys)
        assert picked_sys is not None
        self.assertEqual(picked_sys["ref_id"], "@s2:e2")

        # Compound YouTube + Notepad prompts must bypass single-intent fast-path
        from phoenix_v2.brain.intent_router import TurnIntentRouter

        router = TurnIntentRouter()
        self.assertIsNone(
            router.classify('play rotational motion one shot JEE on youtube, then open notepad and type "Physics"')
        )

    def test_ordinal_link_and_new_tab_search(self) -> None:
        from phoenix_v2.hands.batch_executor import BatchExecutor

        # Google Search snapshot: nav chrome links + real organic search result links
        google_refs = [
            {"ref_id": "@g:e1", "role": "link", "name": "Skip to main content"},
            {"ref_id": "@g:e2", "role": "link", "name": "Images"},
            {"ref_id": "@g:e3", "role": "link", "name": "Sign in"},
            {"ref_id": "@g:e4", "role": "link", "name": "Quantum Computing - Wikipedia"},
            {"ref_id": "@g:e5", "role": "link", "name": "What Is Quantum Computing? | IBM"},
            {"ref_id": "@g:e6", "role": "link", "name": "Quantum computing explained - MIT"},
            {"ref_id": "@g:e7", "role": "tabitem", "name": "Google Search"},
            {"ref_id": "@g:e8", "role": "tabitem", "name": "YouTube"},
        ]
        picked_2nd = AgentDesktopDriver._pick_best_ref("open the 2nd link on my screen", google_refs)
        self.assertIsNotNone(picked_2nd)
        assert picked_2nd is not None
        self.assertEqual(picked_2nd["ref_id"], "@g:e5")

        picked_1st_res = AgentDesktopDriver._pick_best_ref("first result", google_refs)
        self.assertIsNotNone(picked_1st_res)
        assert picked_1st_res is not None
        self.assertEqual(picked_1st_res["ref_id"], "@g:e4")

        picked_2nd_tab = AgentDesktopDriver._pick_best_ref("2nd tab", google_refs)
        self.assertIsNotNone(picked_2nd_tab)
        assert picked_2nd_tab is not None
        self.assertEqual(picked_2nd_tab["ref_id"], "@g:e8")

        # _do_web_search strips trailing "in a new tab" / "on google"
        ex = BatchExecutor.__new__(BatchExecutor)
        ex.dry_run = True
        out = ex._do_web_search("quantum computing on google in a new tab")
        self.assertEqual(out, "[DRY_RUN] Opened web search for 'quantum computing'")

        # Pasted JEE maths / conic sections problems must route to CHAT_ONLY, never Calculator
        from phoenix_v2.brain.router_julia import JuliaRouter

        jr = JuliaRouter()
        route, _ = jr.route_turn(
            "The eccentricity of an ellipse E with centre at the origin O is sqrt(3)/2 and its directrices are x = +-4*sqrt(3)/3. "
            "Let H be a hyperbola whose eccentricity is equal to the length of semi-major axis of E, "
            "and whose length of latus rectum is equal to the length of minor axis of E. "
            "Then the distance between the foci of H is :"
        )
        self.assertEqual(route, "CHAT_ONLY")


if __name__ == "__main__":
    unittest.main()
