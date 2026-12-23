"""PHOENIX v2 Study Companion & Focus Guard Daemon (0 VRAM, Zero Regex).

Features:
  1. Study Timer (start / pause / resume / stop + SQLite persistence).
  2. Coding-App & Distraction-App Guard (detects VS Code, Cursor, Windsurf, terminals,
     coding agents, social media, and games during active study).
  3. Browser Tab-Switch Guard (detects switching away from lecture/study tabs).
  4. Video Lecture vs. Non-Lecture Waste Tracker (tracks YouTube & video time, supports
     1-tap user override saved to SQLite, plus optional CPU semantic fallback via Julia).
  5. Post-Lecture Q&A Trigger (detects when a lecture finishes and offers local Q&A or
     hands off the exact topic to Gemini via `GeminiDriver`).
  6. Break & Hydration Alarms (configurable study block, break, and water reminders).
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Optional

from phoenix_v2.daemon.event_bus import EventBus, EventType
from phoenix_v2.daemon.windows_sense import (
    get_foreground_window_info,
    get_now_playing,
    play_gentle_chime,
)
from phoenix_v2.memory.db import PhoenixDB


BROWSER_PROCESSES = frozenset({
    "chrome.exe",
    "msedge.exe",
    "brave.exe",
    "firefox.exe",
    "opera.exe",
    "opera_gx.exe",
    "vivaldi.exe",
    "arc.exe",
})

CODING_PROCESSES = frozenset({
    "code.exe",
    "code - insiders.exe",
    "cursor.exe",
    "windsurf.exe",
    "antigravity.exe",
    "pycharm64.exe",
    "pycharm.exe",
    "idea64.exe",
    "devenv.exe",
    "sublime_text.exe",
    "atom.exe",
    "windowsterminal.exe",
    "wt.exe",
    "powershell.exe",
    "pwsh.exe",
    "cmd.exe",
    "mintty.exe",
    "git-bash.exe",
    "zed.exe",
    "fleet.exe",
})

CODING_TITLE_HINTS = (
    "visual studio code",
    "cursor",
    "windsurf",
    "antigravity",
    "pycharm",
    "intellij",
    "github",
    "gitlab",
    "stackoverflow",
    "stack overflow",
    "replit",
    "codesandbox",
    "codepen",
    "leetcode",
    "codeforces",
    "hackerrank",
    "claude code",
    "codex",
    "copilot",
    "localhost:",
    "127.0.0.1:",
    "powershell",
    "command prompt",
    "windows terminal",
)

DISTRACTION_PROCESSES = frozenset({
    "discord.exe",
    "steam.exe",
    "steamwebhelper.exe",
    "epicgameslauncher.exe",
    "riotclientservices.exe",
    "valorant.exe",
    "minecraft.exe",
    "spotify.exe",
    "netflix.exe",
})

VIDEO_PLATFORM_HINTS = (
    "youtube",
    "netflix",
    "prime video",
    "hotstar",
    "jiohotstar",
    "twitch",
    "vimeo",
    "dailymotion",
    "vlc media player",
)

STUDY_TOKENS = (
    "lecture",
    "one shot",
    "oneshot",
    "jee",
    "neet",
    "cbse",
    "ncert",
    "class 12",
    "class 11",
    "board exam",
    "boards",
    "physics",
    "chemistry",
    "maths",
    "mathematics",
    "calculus",
    "electrostatics",
    "magnetism",
    "thermodynamics",
    "organic",
    "inorganic",
    "physical chemistry",
    "integration",
    "differentiation",
    "matrices",
    "determinants",
    "vectors",
    "probability",
    "optics",
    "mechanics",
    "rotational",
    "kinematics",
    "semiconductor",
    "coordination",
    "biomolecules",
    "aldehyde",
    "ketone",
    "solution",
    "pyq",
    "pyqs",
    "revision",
    "derivation",
    "numericals",
    "syllabus",
    "mock test",
    "sample paper",
    "formula",
    "chapter",
    "physics wallah",
    "pw ",
    "unacademy",
    "vedantu",
    "mohit tyagi",
    "eduniti",
    "allen",
    "resonance",
    "competishun",
    "apni kaksha",
    "khan academy",
    "nptel",
    "mit ocw",
    "3blue1brown",
    "anki",
    "onenote",
    "obsidian",
    "notion",
    "pdf",
    "gemini",
    "google docs",
    "study",
)

DISTRACTION_TOKENS = (
    "shorts",
    "reels",
    "instagram",
    "reddit",
    "twitter",
    "x.com",
    "facebook",
    "snapchat",
    "pinterest",
    "discord",
    "twitch",
    "netflix",
    "prime video",
    "hotstar",
    "jiohotstar",
    "vlog",
    "gaming",
    "gameplay",
    "valorant",
    "minecraft",
    "gta",
    "bgmi",
    "pubg",
    "roast",
    "comedy",
    "standup",
    "stand-up",
    "prank",
    "trailer",
    "teaser",
    "music video",
    "official video",
    "lyrical",
    "meme",
    "memes",
    "reaction",
    "unboxing",
    "highlights",
    "ipl",
    "anime",
    "movie",
    "whatsapp",
    "telegram",
)


def format_duration_hms(seconds: int) -> str:
    """Format seconds into HH:MM:SS or MM:SS."""
    sec = max(0, int(seconds))
    h = sec // 3600
    m = (sec % 3600) // 60
    s = sec % 60
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def clean_lecture_title(raw_title: str) -> str:
    """Strip common browser/platform suffixes from a window title without regex."""
    title = " ".join((raw_title or "").split()).strip()
    if not title:
        return ""
    suffixes = (
        " - Google Chrome",
        " - Microsoft Edge",
        " - Brave",
        " - Mozilla Firefox",
        " - Opera",
        " - YouTube",
        " | YouTube",
    )
    changed = True
    while changed:
        changed = False
        low = title.lower()
        for suf in suffixes:
            if low.endswith(suf.lower()):
                title = title[: len(title) - len(suf)].strip()
                changed = True
                break
    # Strip notification count prefix like "(2) " without regex
    if title.startswith("("):
        close_idx = title.find(")")
        if 1 < close_idx <= 6 and title[1:close_idx].isdigit():
            title = title[close_idx + 1 :].strip()
    return title


class StudyCompanionDaemon:
    """Background study timer, focus/tab guard, video waste tracker, alarm & Q&A engine."""

    def __init__(
        self,
        db: PhoenixDB,
        bus: EventBus,
        *,
        julia: Any = None,
        gemini_driver: Any = None,
        dry_run: bool = False,
        poll_interval_sec: float = 2.0,
        alert_cooldown_sec: float = 20.0,
        lecture_qa_min_sec: int = 300,
        window_info_fn: Optional[Callable[[], dict[str, Any]]] = None,
        now_playing_fn: Optional[Callable[[], Optional[dict[str, Any]]]] = None,
        now_fn: Optional[Callable[[], float]] = None,
    ) -> None:
        self.db = db
        self.bus = bus
        self.julia = julia
        self.gemini_driver = gemini_driver
        self.dry_run = dry_run
        self.poll_interval_sec = max(0.5, float(poll_interval_sec))
        self.alert_cooldown_sec = max(1.0, float(alert_cooldown_sec))
        self.lecture_qa_min_sec = max(10, int(lecture_qa_min_sec))
        self._window_info_fn = window_info_fn or get_foreground_window_info
        self._now_playing_fn = now_playing_fn or get_now_playing
        self._now_fn = now_fn or time.time

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        # Active study session state
        self._active_session: Optional[dict[str, Any]] = None
        self._focused_sec: int = 0
        self._distracted_sec: int = 0
        self._focus_guard_enabled: bool = self.db.get_setting("study_guard_enabled", "1") != "0"

        # Break & hydration alarm intervals (minutes)
        self._study_block_min: int = self._read_int_setting("study_block_min", 50, 5, 180)
        self._break_min: int = self._read_int_setting("study_break_min", 10, 2, 60)
        self._water_interval_min: int = self._read_int_setting("study_water_min", 45, 5, 180)
        self._next_break_at_focused_sec: int = self._study_block_min * 60
        self._last_water_alarm_ts: float = self._now_fn()

        # Live tracking state
        self._last_alert_ts: float = 0.0
        self._last_alert_key: str = ""
        self._last_tick_ts: float = self._now_fn()
        self._last_study_tab_title: str = ""
        self._current_video_title: str = ""
        self._current_video_category: str = ""
        self._active_lecture_title: str = ""
        self._active_lecture_sec: int = 0
        self._last_completed_lecture: str = ""
        self._qa_offered_for_lecture: str = ""
        self._last_window_title: str = ""
        self._last_process_name: str = ""
        self._last_status_label: str = "Idle"

    def _read_int_setting(self, key: str, default: int, lo: int, hi: int) -> int:
        raw = self.db.get_setting(key, str(default)).strip()
        try:
            return max(lo, min(hi, int(raw)))
        except (TypeError, ValueError):
            return default

    # --- Lifecycle ---

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._last_tick_ts = self._now_fn()
            self._last_water_alarm_ts = self._last_tick_ts
            self._thread = threading.Thread(
                target=self._run_loop,
                name="phoenix-study-guard",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=2.0)

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.poll_once()
            except Exception as exc:
                print(f"[STUDY_GUARD] poll error: {exc}")
            self._stop_event.wait(self.poll_interval_sec)

    # --- Session Controls ---

    def start_session(self, subject: str = "General Study", topic: str = "") -> dict[str, Any]:
        with self._lock:
            sess = self.db.start_study_session(subject=subject, topic=topic)
            self._active_session = sess
            self._focused_sec = 0
            self._distracted_sec = 0
            self._next_break_at_focused_sec = self._study_block_min * 60
            self._last_water_alarm_ts = self._now_fn()
            self._last_study_tab_title = topic.strip()
            self._last_status_label = f"Studying {sess['subject']}"
            status = self.get_status()
        self.bus.emit(EventType.STUDY_STATUS, status, source="study_guard")
        self._emit_thought(
            f"Study timer on ({sess['subject']}). Stay locked in!",
            mood="working",
            severity="info",
            duration_sec=5.0,
        )
        return status

    def pause_session(self) -> dict[str, Any]:
        with self._lock:
            if not self._active_session:
                return self.get_status()
            self._active_session["status"] = "PAUSED"
            self.db.update_study_session(
                self._active_session["id"],
                focused_sec=self._focused_sec,
                distracted_sec=self._distracted_sec,
                status="PAUSED",
            )
            self._last_status_label = "Paused"
            status = self.get_status()
        self.bus.emit(EventType.STUDY_STATUS, status, source="study_guard")
        self._emit_thought("Study timer paused.", mood="idle", severity="info", duration_sec=3.5)
        return status

    def resume_session(self) -> dict[str, Any]:
        with self._lock:
            if not self._active_session:
                return self.start_session()
            self._active_session["status"] = "ACTIVE"
            self.db.update_study_session(self._active_session["id"], status="ACTIVE")
            self._last_status_label = f"Studying {self._active_session['subject']}"
            status = self.get_status()
        self.bus.emit(EventType.STUDY_STATUS, status, source="study_guard")
        self._emit_thought("Back on the clock!", mood="working", severity="info", duration_sec=3.5)
        return status

    def stop_session(self) -> dict[str, Any]:
        completed_lecture = ""
        with self._lock:
            if self._active_session:
                self.db.update_study_session(
                    self._active_session["id"],
                    focused_sec=self._focused_sec,
                    distracted_sec=self._distracted_sec,
                    topic=self._active_lecture_title or self._active_session.get("topic", ""),
                    status="COMPLETED",
                    ended_ts=self._now_fn(),
                )
                self._active_session = None
            if self._active_lecture_title and self._active_lecture_sec >= self.lecture_qa_min_sec:
                completed_lecture = self._active_lecture_title
                self._last_completed_lecture = completed_lecture
            focused_done = self._focused_sec
            self._focused_sec = 0
            self._distracted_sec = 0
            self._last_status_label = "Idle"
            status = self.get_status()
        self.bus.emit(EventType.STUDY_STATUS, status, source="study_guard")
        if completed_lecture:
            self._offer_lecture_qa(completed_lecture)
        elif focused_done > 0:
            self._emit_thought(
                f"Session saved: {format_duration_hms(focused_done)} focused!",
                mood="celebrate",
                severity="break",
                duration_sec=5.0,
            )
        return status

    def set_guard_enabled(self, enabled: bool) -> dict[str, Any]:
        with self._lock:
            self._focus_guard_enabled = bool(enabled)
            self.db.set_setting("study_guard_enabled", "1" if enabled else "0")
            status = self.get_status()
        self.bus.emit(EventType.STUDY_STATUS, status, source="study_guard")
        return status

    def update_alarm_settings(
        self,
        *,
        study_block_min: Optional[int] = None,
        break_min: Optional[int] = None,
        water_interval_min: Optional[int] = None,
    ) -> dict[str, Any]:
        with self._lock:
            if study_block_min is not None:
                self._study_block_min = max(5, min(180, int(study_block_min)))
                self.db.set_setting("study_block_min", str(self._study_block_min))
                self._next_break_at_focused_sec = self._focused_sec + self._study_block_min * 60
            if break_min is not None:
                self._break_min = max(2, min(60, int(break_min)))
                self.db.set_setting("study_break_min", str(self._break_min))
            if water_interval_min is not None:
                self._water_interval_min = max(5, min(180, int(water_interval_min)))
                self.db.set_setting("study_water_min", str(self._water_interval_min))
            status = self.get_status()
        self.bus.emit(EventType.STUDY_STATUS, status, source="study_guard")
        return status

    def mark_current_video(self, category: str, title: Optional[str] = None) -> dict[str, Any]:
        """User 1-tap override: remember whether a video/tab title is 'lecture' or 'distraction'."""
        cat = "lecture" if str(category).strip().lower() in ("lecture", "study") else "distraction"
        with self._lock:
            target_title = clean_lecture_title(title or self._current_video_title or self._last_window_title)
            if target_title:
                self.db.set_study_override(target_title, cat)
                self.db.reclassify_today_video(target_title, cat, now_ts=self._now_fn())
                if target_title == self._current_video_title:
                    self._current_video_category = cat
                if cat == "lecture":
                    self._active_lecture_title = target_title
            status = self.get_status()
        self.bus.emit(EventType.STUDY_STATUS, status, source="study_guard")
        if target_title:
            label = "Study / Lecture" if cat == "lecture" else "Distraction"
            self._emit_thought(f"Marked as {label}", mood="idle", severity="info", duration_sec=3.0)
        return status

    # --- Classification (Zero Regex) ---

    @staticmethod
    def is_browser_process(process_name: str) -> bool:
        return (process_name or "").strip().lower() in BROWSER_PROCESSES

    @staticmethod
    def is_video_context(title: str, process_name: str = "") -> bool:
        low_t = (title or "").strip().lower()
        low_p = (process_name or "").strip().lower()
        if low_p in ("vlc.exe", "mpv.exe", "wmplayer.exe", "netflix.exe"):
            return True
        return any(h in low_t for h in VIDEO_PLATFORM_HINTS)

    def classify_activity(self, title: str, process_name: str = "") -> tuple[str, str]:
        """Classify active window into ('study'|'coding'|'distraction'|'neutral', reason)."""
        proc = (process_name or "").strip().lower()
        raw_t = (title or "").strip()
        low_t = raw_t.lower()
        cleaned = clean_lecture_title(raw_t)

        # 1. Explicit user override always wins
        if cleaned:
            override = self.db.get_study_override(cleaned)
            if override == "lecture":
                return ("study", "Marked as study")
            if override == "distraction":
                return ("distraction", "Marked as distraction")

        # 2. Coding apps & coding agents
        if proc in CODING_PROCESSES:
            app_label = proc.removesuffix(".exe").title()
            return ("coding", f"Coding app ({app_label})")
        for hint in CODING_TITLE_HINTS:
            if hint in low_t:
                return ("coding", f"Coding tab ({hint.title()})")

        # 3. Distraction desktop apps
        if proc in DISTRACTION_PROCESSES:
            app_label = proc.removesuffix(".exe").title()
            return ("distraction", f"Distraction app ({app_label})")

        # 4. Study/lecture vs. distraction token scoring (zero regex)
        study_hits = sum(1 for tok in STUDY_TOKENS if tok in low_t)
        dist_hits = sum(1 for tok in DISTRACTION_TOKENS if tok in low_t)

        if dist_hits > 0 and study_hits == 0:
            return ("distraction", "Non-study tab or video")
        if study_hits > 0 and dist_hits == 0:
            return ("study", "Study / Lecture")
        if study_hits > dist_hits:
            return ("study", "Study / Lecture")
        if dist_hits > study_hits:
            return ("distraction", "Non-study tab or video")

        # 5. Optional zero-VRAM CPU embedding router fallback (Julia / gte-modernbert-base)
        if cleaned and self.julia is not None and getattr(self.julia, "is_model_loaded", False):
            try:
                vecs = self.julia.encode([
                    cleaned,
                    "physics chemistry mathematics JEE CBSE board exam lecture tutorial study notes",
                    "entertainment vlog gaming comedy music video social media shorts memes",
                ])
                if vecs is not None and len(vecs) == 3:
                    v_t, v_study, v_dist = vecs[0], vecs[1], vecs[2]
                    sim_study = float((v_t * v_study).sum())
                    sim_dist = float((v_t * v_dist).sum())
                    if sim_study - sim_dist >= 0.06:
                        return ("study", "Semantic study match")
                    if sim_dist - sim_study >= 0.06:
                        return ("distraction", "Semantic distraction match")
            except Exception:
                pass

        # 6. Bare YouTube home/feed during study counts as distraction; other neutral windows stay neutral
        if "youtube" in low_t and cleaned.lower() in ("", "youtube", "home"):
            return ("distraction", "YouTube home feed")

        return ("neutral", "General window")

    # --- Polling Tick ---

    def poll_once(self) -> dict[str, Any]:
        """Run one deterministic monitoring tick (window check, timers, video waste, alarms)."""
        now = self._now_fn()
        with self._lock:
            dt = max(1, min(15, int(round(now - self._last_tick_ts))))
            self._last_tick_ts = now

        win = self._window_info_fn() or {}
        title = str(win.get("title") or "").strip()
        proc = str(win.get("process_name") or "").strip().lower()
        is_self = bool(win.get("is_self", False))

        # Ignore Phoenix's own window when evaluating distractions
        if is_self or not title:
            return self.get_status()

        category, reason = self.classify_activity(title, proc)
        cleaned = clean_lecture_title(title)
        is_video = self.is_video_context(title, proc)
        is_browser = self.is_browser_process(proc)

        # Fallback: check SMTC now playing if browser is open without video title
        if not is_video and is_browser:
            try:
                np = self._now_playing_fn()
                if np and str(np.get("status", "")).lower().endswith("playing"):
                    np_title = str(np.get("title") or "").strip()
                    if np_title:
                        is_video = True
                        cleaned = clean_lecture_title(np_title)
                        category, reason = self.classify_activity(np_title, proc)
            except Exception:
                pass

        alert_to_emit: Optional[dict[str, Any]] = None
        qa_lecture_finished: str = ""
        break_due = False
        water_due = False

        with self._lock:
            self._last_window_title = title
            self._last_process_name = proc

            # Track video activity (both during and outside study sessions)
            if is_video and cleaned:
                vid_cat = "lecture" if category == "study" else "distraction"
                self._current_video_title = cleaned
                self._current_video_category = vid_cat
                self.db.record_video_activity(cleaned, app_name=proc, category=vid_cat, duration_sec=dt, now_ts=now)

                if vid_cat == "lecture":
                    if self._active_lecture_title and self._active_lecture_title != cleaned:
                        if self._active_lecture_sec >= self.lecture_qa_min_sec:
                            qa_lecture_finished = self._active_lecture_title
                            self._last_completed_lecture = qa_lecture_finished
                        self._active_lecture_sec = 0
                    self._active_lecture_title = cleaned
                    self._active_lecture_sec += dt
            else:
                # Switched away from a watched lecture -> check if we should offer Q&A
                if (
                    self._active_lecture_title
                    and self._active_lecture_sec >= self.lecture_qa_min_sec
                    and self._active_lecture_title != self._qa_offered_for_lecture
                ):
                    qa_lecture_finished = self._active_lecture_title
                    self._last_completed_lecture = qa_lecture_finished

            # Active study session accounting & focus guard
            if self._active_session and self._active_session.get("status") == "ACTIVE":
                if category in ("coding", "distraction"):
                    self._distracted_sec += dt
                    self._last_status_label = f"Distracted · {reason}"
                    if self._focus_guard_enabled:
                        alert_key = f"{category}:{proc}:{cleaned[:40]}"
                        if (now - self._last_alert_ts) >= self.alert_cooldown_sec or alert_key != self._last_alert_key:
                            self._last_alert_ts = now
                            self._last_alert_key = alert_key
                            if category == "coding":
                                app_lbl = proc.removesuffix(".exe").title() if proc else "that coding app"
                                msg = f"Don't open {app_lbl} — back to study!"
                            elif is_browser and self._last_study_tab_title:
                                msg = "You're studying — don't switch tabs! Back to study."
                            else:
                                msg = "Back to study! Close distractions."
                            alert_to_emit = {
                                "kind": category,
                                "message": msg,
                                "title": cleaned or title,
                                "process_name": proc,
                                "reason": reason,
                            }
                else:
                    self._focused_sec += dt
                    if is_browser and category == "study" and cleaned:
                        self._last_study_tab_title = cleaned
                    self._last_status_label = f"Studying · {format_duration_hms(self._focused_sec)}"

                # Persist session progress
                self.db.update_study_session(
                    self._active_session["id"],
                    focused_sec=self._focused_sec,
                    distracted_sec=self._distracted_sec,
                    topic=self._active_lecture_title or self._active_session.get("topic", ""),
                )

                # Break alarm check
                if self._focused_sec >= self._next_break_at_focused_sec:
                    break_due = True
                    self._next_break_at_focused_sec = self._focused_sec + self._study_block_min * 60

                # Hydration alarm check
                if (now - self._last_water_alarm_ts) >= (self._water_interval_min * 60):
                    water_due = True
                    self._last_water_alarm_ts = now

            status = self.get_status()

        self.bus.emit(EventType.STUDY_STATUS, status, source="study_guard")

        if alert_to_emit:
            self.bus.emit(EventType.STUDY_ALERT, alert_to_emit, source="study_guard")
            self._emit_thought(
                alert_to_emit["message"],
                mood="alert",
                severity="alert",
                duration_sec=7.0,
                action_label="Mark Study" if is_video or is_browser else "",
                action_cmd="mark_study" if is_video or is_browser else "",
                action_payload={"title": cleaned or title},
            )
            play_gentle_chime("alert")

        if break_due:
            msg = f"Time for a {self._break_min}m break! Stretch your eyes."
            self.bus.emit(EventType.STUDY_ALERT, {"kind": "break", "message": msg}, source="study_guard")
            self._emit_thought(msg, mood="celebrate", severity="break", duration_sec=9.0)
            play_gentle_chime("break")

        if water_due:
            msg = "Hydration check — drink some water!"
            self.bus.emit(EventType.STUDY_ALERT, {"kind": "water", "message": msg}, source="study_guard")
            self._emit_thought(msg, mood="idle", severity="water", duration_sec=8.0)
            play_gentle_chime("water")

        if qa_lecture_finished:
            self._offer_lecture_qa(qa_lecture_finished)

        return status

    def _offer_lecture_qa(self, lecture_title: str) -> None:
        with self._lock:
            self._qa_offered_for_lecture = lecture_title
        short = lecture_title[:54] + ("..." if len(lecture_title) > 54 else "")
        msg = f"Done with \"{short}\"? Ready for quick Q&A!"
        self.bus.emit(
            EventType.STUDY_ALERT,
            {"kind": "lecture_qa", "topic": lecture_title, "message": msg},
            source="study_guard",
        )
        self._emit_thought(
            f"Lecture done! Quick Q&A on {short}?",
            mood="thinking",
            severity="qa",
            duration_sec=10.0,
            action_label="Quiz Me",
            action_cmd="start_qa_gemini",
            action_payload={"topic": lecture_title},
        )

    def _emit_thought(
        self,
        text: str,
        *,
        mood: str = "idle",
        severity: str = "info",
        duration_sec: float = 6.0,
        action_label: str = "",
        action_cmd: str = "",
        action_payload: Optional[dict[str, Any]] = None,
    ) -> None:
        self.bus.emit(
            EventType.THOUGHT_BUBBLE,
            {
                "text": text,
                "mood": mood,
                "severity": severity,
                "duration_sec": float(duration_sec),
                "action_label": action_label,
                "action_cmd": action_cmd,
                "action_payload": action_payload or {},
            },
            source="study_guard",
        )

    # --- Post-Lecture Q&A ---

    @staticmethod
    def build_qa_prompt(topic: str) -> str:
        clean = clean_lecture_title(topic) or "my recent lecture"
        return (
            f"I just finished studying this lecture topic: \"{clean}\". "
            "Please act as my Class 12 CBSE / JEE tutor and quiz me with 5 targeted conceptual and "
            "numerical questions (one at a time, starting easy and ramping up to JEE Main level). "
            "Wait for my answer after each question before giving feedback and the next question."
        )

    def launch_gemini_qa(self, topic: str = "") -> str:
        chosen = clean_lecture_title(topic or self._last_completed_lecture or self._active_lecture_title)
        if not chosen:
            return "No recent lecture topic detected yet — type a topic to start Q&A."
        prompt = self.build_qa_prompt(chosen)
        if self.dry_run:
            return f"[DRY_RUN] Opened Gemini Q&A for '{chosen}'"
        if self.gemini_driver is None:
            return f"Gemini driver unavailable. Here is your Q&A prompt for '{chosen}':\n{prompt}"
        try:
            self.gemini_driver.send_message(prompt)
            self._emit_thought(f"Opened Gemini Q&A on {chosen[:36]}!", mood="celebrate", severity="qa", duration_sec=5.0)
            return f"Sent Q&A quiz request to Gemini for \"{chosen}\"."
        except Exception as exc:
            return f"Could not send to Gemini ({exc}). You can still run Q&A directly inside Phoenix chat."

    # --- Status Snapshot ---

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            now = self._now_fn()
            today_study = self.db.get_today_study_stats(now_ts=now)
            today_videos = self.db.get_today_video_stats(now_ts=now)
            todos = self.db.list_todos(include_completed=True, limit=50)
            active = dict(self._active_session) if self._active_session else None
            return {
                "active": active is not None and active.get("status") == "ACTIVE",
                "paused": active is not None and active.get("status") == "PAUSED",
                "session": active,
                "focused_sec": self._focused_sec,
                "distracted_sec": self._distracted_sec,
                "formatted_timer": format_duration_hms(self._focused_sec),
                "focus_guard_enabled": self._focus_guard_enabled,
                "study_block_min": self._study_block_min,
                "break_min": self._break_min,
                "water_interval_min": self._water_interval_min,
                "status_label": self._last_status_label,
                "current_window": self._last_window_title,
                "current_process": self._last_process_name,
                "current_video_title": self._current_video_title,
                "current_video_category": self._current_video_category,
                "latest_lecture": self._active_lecture_title or self._last_completed_lecture,
                "today_study": today_study,
                "today_videos": today_videos,
                "todos": todos,
                "pending_todos": sum(1 for t in todos if not t.get("completed")),
            }
