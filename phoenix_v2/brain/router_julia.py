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


class EmbeddingTurnRouter:
    """Zero-regex CPU embedding similarity router (Alibaba-NLP/gte-modernbert-base, 0 GB VRAM).

    Pre-computes L2-normalized prototype embeddings once at startup so every user turn
    requires only a single CPU forward pass (~20 ms) + cosine dot product.
    """

    PROTOTYPES: dict[str, list[str]] = {
        "CHAT_ONLY": [
            "What is the capital of France? Explain how photosynthesis works.",
            "The eccentricity of an ellipse is sqrt(3)/2. Derive the formula and find the distance between foci.",
            "How do I scroll in Excel? How do I use shortcuts in Word? Can you open apps?",
            "What if I give you a physical body and connect you to the internet? Tell me a joke.",
            "Traceback (most recent call last): ValueError: invalid literal. Why did this Python error happen?",
            "Ye physics ka question solve kar de bhai, explain rotational motion for class 12.",
        ],
        "FAST_ACTION": [
            "open notepad",
            "launch calculator",
            "open settings",
            "open the 2nd link on my screen",
            "click the 1st tab",
            "scroll down 6 clicks",
            "mute volume",
            "take a screenshot",
            "turn it off",
            "now turn it off",
            "so turn it off",
            "turn it on",
            "switch it off",
            "toggle the on off button",
            "press win + ctrl + s",
            "press ctrl + c",
        ],
        "SCREEN_READ": [
            "solve the question on screen and explain how",
            "tell me the answer of the question on my screen",
            "read my screen and explain what is shown",
            "what is on my screen right now",
            "look at my screen and help me solve this",
            "solve this problem shown on my screen",
            "is voice access turned on right now",
            "what error is displayed on my screen",
            "summarize what is open on my screen",
        ],
        "MULTI_STEP_TASK": [
            "search for best mechanical keyboards in a new browser tab",
            "search for a topic in a new tab, then open notepad and type my revision note",
            "play lo-fi chill beats on youtube, then open notepad and type my shopping list",
            "open calculator and calculate 999 * 12 then write the answer in notepad",
            "open whatsapp and reply to Aarav that I am coming in 5 mins",
            "go to settings, open System, then click Display",
        ],
    }

    def __init__(self, model_dir: Path) -> None:
        self.model_dir = Path(model_dir)
        self._tokenizer: Any = None
        self._model: Any = None
        self._proto_routes: list[str] = []
        self._proto_matrix: Any = None
        self._loaded = False
        self._load_error: Optional[str] = None
        self._try_load()

    @property
    def is_loaded(self) -> bool:
        return self._loaded and self._model is not None and self._proto_matrix is not None

    def _encode(self, texts: list[str]) -> Any:
        import torch
        import torch.nn.functional as F

        enc = self._tokenizer(
            texts,
            padding=True,
            truncation=True,
            max_length=256,
            return_tensors="pt",
        )
        with torch.no_grad():
            out = self._model(**enc)
            cls_emb = out.last_hidden_state[:, 0]
            return F.normalize(cls_emb, p=2, dim=-1)

    def _try_load(self) -> None:
        try:
            if not self.model_dir.is_dir() or not (self.model_dir / "config.json").is_file():
                return
            from transformers import AutoModel, AutoTokenizer

            self._tokenizer = AutoTokenizer.from_pretrained(str(self.model_dir), local_files_only=True)
            self._model = AutoModel.from_pretrained(str(self.model_dir), local_files_only=True)
            self._model.eval()
            all_texts: list[str] = []
            all_routes: list[str] = []
            for route, samples in self.PROTOTYPES.items():
                for s in samples:
                    all_routes.append(route)
                    all_texts.append(s)
            self._proto_routes = all_routes
            self._proto_matrix = self._encode(all_texts)
            self._loaded = True
        except Exception as exc:
            self._load_error = str(exc)
            self._loaded = False

    def classify(self, text: str) -> tuple[str, float]:
        import math

        q = self._encode([text])[0]
        sims = (self._proto_matrix @ q).tolist()
        route_scores: dict[str, list[float]] = {}
        for r, sc in zip(self._proto_routes, sims):
            route_scores.setdefault(r, []).append(float(sc))
        agg: dict[str, float] = {}
        for r, vals in route_scores.items():
            vals_sorted = sorted(vals, reverse=True)
            top1 = vals_sorted[0]
            top2 = sum(vals_sorted[:2]) / min(2, len(vals_sorted))
            agg[r] = 0.75 * top1 + 0.25 * top2
        best_route = max(agg, key=lambda k: agg[k])
        temp = 0.08
        mx = max(agg.values())
        exps = {k: math.exp((v - mx) / temp) for k, v in agg.items()}
        conf = exps[best_route] / max(1e-9, sum(exps.values()))
        return (best_route, round(float(conf), 4))


class JuliaRouter:
    """Zero-regex CPU turn router (gte-modernbert-base) + UI element picker (Julia-1 Mind2Web)."""

    def __init__(self, model_dir: Optional[Path] = None, embed_model_dir: Optional[Path] = None) -> None:
        self.model_dir = model_dir
        self.embed_model_dir = embed_model_dir
        self._engine: Any = None
        self._loaded = False
        self._load_error: Optional[str] = None
        self._embed_router: Optional[EmbeddingTurnRouter] = None

        if embed_model_dir:
            try:
                er = EmbeddingTurnRouter(embed_model_dir)
                if er.is_loaded:
                    self._embed_router = er
            except Exception:
                pass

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
        return (self._loaded and self._engine is not None) or (
            self._embed_router is not None and self._embed_router.is_loaded
        )

    @property
    def is_embed_router_loaded(self) -> bool:
        return self._embed_router is not None and self._embed_router.is_loaded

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

        # Primary zero-regex path: CPU embedding similarity router (gte-modernbert-base, 0 GB VRAM)
        if self._embed_router is not None and self._embed_router.is_loaded:
            try:
                return self._embed_router.classify(text)
            except Exception:
                pass

        # Offline / no-model fallback (used only when router_embed weights are not present, e.g. unit tests)
        if _ERROR_LOG_RE.search(text):
            return ("CHAT_ONLY", 0.96)
        if _ACADEMIC_SOLVE_RE.search(text) and not _EXPLICIT_PC_APP_RE.search(text):
            return ("CHAT_ONLY", 0.94)
        if _HYPOTHETICAL_CHAT_RE.match(text) and not _EXPLICIT_PC_APP_RE.search(text):
            return ("CHAT_ONLY", 0.93)
        if _QUESTION_CHAT_RE.match(text):
            return ("CHAT_ONLY", 0.90)

        if self._loaded and self._engine is not None:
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
