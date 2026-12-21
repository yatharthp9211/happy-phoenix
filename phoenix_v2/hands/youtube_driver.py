"""Complete YouTube Driver for PHOENIX v2 (Zero-VRAM, Deterministic).

Supports two seamless modes:
  1. Playwright persistent-profile mode (via BrowserDriver.run_on_page):
     - Auto-play first matching video (`play`), search with top results (`search`),
       direct URL playback (`play_url`), idempotent `pause`/`resume`/`play_pause`,
       exact `seek_forward`/`seek_backward`/`seek_to`, `set_speed` (0.25x-2.0x),
       `skip_ad`, `next_video`/`previous_video`, `toggle_fullscreen`/`toggle_theater`/
       `toggle_captions`/`toggle_mute`/`toggle_miniplayer`, `like_video`,
       `subscribe_channel`, `read_now_playing`, and section navigation (`home`,
       `subscriptions`, `history`, `watch_later`, `shorts`, `liked`).
  2. Active-browser Win32 fallback:
     - If YouTube is already open in Chrome/Edge/Brave/YouTube PWA (and Playwright
       is not on a YouTube tab), focuses the existing YouTube window cleanly and
       sends YouTube's official keyboard shortcuts (`k`, `j`, `l`, `f`, `t`, `c`,
       `m`, `i`, `Shift+N`, `Shift+P`, `Shift+.`, `Shift+,`).
"""

from __future__ import annotations

import ctypes
import os
import time
import webbrowser
from typing import Any, Optional
from urllib.parse import quote_plus, urlparse

from phoenix_v2.hands.browser_driver import BrowserDriver
from phoenix_v2.hands.uia_driver import UIADriver

try:
    import pyautogui  # type: ignore
    pyautogui.FAILSAFE = False
except ImportError:
    pyautogui = None


_YOUTUBE_HOSTS = frozenset({
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
})

_SECTION_URLS: dict[str, str] = {
    "home": "https://www.youtube.com/",
    "subscriptions": "https://www.youtube.com/feed/subscriptions",
    "subs": "https://www.youtube.com/feed/subscriptions",
    "history": "https://www.youtube.com/feed/history",
    "watch_later": "https://www.youtube.com/playlist?list=WL",
    "watch later": "https://www.youtube.com/playlist?list=WL",
    "liked": "https://www.youtube.com/playlist?list=LL",
    "shorts": "https://www.youtube.com/shorts",
    "trending": "https://www.youtube.com/feed/trending",
}

_SKIP_AD_SELECTORS = (
    "button.ytp-skip-ad-button",
    "button.ytp-ad-skip-button",
    "button.ytp-ad-skip-button-modern",
    ".ytp-skip-ad-button-text",
)


def _format_mmss(seconds: float) -> str:
    sec = max(0, int(round(seconds)))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def _is_youtube_url(url: str) -> bool:
    try:
        parsed = urlparse((url or "").strip())
        if parsed.scheme.lower() not in ("http", "https"):
            return False
        host = (parsed.hostname or "").lower()
        return host in _YOUTUBE_HOSTS or host.endswith(".youtube.com")
    except Exception:
        return False


def _parse_float(raw: Any, default: float) -> float:
    if isinstance(raw, (int, float)):
        return float(raw)
    s = str(raw or "").strip().lower().rstrip("xs")
    num = "".join(ch for ch in s if ch.isdigit() or ch in ".-")
    try:
        return float(num) if num else default
    except ValueError:
        return default


class YouTubeDriver:
    """Zero-VRAM deterministic YouTube playback & control driver."""

    def __init__(
        self,
        browser: Optional[BrowserDriver] = None,
        uia: Optional[UIADriver] = None,
        dry_run: bool = False,
    ) -> None:
        self.browser = browser
        self.uia = uia
        self.dry_run = dry_run
        self.actions_log: list[str] = []

    # --- Internal Win32 / Playwright Helpers ---

    def _playwright_available(self) -> bool:
        return bool(self.browser is not None and getattr(self.browser, "available", False))

    def _playwright_on_youtube(self) -> bool:
        if not self._playwright_available() or not getattr(self.browser, "has_active_page", False):
            return False
        try:
            url = str(self.browser.run_on_page(lambda p: p.url or "", ensure_started=False, timeout=5.0))
            return _is_youtube_url(url)
        except Exception:
            return False

    def _find_youtube_hwnd(self) -> int:
        if os.name != "nt":
            return 0
        try:
            user32 = ctypes.windll.user32
            found_hwnd = ctypes.c_void_p(0)

            @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            def _enum_cb(hwnd, _lparam):
                if not user32.IsWindowVisible(hwnd):
                    return True
                length = user32.GetWindowTextLengthW(hwnd)
                if length <= 0:
                    return True
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                if "youtube" in buf.value.strip().lower():
                    found_hwnd.value = hwnd
                    return False
                return True

            user32.EnumWindows(_enum_cb, 0)
            return int(found_hwnd.value or 0)
        except Exception:
            return 0

    def _focus_youtube_window(self) -> bool:
        if os.name != "nt":
            return True
        hwnd = self._find_youtube_hwnd()
        if not hwnd:
            return False
        try:
            user32 = ctypes.windll.user32
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 9)
                time.sleep(0.2)
            user32.SetForegroundWindow(hwnd)
            time.sleep(0.15)
            return user32.GetForegroundWindow() == hwnd
        except Exception:
            return False

    def _send_native_shortcut(self, *keys: str) -> bool:
        if pyautogui is None or not self._focus_youtube_window():
            return False
        try:
            if len(keys) == 1:
                pyautogui.press(keys[0])
            else:
                pyautogui.hotkey(*keys)
            return True
        except Exception:
            return False

    def is_youtube_visible(self) -> bool:
        """Return True if YouTube is currently open in Playwright or any native browser/PWA window."""
        if self.dry_run:
            return False
        return self._playwright_on_youtube() or bool(self._find_youtube_hwnd())

    def _use_playwright_for_control(self) -> bool:
        """Prefer Playwright if it already has an active YouTube page; otherwise try native browser first."""
        if self._playwright_on_youtube():
            return True
        if self._find_youtube_hwnd():
            return False
        return self._playwright_available()

    def _native_click_first_video_result(self) -> bool:
        """Try clicking the first video result link inside the focused native YouTube window via UIA."""
        if self.uia is None or not getattr(self.uia, "available", False):
            return False
        try:
            import uiautomation as auto  # type: ignore

            hwnd = self._find_youtube_hwnd()
            if not hwnd:
                return False
            win = auto.ControlFromHandle(hwnd)
            if not win:
                return False
            wrect = win.BoundingRectangle
            min_x = wrect.left + int((wrect.right - wrect.left) * 0.18)
            min_y = wrect.top + 150
            queue = [win]
            visited = 0
            while queue and visited < 350:
                ctrl = queue.pop(0)
                visited += 1
                try:
                    ctype = ctrl.ControlTypeName
                    name = (ctrl.Name or "").strip()
                    if ctype == "HyperlinkControl" and len(name) >= 12:
                        low = name.lower()
                        if not any(skip in low for skip in ("sponsored", "ad ", "youtube home", "subscriptions", "watch later", "history", "shorts")):
                            rect = ctrl.BoundingRectangle
                            if rect and rect.right > rect.left and rect.bottom > rect.top:
                                cx = (rect.left + rect.right) // 2
                                cy = (rect.top + rect.bottom) // 2
                                if cx >= min_x and cy >= min_y and cy < wrect.bottom - 40:
                                    if pyautogui is not None:
                                        pyautogui.click(cx, cy)
                                        return True
                    for child in ctrl.GetChildren():
                        queue.append(child)
                except Exception:
                    continue
        except Exception:
            return False
        return False

    def _native_search_in_youtube(self, query: str, auto_play_first: bool = False) -> Optional[str]:
        """Search directly inside an already-open native YouTube PWA/browser window using `/` (never Ctrl+F)."""
        if pyautogui is None or not self._focus_youtube_window():
            return None
        try:
            # Dismiss any stray Chromium Find-in-page bar or dropdown first
            pyautogui.press("escape")
            time.sleep(0.12)
            # YouTube's official global shortcut `/` focuses the YouTube Search bar (never Ctrl+F)
            pyautogui.press("/")
            time.sleep(0.18)
            pyautogui.hotkey("ctrl", "a")
            time.sleep(0.06)
            pyautogui.press("backspace")
            time.sleep(0.06)
            try:
                from phoenix_v2.hands.whatsapp_driver import _input_unicode
                _input_unicode(query)
            except Exception:
                pyautogui.write(query, interval=0.015)
            time.sleep(0.12)
            pyautogui.press("enter")
            if auto_play_first:
                time.sleep(1.8)
                if self._native_click_first_video_result():
                    return f"Playing top YouTube result for \"{query}\" in your YouTube window."
                return f"Searched YouTube for \"{query}\" in your YouTube window."
            return f"Searched YouTube for \"{query}\" in your YouTube window."
        except Exception:
            return None

    # --- Core Actions: Search, Play, URL, Sections ---

    def search(self, query: str) -> str:
        """Open YouTube search results for `query` and list the top visible titles."""
        clean = " ".join((query or "").split()).strip()
        if not clean:
            return "Please tell me what to search on YouTube."
        url = f"https://www.youtube.com/results?search_query={quote_plus(clean)}"
        self.actions_log.append(f"search:{clean}")
        if self.dry_run:
            return f"[DRY_RUN] Opened YouTube search for '{clean}'"
        # Prefer the user's already-open native YouTube PWA/browser window when Playwright isn't on YouTube
        if not self._playwright_on_youtube() and self._find_youtube_hwnd():
            native_res = self._native_search_in_youtube(clean, auto_play_first=False)
            if native_res:
                return native_res
        if self._playwright_available():
            def _do(page: Any) -> str:
                page.goto(url, wait_until="domcontentloaded", timeout=20000)
                try:
                    page.wait_for_selector("ytd-video-renderer a#video-title", timeout=6000)
                except Exception:
                    pass
                titles = page.evaluate(
                    """() => Array.from(document.querySelectorAll('ytd-video-renderer a#video-title'))
                        .slice(0, 5)
                        .map(a => (a.getAttribute('title') || a.textContent || '').trim())
                        .filter(Boolean)"""
                ) or []
                if titles:
                    bullets = "\n".join(f"- {t}" for t in titles[:5])
                    return f"Opened YouTube search for \"{clean}\":\n{bullets}"
                return f"Opened YouTube search for \"{clean}\"."

            return str(self.browser.run_on_page(_do, ensure_started=True))
        webbrowser.open(url)
        return f"Opened YouTube search for \"{clean}\"."

    def play(self, query: str) -> str:
        """Search YouTube for `query` and automatically start playing the top matching video."""
        clean = " ".join((query or "").split()).strip()
        if not clean:
            return "Please tell me what video or song to play on YouTube."
        if _is_youtube_url(clean):
            return self.play_url(clean)
        url = f"https://www.youtube.com/results?search_query={quote_plus(clean)}"
        self.actions_log.append(f"play:{clean}")
        if self.dry_run:
            return f"[DRY_RUN] Playing top YouTube result for '{clean}'"
        # Prefer the user's already-open native YouTube PWA/browser window when Playwright isn't on YouTube
        if not self._playwright_on_youtube() and self._find_youtube_hwnd():
            native_res = self._native_search_in_youtube(clean, auto_play_first=True)
            if native_res:
                return native_res
        if self._playwright_available():
            def _do(page: Any) -> str:
                page.goto(url, wait_until="domcontentloaded", timeout=20000)
                try:
                    page.wait_for_selector("ytd-video-renderer a#video-title", timeout=7000)
                except Exception:
                    pass
                first = page.evaluate(
                    """() => {
                        const anchors = Array.from(document.querySelectorAll('ytd-video-renderer a#video-title'));
                        for (const a of anchors) {
                            const href = a.getAttribute('href') || '';
                            if (href.startsWith('/watch?v=')) {
                                return {
                                    title: (a.getAttribute('title') || a.textContent || '').trim(),
                                    href: 'https://www.youtube.com' + href
                                };
                            }
                        }
                        return null;
                    }"""
                )
                if isinstance(first, dict) and first.get("href"):
                    video_url = str(first["href"])
                    title = str(first.get("title") or clean)
                    page.goto(video_url, wait_until="domcontentloaded", timeout=20000)
                    try:
                        page.wait_for_selector("video", timeout=6000)
                        page.evaluate(
                            """() => {
                                const v = document.querySelector('video');
                                if (v && v.paused) { v.play().catch(() => {}); }
                            }"""
                        )
                    except Exception:
                        pass
                    return f"Playing on YouTube: \"{title}\" ({video_url})"
                return f"Opened YouTube search for \"{clean}\" (could not auto-select first video)."

            return str(self.browser.run_on_page(_do, ensure_started=True))
        webbrowser.open(url)
        return f"Opened YouTube search for \"{clean}\"."

    def play_url(self, url: str) -> str:
        """Navigate directly to a validated YouTube URL and start playback."""
        cleaned = (url or "").strip()
        if not _is_youtube_url(cleaned):
            return f"Blocked non-YouTube URL: {cleaned}"
        self.actions_log.append(f"play_url:{cleaned}")
        if self.dry_run:
            return f"[DRY_RUN] Playing YouTube URL: {cleaned}"
        if self._playwright_available():
            def _do(page: Any) -> str:
                page.goto(cleaned, wait_until="domcontentloaded", timeout=20000)
                try:
                    page.wait_for_selector("video", timeout=6000)
                    page.evaluate("() => { const v = document.querySelector('video'); if (v && v.paused) v.play().catch(() => {}); }")
                except Exception:
                    pass
                title = (page.title() or "").replace(" - YouTube", "").strip()
                return f"Playing on YouTube: \"{title or cleaned}\""

            return str(self.browser.run_on_page(_do, ensure_started=True))
        webbrowser.open(cleaned)
        return f"Opened YouTube video: {cleaned}"

    def open_section(self, section: str = "home") -> str:
        """Open a YouTube section: home, subscriptions, history, watch_later, liked, shorts, trending."""
        key = " ".join((section or "home").lower().split()).strip()
        url = _SECTION_URLS.get(key, _SECTION_URLS["home"])
        self.actions_log.append(f"open_section:{key}")
        if self.dry_run:
            return f"[DRY_RUN] Opened YouTube {key} ({url})"
        if self._playwright_available():
            self.browser.navigate(url)
            return f"Opened YouTube {key}."
        webbrowser.open(url)
        return f"Opened YouTube {key}."

    # --- Playback Controls ---

    def pause(self) -> str:
        self.actions_log.append("pause")
        if self.dry_run:
            return "[DRY_RUN] Paused YouTube video"
        if self._use_playwright_for_control() and self._playwright_on_youtube():
            state = self.browser.run_on_page(
                lambda p: p.evaluate(
                    "() => { const v = document.querySelector('video'); if (!v) return 'no_video'; if (v.paused) return 'already_paused'; v.pause(); return 'paused'; }"
                ),
                ensure_started=False,
            )
            if state == "already_paused":
                return "YouTube video is already paused."
            if state == "paused":
                return "Paused YouTube video."
            return "No active video found on the current YouTube page."
        if self._send_native_shortcut("k"):
            return "Toggled YouTube pause."
        return "No active YouTube window found to pause."

    def resume(self) -> str:
        self.actions_log.append("resume")
        if self.dry_run:
            return "[DRY_RUN] Resumed YouTube video"
        if self._use_playwright_for_control() and self._playwright_on_youtube():
            state = self.browser.run_on_page(
                lambda p: p.evaluate(
                    "() => { const v = document.querySelector('video'); if (!v) return 'no_video'; if (!v.paused) return 'already_playing'; v.play().catch(() => {}); return 'playing'; }"
                ),
                ensure_started=False,
            )
            if state == "already_playing":
                return "YouTube video is already playing."
            if state == "playing":
                return "Resumed YouTube video."
            return "No active video found on the current YouTube page."
        if self._send_native_shortcut("k"):
            return "Toggled YouTube playback."
        return "No active YouTube window found to resume."

    def play_pause(self) -> str:
        self.actions_log.append("play_pause")
        if self.dry_run:
            return "[DRY_RUN] Toggled YouTube play/pause"
        if self._use_playwright_for_control() and self._playwright_on_youtube():
            state = self.browser.run_on_page(
                lambda p: p.evaluate(
                    "() => { const v = document.querySelector('video'); if (!v) return 'no_video'; if (v.paused) { v.play().catch(() => {}); return 'playing'; } v.pause(); return 'paused'; }"
                ),
                ensure_started=False,
            )
            if state == "playing":
                return "Resumed YouTube video."
            if state == "paused":
                return "Paused YouTube video."
            return "No active video found on the current YouTube page."
        if self._send_native_shortcut("k"):
            return "Toggled YouTube play/pause."
        return "No active YouTube window found."

    def next_video(self) -> str:
        self.actions_log.append("next_video")
        if self.dry_run:
            return "[DRY_RUN] Skipped to next YouTube video"
        if self._use_playwright_for_control() and self._playwright_on_youtube():
            def _do(page: Any) -> str:
                btn = page.query_selector("a.ytp-next-button")
                if btn:
                    btn.click()
                    return "Skipped to the next YouTube video."
                page.keyboard.press("Shift+N")
                return "Sent Next Video shortcut on YouTube."

            return str(self.browser.run_on_page(_do, ensure_started=False))
        if self._send_native_shortcut("shift", "n"):
            return "Skipped to the next YouTube video."
        return "No active YouTube window found."

    def previous_video(self) -> str:
        self.actions_log.append("previous_video")
        if self.dry_run:
            return "[DRY_RUN] Went to previous YouTube video"
        if self._use_playwright_for_control() and self._playwright_on_youtube():
            def _do(page: Any) -> str:
                page.go_back(wait_until="domcontentloaded", timeout=15000)
                return "Went back to the previous YouTube video."

            return str(self.browser.run_on_page(_do, ensure_started=False))
        if self._send_native_shortcut("shift", "p"):
            return "Went to the previous YouTube video."
        return "No active YouTube window found."

    def seek_forward(self, seconds: float = 10.0) -> str:
        delta = max(1.0, float(seconds))
        self.actions_log.append(f"seek_forward:{int(delta)}")
        if self.dry_run:
            return f"[DRY_RUN] Fast-forwarded YouTube by {int(delta)}s"
        if self._use_playwright_for_control() and self._playwright_on_youtube():
            new_t = self.browser.run_on_page(
                lambda p: p.evaluate(
                    f"() => {{ const v = document.querySelector('video'); if (!v) return null; v.currentTime = Math.min(v.duration || v.currentTime + {delta}, v.currentTime + {delta}); return v.currentTime; }}"
                ),
                ensure_started=False,
            )
            if new_t is not None:
                return f"Fast-forwarded {int(delta)}s (now at {_format_mmss(float(new_t))})."
            return "No active video found on the current YouTube page."
        steps = max(1, min(12, int(round(delta / 10.0))))
        if self._focus_youtube_window() and pyautogui is not None:
            for _ in range(steps):
                pyautogui.press("l")
                time.sleep(0.05)
            return f"Fast-forwarded YouTube (~{steps * 10}s)."
        return "No active YouTube window found."

    def seek_backward(self, seconds: float = 10.0) -> str:
        delta = max(1.0, float(seconds))
        self.actions_log.append(f"seek_backward:{int(delta)}")
        if self.dry_run:
            return f"[DRY_RUN] Rewound YouTube by {int(delta)}s"
        if self._use_playwright_for_control() and self._playwright_on_youtube():
            new_t = self.browser.run_on_page(
                lambda p: p.evaluate(
                    f"() => {{ const v = document.querySelector('video'); if (!v) return null; v.currentTime = Math.max(0, v.currentTime - {delta}); return v.currentTime; }}"
                ),
                ensure_started=False,
            )
            if new_t is not None:
                return f"Rewound {int(delta)}s (now at {_format_mmss(float(new_t))})."
            return "No active video found on the current YouTube page."
        steps = max(1, min(12, int(round(delta / 10.0))))
        if self._focus_youtube_window() and pyautogui is not None:
            for _ in range(steps):
                pyautogui.press("j")
                time.sleep(0.05)
            return f"Rewound YouTube (~{steps * 10}s)."
        return "No active YouTube window found."

    def seek_to(self, seconds: float) -> str:
        target = max(0.0, float(seconds))
        self.actions_log.append(f"seek_to:{int(target)}")
        if self.dry_run:
            return f"[DRY_RUN] Seeked YouTube to {_format_mmss(target)}"
        if self._use_playwright_for_control() and self._playwright_on_youtube():
            ok = self.browser.run_on_page(
                lambda p: p.evaluate(
                    f"() => {{ const v = document.querySelector('video'); if (!v) return false; v.currentTime = Math.min(v.duration || {target}, {target}); return true; }}"
                ),
                ensure_started=False,
            )
            return f"Jumped to {_format_mmss(target)}." if ok else "No active video found on YouTube."
        return "Exact timestamp seek requires Phoenix's YouTube browser tab."

    def set_speed(self, rate: float = 1.0) -> str:
        clamped = max(0.25, min(2.0, round(float(rate), 2)))
        self.actions_log.append(f"set_speed:{clamped}")
        if self.dry_run:
            return f"[DRY_RUN] Set YouTube playback speed to {clamped}x"
        if self._use_playwright_for_control() and self._playwright_on_youtube():
            ok = self.browser.run_on_page(
                lambda p: p.evaluate(
                    f"() => {{ const v = document.querySelector('video'); if (!v) return false; v.playbackRate = {clamped}; return true; }}"
                ),
                ensure_started=False,
            )
            return f"Set YouTube playback speed to {clamped}x." if ok else "No active video found on YouTube."
        key = "." if clamped > 1.0 else ","
        if self._send_native_shortcut("shift", key):
            return f"Adjusted YouTube playback speed ({'faster' if clamped > 1.0 else 'slower'})."
        return "No active YouTube window found."

    def toggle_fullscreen(self) -> str:
        self.actions_log.append("toggle_fullscreen")
        if self.dry_run:
            return "[DRY_RUN] Toggled YouTube fullscreen"
        if self._use_playwright_for_control() and self._playwright_on_youtube():
            self.browser.run_on_page(lambda p: p.keyboard.press("f"), ensure_started=False)
            return "Toggled YouTube fullscreen."
        if self._send_native_shortcut("f"):
            return "Toggled YouTube fullscreen."
        return "No active YouTube window found."

    def toggle_theater(self) -> str:
        self.actions_log.append("toggle_theater")
        if self.dry_run:
            return "[DRY_RUN] Toggled YouTube theater mode"
        if self._use_playwright_for_control() and self._playwright_on_youtube():
            self.browser.run_on_page(lambda p: p.keyboard.press("t"), ensure_started=False)
            return "Toggled YouTube theater mode."
        if self._send_native_shortcut("t"):
            return "Toggled YouTube theater mode."
        return "No active YouTube window found."

    def toggle_captions(self) -> str:
        self.actions_log.append("toggle_captions")
        if self.dry_run:
            return "[DRY_RUN] Toggled YouTube captions"
        if self._use_playwright_for_control() and self._playwright_on_youtube():
            self.browser.run_on_page(lambda p: p.keyboard.press("c"), ensure_started=False)
            return "Toggled YouTube captions."
        if self._send_native_shortcut("c"):
            return "Toggled YouTube captions."
        return "No active YouTube window found."

    def toggle_mute(self) -> str:
        self.actions_log.append("toggle_mute")
        if self.dry_run:
            return "[DRY_RUN] Toggled YouTube mute"
        if self._use_playwright_for_control() and self._playwright_on_youtube():
            muted = self.browser.run_on_page(
                lambda p: p.evaluate(
                    "() => { const v = document.querySelector('video'); if (!v) return null; v.muted = !v.muted; return v.muted; }"
                ),
                ensure_started=False,
            )
            if muted is not None:
                return "Muted YouTube." if muted else "Unmuted YouTube."
            return "No active video found on YouTube."
        if self._send_native_shortcut("m"):
            return "Toggled YouTube mute."
        return "No active YouTube window found."

    def toggle_miniplayer(self) -> str:
        self.actions_log.append("toggle_miniplayer")
        if self.dry_run:
            return "[DRY_RUN] Toggled YouTube miniplayer"
        if self._use_playwright_for_control() and self._playwright_on_youtube():
            self.browser.run_on_page(lambda p: p.keyboard.press("i"), ensure_started=False)
            return "Toggled YouTube miniplayer."
        if self._send_native_shortcut("i"):
            return "Toggled YouTube miniplayer."
        return "No active YouTube window found."

    def skip_ad(self) -> str:
        self.actions_log.append("skip_ad")
        if self.dry_run:
            return "[DRY_RUN] Checked and skipped YouTube ad"
        if self._use_playwright_for_control() and self._playwright_on_youtube():
            def _do(page: Any) -> str:
                for sel in _SKIP_AD_SELECTORS:
                    btn = page.query_selector(sel)
                    if btn:
                        try:
                            btn.click()
                            return "Skipped the YouTube ad."
                        except Exception:
                            continue
                return "No skippable YouTube ad button is visible right now."

            return str(self.browser.run_on_page(_do, ensure_started=False))
        if self.uia is not None and self._focus_youtube_window():
            for label in ("Skip", "Skip Ad", "Skip Ads"):
                hit = self.uia.find_and_click_element(label)
                if hit:
                    return "Skipped the YouTube ad."
            return "No skippable YouTube ad button is visible right now."
        return "No active YouTube window found."

    def like_video(self) -> str:
        self.actions_log.append("like_video")
        if self.dry_run:
            return "[DRY_RUN] Liked current YouTube video"
        if self._use_playwright_for_control() and self._playwright_on_youtube():
            def _do(page: Any) -> str:
                btn = page.query_selector("like-button-view-model button, ytd-toggle-button-renderer button[aria-label*='like' i]")
                if btn:
                    btn.click()
                    return "Liked the current YouTube video."
                return "Could not find the Like button on the current YouTube page."

            return str(self.browser.run_on_page(_do, ensure_started=False))
        if self.uia is not None and self._focus_youtube_window():
            hit = self.uia.find_and_click_element("like this video") or self.uia.find_and_click_element("Like")
            if hit:
                return "Liked the current YouTube video."
            return "Could not find the Like button in the YouTube window."
        return "No active YouTube window found."

    def subscribe_channel(self) -> str:
        self.actions_log.append("subscribe_channel")
        if self.dry_run:
            return "[DRY_RUN] Clicked Subscribe on current YouTube channel"
        if self._use_playwright_for_control() and self._playwright_on_youtube():
            def _do(page: Any) -> str:
                btn = page.query_selector("ytd-subscribe-button-renderer button, #subscribe-button button")
                if btn:
                    btn.click()
                    return "Toggled Subscribe on the current YouTube channel."
                return "Could not find the Subscribe button on the current YouTube page."

            return str(self.browser.run_on_page(_do, ensure_started=False))
        if self.uia is not None and self._focus_youtube_window():
            hit = self.uia.find_and_click_element("Subscribe")
            if hit:
                return "Toggled Subscribe on the current YouTube channel."
            return "Could not find the Subscribe button in the YouTube window."
        return "No active YouTube window found."

    def read_now_playing(self) -> str:
        """Return live metadata for the currently playing YouTube video."""
        self.actions_log.append("read_now_playing")
        if self.dry_run:
            return "[DRY_RUN] Now playing on YouTube: Demo Video (0:42 / 5:00, 1.0x)"
        if self._playwright_on_youtube():
            info = self.browser.run_on_page(
                lambda p: p.evaluate(
                    """() => {
                        const v = document.querySelector('video');
                        const titleEl = document.querySelector('h1.ytd-watch-metadata yt-formatted-string, h1.title');
                        const chanEl = document.querySelector('#owner #channel-name a, ytd-channel-name a');
                        return {
                            title: (titleEl ? titleEl.textContent : document.title.replace(' - YouTube', '')).trim(),
                            channel: chanEl ? chanEl.textContent.trim() : '',
                            paused: v ? v.paused : null,
                            currentTime: v ? v.currentTime : null,
                            duration: v ? v.duration : null,
                            speed: v ? v.playbackRate : 1,
                            url: location.href
                        };
                    }"""
                ),
                ensure_started=False,
            )
            if isinstance(info, dict) and info.get("title"):
                status = "paused" if info.get("paused") else "playing"
                chan = f" by {info['channel']}" if info.get("channel") else ""
                timing = ""
                if info.get("currentTime") is not None and info.get("duration"):
                    timing = f" · {_format_mmss(float(info['currentTime']))} / {_format_mmss(float(info['duration']))}"
                spd = f" · {info.get('speed', 1)}x"
                return f"YouTube ({status}): \"{info['title']}\"{chan}{timing}{spd}"
            return "YouTube is open, but no video is currently playing."
        hwnd = self._find_youtube_hwnd()
        if hwnd and os.name == "nt":
            user32 = ctypes.windll.user32
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                return f"YouTube window: {buf.value.strip()}"
        return "No active YouTube window or tab found."

    # --- Unified Action Dispatcher ---

    def execute_action(self, action: str, query: str = "", value: str = "") -> str:
        act = " ".join((action or "").lower().split()).strip().replace(" ", "_")
        if act in ("play", "play_video", "watch"):
            return self.play(query) if query else self.resume()
        if act in ("search", "find", "search_youtube"):
            return self.search(query)
        if act in ("play_url", "open_url"):
            return self.play_url(query or value)
        if act == "pause":
            return self.pause()
        if act in ("resume", "unpause"):
            return self.resume()
        if act in ("play_pause", "toggle_pause"):
            return self.play_pause()
        if act in ("next", "next_video", "skip"):
            return self.next_video()
        if act in ("previous", "prev", "previous_video", "back"):
            return self.previous_video()
        if act in ("seek_forward", "forward", "fast_forward"):
            return self.seek_forward(_parse_float(value or query, 10.0))
        if act in ("seek_backward", "backward", "rewind"):
            return self.seek_backward(_parse_float(value or query, 10.0))
        if act in ("seek_to", "jump_to"):
            return self.seek_to(_parse_float(value or query, 0.0))
        if act in ("set_speed", "speed", "playback_speed"):
            return self.set_speed(_parse_float(value or query, 1.0))
        if act in ("fullscreen", "toggle_fullscreen"):
            return self.toggle_fullscreen()
        if act in ("theater", "theater_mode", "toggle_theater"):
            return self.toggle_theater()
        if act in ("captions", "subtitles", "toggle_captions"):
            return self.toggle_captions()
        if act in ("mute", "unmute", "toggle_mute"):
            return self.toggle_mute()
        if act in ("miniplayer", "toggle_miniplayer"):
            return self.toggle_miniplayer()
        if act in ("skip_ad", "skip_ads"):
            return self.skip_ad()
        if act in ("like", "like_video"):
            return self.like_video()
        if act in ("subscribe", "subscribe_channel"):
            return self.subscribe_channel()
        if act in ("now_playing", "status", "what_is_playing"):
            return self.read_now_playing()
        if act in ("open", "open_section", "home", "subscriptions", "history", "watch_later", "liked", "shorts"):
            sec = query or value or (act if act in _SECTION_URLS else "home")
            return self.open_section(sec)
        if query:
            return self.play(query)
        return f"Unsupported YouTube action: {action}"
