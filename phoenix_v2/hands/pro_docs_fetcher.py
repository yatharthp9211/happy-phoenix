"""Professional-Work Web Instruction Lookup & Local Cache for PHOENIX v2.

Basic app actions are handled offline in ~15 ms by Tier-1 Skill Packs.
When the user asks for advanced/professional work in ANY app (Blender 3D,
FreeCAD, Excel, Arduino IDE, VS Code, Photoshop, Premiere, etc.), this module:
  1. Detects the target app from the prompt or active foreground window.
  2. Checks local cache (`data/pro_instructions_cache.json`) for instant 0 ms recall.
  3. Searches the web automatically (zero-API-key) for step-by-step shortcuts and
     instructions, caches them locally forever, and returns a lean cheat-sheet
     injected directly into TwIL-8B's multi-step planner prompt.
"""

from __future__ import annotations

import html
import json
import re
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

from phoenix_v2.config import DATA_DIR
from phoenix_v2.hands.app_scanner import InstalledAppDriver

PRO_CACHE_PATH = DATA_DIR / "pro_instructions_cache.json"

_PRO_WORK_RE = re.compile(
    r"\b("
    r"modifier|subdivision|shader|material|texture|lighting|render|keyframe|animate|animation|"
    r"rig|sculpt|extrude|bevel|boolean|sketch|uv\s*unwrap|mesh|nodes|compositor|camera|"
    r"pivot\s*table|vlookup|xlookup|macro|formula|conditional\s*formatting|chart|graph|"
    r"compile|flash|upload\s*sketch|board\s*manager|library\s*manager|debug|breakpoint|"
    r"configure|launch\.json|refactor|git\s*rebase|merge\s*conflict|docker|virtual\s*env|"
    r"export|convert|compress|color\s*grade|mask|layer|filter|batch|automate|script|bpy|"
    r"shortcut|workflow|professional|advanced|how\s+to"
    r")\b",
    re.I,
)


def is_professional_task(goal: str) -> bool:
    """Return True if the user's goal looks like advanced/professional app work."""
    t = (goal or "").strip()
    if not t:
        return False
    if _PRO_WORK_RE.search(t):
        return True
    # Longer multi-clause instructions inside an app often benefit from web docs
    words = re.findall(r"[a-z0-9]+", t.lower())
    return len(words) >= 8


def detect_target_app(
    goal: str,
    active_window: str = "",
    drivers: Optional[list[InstalledAppDriver]] = None,
) -> Optional[InstalledAppDriver]:
    """Identify which installed app the user's prompt (or active window) refers to."""
    low_goal = (goal or "").lower()
    low_win = (active_window or "").lower()
    all_drivers = drivers or []

    # 1. Explicit mention in user prompt (longest alias wins to avoid short false positives)
    best: Optional[tuple[int, InstalledAppDriver]] = None
    for drv in all_drivers:
        for al in drv.aliases or [drv.name.lower()]:
            if len(al) < 3:
                continue
            if re.search(rf"\b{re.escape(al)}\b", low_goal):
                score = len(al)
                if best is None or score > best[0]:
                    best = (score, drv)
    if best is not None:
        return best[1]

    # 2. Fallback to currently focused Windows app title
    if low_win:
        for drv in all_drivers:
            for al in drv.aliases or [drv.name.lower()]:
                if len(al) >= 4 and al in low_win:
                    return drv
    return None


def _normalize_cache_key(app_name: str, task: str) -> str:
    a = re.sub(r"[^a-z0-9]+", " ", app_name.lower()).strip()
    t = re.sub(r"[^a-z0-9]+", " ", task.lower()).strip()[:80]
    return f"{a}::{t}"


def _clean_html_snippet(raw: str) -> str:
    txt = re.sub(r"<[^>]+>", " ", raw)
    txt = html.unescape(txt)
    return re.sub(r"\s+", " ", txt).strip()


def fetch_pro_instructions(
    app_name: str,
    task: str,
    cache_path: Path = PRO_CACHE_PATH,
    allow_network: bool = True,
    max_chars: int = 900,
) -> Optional[str]:
    """Fetch concise step-by-step web instructions for professional app work (cached locally)."""
    key = _normalize_cache_key(app_name, task)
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

    try:
        query = urllib.parse.quote_plus(f"{app_name} {task} steps shortcuts")
        req = urllib.request.Request(
            f"https://html.duckduckgo.com/html/?q={query}",
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) PhoenixAgent/2.0"},
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            page = resp.read().decode("utf-8", errors="ignore")

        snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</(?:a|div)>', page, flags=re.S | re.I)
        cleaned: list[str] = []
        for s in snippets[:4]:
            c = _clean_html_snippet(s)
            if len(c) >= 25:
                cleaned.append(f"- {c}")
        if not cleaned:
            return None

        guide = f"Web reference for {app_name} ({task[:60]}):\n" + "\n".join(cleaned)
        guide = guide[:max_chars].strip()
        cache[key] = guide
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(cache, indent=2), encoding="utf-8")
        return guide
    except Exception:
        return None
