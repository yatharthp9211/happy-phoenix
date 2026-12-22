"""CPU Decision & UI Element Router powered by yp9211/julia-1-mind2web-finetuned.

Runs strictly on CPU (0 GB VRAM). Replaces bot_mk9's biased work judge and
selects among 2-20 Windows UIA / DOM candidates without touching the GPU brain.
Falls back to a deterministic scorer if Julia-1 weights are not downloaded yet.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any, Optional


ROUTE_OPTIONS = [
    "CHAT_ONLY",
    "FAST_ACTION",
    "MULTI_STEP_TASK",
    "IGNORE",
]

_VERB_CUES = re.compile(
    r"\b(open|launch|start|close|click|type|write|press|scroll|play|pause|resume|unpause|mute|unmute|"
    r"skip|search|find|google|send|text|reply|message|dm|download|check|screenshot|copy|paste|"
    r"fill|submit|tap)\b",
    re.I,
)
_MULTI_CUES = re.compile(
    r"\b(and then|then|after that|check if|reply to|find .* and|read .* and|"
    r"organize|download .* and|send .* to|"
    r"(?:open|launch|start)\s+\S+(?:\s+\S+){0,3}\s+and\s+\w+)\b",
    re.I,
)


_FAST_ONLY_RE = re.compile(
    r"^\s*(open|launch|start|close|mute|unmute|pause|resume|unpause|skip|volume|screenshot|take\s+screenshot|scroll|click)\b",
    re.I,
)

_QUESTION_CHAT_RE = re.compile(
    r"^\s*(?:how\s+(?:do|can|to|does|would|should)\b|"
    r"what\s+(?:is|are|was|were|does|do|can\s+you)\b|"
    r"why\s+(?:is|are|does|do|did)\b|"
    r"when\s+(?:is|was|did|were)\b|"
    r"who\s+(?:is|was|are)\b|"
    r"do\s+you\s+(?:have|support|remember|see|read|know|work)\b|"
    r"are\s+you\s+able\s+to\b|"
    r"can\s+(?:you|it|phoenix)\s+(?:open\s+(?:apps|programs|software|windows)|see\s+notifications|read\s+notifications|access\s+notifications|control\s+(?:my\s+)?(?:pc|laptop|apps)|remember\b|do\b)|"
    r"can\s+you\s+explain\b|explain\b|tell\s+me\s+about\b)",
    re.I,
)

_ERROR_LOG_RE = re.compile(
    r"(?:traceback\s*\(|\w+::\w+|\b(?:typeerror|valueerror|nameerror|attributeerror|keyerror|runtimeerror|importerror|oserror|exception|fatal|segfault)\b|"
    r"failed\s+to\s+|press\s+any\s+key\s+to\s+continue|file\s+\".*\",\s+line\s+\d+)",
    re.I,
)


_ACADEMIC_SOLVE_RE = re.compile(
    r"(?:\b(?:find|calculate|compute|derive|solve|prove|evaluate|determine)\s+(?:the\s+)?(?:value\s+of\s+)?(?:[A-Za-z]\b|height|velocity|speed|force|mass|energy|momentum|acceleration|work|power|current|voltage|resistance|angle|area|volume|roots?|limit|integral|derivative|probability|ratio|time|distance|displacement)\b|"
    r"\bthen\s+the\s+(?:value|distance|area|volume|ratio|sum|product|number|equation|length|angle|probability|maximum|minimum|range|domain)\b|"
    r"\b(?:pendulum|pendulem|projectile|kinematics|thermodynamics|electrostatics|capacitance|inductance|quadratic|polynomial|matrix|matrices|determinant|stoichiometry|molarity|enthalpy|entropy|"
    r"ellipse|hyperbola|parabola|eccentricity|directri(?:x|ces)|foci|latus\s+rectum|semi-?major|semi-?minor|major\s+axis|minor\s+axis|asymptote|conic|"
    r"trigonometr\w*|logarithm\w*|differential\s+equation|eigenvalue|binomial|permutation|combination|moment\s+of\s+inertia|refraction|diffraction|interference|electric\s+field|magnetic\s+field|kirchhoff|gauss'?s?\s+law|hybridization|isomerism|equilibrium)\b)",
    re.I,
)
_HYPOTHETICAL_CHAT_RE = re.compile(
    r"^\s*(?:and\s+|but\s+|so\s+)?(?:what\s+if\b|if\s+(?:i|you|we|someone)\b|"
    r"suppose\s+(?:i|you|we)\b|imagine\s+(?:if|you|we)\b|would\s+you\b|could\s+you\s+ever\b)",
    re.I,
)
_EXPLICIT_PC_APP_RE = re.compile(
    r"\b(open|launch|close|click|whatsapp|youtube|yt|spotify|chrome|notepad|vscode|vs\s+code|gemini|volume|brightness|battery|screenshot|lock\s+pc|notif|unread|send\s+(?:a\s+)?(?:msg|message|text)|dm\b|reply\s+to)\b",
    re.I,
)


class JuliaRouter:
    """Thin wrapper over SupersonicLabs/Julia-1 (and yp9211/julia-1-mind2web-finetuned)."""

    def __init__(self, model_dir: Optional[Path] = None) -> None:
        self.model_dir = model_dir
        self._engine: Any = None
        self._loaded = False
        self._load_error: Optional[str] = None
        if model_dir:
            try:
                is_dir = model_dir.is_dir()
            except OSError as exc:
                self._load_error = str(exc)
                is_dir = False
            if is_dir:
                self._try_load(model_dir)

    @property
    def is_model_loaded(self) -> bool:
        return self._loaded and self._engine is not None

    def _try_load(self, model_dir: Path) -> None:
        try:
            if str(model_dir) not in sys.path:
                sys.path.insert(0, str(model_dir))
            from julia import Julia  # type: ignore

            self._engine = Julia(str(model_dir), device="cpu")
            self._loaded = True
        except Exception as exc:
            self._load_error = str(exc)
            self._loaded = False

    def route_turn(self, user_text: str, active_app: str = "") -> tuple[str, float]:
        """Classify a turn into CHAT_ONLY | FAST_ACTION | MULTI_STEP_TASK | IGNORE."""
        text = (user_text or "").strip()
        if not text:
            return ("IGNORE", 1.0)

        # Pasted error logs / tracebacks / console warnings must ALWAYS go to CHAT_ONLY, never UI automation
        if _ERROR_LOG_RE.search(text):
            return ("CHAT_ONLY", 0.96)

        # Pure academic / math / physics questions ("...then find H") must go to CHAT_ONLY, not Calculator/Google
        if _ACADEMIC_SOLVE_RE.search(text) and not _EXPLICIT_PC_APP_RE.search(text):
            return ("CHAT_ONLY", 0.94)

        # Hypothetical / playful chat questions ("and if i connect you to internet...")
        if _HYPOTHETICAL_CHAT_RE.match(text) and not _EXPLICIT_PC_APP_RE.search(text):
            return ("CHAT_ONLY", 0.93)

        # Question-form informational queries ("how do I scroll in Excel?", "what is a WhatsApp bot?")
        if _QUESTION_CHAT_RE.match(text):
            return ("CHAT_ONLY", 0.90)

        if self.is_model_loaded:
            try:
                state = f"Active window: {active_app or 'Desktop'}\nUser input: {text}"
                res = self._engine.predict(
                    state=state,
                    questions=[
                        {
                            "id": "route",
                            "question": "How should the desktop assistant handle this user input?",
                            "type": "choice",
                            "options": ROUTE_OPTIONS,
                        }
                    ],
                )
                r0 = res[0] if isinstance(res, list) else res.get("route", {})
                idx = int(r0.get("index", 0))
                prob = float(r0.get("max_probability", 0.5))
                if 0 <= idx < len(ROUTE_OPTIONS):
                    return (ROUTE_OPTIONS[idx], prob)
            except Exception:
                pass

        if _MULTI_CUES.search(text):
            return ("MULTI_STEP_TASK", 0.85)
        verbs = _VERB_CUES.findall(text)
        fuzzy_fast = False
        if not verbs:
            import difflib

            known_verbs = ("open", "launch", "start", "close", "click", "type", "press", "send", "reply", "search", "delete", "play", "check", "scroll")
            words = re.findall(r"[a-z]+", text.lower())
            if words:
                m = difflib.get_close_matches(words[0], known_verbs, n=1, cutoff=0.78)
                if m:
                    verbs = [m[0]]
                    fuzzy_fast = m[0] in ("open", "launch", "start", "close", "mute", "pause", "screenshot", "scroll", "click")
        if len(verbs) >= 2:
            return ("MULTI_STEP_TASK", 0.80)
        if len(verbs) == 1:
            words = re.findall(r"[a-z0-9]+", text.lower())
            if (fuzzy_fast or _FAST_ONLY_RE.match(text)) and len(words) <= 4 and "and" not in words:
                return ("FAST_ACTION", 0.85)
            return ("MULTI_STEP_TASK", 0.82)
        return ("CHAT_ONLY", 0.85)

    def select_ui_element(
        self,
        step_goal: str,
        candidates: list[dict[str, Any]],
    ) -> tuple[Optional[int], float]:
        """Pick the best UI element index from 2-20 UIA/DOM candidates on CPU."""
        if not candidates:
            return (None, 0.0)
        if len(candidates) == 1:
            return (0, 1.0)

        clipped = candidates[:20]
        option_labels = [
            f"[{i}] {c.get('role', 'ctrl')}: {str(c.get('name', ''))[:40]}"
            for i, c in enumerate(clipped)
        ]

        if self.is_model_loaded:
            try:
                state = f"Goal step: {step_goal}\nInteractive UI elements on screen."
                res = self._engine.predict(
                    state=state,
                    questions=[
                        {
                            "id": "elem",
                            "question": f"Which UI element best matches: {step_goal}?",
                            "type": "choice",
                            "options": option_labels,
                        }
                    ],
                )
                r0 = res[0] if isinstance(res, list) else res.get("elem", {})
                idx = int(r0.get("index", -1))
                prob = float(r0.get("max_probability", 0.0))
                if 0 <= idx < len(clipped):
                    return (idx, prob)
            except Exception:
                pass

        goal_folded = (step_goal or "").casefold()
        goal_tokens = set(re.findall(r"\w+", goal_folded, flags=re.UNICODE))
        best_idx: Optional[int] = None
        best_score = 0.0
        for i, c in enumerate(clipped):
            name_folded = str(c.get("name", "")).casefold()
            label = f"{name_folded} {str(c.get('role', '')).casefold()}"
            tokens = set(re.findall(r"\w+", label, flags=re.UNICODE))
            overlap = 0.0
            if tokens and goal_tokens:
                overlap = len(goal_tokens & tokens) / max(1, len(goal_tokens))
            # Substring boost for CJK / non-space-delimited Unicode UI labels (e.g. 設定)
            if name_folded and len(name_folded) >= 2 and name_folded in goal_folded:
                overlap = max(overlap, 0.85)
            if overlap > best_score:
                best_score = overlap
                best_idx = i
        return (best_idx, round(best_score, 3))
