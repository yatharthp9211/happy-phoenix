"""Unit tests for phoenix_v2.hands.youtube_driver.YouTubeDriver."""

from __future__ import annotations

import unittest
from typing import Any, Callable
from unittest import mock

from phoenix_v2.hands.skill_packs import SkillPackRegistry
from phoenix_v2.hands.youtube_driver import YouTubeDriver, _format_mmss, _is_youtube_url

_YT_BASE = "https://www.youtube.com"
_DEMO_WATCH = _YT_BASE + "/watch?v=demo123"
_DEMO_LOFI = _YT_BASE + "/watch?v=demo999"


class _FakeKeyboard:
    def __init__(self) -> None:
        self.pressed: list[str] = []

    def press(self, key: str) -> None:
        self.pressed.append(key)


class _FakeButton:
    def __init__(self) -> None:
        self.clicked = False

    def click(self) -> None:
        self.clicked = True


class _FakePage:
    def __init__(self, url: str = _DEMO_WATCH) -> None:
        self.url = url
        self.keyboard = _FakeKeyboard()
        self.visited: list[str] = []
        self.buttons: dict[str, _FakeButton] = {}
        self.video_paused = False
        self.current_time = 45.0
        self.duration = 300.0
        self.speed = 1.0
        self.muted = False
        self.back_called = False

    def goto(self, url: str, **_kw: Any) -> None:
        self.url = url
        self.visited.append(url)

    def wait_for_selector(self, _sel: str, **_kw: Any) -> None:
        return None

    def title(self) -> str:
        return "Rotational Motion One Shot - YouTube"

    def go_back(self, **_kw: Any) -> None:
        self.back_called = True

    def query_selector(self, sel: str) -> Any:
        return self.buttons.get(sel)

    def evaluate(self, script: str) -> Any:
        if "ytd-video-renderer a#video-title" in script and "href" in script:
            return {"title": "Lofi Hip Hop Radio", "href": _DEMO_LOFI}
        if "ytd-video-renderer a#video-title" in script:
            return ["Video One", "Video Two"]
        if "already_paused" in script:
            if self.video_paused:
                return "already_paused"
            self.video_paused = True
            return "paused"
        if "already_playing" in script:
            if not self.video_paused:
                return "already_playing"
            self.video_paused = False
            return "playing"
        if "v.currentTime +" in script:
            self.current_time += 15.0
            return self.current_time
        if "v.currentTime -" in script:
            self.current_time = max(0.0, self.current_time - 10.0)
            return self.current_time
        if "v.currentTime = Math.min" in script:
            self.current_time = 120.0
            return True
        if "v.playbackRate =" in script:
            self.speed = 1.5
            return True
        if "v.muted = !v.muted" in script:
            self.muted = not self.muted
            return self.muted
        if "ytd-watch-metadata" in script:
            return {
                "title": "Rotational Motion One Shot",
                "channel": "Physics Wallah",
                "paused": self.video_paused,
                "currentTime": self.current_time,
                "duration": self.duration,
                "speed": self.speed,
                "url": self.url,
            }
        return None


class _FakeBrowser:
    def __init__(self, page: _FakePage) -> None:
        self.available = True
        self.has_active_page = True
        self._page = page
        self.navigated: list[str] = []

    def run_on_page(self, fn: Callable[[Any], Any], **_kw: Any) -> Any:
        return fn(self._page)

    def navigate(self, url: str) -> str:
        self.navigated.append(url)
        self._page.url = url
        return f"Navigated to {url}"


class TestYouTubeDriver(unittest.TestCase):
    def test_helpers(self) -> None:
        self.assertEqual(_format_mmss(65), "1:05")
        self.assertEqual(_format_mmss(3661), "1:01:01")
        self.assertTrue(_is_youtube_url(_DEMO_WATCH))
        self.assertFalse(_is_youtube_url("javascript:alert(1)"))
        self.assertFalse(_is_youtube_url("https://example.org/watch"))

    def test_dry_run_actions(self) -> None:
        drv = YouTubeDriver(dry_run=True)
        self.assertIn("DRY_RUN", drv.execute_action("play", query="believer"))
        self.assertIn("DRY_RUN", drv.execute_action("search", query="python tutorial"))
        self.assertIn("DRY_RUN", drv.execute_action("pause"))
        self.assertIn("DRY_RUN", drv.execute_action("resume"))
        self.assertIn("DRY_RUN", drv.execute_action("seek_forward", value="30"))
        self.assertIn("DRY_RUN", drv.execute_action("seek_backward", value="15"))
        self.assertIn("DRY_RUN", drv.execute_action("set_speed", value="1.5x"))
        self.assertIn("DRY_RUN", drv.execute_action("skip_ad"))
        self.assertIn("DRY_RUN", drv.execute_action("fullscreen"))
        self.assertIn("DRY_RUN", drv.execute_action("theater"))
        self.assertIn("DRY_RUN", drv.execute_action("captions"))
        self.assertIn("DRY_RUN", drv.execute_action("mute"))
        self.assertIn("DRY_RUN", drv.execute_action("now_playing"))
        self.assertIn("DRY_RUN", drv.execute_action("open_section", query="watch_later"))
        self.assertIn("Blocked", drv.play_url("https://example.org/bad"))

    def test_playwright_end_to_end_controls(self) -> None:
        page = _FakePage()
        skip_btn = _FakeButton()
        next_btn = _FakeButton()
        page.buttons["button.ytp-skip-ad-button"] = skip_btn
        page.buttons["a.ytp-next-button"] = next_btn
        browser = _FakeBrowser(page)
        drv = YouTubeDriver(browser=browser, dry_run=False)

        play_out = drv.play("lofi hip hop")
        self.assertIn("Lofi Hip Hop Radio", play_out)
        self.assertEqual(page.url, _DEMO_LOFI)

        search_out = drv.search("calculus")
        self.assertIn("Video One", search_out)

        self.assertIn("Paused", drv.pause())
        self.assertIn("already paused", drv.pause())
        self.assertIn("Resumed", drv.resume())
        self.assertIn("already playing", drv.resume())

        self.assertIn("Fast-forwarded 15s", drv.seek_forward(15))
        self.assertIn("Rewound 10s", drv.seek_backward(10))
        self.assertIn("2:00", drv.seek_to(120))
        self.assertIn("1.5x", drv.set_speed(1.5))

        self.assertIn("Muted", drv.toggle_mute())
        self.assertIn("Unmuted", drv.toggle_mute())

        drv.toggle_fullscreen()
        drv.toggle_theater()
        drv.toggle_captions()
        drv.toggle_miniplayer()
        self.assertEqual(page.keyboard.pressed, ["f", "t", "c", "i"])

        self.assertIn("Skipped the YouTube ad", drv.skip_ad())
        self.assertTrue(skip_btn.clicked)

        self.assertIn("next YouTube video", drv.next_video())
        self.assertTrue(next_btn.clicked)

        self.assertIn("previous YouTube video", drv.previous_video())
        self.assertTrue(page.back_called)

        np = drv.read_now_playing()
        self.assertIn("Rotational Motion One Shot", np)
        self.assertIn("Physics Wallah", np)

    def test_skill_pack_delegates_to_youtube_driver(self) -> None:
        yt = mock.Mock()
        yt.play.return_value = "Playing on YouTube: Believer"
        yt.search.return_value = "Opened YouTube search for python"
        reg = SkillPackRegistry(local_drivers=[])
        r1 = reg.dispatch("play believer on youtube", {"youtube": yt, "dry_run": False})
        self.assertTrue(r1.handled)
        yt.play.assert_called_once_with("believer")

        r2 = reg.dispatch("search python on youtube", {"youtube": yt, "dry_run": False})
        self.assertTrue(r2.handled)
        yt.search.assert_called_once_with("python")

    def test_native_pwa_search_uses_slash_not_ctrl_f(self) -> None:
        drv = YouTubeDriver(browser=None, dry_run=False)
        fake_pg = mock.Mock()
        with (
            mock.patch.object(drv, "_find_youtube_hwnd", return_value=12345),
            mock.patch.object(drv, "_focus_youtube_window", return_value=True),
            mock.patch("phoenix_v2.hands.youtube_driver.pyautogui", fake_pg),
            mock.patch("phoenix_v2.hands.whatsapp_driver._input_unicode") as mock_type,
        ):
            out = drv.search("lecture rotational motion JEE")
        self.assertIn("your YouTube window", out)
        pressed = [c.args[0] for c in fake_pg.press.call_args_list]
        hotkeys = [c.args for c in fake_pg.hotkey.call_args_list]
        self.assertIn("escape", pressed)
        self.assertIn("/", pressed)
        self.assertIn("enter", pressed)
        self.assertNotIn(("ctrl", "f"), hotkeys)
        mock_type.assert_called_once_with("lecture rotational motion JEE")

    def test_intent_router_youtube_active_without_saying_youtube(self) -> None:
        from phoenix_v2.brain.intent_router import TurnIntentRouter

        router = TurnIntentRouter(dry_run=False)
        fake_agent = mock.Mock()
        fake_agent.complete.return_value = {
            "function_calls": [
                {
                    "name": "youtube_control",
                    "arguments": {"action": "search", "query": "lecture rotational motion JEE", "value": ""},
                }
            ],
            "confidence": 0.92,
        }
        router._agent = fake_agent
        intent = router.classify("search lecture rotational motion JEE", youtube_active=True)
        self.assertIsNotNone(intent)
        assert intent is not None
        self.assertEqual(intent.kind, "youtube_action")
        self.assertEqual(intent.action, "search")
        self.assertEqual(intent.query, "lecture rotational motion JEE")


if __name__ == "__main__":
    unittest.main()
