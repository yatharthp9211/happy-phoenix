"""PHOENIX v2 Main Companion App Window (PyQt6).

Houses all full-featured workspace panels so the floating Dynamic Island stays ultra-clean:
  - Sidebar Session Management: + New Chat, conversation history list, Rename, Delete, Clear/Reset
  - Conversation Thread: distinct left/right bubbles, avatars, sender names, HH:MM timestamps,
    starter chips, named loading states, and actionable error cards with Retry
  - Approvals Inbox: Approve / Edit / Deny / Always Approve
  - Friends / Whitelist Manager (moved from Dynamic Island)
  - Memory Manager (moved from Dynamic Island)
  - Settings & Mood Controls: Dark/Light theme toggle, model picker, custom system prompt,
    Silent Draft Mode toggle, 7 mascot emotion controls, and privacy/clear-history actions
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Optional

from phoenix_v2.config import DOWNLOADS_DIR, MODELS_DIR, PhoenixConfig, TrustTier
from phoenix_v2.daemon.event_bus import Event, EventBus, EventType
from phoenix_v2.memory.db import PhoenixDB
from phoenix_v2.ui.phoenix_rig import HAS_PYQT6, MOOD_PRESETS, PhoenixRigWidget
from phoenix_v2.ui.rich_text import render_markdown_latex_html

if HAS_PYQT6:
    from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal  # type: ignore
    from PyQt6.QtWidgets import (  # type: ignore
        QCheckBox,
        QComboBox,
        QFrame,
        QHBoxLayout,
        QInputDialog,
        QLabel,
        QLineEdit,
        QMainWindow,
        QMessageBox,
        QPlainTextEdit,
        QPushButton,
        QScrollArea,
        QStackedWidget,
        QVBoxLayout,
        QWidget,
    )


STARTER_PROMPTS = [
    "Check unread WhatsApp",
    "Set brightness to 60%",
    "Set volume to 50%",
    "Check battery",
    "Find a Python tutorial on YouTube",
]

QUICK_REPLIES = [
    "Check unread WhatsApp",
    "Check battery",
    "Take a screenshot",
]


def discover_available_models() -> list[str]:
    """Scan local brain models folder and Downloads for .gguf files."""
    found: list[str] = []
    seen: set[str] = set()
    for folder in (MODELS_DIR / "brain", DOWNLOADS_DIR):
        if not folder.is_dir():
            continue
        try:
            for p in sorted(folder.glob("*.gguf"), key=lambda x: x.name.lower()):
                if "mmproj" in p.name.lower():
                    continue
                key = str(p).lower()
                if key not in seen:
                    seen.add(key)
                    found.append(str(p))
        except OSError:
            continue
    return found


def format_timestamp(ts: Optional[float] = None) -> str:
    return time.strftime("%H:%M", time.localtime(ts if ts else time.time()))


def create_main_app_window(
    bus: EventBus,
    db: PhoenixDB,
    cfg: Optional[PhoenixConfig] = None,
) -> Any:
    """Create and return the PhoenixMainWindow instance (does not start QApplication loop)."""
    if not HAS_PYQT6:
        raise RuntimeError("PyQt6 is required to open the Phoenix Main App.")

    class _MainSignalBridge(QObject):
        event_received = pyqtSignal(object)

    class PhoenixMainWindow(QMainWindow):
        def __init__(self) -> None:
            super().__init__()
            self.bus = bus
            self.db = db
            self.cfg = cfg
            self.setWindowTitle("PHOENIX — Companion Hub")
            self.resize(1040, 680)
            self.setMinimumSize(820, 540)

            self._theme = self.db.get_setting("theme", "dark") or "dark"
            self._current_session_id: Optional[str] = None
            self._stream_label: Optional[QLabel] = None
            self._stream_buffer: str = ""

            self._bridge = _MainSignalBridge()
            self._bridge.event_received.connect(self._on_bus_event)
            def _safe_emit(ev: Event) -> None:
                try:
                    self._bridge.event_received.emit(ev)
                except RuntimeError:
                    pass
            self.bus.subscribe(None, _safe_emit)

            self._build_ui()
            self._apply_theme(self._theme)
            self._refresh_sessions_list()
            self._refresh_approvals()
            self._refresh_friends()
            self._refresh_memories()

            # Select most recent session or show clean starter screen
            sessions = self.db.list_sessions(limit=1)
            if sessions:
                self._load_session(sessions[0]["id"])
            else:
                self._render_empty_chat()

        # --- UI Construction ---
        def _build_ui(self) -> None:
            central = QWidget()
            self.setCentralWidget(central)
            outer = QHBoxLayout(central)
            outer.setContentsMargins(0, 0, 0, 0)
            outer.setSpacing(0)

            # Left Sidebar
            self.sidebar = QFrame()
            self.sidebar.setFixedWidth(250)
            self.sidebar.setObjectName("Sidebar")
            sb = QVBoxLayout(self.sidebar)
            sb.setContentsMargins(12, 14, 12, 12)
            sb.setSpacing(8)

            brand_row = QHBoxLayout()
            self.rig = PhoenixRigWidget(size=34)
            brand_lbl = QLabel("PHOENIX")
            brand_lbl.setStyleSheet("font-size: 15px; font-weight: 900; letter-spacing: 0.8px;")
            brand_row.addWidget(self.rig)
            brand_row.addWidget(brand_lbl, 1)
            sb.addLayout(brand_row)

            self.btn_new_chat = QPushButton("+ New Chat")
            self.btn_new_chat.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_new_chat.setObjectName("PrimaryBtn")
            self.btn_new_chat.clicked.connect(self._start_new_chat)
            sb.addWidget(self.btn_new_chat)

            hist_hdr = QLabel("CONVERSATIONS")
            hist_hdr.setStyleSheet("font-size: 10px; font-weight: 800; color: #94a3b8; margin-top: 6px;")
            sb.addWidget(hist_hdr)

            self.sess_scroll = QScrollArea()
            self.sess_scroll.setWidgetResizable(True)
            self.sess_scroll.setFrameShape(QFrame.Shape.NoFrame)
            self.sess_container = QWidget()
            self.sess_vbox = QVBoxLayout(self.sess_container)
            self.sess_vbox.setContentsMargins(0, 0, 0, 0)
            self.sess_vbox.setSpacing(4)
            self.sess_vbox.addStretch(1)
            self.sess_scroll.setWidget(self.sess_container)
            sb.addWidget(self.sess_scroll, 1)

            nav_hdr = QLabel("WORKSPACE")
            nav_hdr.setStyleSheet("font-size: 10px; font-weight: 800; color: #94a3b8; margin-top: 4px;")
            sb.addWidget(nav_hdr)

            self._nav_buttons: list[QPushButton] = []
            nav_specs = [
                ("💬  Chat", 0),
                ("✅  Approvals", 1),
                ("👥  Friends / Whitelist", 2),
                ("🧠  Memory", 3),
                ("⚙  Settings && Mood", 4),
            ]
            for label, idx in nav_specs:
                btn = QPushButton(label)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setObjectName("NavBtn")
                btn.clicked.connect(lambda _c, i=idx: self._switch_page(i))
                sb.addWidget(btn)
                self._nav_buttons.append(btn)

            outer.addWidget(self.sidebar)

            # Right Main Stack
            self.stack = QStackedWidget()
            self.stack.addWidget(self._build_chat_page())       # 0
            self.stack.addWidget(self._build_approvals_page())  # 1
            self.stack.addWidget(self._build_friends_page())    # 2
            self.stack.addWidget(self._build_memory_page())     # 3
            self.stack.addWidget(self._build_settings_page())   # 4
            outer.addWidget(self.stack, 1)

            self._switch_page(0)

        def _build_chat_page(self) -> QWidget:
            page = QWidget()
            lay = QVBoxLayout(page)
            lay.setContentsMargins(18, 14, 18, 14)
            lay.setSpacing(10)

            # Header bar with session title + rename + clear
            hdr = QHBoxLayout()
            self.chat_title_lbl = QLabel("New Chat")
            self.chat_title_lbl.setStyleSheet("font-size: 16px; font-weight: 800;")
            self.status_badge = QLabel("Ready")
            self.status_badge.setStyleSheet(
                "background: rgba(34,197,94,0.18); color: #22c55e; border-radius: 10px; "
                "padding: 3px 10px; font-size: 11px; font-weight: 700;"
            )
            btn_rename = QPushButton("Rename")
            btn_rename.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_rename.clicked.connect(self._rename_current_session)
            btn_clear = QPushButton("Clear Chat")
            btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_clear.clicked.connect(self._clear_current_session)
            hdr.addWidget(self.chat_title_lbl)
            hdr.addWidget(self.status_badge)
            hdr.addStretch(1)
            hdr.addWidget(btn_rename)
            hdr.addWidget(btn_clear)
            lay.addLayout(hdr)

            # Conversation thread scroll area
            self.chat_scroll = QScrollArea()
            self.chat_scroll.setWidgetResizable(True)
            self.chat_scroll.setFrameShape(QFrame.Shape.NoFrame)
            self.chat_container = QWidget()
            self.chat_vbox = QVBoxLayout(self.chat_container)
            self.chat_vbox.setContentsMargins(4, 4, 4, 4)
            self.chat_vbox.setSpacing(10)
            self.chat_vbox.addStretch(1)
            self.chat_scroll.setWidget(self.chat_container)
            lay.addWidget(self.chat_scroll, 1)

            # Quick-reply chips strip
            self._qr_layout = QHBoxLayout()
            self._qr_layout.setSpacing(6)
            lay.addLayout(self._qr_layout)
            self._set_quick_replies(QUICK_REPLIES, dynamic=False)

            # Named loading indicator bar
            self.loading_lbl = QLabel("")
            self.loading_lbl.setVisible(False)
            self.loading_lbl.setStyleSheet("color: #f59e0b; font-size: 12px; font-weight: 700; padding: 2px 6px;")
            lay.addWidget(self.loading_lbl)

            # Input bar
            inp_row = QHBoxLayout()
            self.chat_input = QLineEdit()
            self.chat_input.setPlaceholderText("Ask Phoenix anything or give a PC command (e.g., set volume to 50%)...")
            self.chat_input.returnPressed.connect(self._on_send_clicked)
            btn_send = QPushButton("Send")
            btn_send.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_send.setObjectName("PrimaryBtn")
            btn_send.clicked.connect(self._on_send_clicked)
            btn_stop = QPushButton("STOP")
            btn_stop.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_stop.setStyleSheet("background: #ef4444; color: white; border: none; border-radius: 10px; padding: 8px 14px; font-weight: 800;")
            btn_stop.clicked.connect(lambda: self.bus.emit(EventType.STOP_REQUESTED, {}, source="main_app"))
            inp_row.addWidget(self.chat_input, 1)
            inp_row.addWidget(btn_send)
            inp_row.addWidget(btn_stop)
            lay.addLayout(inp_row)
            return page

        def _build_approvals_page(self) -> QWidget:
            page = QWidget()
            lay = QVBoxLayout(page)
            lay.setContentsMargins(18, 14, 18, 14)
            lay.setSpacing(10)
            title = QLabel("Approval Inbox")
            title.setStyleSheet("font-size: 17px; font-weight: 800;")
            lay.addWidget(title)

            self.appr_scroll = QScrollArea()
            self.appr_scroll.setWidgetResizable(True)
            self.appr_scroll.setFrameShape(QFrame.Shape.NoFrame)
            self.appr_container = QWidget()
            self.appr_vbox = QVBoxLayout(self.appr_container)
            self.appr_vbox.setSpacing(8)
            self.appr_vbox.addStretch(1)
            self.appr_scroll.setWidget(self.appr_container)
            lay.addWidget(self.appr_scroll, 1)
            return page

        def _build_friends_page(self) -> QWidget:
            page = QWidget()
            lay = QVBoxLayout(page)
            lay.setContentsMargins(18, 14, 18, 14)
            lay.setSpacing(10)
            title = QLabel("Friends & Contact Whitelist")
            title.setStyleSheet("font-size: 17px; font-weight: 800;")
            lay.addWidget(title)

            form = QHBoxLayout()
            self.fr_name = QLineEdit()
            self.fr_name.setPlaceholderText("Contact name (e.g. Mummy Ji)")
            self.fr_app = QComboBox()
            self.fr_app.addItems(["whatsapp", "discord", "telegram", "instagram", "email"])
            self.fr_tier = QComboBox()
            self.fr_tier.addItems([
                TrustTier.TIER_1_FRIEND.value,
                TrustTier.TIER_2_BRIEF.value,
                TrustTier.TIER_3_APPROVAL.value,
            ])
            self.fr_style = QLineEdit()
            self.fr_style.setPlaceholderText("Reply style notes (optional)")
            btn_add = QPushButton("Save Contact")
            btn_add.setObjectName("PrimaryBtn")
            btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_add.clicked.connect(self._save_friend)
            form.addWidget(self.fr_name, 2)
            form.addWidget(self.fr_app, 1)
            form.addWidget(self.fr_tier, 2)
            form.addWidget(self.fr_style, 2)
            form.addWidget(btn_add)
            lay.addLayout(form)

            self.fr_scroll = QScrollArea()
            self.fr_scroll.setWidgetResizable(True)
            self.fr_scroll.setFrameShape(QFrame.Shape.NoFrame)
            self.fr_container = QWidget()
            self.fr_vbox = QVBoxLayout(self.fr_container)
            self.fr_vbox.setSpacing(6)
            self.fr_vbox.addStretch(1)
            self.fr_scroll.setWidget(self.fr_container)
            lay.addWidget(self.fr_scroll, 1)
            return page

        def _build_memory_page(self) -> QWidget:
            page = QWidget()
            lay = QVBoxLayout(page)
            lay.setContentsMargins(18, 14, 18, 14)
            lay.setSpacing(10)
            title = QLabel("Persistent Memory")
            title.setStyleSheet("font-size: 17px; font-weight: 800;")
            lay.addWidget(title)

            row = QHBoxLayout()
            self.mem_input = QLineEdit()
            self.mem_input.setPlaceholderText("Add a fact or preference for Phoenix to remember...")
            self.mem_input.returnPressed.connect(self._add_memory)
            btn_add = QPushButton("Remember")
            btn_add.setObjectName("PrimaryBtn")
            btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_add.clicked.connect(self._add_memory)
            row.addWidget(self.mem_input, 1)
            row.addWidget(btn_add)
            lay.addLayout(row)

            self.mem_scroll = QScrollArea()
            self.mem_scroll.setWidgetResizable(True)
            self.mem_scroll.setFrameShape(QFrame.Shape.NoFrame)
            self.mem_container = QWidget()
            self.mem_vbox = QVBoxLayout(self.mem_container)
            self.mem_vbox.setSpacing(6)
            self.mem_vbox.addStretch(1)
            self.mem_scroll.setWidget(self.mem_container)
            lay.addWidget(self.mem_scroll, 1)
            return page

        def _build_settings_page(self) -> QWidget:
            page = QWidget()
            lay = QVBoxLayout(page)
            lay.setContentsMargins(18, 14, 18, 14)
            lay.setSpacing(12)
            title = QLabel("Settings, Model & Mascot Controls")
            title.setStyleSheet("font-size: 17px; font-weight: 800;")
            lay.addWidget(title)

            # Theme + Silent Draft Mode
            row1 = QHBoxLayout()
            row1.addWidget(QLabel("Theme:"))
            self.theme_combo = QComboBox()
            self.theme_combo.addItems(["dark", "light"])
            self.theme_combo.setCurrentText(self._theme)
            self.theme_combo.currentTextChanged.connect(self._on_theme_changed)
            row1.addWidget(self.theme_combo)

            self.silent_draft_cb = QCheckBox("Silent Draft Mode (never pop WhatsApp until Approved)")
            cur_silent = (
                self.db.get_setting("silent_draft_mode", "1" if (self.cfg and self.cfg.silent_draft_mode) else "0") == "1"
            )
            self.silent_draft_cb.setChecked(cur_silent)
            self.silent_draft_cb.toggled.connect(self._on_silent_draft_toggled)
            row1.addWidget(self.silent_draft_cb)
            row1.addStretch(1)
            lay.addLayout(row1)

            # Model picker
            row2 = QHBoxLayout()
            row2.addWidget(QLabel("Brain Model (.gguf):"))
            self.model_combo = QComboBox()
            models = discover_available_models()
            if not models and self.cfg and self.cfg.brain_model_path:
                models = [str(self.cfg.brain_model_path)]
            self.model_combo.addItems(models or ["(No local .gguf models found)"])
            saved_model = self.db.get_setting("selected_model", str(self.cfg.brain_model_path) if (self.cfg and self.cfg.brain_model_path) else "")
            if saved_model in models:
                self.model_combo.setCurrentText(saved_model)
            self.model_combo.currentTextChanged.connect(self._on_model_changed)
            row2.addWidget(self.model_combo, 1)
            lay.addLayout(row2)

            # Custom System Prompt
            lay.addWidget(QLabel("Custom System Instructions (appended to Phoenix's persona):"))
            self.sys_prompt_edit = QPlainTextEdit()
            self.sys_prompt_edit.setFixedHeight(96)
            self.sys_prompt_edit.setPlaceholderText("e.g., Always keep replies under 2 lines, use casual Hinglish...")
            self.sys_prompt_edit.setPlainText(self.db.get_setting("custom_system_prompt", ""))
            lay.addWidget(self.sys_prompt_edit)

            btn_save_prompt = QPushButton("Save System Instructions")
            btn_save_prompt.setObjectName("PrimaryBtn")
            btn_save_prompt.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_save_prompt.clicked.connect(self._save_custom_prompt)
            lay.addWidget(btn_save_prompt, alignment=Qt.AlignmentFlag.AlignLeft)

            # Mascot Emotion Controls (moved out of Dynamic Island!)
            lay.addWidget(QLabel("Mascot Emotion Preview (syncs live with Dynamic Island):"))
            mood_row = QHBoxLayout()
            for mood_key, emoji in [
                ("idle", "😊 Chill"),
                ("thinking", "🤔 Think"),
                ("working", "⚡ Zoom"),
                ("alert", "🔔 Alert"),
                ("sleepy", "😴 Sleepy"),
                ("celebrate", "🎉 Yay"),
                ("listening", "🎧 Vibe"),
            ]:
                b = QPushButton(emoji)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setObjectName("ChipBtn")
                b.clicked.connect(lambda _c, m=mood_key: self._trigger_mood(m))
                mood_row.addWidget(b)
            mood_row.addStretch(1)
            lay.addLayout(mood_row)

            # Privacy & Clear History
            lay.addWidget(QLabel("Privacy & Data:"))
            priv_row = QHBoxLayout()
            btn_clear_all = QPushButton("Clear All Chat History")
            btn_clear_all.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_clear_all.setStyleSheet("background: #ef4444; color: white; border: none; border-radius: 8px; padding: 7px 14px; font-weight: 700;")
            btn_clear_all.clicked.connect(self._clear_all_history)
            priv_row.addWidget(btn_clear_all)
            priv_row.addStretch(1)
            lay.addLayout(priv_row)

            lay.addStretch(1)
            return page

        # --- Theme ---
        def _apply_theme(self, theme: str) -> None:
            self._theme = theme
            if theme == "light":
                self.setStyleSheet("""
                    QMainWindow, QWidget { background: #f8fafc; color: #0f172a; font-family: 'Segoe UI', sans-serif; }
                    #Sidebar { background: #e2e8f0; border-right: 1px solid #cbd5e1; }
                    QLineEdit, QPlainTextEdit, QComboBox {
                        background: #ffffff; color: #0f172a; border: 1px solid #cbd5e1;
                        border-radius: 8px; padding: 6px 10px;
                    }
                    #PrimaryBtn {
                        background: #f59e0b; color: #0f172a; border: none; border-radius: 8px;
                        padding: 7px 14px; font-weight: 800;
                    }
                    #NavBtn {
                        background: transparent; color: #1e293b; border: none; text-align: left;
                        padding: 7px 10px; border-radius: 8px; font-weight: 600;
                    }
                    #NavBtn:hover { background: #cbd5e1; }
                    #ChipBtn {
                        background: #e2e8f0; color: #0f172a; border: 1px solid #cbd5e1;
                        border-radius: 12px; padding: 5px 10px; font-size: 11px; font-weight: 600;
                    }
                """)
            else:
                self.setStyleSheet("""
                    QMainWindow, QWidget { background: #0b1120; color: #f8fafc; font-family: 'Segoe UI', sans-serif; }
                    #Sidebar { background: #0f172a; border-right: 1px solid #1e293b; }
                    QLineEdit, QPlainTextEdit, QComboBox {
                        background: #1e293b; color: #f8fafc; border: 1px solid #334155;
                        border-radius: 8px; padding: 6px 10px;
                    }
                    #PrimaryBtn {
                        background: #f59e0b; color: #0f172a; border: none; border-radius: 8px;
                        padding: 7px 14px; font-weight: 800;
                    }
                    #NavBtn {
                        background: transparent; color: #cbd5e1; border: none; text-align: left;
                        padding: 7px 10px; border-radius: 8px; font-weight: 600;
                    }
                    #NavBtn:hover { background: #1e293b; color: #ffffff; }
                    #ChipBtn {
                        background: #1e293b; color: #e2e8f0; border: 1px solid #334155;
                        border-radius: 12px; padding: 5px 10px; font-size: 11px; font-weight: 600;
                    }
                    #ChipBtn:hover { background: #334155; }
                """)

        # --- Navigation & Sessions ---
        def _switch_page(self, idx: int) -> None:
            self.stack.setCurrentIndex(idx)
            if idx == 1:
                self._refresh_approvals()
            elif idx == 2:
                self._refresh_friends()
            elif idx == 3:
                self._refresh_memories()

        def _clear_layout(self, layout: QVBoxLayout) -> None:
            while layout.count() > 1:
                item = layout.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()

        def _refresh_sessions_list(self) -> None:
            self._clear_layout(self.sess_vbox)
            sessions = self.db.list_sessions(limit=25)
            for s in sessions:
                row_w = QWidget()
                rl = QHBoxLayout(row_w)
                rl.setContentsMargins(2, 2, 2, 2)
                rl.setSpacing(4)
                sid = s["id"]
                active = sid == self._current_session_id
                btn = QPushButton(s["title"][:24])
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setStyleSheet(
                    "background: rgba(245,158,11,0.25); color: #fbbf24; border: none; border-radius: 6px; text-align: left; padding: 5px 8px; font-weight: 700;"
                    if active
                    else "background: transparent; color: #cbd5e1; border: none; border-radius: 6px; text-align: left; padding: 5px 8px;"
                )
                btn.clicked.connect(lambda _c, s_id=sid: self._load_session(s_id))

                btn_del = QPushButton("×")
                btn_del.setFixedSize(22, 22)
                btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_del.setStyleSheet("background: transparent; color: #94a3b8; border: none; font-weight: 800;")
                btn_del.clicked.connect(lambda _c, s_id=sid: self._delete_session(s_id))

                rl.addWidget(btn, 1)
                rl.addWidget(btn_del)
                self.sess_vbox.insertWidget(self.sess_vbox.count() - 1, row_w)

        def _start_new_chat(self) -> None:
            sess = self.db.create_session("New Chat")
            self._current_session_id = sess["id"]
            self.chat_title_lbl.setText(sess["title"])
            self._render_empty_chat()
            self._refresh_sessions_list()
            self._switch_page(0)
            self.bus.emit(EventType.SESSION_CHANGED, {"session_id": sess["id"]}, source="main_app")

        def _load_session(self, session_id: str) -> None:
            self._current_session_id = session_id
            sessions = {s["id"]: s for s in self.db.list_sessions(limit=50)}
            title = sessions.get(session_id, {}).get("title", "Chat")
            self.chat_title_lbl.setText(title)
            self._clear_layout(self.chat_vbox)
            turns = self.db.recent_chat_turns(limit=80, app=self.db.session_app_key(session_id))
            if not turns:
                self._render_empty_chat()
            else:
                for t in turns:
                    self._add_message_bubble(
                        t["content"],
                        is_user=(t["role"] == "user"),
                        ts=t.get("ts"),
                    )
            self._refresh_sessions_list()
            self._switch_page(0)

        def _rename_current_session(self) -> None:
            if not self._current_session_id:
                return
            new_title, ok = QInputDialog.getText(self, "Rename Chat", "New title:", text=self.chat_title_lbl.text())
            if ok and new_title.strip():
                self.db.rename_session(self._current_session_id, new_title.strip())
                self.chat_title_lbl.setText(new_title.strip())
                self._refresh_sessions_list()
                self.bus.emit(EventType.SESSION_CHANGED, {"session_id": self._current_session_id}, source="main_app")

        def _delete_session(self, session_id: str) -> None:
            self.db.delete_session(session_id)
            if self._current_session_id == session_id:
                self._current_session_id = None
                self._render_empty_chat()
            self._refresh_sessions_list()
            self.bus.emit(EventType.SESSION_CHANGED, {"session_id": self._current_session_id}, source="main_app")

        def _clear_current_session(self) -> None:
            if self._current_session_id:
                self.db.clear_chat_history(self.db.session_app_key(self._current_session_id))
            self._render_empty_chat()

        # --- Chat Rendering ---
        def _render_empty_chat(self) -> None:
            self._clear_layout(self.chat_vbox)
            box = QWidget()
            bl = QVBoxLayout(box)
            bl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            bl.setSpacing(10)
            hdr = QLabel("What should we tackle next?")
            hdr.setStyleSheet("font-size: 18px; font-weight: 800;")
            hdr.setAlignment(Qt.AlignmentFlag.AlignCenter)
            bl.addWidget(hdr)

            chips_row = QHBoxLayout()
            chips_row.setSpacing(8)
            for p in STARTER_PROMPTS:
                b = QPushButton(p)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setObjectName("ChipBtn")
                b.clicked.connect(lambda _c, pr=p: self._send_prompt(pr))
                chips_row.addWidget(b)
            bl.addLayout(chips_row)
            self.chat_vbox.insertWidget(0, box)

        def _add_message_bubble(self, text: str, is_user: bool, ts: Optional[float] = None) -> QLabel:
            # Remove starter welcome screen if present
            if self.chat_vbox.count() == 2:
                first_w = self.chat_vbox.itemAt(0).widget()
                if first_w and first_w.property("is_bubble") is None:
                    self._clear_layout(self.chat_vbox)

            row = QWidget()
            row.setProperty("is_bubble", True)
            hl = QHBoxLayout(row)
            hl.setContentsMargins(0, 0, 0, 0)

            card = QFrame()
            card.setObjectName("BubbleCard")
            card.setMaximumWidth(640)
            cl = QVBoxLayout(card)
            cl.setContentsMargins(12, 8, 12, 8)
            cl.setSpacing(4)

            meta = QLabel(f"{'🧑 Yatharth' if is_user else '🔥 Phoenix'}  ·  {format_timestamp(ts)}")
            meta.setStyleSheet("font-size: 10px; font-weight: 700; color: #94a3b8; background: transparent; border: none;")
            body = QLabel()
            if is_user:
                body.setTextFormat(Qt.TextFormat.PlainText)
                body.setText(text)
            else:
                body.setTextFormat(Qt.TextFormat.RichText)
                body.setText(render_markdown_latex_html(text, dark=(self._theme != "light")))
            body.setWordWrap(True)
            body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            body.setStyleSheet("font-size: 13px; background: transparent; border: none;")
            cl.addWidget(meta)
            cl.addWidget(body)

            if is_user:
                card.setStyleSheet("QFrame#BubbleCard { background: #2563eb; color: #ffffff; border: none; border-radius: 14px; }")
                meta.setStyleSheet("font-size: 10px; font-weight: 700; color: #bfdbfe; background: transparent; border: none;")
                body.setStyleSheet("font-size: 13px; color: #ffffff; background: transparent; border: none;")
                hl.addStretch(1)
                hl.addWidget(card)
            else:
                card.setStyleSheet(
                    "QFrame#BubbleCard { background: #ffffff; color: #0f172a; border: 1px solid #cbd5e1; border-radius: 14px; }"
                    if self._theme == "light"
                    else "QFrame#BubbleCard { background: #1e293b; color: #f8fafc; border: 1px solid #334155; border-radius: 14px; }"
                )
                hl.addWidget(card)
                hl.addStretch(1)

            self.chat_vbox.insertWidget(self.chat_vbox.count() - 1, row)
            QTimer.singleShot(30, Qt.TimerType.CoarseTimer, lambda: self.chat_scroll.verticalScrollBar().setValue(self.chat_scroll.verticalScrollBar().maximum()))
            return body

        def _add_error_card(self, message: str, retry_prompt: str) -> None:
            card = QFrame()
            card.setProperty("is_bubble", True)
            card.setStyleSheet("background: rgba(239,68,68,0.16); border: 1px solid #ef4444; border-radius: 12px;")
            hl = QHBoxLayout(card)
            hl.setContentsMargins(12, 8, 12, 8)
            lbl = QLabel(f"⚠ {message}")
            lbl.setWordWrap(True)
            lbl.setStyleSheet("color: #fca5a5; font-size: 12px; background: transparent;")
            hl.addWidget(lbl, 1)
            if retry_prompt:
                btn = QPushButton("↻ Retry")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setStyleSheet("background: #ef4444; color: white; border: none; border-radius: 8px; padding: 5px 12px; font-weight: 700;")
                btn.clicked.connect(lambda _c, p=retry_prompt: self._send_prompt(p))
                hl.addWidget(btn)
            self.chat_vbox.insertWidget(self.chat_vbox.count() - 1, card)
            QTimer.singleShot(30, Qt.TimerType.CoarseTimer, lambda: self.chat_scroll.verticalScrollBar().setValue(self.chat_scroll.verticalScrollBar().maximum()))

        def _on_send_clicked(self) -> None:
            txt = self.chat_input.text().strip()
            if not txt:
                return
            self.chat_input.clear()
            self._send_prompt(txt)

        def _send_prompt(self, txt: str) -> None:
            if not self._current_session_id:
                sess = self.db.create_session(txt[:48])
                self._current_session_id = sess["id"]
                self.chat_title_lbl.setText(sess["title"])
                self._refresh_sessions_list()
            elif self.chat_title_lbl.text() == "New Chat":
                self.db.rename_session(self._current_session_id, txt[:48])
                self.chat_title_lbl.setText(txt[:48])
            self._add_message_bubble(txt, is_user=True)
            self.bus.emit(
                EventType.USER_MESSAGE,
                {"text": txt, "session_id": self._current_session_id},
                source="main_app",
            )
            self._refresh_sessions_list()

        # --- Approvals / Friends / Memory / Settings Handlers ---
        def _refresh_approvals(self) -> None:
            self._clear_layout(self.appr_vbox)
            pending = self.db.list_pending_approvals()
            if len(self._nav_buttons) > 1:
                self._nav_buttons[1].setText(f"✅  Approvals ({len(pending)})" if pending else "✅  Approvals")
            if not pending:
                lbl = QLabel("No pending approvals right now.")
                lbl.setStyleSheet("color: #94a3b8; font-size: 13px;")
                self.appr_vbox.insertWidget(0, lbl)
                return
            for item in pending:
                card = QFrame()
                card.setStyleSheet("background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 8px;")
                vl = QVBoxLayout(card)
                vl.addWidget(QLabel(f"Target: {item['target']}  ·  {item['risk_reason']}"))
                edit = QLineEdit(item["proposed_content"])
                vl.addWidget(edit)
                brow = QHBoxLayout()
                aid = item["id"]
                for label, dec, bg in [
                    ("Approve", "APPROVED", "#22c55e"),
                    ("Always Approve", "ALWAYS_APPROVE", "#3b82f6"),
                    ("Deny", "REJECTED", "#ef4444"),
                ]:
                    b = QPushButton(label)
                    b.setCursor(Qt.CursorShape.PointingHandCursor)
                    b.setStyleSheet(f"background: {bg}; color: white; border: none; border-radius: 7px; padding: 5px 12px; font-weight: 700;")
                    b.clicked.connect(
                        lambda _c, a=aid, d=dec, e=edit: self._decide_approval(a, d, e.text())
                    )
                    brow.addWidget(b)
                brow.addStretch(1)
                vl.addLayout(brow)
                self.appr_vbox.insertWidget(self.appr_vbox.count() - 1, card)

        def _decide_approval(self, aid: str, decision: str, edited: str) -> None:
            self.bus.emit(
                EventType.APPROVAL_DECISION,
                {"id": aid, "decision": decision, "edited_content": edited},
                source="main_app",
            )
            QTimer.singleShot(120, self._refresh_approvals)

        def _save_friend(self) -> None:
            name = self.fr_name.text().strip()
            if not name:
                return
            self.db.upsert_contact(
                name,
                app=self.fr_app.currentText(),
                trust_tier=TrustTier(self.fr_tier.currentText()),
                style_notes=self.fr_style.text().strip(),
            )
            self.fr_name.clear()
            self.fr_style.clear()
            self._refresh_friends()

        def _refresh_friends(self) -> None:
            self._clear_layout(self.fr_vbox)
            contacts = self.db.list_contacts(limit=50)
            if not contacts:
                lbl = QLabel("No whitelisted contacts yet.")
                lbl.setStyleSheet("color: #94a3b8;")
                self.fr_vbox.insertWidget(0, lbl)
                return
            for c in contacts:
                row = QFrame()
                row.setStyleSheet("background: #1e293b; border-radius: 8px; padding: 6px;")
                hl = QHBoxLayout(row)
                hl.addWidget(QLabel(f"{c['name']} ({c['app']}) — {c['trust_tier']}"), 1)
                btn = QPushButton("Remove")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda _c, n=c["name"], a=c["app"]: self._delete_friend(n, a))
                hl.addWidget(btn)
                self.fr_vbox.insertWidget(self.fr_vbox.count() - 1, row)

        def _delete_friend(self, name: str, app: str) -> None:
            self.db.delete_contact(name, app)
            self._refresh_friends()

        def _add_memory(self) -> None:
            txt = self.mem_input.text().strip()
            if not txt:
                return
            self.db.add_memory_unique(txt, tags="manual")
            self.mem_input.clear()
            self._refresh_memories()

        def _refresh_memories(self) -> None:
            self._clear_layout(self.mem_vbox)
            mems = self.db.recent_memories(limit=40)
            if not mems:
                lbl = QLabel("No saved memories yet.")
                lbl.setStyleSheet("color: #94a3b8;")
                self.mem_vbox.insertWidget(0, lbl)
                return
            for m in mems:
                row = QFrame()
                row.setStyleSheet("background: #1e293b; border-radius: 8px; padding: 6px;")
                hl = QHBoxLayout(row)
                lbl = QLabel(m["summary"])
                lbl.setWordWrap(True)
                hl.addWidget(lbl, 1)
                btn = QPushButton("×")
                btn.setFixedSize(24, 24)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda _c, mid=int(m["id"]): self._delete_memory(mid))
                hl.addWidget(btn)
                self.mem_vbox.insertWidget(self.mem_vbox.count() - 1, row)

        def _delete_memory(self, mid: int) -> None:
            self.db.delete_memory(mid)
            self._refresh_memories()

        def _on_theme_changed(self, theme: str) -> None:
            self.db.set_setting("theme", theme)
            self._apply_theme(theme)
            self.bus.emit(EventType.SETTINGS_CHANGED, {"theme": theme}, source="main_app")

        def _on_silent_draft_toggled(self, checked: bool) -> None:
            self.db.set_setting("silent_draft_mode", "1" if checked else "0")
            if self.cfg is not None:
                self.cfg.silent_draft_mode = bool(checked)
            self.bus.emit(EventType.SETTINGS_CHANGED, {"silent_draft_mode": bool(checked)}, source="main_app")

        def _on_model_changed(self, path_str: str) -> None:
            if path_str and Path(path_str).is_file():
                self.db.set_setting("selected_model", path_str)
                if self.cfg is not None:
                    self.cfg.brain_model_path = Path(path_str)
                self.bus.emit(EventType.SETTINGS_CHANGED, {"selected_model": path_str}, source="main_app")

        def _save_custom_prompt(self) -> None:
            txt = self.sys_prompt_edit.toPlainText().strip()
            self.db.set_setting("custom_system_prompt", txt)
            self.status_badge.setText("Instructions saved")
            self.bus.emit(EventType.SETTINGS_CHANGED, {"custom_system_prompt": txt}, source="main_app")

        def _trigger_mood(self, mood: str) -> None:
            self.rig.set_mood(mood)
            self.bus.emit(EventType.MOOD_OVERRIDE, {"mood": mood}, source="main_app")

        def _clear_all_history(self) -> None:
            ans = QMessageBox.question(
                self,
                "Clear All Chat History",
                "Delete all saved chat sessions and conversation messages? (Your persistent memories and friends stay safe.)",
            )
            if ans == QMessageBox.StandardButton.Yes:
                self.db.clear_all_sessions()
                self._current_session_id = None
                self._render_empty_chat()
                self._refresh_sessions_list()
                self.bus.emit(EventType.SESSION_CHANGED, {"session_id": None}, source="main_app")

        def _set_quick_replies(self, options: list[str], *, dynamic: bool = False) -> None:
            while self._qr_layout.count():
                item = self._qr_layout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.deleteLater()
            items = [str(o).strip() for o in options if str(o).strip()][:5] if options else list(QUICK_REPLIES)
            is_dyn = bool(dynamic and options)
            for prompt in items:
                chip = QPushButton(prompt)
                chip.setCursor(Qt.CursorShape.PointingHandCursor)
                chip.setObjectName("ChipBtn")
                if is_dyn:
                    chip.setStyleSheet(
                        "background: #581c87; color: #f3e8ff; border: 1px solid #a855f7;"
                        " border-radius: 12px; padding: 5px 12px; font-weight: 700;"
                    )
                chip.clicked.connect(lambda _c, p=prompt: self._send_prompt(p))
                self._qr_layout.addWidget(chip)
            self._qr_layout.addStretch(1)

        # --- EventBus Sync ---
        def _on_bus_event(self, ev: Event) -> None:
            if ev.type == EventType.QUICK_REPLIES:
                ev_sid = ev.payload.get("session_id")
                if self._current_session_id and ev_sid and ev_sid != self._current_session_id:
                    return
                opts = ev.payload.get("options") or []
                self._set_quick_replies(opts, dynamic=bool(opts))
            elif ev.type == EventType.STATUS_CHANGE:
                st = str(ev.payload.get("state", "idle")).lower()
                label = str(ev.payload.get("label", "") or "").strip()
                if st == "waiting_user":
                    self.loading_lbl.setText(f"💬 {label or 'Waiting for your reply...'}")
                    self.loading_lbl.setVisible(True)
                    self.status_badge.setText(label or "Waiting for you...")
                    self.rig.set_mood("waiting_user")
                elif st == "loading_app":
                    self.loading_lbl.setText(f"⏳ {label or 'Waiting for app to load...'}")
                    self.loading_lbl.setVisible(True)
                    self.status_badge.setText(label or "Loading app...")
                    self.rig.set_mood("loading_app")
                elif st in ("thinking", "working", "running", "executing"):
                    self.loading_lbl.setText(f"⏳ {label or 'Thinking...'}")
                    self.loading_lbl.setVisible(True)
                    self.status_badge.setText(label or "Working...")
                    self.rig.set_mood("thinking" if st == "thinking" else "working")
                else:
                    self.loading_lbl.setVisible(False)
                    self.status_badge.setText("Ready")
                    self.rig.set_mood("idle")
            elif ev.type == EventType.ASSISTANT_STREAM_START:
                ev_sid = ev.payload.get("session_id")
                if self._current_session_id and ev_sid != self._current_session_id:
                    return
                self._stream_buffer = ""
                self._stream_label = self._add_message_bubble("▌", is_user=False)
            elif ev.type == EventType.ASSISTANT_STREAM_CHUNK:
                ev_sid = ev.payload.get("session_id")
                if self._current_session_id and ev_sid != self._current_session_id:
                    return
                chunk = str(ev.payload.get("chunk", ""))
                if chunk:
                    if self._stream_label is None:
                        self._stream_buffer = ""
                        self._stream_label = self._add_message_bubble("", is_user=False)
                    self._stream_buffer += chunk
                    self._stream_label.setText(render_markdown_latex_html(self._stream_buffer + "▌", dark=(self._theme != "light")))
            elif ev.type == EventType.ASSISTANT_STREAM_END:
                ev_sid = ev.payload.get("session_id")
                if self._current_session_id and ev_sid != self._current_session_id:
                    self._refresh_sessions_list()
                    return
                final_txt = str(ev.payload.get("text", "")) or self._stream_buffer
                if self._stream_label is not None:
                    self._stream_label.setText(render_markdown_latex_html(final_txt, dark=(self._theme != "light")))
                    self._stream_label = None
                elif final_txt:
                    self._add_message_bubble(final_txt, is_user=False)
                self._refresh_sessions_list()
            elif ev.type == EventType.ASSISTANT_REPLY:
                ev_sid = ev.payload.get("session_id")
                if self._current_session_id and ev_sid != self._current_session_id:
                    self._refresh_sessions_list()
                    return
                txt = str(ev.payload.get("text", ""))
                if txt:
                    self._add_message_bubble(txt, is_user=False)
                self._refresh_sessions_list()
            elif ev.type == EventType.ERROR_OCCURRED:
                ev_sid = ev.payload.get("session_id")
                if self._current_session_id and ev_sid and ev_sid != self._current_session_id:
                    return
                self._add_error_card(
                    str(ev.payload.get("message", "Something went wrong.")),
                    str(ev.payload.get("retry_prompt", "")),
                )
            elif ev.type == EventType.APPROVAL_REQUIRED:
                self._refresh_approvals()
            elif ev.type == EventType.SESSION_CHANGED and ev.source != "main_app":
                self._refresh_sessions_list()

    return PhoenixMainWindow()
