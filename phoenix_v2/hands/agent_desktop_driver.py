"""Headless-First Windows PC Control Driver powered by Vercel Labs `agent-desktop`.

Wraps the native Rust `agent-desktop` CLI (zero LLM, 0 GB VRAM, Apache-2.0) to give
Phoenix v2:
  - Headless Windows UI Automation (`AutoSetFocus` disabled by default: no cursor
    hijacking or focus stealing; automatic `--headed` fallback only when an action
    returns `POLICY_DENIED` with `foreground_effect: true`).
  - Snapshot-qualified element refs (`@<snapshot_id>:eN`) with live re-identification
    and verified postconditions (`delivered_verified` / `delivered_unverified`).
  - Dedicated per-integrity-level `AGENT_DESKTOP_HOME` under `phoenix_v2/data/` so
    elevated (Admin) and non-elevated runs never collide with Windows UIPI `PERM_DENIED`.
  - Clean fallback compatibility with `JuliaRouter.select_ui_element()`, `UIADriver`,
    and `MirageDriver` (for pixel-only / canvas apps with no UIA tree).
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Optional

from phoenix_v2.config import DATA_DIR, ROOT_DIR


def _is_windows_admin() -> bool:
    if os.name != "nt":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _default_state_home() -> Path:
    suffix = "agent_desktop_home_admin" if _is_windows_admin() else "agent_desktop_home"
    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            return Path(local_app) / "phoenix_v2" / suffix
    return Path.home() / ".phoenix_v2" / suffix


class AgentDesktopDriver:
    """Zero-VRAM headless-first Windows UIA driver backed by `agent-desktop`."""

    def __init__(
        self,
        binary: Optional[str] = None,
        state_home: Optional[Path] = None,
        dry_run: bool = False,
    ) -> None:
        self.dry_run = dry_run
        self._binary = binary or self._locate_binary()
        self.state_home = state_home or _default_state_home()
        self.last_snapshot_id: Optional[str] = None
        self.last_refs: list[dict[str, Any]] = []
        self.actions_log: list[str] = []

    @staticmethod
    def _locate_binary() -> Optional[str]:
        # Prefer the native Rust executable directly over .cmd shims so timeouts never orphan child pipes on Windows.
        tools_dir = ROOT_DIR / "tools" / "agent-desktop"
        native_cands = [
            tools_dir / "node_modules" / "agent-desktop" / "bin" / "agent-desktop-win32-x64.exe",
            tools_dir / "agent-desktop.exe",
        ]
        for cand in native_cands:
            if cand.exists():
                return str(cand)
        for name in ("agent-desktop.exe", "agent-desktop", "agent-desktop.cmd"):
            found = shutil.which(name)
            if found:
                return found
        for cand in (
            tools_dir / "agent-desktop.cmd",
            tools_dir / "node_modules" / ".bin" / "agent-desktop.cmd",
        ):
            if cand.exists():
                return str(cand)
        if os.name == "nt":
            appdata = os.environ.get("APPDATA", "")
            if appdata:
                for cand in (
                    Path(appdata) / "npm" / "node_modules" / "agent-desktop" / "bin" / "agent-desktop-win32-x64.exe",
                    Path(appdata) / "npm" / "agent-desktop.exe",
                    Path(appdata) / "npm" / "agent-desktop.cmd",
                ):
                    if cand.exists():
                        return str(cand)
        return None

    @property
    def available(self) -> bool:
        if not self._binary:
            self._binary = self._locate_binary()
        return bool(self._binary)

    @property
    def binary_path(self) -> Optional[str]:
        return self._binary

    def _build_env(self) -> dict[str, str]:
        env = dict(os.environ)
        try:
            self.state_home.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        env["AGENT_DESKTOP_HOME"] = str(self.state_home)
        return env

    def _run(
        self,
        args: list[str],
        *,
        timeout: float = 15.0,
        headed: bool = False,
        stdin_text: Optional[str] = None,
    ) -> dict[str, Any]:
        """Run one `agent-desktop` CLI command and parse its single JSON envelope."""
        if self.dry_run:
            self.actions_log.append(" ".join(args))
            return {"ok": True, "command": args[0] if args else "", "data": {"dry_run": True}}
        if not self.available or not self._binary:
            return {"ok": False, "error": {"code": "NOT_INSTALLED", "message": "agent-desktop CLI is not installed"}}

        cmd = [self._binary]
        if headed:
            cmd.append("--headed")
        cmd.extend(args)

        creationflags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
        is_batch_shim = os.name == "nt" and str(self._binary).lower().endswith((".cmd", ".bat"))
        proc: Optional[subprocess.Popen[str]] = None
        try:
            if is_batch_shim:
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=self._build_env(),
                    creationflags=creationflags,
                )
                stdout_s, stderr_s = proc.communicate(input=stdin_text, timeout=timeout)
                rc = proc.returncode
            else:
                res = subprocess.run(
                    cmd,
                    input=stdin_text,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout,
                    env=self._build_env(),
                    creationflags=creationflags,
                )
                stdout_s, stderr_s, rc = res.stdout, res.stderr, res.returncode
            raw_out = (stdout_s or "").strip()
            if not raw_out:
                err_txt = (stderr_s or "").strip() or f"exit code {rc}"
                return {"ok": False, "error": {"code": "EMPTY_OUTPUT", "message": err_txt}}
            # Handle any leading notice lines before the JSON envelope
            json_start = raw_out.find("{")
            if json_start > 0:
                raw_out = raw_out[json_start:]
            parsed = json.loads(raw_out)
            if isinstance(parsed, dict):
                return parsed
            return {"ok": False, "error": {"code": "INVALID_JSON", "message": raw_out[:200]}}
        except subprocess.TimeoutExpired:
            if proc is not None:
                try:
                    if os.name == "nt":
                        subprocess.run(
                            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            timeout=3.0,
                            creationflags=creationflags,
                        )
                except Exception:
                    pass
                try:
                    proc.kill()
                except Exception:
                    pass
                try:
                    proc.communicate(timeout=1.0)
                except Exception:
                    pass
            self._debug_log(f"TIMEOUT cmd={args[:3]} timeout={timeout}s")
            return {"ok": False, "error": {"code": "TIMEOUT", "message": f"agent-desktop timed out after {timeout}s"}}
        except Exception as exc:
            return {"ok": False, "error": {"code": "EXEC_ERROR", "message": str(exc)}}

    # --- Tree & Ref Utilities ---

    @staticmethod
    def flatten_refs(tree: Any) -> list[dict[str, Any]]:
        """Extract all ref-bearing elements from an `agent-desktop` snapshot tree."""
        refs: list[dict[str, Any]] = []

        def _first_descendant_name(node: Any) -> str:
            if not isinstance(node, dict):
                return ""
            for ch in node.get("children") or []:
                if not isinstance(ch, dict):
                    continue
                nm = str(ch.get("name") or "").strip()
                if nm:
                    return nm
                sub = _first_descendant_name(ch)
                if sub:
                    return sub
            return ""

        def _walk(node: Any) -> None:
            if not isinstance(node, dict):
                return
            ref_id = node.get("ref_id")
            if ref_id:
                nm = str(node.get("name") or "").strip()
                if not nm:
                    nm = _first_descendant_name(node)
                refs.append(
                    {
                        "ref_id": str(ref_id),
                        "role": str(node.get("role") or ""),
                        "name": nm,
                        "value": str(node.get("value") or ""),
                        "description": str(node.get("description") or ""),
                        "available_actions": list(node.get("available_actions") or []),
                        "states": list(node.get("states") or []),
                    }
                )
            for child in node.get("children") or []:
                _walk(child)

        _walk(tree)
        return refs

    @staticmethod
    def _needs_headed_retry(resp: dict[str, Any]) -> bool:
        if resp.get("ok"):
            return False
        err = resp.get("error") or {}
        code = str(err.get("code") or "").upper()
        details = err.get("details") or {}
        return code == "POLICY_DENIED" and (
            bool(details.get("foreground_effect")) or "headed" in str(err.get("message") or "").lower()
        )

    @staticmethod
    def _delivery_status(resp: dict[str, Any]) -> str:
        data = resp.get("data") or {}
        disp = data.get("disposition") or {}
        return str(disp.get("delivery") or ("ok" if resp.get("ok") else "failed"))

    # --- Low-Level Commands ---

    def status(self) -> dict[str, Any]:
        return self._run(["status"], timeout=8.0)

    def list_windows(self) -> list[dict[str, Any]]:
        res = self._run(["list-windows"], timeout=8.0)
        if not res.get("ok"):
            return []
        data = res.get("data") or {}
        wins = data.get("windows") if isinstance(data, dict) else data
        return list(wins) if isinstance(wins, list) else []

    def snapshot(
        self,
        *,
        app: Optional[str] = None,
        window_id: Optional[str] = None,
        skeleton: bool = False,
        root_ref: Optional[str] = None,
        interactive_only: bool = True,
        compact: bool = True,
        max_depth: Optional[int] = None,
        since: Optional[str] = None,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        args = ["snapshot"]
        if app:
            args.extend(["--app", app])
        if window_id:
            args.extend(["--window-id", str(window_id)])
        if skeleton:
            args.append("--skeleton")
        if root_ref:
            args.extend(["--root", root_ref])
        if interactive_only:
            args.append("-i")
        if compact:
            args.append("--compact")
        if max_depth is not None:
            args.extend(["--max-depth", str(int(max_depth))])
        if since:
            args.extend(["--since", since])

        res = self._run(args, timeout=timeout)
        if res.get("ok"):
            data = res.get("data") or {}
            sid = data.get("snapshot_id")
            if sid:
                self.last_snapshot_id = str(sid)
            tree = data.get("tree")
            if tree is not None:
                self.last_refs = self.flatten_refs(tree)
        return res

    def find_elements(
        self,
        *,
        role: Optional[str] = None,
        name: Optional[str] = None,
        window_id: Optional[str] = None,
        visible_only: bool = True,
        limit: int = 30,
        timeout_ms: int = 4000,
    ) -> list[dict[str, Any]]:
        """Run `agent-desktop find` across full tree depth (bypasses snapshot's --max-depth 10 cap)."""
        args = ["find"]
        if window_id:
            args.extend(["--window-id", str(window_id)])
        if role:
            args.extend(["--role", role])
        if name:
            args.extend(["--name", name])
        if visible_only:
            args.extend(["--state", "offscreen=false"])
        args.extend(["--limit", str(limit), "--timeout-ms", str(timeout_ms)])
        res = self._run(args, timeout=max(6.0, timeout_ms / 1000.0 + 2.0))
        if not res.get("ok"):
            return []
        data = res.get("data") or {}
        raw_items = data.get("matches") or data.get("elements") or data.get("refs") or data.get("items") or (data if isinstance(data, list) else [])
        if not isinstance(raw_items, list):
            return []
        out: list[dict[str, Any]] = []
        for it in raw_items:
            if not isinstance(it, dict):
                continue
            rid = it.get("ref_id") or it.get("ref")
            if not rid:
                continue
            out.append(
                {
                    "ref_id": str(rid),
                    "role": str(it.get("role") or role or ""),
                    "name": str(it.get("name") or it.get("title") or "").strip(),
                    "value": str(it.get("value") or ""),
                    "description": str(it.get("description") or ""),
                    "available_actions": list(it.get("available_actions") or []),
                    "states": list(it.get("states") or []),
                }
            )
        return out

    def click_ref(
        self,
        ref_id: str,
        *,
        headed: bool = False,
        wait_for: Optional[str] = None,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        args = ["click", ref_id]
        if wait_for:
            args.extend(["--wait-for", wait_for])
        res = self._run(args, headed=headed, timeout=timeout)
        if not headed and self._needs_headed_retry(res):
            res = self._run(args, headed=True, timeout=timeout)
        self.actions_log.append(f"click:{ref_id}:{self._delivery_status(res)}")
        return res

    def set_value(self, ref_id: str, value: str, *, headed: bool = False) -> dict[str, Any]:
        args = ["set-value", ref_id, "--stdin"]
        res = self._run(args, headed=headed, stdin_text=value)
        if not headed and self._needs_headed_retry(res):
            res = self._run(args, headed=True, stdin_text=value)
        self.actions_log.append(f"set_value:{ref_id}:{self._delivery_status(res)}")
        return res

    def type_ref(self, ref_id: str, text: str, *, headed: bool = False) -> dict[str, Any]:
        args = ["type", ref_id, "--stdin"]
        res = self._run(args, headed=headed, stdin_text=text)
        if not headed and self._needs_headed_retry(res):
            res = self._run(args, headed=True, stdin_text=text)
        self.actions_log.append(f"type:{ref_id}:{self._delivery_status(res)}")
        return res

    def press_keys(
        self,
        keys: str,
        *,
        app: Optional[str] = None,
        window_id: Optional[str] = None,
        headed: bool = True,
    ) -> dict[str, Any]:
        args = ["press", keys]
        if app:
            args.extend(["--app", app])
        if window_id:
            args.extend(["--window-id", str(window_id)])
        res = self._run(args, headed=headed)
        self.actions_log.append(f"press:{keys}:{self._delivery_status(res)}")
        return res

    def launch_app(self, target: str, *, cdp_port: Optional[int] = None) -> dict[str, Any]:
        args = ["launch", target]
        if cdp_port is not None:
            args.extend(["--cdp", str(cdp_port)])
        res = self._run(args, timeout=20.0)
        self.actions_log.append(f"launch:{target}:{res.get('ok')}")
        return res

    def close_app(self, app: str) -> dict[str, Any]:
        res = self._run(["close-app", app], timeout=10.0)
        self.actions_log.append(f"close_app:{app}:{res.get('ok')}")
        return res

    # --- High-Level Smart Helpers for Phoenix ---

    @staticmethod
    def _extract_ordinal_and_role(target_name: str, ordinal: int = 0, element_type: str = "") -> tuple[int, str]:
        """Resolve (1-based ordinal, UI role noun) from structured args or plain tokens (zero regex)."""
        valid_nouns = ("link", "result", "video", "button", "tab", "item", "heading", "input", "box")
        el = (element_type or "").strip().lower()
        if ordinal > 0 and el in valid_nouns:
            return (ordinal, el)
        ordinal_map = {
            "1st": 1, "first": 1, "2nd": 2, "second": 2, "3rd": 3, "third": 3,
            "4th": 4, "fourth": 4, "5th": 5, "fifth": 5, "6th": 6, "sixth": 6,
            "7th": 7, "seventh": 7, "8th": 8, "eighth": 8, "9th": 9, "ninth": 9,
            "10th": 10, "tenth": 10,
        }
        words = [w.strip("'\".,!?:;()") for w in (target_name or "").lower().split()]
        idx_found = ordinal if ordinal > 0 else 0
        noun_found = el if el in valid_nouns else ""
        for w in words:
            if not idx_found and w in ordinal_map:
                idx_found = ordinal_map[w]
            elif not noun_found and w in valid_nouns:
                noun_found = w
        return (idx_found, noun_found) if (idx_found > 0 and noun_found) else (0, "")

    @staticmethod
    def _pick_best_ref(
        target_name: str,
        refs: list[dict[str, Any]],
        *,
        ordinal: int = 0,
        element_type: str = "",
        editable_only: bool = False,
        julia: Any = None,
    ) -> Optional[dict[str, Any]]:
        if not refs:
            return None
        # Exclude Win32 non-client title-bar "[menuitem] System" (Alt+Space window icon menu)
        # so "click System" hits the real app navigation item (e.g. Windows Settings -> System).
        pool = [
            r for r in refs
            if not (r.get("role", "").strip().lower() == "menuitem" and r.get("name", "").strip().lower() == "system")
        ] or refs
        if editable_only:
            ed = [
                r for r in refs
                if any(k in r.get("role", "").lower() for k in ("edit", "text", "input", "combo", "search"))
                or any(a in ("SetValue", "TypeText") for a in r.get("available_actions", []))
            ]
            if ed:
                pool = ed

        t_low = " ".join((target_name or "").lower().split()).strip()
        idx_1based, noun = AgentDesktopDriver._extract_ordinal_and_role(t_low, ordinal=ordinal, element_type=element_type)
        if not t_low and not (idx_1based > 0 and noun):
            return pool[0] if editable_only and pool else None

        # 0. Structured / ordinal role-based selection (zero regex)
        if idx_1based > 0 and noun:
            if noun in ("link", "result", "video"):
                role_hits = [r for r in pool if "link" in r.get("role", "").lower()]
                chrome_nav = {
                    "skip to main content", "accessibility help", "accessibility feedback",
                    "google", "google home", "sign in", "gmail", "images", "videos",
                    "shopping", "news", "all", "more", "tools", "settings", "ai mode",
                    "short videos", "forums", "web", "books", "flights", "finance",
                    "maps", "about", "privacy", "terms", "help", "send feedback",
                    "search settings", "dark theme", "change to english",
                    "show more", "read more", "learn more",
                }
                chrome_substrings = (
                    "accessibility",
                    "skip to ",
                    "send feedback",
                    "search settings",
                    "sign in",
                    "dark theme",
                    "privacy policy",
                    "terms of service",
                )
                heading_chrome = {
                    "search results", "ai overview", "people also ask", "accessibility links",
                    "page navigation", "footer links", "search modes", "web results",
                    "videos", "related searches", "complementary results", "images",
                }
                def _is_offscreen(r: dict[str, Any]) -> bool:
                    st = [str(x).lower() for x in (r.get("states") or [])]
                    return any(k in st for k in ("offscreen", "invisible", "hidden"))

                def _is_chrome_link(r: dict[str, Any]) -> bool:
                    if _is_offscreen(r):
                        return True
                    nm = " ".join(str(r.get("name", "")).lower().split()).strip()
                    if not nm or nm in chrome_nav or nm in heading_chrome:
                        return True
                    return any(sub in nm for sub in chrome_substrings)

                non_chrome_hits = [r for r in role_hits if not _is_chrome_link(r)]
                content_hits = [r for r in non_chrome_hits if len(r.get("name", "").strip()) >= 12]
                heading_hits = [
                    r for r in pool
                    if "heading" in r.get("role", "").lower()
                    and len(r.get("name", "").strip()) >= 12
                    and not _is_chrome_link(r)
                ]
                if len(content_hits) >= idx_1based:
                    ordered = content_hits
                elif len(heading_hits) >= idx_1based:
                    ordered = heading_hits
                else:
                    ordered = non_chrome_hits
            elif noun == "button":
                ordered = [r for r in pool if "button" in r.get("role", "").lower()]
            elif noun == "tab":
                ordered = [
                    r for r in pool
                    if "tab" in r.get("role", "").lower() and "table" not in r.get("role", "").lower()
                ]
            elif noun == "heading":
                ordered = [r for r in pool if "heading" in r.get("role", "").lower()]
            elif noun in ("input", "box"):
                ordered = [
                    r for r in pool
                    if any(k in r.get("role", "").lower() for k in ("edit", "text", "input", "search", "combo"))
                ]
            else:
                ordered = [
                    r for r in pool
                    if any(k in r.get("role", "").lower() for k in ("item", "link"))
                ]
            if 1 <= idx_1based <= len(ordered):
                return ordered[idx_1based - 1]
            return None

        digit_aliases = {
            "0": "zero", "zero": "0",
            "1": "one", "one": "1",
            "2": "two", "two": "2",
            "3": "three", "three": "3",
            "4": "four", "four": "4",
            "5": "five", "five": "5",
            "6": "six", "six": "6",
            "7": "seven", "seven": "7",
            "8": "eight", "eight": "8",
            "9": "nine", "nine": "9",
        }
        t_forms = {t_low}
        if t_low in digit_aliases:
            t_forms.add(digit_aliases[t_low])

        def _is_visible_ref(r: dict[str, Any]) -> bool:
            st = [str(x).lower() for x in (r.get("states") or [])]
            return not any(k in st for k in ("offscreen", "invisible", "hidden"))

        def _word_tokens(s: str) -> list[str]:
            buf: list[str] = []
            cur: list[str] = []
            for ch in (s or "").lower():
                if ch.isalnum():
                    cur.append(ch)
                elif cur:
                    buf.append("".join(cur))
                    cur = []
            if cur:
                buf.append("".join(cur))
            return buf

        # 1. Exact name match (prefer visible elements over offscreen ones)
        exact_hits = [r for r in pool if r.get("name", "").strip().lower() in t_forms]
        if exact_hits:
            vis_exact = [r for r in exact_hits if _is_visible_ref(r)]
            return vis_exact[0] if vis_exact else exact_hits[0]

        # 1b. Universal toggle/switch matching (e.g. "on", "off", "on off button", "toggle switch")
        t_words = _word_tokens(t_low)
        _TOGGLE_WORDS = {"on", "off", "toggle", "switch"}
        if t_words and any(w in _TOGGLE_WORDS for w in t_words) and all(
            w in (_TOGGLE_WORDS | {"the", "button", "press", "click", "turn", "it"}) for w in t_words
        ):
            toggle_roles = ("switch", "toggle", "checkbox")
            toggle_hits = [
                r for r in pool
                if any(tr in r.get("role", "").strip().lower() for tr in toggle_roles)
                or r.get("value", "").strip().lower() in ("on", "off")
            ]
            vis_toggles = [r for r in toggle_hits if _is_visible_ref(r)]
            toggles = vis_toggles or toggle_hits
            if toggles:
                # If user specifically asked for "on" or "off", prefer a switch currently in that state/value
                for want_state in ("on", "off"):
                    if want_state in t_words and not ("on" in t_words and "off" in t_words):
                        state_hits = [
                            r for r in toggles
                            if want_state == r.get("value", "").strip().lower()
                            or want_state in _word_tokens(r.get("name", ""))
                            or (want_state == "on" and "checked" in [str(x).lower() for x in (r.get("states") or [])])
                        ]
                        if state_hits:
                            return state_hits[0]
                return toggles[0]

        # 1c. Whole-word match first; only allow raw substring match for >= 4-char targets
        # (prevents short words like "on" from matching inside "Personalization")
        word_hits = [
            r for r in pool
            if any(tf in _word_tokens(r.get("name", "")) for tf in t_forms if len(tf) >= 2)
        ]
        vis_word = [r for r in word_hits if _is_visible_ref(r)]
        if vis_word:
            word_hits = vis_word
        if len(word_hits) == 1:
            return word_hits[0]

        sub_hits = word_hits or [
            r for r in pool
            if any(tf in r.get("name", "").strip().lower() for tf in t_forms if len(tf) >= 4)
        ]
        vis_sub = [r for r in sub_hits if _is_visible_ref(r)]
        if vis_sub:
            sub_hits = vis_sub
        if len(sub_hits) == 1:
            return sub_hits[0]

        # 2. Julia-1 Mind2Web semantic element picker (0 VRAM CPU)
        if julia is not None and hasattr(julia, "select_ui_element"):
            cand_pool = sub_hits[:20] if sub_hits else pool[:20]
            idx, score = julia.select_ui_element(target_name, cand_pool)
            if idx is not None and score >= 0.45 and 0 <= idx < len(cand_pool):
                return cand_pool[idx]

        # 3. Token overlap fallback (zero regex)
        t_tokens = set(t_words)
        best: Optional[dict[str, Any]] = None
        best_score = 0.0
        for r in pool:
            label = f"{r.get('name', '')} {r.get('description', '')} {r.get('role', '')}".lower()
            r_tokens = set(_word_tokens(label))
            if not t_tokens or not r_tokens:
                continue
            overlap = len(t_tokens & r_tokens) / max(1, len(t_tokens))
            if overlap > best_score:
                best_score = overlap
                best = r
        return best if best_score >= 0.5 else (sub_hits[0] if sub_hits else None)

    @staticmethod
    def _get_top_visible_non_phoenix_window() -> tuple[Optional[int], str]:
        """Return (pid, title) of the topmost visible non-Phoenix application window in Windows Z-order."""
        try:
            import ctypes
            import os as _os

            if _os.name != "nt":
                return (None, "")
            user32 = ctypes.windll.user32
            found_pid = ctypes.c_ulong(0)
            found_title: list[str] = []
            skip_titles = (
                "program manager",
                "windows input experience",
                "microsoft text input application",
                "settings",  # only skipped if cloaked; handled via rect/cloak check below
            )
            dwmapi = getattr(ctypes.windll, "dwmapi", None)

            @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            def _cb(hwnd, _lp):
                if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                    return True
                # Skip topmost overlays (Dynamic Islands, media pills, FPS HUDs) and tool/transparent/noactivate windows
                ex_style = user32.GetWindowLongW(hwnd, -20)  # GWL_EXSTYLE
                if ex_style & (0x00000008 | 0x00000020 | 0x00000080 | 0x08000000):
                    return True
                # Skip DWM-cloaked UWP windows (hidden on another desktop or suspended)
                if dwmapi is not None:
                    cloaked = ctypes.c_int(0)
                    if dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0:
                        if cloaked.value != 0:
                            return True
                ln = user32.GetWindowTextLengthW(hwnd)
                if ln <= 0:
                    return True
                buf = ctypes.create_unicode_buffer(ln + 1)
                user32.GetWindowTextW(hwnd, buf, ln + 1)
                title = buf.value.strip()
                t_low = title.lower()
                if not title or "phoenix" in t_low or t_low in skip_titles[:3]:
                    return True
                rect = (ctypes.c_long * 4)()
                if not user32.GetWindowRect(hwnd, rect):
                    return True
                w, h = rect[2] - rect[0], rect[3] - rect[1]
                if w < 300 or h < 200:
                    return True
                pid = ctypes.c_ulong(0)
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                found_pid.value = pid.value
                found_title.append(title)
                return False

            user32.EnumWindows(_cb, 0)
            if found_title:
                return (int(found_pid.value) or None, found_title[0])
        except Exception:
            pass
        return (None, "")

    def find_and_click(
        self,
        target_name: str,
        *,
        ordinal: int = 0,
        element_type: str = "",
        app: Optional[str] = None,
        app_hint: Optional[str] = None,
        julia: Any = None,
    ) -> Optional[str]:
        """Snapshot the active/target window, pick the best `@snap:eN` ref, and click headlessly."""
        if self.dry_run:
            self.actions_log.append(f"find_and_click:{target_name}")
            return f"[DRY_RUN][agent-desktop] Clicked '{target_name}'"
        if not self.available:
            return None

        chosen: Optional[dict[str, Any]] = None
        hint_low = (app_hint or "").strip().lower()
        ord_idx, ord_noun = self._extract_ordinal_and_role(target_name, ordinal=ordinal, element_type=element_type)

        # If we just launched a specific app (e.g., Calculator), target its window first
        if hint_low and app is None:
            for attempt in range(2):
                for win in self.list_windows():
                    meta = f"{win.get('title', '')} {win.get('name', '')} {win.get('app', '')}".lower()
                    wid = win.get("id") or win.get("window_id")
                    if not wid or "phoenix" in meta:
                        continue
                    if hint_low in meta:
                        alt = self.snapshot(window_id=str(wid), interactive_only=True, compact=True)
                        if alt.get("ok") and self.last_refs:
                            chosen = self._pick_best_ref(target_name, self.last_refs, ordinal=ord_idx, element_type=ord_noun, julia=julia)
                            if chosen is not None:
                                break
                if chosen is not None or attempt == 1:
                    break
                time.sleep(0.7)

        if chosen is None:
            snap = self.snapshot(app=app, interactive_only=True, compact=True)
            snap_data = snap.get("data") if isinstance(snap.get("data"), dict) else {}
            snap_app = str(snap_data.get("app", "")).lower()
            snap_root = str((snap_data.get("tree") or {}).get("name", "")).lower() if isinstance(snap_data.get("tree"), dict) else ""
            is_self_phoenix = (app is None) and ("phoenix" in snap_app or "phoenix" in snap_root)
            if snap.get("ok") and self.last_refs and not is_self_phoenix:
                chosen = self._pick_best_ref(target_name, self.last_refs, ordinal=ord_idx, element_type=ord_noun, julia=julia)

        # If the focused window was Phoenix itself (or didn't contain target), prefer the exact
        # topmost visible non-Phoenix window in Windows Z-order so we never click hidden background apps.
        if chosen is None and app is None:
            windows = self.list_windows()
            top_pid, top_title = self._get_top_visible_non_phoenix_window()
            ordered_wins: list[dict[str, Any]] = []
            if top_pid or top_title:
                top_low = top_title.lower()
                # Title match FIRST so multi-window Chrome PIDs never mix Gemini/other tabs with the visible window
                title_matches = [
                    w for w in windows
                    if top_low and (w_t := str(w.get("title") or w.get("name") or "").lower())
                    and (top_low in w_t or w_t in top_low)
                ]
                if title_matches:
                    ordered_wins.extend(title_matches)
                elif top_pid:
                    ordered_wins.extend(
                        w for w in windows
                        if (w_pid := (w.get("pid") or w.get("process_id"))) and int(w_pid) == top_pid
                    )
            # Stay strictly on the visible top window behind Phoenix (never click hidden background apps like Spotify)
            if not ordered_wins:
                browser_wins = [
                    w for w in windows
                    if any(b in f"{w.get('title', '')} {w.get('app', '')}".lower() for b in ("chrome", "edge", "brave", "firefox", "google"))
                    and "phoenix" not in f"{w.get('title', '')} {w.get('app', '')}".lower()
                ]
                ordered_wins = browser_wins[:1] if browser_wins else windows[:1]

            for win in ordered_wins:
                meta = f"{win.get('title', '')} {win.get('name', '')} {win.get('app', '')}".lower()
                wid = win.get("id") or win.get("window_id")
                if not wid or "phoenix" in meta:
                    continue
                # For ordinal link/result/tab/button clicks, use `agent-desktop find` first so deep Chrome DOM
                # links (nested 14-22 levels deep, beyond snapshot's default --max-depth 10) are found cleanly.
                if ord_idx > 0 and ord_noun:
                    find_role = "link" if ord_noun in ("link", "result", "video") else ord_noun
                    found_refs = self.find_elements(role=find_role, window_id=str(wid), visible_only=True, limit=35)
                    if found_refs:
                        self.last_refs = found_refs
                        chosen = self._pick_best_ref(target_name, found_refs, ordinal=ord_idx, element_type=ord_noun, julia=julia)
                        if chosen is not None:
                            break
                alt = self.snapshot(
                    window_id=str(wid),
                    interactive_only=True,
                    compact=True,
                    max_depth=24,
                    timeout=6.0,
                )
                if alt.get("ok") and self.last_refs:
                    chosen = self._pick_best_ref(target_name, self.last_refs, ordinal=ord_idx, element_type=ord_noun, julia=julia)
                    if chosen is not None:
                        break
            if not chosen:
                sample_links = [
                    f"{r.get('role','')}:{r.get('name','')[:35]}"
                    for r in self.last_refs
                    if "link" in r.get("role", "").lower() or "heading" in r.get("role", "").lower()
                ][:8]
                self._debug_log(
                    f"MISS target={target_name!r} top_z=({top_pid}, {top_title!r}) "
                    f"wins_total={len(windows)} matched_wins={len(ordered_wins)} "
                    f"refs={len(self.last_refs)} sample={sample_links}"
                )

        if not chosen:
            return None
        res = self.click_ref(chosen["ref_id"])
        if not res.get("ok"):
            res = self.click_ref(chosen["ref_id"], headed=True)
        if not res.get("ok"):
            self._debug_log(
                f"CLICK_FAIL target={target_name!r} ref={chosen.get('ref_id')} "
                f"name={chosen.get('name','')[:40]!r} err={res.get('error')}"
            )
            return None
        delivery = self._delivery_status(res)
        label = chosen.get("name") or chosen["ref_id"]
        return f"Clicked '{label}' via agent-desktop ({chosen['ref_id']}, {delivery})."

    def _debug_log(self, msg: str) -> None:
        if self.dry_run:
            return
        try:
            log_dir = Path(__file__).resolve().parents[1] / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            ts = time.strftime("%H:%M:%S")
            with (log_dir / "agent_desktop_debug.log").open("a", encoding="utf-8") as f:
                f.write(f"[{ts}] {msg}\n")
        except Exception:
            pass

    def find_and_type(
        self,
        target_name: str,
        text: str,
        *,
        press_enter: bool = False,
        app: Optional[str] = None,
        julia: Any = None,
    ) -> Optional[str]:
        """Snapshot interactive controls, locate the input box ref, set/type text, and optionally press Enter."""
        if self.dry_run:
            self.actions_log.append(f"find_and_type:{target_name}:{text[:30]}")
            return f"[DRY_RUN][agent-desktop] Typed '{text}' into '{target_name}'"
        if not self.available:
            return None

        snap = self.snapshot(app=app, interactive_only=True, compact=True)
        if not snap.get("ok") or not self.last_refs:
            return None
        chosen = self._pick_best_ref(target_name, self.last_refs, editable_only=True, julia=julia)
        if not chosen:
            return None

        ref_id = chosen["ref_id"]
        # Prefer semantic, idempotent set-value; fall back to type
        res = self.set_value(ref_id, text)
        if not res.get("ok"):
            res = self.type_ref(ref_id, text)
        if not res.get("ok"):
            return None
        if press_enter:
            self.press_keys("enter", app=app, headed=True)
        label = chosen.get("name") or ref_id
        return f"Entered text into '{label}' via agent-desktop ({ref_id}, {self._delivery_status(res)})."

    def read_screen_summary(self, *, app: Optional[str] = None, max_items: int = 25) -> str:
        """Return a compact, token-lean list of visible interactive controls with `@snap:eN` refs."""
        if self.dry_run:
            return "[DRY_RUN] agent-desktop snapshot summary"
        if not self.available:
            return ""
        snap = self.snapshot(app=app, interactive_only=True, compact=True)
        if not snap.get("ok") or not self.last_refs:
            return ""
        lines = []
        for r in self.last_refs[:max_items]:
            name = r.get("name") or r.get("description") or r.get("value") or "(unnamed)"
            lines.append(f"- [{r.get('role', 'ctrl')}] {name[:60]} ({r['ref_id']})")
        return "\n".join(lines)
