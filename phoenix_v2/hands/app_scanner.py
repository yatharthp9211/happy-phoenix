"""Option 1 -> Option 2 Hybrid Skill Driver Engine for PHOENIX v2.

Option 1 (Primary): Scans all installed Windows apps via `Get-StartApps`, builds
individual deterministic skill drivers (saved to `data/installed_apps_skills.json`),
and launches them directly via `shell:AppsFolder\\<AppID>` (~15 ms, zero Start-Menu
typing, zero Bing-search misses).

Option 2 (Automatic Fallback): If a requested app is not installed locally, resolves
its official web app URL via curated map or live web discovery, caches the new driver
in `data/web_fallback_skills.json`, and opens it cleanly.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import subprocess
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

from phoenix_v2.config import DATA_DIR

INSTALLED_SKILLS_PATH = DATA_DIR / "installed_apps_skills.json"
WEB_FALLBACK_SKILLS_PATH = DATA_DIR / "web_fallback_skills.json"

_JUNK_NAME_RE = re.compile(
    r"\b(uninstall|documentation|release notes|faq|website|wiki|readme|about |configure |edit .* config|check for updates|install additional|help$)\b",
    re.I,
)
_JUNK_APPID_RE = re.compile(r"(^https?://|\.(url|html|htm|ini|chm|txt|pdf)$)", re.I)

_COMMON_ALIASES: dict[str, list[str]] = {
    "google chrome": ["chrome", "browser"],
    "brave": ["brave browser"],
    "microsoft edge": ["edge"],
    "visual studio code": ["vscode", "vs code", "code"],
    "whatsapp": ["wa", "whats app"],
    "command prompt": ["cmd", "terminal"],
    "windows powershell": ["powershell", "ps"],
    "file explorer": ["explorer", "files"],
    "calculator": ["calc"],
    "notepad": ["notes", "text editor"],
    "gemini": ["google gemini"],
    "chatgpt classic": ["chatgpt", "gpt"],
    "github desktop": ["github"],
    "arduino ide": ["arduino"],
    "armoury crate": ["armory crate", "asus"],
    "blender": ["blender 3d"],
    "spotify": ["music"],
    "instagram": ["insta", "ig"],
    "telegram desktop": ["telegram", "tg"],
    "discord": ["dc"],
}

_CATEGORY_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("ai", ("gemini", "chatgpt", "claude", "copilot", "antigravity", "perplexity")),
    ("messaging", ("whatsapp", "discord", "telegram", "instagram", "slack", "teams", "messenger", "mail")),
    ("browser", ("chrome", "brave", "edge", "firefox", "opera")),
    ("dev", ("code", "visual studio", "git", "arduino", "python", "idle", "kali", "powershell", "cmd", "node", "docker")),
    ("media", ("spotify", "vlc", "media", "youtube", "dolby", "camera", "photos", "film")),
    ("creative", ("blender", "freecad", "figcraft", "lightcraft", "artcraft", "photoshop", "paint", "canva")),
    ("productivity", ("excel", "word", "powerpoint", "access", "onenote", "notion", "pdf", "notepad", "clock", "calculator")),
]

_CATEGORY_HOTKEYS: dict[str, dict[str, str]] = {
    "browser": {
        "new tab": "ctrl+t",
        "close tab": "ctrl+w",
        "reopen tab": "ctrl+shift+t",
        "next tab": "ctrl+tab",
        "previous tab": "ctrl+shift+tab",
        "address bar": "ctrl+l",
        "refresh": "ctrl+r",
        "downloads": "ctrl+j",
        "history": "ctrl+h",
        "incognito": "ctrl+shift+n",
        "find": "ctrl+f",
    },
    "messaging": {
        "search chat": "ctrl+f",
        "new chat": "ctrl+n",
        "send": "enter",
        "emoji": "win+.",
    },
    "dev": {
        "command palette": "ctrl+shift+p",
        "quick open": "ctrl+p",
        "toggle terminal": "ctrl+`",
        "find in files": "ctrl+shift+f",
        "format document": "shift+alt+f",
        "comment line": "ctrl+/",
        "save": "ctrl+s",
        "run": "f5",
    },
    "media": {
        "play pause": "space",
        "mute": "m",
        "fullscreen": "f",
    },
    "creative": {
        "add object": "shift+a",
        "delete object": "x",
        "duplicate": "shift+d",
        "render": "f12",
        "render animation": "ctrl+f12",
        "edit mode": "tab",
        "camera view": "num0",
        "play animation": "space",
        "save": "ctrl+s",
        "undo": "ctrl+z",
        "redo": "ctrl+shift+z",
    },
    "productivity": {
        "new file": "ctrl+n",
        "save": "ctrl+s",
        "save as": "ctrl+shift+s",
        "print": "ctrl+p",
        "bold": "ctrl+b",
        "italic": "ctrl+i",
        "underline": "ctrl+u",
        "find and replace": "ctrl+h",
        "find": "ctrl+f",
    },
    "ai": {
        "new chat": "ctrl+shift+o",
        "submit": "enter",
    },
    "system": {
        "find": "ctrl+f",
        "refresh": "f5",
        "rename": "f2",
    },
}


@dataclass
class InstalledAppDriver:
    name: str
    app_id: str
    category: str = "system"
    aliases: list[str] = field(default_factory=list)
    hotkeys: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _categorize_app(name: str) -> str:
    low = name.lower()
    for cat, kws in _CATEGORY_KEYWORDS:
        if any(k in low for k in kws):
            return cat
    return "system"


def _build_aliases(name: str) -> list[str]:
    low = re.sub(r"\s+", " ", name.strip().lower())
    aliases = {low}
    # Strip trailing version numbers e.g. "Blender 4.4" -> "blender"
    no_ver = re.sub(r"\s+\d+(?:\.\d+)*$", "", low).strip()
    if no_ver and len(no_ver) >= 3:
        aliases.add(no_ver)
    # Strip parentheticals e.g. "IDLE (Python 3.12 64-bit)" -> "idle"
    no_paren = re.sub(r"\s*\([^)]*\)", "", low).strip()
    if no_paren and len(no_paren) >= 3:
        aliases.add(no_paren)
    for key, extra in _COMMON_ALIASES.items():
        if low == key or no_ver == key:
            aliases.update(extra)
    return sorted(aliases)


def scan_installed_windows_apps(save_path: Path = INSTALLED_SKILLS_PATH) -> list[InstalledAppDriver]:
    """Scan all Windows Start Menu apps via Get-StartApps and save per-app skill drivers."""
    drivers: list[InstalledAppDriver] = []
    if os.name != "nt":
        return drivers

    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=0x08000000,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return drivers
        raw = json.loads(proc.stdout)
        if isinstance(raw, dict):
            raw = [raw]
    except Exception:
        return drivers

    seen_names: set[str] = set()
    for item in raw:
        name = str(item.get("Name") or "").strip()
        app_id = str(item.get("AppID") or "").strip()
        if not name or not app_id:
            continue
        if _JUNK_NAME_RE.search(name) or _JUNK_APPID_RE.search(app_id):
            continue
        key = name.lower()
        if key in seen_names:
            continue
        seen_names.add(key)
        cat = _categorize_app(name)
        drivers.append(
            InstalledAppDriver(
                name=name,
                app_id=app_id,
                category=cat,
                aliases=_build_aliases(name),
                hotkeys=dict(_CATEGORY_HOTKEYS.get(cat, {})),
            )
        )

    drivers.sort(key=lambda d: d.name.lower())
    save_path.parent.mkdir(parents=True, exist_ok=True)
    save_path.write_text(json.dumps([d.to_dict() for d in drivers], indent=2), encoding="utf-8")
    return drivers


def load_installed_app_drivers(path: Path = INSTALLED_SKILLS_PATH) -> list[InstalledAppDriver]:
    """Load cached per-app drivers (or auto-scan once if cache does not exist yet)."""
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return [InstalledAppDriver(**item) for item in data if isinstance(item, dict) and item.get("app_id")]
        except Exception:
            pass
    return scan_installed_windows_apps(save_path=path)


def match_installed_app(
    query: str,
    drivers: list[InstalledAppDriver],
    cutoff: float = 0.78,
) -> Optional[InstalledAppDriver]:
    """Exact alias match first, then typo-tolerant fuzzy match."""
    q = re.sub(r"\s+", " ", (query or "").strip().lower())
    if not q or not drivers:
        return None

    alias_map: dict[str, InstalledAppDriver] = {}
    for drv in drivers:
        for al in drv.aliases or [drv.name.lower()]:
            alias_map.setdefault(al, drv)

    if q in alias_map:
        return alias_map[q]

    matches = difflib.get_close_matches(q, list(alias_map.keys()), n=1, cutoff=cutoff)
    if matches:
        return alias_map[matches[0]]
    return None


def launch_app_by_id(app_id: str) -> str:
    """Launch any installed UWP/MSIX/Win32 app cleanly via Windows AppsFolder."""
    if os.name != "nt":
        return f"Non-Windows launch simulated for {app_id}"
    try:
        os.startfile(f"shell:AppsFolder\\{app_id}")
    except OSError:
        subprocess.Popen(
            ["explorer.exe", f"shell:AppsFolder\\{app_id}"],
            creationflags=0x08000000,
            close_fds=True,
        )
    return f"Launched directly via AppsFolder ({app_id})"


def discover_web_app_url(
    app_name: str,
    cache_path: Path = WEB_FALLBACK_SKILLS_PATH,
    allow_network: bool = True,
) -> Optional[str]:
    """Option 2 fallback: check local web-skill cache, then auto-discover official URL on web."""
    key = re.sub(r"\s+", " ", (app_name or "").strip().lower())
    if not key:
        return None

    cache: dict[str, str] = {}
    if cache_path.is_file():
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:
            cache = {}
    if key in cache:
        return cache[key]

    if not allow_network:
        return None

    # Lightweight zero-API-key DuckDuckGo HTML search to find the official site URL
    try:
        q = urllib.parse.quote_plus(f"{key} official website")
        req = urllib.request.Request(
            f"https://html.duckduckgo.com/html/?q={q}",
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) PhoenixAgent/2.0"},
        )
        with urllib.request.urlopen(req, timeout=4.0) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
        # Extract first non-ad result URL
        m = re.search(r'uddg=(https?%3A%2F%2F[^&"\']+)', html)
        if m:
            url = urllib.parse.unquote(m.group(1))
            if url.startswith(("http://", "https://")) and "duckduckgo.com" not in url:
                cache[key] = url
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                cache_path.write_text(json.dumps(cache, indent=2), encoding="utf-8")
                return url
    except Exception:
        pass
    return None
