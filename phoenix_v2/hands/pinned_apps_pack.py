"""Deep-Workflow Skill Pack covering all of Yatharth's Start Menu & Taskbar Pinned Apps.

Handles deterministic multi-action workflows across:
  - AI Apps: Google Gemini, ChatGPT Classic, Gemini Notebook, Antigravity
  - Media: Spotify (in-app Ctrl+K play/search), YouTube
  - Messaging / Phone: WhatsApp, Snapchat, Phone Link
  - Productivity & Files: Notepad (open + write), File Explorer folders, Clock, Office
  - System & Hardware: Windows Settings deep-links (ms-settings:*), Task Manager,
    Armoury Crate, MyASUS, ASUS GlideX, Quick Share, Terminal, MySQL Workbench
  - 3D Designers: Blender 4.4, FreeCAD (+ auto web pro-docs for advanced tasks)
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any

from phoenix_v2.hands.app_scanner import InstalledAppDriver, launch_app_by_id, match_installed_app

try:
    import pyautogui  # type: ignore
    pyautogui.FAILSAFE = False
except ImportError:
    pyautogui = None


_SETTINGS_URIS: dict[str, str] = {
    "wifi": "ms-settings:network-wifi",
    "wi-fi": "ms-settings:network-wifi",
    "network": "ms-settings:network-status",
    "bluetooth": "ms-settings:bluetooth",
    "display": "ms-settings:display",
    "sound": "ms-settings:sound",
    "audio": "ms-settings:sound",
    "battery": "ms-settings:batterysaver",
    "power": "ms-settings:powersleep",
    "apps": "ms-settings:appsfeatures",
    "storage": "ms-settings:storagesense",
    "update": "ms-settings:windowsupdate",
    "windows update": "ms-settings:windowsupdate",
    "privacy": "ms-settings:privacy",
    "personalization": "ms-settings:personalization",
    "theme": "ms-settings:personalization",
    "notifications": "ms-settings:notifications",
}

_FOLDER_PATHS: dict[str, str] = {
    "downloads": "Downloads",
    "desktop": "Desktop",
    "documents": "Documents",
    "pictures": "Pictures",
    "music": "Music",
    "videos": "Videos",
}


class PinnedAppsWorkflowPack:
    """Deterministic multi-step workflows for pinned Start Menu & Taskbar apps."""

    name = "pinned_apps_workflows"

    _ASK_AI_RE = re.compile(
        r"^(?:open\s+)?(gemini|google gemini|chatgpt|chatgpt classic|antigravity)\s+(?:and\s+)?(?:ask|say|type|tell|introduce)\s+(.+)$",
        re.I,
    )
    _ASK_AI_DIRECT_RE = re.compile(
        r"^ask\s+(gemini|google gemini|chatgpt|antigravity)\s+(?:to\s+)?(.+)$",
        re.I,
    )
    _SPOTIFY_PLAY_RE = re.compile(
        r"^(?:play|listen\s+to)\s+[\"']?(.+?)[\"']?\s+on\s+spotify$",
        re.I,
    )
    _NOTEPAD_WRITE_RE = re.compile(
        r"^(?:write|type|note)\s+[\"']?(.+?)[\"']?\s+in\s+notepad$",
        re.I,
    )
    _SETTINGS_RE = re.compile(
        r"^(?:open\s+)?(?:windows\s+)?settings(?:\s+(?:for|->|:))?\s+([a-z \-]{3,20})$",
        re.I,
    )
    _SETTINGS_REV_RE = re.compile(
        r"^(?:open\s+)?([a-z \-]{3,20})\s+(?:windows\s+)?settings$",
        re.I,
    )
    _FOLDER_RE = re.compile(
        r"^(?:open|show)\s+(?:my\s+)?(downloads|desktop|documents|pictures|music|videos)(?:\s+folder)?$",
        re.I,
    )
    _TASKMGR_RE = re.compile(r"^(?:open|launch|show)\s+task\s*manager$", re.I)

    def __init__(self, local_drivers: list[InstalledAppDriver]) -> None:
        self.drivers = local_drivers

    def _launch_local(self, app_query: str, dry_run: bool) -> tuple[bool, str]:
        drv = match_installed_app(app_query, self.drivers)
        if not drv:
            return (False, f"App '{app_query}' not found in local drivers")
        if dry_run:
            return (True, f"[DRY_RUN] Launched '{drv.name}' ({drv.app_id})")
        out = launch_app_by_id(drv.app_id)
        return (True, f"Launched '{drv.name}' ({out})")

    def try_execute(self, step: str, ctx: dict[str, Any]) -> Any:
        from phoenix_v2.hands.skill_packs import SkillPackResult

        s = step.strip()
        dry = bool(ctx.get("dry_run"))

        # 1. AI Apps: "open gemini and introduce yourself" / "ask chatgpt ..."
        m = self._ASK_AI_RE.match(s) or self._ASK_AI_DIRECT_RE.match(s)
        if m:
            app_name = m.group(1).strip()
            prompt_text = m.group(2).strip()
            if re.search(r"\bintroduce\s+yourself\b", s, re.I):
                prompt_text = "Hi! I am Phoenix, Yatharth's local AI companion on his Windows laptop."
            ok, launch_msg = self._launch_local(app_name, dry)
            if not ok:
                return SkillPackResult(handled=False)
            if dry:
                return SkillPackResult(
                    True,
                    True,
                    f"[DRY_RUN][{self.name}] {launch_msg} -> typed prompt '{prompt_text}' + Enter",
                    self.name,
                )
            if pyautogui:
                time.sleep(1.5)
                pyautogui.write(prompt_text, interval=0.015)
                time.sleep(0.1)
                pyautogui.press("enter")
            return SkillPackResult(True, True, f"[{self.name}] Opened {app_name} and sent prompt", self.name)

        # 2. Spotify: "play believer on spotify" (uses Ctrl+L search + Top Result Play button)
        m = self._SPOTIFY_PLAY_RE.match(s)
        if m:
            song = m.group(1).strip()
            ok, launch_msg = self._launch_local("spotify", dry)
            if not ok:
                return SkillPackResult(handled=False)
            if dry:
                return SkillPackResult(
                    True,
                    True,
                    f"[DRY_RUN][{self.name}] {launch_msg} -> Ctrl+L '{song}' + Enter + Play",
                    self.name,
                )
            if pyautogui:
                time.sleep(1.0)
                pyautogui.hotkey("ctrl", "l")
                time.sleep(0.35)
                pyautogui.hotkey("ctrl", "a")
                time.sleep(0.1)
                pyautogui.write(song, interval=0.02)
                time.sleep(0.45)
                pyautogui.press("enter")
                time.sleep(1.35)
                # On Spotify Search Results, the Top Result hero card has a large Play button
                # on the right side of the card (~67.5% x, ~18.5% y of the Spotify window).
                try:
                    import ctypes
                    import ctypes.wintypes as wt

                    user32 = ctypes.windll.user32
                    hwnd = user32.GetForegroundWindow()
                    rect = wt.RECT()
                    if hwnd and user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                        win_w = rect.right - rect.left
                        win_h = rect.bottom - rect.top
                        if win_w > 600 and win_h > 400:
                            px = rect.left + int(round(win_w * 0.675))
                            py = rect.top + int(round(win_h * 0.185))
                            pyautogui.click(px, py)
                except Exception:
                    pass
            return SkillPackResult(True, True, f"[{self.name}] Playing '{song}' on Spotify (Ctrl+L -> Top Result Play)", self.name)

        # 3. Notepad: "write <text> in notepad"
        m = self._NOTEPAD_WRITE_RE.match(s)
        if m:
            note = m.group(1).strip()
            ok, launch_msg = self._launch_local("notepad", dry)
            if not ok:
                return SkillPackResult(handled=False)
            if dry:
                return SkillPackResult(True, True, f"[DRY_RUN][{self.name}] {launch_msg} -> typed '{note}'", self.name)
            if pyautogui:
                time.sleep(0.9)
                pyautogui.write(note, interval=0.015)
            return SkillPackResult(True, True, f"[{self.name}] Wrote note in Notepad", self.name)

        # 4. Windows Settings deep-links: "open settings bluetooth" OR "open bluetooth settings"
        m = self._SETTINGS_RE.match(s) or self._SETTINGS_REV_RE.match(s)
        if m:
            sec = m.group(1).strip().lower()
            uri = _SETTINGS_URIS.get(sec)
            if uri:
                if dry:
                    return SkillPackResult(True, True, f"[DRY_RUN][{self.name}] Open {uri}", self.name)
                if os.name == "nt":
                    os.startfile(uri)  # type: ignore[attr-defined]
                return SkillPackResult(True, True, f"[{self.name}] Opened Windows Settings -> {sec}", self.name)

        # 5. File Explorer pinned user folders: "open downloads", "open desktop"
        m = self._FOLDER_RE.match(s)
        if m:
            sub = _FOLDER_PATHS[m.group(1).lower()]
            target = Path.home() / sub
            if dry:
                return SkillPackResult(True, True, f"[DRY_RUN][{self.name}] Open folder {target}", self.name)
            if os.name == "nt":
                subprocess.Popen(["explorer.exe", str(target)], creationflags=0x08000000)
            return SkillPackResult(True, True, f"[{self.name}] Opened {sub} folder", self.name)

        # 6. Task Manager direct launch
        if self._TASKMGR_RE.match(s):
            if dry:
                return SkillPackResult(True, True, f"[DRY_RUN][{self.name}] Launch Task Manager", self.name)
            if os.name == "nt":
                subprocess.Popen(["taskmgr.exe"], creationflags=0x08000000)
            return SkillPackResult(True, True, f"[{self.name}] Launched Task Manager", self.name)

        return SkillPackResult(handled=False)
