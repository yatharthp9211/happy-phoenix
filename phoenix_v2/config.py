"""Central configuration for PHOENIX v2.

Engineered for 6 GB VRAM (RTX 4050) + 16 GB DDR5 + multi-core CPU:
  - GPU Port 8123: 8B/9B text-only brain (TwIL-8B / Qwen3.5-9B / Dolphin 3.0 8B)
                   with q8_0 KV cache + flash attention (~5.2-5.6 GB VRAM).
  - CPU Port 8124: Liquid-Fusion-VL-2B (or Qwen3-VL-2B) lazy vision sidecar
                   (-ngl 0, 0 GB VRAM, zero restarts of the main GPU brain).
  - CPU Reflexes:  yp9211/julia-1-mind2web-finetuned + Cactus Needle 3 + Whistle.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional


ROOT_DIR = Path(__file__).resolve().parent
REPO_DIR = ROOT_DIR.parent
MODELS_DIR = ROOT_DIR / "models"
CACTUS_CACHE_DIR = MODELS_DIR / "cactus_cache"
DATA_DIR = ROOT_DIR / "data"
LOGS_DIR = ROOT_DIR / "logs"
DOWNLOADS_DIR = Path.home() / "Downloads"


def configure_cactus_env() -> Path:
    """Point cactus-compute & HuggingFace caches into phoenix_v2/models/cactus_cache."""
    CACTUS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("HF_HOME", str(CACTUS_CACHE_DIR / "hf"))
    os.environ.setdefault("XDG_CACHE_HOME", str(CACTUS_CACHE_DIR / "xdg"))
    os.environ.setdefault("CACTUS_CACHE_DIR", str(CACTUS_CACHE_DIR / "cactus"))
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    os.environ.setdefault("CACTUS_TELEMETRY", "0")
    return CACTUS_CACHE_DIR


class TrustTier(str, Enum):
    TIER_1_FRIEND = "TIER_1_FRIEND"      # Auto-read + natural style auto-reply
    TIER_2_BRIEF = "TIER_2_BRIEF"        # Short safe away acknowledgment only
    TIER_3_APPROVAL = "TIER_3_APPROVAL"  # Draft + hold in Dynamic Island Approval Inbox
    TIER_4_IGNORE = "TIER_4_IGNORE"      # OTPs, promos, system noise -> digest only


class RiskTier(str, Enum):
    AUTO = "AUTO"            # Safe read / navigate / whitelisted friend reply
    APPROVAL = "APPROVAL"    # File delete, non-allowlisted shell, TIER_3 message
    BLOCKED = "BLOCKED"      # Forbidden OS primitives (Win+R, format, reg delete)


def _safe_is_file(p: Path) -> bool:
    try:
        return p.is_file()
    except OSError:
        return False


def _safe_is_dir(p: Path) -> bool:
    try:
        return p.is_dir()
    except OSError:
        return False


def _find_first_file(dirs: list[Path], pattern: str, exclude_substr: str = "") -> Optional[Path]:
    matches: list[Path] = []
    for d in dirs:
        if _safe_is_dir(d):
            try:
                for p in d.glob(pattern):
                    if _safe_is_file(p) and (not exclude_substr or exclude_substr not in p.name.lower()):
                        matches.append(p)
            except OSError:
                continue
    if not matches:
        return None
    matches.sort(key=lambda p: -p.stat().st_size)
    return matches[0]


def discover_llama_server() -> Optional[Path]:
    env = os.environ.get("PHOENIX_LLAMA_SERVER")
    if env and _safe_is_file(Path(env)):
        return Path(env)
    for candidate in (
        REPO_DIR / "llama-server.exe",
        ROOT_DIR / "bin" / "llama-server.exe",
        DOWNLOADS_DIR / "llama.cpp" / "llama-server.exe",
        DOWNLOADS_DIR / "llama-server.exe",
    ):
        if _safe_is_file(candidate):
            return candidate
    for path_entry in os.environ.get("PATH", "").split(os.pathsep):
        exe = Path(path_entry) / "llama-server.exe"
        if _safe_is_file(exe):
            return exe
    return None


def discover_brain_model() -> Optional[Path]:
    env = os.environ.get("PHOENIX_BRAIN_MODEL") or os.environ.get("PHOENIX_MODEL")
    if env and _safe_is_file(Path(env)):
        return Path(env)
    return _find_first_file(
        [MODELS_DIR / "brain", DOWNLOADS_DIR],
        "*.gguf",
        exclude_substr="mmproj",
    )


def discover_vision_model() -> tuple[Optional[Path], Optional[Path]]:
    env_m = os.environ.get("PHOENIX_VISION_MODEL")
    env_p = os.environ.get("PHOENIX_VISION_MMPROJ")
    m = Path(env_m) if env_m and _safe_is_file(Path(env_m)) else _find_first_file(
        [MODELS_DIR / "vision"], "*.gguf", exclude_substr="mmproj"
    )
    if env_p and _safe_is_file(Path(env_p)):
        p: Optional[Path] = Path(env_p)
    else:
        # Always prefer an mmproj inside MODELS_DIR/vision (paired with the vision model)
        # before falling back to Downloads (prevents grabbing a larger unrelated mmproj from Downloads).
        p = _find_first_file([MODELS_DIR / "vision"], "*mmproj*.gguf") or _find_first_file(
            [DOWNLOADS_DIR], "*mmproj*.gguf"
        )
    return m, p


def discover_julia_dir() -> Optional[Path]:
    env = os.environ.get("PHOENIX_JULIA_DIR")
    if env and _safe_is_dir(Path(env)):
        return Path(env)
    for candidate in (
        Path(r"C:\python projects\fine_tuned_julia_mind2web"),
        MODELS_DIR / "julia",
    ):
        if _safe_is_file(candidate / "model.safetensors") or _safe_is_file(candidate / "config.json"):
            return candidate
    return None


@dataclass
class PhoenixConfig:
    llama_server_path: Optional[Path] = field(default_factory=discover_llama_server)
    brain_model_path: Optional[Path] = field(default_factory=discover_brain_model)
    vision_model_path: Optional[Path] = None
    vision_mmproj_path: Optional[Path] = None
    julia_model_dir: Optional[Path] = field(default_factory=discover_julia_dir)

    brain_port: int = int(os.environ.get("PHOENIX_BRAIN_PORT", "8123"))
    vision_port: int = int(os.environ.get("PHOENIX_VISION_PORT", "8124"))
    brain_ctx: int = int(os.environ.get("PHOENIX_BRAIN_CTX", "16384"))
    vision_ctx: int = int(os.environ.get("PHOENIX_VISION_CTX", "2048"))
    brain_ngl: int = int(os.environ.get("PHOENIX_GPU_LAYERS", "99"))
    vision_threads: int = int(os.environ.get("PHOENIX_VISION_THREADS", str(max(4, (os.cpu_count() or 8) - 2))))
    vision_idle_timeout_sec: int = int(os.environ.get("PHOENIX_VISION_IDLE_SEC", "90"))
    vision_min_free_ram_gb: float = float(os.environ.get("PHOENIX_VISION_MIN_FREE_RAM_GB", "4.5"))
    require_gpu: bool = os.environ.get("PHOENIX_REQUIRE_GPU", "1") != "0"

    needle_min_confidence: float = float(os.environ.get("PHOENIX_NEEDLE_CONF", "0.15"))
    max_batch_steps: int = int(os.environ.get("PHOENIX_MAX_BATCH_STEPS", "12"))
    max_replan_rounds: int = int(os.environ.get("PHOENIX_MAX_REPLAN_ROUNDS", "6"))
    sleep_consolidation_hour: int = 3
    away_briefing_minutes: int = 30
    silent_draft_mode: bool = os.environ.get("PHOENIX_SILENT_DRAFT", "0") == "1"
    auto_defer_fullscreen_dnd: bool = os.environ.get("PHOENIX_DEFER_FULLSCREEN_DND", "1") != "0"
    notif_debounce_sec: float = float(os.environ.get("PHOENIX_NOTIF_DEBOUNCE_SEC", "6.5"))
    notif_max_batch_wait_sec: float = float(os.environ.get("PHOENIX_NOTIF_MAX_WAIT_SEC", "20.0"))

    db_path: Path = DATA_DIR / "phoenix.db"
    user_name: str = os.environ.get("PHOENIX_USER_NAME", "Yatharth")
    assistant_name: str = os.environ.get("PHOENIX_BOT_NAME", "Phoenix")

    def __post_init__(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        if self.vision_model_path is None or self.vision_mmproj_path is None:
            vm, vp = discover_vision_model()
            self.vision_model_path = self.vision_model_path or vm
            self.vision_mmproj_path = self.vision_mmproj_path or vp
