"""Set-of-Mark (SoM) Visual Grounding & Clicking powered by Liquid-Fusion-VL-2B (CPU sidecar).

Tier-3 fallback when Windows UIA (`agent-desktop`) and Mirage CPU OCR miss an
unlabeled icon, custom React/Electron toggle, or canvas control:
  1. Captures the primary monitor (excluding Phoenix windows) and downscales to <= 960 px.
  2. Collects visible interactive bounding boxes from UIA + Mirage, deduplicates, caps at 30.
  3. Draws crisp numbered tags (#1..#N) and asks LFV-2B for ONLY the matching box number.
  4. Clicks the chosen box center via DPI-safe Win32 SetCursorPos + PyAutoGUI.
  5. Falls back to normalized coordinate grounding (`click at 0.xxx 0.yyy`) if no boxes exist.
"""

from __future__ import annotations

import io
import time
from dataclasses import dataclass
from typing import Any, Optional

from phoenix_v2.daemon.windows_sense import exclude_self_windows_during_capture


@dataclass
class SomBox:
    box_id: int
    left: int
    top: int
    right: int
    bottom: int
    label: str = ""
    role: str = ""

    @property
    def cx(self) -> int:
        return (self.left + self.right) // 2

    @property
    def cy(self) -> int:
        return (self.top + self.bottom) // 2


def parse_box_number(reply: str, max_id: int) -> Optional[int]:
    """Extract the first valid integer box ID (1..max_id) from VLM output without regex."""
    if not reply or max_id <= 0:
        return None
    cur: list[str] = []
    nums: list[int] = []
    for ch in reply.strip():
        if ch.isdigit():
            cur.append(ch)
        elif cur:
            nums.append(int("".join(cur)))
            cur = []
    if cur:
        nums.append(int("".join(cur)))
    for n in nums:
        if 1 <= n <= max_id:
            return n
    return None


def parse_normalized_click(reply: str) -> Optional[tuple[float, float]]:
    """Extract (x, y) in [0.0, 1.0] from either decimal `0.xxx 0.yyy` or Qwen3-VL `0..1000` coords without regex."""
    low = (reply or "").strip().lower()
    if not low or "not_found" in low or "vision_unavailable" in low:
        return None
    nums: list[float] = []
    cur: list[str] = []
    for ch in low:
        if ch.isdigit() or (ch == "." and cur and "." not in cur):
            cur.append(ch)
        elif cur:
            try:
                nums.append(float("".join(cur)))
            except ValueError:
                pass
            cur = []
    if cur:
        try:
            nums.append(float("".join(cur)))
        except ValueError:
            pass
    if len(nums) >= 2:
        x, y = nums[0], nums[1]
        if 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0:
            return (x, y)
        if 0.0 <= x <= 1000.0 and 0.0 <= y <= 1000.0:
            return (x / 1000.0, y / 1000.0)
    return None


def _dedupe_boxes(raw_boxes: list[tuple[int, int, int, int, str, str]], max_boxes: int = 30) -> list[SomBox]:
    """Deduplicate nearly-identical boxes and assign 1-based IDs."""
    kept: list[SomBox] = []
    for l, t, r, b, label, role in raw_boxes:
        w, h = r - l, b - t
        if w < 10 or h < 10 or w > 1200 or h > 700:
            continue
        cx, cy = (l + r) // 2, (t + b) // 2
        too_close = False
        for k in kept:
            if abs(cx - k.cx) < 18 and abs(cy - k.cy) < 18:
                too_close = True
                break
        if not too_close:
            kept.append(SomBox(box_id=len(kept) + 1, left=l, top=t, right=r, bottom=b, label=label, role=role))
            if len(kept) >= max_boxes:
                break
    return kept


def collect_uia_boxes(max_boxes: int = 30) -> list[SomBox]:
    """Collect visible interactive UIA control bounding rectangles from the topmost non-Phoenix window."""
    try:
        import ctypes
        import uiautomation as auto  # type: ignore
    except Exception:
        return []

    raw: list[tuple[int, int, int, int, str, str]] = []
    interactive_types = {
        "ButtonControl",
        "CheckBoxControl",
        "RadioButtonControl",
        "HyperlinkControl",
        "TabItemControl",
        "MenuItemControl",
        "ListItemControl",
        "EditControl",
        "ComboBoxControl",
        "SliderControl",
        "ToggleSwitchControl",
    }
    try:
        # Find topmost non-Phoenix visible HWND
        from phoenix_v2.hands.agent_desktop_driver import AgentDesktopDriver

        pid, _ = AgentDesktopDriver._get_top_visible_non_phoenix_window()
        root = auto.GetRootControl()
        target_win = None
        if pid:
            for w in root.GetChildren():
                try:
                    if w.ProcessId == pid:
                        target_win = w
                        break
                except Exception:
                    continue
        if target_win is None:
            target_win = auto.GetForegroundControl()
        if target_win is None:
            return []

        stack: list[tuple[Any, int]] = [(target_win, 0)]
        visited = 0
        while stack and visited < 350 and len(raw) < max_boxes * 2:
            node, depth = stack.pop()
            visited += 1
            if depth > 12:
                continue
            try:
                ctype = node.ControlTypeName
                rect = node.BoundingRectangle
                if ctype in interactive_types and rect and rect.width() >= 10 and rect.height() >= 10:
                    nm = (node.Name or "").strip()
                    raw.append((int(rect.left), int(rect.top), int(rect.right), int(rect.bottom), nm, ctype))
            except Exception:
                pass
            try:
                children = node.GetChildren()
                for ch in reversed(children[:40]):
                    stack.append((ch, depth + 1))
            except Exception:
                pass
    except Exception:
        return []
    return _dedupe_boxes(raw, max_boxes=max_boxes)


def draw_som_overlay(
    pil_img: Any,
    boxes: list[SomBox],
    mon_left: int,
    mon_top: int,
    mon_w: int,
    mon_h: int,
    max_width: int = 960,
) -> bytes:
    """Downscale screenshot to <= max_width, draw numbered Set-of-Mark boxes, and return PNG bytes."""
    from PIL import ImageDraw  # type: ignore

    img = pil_img.copy()
    if img.width > max_width:
        scale = max_width / float(img.width)
        new_h = max(1, int(img.height * scale))
        img = img.resize((max_width, new_h))

    sx = img.width / float(max(1, mon_w))
    sy = img.height / float(max(1, mon_h))
    draw = ImageDraw.Draw(img)

    for b in boxes:
        x1 = max(0, min(img.width - 1, int((b.left - mon_left) * sx)))
        y1 = max(0, min(img.height - 1, int((b.top - mon_top) * sy)))
        x2 = max(x1 + 2, min(img.width - 1, int((b.right - mon_left) * sx)))
        y2 = max(y1 + 2, min(img.height - 1, int((b.bottom - mon_top) * sy)))
        draw.rectangle([x1, y1, x2, y2], outline=(255, 50, 50), width=2)
        tag = str(b.box_id)
        tw = 8 * len(tag) + 6
        th = 14
        ty = max(0, y1 - th)
        draw.rectangle([x1, ty, min(img.width - 1, x1 + tw), ty + th], fill=(255, 220, 0))
        draw.text((x1 + 3, ty + 1), tag, fill=(0, 0, 0))

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _dpi_safe_click(cx: int, cy: int) -> None:
    import ctypes
    import pyautogui  # type: ignore

    pyautogui.FAILSAFE = False
    try:
        ctypes.windll.user32.SetCursorPos(int(cx), int(cy))
        time.sleep(0.05)
        pyautogui.click()
    except Exception:
        pyautogui.click(int(cx), int(cy))


def capture_downscaled_screen_png(max_width: int = 960) -> tuple[Optional[bytes], Optional[Any], int, int, int, int]:
    """Capture primary monitor (hiding Phoenix windows) and return (png_bytes, pil_img, left, top, w, h)."""
    try:
        import mss  # type: ignore
        from PIL import Image  # type: ignore

        with exclude_self_windows_during_capture():
            with mss.mss() as sct:
                mon = sct.monitors[1]
                raw = sct.grab(mon)
        pil_img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        small = pil_img.copy()
        if small.width > max_width:
            scale = max_width / float(small.width)
            small = small.resize((max_width, max(1, int(small.height * scale))))
        buf = io.BytesIO()
        small.save(buf, format="PNG")
        return (
            buf.getvalue(),
            pil_img,
            int(mon["left"]),
            int(mon["top"]),
            int(mon["width"]),
            int(mon["height"]),
        )
    except Exception:
        return (None, None, 0, 0, 0, 0)


def click_via_lfv_som(
    servers: Any,
    target: str,
    *,
    dry_run: bool = False,
) -> Optional[str]:
    """Tier-3 visual click via Liquid-Fusion-VL-2B Set-of-Mark (or normalized coords fallback)."""
    if dry_run:
        return f"[DRY_RUN][LFV-2B SoM] Clicked '{target}'"
    if servers is None or not getattr(servers.cfg, "vision_model_path", None):
        return None

    png_bytes, pil_img, mon_left, mon_top, mon_w, mon_h = capture_downscaled_screen_png(max_width=960)
    if not png_bytes or pil_img is None:
        return None

    # Prefer Set-of-Mark numbered boxes when UIA gives candidate regions
    boxes = collect_uia_boxes(max_boxes=30)
    if boxes and hasattr(servers, "vision_pick_som_box"):
        som_png = draw_som_overlay(pil_img, boxes, mon_left, mon_top, mon_w, mon_h, max_width=960)
        picked_id = servers.vision_pick_som_box(som_png, target, max_id=len(boxes))
        if picked_id is not None:
            match = next((b for b in boxes if b.box_id == picked_id), None)
            if match is not None:
                _dpi_safe_click(match.cx, match.cy)
                lbl = match.label or match.role or f"box #{match.box_id}"
                return f"Clicked '{lbl}' via Liquid-Fusion-VL-2B SoM (#{match.box_id} at {match.cx},{match.cy})."

    # Fallback: direct normalized coordinate grounding via LFV-2B
    if hasattr(servers, "vision_ground"):
        res = servers.vision_ground(png_bytes, target)
        coords = parse_normalized_click(res)
        if coords is not None:
            cx = mon_left + int(coords[0] * mon_w)
            cy = mon_top + int(coords[1] * mon_h)
            _dpi_safe_click(cx, cy)
            return f"Clicked '{target}' via Liquid-Fusion-VL-2B at ({cx},{cy})."

    return None
