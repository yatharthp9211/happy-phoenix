"""Gemini 1-on-1 QA & Collaboration Driver for PHOENIX v2 (Zero-VRAM).

Enables Phoenix to hold a bounded, user-interruptible 1-on-1 conversation with
Gemini (in the open native browser/PWA Gemini window or a Playwright tab):
  - `send_message(text)`: focuses Gemini's prompt box and sends text.
  - `take_and_upload_screenshot(caption, include_phoenix)`: captures a full
    desktop screenshot into `phoenix_v2/data/screenshots/`, copies it to the
    Windows clipboard (`CF_DIB`) and pastes via `Ctrl+V` (or Playwright file
    input) into Gemini, then submits.
  - `read_latest_reply()`: reads Gemini's latest response via Playwright DOM
    or Windows UIA accessibility tree.
  - `wait_for_new_reply(...)`: polls until Gemini finishes streaming a new
    reply (stable across consecutive polls) while honoring `stop_check`.
  - `run_qa_loop(orchestrator, ...)`: runs a bounded QA session where Gemini's
    replies become Phoenix's next prompts/actions and Phoenix reports results
    and screenshots back to Gemini until `STOP_QA`, `max_turns`, or user STOP.
"""

from __future__ import annotations

import ctypes
import io
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from phoenix_v2.config import DATA_DIR
from phoenix_v2.hands.browser_driver import BrowserDriver
from phoenix_v2.hands.uia_driver import UIADriver

try:
    import pyautogui  # type: ignore
    pyautogui.FAILSAFE = False
except ImportError:
    pyautogui = None


_STOP_TOKENS = ("stop_qa", "qa_done", "end_qa", "stop testing")
_SCREENSHOT_HINTS = ("screenshot", "screen shot", "show me your screen", "send a pic of the screen", "upload screen")


def _copy_image_to_clipboard(image_path: Path) -> bool:
    """Copy a PNG/BMP image file to the Windows clipboard as CF_DIB (zero extra deps)."""
    if os.name != "nt" or not image_path.exists():
        return False
    try:
        from PIL import Image  # type: ignore

        with Image.open(image_path) as img:
            rgb = img.convert("RGB")
            buf = io.BytesIO()
            rgb.save(buf, "BMP")
            dib_bytes = buf.getvalue()[14:]  # Strip 14-byte BMP file header -> CF_DIB

        CF_DIB = 8
        GMEM_MOVEABLE = 0x0002
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
        kernel32.GlobalAlloc.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
        user32.SetClipboardData.restype = ctypes.c_void_p

        if not user32.OpenClipboard(0):
            return False
        try:
            user32.EmptyClipboard()
            hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(dib_bytes))
            if not hmem:
                return False
            ptr = kernel32.GlobalLock(hmem)
            if not ptr:
                return False
            try:
                ctypes.memmove(ptr, dib_bytes, len(dib_bytes))
            finally:
                kernel32.GlobalUnlock(hmem)
            return bool(user32.SetClipboardData(CF_DIB, hmem))
        finally:
            user32.CloseClipboard()
    except Exception:
        return False


def _capture_screenshot(include_phoenix: bool = True) -> Optional[Path]:
    """Capture desktop screenshot into phoenix_v2/data/screenshots/."""
    try:
        import mss  # type: ignore
        from PIL import Image  # type: ignore

        out_dir = DATA_DIR / "screenshots"
        out_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = out_dir / f"gemini_qa_{ts}.png"

        if include_phoenix:
            with mss.mss() as sct:
                mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
                shot = sct.grab(mon)
                Image.frombytes("RGB", shot.size, shot.rgb).save(out_path)
            return out_path

        from phoenix_v2.daemon.windows_sense import _hidden_phoenix_windows
        with _hidden_phoenix_windows():
            with mss.mss() as sct:
                mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
                shot = sct.grab(mon)
                Image.frombytes("RGB", shot.size, shot.rgb).save(out_path)
        return out_path
    except Exception:
        return None


class GeminiDriver:
    """Zero-VRAM 1-on-1 chat & QA driver for interacting with Gemini."""

    def __init__(
        self,
        browser: Optional[BrowserDriver] = None,
        uia: Optional[UIADriver] = None,
        dry_run: bool = False,
    ) -> None:
        self.browser = browser
        self.uia = uia
        self.dry_run = dry_run
        self.actions_log: list[str] = []

    # --- Window & Playwright Helpers ---

    def _playwright_on_gemini(self) -> bool:
        if self.browser is None or not getattr(self.browser, "available", False):
            return False
        if not getattr(self.browser, "has_active_page", False):
            return False
        try:
            url = str(self.browser.run_on_page(lambda p: p.url or "", ensure_started=False, timeout=5.0))
            return "gemini.google.com" in url.lower()
        except Exception:
            return False

    @staticmethod
    def _is_gemini_app_window(title: str, class_name: str = "") -> bool:
        """True only for real Gemini web/PWA windows—never File Explorer, terminals, IDEs, or search tabs."""
        t = " ".join((title or "").strip().lower().split())
        cls = (class_name or "").strip().lower()
        if not t or "gemini" not in t:
            return False
        blocked_classes = (
            "cabinetwclass",
            "explorewclass",
            "consolewindowclass",
            "cascadia_hosting_window_class",
            "virtualconsoleclass",
        )
        if cls in blocked_classes:
            return False
        blocked_terms = (
            "gemini_live_bot",
            "file explorer",
            "powershell",
            "command prompt",
            "windows terminal",
            "visual studio code",
            "vscode",
            "phoenix",
            "google search",
            " - search",
            "bing",
            "python projects",
        )
        if any(b in t for b in blocked_terms):
            return False
        return t == "gemini" or t.startswith(("gemini -", "gemini —", "google gemini")) or t.endswith(" - gemini")

    def _find_gemini_hwnd(self) -> int:
        if os.name != "nt":
            return 0
        try:
            user32 = ctypes.windll.user32
            found_hwnd = ctypes.c_void_p(0)

            @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            def _enum_cb(hwnd, _lparam):
                if not user32.IsWindowVisible(hwnd):
                    return True
                length = user32.GetWindowTextLengthW(hwnd)
                if length <= 0:
                    return True
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                cls_buf = ctypes.create_unicode_buffer(128)
                user32.GetClassNameW(hwnd, cls_buf, 128)
                if self._is_gemini_app_window(buf.value, cls_buf.value):
                    found_hwnd.value = hwnd
                    return False
                return True

            user32.EnumWindows(_enum_cb, 0)
            return int(found_hwnd.value or 0)
        except Exception:
            return 0

    def is_gemini_visible(self) -> bool:
        if self.dry_run:
            return False
        return self._playwright_on_gemini() or bool(self._find_gemini_hwnd())

    def _focus_gemini_window(self) -> bool:
        if os.name != "nt":
            return True
        hwnd = self._find_gemini_hwnd()
        if not hwnd:
            return False
        try:
            user32 = ctypes.windll.user32
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 9)
                time.sleep(0.2)
            user32.SetForegroundWindow(hwnd)
            time.sleep(0.18)
            return user32.GetForegroundWindow() == hwnd
        except Exception:
            return False

    def _focus_composer_native(self) -> bool:
        """Focus Gemini's prompt input box via UIA, falling back to bottom-center composer area."""
        hwnd = self._find_gemini_hwnd()
        if not hwnd:
            return False
        if self.uia is not None and getattr(self.uia, "available", False):
            try:
                import uiautomation as auto  # type: ignore

                win = auto.ControlFromHandle(hwnd)
                if win:
                    wrect = win.BoundingRectangle
                    best_box = None
                    best_y = -1
                    queue = [win]
                    visited = 0
                    while queue and visited < 350:
                        ctrl = queue.pop(0)
                        visited += 1
                        try:
                            ctype = ctrl.ControlTypeName
                            name = (ctrl.Name or "").strip().lower()
                            if ctype == "EditControl":
                                rect = ctrl.BoundingRectangle
                                h = (rect.bottom - rect.top) if rect else 0
                                w = (rect.right - rect.left) if rect else 0
                                if rect and w > 80 and 14 < h < 260:
                                    cy = (rect.top + rect.bottom) // 2
                                    if any(k in name for k in ("prompt", "ask", "follow-up", "message", "enter")):
                                        best_box = ((rect.left + rect.right) // 2, cy)
                                        break
                                    if cy > best_y and cy > (wrect.top + int((wrect.bottom - wrect.top) * 0.55)):
                                        best_y = cy
                                        best_box = ((rect.left + rect.right) // 2, cy)
                            for child in ctrl.GetChildren():
                                queue.append(child)
                        except Exception:
                            continue
                    if best_box and pyautogui is not None:
                        pyautogui.click(best_box[0], best_box[1])
                        time.sleep(0.12)
                        return True
            except Exception:
                pass
        # Clean geometric fallback inside Gemini window bounds (above the bottom toolbar row)
        if os.name == "nt" and pyautogui is not None:
            try:
                class _RECT(ctypes.Structure):
                    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]
                r = _RECT()
                ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(r))
                if r.right > r.left + 200 and r.bottom > r.top + 200:
                    cx = (r.left + r.right) // 2
                    cy = r.bottom - 140
                    pyautogui.click(cx, cy)
                    time.sleep(0.12)
                    return True
            except Exception:
                pass
        return False

    # --- Core Actions ---

    def send_message(self, text: str) -> str:
        """Send a text message into the active Gemini chat."""
        clean = " ".join((text or "").split()).strip()
        if not clean:
            return "Please provide a message to send to Gemini."
        self.actions_log.append(f"send:{clean[:60]}")
        if self.dry_run:
            return f"[DRY_RUN] Sent to Gemini: \"{clean}\""

        if self._playwright_on_gemini():
            def _do(page: Any) -> str:
                box = page.query_selector("div.ql-editor[contenteditable='true'], rich-textarea div[contenteditable='true'], textarea")
                if not box:
                    return "Could not locate Gemini's prompt box in Playwright."
                box.click()
                page.keyboard.type(clean, delay=8)
                page.keyboard.press("Enter")
                return f"Sent to Gemini: \"{clean}\""

            return str(self.browser.run_on_page(_do, ensure_started=False))

        if not self._focus_gemini_window():
            return "No open Gemini window found. Open Gemini in your browser first."
        self._focus_composer_native()
        try:
            from phoenix_v2.hands.whatsapp_driver import _input_unicode
            _input_unicode(clean)
        except Exception:
            if pyautogui is not None:
                pyautogui.write(clean, interval=0.015)
        time.sleep(0.12)
        if pyautogui is not None:
            pyautogui.press("enter")
        return f"Sent to Gemini: \"{clean}\""

    def take_and_upload_screenshot(self, caption: str = "", include_phoenix: bool = True) -> str:
        """Capture a desktop screenshot and upload/paste it into the active Gemini chat."""
        self.actions_log.append(f"screenshot:{caption[:40]}")
        if self.dry_run:
            return f"[DRY_RUN] Captured screenshot and uploaded to Gemini ({caption or 'no caption'})"

        img_path = _capture_screenshot(include_phoenix=include_phoenix)
        if img_path is None:
            return "Failed to capture desktop screenshot."

        if self._playwright_on_gemini():
            def _do(page: Any) -> str:
                f_in = page.query_selector("input[type='file']")
                if f_in:
                    f_in.set_input_files(str(img_path))
                    time.sleep(1.2)
                if caption:
                    box = page.query_selector("div.ql-editor[contenteditable='true'], rich-textarea div[contenteditable='true'], textarea")
                    if box:
                        box.click()
                        page.keyboard.type(caption, delay=8)
                page.keyboard.press("Enter")
                return f"Uploaded screenshot ({img_path.name}) to Gemini."

            return str(self.browser.run_on_page(_do, ensure_started=False))

        if not self._focus_gemini_window():
            return f"Saved screenshot to {img_path}, but no open Gemini window was found to upload it."
        self._focus_composer_native()
        if not _copy_image_to_clipboard(img_path):
            return f"Saved screenshot to {img_path}, but failed to copy image to clipboard."
        if pyautogui is not None:
            time.sleep(0.1)
            pyautogui.hotkey("ctrl", "v")
            time.sleep(1.4)  # Wait for Gemini to attach the pasted image thumbnail
            if caption.strip():
                try:
                    from phoenix_v2.hands.whatsapp_driver import _input_unicode
                    _input_unicode(caption.strip())
                except Exception:
                    pyautogui.write(caption.strip(), interval=0.015)
                time.sleep(0.15)
            pyautogui.press("enter")
        return f"Uploaded screenshot ({img_path.name}) to Gemini."

    def read_latest_reply(self) -> str:
        """Read Gemini's most recent visible reply from Playwright DOM or native window UIA."""
        self.actions_log.append("read_latest_reply")
        if self.dry_run:
            return "[DRY_RUN] Latest Gemini reply"

        if self._playwright_on_gemini():
            try:
                txt = self.browser.run_on_page(
                    lambda p: p.evaluate(
                        """() => {
                            const nodes = Array.from(document.querySelectorAll(
                                'model-response .markdown, .model-response-text, [data-message-author-role="model"]'
                            ));
                            if (!nodes.length) return '';
                            return (nodes[nodes.length - 1].innerText || '').trim();
                        }"""
                    ),
                    ensure_started=False,
                    timeout=8.0,
                )
                return str(txt or "").strip()
            except Exception:
                return ""

        hwnd = self._find_gemini_hwnd()
        if not hwnd or self.uia is None or not getattr(self.uia, "available", False):
            return ""
        try:
            import uiautomation as auto  # type: ignore

            win = auto.ControlFromHandle(hwnd)
            if not win:
                return ""
            wrect = win.BoundingRectangle
            min_x = wrect.left + int((wrect.right - wrect.left) * 0.16)
            max_y = wrect.bottom - 125
            chunks: list[tuple[int, str]] = []
            queue = [win]
            visited = 0
            while queue and visited < 500:
                ctrl = queue.pop(0)
                visited += 1
                try:
                    ctype = ctrl.ControlTypeName
                    if ctype in ("TextControl", "DocumentControl"):
                        txt = " ".join((ctrl.Name or "").split()).strip()
                        if len(txt) >= 6:
                            rect = ctrl.BoundingRectangle
                            if rect and rect.left >= min_x and rect.bottom <= max_y and rect.top >= wrect.top + 60:
                                chunks.append((rect.top, txt))
                    for child in ctrl.GetChildren():
                        queue.append(child)
                except Exception:
                    continue
            if not chunks:
                return ""
            chunks.sort(key=lambda item: item[0])
            # Take the bottom-most block of text (latest response paragraphs)
            tail = [t for _, t in chunks[-8:]]
            return "\n".join(tail).strip()
        except Exception:
            return ""

    def wait_for_new_reply(
        self,
        previous_reply: str,
        timeout: float = 90.0,
        poll_interval: float = 1.5,
        stop_check: Optional[Callable[[], bool]] = None,
    ) -> str:
        """Wait for Gemini to produce and finish streaming a new reply."""
        deadline = time.time() + max(5.0, float(timeout))
        last_seen = ""
        stable_hits = 0
        prev_norm = (previous_reply or "").strip()
        while time.time() < deadline:
            if stop_check is not None and stop_check():
                return ""
            current = self.read_latest_reply().strip()
            if current and current != prev_norm:
                if current == last_seen:
                    stable_hits += 1
                    if stable_hits >= 2:
                        return current
                else:
                    last_seen = current
                    stable_hits = 0
            time.sleep(poll_interval)
        return last_seen

    def run_qa_loop(
        self,
        orchestrator: Any,
        initial_message: str = "",
        max_turns: int = 8,
        poll_timeout: float = 90.0,
        stop_check: Optional[Callable[[], bool]] = None,
    ) -> str:
        """Run a bounded 1-on-1 QA conversation loop between Phoenix and Gemini.

        Each reply from Gemini is treated as Phoenix's next test prompt (or
        screenshot request), executed by `orchestrator.handle_user_turn()`, and
        reported back to Gemini until `STOP_QA`, `max_turns`, or user abort.
        """
        turns_cap = max(1, min(20, int(max_turns)))
        self.actions_log.append(f"qa_loop:start:max={turns_cap}")
        if self.dry_run:
            return f"[DRY_RUN] Completed Gemini 1-on-1 QA loop (max_turns={turns_cap})."

        if not self.is_gemini_visible():
            return "No open Gemini window found. Open Gemini in your browser, then start the 1-on-1 QA session."

        opening = (initial_message or "").strip() or (
            "Hi Gemini! Phoenix v2 is live and ready for 1-on-1 QA testing. "
            "Send me a command to test or ask for a screenshot; reply STOP_QA when finished."
        )
        prev_reply = self.read_latest_reply()
        self.send_message(opening)

        completed = 0
        for turn in range(1, turns_cap + 1):
            if stop_check is not None and stop_check():
                return f"Stopped Gemini QA loop after {completed} turn(s) (user aborted)."
            reply = self.wait_for_new_reply(prev_reply, timeout=poll_timeout, stop_check=stop_check)
            if not reply:
                return f"Gemini QA loop ended after {completed} turn(s) (no new reply before timeout)."
            prev_reply = reply
            low = reply.lower()
            if any(tok in low for tok in _STOP_TOKENS):
                return f"Gemini QA loop completed cleanly after {completed} turn(s) (STOP_QA received)."

            wants_shot = any(h in low for h in _SCREENSHOT_HINTS)
            has_other_action = any(
                sep in low for sep in (" then ", " and then ", " and send ", " and take ", " and upload ", " and show ")
            )
            prompt_for_phoenix = reply.strip()[:500]
            result_text = ""
            if (not wants_shot) or has_other_action:
                try:
                    result_text = str(orchestrator.handle_user_turn(prompt_for_phoenix, _from_gemini_qa=True))
                except TypeError:
                    result_text = str(orchestrator.handle_user_turn(prompt_for_phoenix))
                except Exception as exc:
                    result_text = f"Phoenix error: {exc}"

            if wants_shot:
                cap = f"[Phoenix QA Turn {turn}] {result_text[:300]}".strip() if result_text else f"[Phoenix QA Turn {turn}] Current screen attached."
                self.take_and_upload_screenshot(caption=cap, include_phoenix=True)
            else:
                self.send_message(f"[Phoenix QA Turn {turn}] {result_text[:600]}")

            completed += 1

        return f"Gemini QA loop finished ({completed}/{turns_cap} turns completed)."

    def execute_action(self, action: str, message: str = "", orchestrator: Any = None, stop_check: Optional[Callable[[], bool]] = None) -> str:
        act = " ".join((action or "").lower().split()).strip().replace(" ", "_")
        if act in ("screenshot", "upload_screenshot", "send_screenshot"):
            return self.take_and_upload_screenshot(caption=message)
        if act in ("read", "read_reply", "read_latest"):
            rep = self.read_latest_reply()
            return rep if rep else "Could not read a reply from the Gemini window."
        if act in ("send", "message", "say", "reply"):
            return self.send_message(message)
        if act in ("start_loop", "loop", "qa", "chat", "talk", "convo"):
            if orchestrator is None:
                return self.send_message(message or "Hi Gemini! Phoenix v2 is connected.")
            return self.run_qa_loop(orchestrator, initial_message=message, stop_check=stop_check)
        return self.send_message(message or action)
