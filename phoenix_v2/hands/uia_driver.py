"""Tier 2 Zero-VRAM Eyes: Windows UI Automation (UIA) Accessibility Tree Driver."""

from __future__ import annotations

from typing import Any

try:
    import uiautomation as auto  # type: ignore
except ImportError:
    auto = None


INTERACTIVE_TYPES = {
    "ButtonControl",
    "EditControl",
    "ListItemControl",
    "MenuItemControl",
    "TabItemControl",
    "HyperlinkControl",
    "CheckBoxControl",
    "ComboBoxControl",
    "DocumentControl",
}


class UIADriver:
    """Zero-VRAM Windows Accessibility Tree reader and clicker."""

    @property
    def available(self) -> bool:
        return auto is not None

    def get_foreground_title(self) -> str:
        if not auto:
            return ""
        try:
            win = auto.GetForegroundControl()
            return getattr(win, "Name", "") or ""
        except Exception:
            return ""

    def snapshot_elements(self, max_elements: int = 20, max_depth: int = 6) -> list[dict[str, Any]]:
        if not auto:
            return []
        results: list[dict[str, Any]] = []
        try:
            root = auto.GetForegroundControl()
            if not root:
                return []

            def walk(ctrl: Any, depth: int) -> None:
                if depth > max_depth or len(results) >= max_elements:
                    return
                ctype = getattr(ctrl, "ControlTypeName", "")
                name = (getattr(ctrl, "Name", "") or "").strip()
                if ctype == "MenuItemControl" and name.lower() == "system":
                    return
                if ctype in INTERACTIVE_TYPES and name:
                    rect = getattr(ctrl, "BoundingRectangle", None)
                    bbox = None
                    if rect and rect.width() > 0 and rect.height() > 0:
                        bbox = [rect.left, rect.top, rect.right, rect.bottom]
                    if bbox is not None:
                        results.append(
                            {
                                "index": len(results),
                                "role": ctype.replace("Control", "").lower(),
                                "name": name[:80],
                                "bbox": bbox,
                                "_ctrl": ctrl,
                            }
                        )
                for child in ctrl.GetChildren():
                    if len(results) >= max_elements:
                        break
                    walk(child, depth + 1)

            walk(root, 0)
        except Exception:
            pass
        return results

    def read_visible_text(self, max_chars: int = 2000, max_depth: int = 18, max_nodes: int = 900) -> str:
        if not auto:
            return "UIA_UNAVAILABLE"
        chunks: list[str] = []
        seen: set[str] = set()
        total = 0
        visited = 0
        try:
            root = auto.GetForegroundControl()
            if not root:
                return ""
            for ctrl, _depth in auto.WalkControl(root, maxDepth=max_depth):
                visited += 1
                if visited > max_nodes:
                    break
                ctype = getattr(ctrl, "ControlTypeName", "")
                if ctype in ("TextControl", "DocumentControl", "ListItemControl", "EditControl", "HyperlinkControl"):
                    txt = (getattr(ctrl, "Name", "") or "").strip()
                    if txt and txt not in seen:
                        seen.add(txt)
                        chunks.append(txt)
                        total += len(txt) + 1
                        if total >= max_chars:
                            break
        except Exception as exc:
            return f"UIA_ERROR: {exc}"
        return "\n".join(chunks)

    def click_candidate(self, candidate: dict[str, Any]) -> str:
        ctrl = candidate.get("_ctrl")
        if ctrl is not None:
            try:
                ctrl.Click(simulateMove=False)
                return f"UIA clicked [{candidate.get('role')}] '{candidate.get('name')}'"
            except Exception as exc:
                return f"UIA click failed: {exc}"
        return "UIA candidate had no live handle."

    def _top_non_phoenix_windows(self) -> list[Any]:
        """Return visible top-level windows in Z-order, excluding Phoenix's own Island/Main App windows."""
        if not auto:
            return []
        wins: list[Any] = []
        try:
            root = auto.GetRootControl()
            for w in root.GetChildren():
                name = (getattr(w, "Name", "") or "").strip()
                if not name:
                    continue
                low = name.lower()
                if "phoenix" in low or low in ("program manager", "taskbar"):
                    continue
                rect = getattr(w, "BoundingRectangle", None)
                # Skip thin top-bar/notch overlays (like music dynamic islands at y < 40)
                if rect and rect.width() >= 240 and rect.height() >= 220:
                    wins.append(w)
        except Exception:
            pass
        return wins

    @staticmethod
    def _is_point_visible_in_window(win: Any, x: int, y: int) -> bool:
        """Return True iff (x, y) is actually exposed on screen for `win` (not occluded by another window)."""
        try:
            import ctypes
            from ctypes import wintypes

            win_hwnd = int(getattr(win, "NativeWindowHandle", 0) or 0)
            if not win_hwnd:
                return True
            user32 = ctypes.windll.user32
            pt = wintypes.POINT(int(x), int(y))
            hit_hwnd = int(user32.WindowFromPoint(pt) or 0)
            if not hit_hwnd:
                return False
            # Compare GA_ROOT (2) top-level window handles
            hit_root = int(user32.GetAncestor(hit_hwnd, 2) or hit_hwnd)
            win_root = int(user32.GetAncestor(win_hwnd, 2) or win_hwnd)
            return hit_root == win_root
        except Exception:
            return True

    def find_and_click_input_box(self, hint: str = "", max_depth: int = 20) -> Optional[str]:
        """Locate and click an editable textbox/input field that is actually visible (unoccluded) on screen."""
        if not auto:
            return None
        want = " ".join((hint or "").lower().split())
        generic = want in ("", "textbox", "text box", "input", "input box", "box", "field", "search box", "prompt")
        _INPUT_WORDS = ("ask", "follow-up", "follow up", "message", "reply", "search", "write", "type", "edit", "text", "prompt", "chat", "comment", "input")
        best_ctrl: Any = None
        best_score = -1.0
        best_label = ""
        try:
            for win in self._top_non_phoenix_windows()[:3]:
                visited = 0
                for ctrl, _depth in auto.WalkControl(win, maxDepth=max_depth):
                    visited += 1
                    if visited > 700:
                        break
                    ctype = getattr(ctrl, "ControlTypeName", "")
                    if ctype not in ("EditControl", "DocumentControl", "ComboBoxControl"):
                        continue
                    rect = getattr(ctrl, "BoundingRectangle", None)
                    # Skip titlebars, top-center notches, and tiny non-input controls
                    if not rect or rect.width() < 80 or rect.height() < 18 or rect.top < 55:
                        continue
                    cx = (rect.left + rect.right) // 2
                    cy = (rect.top + rect.bottom) // 2
                    # Never pick an input belonging to a background window occluded by the foreground app
                    if not self._is_point_visible_in_window(win, cx, cy):
                        continue
                    name = (getattr(ctrl, "Name", "") or "").strip()
                    low_name = name.lower()
                    has_input_word = any(k in low_name for k in _INPUT_WORDS)
                    # NEVER pick an unnamed DocumentControl (almost always a browser/WebView container, not an input box)
                    if ctype == "DocumentControl":
                        if not has_input_word or rect.height() > 420:
                            continue
                    score = 1.0
                    if ctype == "EditControl":
                        score += 2.5
                    if not generic and want and (want in low_name or low_name in want):
                        score += 5.0
                    if has_input_word:
                        score += 2.0
                    # Prefer boxes lower on screen (chat composers / prompt bars) on ties
                    score += min(1.0, rect.top / 2000.0)
                    if score > best_score:
                        best_score = score
                        best_ctrl = ctrl
                        best_label = name or ctype.replace("Control", "")
                if best_ctrl is not None:
                    break
            if best_ctrl is not None:
                try:
                    best_ctrl.Click(simulateMove=False)
                except Exception:
                    best_ctrl.SetFocus()
                rect = getattr(best_ctrl, "BoundingRectangle", None)
                pos = f" at ({(rect.left + rect.right)//2}, {(rect.top + rect.bottom)//2})" if rect else ""
                return f"UIA focused input '{best_label}'{pos}"
        except Exception:
            pass
        return None

    def find_and_click_element(self, target: str, max_depth: int = 18) -> Optional[str]:
        """Locate and click any visible (unoccluded) named button/link/tab/menu item on screen."""
        if not auto or not (target or "").strip():
            return None
        want = " ".join(target.lower().split())
        try:
            for win in self._top_non_phoenix_windows()[:4]:
                visited = 0
                for ctrl, _depth in auto.WalkControl(win, maxDepth=max_depth):
                    visited += 1
                    if visited > 700:
                        break
                    ctype = getattr(ctrl, "ControlTypeName", "")
                    if ctype not in INTERACTIVE_TYPES:
                        continue
                    rect = getattr(ctrl, "BoundingRectangle", None)
                    if rect and not self._is_point_visible_in_window(win, (rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2):
                        continue
                    name = (getattr(ctrl, "Name", "") or "").strip()
                    low = " ".join(name.lower().split())
                    if low and (want == low or want in low):
                        ctrl.Click(simulateMove=False)
                        return f"UIA clicked [{ctype.replace('Control', '').lower()}] '{name}'"
        except Exception:
            pass
        return None
