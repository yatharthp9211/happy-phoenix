"""Tier 1 Deterministic Skill Pack Registry (Zero-VRAM App Drivers).

Priority Order (Option 1 -> Option 2):
  1. MediaControlSkillPack (instant hardware media/volume keys)
  2. YouTubeSkillPack (deterministic YouTube song playback & search)
  3. LocalInstalledAppSkillPack (Option 1: all installed PC apps scanned via Get-StartApps)
  4. WebAppSkillPack (curated official web apps when not installed locally)
  5. WebDiscoverySkillPack (Option 2: auto-discovers & caches web URL for unknown apps)
"""

from __future__ import annotations

import re
import webbrowser
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import quote_plus

from phoenix_v2.hands.app_scanner import (
    InstalledAppDriver,
    discover_web_app_url,
    launch_app_by_id,
    load_installed_app_drivers,
    match_installed_app,
    scan_installed_windows_apps,
)

try:
    import pyautogui  # type: ignore
    pyautogui.FAILSAFE = False
except ImportError:
    pyautogui = None


@dataclass
class SkillPackResult:
    handled: bool
    ok: bool = True
    output: str = ""
    pack_name: str = ""


class BaseSkillPack:
    name: str = "base"

    def try_execute(self, step: str, ctx: dict[str, Any]) -> SkillPackResult:
        return SkillPackResult(handled=False)


class LocalInstalledAppSkillPack(BaseSkillPack):
    """Option 1: Per-app deterministic drivers auto-generated from all installed PC apps."""

    name = "local_installed_apps"
    _OPEN_RE = re.compile(r"^(?:open+|launch|start|run)\s+(?:app\s+)?([a-z0-9 .+\-]{2,40})$", re.I)

    def __init__(self, drivers: Optional[list[InstalledAppDriver]] = None) -> None:
        self.drivers: list[InstalledAppDriver] = drivers if drivers is not None else load_installed_app_drivers()

    def rescan(self) -> int:
        self.drivers = scan_installed_windows_apps()
        return len(self.drivers)

    def try_execute(self, step: str, ctx: dict[str, Any]) -> SkillPackResult:
        m = self._OPEN_RE.match(step.strip())
        if not m:
            return SkillPackResult(handled=False)
        target = m.group(1).strip()
        if " and " in target.lower() or target.lower().startswith(("http://", "https://")):
            return SkillPackResult(handled=False)

        drv = match_installed_app(target, self.drivers)
        if drv is None:
            return SkillPackResult(handled=False)

        if ctx.get("dry_run"):
            return SkillPackResult(
                True,
                True,
                f"[DRY_RUN][{self.name}] Launch '{drv.name}' ({drv.category}) via {drv.app_id}",
                self.name,
            )
        out = launch_app_by_id(drv.app_id)
        return SkillPackResult(True, True, f"[{self.name}] {drv.name}: {out}", self.name)


class WebAppSkillPack(BaseSkillPack):
    """Curated official web apps (used when an app isn't installed locally)."""

    name = "web_apps"
    URLS: dict[str, str] = {
        "gemini": "https://gemini.google.com/app",
        "google gemini": "https://gemini.google.com/app",
        "youtube": "https://www.youtube.com",
        "yt": "https://www.youtube.com",
        "gmail": "https://mail.google.com",
        "github": "https://github.com",
        "chatgpt": "https://chatgpt.com",
        "whatsapp web": "https://web.whatsapp.com",
        "spotify web": "https://open.spotify.com",
        "instagram": "https://www.instagram.com",
        "reddit": "https://www.reddit.com",
        "notion": "https://www.notion.so",
        "canva": "https://www.canva.com",
        "figma": "https://www.figma.com",
        "leetcode": "https://leetcode.com",
    }

    _RE = re.compile(r"^(?:open+|launch|start|go\s+to|visit)\s+([a-z0-9 ]{2,24})$", re.I)

    def try_execute(self, step: str, ctx: dict[str, Any]) -> SkillPackResult:
        m = self._RE.match(step.strip())
        if not m:
            return SkillPackResult(handled=False)
        key = m.group(1).strip().lower()
        url = self.URLS.get(key)
        if not url:
            return SkillPackResult(handled=False)
        if ctx.get("dry_run"):
            return SkillPackResult(True, True, f"[DRY_RUN][{self.name}] Open {url}", self.name)
        browser = ctx.get("browser")
        if browser is not None and getattr(browser, "available", False):
            out = browser.navigate(url)
            return SkillPackResult(True, True, f"[{self.name}] {out}", self.name)
        webbrowser.open(url)
        return SkillPackResult(True, True, f"[{self.name}] Opened {key} ({url}) in default browser", self.name)


class WebDiscoverySkillPack(BaseSkillPack):
    """Option 2 Fallback: auto-discovers & caches official web URL for non-installed apps."""

    name = "web_auto_discovery"
    _RE = re.compile(r"^(?:open+|launch|start|visit|go\s+to)\s+(?:app\s+)?([a-z0-9 .+\-]{2,32})$", re.I)

    def try_execute(self, step: str, ctx: dict[str, Any]) -> SkillPackResult:
        m = self._RE.match(step.strip())
        if not m:
            return SkillPackResult(handled=False)
        target = m.group(1).strip()
        if " and " in target.lower() or target.lower().startswith(("http://", "https://")):
            return SkillPackResult(handled=False)

        allow_net = not bool(ctx.get("dry_run"))
        url = discover_web_app_url(target, allow_network=allow_net)
        if not url:
            return SkillPackResult(handled=False)

        if ctx.get("dry_run"):
            return SkillPackResult(True, True, f"[DRY_RUN][{self.name}] Open cached web driver {url}", self.name)
        browser = ctx.get("browser")
        if browser is not None and getattr(browser, "available", False):
            out = browser.navigate(url)
            return SkillPackResult(True, True, f"[{self.name}] Auto-added & opened {target} ({out})", self.name)
        webbrowser.open(url)
        return SkillPackResult(True, True, f"[{self.name}] Auto-added & opened {target} ({url})", self.name)


class YouTubeSkillPack(BaseSkillPack):
    """Deterministic YouTube search & playback driver (handles 'play believer', etc.)."""

    name = "youtube_media"
    _PLAY_RE = re.compile(
        r"^(?:play|listen\s+to)\s+[\"']?(.+?)[\"']?(?:\s+on\s+(?:youtube|yt|music))?$",
        re.I,
    )
    _SEARCH_YT_RE = re.compile(
        r"^(?:search|find)\s+[\"']?(.+?)[\"']?\s+on\s+(?:youtube|yt)$",
        re.I,
    )

    def try_execute(self, step: str, ctx: dict[str, Any]) -> SkillPackResult:
        s = step.strip()
        m_search = self._SEARCH_YT_RE.match(s)
        m_play = None if m_search else self._PLAY_RE.match(s)
        m = m_search or m_play
        if not m:
            return SkillPackResult(handled=False)
        query = m.group(1).strip()
        if not query or query.lower() in ("pause", "resume", "music", "song"):
            return SkillPackResult(handled=False)
        if ctx.get("dry_run"):
            return SkillPackResult(True, True, f"[DRY_RUN][{self.name}] YouTube query: {query}", self.name)
        yt = ctx.get("youtube")
        if yt is not None:
            out = yt.search(query) if m_search else yt.play(query)
            return SkillPackResult(True, True, f"[{self.name}] {out}", self.name)
        url = f"https://www.youtube.com/results?search_query={quote_plus(query)}"
        browser = ctx.get("browser")
        if browser is not None and getattr(browser, "available", False):
            out = browser.navigate(url)
            return SkillPackResult(True, True, f"[{self.name}] Opened YouTube for '{query}' ({out})", self.name)
        webbrowser.open(url)
        return SkillPackResult(True, True, f"[{self.name}] Opened YouTube search for '{query}'", self.name)


class MediaControlSkillPack(BaseSkillPack):
    """Zero-latency Windows media & volume controls."""

    name = "media_controls"
    _KEY_MAP: dict[str, str] = {
        "pause": "playpause",
        "pause music": "playpause",
        "resume": "playpause",
        "resume music": "playpause",
        "play pause": "playpause",
        "next track": "nexttrack",
        "next song": "nexttrack",
        "skip song": "nexttrack",
        "previous track": "prevtrack",
        "previous song": "prevtrack",
        "mute": "volumemute",
        "unmute": "volumemute",
        "volume up": "volumeup",
        "volume down": "volumedown",
    }

    _PLAYPAUSE_RE = re.compile(
        r"^(?:pause|resume|unpause|play\s*/?\s*pause)(?:\s+(?:my|the))?(?:\s+(?:youtube|yt|spotify|music|song|video|playback|media)){0,2}$",
        re.I,
    )
    _NEXT_RE = re.compile(r"^(?:next|skip)(?:\s+(?:my|the))?(?:\s+(?:track|song|video|youtube))?$", re.I)
    _PREV_RE = re.compile(r"^(?:previous|prev|last)(?:\s+(?:track|song|video))$", re.I)

    def try_execute(self, step: str, ctx: dict[str, Any]) -> SkillPackResult:
        low = step.strip().lower()
        key = self._KEY_MAP.get(low)
        if not key:
            if self._PLAYPAUSE_RE.match(low):
                key = "playpause"
            elif self._NEXT_RE.match(low):
                key = "nexttrack"
            elif self._PREV_RE.match(low):
                key = "prevtrack"
        if not key:
            return SkillPackResult(handled=False)
        if ctx.get("dry_run"):
            return SkillPackResult(True, True, f"[DRY_RUN][{self.name}] Media key: {key}", self.name)

        # Native Win32 Core Audio for volume & mute (exact, reliable)
        try:
            from phoenix_v2.daemon import windows_sense as ws

            if key == "volumeup":
                ok, msg = ws.adjust_volume(10)
                if ok:
                    return SkillPackResult(True, True, f"[{self.name}] {msg}", self.name)
            elif key == "volumedown":
                ok, msg = ws.adjust_volume(-10)
                if ok:
                    return SkillPackResult(True, True, f"[{self.name}] {msg}", self.name)
            elif key == "volumemute":
                want = True if low == "mute" else (False if low == "unmute" else None)
                ok, msg = ws.set_mute(want)
                if ok:
                    return SkillPackResult(True, True, f"[{self.name}] {msg}", self.name)
        except Exception:
            pass

        # Try targeted WinRT SMTC first (e.g. "pause spotify", "skip youtube"), then hardware media key
        try:
            from phoenix_v2.daemon.windows_sense import control_media

            app_hint = None
            for hint in ("spotify", "youtube", "chrome", "edge", "vlc", "music"):
                if hint in low:
                    app_hint = hint
                    break
            smtc_action = "pause" if low.startswith("pause") else ("play" if low.startswith(("resume", "unpause")) else key)
            ok, msg = control_media(smtc_action, app_hint=app_hint)
            if ok:
                return SkillPackResult(True, True, f"[{self.name}] {msg}", self.name)
        except Exception:
            pass

        if pyautogui is None:
            return SkillPackResult(True, False, f"[{self.name}] PyAutoGUI unavailable for {key}", self.name)
        pyautogui.press(key)
        return SkillPackResult(True, True, f"[{self.name}] Pressed media key '{key}'", self.name)


class UniversalAppActionSkillPack(BaseSkillPack):
    """Basic deterministic shortcuts that work across ALL 197 installed apps."""

    name = "universal_app_actions"
    UNIVERSAL_KEYS: dict[str, str] = {
        "save": "ctrl+s",
        "save file": "ctrl+s",
        "save as": "ctrl+shift+s",
        "undo": "ctrl+z",
        "redo": "ctrl+y",
        "copy": "ctrl+c",
        "paste": "ctrl+v",
        "cut": "ctrl+x",
        "select all": "ctrl+a",
        "find": "ctrl+f",
        "find and replace": "ctrl+h",
        "new file": "ctrl+n",
        "new window": "ctrl+n",
        "close window": "alt+f4",
        "zoom in": "ctrl+=",
        "zoom out": "ctrl+-",
        "print": "ctrl+p",
        "new tab": "ctrl+t",
        "close tab": "ctrl+w",
        "reopen tab": "ctrl+shift+t",
        "next tab": "ctrl+tab",
        "previous tab": "ctrl+shift+tab",
        "address bar": "ctrl+l",
        "refresh": "ctrl+r",
        "command palette": "ctrl+shift+p",
        "quick open": "ctrl+p",
        "toggle terminal": "ctrl+`",
        "format document": "shift+alt+f",
        "add object": "shift+a",
        "render": "f12",
        "render image": "f12",
        "render animation": "ctrl+f12",
        "edit mode": "tab",
        "camera view": "num0",
        "duplicate": "shift+d",
        "bold": "ctrl+b",
        "italic": "ctrl+i",
        "underline": "ctrl+u",
    }

    def try_execute(self, step: str, ctx: dict[str, Any]) -> SkillPackResult:
        low = step.strip().lower()
        combo = self.UNIVERSAL_KEYS.get(low)
        if not combo:
            return SkillPackResult(handled=False)
        if ctx.get("dry_run"):
            return SkillPackResult(True, True, f"[DRY_RUN][{self.name}] Shortcut '{low}' -> {combo}", self.name)
        if pyautogui is None:
            return SkillPackResult(True, False, f"[{self.name}] PyAutoGUI unavailable for {combo}", self.name)
        parts = [p.strip() for p in combo.split("+") if p.strip()]
        if len(parts) > 1:
            pyautogui.hotkey(*parts)
        elif parts:
            pyautogui.press(parts[0])
        return SkillPackResult(True, True, f"[{self.name}] Ran '{low}' ({combo})", self.name)


class SkillPackRegistry:
    """Extensible registry of Tier-1 deterministic App Drivers (Option 1 -> Option 2)."""

    def __init__(self, local_drivers: Optional[list[InstalledAppDriver]] = None) -> None:
        from phoenix_v2.hands.pinned_apps_pack import PinnedAppsWorkflowPack

        self.local_apps_pack = LocalInstalledAppSkillPack(drivers=local_drivers)
        self.pinned_workflows_pack = PinnedAppsWorkflowPack(self.local_apps_pack.drivers)
        self._packs: list[Any] = [
            MediaControlSkillPack(),
            UniversalAppActionSkillPack(),
            self.pinned_workflows_pack,  # Deep workflows for pinned Start Menu & Taskbar apps
            YouTubeSkillPack(),
            self.local_apps_pack,        # Option 1: All 197 installed PC apps
            WebAppSkillPack(),           # Option 2a: Curated web apps
            WebDiscoverySkillPack(),     # Option 2b: Auto web discovery + cache
        ]

    def register(self, pack: BaseSkillPack, prepend: bool = False) -> None:
        if prepend:
            self._packs.insert(0, pack)
        else:
            self._packs.append(pack)

    def list_packs(self) -> list[str]:
        return [p.name for p in self._packs]

    def dispatch(self, step: str, ctx: dict[str, Any]) -> SkillPackResult:
        for pack in self._packs:
            res = pack.try_execute(step, ctx)
            if res.handled:
                return res
        return SkillPackResult(handled=False)
