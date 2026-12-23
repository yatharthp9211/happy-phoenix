"""Cactus Mirage Driver: 22 MB on-device CPU OCR & screen parser (0 GB VRAM).

Provides two fast visual fallbacks when Windows UIA returns empty text or misses
a custom-rendered UI control (Electron, WhatsApp, games, canvas apps):
  1. read_screen_text(): extracts visible screen text + scene summary in ~1s on CPU.
  2. click_text(target): finds the fuzzy-matched text bounding box (0..1000 norm)
     and clicks its screen pixel center via PyAutoGUI.
"""

from __future__ import annotations

import difflib
import os
import tempfile
import threading
from pathlib import Path
from typing import Any, Optional

from phoenix_v2.config import configure_cactus_env

try:
    import cactus  # type: ignore
except ImportError:
    cactus = None

try:
    import mss  # type: ignore
    from PIL import Image  # type: ignore
except ImportError:
    mss = None
    Image = None

try:
    import pyautogui  # type: ignore
    pyautogui.FAILSAFE = False
except ImportError:
    pyautogui = None


class MirageDriver:
    """Lazy-loaded Cactus Mirage (~22 MB) CPU screen parser."""

    def __init__(self, dry_run: bool = False) -> None:
        self.dry_run = dry_run
        self._lock = threading.Lock()
        self._mirage: Any = None
        self._init_failed = False

    def _ensure_model(self) -> Any:
        if self.dry_run or self._init_failed or cactus is None:
            return None
        if self._mirage is not None:
            return self._mirage
        with self._lock:
            if self._mirage is not None:
                return self._mirage
            try:
                configure_cactus_env()
                self._mirage = cactus.Mirage()
                return self._mirage
            except Exception:
                self._init_failed = True
                return None

    def _capture_monitor_to_temp(self) -> tuple[Optional[Path], int, int, int, int]:
        """Capture primary monitor to a temporary PNG (excluding Phoenix's own windows only during capture)."""
        if mss is None or Image is None:
            return (None, 0, 0, 0, 0)
        from phoenix_v2.daemon.windows_sense import exclude_self_windows_during_capture

        with exclude_self_windows_during_capture():
            with mss.mss() as sct:
                mon = sct.monitors[1]
                raw = sct.grab(mon)
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        # Downscale slightly for fast Mirage CPU pass while preserving coordinate mapping
        img.thumbnail((1280, 720))
        fd, tmp_name = tempfile.mkstemp(prefix="phoenix_mirage_", suffix=".png")
        os.close(fd)
        tmp_path = Path(tmp_name)
        img.save(tmp_path, format="PNG")
        return (tmp_path, int(mon["left"]), int(mon["top"]), int(mon["width"]), int(mon["height"]))

    def describe_image(self, image_path: str | Path) -> Optional[dict[str, Any]]:
        """Run Mirage.describe() on an image file path."""
        model = self._ensure_model()
        if model is None:
            return None
        with self._lock:
            try:
                res = model.describe(str(image_path))
                return res if isinstance(res, dict) else None
            except Exception:
                return None

    @staticmethod
    def format_ocr_summary(result: dict[str, Any], max_chars: int = 1600) -> str:
        """Convert Mirage describe() dict into a concise text observation for the planner."""
        lines: list[str] = []
        scene = result.get("scene")
        if isinstance(scene, dict) and scene:
            scene_bits = [f"{k}={v}" for k, v in scene.items() if v]
            if scene_bits:
                lines.append("Scene: " + ", ".join(scene_bits))
        texts = result.get("text") or []
        for item in texts:
            if not isinstance(item, dict):
                continue
            s = str(item.get("string") or "").strip()
            bbox = item.get("bbox")
            if s:
                if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
                    lines.append(f"- \"{s}\" @{list(bbox)}")
                else:
                    lines.append(f"- \"{s}\"")
        out = "\n".join(lines).strip()
        return out[:max_chars]

    @staticmethod
    def match_text_bbox(
        target: str,
        result: dict[str, Any],
        min_ratio: float = 0.52,
    ) -> Optional[tuple[str, list[int], float]]:
        """Find the best-matching OCR text entry and return (matched_string, [x1,y1,x2,y2], score)."""
        want = " ".join((target or "").lower().split())
        if not want:
            return None
        best: Optional[tuple[str, list[int], float]] = None
        for item in result.get("text") or []:
            if not isinstance(item, dict):
                continue
            s = str(item.get("string") or "").strip()
            bbox = item.get("bbox")
            if not s or not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                continue
            low = " ".join(s.lower().split())
            if len(want) >= 4 and len(low) <= 2:
                continue
            if want == low:
                ratio = 1.0
            elif len(want) >= 3 and want in low:
                ratio = 0.88
            elif len(low) >= 3 and low in want and (len(low) / max(1, len(want))) >= 0.6:
                ratio = 0.84
            else:
                ratio = difflib.SequenceMatcher(None, want, low).ratio()
            if ratio >= min_ratio and (best is None or ratio > best[2]):
                best = (s, [int(v) for v in bbox], ratio)
        return best

    def _capture_foreground_window_to_temp(self) -> Optional[Path]:
        """Capture ONLY the active foreground window at native resolution for sharper OCR."""
        if mss is None or Image is None or os.name != "nt":
            return None
        try:
            import ctypes
            import ctypes.wintypes as wt
            from phoenix_v2.daemon.windows_sense import exclude_self_windows_during_capture

            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return None
            rect = wt.RECT()
            if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return None
            w = max(0, int(rect.right) - int(rect.left))
            h = max(0, int(rect.bottom) - int(rect.top))
            if w < 120 or h < 120:
                return None

            with exclude_self_windows_during_capture():
                with mss.mss() as sct:
                    mon = sct.monitors[1]
                    left = max(int(mon["left"]), int(rect.left))
                    top = max(int(mon["top"]), int(rect.top))
                    right = min(int(mon["left"]) + int(mon["width"]), int(rect.right))
                    bottom = min(int(mon["top"]) + int(mon["height"]), int(rect.bottom))
                    if right - left < 120 or bottom - top < 120:
                        return None
                    raw = sct.grab({"left": left, "top": top, "width": right - left, "height": bottom - top})
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
            img.thumbnail((1400, 1000))
            fd, tmp_name = tempfile.mkstemp(prefix="phoenix_mirage_win_", suffix=".png")
            os.close(fd)
            tmp_path = Path(tmp_name)
            img.save(tmp_path, format="PNG")
            return tmp_path
        except Exception:
            return None

    def read_active_window_text(self, max_chars: int = 1600) -> str:
        """Capture the focused window cropped at native resolution and extract text via Mirage OCR."""
        if self.dry_run:
            return "[DRY_RUN Mirage Active Window OCR]"
        tmp_path = self._capture_foreground_window_to_temp()
        if tmp_path is None:
            return self.read_screen_text(max_chars=max_chars)
        try:
            res = self.describe_image(tmp_path)
            if not res:
                return ""
            return self.format_ocr_summary(res, max_chars=max_chars)
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass

    def read_screen_text(self, max_chars: int = 1600) -> str:
        """Capture the active monitor and extract visible text via Mirage CPU OCR."""
        if self.dry_run:
            return "[DRY_RUN Mirage OCR]"
        tmp_path, *_ = self._capture_monitor_to_temp()
        if tmp_path is None:
            return ""
        try:
            res = self.describe_image(tmp_path)
            if not res:
                return ""
            return self.format_ocr_summary(res, max_chars=max_chars)
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass

    def locate_text_screen_rect(self, target: str) -> Optional[tuple[str, int, int, int, int, int, float]]:
        """Return (matched_str, x1, y1, x2, y2, monitor_width, ratio) in screen pixels via Mirage OCR."""
        if self.dry_run:
            return (target, 300, 400, 420, 424, 1920, 1.0)
        tmp_path, left, top, width, height = self._capture_monitor_to_temp()
        if tmp_path is None or width <= 0 or height <= 0:
            return None
        try:
            res = self.describe_image(tmp_path)
            if not res:
                return None
            match = self.match_text_bbox(target, res)
            if not match:
                return None
            matched_str, (x1, y1, x2, y2), ratio = match
            sx1 = left + int((x1 / 1000.0) * width)
            sy1 = top + int((y1 / 1000.0) * height)
            sx2 = left + int((x2 / 1000.0) * width)
            sy2 = top + int((y2 / 1000.0) * height)
            return (matched_str, sx1, sy1, sx2, sy2, width, ratio)
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass

    def click_text(self, target: str) -> Optional[str]:
        """Locate visible text on screen via Mirage OCR and click its bounding-box center."""
        if self.dry_run:
            return f"[DRY_RUN Mirage] Clicked '{target}'"
        if pyautogui is None:
            return None
        loc = self.locate_text_screen_rect(target)
        if not loc:
            return None
        matched_str, sx1, sy1, sx2, sy2, _w, ratio = loc
        cx = (sx1 + sx2) // 2
        cy = (sy1 + sy2) // 2
        pyautogui.click(cx, cy)
        return f"Mirage clicked '{matched_str}' at ({cx}, {cy}) [match={ratio:.2f}]"

    def click_input_placeholder(self, hint: str = "") -> Optional[str]:
        """Find and click a visible input box placeholder on screen via Mirage OCR (0 VRAM)."""
        if self.dry_run:
            return f"[DRY_RUN Mirage] Focused input '{hint or 'textbox'}'"
        if pyautogui is None:
            return None
        tmp_path, left, top, width, height = self._capture_monitor_to_temp()
        if tmp_path is None or width <= 0 or height <= 0:
            return None
        try:
            res = self.describe_image(tmp_path)
            if not res:
                return None
            candidates = [hint] if hint and hint.lower() not in ("textbox", "text box", "input", "box", "field") else []
            candidates += [
                "ask a follow-up",
                "ask anything",
                "type a message",
                "search or start a new chat",
                "search",
                "write a message",
                "type here",
                "message",
                "comment",
                "reply",
            ]
            for cand in candidates:
                match = self.match_text_bbox(cand, res, min_ratio=0.58)
                if match:
                    matched_str, (x1, y1, x2, y2), ratio = match
                    cx = left + int(((x1 + x2) / 2.0) / 1000.0 * width)
                    cy = top + int(((y1 + y2) / 2.0) / 1000.0 * height)
                    pyautogui.click(cx, cy)
                    return f"Mirage focused '{matched_str}' at ({cx}, {cy}) [match={ratio:.2f}]"
            return None
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
