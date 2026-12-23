"""Checkpoint Batch Executor: Plain-Text Plan -> Risk Gate -> SkillPacks -> Cactus Needle 3 -> Hands."""

from __future__ import annotations

import difflib
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional
from urllib.parse import quote_plus

from phoenix_v2.brain.planner import CheckpointPlan
from phoenix_v2.brain.router_julia import JuliaRouter
from phoenix_v2.config import PhoenixConfig, RiskTier, configure_cactus_env
from phoenix_v2.daemon.event_bus import EventBus, EventType
from phoenix_v2.hands.browser_driver import BrowserDriver
from phoenix_v2.hands.skill_packs import SkillPackRegistry
from phoenix_v2.hands.uia_driver import UIADriver
from phoenix_v2.memory.db import PhoenixDB

try:
    import pyautogui  # type: ignore
    pyautogui.FAILSAFE = False
except ImportError:
    pyautogui = None

try:
    import cactus  # type: ignore
except ImportError:
    cactus = None


_BLOCKED_PATTERNS = [
    re.compile(r"\bwin\s*\+\s*r\b", re.I),
    re.compile(r"\bformat\s+[a-z]:", re.I),
    re.compile(r"\breg\s+delete\b", re.I),
    re.compile(r"\brm\s+-rf\b", re.I),
    re.compile(r"\b(?:del|erase)\s+/[sqf]", re.I),
    re.compile(r"\b(?:rmdir|rd)\s+/[sq]", re.I),
    re.compile(r"\b(?:shutdown|restart-computer|bcdedit|diskpart|cipher\s+/w)\b", re.I),
    re.compile(r"\b(?:icacls|takeown|net\s+user|schtasks\s+/create|wmic)\b", re.I),
]

_APPROVAL_PATTERNS = [
    re.compile(r"\b(delete|remove|erase|uninstall)\s+(file|folder|dir|directory|app)\b", re.I),
    re.compile(r"\b(pay|checkout|purchase|transfer|buy|upi|bank)\b", re.I),
    re.compile(r"\b(powershell|pwsh|cmd(?:\.exe)?|taskkill|regedit)\b", re.I),
    re.compile(r"\b(curl|wget|invoke-webrequest|iwr|invoke-expression|iex|certutil|bitsadmin)\b", re.I),
    re.compile(r"\b(pip\s+install|winget|choco|npm\s+install\s+-g)\b", re.I),
    re.compile(r"\b(send\s+email|password|otp|api[_ -]?key|secret|token)\b", re.I),
]

_SHELL_PAYLOAD_MARKERS = (
    "powershell",
    "pwsh",
    "cmd.exe",
    "invoke-expression",
    "iex(",
    "invoke-webrequest",
    "certutil",
    "bitsadmin",
    "curl ",
    "wget ",
    "rm -rf",
    "reg delete",
    "format c:",
)


def _policy_check_step(step: str) -> Optional[tuple[RiskTier, str]]:
    """Structured policy check for action payloads (e.g. quoted text typed into terminals/boxes)."""
    s = (step or "").strip()
    low = s.lower()
    if low.startswith(("type ", "write ", "paste ")):
        quoted = re.findall(r'["\']([^"\']{2,})["\']', s)
        payload = " ".join(quoted).lower() if quoted else low
        for marker in _SHELL_PAYLOAD_MARKERS:
            if marker in payload:
                return (
                    RiskTier.APPROVAL,
                    f"Typed payload contains sensitive command marker '{marker.strip()}': {s}",
                )
    return None


def classify_action_risk(step: str) -> tuple[RiskTier, str]:
    s = (step or "").strip()
    for pat in _BLOCKED_PATTERNS:
        if pat.search(s):
            return (RiskTier.BLOCKED, f"Matched blocked safety rule: {pat.pattern}")
    policy_hit = _policy_check_step(s)
    if policy_hit is not None:
        return policy_hit
    for pat in _APPROVAL_PATTERNS:
        if pat.search(s):
            return (RiskTier.APPROVAL, f"Sensitive action requires user approval: {s}")
    return (RiskTier.AUTO, "")


@dataclass
class BatchResult:
    task_id: str
    status: str  # DONE | WAITING_OBSERVE | WAITING_APPROVAL | STOPPED | FAILED
    executed_steps: list[dict[str, Any]] = field(default_factory=list)
    observation: str = ""
    pending_approval_id: Optional[str] = None


class BatchExecutor:
    """Executes plain-text checkpoint batches safely and deterministically."""

    def __init__(
        self,
        cfg: PhoenixConfig,
        db: PhoenixDB,
        bus: EventBus,
        julia: JuliaRouter,
        uia: UIADriver,
        browser: BrowserDriver,
        vision_fn: Optional[Callable[[str], str]] = None,
        notif_read_fn: Optional[Callable[[], str]] = None,
        mirage_read_fn: Optional[Callable[[], str]] = None,
        skill_packs: Optional[SkillPackRegistry] = None,
        youtube: Any = None,
        agent_desktop: Any = None,
        dry_run: bool = False,
    ) -> None:
        self.cfg = cfg
        self.db = db
        self.bus = bus
        self.julia = julia
        self.uia = uia
        self.browser = browser
        self.youtube = youtube
        self.agent_desktop = agent_desktop
        self._last_opened_app: Optional[str] = None
        self._last_opened_ts: float = 0.0
        self.vision_fn = vision_fn
        self.notif_read_fn = notif_read_fn
        self.mirage_read_fn = mirage_read_fn
        self.skill_packs = skill_packs or SkillPackRegistry()
        self.dry_run = dry_run
        self._stop_event = threading.Event()
        self._needle_lock = threading.Lock()
        self._needle_router: Any = None
        self._needle_init_failed = False
        self._tool_handlers: dict[str, Callable[..., str]] = {}
        self.bus.subscribe(EventType.STOP_REQUESTED, lambda _e: self._stop_event.set())

    def _ensure_needle(self) -> Any:
        """Lazy-initialize Cactus Needle 3 (cactus-compute) for zero-regex CPU tool routing."""
        if self.dry_run or self._needle_init_failed or cactus is None:
            return None
        if self._needle_router is not None:
            return self._needle_router
        with self._needle_lock:
            if self._needle_router is not None:
                return self._needle_router
            try:
                configure_cactus_env()

                @cactus.tool
                def open_app(app_name: str) -> str:
                    """Launch a Windows desktop application by name."""
                    return self._do_launch_app_fuzzy(app_name)

                @cactus.tool
                def type_text(text: str, press_enter: bool = False) -> str:
                    """Type text into the currently focused field and optionally press Enter."""
                    return self._do_type(text, bool(press_enter))

                @cactus.tool
                def press_hotkey(keys: str) -> str:
                    """Press a keyboard shortcut or key such as win+n, ctrl+c, alt+tab, or enter."""
                    return self._do_hotkey(keys)

                @cactus.tool
                def click_ui(target_name: str) -> str:
                    """Click a visible UI button, link, tab, or menu item on screen by its text label."""
                    return self._do_click_named(target_name)

                @cactus.tool
                def surf_url(url: str) -> str:
                    """Open a website URL in the web browser."""
                    return self.browser.navigate(url)

                @cactus.tool
                def web_search(query: str) -> str:
                    """Search the web for a query in the user's default browser (avoids Playwright reCAPTCHA)."""
                    return self._do_web_search(query)

                @cactus.tool
                def scroll_page(direction: str = "down", amount: int = 3) -> str:
                    """Scroll the active window up or down by amount notches."""
                    sign = 1 if str(direction or "down").strip().lower() == "up" else -1
                    try:
                        raw = int(amount) if amount is not None else 3
                    except (TypeError, ValueError):
                        raw = 3
                    delta = (raw if raw < 0 else sign * raw) if abs(raw) > 25 else sign * max(1, abs(raw)) * 120
                    return self._do_scroll(max(-3000, min(3000, delta)))

                self._tool_handlers = {
                    "open_app": open_app,
                    "type_text": type_text,
                    "press_hotkey": press_hotkey,
                    "click_ui": click_ui,
                    "surf_url": surf_url,
                    "web_search": web_search,
                    "scroll_page": scroll_page,
                }
                self._needle_router = cactus.Cactus(
                    tools=list(self._tool_handlers.values()),
                )
                return self._needle_router
            except Exception:
                self._needle_init_failed = True
                return None

    def reset_stop(self) -> None:
        self._stop_event.clear()

    def execute_batch(self, goal: str, plan: CheckpointPlan, task_id: Optional[str] = None) -> BatchResult:
        tid = self.db.save_checkpoint(goal=goal, plan=plan.steps, current_step=0, status="RUNNING", task_id=task_id)
        self.bus.emit(EventType.PLAN_CREATED, {"task_id": tid, "goal": goal, "steps": plan.steps, "checkpoint": plan.checkpoint})
        executed: list[dict[str, Any]] = []
        seen_launches: set[str] = set()

        if self._stop_event.is_set():
            self._stop_event.clear()
            self.db.save_checkpoint(goal, plan.steps, 0, "STOPPED", "User stopped execution", task_id=tid)
            return BatchResult(tid, "STOPPED", executed, "Stopped by user.")

        for idx, step in enumerate(plan.steps):
            if self._stop_event.is_set():
                self._stop_event.clear()
                self.db.save_checkpoint(goal, plan.steps, idx, "STOPPED", "User stopped execution", task_id=tid)
                return BatchResult(tid, "STOPPED", executed, "Stopped by user.")

            # Guard against runaway planner loops launching the same app repeatedly (e.g., 7x Event Viewer)
            norm_step = " ".join(step.lower().split())
            if norm_step.startswith(("open ", "launch ", "start ")):
                if norm_step in seen_launches:
                    out = f"Skipped duplicate launch: '{step}'"
                    executed.append({"index": idx, "step": step, "ok": True, "output": out})
                    continue
                seen_launches.add(norm_step)

            # Deterministically skip unrequested Ctrl+S Save dialogs when the user never asked to save
            if "ctrl+s" in norm_step and "save" not in (goal or "").lower():
                out = f"Skipped unrequested save step: '{step}'"
                executed.append({"index": idx, "step": step, "ok": True, "output": out})
                continue

            # If user asked to 'play' on YouTube but planner emitted 'search ... on youtube', upgrade to 'play'
            if (
                re.match(r"^(?:search|find)\s+.+\s+on\s+(?:youtube|yt)$", norm_step, re.I)
                and re.search(r"\b(?:play|listen\s+to)\b", goal or "", re.I)
                and not re.search(r"\bsearch\b", goal or "", re.I)
            ):
                step = re.sub(r"^(?:search|find)\s+", "play ", step.strip(), count=1, flags=re.I)

            risk, reason = classify_action_risk(step)
            if risk == RiskTier.BLOCKED:
                self.db.log_audit("batch_executor", step, reason, RiskTier.BLOCKED.value)
                self.db.save_checkpoint(goal, plan.steps, idx, "FAILED", reason, task_id=tid)
                return BatchResult(tid, "FAILED", executed, f"BLOCKED: {reason}")

            if risk == RiskTier.APPROVAL:
                approval = self.db.create_approval(
                    kind="risky_action",
                    target="pc_executor",
                    proposed_content=step,
                    risk_reason=reason,
                    context={"task_id": tid, "step_index": idx, "goal": goal},
                )
                self.bus.emit(EventType.APPROVAL_REQUIRED, approval)
                self.db.log_audit("batch_executor", step, f"Queued approval {approval['id']}", RiskTier.APPROVAL.value)
                self.db.save_checkpoint(goal, plan.steps, idx, "WAITING_APPROVAL", reason, task_id=tid)
                return BatchResult(tid, "WAITING_APPROVAL", executed, reason, pending_approval_id=approval["id"])

            self.bus.emit(EventType.STEP_UPDATE, {"task_id": tid, "index": idx, "step": step, "state": "running"})
            ok, output = self._dispatch_single_step(step)
            self.db.log_audit("batch_executor", step, output, RiskTier.AUTO.value)
            executed.append({"index": idx, "step": step, "ok": ok, "output": output})
            self.bus.emit(EventType.STEP_UPDATE, {"task_id": tid, "index": idx, "step": step, "state": "done" if ok else "failed", "output": output})
            self.db.save_checkpoint(goal, plan.steps, idx + 1, "RUNNING", output, task_id=tid)

            if not ok:
                self.db.save_checkpoint(goal, plan.steps, idx, "WAITING_OBSERVE", output, retry_count=1, task_id=tid)
                return BatchResult(tid, "WAITING_OBSERVE", executed, f"Step failed: {output}")

        cp = plan.checkpoint or "DONE"
        if cp == "DONE":
            self.db.save_checkpoint(goal, plan.steps, len(plan.steps), "DONE", "Completed", task_id=tid)
            return BatchResult(tid, "DONE", executed, "Completed.")

        obs = self._collect_observation(cp)
        self.db.save_checkpoint(goal, plan.steps, len(plan.steps), "WAITING_OBSERVE", obs, task_id=tid)
        return BatchResult(tid, "WAITING_OBSERVE", executed, obs)

    def _collect_observation(self, checkpoint: str) -> str:
        if self.dry_run:
            return f"[DRY_RUN observation for {checkpoint}]"
        if checkpoint == "READ_NOTIFICATIONS" and self.notif_read_fn:
            return self.notif_read_fn()
        if checkpoint in ("READ_CHAT", "READ_SCREEN", "OBSERVE"):
            text = self.uia.read_visible_text(max_chars=1800)
            if text and text != "UIA_UNAVAILABLE":
                return f"Active window ({self.uia.get_foreground_title()}):\n{text}"
            if self.mirage_read_fn:
                mirage_text = self.mirage_read_fn()
                if mirage_text:
                    return f"Active window ({self.uia.get_foreground_title()}) [Mirage OCR]:\n{mirage_text}"
            return "No UIA text available; visual fallback may be required."
        return f"Checkpoint {checkpoint} reached."

    def _dispatch_via_needle(self, step: str) -> tuple[Optional[tuple[bool, str]], Optional[str]]:
        """Primary zero-regex step parser using Cactus Needle 3 (CPU, ~220ms, 0 VRAM)."""
        agent = self._ensure_needle()
        if agent is None:
            return (None, None)
        try:
            with self._needle_lock:
                if hasattr(agent, "reset"):
                    agent.reset()
                res = agent.complete(step)
            conf = float(res.get("confidence", 0.0) or 0.0)
            calls = res.get("function_calls") or []
            if not calls:
                return (None, None)
            if conf < self.cfg.needle_min_confidence:
                return (None, f"Needle3 low confidence ({conf:.2f}) for step: {step}")
            outputs: list[str] = []
            all_ok = True
            for call in calls:
                name = str(call.get("name") or "")
                args = call.get("arguments") or {}
                fn = self._tool_handlers.get(name)
                if fn is None or not isinstance(args, dict):
                    continue
                res_str = str(fn(**args))
                outputs.append(res_str)
                if self._output_indicates_failure(res_str):
                    all_ok = False
                    break
            if outputs:
                return ((all_ok, f"Needle3 (conf={conf:.2f}): " + " | ".join(outputs)), None)
            if hasattr(agent, "run"):
                out = agent.run(step)
                ok_flag = not self._output_indicates_failure(str(out))
                return ((ok_flag, f"Needle3 (conf={conf:.2f}): {out}"), None)
        except Exception:
            return (None, None)
        return (None, None)

    @staticmethod
    def _output_indicates_failure(output: str) -> bool:
        """Detect failed/aborted low-level UI step outputs so batches fail fast instead of typing blindly."""
        low = (output or "").strip().lower()
        if not low:
            return True
        if low.startswith(("aborted:", "error:", "failed:", "could not find", "pyautogui unavailable")):
            return True
        if "not found in uia tree" in low or "could not find '" in low:
            return True
        return False

    def _wait_and_focus_last_opened_app(self, max_wait: float = 3.0) -> bool:
        """Poll briefly after launching an app so PWA/Store apps (e.g. Snapchat) take foreground focus."""
        if self.dry_run:
            return True
        want = (getattr(self, "_last_opened_app", "") or "").strip().lower()
        if want:
            self.bus.emit(
                EventType.STATUS_CHANGE,
                {"state": "loading_app", "label": f"Waiting for {want.title()} to load...", "color": "cyan"},
            )
        deadline = time.time() + max_wait
        while time.time() < deadline:
            self._focus_last_opened_app_if_needed()
            fg = (self.uia.get_foreground_title() or "").strip().lower()
            if fg and want and want in fg and "phoenix" not in fg:
                return True
            time.sleep(0.25)
        return False

    def _dispatch_single_step(self, step: str) -> tuple[bool, str]:
        s = step.strip()
        # Tier 1: Deterministic Skill Pack Registry (0 VRAM, ~10 ms)
        sp_res = self.skill_packs.dispatch(s, {"browser": self.browser, "youtube": self.youtube, "dry_run": self.dry_run})
        if sp_res.handled:
            if sp_res.ok and sp_res.pack_name == "local_installed_apps":
                m_open = re.match(r"^(?:open+|launch|start)\s+(?:app\s+)?(.+)$", s, re.I)
                if m_open:
                    self._last_opened_app = re.sub(r"\s+app$", "", m_open.group(1).strip(), flags=re.I)
                    self._last_opened_ts = time.time()
                if not self.dry_run:
                    self._wait_and_focus_last_opened_app(max_wait=3.0)
            return (sp_res.ok, sp_res.output)
        if self.dry_run:
            return (True, f"[DRY_RUN] Executed: {s}")

        # Exact numeric scroll delta (e.g. 'scroll -300' / 'scroll 500') stays deterministic
        m_num_scroll = re.match(r"^scroll\s+(-?\d+)$", s, re.I)
        if m_num_scroll:
            return (True, self._do_scroll(max(-3000, min(3000, int(m_num_scroll.group(1))))))

        # Deterministic browser tab shortcuts (never launch Start Menu for 'new tab' / 'close tab')
        s_low = s.lower()
        if re.match(r"^(?:open\s+)?(?:a\s+)?new\s+tab$", s_low):
            return (True, self._do_hotkey("ctrl+t"))
        if re.match(r"^close\s+(?:this\s+|the\s+|current\s+)?tab$", s_low):
            return (True, self._do_hotkey("ctrl+w"))
        if re.match(r"^reopen\s+(?:closed\s+)?tab$", s_low):
            return (True, self._do_hotkey("ctrl+shift+t"))
        if re.match(r"^(?:switch\s+to\s+)?next\s+tab$", s_low):
            return (True, self._do_hotkey("ctrl+tab"))
        if re.match(r"^(?:switch\s+to\s+)?(?:prev|previous)\s+tab$", s_low):
            return (True, self._do_hotkey("ctrl+shift+tab"))

        # Deterministic non-YouTube web search in default browser (avoids Playwright Chromium YouTube misfire)
        if "youtube" not in s_low and not re.search(r"\byt\b", s_low):
            m_ws = re.match(
                r"^(?:google|search(?:\s+web)?)\s+(?:for\s+)?[\"']?(.+?)[\"']?(?:\s+(?:on\s+(?:google|web|browser)|in\s+(?:a\s+)?new\s+tab))*$",
                s,
                re.I,
            )
            if m_ws:
                return (True, self._do_web_search(m_ws.group(1)))

        # Tier 2: Cactus Needle 3 zero-regex CPU tool calling (~220 ms, 0 VRAM)
        needle_res, needle_note = self._dispatch_via_needle(s)
        if needle_res is not None:
            return needle_res

        # Tier 3: Minimal emergency fallback (offline sandbox or empty Needle call)
        m = re.search(r"type\s+[\"']([^\"']+)[\"']", s, re.I)
        if m:
            press_enter = bool(re.search(r"(?:press\s+(?:enter|return)|and\s+enter)\b", s, re.I))
            return (True, self._do_type(m.group(1), press_enter))

        m = re.match(r"^(?:google|search(?:\s+web)?)\s+(?:for\s+)?[\"']?(.+?)[\"']?(?:\s+(?:on\s+(?:google|web|browser)|in\s+(?:a\s+)?new\s+tab))*$", s, re.I)
        if m:
            return (True, self._do_web_search(m.group(1)))

        m = re.match(r"^(?:surf|browse|go to|open)\s+((?:https?://)?[a-z0-9][a-z0-9.-]*\.[a-z]{2,12}(?:/\S*)?)$", s, re.I)
        if m:
            return (True, self.browser.navigate(m.group(1)))

        # Ordinal on-screen link/result/tab/button open -> click via AgentDesktopDriver (never app launch)
        m = re.match(
            r"^(?:open|click|select|tap)\s+(?:the\s+)?((?:1st|2nd|3rd|4th|5th|6th|7th|8th|9th|10th|first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+(?:search\s+|google\s+|web\s+|browser\s+|suggested\s+)?(?:link|result|video|button|tab|item|heading).*)$",
            s,
            re.I,
        )
        if m:
            return (True, self._do_click_named(m.group(1).strip()))

        m = re.search(r"\(\s*press\s+([a-z0-9 +_-]+?)\s*\)$", s, re.I)
        if m:
            return (True, self._do_hotkey(m.group(1).strip()))

        m = re.match(r"^(?:open+|launch|start)\s+(?:app\s+)?([a-z0-9 .+\-]{2,32})$", s, re.I)
        if m:
            return (True, self._do_launch_app_fuzzy(m.group(1).strip()))

        m = re.match(r"^press\s+(.+)$", s, re.I)
        if m:
            return (True, self._do_hotkey(m.group(1).strip()))

        low_s = s.strip().lower()
        if low_s in ("wait", "pause") or low_s.startswith(("wait ", "pause ", "sleep ")):
            secs = 1.5
            for tok in low_s.split():
                cleaned = tok.rstrip("s.,!?")
                try:
                    val = float(cleaned)
                    if val > 0:
                        secs = min(5.0, val)
                        break
                except ValueError:
                    continue
            if not self.dry_run:
                time.sleep(secs)
            return (True, f"Waited {secs:.1f}s")

        if re.match(r"^(?:read|check|verify|inspect)\s+(?:the\s+)?(?:screen|window|result|display)\b", s, re.I):
            return (True, self._collect_observation("READ_SCREEN"))

        scroll_amt = self._parse_scroll_step(s)
        if scroll_amt is not None:
            return (True, self._do_scroll(scroll_amt))

        m = re.match(r"^click\s+(.+)$", s, re.I)
        if m:
            return (True, self._do_click_named(m.group(1).strip()))

        if needle_note:
            return (False, needle_note)
        return (False, f"UNPARSED_STEP: {s}")

    def _do_launch_app_fuzzy(self, raw_app: str) -> str:
        known_apps = ("whatsapp", "chrome", "discord", "telegram", "instagram", "spotify", "notepad", "vscode", "explorer", "calculator", "settings")
        match = difflib.get_close_matches(raw_app.strip().lower(), known_apps, n=1, cutoff=0.72)
        return self._do_launch_app(match[0] if match else raw_app.strip())

    def _focus_last_opened_app_if_needed(self) -> None:
        """Ensure a freshly launched app window has foreground focus before typing into it."""
        if self.dry_run or not self._last_opened_app or (time.time() - self._last_opened_ts) > 5.0:
            return
        want = self._last_opened_app.strip().lower()
        if not want:
            return
        try:
            fg_title = (self.uia.get_foreground_title() or "").lower()
            if want in fg_title:
                return
            import ctypes
            import os as _os

            if _os.name != "nt":
                return
            user32 = ctypes.windll.user32
            found = ctypes.c_void_p(0)

            @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            def _cb(hwnd, _lp):
                if not user32.IsWindowVisible(hwnd):
                    return True
                ln = user32.GetWindowTextLengthW(hwnd)
                if ln <= 0:
                    return True
                buf = ctypes.create_unicode_buffer(ln + 1)
                user32.GetWindowTextW(hwnd, buf, ln + 1)
                t = buf.value.strip().lower()
                if want in t and "phoenix" not in t:
                    found.value = hwnd
                    return False
                return True

            user32.EnumWindows(_cb, 0)
            if found.value:
                if user32.IsIconic(found.value):
                    user32.ShowWindow(found.value, 9)
                user32.SetForegroundWindow(found.value)
                time.sleep(0.15)
        except Exception:
            pass

    def _find_visible_user_window_and_point(self) -> tuple[int, Optional[tuple[int, int]]]:
        """Return (hwnd, (px, py)) of the actual visible non-Phoenix app window in front of the user."""
        try:
            import ctypes
            import os as _os
            from ctypes import wintypes

            if _os.name != "nt":
                return (0, None)
            user32 = ctypes.windll.user32
            my_pid = _os.getpid()
            skip_titles = {"program manager", "windows input experience", "microsoft text input application"}

            def _is_valid_app_hwnd(hwnd: int) -> bool:
                if not hwnd or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                    return False
                # Skip topmost overlays (Dynamic Islands, FPS HUDs, mini-players), tool/transparent/noactivate windows
                ex_style = user32.GetWindowLongW(hwnd, -20)
                if ex_style & (0x00000008 | 0x00000020 | 0x00000080 | 0x08000000):
                    return False
                pid = ctypes.c_ulong(0)
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if int(pid.value) == my_pid:
                    return False
                ln = user32.GetWindowTextLengthW(hwnd)
                if ln <= 0:
                    return False
                buf = ctypes.create_unicode_buffer(ln + 1)
                user32.GetWindowTextW(hwnd, buf, ln + 1)
                t = buf.value.strip().lower()
                if not t or "phoenix" in t or t in skip_titles:
                    return False
                rect = (ctypes.c_long * 4)()
                if not user32.GetWindowRect(hwnd, rect) or (rect[2] - rect[0]) < 300 or (rect[3] - rect[1]) < 200:
                    return False
                return True

            # 1. Visual Z-order probe via WindowFromPoint at screen center / left-center / right-center
            sw = int(user32.GetSystemMetrics(0) or 1920)
            sh = int(user32.GetSystemMetrics(1) or 1080)
            for px, py in ((sw // 2, sh // 2), (sw // 3, sh // 2), (sw * 2 // 3, sh // 2), (sw // 2, sh // 3)):
                pt = wintypes.POINT(int(px), int(py))
                hit = user32.WindowFromPoint(pt)
                root = user32.GetAncestor(hit, 2) if hit else 0  # GA_ROOT = 2
                if _is_valid_app_hwnd(root):
                    return (int(root), (int(px), int(py)))

            # 2. Fallback: EnumWindows in Z-order skipping topmost overlays and cloaked UWP windows
            found = ctypes.c_void_p(0)
            dwmapi = getattr(ctypes.windll, "dwmapi", None)

            @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            def _cb(hwnd, _lp):
                if not _is_valid_app_hwnd(int(hwnd)):
                    return True
                if dwmapi is not None:
                    cloaked = ctypes.c_int(0)
                    if dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0:
                        if cloaked.value != 0:
                            return True
                found.value = hwnd
                return False

            user32.EnumWindows(_cb, 0)
            if found.value:
                rect = (ctypes.c_long * 4)()
                if user32.GetWindowRect(found.value, rect):
                    return (int(found.value), ((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2))
                return (int(found.value), None)
        except Exception:
            pass
        return (0, None)

    def _focus_top_non_phoenix_window_if_self_focused(self) -> tuple[int, Optional[tuple[int, int]]]:
        """If Phoenix's Dynamic Island still owns focus, focus the visible user window behind it."""
        if self.dry_run:
            return (0, None)
        try:
            import ctypes
            import os as _os

            if _os.name != "nt":
                return (0, None)
            user32 = ctypes.windll.user32
            fg_hwnd = user32.GetForegroundWindow()
            my_pid = _os.getpid()
            is_self = False
            if fg_hwnd:
                fg_pid = ctypes.c_ulong(0)
                user32.GetWindowThreadProcessId(fg_hwnd, ctypes.byref(fg_pid))
                if int(fg_pid.value) == my_pid:
                    is_self = True
            if not is_self:
                fg_title = (self.uia.get_foreground_title() or "").lower()
                if "phoenix" not in fg_title:
                    return (int(fg_hwnd or 0), None)
            target_hwnd, target_pt = self._find_visible_user_window_and_point()
            if target_hwnd:
                user32.SetForegroundWindow(target_hwnd)
                time.sleep(0.14)
                return (target_hwnd, target_pt)
        except Exception:
            pass
        return (0, None)

    def _is_unsafe_input_foreground(self) -> tuple[bool, str]:
        """Block typing / Enter when the Windows Desktop (Program Manager) or Phoenix owns focus."""
        fg = (self.uia.get_foreground_title() or "").strip()
        low = fg.lower()
        if not low or low in ("program manager", "desktop", "workerw", "taskbar", "start"):
            return (True, fg or "Windows Desktop")
        if "phoenix" in low:
            return (True, fg)
        return (False, fg)

    def _do_launch_app(self, app_name: str) -> str:
        self._last_opened_app = re.sub(r"\s+app$", "", app_name.strip(), flags=re.I)
        self._last_opened_ts = time.time()
        if not pyautogui:
            return f"PyAutoGUI unavailable; cannot launch {app_name}"
        pyautogui.press("win")
        time.sleep(0.35)
        pyautogui.write(self._last_opened_app, interval=0.02)
        time.sleep(0.35)
        pyautogui.press("enter")
        if not self.dry_run:
            self._wait_and_focus_last_opened_app(max_wait=3.0)
        return f"Launched '{self._last_opened_app}' via Start Menu"

    def _do_type(self, text: str, press_enter: bool) -> str:
        if not pyautogui:
            return f"PyAutoGUI unavailable; cannot type '{text}'"
        self._focus_last_opened_app_if_needed()
        self._focus_top_non_phoenix_window_if_self_focused()
        unsafe, fg_name = self._is_unsafe_input_foreground()
        if unsafe:
            return (
                f"ABORTED: Refusing to type '{text[:40]}' because '{fg_name}' has focus "
                "(target app is not in the foreground — preventing accidental desktop launches)."
            )
        pyautogui.write(text, interval=0.02)
        if press_enter:
            time.sleep(0.08)
            pyautogui.press("enter")
            return f"Typed '{text}' + Enter"
        return f"Typed '{text}'"

    def _do_hotkey(self, keys: str) -> str:
        # Strip natural-language purpose tails like 'enter to calculate' or 'CE to clear expression'
        cleaned = re.split(r"\s+(?:to|for|in|on)\b", (keys or "").strip(), maxsplit=1, flags=re.I)[0].strip()
        cleaned = cleaned.strip("'\" ")
        # If it looks like a UI button label (e.g. 'CE', 'AC') rather than a keyboard key, click it
        if cleaned.lower() in ("ce", "ac", "clear", "clear entry", "equals"):
            return self._do_click_named(cleaned)
        if not pyautogui:
            return f"PyAutoGUI unavailable; cannot press '{cleaned}'"
        self._focus_last_opened_app_if_needed()
        self._focus_top_non_phoenix_window_if_self_focused()
        norm = cleaned.lower().replace(" and ", "+").replace(" ", "+")
        parts = [p.strip() for p in norm.split("+") if p.strip()]
        if parts in (["enter"], ["return"]):
            unsafe, fg_name = self._is_unsafe_input_foreground()
            if unsafe:
                return f"ABORTED: Refusing to press Enter while '{fg_name}' has focus."
        if len(parts) > 1:
            pyautogui.hotkey(*parts)
        elif parts:
            pyautogui.press(parts[0])
        return f"Pressed {norm}"

    @staticmethod
    def _parse_scroll_step(step: str) -> Optional[int]:
        """Parse numeric or natural-language scroll commands into bounded signed scroll units."""
        low = (step or "").strip().lower()
        if not low:
            return None
        # Exact numeric: "scroll -300" or "scroll 400"
        m = re.match(r"^(?:scroll|srcoll|scrol|scoll)\s+(-?\d+)$", low)
        if m:
            return max(-3000, min(3000, int(m.group(1))))
        # Page up / page down
        if re.match(r"^page\s+down$", low):
            return -600
        if re.match(r"^page\s+up$", low):
            return 600
        # Natural language: "scroll down", "srcoll down a bit", "scroll up 3 clicks", "scroll to bottom"
        m = re.match(r"^(?:scroll|srcoll|scrol|scoll)\s+(.+)$", low)
        if not m:
            return None
        rest = m.group(1).strip()
        if "bottom" in rest or "end" in rest:
            return -2000
        if "top" in rest or "start" in rest:
            return 2000
        direction = 0
        if "down" in rest:
            direction = -1
        elif "up" in rest:
            direction = 1
        if direction == 0:
            return None
        num_m = re.search(r"(\d+)", rest)
        if num_m:
            raw_val = int(num_m.group(1))
            if "click" in rest or "time" in rest or "notch" in rest or raw_val <= 20:
                mag = raw_val * 120
            else:
                mag = raw_val
        elif any(k in rest for k in ("bit", "little", "slightly")):
            mag = 200
        elif any(k in rest for k in ("lot", "far", "much")):
            mag = 900
        else:
            mag = 400
        return max(-3000, min(3000, direction * mag))

    def _do_web_search(self, query: str) -> str:
        """Open a single web search tab in the active browser (preferring Chrome if visible, else default browser)."""
        clean = " ".join((query or "").split()).strip(" '\" ")
        for _ in range(2):
            low_c = clean.lower()
            for head in (
                "a new tab in the browser ",
                "new tab in the browser ",
                "in a new tab ",
                "in new tab ",
                "on a new tab ",
                "on new tab ",
            ):
                if low_c.startswith(head):
                    clean = clean[len(head) :].strip(" '\" ")
                    low_c = clean.lower()
            for tail in (
                " in a new tab",
                " in new tab",
                " on a new tab",
                " on new tab",
                " in the browser",
                " on google",
                " on web",
                " on browser",
                " in google",
            ):
                if low_c.endswith(tail):
                    clean = clean[: -len(tail)].strip(" '\" ")
                    low_c = clean.lower()
        if not clean:
            return "Please provide a search query."
        url = "https://" + "www.google.com/search?q=" + quote_plus(clean)
        if self.dry_run:
            return f"[DRY_RUN] Opened web search for '{clean}'"
        # Prefer opening a new tab inside the user's active Chrome window instead of spawning Edge
        try:
            import ctypes
            import os as _os
            import shutil as _shutil
            import subprocess as _subprocess

            if _os.name == "nt":
                hwnd, _ = self._find_visible_user_window_and_point()
                win_title = ""
                if hwnd:
                    user32 = ctypes.windll.user32
                    ln = user32.GetWindowTextLengthW(hwnd)
                    if ln > 0:
                        buf = ctypes.create_unicode_buffer(ln + 1)
                        user32.GetWindowTextW(hwnd, buf, ln + 1)
                        win_title = buf.value.lower()
                if "chrome" in win_title:
                    chrome_exe = _shutil.which("chrome")
                    if not chrome_exe:
                        for cand in (
                            Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
                            Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
                            Path(_os.environ.get("LOCALAPPDATA", "")) / r"Google\Chrome\Application\chrome.exe",
                        ):
                            if cand.is_file():
                                chrome_exe = str(cand)
                                break
                    if chrome_exe:
                        _subprocess.Popen([chrome_exe, url])
                        return f"Opened Google search for \"{clean}\" in a new Chrome tab."
        except Exception:
            pass
        import webbrowser
        webbrowser.open_new_tab(url)
        return f"Opened Google search for \"{clean}\" in your default browser."

    def _do_scroll(self, amount: int) -> str:
        if not pyautogui:
            return f"PyAutoGUI unavailable; cannot scroll {amount}"
        target_hwnd, target_pt = self._focus_top_non_phoenix_window_if_self_focused()
        # Always verify cursor lands on the actual visible user app window (never Phoenix or a topmost media pill)
        try:
            import ctypes
            import os as _os

            if _os.name == "nt":
                user32 = ctypes.windll.user32
                if target_pt is None:
                    _, target_pt = self._find_visible_user_window_and_point()
                if target_pt is not None and target_pt[0] > 0 and target_pt[1] > 0:
                    user32.SetCursorPos(int(target_pt[0]), int(target_pt[1]))
                    time.sleep(0.08)
                elif target_hwnd:
                    rect = (ctypes.c_long * 4)()
                    if user32.GetWindowRect(target_hwnd, rect):
                        cx = (rect[0] + rect[2]) // 2
                        cy = (rect[1] + rect[3]) // 2
                        if cx > 0 and cy > 0:
                            user32.SetCursorPos(int(cx), int(cy))
                            time.sleep(0.08)
        except Exception:
            pass
        # Emit discrete 120-unit wheel notches so Chromium/Edge smooth-scroll handlers never drop the event
        sign = 1 if amount >= 0 else -1
        total = abs(int(amount))
        notches = max(1, round(total / 120)) if total >= 60 else max(1, total)
        for _ in range(notches):
            pyautogui.scroll(sign * 120)
            time.sleep(0.03)
        return f"Scrolled {sign * notches * 120}"

    def _do_click_named(self, target: str) -> str:
        if self.agent_desktop and getattr(self.agent_desktop, "available", False):
            recent_hint = (
                self._last_opened_app
                if (time.time() - getattr(self, "_last_opened_ts", 0.0)) <= 15.0
                else ""
            )
            try:
                res = self.agent_desktop.find_and_click(target, app_hint=recent_hint, julia=self.julia)
            except TypeError:
                res = self.agent_desktop.find_and_click(target, julia=self.julia)
            if isinstance(res, tuple):
                ok, msg = res
                if ok and msg:
                    return str(msg)
            elif res:
                return str(res)
        candidates = self.uia.snapshot_elements(max_elements=20)
        if candidates:
            idx, score = self.julia.select_ui_element(target, candidates)
            if idx is not None and score >= 0.35:
                return self.uia.click_candidate(candidates[idx])
        if self.vision_fn:
            return self.vision_fn(target)
        return f"Element '{target}' not found in UIA tree and vision sidecar is unavailable."
