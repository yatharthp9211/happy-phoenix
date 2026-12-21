"""Deterministic WhatsApp Desktop Companion Driver for PHOENIX v2.

Handles the exact human-in-the-loop messaging flow:
  1. Launch / focus WhatsApp Desktop via scanned local AUMID (0 Start-Menu search).
  2. Open the sender's chat (Ctrl+F -> Unicode paste sender -> Down -> Enter).
  3. Read visible chat messages via Windows UIA (0 VRAM).
  4. Type/paste the drafted response into the message box (send=False for approval,
     or send=True for whitelisted TIER_1_FRIEND contacts).
  5. On Approve / Always Approve -> focus WhatsApp and press Enter (updating text
     first if the user edited it in Dynamic Island).
  6. On Deny -> clear the typed draft cleanly (Ctrl+A -> Backspace).
"""

from __future__ import annotations

import ctypes
import os
import time

from phoenix_v2.hands.skill_packs import SkillPackRegistry
from phoenix_v2.hands.uia_driver import UIADriver

try:
    import pyautogui  # type: ignore
    pyautogui.FAILSAFE = False  # Island is docked in bottom-right corner; Phoenix uses its own STOP button
except ImportError:
    pyautogui = None


def _set_clipboard_unicode(text: str) -> bool:
    """Copy arbitrary Unicode/emoji text to the Windows clipboard via Win32 API."""
    if os.name != "nt":
        return False
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p

    raw = (text + "\x00").encode("utf-16-le")
    if not user32.OpenClipboard(None):
        return False
    try:
        user32.EmptyClipboard()
        hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(raw))
        if not hmem:
            return False
        ptr = kernel32.GlobalLock(hmem)
        if not ptr:
            return False
        try:
            ctypes.memmove(ptr, raw, len(raw))
        finally:
            kernel32.GlobalUnlock(hmem)
        return bool(user32.SetClipboardData(CF_UNICODETEXT, hmem))
    finally:
        user32.CloseClipboard()


def _input_unicode(text: str) -> None:
    """Paste full Unicode/emoji text cleanly via Ctrl+V, falling back to pyautogui.write."""
    if pyautogui is None:
        return
    if _set_clipboard_unicode(text):
        time.sleep(0.05)
        pyautogui.hotkey("ctrl", "v")
        return
    pyautogui.write(text, interval=0.02)


class WhatsAppDriver:
    """Zero-VRAM deterministic WhatsApp Desktop automation helper."""

    def __init__(
        self,
        skill_packs: SkillPackRegistry,
        uia: UIADriver,
        dry_run: bool = False,
    ) -> None:
        self.skill_packs = skill_packs
        self.uia = uia
        self.dry_run = dry_run
        self.actions_log: list[str] = []
        self._prev_fg_hwnd: int = 0

    def _focus_whatsapp_window(self, timeout: float = 4.0) -> bool:
        """Bring WhatsApp Desktop window to the foreground cleanly without resize/AttachThreadInput hacks."""
        if os.name != "nt":
            return True
        user32 = ctypes.windll.user32
        deadline = time.time() + timeout
        while time.time() < deadline:
            found_hwnd = ctypes.c_void_p(0)
            found_cls = [""]

            @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            def _enum_cb(hwnd, _lparam):
                if not user32.IsWindowVisible(hwnd):
                    return True
                length = user32.GetWindowTextLengthW(hwnd)
                if length <= 0:
                    return True
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value.strip().lower()
                if title == "whatsapp" or title.startswith("whatsapp ") or title.endswith(" - whatsapp"):
                    cls = ctypes.create_unicode_buffer(128)
                    user32.GetClassNameW(hwnd, cls, 128)
                    found_hwnd.value = hwnd
                    found_cls[0] = cls.value
                    return False
                return True

            user32.EnumWindows(_enum_cb, 0)
            hwnd = found_hwnd.value
            if hwnd:
                fg = user32.GetForegroundWindow()
                if fg and fg != hwnd:
                    self._prev_fg_hwnd = int(fg)
                was_iconic = bool(user32.IsIconic(hwnd))
                if was_iconic:
                    user32.ShowWindow(hwnd, 9)  # SW_RESTORE only if truly minimized
                    time.sleep(0.25)
                user32.SetForegroundWindow(hwnd)
                time.sleep(0.2)
                ok = user32.GetForegroundWindow() == hwnd
                print(f"[WA] focus hwnd={hwnd} cls={found_cls[0]!r} was_iconic={was_iconic} ok={ok}")
                if ok:
                    return True
            time.sleep(0.25)
        print("[WA] focus timed out (no foreground WhatsApp window)")
        return False

    def _launch_whatsapp(self) -> str:
        res = self.skill_packs.dispatch("open whatsapp", {"dry_run": self.dry_run})
        if res.handled:
            return res.output
        return "[whatsapp_driver] WhatsApp app driver not found in local registry"

    def _is_whatsapp_foreground(self) -> bool:
        """Return True ONLY if the current Win32 foreground window is WhatsApp Desktop."""
        if os.name != "nt":
            return True
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return False
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return False
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip().lower()
            return title == "whatsapp" or title.startswith("whatsapp ") or title.endswith(" - whatsapp")
        except Exception:
            return False

    def _get_whatsapp_rect(self) -> Optional[tuple[int, int, int, int]]:
        """Return (left, top, right, bottom) of the foreground WhatsApp window, or None if another app is focused."""
        if os.name != "nt" or not self._is_whatsapp_foreground():
            return None
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return None
            class _RECT(ctypes.Structure):
                _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]
            rc = _RECT()
            if user32.GetWindowRect(hwnd, ctypes.byref(rc)):
                return (rc.left, rc.top, rc.right, rc.bottom)
        except Exception:
            pass
        return None

    def _is_search_box_focused(self) -> bool:
        """Fail-closed UIA check: returns True if the currently focused control looks like WhatsApp's search bar."""
        try:
            import uiautomation as auto  # type: ignore

            ctrl = auto.GetFocusedControl()
            if ctrl is None:
                return False
            name = (ctrl.Name or "").lower()
            aid = (ctrl.AutomationId or "").lower()
            combined = f"{name} {aid}"
            return ("search" in combined) and ("message" not in combined)
        except Exception:
            return False

    def _focus_search_box(self) -> bool:
        """Focus WhatsApp Desktop's 'Search or start a new chat' box reliably (WebView2-safe)."""
        try:
            import uiautomation as auto  # type: ignore

            fg = auto.GetForegroundControl()
            if fg is not None:
                for ctrl, _ in auto.WalkControl(fg, maxDepth=22):
                    if ctrl.ControlTypeName in ("EditControl", "DocumentControl", "TextControl"):
                        name = (ctrl.Name or "").lower()
                        aid = (ctrl.AutomationId or "").lower()
                        combined = f"{name} {aid}"
                        if "search" in combined and "message" not in combined:
                            try:
                                ctrl.Click(simulateMove=False)
                            except Exception:
                                ctrl.SetFocus()
                            time.sleep(0.15)
                            return True
        except Exception:
            pass
        # Official WhatsApp Web / WebView2 chat-search shortcut (Ctrl+Alt+/)
        if pyautogui is not None:
            pyautogui.hotkey("ctrl", "alt", "/")
            time.sleep(0.25)
            if self._is_search_box_focused():
                return True
            # Deterministic fallback: click WhatsApp's left-pane search pill directly
            rect = self._get_whatsapp_rect()
            if rect:
                left, top, right, bottom = rect
                w = right - left
                if w > 300:
                    sx = left + min(220, max(120, int(w * 0.24)))
                    sy = top + 135
                    pyautogui.click(sx, sy)
                    time.sleep(0.2)
            return True
        return False

    def _focus_message_input_uia(self) -> bool:
        """Attempt to focus WhatsApp's message compose box via deep UIA (WebView2 depth <= 22)."""
        try:
            import uiautomation as auto  # type: ignore

            fg = auto.GetForegroundControl()
            if fg is None:
                return False
            for ctrl, _ in auto.WalkControl(fg, maxDepth=22):
                if ctrl.ControlTypeName in ("EditControl", "DocumentControl"):
                    name = (ctrl.Name or "").lower()
                    if any(k in name for k in ("type a message", "write a message", "message", "reply")):
                        if "search" not in name:
                            try:
                                ctrl.Click(simulateMove=False)
                            except Exception:
                                ctrl.SetFocus()
                            time.sleep(0.15)
                            return True
            return False
        except Exception:
            return False

    def open_and_select_chat(self, sender: str) -> str:
        """Open WhatsApp Desktop and select `sender`'s chat."""
        clean_sender = (sender or "").strip()
        if self.dry_run:
            msg = f"[DRY_RUN] Opened WhatsApp and selected chat '{clean_sender}'"
            self.actions_log.append(f"open_chat:{clean_sender}")
            return msg

        if self._find_whatsapp_hwnd():
            launch_out = "WhatsApp already running"
        else:
            launch_out = self._launch_whatsapp()
        if pyautogui is None or not clean_sender:
            return launch_out

        if not self._focus_whatsapp_window(timeout=4.5):
            self.actions_log.append("aborted_whatsapp_not_focused")
            return "ABORTED: Could not focus WhatsApp Desktop window; refused to send keystrokes."
        self._ensure_chats_tab()
        time.sleep(0.35)
        if not self._focus_search_box():
            self.actions_log.append("aborted_search_box_not_found")
            return "ABORTED: Could not focus WhatsApp search bar; refused to send keystrokes."
        if not self._is_whatsapp_foreground():
            self.actions_log.append("aborted_whatsapp_lost_focus")
            return "ABORTED: WhatsApp lost focus before searching contact; refused to send keystrokes."
        pyautogui.hotkey("ctrl", "a")
        pyautogui.press("backspace")
        _input_unicode(clean_sender)
        time.sleep(0.85)
        pyautogui.press("down")
        time.sleep(0.15)
        pyautogui.press("enter")
        time.sleep(0.55)
        # Move focus explicitly into the chat compose box; if no chat opened yet, click the first search result row.
        if not self._focus_message_input_uia():
            rect = self._get_whatsapp_rect()
            if rect:
                left, top, right, bottom = rect
                w = right - left
                if w > 400 and (bottom - top) > 300:
                    # First search result card sits in the left pane below the All/Unread pills
                    pyautogui.click(left + min(220, max(120, int(w * 0.24))), top + 255)
                    time.sleep(0.45)
                    if not self._focus_message_input_uia():
                        pyautogui.click(left + int(w * 0.65), bottom - 42)
                        time.sleep(0.2)
        self.actions_log.append(f"open_chat:{clean_sender}")
        return f"Opened WhatsApp chat for '{clean_sender}'"

    def read_chat_context(self, max_chars: int = 1600) -> str:
        """Read recent visible chat text from WhatsApp Desktop via Windows UIA (0 VRAM)."""
        if self.dry_run:
            self.actions_log.append("read_chat")
            return "[DRY_RUN] Visible WhatsApp chat history"
        text = self.uia.read_visible_text(max_chars=max_chars)
        self.actions_log.append("read_chat")
        if text and text != "UIA_UNAVAILABLE":
            return text
        return ""

    def _click_unread_filter_uia(self) -> bool:
        """Click WhatsApp's 'Unread' filter pill via UIA so only unread chats are shown."""
        try:
            import uiautomation as auto  # type: ignore

            fg = auto.GetForegroundControl()
            if fg is None:
                return False
            for ctrl, _ in auto.WalkControl(fg, maxDepth=10):
                name = (ctrl.Name or "").strip().lower()
                ctype = ctrl.ControlTypeName
                if ctype in ("ButtonControl", "TabItemControl", "CheckBoxControl", "ListItemControl"):
                    if name == "unread" or name.startswith("unread "):
                        ctrl.Click(simulateMove=False)
                        return True
        except Exception:
            pass
        return False

    def _ensure_chats_tab(self) -> bool:
        """Click WhatsApp's 'Chats' rail button via UIA so Phoenix never operates inside Channels or Calls."""
        try:
            import uiautomation as auto  # type: ignore

            fg = auto.GetForegroundControl()
            if fg is None:
                return False
            for ctrl, _ in auto.WalkControl(fg, maxDepth=12):
                name = (ctrl.Name or "").strip().lower()
                if ctrl.ControlTypeName in ("ButtonControl", "TabItemControl", "ListItemControl"):
                    if name == "chats" or name.startswith("chats,") or name.startswith("chats "):
                        ctrl.Click(simulateMove=False)
                        time.sleep(0.18)
                        return True
        except Exception:
            pass
        return False

    def read_unread_chats(self, mirage_driver: Any = None, max_chars: int = 2000) -> str:
        """Focus WhatsApp, ensure Chats tab, clear stale search, click 'Unread' filter, and read BOTH UIA + Mirage OCR."""
        if self.dry_run:
            return "[DRY_RUN] WhatsApp unread chat list"
        if not self._find_whatsapp_hwnd():
            self._launch_whatsapp()
        if not self._focus_whatsapp_window(timeout=4.0):
            return ""
        time.sleep(0.35)
        self._ensure_chats_tab()
        # Clear any stale search text so WhatsApp displays the chat list instead of empty search results
        if pyautogui is not None and self._is_search_box_focused():
            pyautogui.hotkey("ctrl", "a")
            pyautogui.press("backspace")
            pyautogui.press("escape")
            time.sleep(0.25)

        clicked = self._click_unread_filter_uia()
        if not clicked and mirage_driver is not None:
            try:
                clicked = bool(mirage_driver.click_text("Unread"))
            except Exception:
                clicked = False
        time.sleep(0.5 if clicked else 0.25)

        parts: list[str] = []
        uia_txt = self.uia.read_visible_text(max_chars=1400, max_depth=18)
        if uia_txt and uia_txt != "UIA_UNAVAILABLE":
            parts.append("WhatsApp UIA:\n" + uia_txt)
        if mirage_driver is not None:
            try:
                reader = getattr(mirage_driver, "read_active_window_text", mirage_driver.read_screen_text)
                ocr_txt = reader(max_chars=1400)
                if ocr_txt:
                    parts.append("WhatsApp Window OCR:\n" + ocr_txt)
            except Exception:
                pass
        self.minimize_window()
        return "\n\n".join(parts)[: max(max_chars, 2600)]

    def _find_whatsapp_hwnd(self) -> int:
        """Return the Win32 HWND of a visible WhatsApp Desktop window, or 0 if not found."""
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
                title = buf.value.strip().lower()
                if title == "whatsapp" or title.startswith("whatsapp ") or title.endswith(" - whatsapp"):
                    found_hwnd.value = hwnd
                    return False
                return True

            user32.EnumWindows(_enum_cb, 0)
            return int(found_hwnd.value or 0)
        except Exception:
            return 0

    def minimize_window(self, delay: float = 0.35) -> str:
        """Return focus to the previous window without calling ShowWindow/SetWindowPos on WhatsApp."""
        if self.dry_run:
            self.actions_log.append("minimize_window")
            return "[DRY_RUN] Unfocused WhatsApp window"
        if delay > 0:
            time.sleep(delay)
        hwnd = self._find_whatsapp_hwnd()
        if not hwnd:
            return "WhatsApp window already hidden."
        try:
            user32 = ctypes.windll.user32
            target = self._prev_fg_hwnd
            if target and target != hwnd and user32.IsWindow(target) and user32.IsWindowVisible(target):
                ok = bool(user32.SetForegroundWindow(target))
                print(f"[WA] return focus to prev_hwnd={target} ok={ok}")
            else:
                shell_hwnd = user32.GetShellWindow()
                if shell_hwnd:
                    user32.SetForegroundWindow(shell_hwnd)
                print(f"[WA] return focus to shell={shell_hwnd}")
            self.actions_log.append("minimize_window")
            return "Unfocused WhatsApp window"
        except Exception as exc:
            print(f"[WA] unfocus error: {exc}")
            return f"Could not unfocus WhatsApp window: {exc}"

    def close_window(self, delay: float = 0.35) -> str:
        """Backward-compatible alias that minimizes WhatsApp so it never exits and keeps notifications live."""
        return self.minimize_window(delay=delay)

    def type_draft(self, text: str, send: bool = False) -> str:
        """Type reply into WhatsApp input box; press Enter when `send=True`, then minimize WhatsApp."""
        clean = " ".join((text or "").splitlines()).strip()
        if not clean:
            return "Empty draft; nothing typed."
        if self.dry_run:
            mode = "sent" if send else "typed_awaiting_approval"
            self.actions_log.append(f"{mode}:{clean}")
            self.minimize_window(delay=0)
            return f"[DRY_RUN] WhatsApp {mode}: {clean}"
        if pyautogui is None:
            return "PyAutoGUI unavailable; cannot type into WhatsApp."

        # Fail-closed: if WhatsApp lost focus while the LLM was drafting, re-focus it first; never type into another app.
        if not self._is_whatsapp_foreground():
            if not self._focus_whatsapp_window(timeout=2.5) or not self._is_whatsapp_foreground():
                self.actions_log.append("aborted_whatsapp_not_foreground")
                return "ABORTED: WhatsApp window is not in foreground; refused to type draft."
            time.sleep(0.2)

        # Always ensure WhatsApp's message compose box is focused before typing
        compose_focused = self._focus_message_input_uia()
        if not compose_focused:
            if self._is_search_box_focused():
                self.actions_log.append("aborted_search_focused")
                return "ABORTED: WhatsApp search box is still focused; refused to type draft."
            rect = self._get_whatsapp_rect()
            if rect:
                left, top, right, bottom = rect
                if (right - left) > 400 and (bottom - top) > 300:
                    pyautogui.click(left + int((right - left) * 0.65), bottom - 42)
                    time.sleep(0.15)
                    compose_focused = self._focus_message_input_uia()

        # Final foreground verification right before sending Ctrl+A / Backspace / Paste
        if not self._is_whatsapp_foreground():
            self.actions_log.append("aborted_whatsapp_lost_focus")
            return "ABORTED: WhatsApp lost focus right before typing; refused to send keystrokes."

        if compose_focused:
            pyautogui.hotkey("ctrl", "a")
            pyautogui.press("backspace")
        _input_unicode(clean)
        if send:
            time.sleep(0.1)
            pyautogui.press("enter")
            self.actions_log.append(f"sent:{clean}")
            self.minimize_window()
            return f"Typed & sent in WhatsApp: {clean}"
        self.actions_log.append(f"typed_awaiting_approval:{clean}")
        self.minimize_window()
        return f"Typed draft in WhatsApp (waiting for approval): {clean}"

    def confirm_and_send(
        self,
        sender: str,
        final_text: str,
        edited: bool = False,
        typed_in_app: bool = True,
    ) -> str:
        """Focus WhatsApp, send the approved (or edited) draft, and minimize WhatsApp."""
        clean = " ".join((final_text or "").splitlines()).strip()
        if not typed_in_app:
            open_out = self.open_and_select_chat(sender)
            if isinstance(open_out, str) and open_out.startswith("ABORTED:"):
                return open_out
            return self.type_draft(clean, send=True)

        if self.dry_run:
            self.actions_log.append(f"confirm_send:{sender}:{clean}")
            self.minimize_window(delay=0)
            return f"[DRY_RUN] Confirmed & sent WhatsApp reply to '{sender}': {clean}"

        self._launch_whatsapp()
        if pyautogui is None:
            return "PyAutoGUI unavailable; cannot send in WhatsApp."

        if not self._focus_whatsapp_window(timeout=3.5):
            return "ABORTED: Could not focus WhatsApp Desktop window before sending."
        self._focus_message_input_uia()
        if edited and clean:
            pyautogui.hotkey("ctrl", "a")
            pyautogui.press("backspace")
            _input_unicode(clean)
            time.sleep(0.1)
        pyautogui.press("enter")
        self.actions_log.append(f"confirm_send:{sender}:{clean}")
        self.minimize_window()
        return f"Sent approved WhatsApp reply to '{sender}'"

    def clear_draft(self) -> str:
        """Clear the typed draft in WhatsApp when user clicks Deny, then minimize WhatsApp."""
        if self.dry_run:
            self.actions_log.append("clear_draft")
            self.minimize_window(delay=0)
            return "[DRY_RUN] Cleared WhatsApp draft"
        self._launch_whatsapp()
        if pyautogui is None:
            return "PyAutoGUI unavailable."
        if not self._focus_whatsapp_window(timeout=3.5):
            return "ABORTED: Could not focus WhatsApp Desktop window before clearing draft."
        pyautogui.hotkey("ctrl", "a")
        pyautogui.press("backspace")
        self.actions_log.append("clear_draft")
        self.minimize_window()
        return "Cleared WhatsApp draft after Deny"
