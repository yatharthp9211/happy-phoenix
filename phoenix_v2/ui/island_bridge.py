"""Ultra-Clean PyQt6 Dynamic Island v2 — Minimal Floating Companion Overlay.

Decluttered to ONLY essential controls (full Friends/Whitelist, Memory, Settings,
Model Picker, and Emotion Controls now live in `phoenix_v2.ui.main_app`):
  - Top Pill: 60 FPS Mascot Rig + Named Status + Home (Open Main App) + New Chat (+) + Open/Hide + STOP
  - Expanded View: Chat & Approvals only
  - Starter Screen (when no active chat initiated): New Chat button, 3 most recent past sessions,
    and one-tap starter prompt chips
  - Distinct Left/Right Chat Bubbles with avatars, names, HH:MM timestamps, named loading states,
    and actionable error cards with Retry
"""

from __future__ import annotations

import math
import random
import re
import time
from typing import Any, Optional

from phoenix_v2.ui.rich_text import render_markdown_latex_html

_MOOD_CELEBRATE_RE = re.compile(
    r"\b(awesome|amazing|nice|yay|woohoo|thanks|thank you|haha|lol|lmao|perfect|crushed|congrats|let'?s go|love it|great job|well done|fixed it)\b|[🎉🔥🥳]",
    re.I,
)
_MOOD_ALERT_RE = re.compile(
    r"\b(error|failed|failure|crash|crashed|bug|urgent|warning|oops|broken|blocked|couldn'?t|cannot|can'?t|stuck|oom|denied|timeout)\b|[⚠🚨]",
    re.I,
)
_MOOD_LISTEN_RE = re.compile(
    r"\b(music|song|spotify|playlist|podcast|lofi|beats|vibe|listen|listening|play\s+\w+)\b|[🎧🎵🎶]",
    re.I,
)
_MOOD_SLEEPY_RE = re.compile(
    r"\b(sleepy|tired|goodnight|good night|gn|nap|bedtime|bored|exhausted|zzz)\b|[😴💤]",
    re.I,
)
_MOOD_THINK_RE = re.compile(
    r"(\?|\b(why|how|explain|compare|think|analyze|plan|idea|what if|wonder|calculate|debug)\b)",
    re.I,
)


def infer_mood_from_text(text: str, is_assistant: bool = False) -> Optional[tuple[str, str]]:
    """Lightweight sentiment/intent classifier so Phoenix shifts moods automatically."""
    t = (text or "").strip()
    if not t:
        return None
    if _MOOD_ALERT_RE.search(t):
        return ("alert", "Whoa, heads up!" if is_assistant else "On it — checking that issue!")
    if _MOOD_CELEBRATE_RE.search(t):
        return ("celebrate", "Woohoo!" if is_assistant else "Haha, love the energy!")
    if _MOOD_LISTEN_RE.search(t):
        return ("listening", "Vibing along...")
    if _MOOD_SLEEPY_RE.search(t):
        return ("sleepy", "Getting cozy..." if is_assistant else "Same, feeling a bit sleepy...")
    if not is_assistant and _MOOD_THINK_RE.search(t):
        return ("thinking", "Ooh, let me think...")
    return None


from phoenix_v2.config import PhoenixConfig
from phoenix_v2.daemon.event_bus import Event, EventBus, EventType
from phoenix_v2.memory.db import PhoenixDB
from phoenix_v2.ui.main_app import STARTER_PROMPTS, create_main_app_window, format_timestamp
from phoenix_v2.ui.phoenix_rig import HAS_PYQT6, MOOD_PRESETS, PhoenixRigWidget

if HAS_PYQT6:
    from PyQt6.QtCore import (  # type: ignore
        QEasingCurve,
        QObject,
        QPoint,
        QPropertyAnimation,
        QRect,
        QRectF,
        Qt,
        QTimer,
        pyqtSignal,
    )
    from PyQt6.QtGui import (  # type: ignore
        QBrush,
        QColor,
        QCursor,
        QLinearGradient,
        QPainter,
        QPainterPath,
        QPen,
    )
    from PyQt6.QtGui import QAction  # type: ignore
    from PyQt6.QtWidgets import (  # type: ignore
        QApplication,
        QFrame,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QMenu,
        QPushButton,
        QScrollArea,
        QStackedWidget,
        QSystemTrayIcon,
        QVBoxLayout,
        QWidget,
    )


def create_island_window(
    bus: EventBus,
    db: PhoenixDB,
    demo_mode: bool = False,
    cfg: Optional[PhoenixConfig] = None,
) -> Any:
    """Instantiate the decluttered Dynamic Island v2 window without starting app.exec()."""
    if not HAS_PYQT6:
        raise RuntimeError("PyQt6 is not installed. Run setup_phoenix_v2.ps1 or use `--headless`.")

    class _SignalBridge(QObject):
        event_received = pyqtSignal(object)

    class EqualizerWidget(QWidget):
        """Playful 4-bar mini waveform that pulses when Phoenix is thinking or working."""

        def __init__(self, parent: Optional[QWidget] = None) -> None:
            super().__init__(parent)
            self.setFixedSize(22, 16)
            self._active = False
            self._color = QColor("#38bdf8")
            self._phase = 0.0
            t = QTimer(self)
            t.setTimerType(Qt.TimerType.CoarseTimer)
            t.timeout.connect(self._step)
            t.start(50)

        def set_state(self, active: bool, hex_color: str) -> None:
            self._active = active
            self._color = QColor(hex_color)
            self.update()

        def _step(self) -> None:
            if self._active:
                self._phase += 0.35
                self.update()

        def paintEvent(self, _ev: Any) -> None:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(self._color))
            for i in range(4):
                h = 3.5 if not self._active else 4.0 + abs(math.sin(self._phase + i * 0.9)) * 10.0
                x = 1 + i * 5.0
                y = (self.height() - h) / 2.0
                p.drawRoundedRect(QRectF(x, y, 3.0, h), 1.5, 1.5)

    class MascotThoughtBubble(QWidget):
        """Compact 1-2 line floating thought box anchored beside the minimized mascot."""

        SEVERITY_ACCENTS = {
            "alert": "#f43f5e",
            "water": "#06b6d4",
            "break": "#10b981",
            "qa": "#8b5cf6",
            "info": "#f59e0b",
        }

        def __init__(self, on_action: Any = None) -> None:
            super().__init__(None)
            self.setWindowTitle("PHOENIX Thought Bubble")
            self.setWindowFlags(
                Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint
                | Qt.WindowType.Tool
                | Qt.WindowType.WindowDoesNotAcceptFocus
            )
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
            self._on_action = on_action
            self._accent = "#f59e0b"
            self._action_cmd = ""
            self._action_payload: dict[str, Any] = {}

            lay = QHBoxLayout(self)
            lay.setContentsMargins(12, 8, 10, 8)
            lay.setSpacing(8)

            self.msg_lbl = QLabel("")
            self.msg_lbl.setWordWrap(True)
            self.msg_lbl.setMaximumWidth(235)
            self.msg_lbl.setStyleSheet(
                "color: #f8fafc; font-size: 11px; font-weight: 700; background: transparent;"
            )
            lay.addWidget(self.msg_lbl, 1)

            self.action_btn = QPushButton("")
            self.action_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.action_btn.setVisible(False)
            self.action_btn.clicked.connect(self._trigger_action)
            lay.addWidget(self.action_btn)

            self.close_btn = QPushButton("×")
            self.close_btn.setFixedSize(18, 18)
            self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.close_btn.setStyleSheet(
                "QPushButton { background: rgba(51,65,85,150); color: #cbd5e1; border: none;"
                " border-radius: 9px; font-size: 11px; font-weight: 800; }"
                "QPushButton:hover { background: rgba(71,85,105,220); color: #ffffff; }"
            )
            self.close_btn.clicked.connect(self.hide)
            lay.addWidget(self.close_btn)

            self._hide_timer = QTimer(self)
            self._hide_timer.setSingleShot(True)
            self._hide_timer.timeout.connect(self.hide)

        def _trigger_action(self) -> None:
            cmd = self._action_cmd
            payload = dict(self._action_payload)
            self.hide()
            if cmd and callable(self._on_action):
                self._on_action(cmd, payload)

        def show_thought(
            self,
            text: str,
            anchor_rect: QRect,
            dock_side: Optional[str] = "right",
            *,
            severity: str = "info",
            duration_sec: float = 6.0,
            action_label: str = "",
            action_cmd: str = "",
            action_payload: Optional[dict[str, Any]] = None,
        ) -> None:
            clean = " ".join((text or "").split()).strip()
            if not clean:
                return
            self._accent = self.SEVERITY_ACCENTS.get(str(severity).lower(), "#f59e0b")
            self._action_cmd = str(action_cmd or "").strip()
            self._action_payload = dict(action_payload or {})
            self.msg_lbl.setText(clean)
            if action_label and self._action_cmd:
                self.action_btn.setText(action_label)
                self.action_btn.setStyleSheet(
                    f"QPushButton {{ background: {self._accent}; color: #0f172a; border: none;"
                    " border-radius: 9px; padding: 3px 9px; font-size: 10px; font-weight: 800; }}"
                    "QPushButton:hover { opacity: 0.9; }"
                )
                self.action_btn.setVisible(True)
            else:
                self.action_btn.setVisible(False)
            self.adjustSize()
            self.reposition(anchor_rect, dock_side)
            self.show()
            self.update()
            self._hide_timer.start(max(1500, int(float(duration_sec) * 1000)))

        def reposition(self, anchor_rect: QRect, dock_side: Optional[str] = "right") -> None:
            screen = QApplication.primaryScreen().availableGeometry()
            w = max(140, self.sizeHint().width())
            h = max(36, self.sizeHint().height())
            self.resize(w, h)
            if dock_side == "left":
                x = anchor_rect.right() + 8
            else:
                x = anchor_rect.left() - w - 8
            y = anchor_rect.center().y() - h // 2
            x = max(screen.x() + 6, min(x, screen.x() + screen.width() - w - 6))
            y = max(screen.y() + 6, min(y, screen.y() + screen.height() - h - 6))
            self.move(x, y)

        def paintEvent(self, _ev: Any) -> None:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            r = self.rect().adjusted(2, 2, -2, -2)
            path = QPainterPath()
            path.addRoundedRect(QRectF(r), 14, 14)
            grad = QLinearGradient(0, 0, 0, r.height())
            grad.setColorAt(0.0, QColor(15, 23, 42, 245))
            grad.setColorAt(1.0, QColor(9, 13, 24, 250))
            p.fillPath(path, QBrush(grad))
            p.setPen(QPen(QColor(self._accent), 1.5))
            p.drawPath(path)

    class DynamicIslandV2(QWidget):
        DOCKED_W = 58
        DOCKED_H = 56
        COLLAPSED_W = 390
        COLLAPSED_H = 56
        EXPANDED_W = 540
        EXPANDED_H = 420
        EDGE_SNAP_MARGIN = 60

        def __init__(self) -> None:
            super().__init__()
            self.setWindowTitle("PHOENIX Dynamic Island")
            self.setWindowFlags(
                Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint
                | Qt.WindowType.Tool
            )
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self._expanded = False
            self._view_mode = "docked"  # "docked" (edge peek) | "pill" (minimized) | "expanded"
            self._dock_side: Optional[str] = "right"  # "right" | "left" | None (free-floating)
            self._collapsed_for_task = False
            self._mood = "idle"
            self._anim: Optional[QPropertyAnimation] = None
            self._drag_offset: Optional[QPoint] = None
            self._custom_center_x: Optional[int] = None
            self._custom_top_y: Optional[int] = None
            self._hover_collapse_timer = QTimer(self)
            self._hover_collapse_timer.setSingleShot(True)
            self._hover_collapse_timer.setInterval(450)
            self._hover_collapse_timer.timeout.connect(self._maybe_dock_after_leave)
            self._main_window: Any = None
            self._current_session_id: Optional[str] = None
            self._has_initiated_chat = False
            self._stream_label: Optional[QLabel] = None
            self._stream_buffer = ""

            now = time.monotonic()
            self._last_interaction_ts = now
            self._busy = False
            self._manual_mood_until = 0.0
            self._auto_mood_revert_at = 0.0
            self._next_idle_wander_at = now + random.uniform(16.0, 26.0)

            self._bridge = _SignalBridge()
            self._bridge.event_received.connect(self._on_bus_event)
            def _safe_emit(ev: Event) -> None:
                try:
                    self._bridge.event_received.emit(ev)
                except RuntimeError:
                    pass
            bus.subscribe(None, _safe_emit)

            self.thought_bubble = MascotThoughtBubble(on_action=self._on_thought_action)
            self._study_timer_label = ""

            self._build_ui()
            self._snap_geometry(expanded=False)
            self._render_starter_view()

            self._life_timer = QTimer(self)
            self._life_timer.timeout.connect(self._autonomous_mood_tick)
            self._life_timer.start(1500)

            if demo_mode:
                QTimer.singleShot(450, self._seed_demo)

        def _build_ui(self) -> None:
            self._root_layout = QVBoxLayout(self)
            self._root_layout.setContentsMargins(10, 4, 10, 4)
            self._root_layout.setSpacing(6)
            root = self._root_layout

            # --- Minimal Top Pill Bar (ONLY necessary buttons) ---
            top_bar = QWidget()
            top_bar.setFixedHeight(48)
            top_bar.setCursor(Qt.CursorShape.OpenHandCursor)
            self._top_layout = QHBoxLayout(top_bar)
            self._top_layout.setContentsMargins(2, 0, 2, 0)
            self._top_layout.setSpacing(6)
            top = self._top_layout

            self.mascot = PhoenixRigWidget(size=34)
            self.mascot.poked.connect(self._on_mascot_poked)

            self._title_widget = QWidget()
            title_col = QVBoxLayout(self._title_widget)
            title_col.setContentsMargins(0, 0, 0, 0)
            title_col.setSpacing(0)
            self.title_lbl = QLabel("PHOENIX")
            self.title_lbl.setStyleSheet("color: #f8fafc; font-weight: 800; font-size: 11px;")
            self.sub_lbl = QLabel("Ready · Drag me")
            self.sub_lbl.setStyleSheet("color: #94a3b8; font-size: 10px;")
            title_col.addWidget(self.title_lbl)
            title_col.addWidget(self.sub_lbl)

            self.eq = EqualizerWidget()

            # Home Button -> Open Main App
            self.btn_home = QPushButton("⌂")
            self.btn_home.setToolTip("Open Phoenix Main App")
            self.btn_home.setFixedSize(28, 26)
            self.btn_home.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_home.setStyleSheet(
                "QPushButton { background: rgba(51,65,85,180); color: #f8fafc; border: 1px solid #475569;"
                " border-radius: 13px; font-size: 14px; font-weight: 800; }"
                "QPushButton:hover { background: rgba(245,158,11,220); color: #0f172a; }"
            )
            self.btn_home.clicked.connect(self._open_main_app)

            # New Chat Button
            self.btn_new = QPushButton("+")
            self.btn_new.setToolTip("New Chat")
            self.btn_new.setFixedSize(28, 26)
            self.btn_new.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_new.setStyleSheet(
                "QPushButton { background: rgba(51,65,85,180); color: #f8fafc; border: 1px solid #475569;"
                " border-radius: 13px; font-size: 14px; font-weight: 800; }"
                "QPushButton:hover { background: rgba(56,189,248,220); color: #0f172a; }"
            )
            self.btn_new.clicked.connect(self._start_new_chat)

            self.btn_toggle = QPushButton("Open")
            self.btn_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_toggle.setStyleSheet(
                "background: rgba(51,65,85,180); color: #f8fafc; border: 1px solid #475569;"
                " border-radius: 12px; padding: 4px 10px; font-size: 11px; font-weight: 700;"
            )
            self.btn_toggle.clicked.connect(lambda: self._animate_expand(not self._expanded))

            self.btn_stop = QPushButton("STOP")
            self.btn_stop.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_stop.setStyleSheet(
                "background: #ef4444; color: white; border: none; border-radius: 12px;"
                " padding: 4px 9px; font-size: 10px; font-weight: 900;"
            )
            self.btn_stop.clicked.connect(self._on_stop)

            top.addWidget(self.mascot)
            top.addWidget(self._title_widget, 1)
            top.addWidget(self.eq)
            top.addWidget(self.btn_home)
            top.addWidget(self.btn_new)
            top.addWidget(self.btn_toggle)
            top.addWidget(self.btn_stop)
            self._pill_widgets = [
                self._title_widget,
                self.eq,
                self.btn_home,
                self.btn_new,
                self.btn_toggle,
                self.btn_stop,
            ]
            root.addWidget(top_bar)

            # --- Expanded Body (ONLY Chat & Approvals) ---
            self.body = QWidget()
            body_l = QVBoxLayout(self.body)
            body_l.setContentsMargins(2, 2, 2, 4)
            body_l.setSpacing(6)

            tab_row = QHBoxLayout()
            tab_row.setSpacing(6)
            self.btn_tab_chat = QPushButton("Chat")
            self.btn_tab_appr = QPushButton("Approvals")
            self._tab_buttons = [self.btn_tab_chat, self.btn_tab_appr]
            for idx, b in enumerate(self._tab_buttons):
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.clicked.connect(lambda _c, i=idx: self._switch_tab(i))
                tab_row.addWidget(b)
            tab_row.addStretch(1)
            body_l.addLayout(tab_row)

            self.stack = QStackedWidget()
            self.stack.addWidget(self._build_chat_tab())
            self.stack.addWidget(self._build_approvals_tab())
            body_l.addWidget(self.stack, 1)

            self.body.setVisible(False)
            root.addWidget(self.body, 1)
            self._style_tabs(0)

        def _build_chat_tab(self) -> QWidget:
            w = QWidget()
            lay = QVBoxLayout(w)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(6)

            self.chat_scroll = QScrollArea()
            self.chat_scroll.setWidgetResizable(True)
            self.chat_scroll.setFrameShape(QFrame.Shape.NoFrame)
            self.chat_scroll.setStyleSheet("background: transparent;")
            self.chat_container = QWidget()
            self.chat_container.setStyleSheet("background: transparent;")
            self.chat_vbox = QVBoxLayout(self.chat_container)
            self.chat_vbox.setContentsMargins(2, 2, 2, 2)
            self.chat_vbox.setSpacing(7)
            self.chat_vbox.addStretch(1)
            self.chat_scroll.setWidget(self.chat_container)
            lay.addWidget(self.chat_scroll, 1)

            self._qr_bar = QWidget()
            self._qr_bar.setStyleSheet("background: transparent;")
            self._qr_layout = QHBoxLayout(self._qr_bar)
            self._qr_layout.setContentsMargins(0, 0, 0, 0)
            self._qr_layout.setSpacing(5)
            self._qr_bar.setVisible(False)
            lay.addWidget(self._qr_bar)

            inp_row = QHBoxLayout()
            inp_row.setSpacing(6)
            self.chat_input = QLineEdit()
            self.chat_input.setPlaceholderText("Ask Phoenix or drop a PC command...")
            self.chat_input.setStyleSheet(
                "background: rgba(15,23,42,220); color: #f8fafc; border: 1px solid #334155;"
                " border-radius: 14px; padding: 7px 12px; font-size: 12px;"
            )
            self.chat_input.returnPressed.connect(self._on_send_chat)
            btn_send = QPushButton("Send")
            btn_send.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_send.setStyleSheet(
                "background: #f59e0b; color: #0f172a; border: none; border-radius: 14px;"
                " padding: 7px 14px; font-size: 12px; font-weight: 800;"
            )
            btn_send.clicked.connect(self._on_send_chat)
            inp_row.addWidget(self.chat_input, 1)
            inp_row.addWidget(btn_send)
            lay.addLayout(inp_row)
            return w

        def _build_approvals_tab(self) -> QWidget:
            w = QWidget()
            lay = QVBoxLayout(w)
            lay.setContentsMargins(0, 0, 0, 0)
            self.appr_scroll = QScrollArea()
            self.appr_scroll.setWidgetResizable(True)
            self.appr_scroll.setFrameShape(QFrame.Shape.NoFrame)
            self.appr_scroll.setStyleSheet("background: transparent;")
            self.appr_container = QWidget()
            self.appr_container.setStyleSheet("background: transparent;")
            self.appr_vbox = QVBoxLayout(self.appr_container)
            self.appr_vbox.setSpacing(6)
            self.appr_vbox.addStretch(1)
            self.appr_scroll.setWidget(self.appr_container)
            lay.addWidget(self.appr_scroll, 1)
            return w

        # --- Starter View (New Chat + 3 Past Sessions + Prompt Suggestions) ---
        def _clear_chat_vbox(self) -> None:
            while self.chat_vbox.count() > 1:
                it = self.chat_vbox.takeAt(0)
                if it.widget():
                    it.widget().deleteLater()

        def _render_starter_view(self) -> None:
            self._clear_chat_vbox()
            panel = QWidget()
            panel.setProperty("is_starter", True)
            pl = QVBoxLayout(panel)
            pl.setContentsMargins(4, 4, 4, 4)
            pl.setSpacing(8)

            hdr_row = QHBoxLayout()
            lbl = QLabel("Start a chat or resume a recent session")
            lbl.setStyleSheet("color: #e2e8f0; font-size: 12px; font-weight: 700;")
            btn_nc = QPushButton("+ New Chat")
            btn_nc.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_nc.setStyleSheet(
                "background: #f59e0b; color: #0f172a; border: none; border-radius: 10px;"
                " padding: 4px 10px; font-size: 11px; font-weight: 800;"
            )
            btn_nc.clicked.connect(self._start_new_chat)
            hdr_row.addWidget(lbl, 1)
            hdr_row.addWidget(btn_nc)
            pl.addLayout(hdr_row)

            # 3 Most Recent Past Sessions
            recent = db.list_sessions(limit=3)
            if recent:
                rlbl = QLabel("RECENT SESSIONS")
                rlbl.setStyleSheet("color: #94a3b8; font-size: 10px; font-weight: 800;")
                pl.addWidget(rlbl)
                for s in recent:
                    sb = QPushButton(f"💬  {s['title'][:38]}")
                    sb.setCursor(Qt.CursorShape.PointingHandCursor)
                    sb.setStyleSheet(
                        "QPushButton { background: rgba(30,41,59,190); color: #e2e8f0; border: 1px solid #334155;"
                        " border-radius: 10px; padding: 6px 10px; text-align: left; font-size: 11px; }"
                        "QPushButton:hover { background: rgba(51,65,85,220); }"
                    )
                    sb.clicked.connect(lambda _c, sid=s["id"]: self._load_session_in_island(sid))
                    pl.addWidget(sb)

            # Prompt Suggestions (Starter Chips)
            slbl = QLabel("TRY ASKING")
            slbl.setStyleSheet("color: #94a3b8; font-size: 10px; font-weight: 800; margin-top: 2px;")
            pl.addWidget(slbl)
            for p in STARTER_PROMPTS[:4]:
                cb = QPushButton(f"⚡  {p}")
                cb.setCursor(Qt.CursorShape.PointingHandCursor)
                cb.setStyleSheet(
                    "QPushButton { background: rgba(15,23,42,200); color: #cbd5e1; border: 1px solid #334155;"
                    " border-radius: 10px; padding: 5px 10px; text-align: left; font-size: 11px; }"
                    "QPushButton:hover { background: rgba(245,158,11,45); border-color: #f59e0b; color: #f8fafc; }"
                )
                cb.clicked.connect(lambda _c, pr=p: self._submit_prompt(pr))
                pl.addWidget(cb)

            self.chat_vbox.insertWidget(0, panel)

        def _start_new_chat(self) -> None:
            sess = db.create_session("New Chat")
            self._current_session_id = sess["id"]
            self._has_initiated_chat = False
            self._animate_expand(True)
            self._switch_tab(0)
            self._render_starter_view()
            self.chat_input.setFocus()
            bus.emit(EventType.SESSION_CHANGED, {"session_id": sess["id"]}, source="island")

        def _load_session_in_island(self, session_id: str) -> None:
            self._current_session_id = session_id
            self._has_initiated_chat = True
            self._clear_chat_vbox()
            turns = db.recent_chat_turns(limit=40, app=db.session_app_key(session_id))
            if not turns:
                self._render_starter_view()
                return
            for t in turns:
                self._add_bubble(
                    t["content"],
                    kind="user" if t["role"] == "user" else "phoenix",
                    ts=t.get("ts"),
                )

        def _open_main_app(self) -> None:
            if self._main_window is None:
                self._main_window = create_main_app_window(bus, db, cfg=cfg)
            if self._main_window.isMinimized():
                self._main_window.showNormal()
            else:
                self._main_window.show()
            self._main_window.raise_()
            self._main_window.activateWindow()

        # --- Distinct Left/Right Bubbles + Avatars + Timestamps ---
        def _add_bubble(self, text: str, kind: str = "phoenix", ts: Optional[float] = None) -> QLabel:
            # Clear starter view on first real bubble
            if self.chat_vbox.count() >= 1:
                first_w = self.chat_vbox.itemAt(0).widget()
                if first_w and first_w.property("is_starter"):
                    self._clear_chat_vbox()

            row = QWidget()
            hl = QHBoxLayout(row)
            hl.setContentsMargins(0, 0, 0, 0)

            card = QFrame()
            card.setMaximumWidth(410)
            cl = QVBoxLayout(card)
            cl.setContentsMargins(10, 6, 10, 6)
            cl.setSpacing(2)

            if kind == "step":
                lbl = QLabel(text)
                lbl.setWordWrap(True)
                lbl.setStyleSheet(
                    "background: rgba(15,118,110,105); color: #99f6e4; border: 1px solid #0d9488;"
                    " border-radius: 10px; padding: 5px 9px; font-size: 11px;"
                )
                hl.addWidget(lbl)
                hl.addStretch(1)
                self.chat_vbox.insertWidget(self.chat_vbox.count() - 1, row)
                QTimer.singleShot(30, Qt.TimerType.CoarseTimer, lambda: self.chat_scroll.verticalScrollBar().setValue(self.chat_scroll.verticalScrollBar().maximum()))
                return lbl

            is_user = kind == "user"
            meta = QLabel(f"{'🧑 You' if is_user else '🔥 Phoenix'}  ·  {format_timestamp(ts)}")
            body = QLabel()
            if is_user:
                body.setTextFormat(Qt.TextFormat.PlainText)
                body.setText(text)
            else:
                body.setTextFormat(Qt.TextFormat.RichText)
                body.setText(render_markdown_latex_html(text, dark=True))
            body.setWordWrap(True)
            body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            body.setStyleSheet("font-size: 12px; background: transparent;")
            cl.addWidget(meta)
            cl.addWidget(body)

            if is_user:
                card.setStyleSheet("background: #2563eb; color: #ffffff; border-radius: 13px;")
                meta.setStyleSheet("font-size: 9px; font-weight: 700; color: #bfdbfe; background: transparent;")
                hl.addStretch(1)
                hl.addWidget(card)
            else:
                card.setStyleSheet("background: rgba(30,41,59,235); color: #f8fafc; border: 1px solid #334155; border-radius: 13px;")
                meta.setStyleSheet("font-size: 9px; font-weight: 700; color: #94a3b8; background: transparent;")
                hl.addWidget(card)
                hl.addStretch(1)

            self.chat_vbox.insertWidget(self.chat_vbox.count() - 1, row)
            QTimer.singleShot(30, Qt.TimerType.CoarseTimer, lambda: self.chat_scroll.verticalScrollBar().setValue(self.chat_scroll.verticalScrollBar().maximum()))
            return body

        def _add_error_bubble(self, message: str, retry_prompt: str) -> None:
            card = QFrame()
            card.setStyleSheet("background: rgba(239,68,68,0.18); border: 1px solid #ef4444; border-radius: 11px;")
            hl = QHBoxLayout(card)
            hl.setContentsMargins(10, 6, 10, 6)
            lbl = QLabel(f"⚠ {message}")
            lbl.setWordWrap(True)
            lbl.setStyleSheet("color: #fca5a5; font-size: 11px; background: transparent;")
            hl.addWidget(lbl, 1)
            if retry_prompt:
                btn = QPushButton("↻ Retry")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setStyleSheet("background: #ef4444; color: white; border: none; border-radius: 8px; padding: 4px 9px; font-size: 11px; font-weight: 700;")
                btn.clicked.connect(lambda _c, p=retry_prompt: self._submit_prompt(p))
                hl.addWidget(btn)
            self.chat_vbox.insertWidget(self.chat_vbox.count() - 1, card)
            QTimer.singleShot(30, Qt.TimerType.CoarseTimer, lambda: self.chat_scroll.verticalScrollBar().setValue(self.chat_scroll.verticalScrollBar().maximum()))

        def _on_send_chat(self) -> None:
            txt = self.chat_input.text().strip()
            if not txt:
                return
            self.chat_input.clear()
            self._submit_prompt(txt)

        def _submit_prompt(self, txt: str) -> None:
            self._mark_interaction()
            if not self._current_session_id:
                sess = db.create_session(txt[:48])
                self._current_session_id = sess["id"]
            self._has_initiated_chat = True
            self._add_bubble(txt, kind="user")
            self._set_mood("thinking", "Thinking...")
            bus.emit(
                EventType.USER_MESSAGE,
                {"text": txt, "session_id": self._current_session_id},
                source="island",
            )

        def _collapse_for_task(self) -> None:
            """Collapse the Island to its edge-peek / minimal pill while executing PC tasks so it never blocks or gets clicked."""
            if self._expanded:
                self._collapsed_for_task = True
                self._set_view_mode("docked" if self._dock_side else "pill", animate=True)

        def _restore_after_task(self) -> None:
            """Expand the Island back automatically once the task finishes or is stopped."""
            if self._collapsed_for_task:
                self._collapsed_for_task = False
                self._set_view_mode("expanded", animate=True)

        def _on_stop(self) -> None:
            self._busy = False
            self._set_mood("alert", "Stopped!", hold_seconds=2.5)
            self._restore_after_task()
            bus.emit(EventType.STOP_REQUESTED, {}, source="island")

        def _on_mascot_poked(self) -> None:
            self._mark_interaction()
            self._set_mood("celebrate", "Hehe! Hey Yatharth!", hold_seconds=2.5)

        def _refresh_approvals_ui(self) -> None:
            while self.appr_vbox.count() > 1:
                it = self.appr_vbox.takeAt(0)
                if it.widget():
                    it.widget().deleteLater()
            pending = db.list_pending_approvals()
            self.btn_tab_appr.setText(f"Approvals ({len(pending)})" if pending else "Approvals")
            if not pending:
                lbl = QLabel("No pending approvals.")
                lbl.setStyleSheet("color: #94a3b8; font-size: 12px; padding: 8px;")
                self.appr_vbox.insertWidget(0, lbl)
                return
            for item in pending:
                card = QFrame()
                card.setStyleSheet("background: rgba(30,41,59,235); border: 1px solid #334155; border-radius: 11px; padding: 6px;")
                vl = QVBoxLayout(card)
                vl.setSpacing(4)
                hdr = QLabel(f"{item['target']} · {item['risk_reason']}")
                hdr.setWordWrap(True)
                hdr.setStyleSheet("color: #fbbf24; font-size: 11px; font-weight: 700; background: transparent;")
                edit = QLineEdit(item["proposed_content"])
                edit.setStyleSheet("background: #0f172a; color: #f8fafc; border: 1px solid #475569; border-radius: 8px; padding: 5px;")
                vl.addWidget(hdr)
                vl.addWidget(edit)
                brow = QHBoxLayout()
                aid = item["id"]
                for lbl_txt, dec, bg in [
                    ("Approve", "APPROVED", "#22c55e"),
                    ("Always", "ALWAYS_APPROVE", "#3b82f6"),
                    ("Deny", "REJECTED", "#ef4444"),
                ]:
                    b = QPushButton(lbl_txt)
                    b.setCursor(Qt.CursorShape.PointingHandCursor)
                    b.setStyleSheet(f"background: {bg}; color: white; border: none; border-radius: 8px; padding: 4px 10px; font-size: 11px; font-weight: 700;")
                    b.clicked.connect(lambda _c, a=aid, d=dec, e=edit: self._decide_approval(a, d, e.text()))
                    brow.addWidget(b)
                vl.addLayout(brow)
                self.appr_vbox.insertWidget(self.appr_vbox.count() - 1, card)

        def _decide_approval(self, aid: str, decision: str, edited: str) -> None:
            bus.emit(EventType.APPROVAL_DECISION, {"id": aid, "decision": decision, "edited_content": edited}, source="island")
            QTimer.singleShot(120, self._refresh_approvals_ui)

        # --- Hover Edge-Peek, Dragging & Morph Animation ---
        def enterEvent(self, ev: Any) -> None:
            self._hover_collapse_timer.stop()
            if self._view_mode == "docked" and self._drag_offset is None:
                self._mark_interaction()
                self._set_view_mode("pill", animate=True)
            super().enterEvent(ev)

        def leaveEvent(self, ev: Any) -> None:
            if self._view_mode == "pill" and self._dock_side and self._drag_offset is None:
                self._hover_collapse_timer.start()
            super().leaveEvent(ev)

        def _maybe_dock_after_leave(self) -> None:
            if self._view_mode != "pill" or self._expanded or self._drag_offset is not None or not self._dock_side:
                return
            if self.frameGeometry().contains(QCursor.pos()):
                return
            self._set_view_mode("docked", animate=True)

        def mousePressEvent(self, ev: Any) -> None:
            if ev.button() == Qt.MouseButton.LeftButton:
                self._mark_interaction()
                self._hover_collapse_timer.stop()
                self._drag_offset = ev.globalPosition().toPoint() - self.frameGeometry().topLeft()
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                ev.accept()

        def mouseMoveEvent(self, ev: Any) -> None:
            if self._drag_offset is not None and (ev.buttons() & Qt.MouseButton.LeftButton):
                new_pos = ev.globalPosition().toPoint() - self._drag_offset
                self.move(new_pos)
                self._custom_center_x = new_pos.x() + self.width() // 2
                self._custom_top_y = new_pos.y()
                if self.thought_bubble.isVisible():
                    self.thought_bubble.reposition(self.frameGeometry(), self._dock_side)
                ev.accept()

        def mouseReleaseEvent(self, ev: Any) -> None:
            if ev.button() == Qt.MouseButton.LeftButton and self._drag_offset is not None:
                self._drag_offset = None
                self.setCursor(Qt.CursorShape.ArrowCursor)
                screen = QApplication.primaryScreen().availableGeometry()
                geo = self.frameGeometry()
                if geo.right() >= screen.x() + screen.width() - self.EDGE_SNAP_MARGIN:
                    self._dock_side = "right"
                    self._custom_center_x = None
                    self._custom_top_y = geo.y()
                elif geo.left() <= screen.x() + self.EDGE_SNAP_MARGIN:
                    self._dock_side = "left"
                    self._custom_center_x = None
                    self._custom_top_y = geo.y()
                else:
                    self._dock_side = None
                ev.accept()

        def mouseDoubleClickEvent(self, ev: Any) -> None:
            if ev.button() == Qt.MouseButton.LeftButton:
                self._animate_expand(not self._expanded)
                ev.accept()

        def _style_tabs(self, active_idx: int) -> None:
            for idx, btn in enumerate(self._tab_buttons):
                if idx == active_idx:
                    btn.setStyleSheet(
                        "background: rgba(245,158,11,220); color: #0f172a; border: none;"
                        " border-radius: 11px; padding: 4px 12px; font-size: 11px; font-weight: 800;"
                    )
                else:
                    btn.setStyleSheet(
                        "background: rgba(30,41,59,170); color: #cbd5e1; border: 1px solid #334155;"
                        " border-radius: 11px; padding: 4px 12px; font-size: 11px; font-weight: 600;"
                    )

        def _switch_tab(self, idx: int) -> None:
            self.stack.setCurrentIndex(idx)
            self._style_tabs(idx)
            if idx == 1:
                self._refresh_approvals_ui()

        def _apply_mode_chrome(self, mode: str) -> None:
            is_docked = (mode == "docked")
            is_expanded = (mode == "expanded")
            for w in self._pill_widgets:
                w.setVisible(not is_docked)
            self.body.setVisible(is_expanded)
            self.btn_toggle.setText("Hide" if is_expanded else "Open")
            if is_docked:
                self._root_layout.setContentsMargins(8, 4, 6, 4)
                self._top_layout.setContentsMargins(2, 0, 2, 0)
            else:
                self._root_layout.setContentsMargins(10, 4, 10, 4)
                self._top_layout.setContentsMargins(2, 0, 2, 0)

        def _target_rect(self, mode_or_expanded: Any) -> QRect:
            if isinstance(mode_or_expanded, bool):
                mode = "expanded" if mode_or_expanded else ("docked" if self._dock_side else "pill")
            else:
                mode = str(mode_or_expanded)
            screen = QApplication.primaryScreen().availableGeometry()
            if mode == "docked":
                w, h = self.DOCKED_W, self.DOCKED_H
            elif mode == "expanded":
                w, h = self.EXPANDED_W, self.EXPANDED_H
            else:
                w, h = self.COLLAPSED_W, self.COLLAPSED_H

            if self._dock_side == "right":
                x = screen.x() + screen.width() - w
                if mode == "expanded":
                    x -= 10
                    y = (self._custom_top_y if self._custom_top_y is not None else (screen.y() + screen.height() - self.DOCKED_H - 18)) - (h - self.DOCKED_H)
                else:
                    y = self._custom_top_y if self._custom_top_y is not None else (screen.y() + screen.height() - h - 18)
                y = max(screen.y() + 6, min(y, screen.y() + screen.height() - h - 6))
                return QRect(x, y, w, h)
            if self._dock_side == "left":
                x = screen.x() + (10 if mode == "expanded" else 0)
                if mode == "expanded":
                    y = (self._custom_top_y if self._custom_top_y is not None else (screen.y() + screen.height() - self.DOCKED_H - 18)) - (h - self.DOCKED_H)
                else:
                    y = self._custom_top_y if self._custom_top_y is not None else (screen.y() + screen.height() - h - 18)
                y = max(screen.y() + 6, min(y, screen.y() + screen.height() - h - 6))
                return QRect(x, y, w, h)

            cx = self._custom_center_x if self._custom_center_x is not None else (screen.x() + screen.width() - w // 2 - 10)
            y = self._custom_top_y if self._custom_top_y is not None else (screen.y() + screen.height() - h - 10)
            x = cx - w // 2
            x = max(screen.x() + 6, min(x, screen.x() + screen.width() - w - 6))
            y = max(screen.y() + 6, min(y, screen.y() + screen.height() - h - 6))
            return QRect(x, y, w, h)

        def _snap_geometry(self, expanded: bool) -> None:
            mode = "expanded" if expanded else ("docked" if self._dock_side else "pill")
            self._view_mode = mode
            self._expanded = expanded
            self._apply_mode_chrome(mode)
            rect = self._target_rect(mode)
            self.setMinimumSize(0, 0)
            self.setMaximumSize(16777215, 16777215)
            self.setGeometry(rect)
            self.update()

        def _set_view_mode(self, mode: str, animate: bool = True) -> None:
            if mode == self._view_mode:
                return
            prev_mode = self._view_mode
            self._view_mode = mode
            self._expanded = (mode == "expanded")
            self._hover_collapse_timer.stop()
            self.setMinimumSize(0, 0)
            self.setMaximumSize(16777215, 16777215)

            if mode == "expanded" and not self._has_initiated_chat:
                self._render_starter_view()

            # Hide extra widgets BEFORE shrinking to docked so Qt's layout minimumSize never blocks the animation.
            if mode == "docked" or not animate:
                self._apply_mode_chrome(mode)
            else:
                self.btn_toggle.setText("Hide" if self._expanded else "Open")
                if mode == "pill":
                    self.body.setVisible(False)

            target = self._target_rect(mode)
            if not animate:
                self.setGeometry(target)
                self.update()
                return

            if self._anim is not None:
                try:
                    self._anim.stop()
                except RuntimeError:
                    pass
            anim = QPropertyAnimation(self, b"geometry")
            anim.setDuration(170 if "docked" in (prev_mode, mode) else 240)
            anim.setStartValue(self.geometry())
            anim.setEndValue(target)
            anim.setEasingCurve(QEasingCurve.Type.OutBack if mode == "expanded" else QEasingCurve.Type.OutCubic)
            if mode != "docked":
                anim.finished.connect(lambda m=mode: self._finish_mode_transition(m))
            else:
                anim.finished.connect(self.update)
            self._anim = anim
            anim.start()
            self.update()

        def _finish_mode_transition(self, expected_mode: str) -> None:
            if self._view_mode == expected_mode:
                self._apply_mode_chrome(expected_mode)
                self.update()
                if (
                    expected_mode == "pill"
                    and self._dock_side
                    and self._drag_offset is None
                    and not self.frameGeometry().contains(QCursor.pos())
                ):
                    self._hover_collapse_timer.start()

        def _animate_expand(self, expanded: bool) -> None:
            target_mode = "expanded" if expanded else "pill"
            self._set_view_mode(target_mode, animate=True)

        def paintEvent(self, _ev: Any) -> None:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if self._view_mode == "docked" and self._dock_side == "right":
                r = self.rect().adjusted(2, 2, 26, -2)
            elif self._view_mode == "docked" and self._dock_side == "left":
                r = self.rect().adjusted(-26, 2, -2, -2)
            else:
                r = self.rect().adjusted(2, 2, -2, -2)
            rad = 20 if self._expanded else 26
            path = QPainterPath()
            path.addRoundedRect(QRectF(r), rad, rad)
            grad = QLinearGradient(0, 0, 0, r.height())
            grad.setColorAt(0.0, QColor(15, 23, 42, 242))
            grad.setColorAt(1.0, QColor(9, 13, 24, 248))
            p.fillPath(path, QBrush(grad))
            border_hex = MOOD_PRESETS.get(self._mood, MOOD_PRESETS["idle"]).accent_hex
            p.setPen(QPen(QColor(border_hex), 1.6))
            p.drawPath(path)

        # --- Mood & EventBus ---
        def _mark_interaction(self) -> None:
            self._last_interaction_ts = time.monotonic()

        def _set_mood(self, mood: str, subtitle: Optional[str] = None, hold_seconds: float = 0.0) -> None:
            preset = MOOD_PRESETS.get(mood, MOOD_PRESETS["idle"])
            self._mood = mood
            self.mascot.set_mood(mood)
            self.title_lbl.setText(preset.label)
            if subtitle is not None:
                self.sub_lbl.setText(subtitle)
            self.eq.set_state(mood in ("thinking", "working", "listening", "loading_app"), preset.accent_hex)
            if hold_seconds > 0:
                self._auto_mood_revert_at = time.monotonic() + hold_seconds
            else:
                self._auto_mood_revert_at = 0.0
            self.update()

        def _set_quick_replies(self, options: list[str]) -> None:
            while self._qr_layout.count():
                item = self._qr_layout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.deleteLater()
            items = [str(o).strip() for o in options if str(o).strip()][:4]
            if not items:
                self._qr_bar.setVisible(False)
                return
            for opt in items:
                btn = QPushButton(opt)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setStyleSheet(
                    "background: rgba(88,28,135,230); color: #f3e8ff; border: 1px solid #a855f7;"
                    " border-radius: 10px; padding: 3px 9px; font-size: 11px; font-weight: 700;"
                )
                btn.clicked.connect(lambda _c, text=opt: self._send_quick_reply(text))
                self._qr_layout.addWidget(btn)
            self._qr_layout.addStretch(1)
            self._qr_bar.setVisible(True)

        def _send_quick_reply(self, text: str) -> None:
            self._set_quick_replies([])
            self.chat_input.setText(text)
            self._on_send_chat()

        def _autonomous_mood_tick(self) -> None:
            now = time.monotonic()
            if self._busy or now < self._manual_mood_until:
                return
            if self._auto_mood_revert_at > 0 and now >= self._auto_mood_revert_at:
                self._set_mood("idle", "Ready · Drag me")
                return
            if (now - self._last_interaction_ts) >= 90.0 and self._mood != "sleepy":
                self._set_mood("sleepy", "Zzz... tap me anytime")

        def _on_thought_action(self, cmd: str, payload: dict[str, Any]) -> None:
            req = dict(payload or {})
            req["cmd"] = cmd
            bus.emit(EventType.STUDY_COMMAND, req, source="thought_bubble")

        def show_thought_bubble(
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
            if mood in MOOD_PRESETS:
                self._set_mood(mood, text[:34], hold_seconds=min(6.0, float(duration_sec)))
            self.thought_bubble.show_thought(
                text,
                self.frameGeometry(),
                self._dock_side,
                severity=severity,
                duration_sec=duration_sec,
                action_label=action_label,
                action_cmd=action_cmd,
                action_payload=action_payload,
            )

        def _seed_demo(self) -> None:
            self._animate_expand(True)

        def _on_bus_event(self, ev: Event) -> None:
            self._mark_interaction()
            if ev.type == EventType.QUICK_REPLIES:
                opts = ev.payload.get("options") or []
                self._set_quick_replies(opts)
                if opts:
                    self._animate_expand(True)
            elif ev.type == EventType.STATUS_CHANGE:
                st = str(ev.payload.get("state", "idle")).lower()
                label = str(ev.payload.get("label", "") or "").strip()
                if st in ("working", "running", "executing", "recovering", "loading_app"):
                    self._busy = True
                    self._collapse_for_task()
                elif st in ("thinking", "alert"):
                    self._busy = True
                elif st == "waiting_user":
                    self._busy = False
                    self._collapsed_for_task = False
                    self._animate_expand(True)
                elif st in ("idle", "celebrate", "sleepy"):
                    self._busy = False
                    self._restore_after_task()
                if st in MOOD_PRESETS:
                    self._set_mood(st, label or None)
                elif st in ("running", "executing"):
                    self._set_mood("working", label or "Operating your PC...")
                else:
                    self._set_mood("idle", label or "Ready · Drag me")
            elif ev.type == EventType.STOP_REQUESTED:
                self._busy = False
                self._set_mood("alert", "Stopped!", hold_seconds=2.5)
                self._restore_after_task()
            elif ev.type == EventType.NOTIFICATION:
                self._busy = True
                sender = str(ev.payload.get("sender", "someone"))
                app_name = str(ev.payload.get("app", "message")).title()
                body = str(ev.payload.get("body", ""))
                self._set_mood("alert", f"{app_name} from {sender}", hold_seconds=5.0)
                self._add_bubble(f"🔔 [{app_name}] {sender}: {body}", kind="step")
            elif ev.type == EventType.APPROVAL_REQUIRED:
                self._busy = True
                self._collapsed_for_task = False
                self._set_mood("alert", f"Draft ready for {ev.payload.get('target', 'contact')}")
                self._refresh_approvals_ui()
                self._switch_tab(1)
                self._animate_expand(True)
            elif ev.type == EventType.STEP_UPDATE:
                self._busy = True
                self._collapse_for_task()
                step_txt = str(ev.payload.get("step", ""))
                self._set_mood("working", f"Step {ev.payload.get('index', 0) + 1}: {step_txt[:22]}")
                icon = "✔" if ev.payload.get("state") == "done" else ("✖" if ev.payload.get("state") == "failed" else "▶")
                self._add_bubble(f"{icon} Step {ev.payload.get('index', 0) + 1}: {step_txt}", kind="step")
            elif ev.type == EventType.ASSISTANT_STREAM_START:
                ev_sid = ev.payload.get("session_id")
                if ev_sid and self._current_session_id and ev_sid != self._current_session_id:
                    return
                self._busy = True
                self._stream_buffer = ""
                self._stream_label = self._add_bubble("▌", kind="phoenix")
                self._set_mood("thinking", "Typing...")
            elif ev.type == EventType.ASSISTANT_STREAM_CHUNK:
                ev_sid = ev.payload.get("session_id")
                if ev_sid and self._current_session_id and ev_sid != self._current_session_id:
                    return
                chunk = str(ev.payload.get("chunk", ""))
                if chunk:
                    if self._stream_label is None:
                        self._stream_buffer = ""
                        self._stream_label = self._add_bubble("", kind="phoenix")
                    self._stream_buffer += chunk
                    self._stream_label.setText(render_markdown_latex_html(self._stream_buffer + "▌", dark=True))
                    self.chat_scroll.verticalScrollBar().setValue(self.chat_scroll.verticalScrollBar().maximum())
            elif ev.type == EventType.ASSISTANT_STREAM_END:
                self._busy = False
                ev_sid = ev.payload.get("session_id")
                if ev_sid and self._current_session_id and ev_sid != self._current_session_id:
                    self._restore_after_task()
                    return
                final_txt = str(ev.payload.get("text", "")) or self._stream_buffer
                if self._stream_label is not None:
                    self._stream_label.setText(render_markdown_latex_html(final_txt, dark=True))
                    self._stream_label = None
                elif final_txt:
                    self._add_bubble(final_txt, kind="phoenix")
                inferred = infer_mood_from_text(final_txt, is_assistant=True)
                self._set_mood(inferred[0], inferred[1], hold_seconds=4.0) if inferred else self._set_mood("idle", "Replied!")
                self._restore_after_task()
            elif ev.type == EventType.ASSISTANT_REPLY:
                self._busy = False
                ev_sid = ev.payload.get("session_id")
                if ev_sid and self._current_session_id and ev_sid != self._current_session_id:
                    self._restore_after_task()
                    return
                txt = str(ev.payload.get("text", ""))
                self._add_bubble(txt, kind="phoenix")
                inferred = infer_mood_from_text(txt, is_assistant=True)
                self._set_mood(inferred[0], inferred[1], hold_seconds=4.0) if inferred else self._set_mood("idle", "Replied!")
                self._restore_after_task()
            elif ev.type == EventType.ERROR_OCCURRED:
                self._busy = False
                ev_sid = ev.payload.get("session_id")
                if ev_sid and self._current_session_id and ev_sid != self._current_session_id:
                    self._restore_after_task()
                    return
                self._set_mood("alert", "Action failed", hold_seconds=4.0)
                self._add_error_bubble(
                    str(ev.payload.get("message", "Something went wrong.")),
                    str(ev.payload.get("retry_prompt", "")),
                )
                self._restore_after_task()
            elif ev.type == EventType.MOOD_OVERRIDE:
                m = str(ev.payload.get("mood", "idle"))
                self._manual_mood_until = time.monotonic() + 8.0
                self._set_mood(m, f"Mood: {m}")
            elif ev.type == EventType.THOUGHT_BUBBLE:
                p = ev.payload or {}
                self.show_thought_bubble(
                    str(p.get("text", "")),
                    mood=str(p.get("mood", "idle")),
                    severity=str(p.get("severity", "info")),
                    duration_sec=float(p.get("duration_sec", 6.0)),
                    action_label=str(p.get("action_label", "")),
                    action_cmd=str(p.get("action_cmd", "")),
                    action_payload=p.get("action_payload") or {},
                )
            elif ev.type == EventType.STUDY_STATUS:
                p = ev.payload or {}
                if p.get("active"):
                    self._study_timer_label = f"Studying · {p.get('formatted_timer', '00:00')}"
                    if not self._busy:
                        self.sub_lbl.setText(self._study_timer_label)
                elif p.get("paused"):
                    self._study_timer_label = f"Paused · {p.get('formatted_timer', '00:00')}"
                    if not self._busy:
                        self.sub_lbl.setText(self._study_timer_label)
                else:
                    self._study_timer_label = ""
            elif ev.type == EventType.OPEN_MAIN_APP:
                self._open_main_app()
            elif ev.type == EventType.SESSION_CHANGED and ev.source != "island":
                if not self._has_initiated_chat:
                    self._render_starter_view()

        def closeEvent(self, ev: Any) -> None:  # noqa: N802
            try:
                if hasattr(self, "thought_bubble") and self.thought_bubble is not None:
                    self.thought_bubble.close()
            except Exception:
                pass
            try:
                if self._main_window is not None:
                    self._main_window.close()
            except Exception:
                pass
            super().closeEvent(ev)

    return DynamicIslandV2()


def create_system_tray(
    island: Any,
    bus: EventBus,
    db: PhoenixDB,
    app: Optional[Any] = None,
) -> Optional[Any]:
    """Create a native Windows 11 System Tray icon for Phoenix (returns None if unavailable)."""
    if not HAS_PYQT6 or not QSystemTrayIcon.isSystemTrayAvailable():
        return None
    from phoenix_v2.ui.ui_kit import make_phoenix_tray_icon

    accent = db.get_setting("accent_color", "#f59e0b") or "#f59e0b"
    tray = QSystemTrayIcon(make_phoenix_tray_icon(accent=accent), parent=island)
    tray.setToolTip("PHOENIX v2 — AI Companion")

    menu = QMenu()
    act_open = QAction("Open Companion Hub", menu)
    act_open.triggered.connect(island._open_main_app)
    menu.addAction(act_open)

    act_island = QAction("Show / Hide Dynamic Island", menu)
    def _toggle_island() -> None:
        if island.isVisible():
            island.hide()
        else:
            island.show()
            island.raise_()
    act_island.triggered.connect(_toggle_island)
    menu.addAction(act_island)

    menu.addSeparator()
    act_study = QAction("Start Study Timer", menu)
    act_study.triggered.connect(
        lambda: bus.emit(EventType.STUDY_COMMAND, {"cmd": "start", "subject": "General Study"}, source="tray")
    )
    menu.addAction(act_study)

    menu.addSeparator()
    act_quit = QAction("Quit Phoenix", menu)
    def _quit_all() -> None:
        tray.hide()
        island.close()
        qapp = app or QApplication.instance()
        if qapp is not None:
            qapp.quit()
    act_quit.triggered.connect(_quit_all)
    menu.addAction(act_quit)

    tray.setContextMenu(menu)

    def _on_activated(reason: Any) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            island._open_main_app()

    tray.activated.connect(_on_activated)
    tray.show()
    island._tray_icon = tray
    island._tray_menu = menu
    return tray


def launch_island_ui(
    bus: EventBus,
    db: PhoenixDB,
    demo_mode: bool = False,
    cfg: Optional[PhoenixConfig] = None,
) -> None:
    """Launch the decluttered Dynamic Island v2 overlay + System Tray + on-demand Main App."""
    import os
    os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.window=false")
    app = QApplication.instance() or QApplication([])
    # Keep the Qt event loop alive when the Main App (QMainWindow) is closed or minimized to tray;
    # DynamicIslandV2 uses Qt.WindowType.Tool so Qt would otherwise auto-quit.
    app.setQuitOnLastWindowClosed(False)
    win = create_island_window(bus, db, demo_mode=demo_mode, cfg=cfg)
    tray = create_system_tray(win, bus, db, app=app)
    win.show()
    try:
        app.exec()
    finally:
        if tray is not None:
            tray.hide()
