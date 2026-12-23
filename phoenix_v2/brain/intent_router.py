"""Zero-Regex Turn Intent Router powered by Cactus Needle 3 (CPU, ~180ms, 0 VRAM).

Replaces brittle regex matching in main.py for notification checks, read-only
unread WhatsApp checks, and named-contact WhatsApp drafting.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from typing import Any, Optional

from phoenix_v2.config import configure_cactus_env

try:
    import cactus  # type: ignore
except ImportError:
    cactus = None


_FAST_KEYWORDS = (
    "notif",
    "whatsapp",
    "whatsaap",
    "whtsapp",
    "unread",
    "pending msg",
    "pending message",
    "texted me",
    "messaged me",
    "gemini",
    "youtube",
    " yt ",
    "yt ",
    "skip ad",
    "captions",
    "subtitles",
    "theater",
    "fullscreen",
    "rewind",
    "fast forward",
    "playback speed",
    "watch later",
    "subscriptions",
    "send ",
    "text ",
    "message ",
    "reply ",
    "replu ",
    "respond ",
    "dm ",
    "ask ",
    "tell ",
    "ping ",
    "volume",
    "brightness",
    "bright",
    "dim",
    "mute",
    "unmute",
    "louder",
    "quieter",
    "battery",
    "bluetooth",
    "lock pc",
    "lock screen",
    "screenshot",
    "now playing",
    "screen",
    "screeen",
    "textbox",
    "text box",
    "input box",
    "click ",
    "tap ",
    "press ",
    "type ",
    "write ",
    "ctrl",
    "alt+",
    "alt +",
    "win+",
    "win +",
    "shortcut",
    "hotkey",
)


@dataclass
class TurnIntent:
    kind: str  # check_notifications | check_unread_whatsapp | send_whatsapp_message | launch_whatsapp_app | search_youtube | control_system | screen_click | screen_type
    contact: str = ""
    message: str = ""
    query: str = ""
    action: str = ""
    value: int = -1
    confidence: float = 1.0


class TurnIntentRouter:
    """Zero-regex Cactus Needle 3 classifier for messaging & notification intents."""

    def __init__(self, dry_run: bool = False, min_confidence: float = 0.10) -> None:
        self.dry_run = dry_run
        self.min_confidence = min_confidence
        self._lock = threading.Lock()
        self._agent: Any = None
        self._init_failed = False

    def _ensure_agent(self) -> Any:
        if self.dry_run or self._init_failed or cactus is None:
            return None
        if self._agent is not None:
            return self._agent
        with self._lock:
            if self._agent is not None:
                return self._agent
            try:
                configure_cactus_env()

                @cactus.tool
                def check_notifications() -> str:
                    """Check or list Windows notifications, or answer if you can see notifications."""
                    return "check_notifications"

                @cactus.tool
                def check_unread_whatsapp() -> str:
                    """Check, read, or show unread WhatsApp messages or see who messaged on WhatsApp."""
                    return "check_unread_whatsapp"

                @cactus.tool
                def send_whatsapp_message(contact: str, message: str = "") -> str:
                    """Open a named person's WhatsApp chat or message, text, ask, tell, or ping a specific named contact."""
                    return f"send_whatsapp_message:{contact}:{message}"

                @cactus.tool
                def launch_whatsapp_app() -> str:
                    """Only open or launch the WhatsApp app itself with no contact and no unread check."""
                    return "launch_whatsapp_app"

                @cactus.tool
                def youtube_control(action: str = "play", query: str = "", value: str = "") -> str:
                    """Control YouTube: play or search a video/song, pause, resume, next, previous, seek_forward, seek_backward, set_speed, fullscreen, theater, captions, mute, skip_ad, like, subscribe, now_playing, or open home/subscriptions/history/watch_later/shorts."""
                    return f"youtube_control:{action}:{query}:{value}"

                @cactus.tool
                def control_volume(action: str, value: int = -1) -> str:
                    """Change speaker volume or mute/unmute audio or mic. action: set_volume, volume_up, volume_down, mute, unmute, toggle_mute, toggle_mic_mute; value: 0-100."""
                    return f"control_volume:{action}:{value}"

                @cactus.tool
                def control_brightness(action: str, value: int = -1) -> str:
                    """Change laptop screen brightness (brighter, dimmer, increase, decrease, or set percentage). action: set_brightness, brightness_up, brightness_down; value: 0-100."""
                    return f"control_brightness:{action}:{value}"

                @cactus.tool
                def system_utility(action: str) -> str:
                    """Check laptop battery percentage, lock the PC screen, take a screenshot, or check now playing music. action: battery_status, lock_pc, screenshot, now_playing."""
                    return f"system_utility:{action}"

                @cactus.tool
                def click_on_screen(target: str, element_type: str = "", ordinal: int = 0) -> str:
                    """Click, tap, or press any visible button, link, result, tab, icon label, or text on screen. Put ONLY the visible label in target (e.g. 'sdd-riper', not the full sentence). Set element_type (link, result, tab, button, video, heading) and 1-based ordinal (1, 2, 3...) when the user asks for an Nth item like '2nd link' or '1st tab'."""
                    return f"click_on_screen:{target}:{element_type}:{ordinal}"

                @cactus.tool
                def type_on_screen(target: str = "", text: str = "", press_enter: bool = False) -> str:
                    """See the screen, focus a visible textbox or input field anywhere on screen, and type or write text into it."""
                    return f"type_on_screen:{target}:{text}:{press_enter}"

                @cactus.tool
                def read_screen_and_answer(question: str = "") -> str:
                    """Read, inspect, summarize, solve, or answer a question about content currently visible on the user's screen (e.g. 'what is on my screen', 'tell me the answer of the question on my screen', 'explain this error on screen'). Do NOT use for Windows notifications or unread chat messages."""
                    return f"read_screen_and_answer:{question}"

                @cactus.tool
                def gemini_chat(action: str = "start_loop", message: str = "") -> str:
                    """Talk to Gemini in a 1-on-1 chat/QA session, send a message to Gemini, take and upload a screenshot to Gemini, or read Gemini's latest reply. action: start_loop, send, screenshot, read."""
                    return f"gemini_chat:{action}:{message}"

                self._agent = cactus.Cactus(
                    tools=[
                        check_notifications,
                        check_unread_whatsapp,
                        send_whatsapp_message,
                        launch_whatsapp_app,
                        youtube_control,
                        control_volume,
                        control_brightness,
                        system_utility,
                        click_on_screen,
                        type_on_screen,
                        read_screen_and_answer,
                        gemini_chat,
                    ]
                )
                return self._agent
            except Exception:
                self._init_failed = True
                return None

    @staticmethod
    def _extract_hotkey_combo(raw_str: str) -> str:
        """Zero-regex keyboard shortcut normalizer (e.g. 'press win + ctrl + s' -> 'win+ctrl+s')."""
        s = " ".join((raw_str or "").lower().split()).strip()
        has_press_pfx = False
        for pfx in ("press ", "hit ", "hotkey ", "shortcut ", "keyboard shortcut "):
            if s.startswith(pfx):
                s = s[len(pfx):].strip()
                has_press_pfx = True
                break
        if "+" in s:
            parts = [p.strip() for p in s.split("+") if p.strip()]
            _MODS = {"win", "windows", "ctrl", "control", "alt", "shift", "cmd", "super"}
            if len(parts) >= 2 and any(p in _MODS for p in parts) and all(len(p) <= 10 for p in parts):
                norm = ["win" if p in ("windows", "super", "cmd") else ("ctrl" if p == "control" else p) for p in parts]
                return "+".join(norm)
        _SINGLE_KEYS = {"enter", "return", "esc", "escape", "tab", "backspace", "delete", "pageup", "pagedown", "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12"}
        if has_press_pfx and s in _SINGLE_KEYS:
            return "esc" if s == "escape" else ("enter" if s == "return" else s)
        return ""

    def classify(self, text: str, youtube_active: bool = False) -> Optional[TurnIntent]:
        """Classify messaging/notification/YouTube/system turn intents without regex."""
        raw = " ".join((text or "").split()).strip()
        if not raw:
            return None
        low = raw.lower()
        # Zero-latency keyboard shortcut check (keeps Needle 3 tool list lean)
        hk = self._extract_hotkey_combo(raw)
        if hk:
            return TurnIntent(kind="press_hotkey", query=hk, confidence=0.98)
        # Zero-latency RAM trim trigger ("free up ram", "clear ram", "optimize memory")
        _RAM_PHRASES = (
            "free up ram", "free ram", "clear ram", "trim ram", "optimize ram", "clean ram",
            "free up memory", "free memory", "clear memory", "optimize memory",
        )
        if any(p in low for p in _RAM_PHRASES):
            return TurnIntent(kind="control_system", action="trim_ram", value=-1, confidence=0.98)
        # Compound multi-step commands (e.g. "play X on youtube, then open notepad and type Y")
        # must go to the multi-step planner instead of stopping after a single fast-path action.
        _COMPOUND_MARKERS = (
            ", then ",
            " then open ",
            " then click ",
            " then type ",
            " then play ",
            " then search ",
            " then calculate ",
            " and open ",
            " and calculate ",
            " after that ",
        )
        if any(m in low for m in _COMPOUND_MARKERS):
            return None
        # 0.001ms keyword gate so normal chat/coding/app prompts pay zero Needle latency
        _YT_CONTEXT_KEYWORDS = (
            "search ", "play ", "find ", "watch ", "pause", "resume", "unpause",
            "next", "previous", "prev", "speed", "like", "subscribe", "shorts", "history",
        )
        if not any(k in low for k in _FAST_KEYWORDS) and not (
            youtube_active and any(k in low for k in _YT_CONTEXT_KEYWORDS)
        ):
            return None

        agent = self._ensure_agent()
        if agent is None:
            return None

        try:
            with self._lock:
                if hasattr(agent, "reset"):
                    agent.reset()
                res = agent.complete(raw)
                calls = res.get("function_calls") or []
                suppressed = res.get("suppressed_calls") or []
                conf = float(res.get("confidence", 0.0) or 0.0)
                validation = res.get("validation") or {}
                if not calls and suppressed and not validation.get("negation"):
                    s_call = suppressed[0]
                    s_name = str(s_call.get("name") or "")
                    if s_name == "send_whatsapp_message" and low.startswith(("ask ", "tell ", "ping ", "text ", "message ", "dm ", "send ")):
                        calls = [s_call]
                        conf = max(conf, self.min_confidence)
                    elif s_name in ("click_on_screen", "type_on_screen"):
                        calls = [s_call]
                        conf = max(conf, self.min_confidence)
                    elif s_name in ("check_notifications", "read_screen_and_answer") and "notif" in low:
                        calls = [s_call]
                        conf = max(conf, self.min_confidence)
                    elif s_name == "read_screen_and_answer" and ("screen" in low or "screeen" in low):
                        calls = [s_call]
                        conf = max(conf, self.min_confidence)
                    elif s_name in ("youtube_control", "search_youtube") and (
                        youtube_active or "youtube" in low or " yt" in low or low.startswith("yt ")
                    ):
                        calls = [s_call]
                        conf = max(conf, self.min_confidence)
                    elif s_name == "gemini_chat" and "gemini" in low:
                        calls = [s_call]
                        conf = max(conf, self.min_confidence)
        except Exception:
            return None

        if not calls or conf < self.min_confidence:
            return None

        call = calls[0]
        name = str(call.get("name") or "")
        args = call.get("arguments") or {}
        if not isinstance(args, dict):
            args = {}

        if name == "launch_whatsapp_app":
            return None  # Let normal SkillPack launch WhatsApp

        # Guard against capitalized hardware prompts (e.g. "Check battery") misfiring as check_notifications
        if "battery" in low and "notif" not in low:
            return TurnIntent(kind="control_system", action="battery_status", value=-1, confidence=conf)
        if "screenshot" in low and "notif" not in low and "gemini" not in low:
            return TurnIntent(kind="control_system", action="screenshot", value=-1, confidence=conf)

        if name == "check_notifications":
            if "unread" in low and any(k in low for k in ("whatsapp", "whtsapp", "whatsaap")):
                return TurnIntent(kind="check_unread_whatsapp", confidence=conf)
            if any(k in low for k in ("notif", "unread", "alert", "toast")):
                return TurnIntent(kind="check_notifications", confidence=conf)
            return None

        if name == "check_unread_whatsapp":
            if any(k in low for k in ("whatsapp", "whtsapp", "whatsaap", "unread", "chat", "chats", "message", "messages", "msg")):
                return TurnIntent(kind="check_unread_whatsapp", confidence=conf)
            if "notif" in low:
                return TurnIntent(kind="check_notifications", confidence=conf)
            return None

        if name == "gemini_chat" and "gemini" in low:
            act = str(args.get("action") or "").strip().lower()
            msg = str(args.get("message") or "").strip(" '\" ")
            wants_loop = any(w in low for w in ("loop", "qa", "convo", "conversation", "talk to gemini", "chat with gemini", "test with gemini"))
            wants_ask = any(w in low for w in ("search for", "ask ", "tell me", "what is", "explain"))
            if act == "start_loop" and wants_ask and not wants_loop:
                act = "send"
            if not act:
                if "screenshot" in low or "screen shot" in low:
                    act = "screenshot"
                elif "read" in low and "reply" in low:
                    act = "read"
                elif wants_loop:
                    act = "start_loop"
                else:
                    act = "send" if (msg or wants_ask) else "start_loop"
            if act == "send" and not msg:
                m_q = re.search(r"(?:search\s+for|ask\s+(?:gemini\s+)?(?:about\s+)?)(.+?)(?:\s+and\s+tell\s+me.*)?$", raw, re.I)
                if m_q:
                    msg = m_q.group(1).strip(" '\" ")
            return TurnIntent(kind="gemini_action", action=act, message=msg, confidence=conf)

        if name in ("youtube_control", "search_youtube"):
            q = str(args.get("query") or "").strip(" '\" ")
            act = str(args.get("action") or "").strip().lower()
            val_s = str(args.get("value") or "").strip()
            has_yt = ("youtube" in low) or (" yt" in low) or low.startswith("yt ")
            has_spotify = "spotify" in low
            on_screen_ref = ("on my screen" in low) or ("on screen" in low)
            spotify_fg = False
            if not has_yt:
                try:
                    from phoenix_v2.daemon.windows_sense import get_top_user_window_info
                    fg = get_top_user_window_info(skip_self=True)
                    spotify_fg = (
                        "spotify" in str(fg.get("process_name", "")).lower()
                        or "spotify" in str(fg.get("title", "")).lower()
                    )
                except Exception:
                    spotify_fg = False
            if (spotify_fg or has_spotify) and on_screen_ref and not has_yt and q:
                return TurnIntent(kind="screen_click", query=q, confidence=conf)
            if has_spotify or (spotify_fg and not has_yt) or (on_screen_ref and not has_yt):
                return None
            yt_only_phrases = (
                "skip ad", "skip the ad", "captions", "subtitles", "theater", "theatre",
                "fullscreen", "full screen", "rewind", "fast forward", "playback speed",
                "watch later", "subscriptions",
            )
            if has_yt or youtube_active or any(p in low for p in yt_only_phrases):
                if not act:
                    if any(w in low for w in ("search", "find", "look up")):
                        act = "search"
                    elif "skip ad" in low or "skip the ad" in low:
                        act = "skip_ad"
                    elif "pause" in low:
                        act = "pause"
                    elif "resume" in low or "unpause" in low:
                        act = "resume"
                    elif "next" in low:
                        act = "next"
                    elif "previous" in low or "prev" in low:
                        act = "previous"
                    elif "rewind" in low or "back" in low:
                        act = "seek_backward"
                    elif "forward" in low:
                        act = "seek_forward"
                    elif "speed" in low:
                        act = "set_speed"
                    elif "fullscreen" in low or "full screen" in low:
                        act = "fullscreen"
                    elif "theater" in low or "theatre" in low:
                        act = "theater"
                    elif "caption" in low or "subtitle" in low:
                        act = "captions"
                    elif "mute" in low:
                        act = "mute"
                    elif "like" in low:
                        act = "like"
                    elif "subscribe" in low:
                        act = "subscribe"
                    elif "playing" in low:
                        act = "now_playing"
                    else:
                        act = "play" if q else "open"
                if act == "play" and any(w in low for w in ("search ", "find ")) and "play " not in low:
                    act = "search"
                if act in ("search", "play") and not q:
                    for prefix in ("search for ", "search ", "find ", "play ", "watch "):
                        if low.startswith(prefix):
                            q = raw[len(prefix):].strip(" '\" ")
                            for tail in (" on youtube", " on yt", " in youtube"):
                                if q.lower().endswith(tail):
                                    q = q[: -len(tail)].strip()
                            break
                return TurnIntent(kind="youtube_action", action=act, query=q, message=val_s, confidence=conf)
            if any(k in low for k in ("type ", "write ", "textbox", "text box", "search box", "input")):
                return TurnIntent(kind="screen_type", query="search box", message=q, confidence=conf)
            return None

        if name in ("control_volume", "control_brightness", "system_utility"):
            act = str(args.get("action") or "").strip().lower()
            try:
                val = int(args.get("value", -1))
            except (TypeError, ValueError):
                val = -1
            if "battery" in low:
                act = "battery_status"
            elif "screenshot" in low:
                act = "screenshot"
            elif "lock pc" in low or "lock screen" in low:
                act = "lock_pc"
            elif name == "control_brightness":
                if val >= 0 and act not in ("brightness_up", "brightness_down"):
                    act = "set_brightness"
                elif act in ("up", "increase", "brighter", "raise") or any(w in low for w in ("increase", "brighter", "up", "raise", "higher")):
                    act = "brightness_up"
                elif act in ("down", "decrease", "dim", "dimmer", "lower") or any(w in low for w in ("decrease", "dim", "down", "lower", "darker")):
                    act = "brightness_down"
            elif name == "control_volume":
                if "mic" in low:
                    act = "mute_mic" if "mute" in low and "unmute" not in low else ("unmute_mic" if "unmute" in low else "toggle_mic_mute")
                elif val >= 0 and act not in ("volume_up", "volume_down"):
                    act = "set_volume"
                elif act in ("up", "increase", "louder", "raise") or any(w in low for w in ("increase", "louder", "up", "raise", "higher")):
                    act = "volume_up"
                elif act in ("down", "decrease", "quieter", "lower") or any(w in low for w in ("decrease", "quieter", "down", "lower", "softer")):
                    act = "volume_down"
                elif "unmute" in low:
                    act = "unmute"
                elif "mute" in low:
                    act = "mute"
            elif name == "system_utility":
                if "battery" in low or "battery" in act:
                    act = "battery_status"
                elif "screenshot" in low or "screenshot" in act:
                    act = "screenshot"
                elif "lock" in low or "lock" in act:
                    act = "lock_pc"
                elif "playing" in low or "music" in low or "song" in low or "playing" in act:
                    act = "now_playing"
            if act:
                return TurnIntent(kind="control_system", action=act, value=val, confidence=conf)
            return None

        if name == "send_whatsapp_message":
            contact = str(args.get("contact") or "").strip(" '\" ")
            msg = str(args.get("message") or "").strip(" '\" ")
            # Refuse UI-click or read-only prompts (e.g. "click on the green dots to see the content")
            _SEND_VERBS = ("send", "message", "text", "reply", "replu", "respond", "dm", "tell", "ping", "write", "say", "bhej", "ask")
            if not any(v in low for v in _SEND_VERBS):
                return None
            _PRONOUNS = ("her", "him", "them", "back", "that", "it", "sender", "contact")
            if contact.lower() in _PRONOUNS:
                return TurnIntent(kind="send_whatsapp_message", contact="__LAST_CONTACT__", message=msg, confidence=conf)
            # Grounding safety check: NEVER accept a hallucinated contact name not in the user's prompt
            if not contact or contact.lower() not in low or contact.lower() in (
                "whatsapp",
                "whtsapp",
                "whatsaap",
                "unread",
                "messages",
                "notifications",
                "notification",
                "green dots",
                "green dot",
            ):
                if any(k in low for k in ("unread", "notif")) and any(k in low for k in ("whatsapp", "whtsapp", "whatsaap")):
                    return TurnIntent(kind="check_unread_whatsapp", confidence=conf)
                return None
            return TurnIntent(kind="send_whatsapp_message", contact=contact, message=msg, confidence=conf)

        if name == "click_on_screen":
            target = str(args.get("target") or "").strip(" '\" ")
            el_type = str(args.get("element_type") or "").strip().lower()
            try:
                ordinal = int(args.get("ordinal") or 0)
            except (TypeError, ValueError):
                ordinal = 0
            _BARE_ORDINALS = {
                "1st", "first", "top", "2nd", "second", "3rd", "third",
                "4th", "fourth", "5th", "fifth", "6th", "sixth",
                "7th", "seventh", "8th", "eighth", "9th", "ninth", "10th", "tenth", "last",
            }
            if not el_type and ordinal == 0 and (not target or target.lower() in _BARE_ORDINALS):
                # Preserve full user phrase ONLY if Needle shortened an ordinal request to a bare ordinal like '2nd'
                target = raw
            if (target or (ordinal > 0 and el_type)) and any(
                k in low for k in ("click", "tap", "press", "open", "screen", "screeen", "button", "link", "tab", "result", "toggle", "switch")
            ):
                return TurnIntent(kind="screen_click", query=target or raw, action=el_type, value=ordinal, confidence=conf)
            return None

        if name == "type_on_screen":
            target = str(args.get("target") or "").strip(" '\" ")
            msg = str(args.get("text") or "").strip(" '\" ")
            enter = bool(args.get("press_enter", False)) or any(
                k in low
                for k in (
                    "and enter",
                    "and submit",
                    "and send",
                    "send it",
                    "press enter",
                    "hit enter",
                    "submit it",
                    "and post",
                )
            )
            if any(k in low for k in ("type", "write", "textbox", "text box", "input", "box")):
                return TurnIntent(kind="screen_type", query=target, message=msg, action="enter" if enter else "", confidence=conf)
            if low.startswith(("open ", "click ", "tap ", "press ", "select ")):
                return TurnIntent(kind="screen_click", query=target or raw, confidence=conf)
            return None

        if name == "read_screen_and_answer":
            if "notif" in low:
                return TurnIntent(kind="check_notifications", confidence=conf)
            q = str(args.get("question") or "").strip(" '\" ") or raw
            return TurnIntent(kind="screen_read", query=q, confidence=conf)

        return None
