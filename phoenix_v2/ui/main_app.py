"""PHOENIX v2.4 Main Companion Hub Window (PyQt6).

Flagship 3-pane AI Companion & Agent Hub with cohesive Light and Dark modes (0 MB Chromium):
  - Left Sidebar: Phoenix mascot + v2.4 header, + New Agent Task CTA, Workspace nav with live
    Approvals count badge, Active Tasks & Conversations list, and Phoenix Companion mini-card
  - Top Telemetry & Mode Bar: live status pill, RAM/battery readout, Autonomous/Assisted/Manual
    mode switcher, 1-click Light/Dark theme toggle, Inspector toggle, and Settings shortcut
  - Center Workspace: Chat (Markdown/LaTeX bubbles, mid-chat quick-reply chips, named loading bar),
    Approvals Inbox, Friends / Contact Whitelist (with tier badges & style notes), Memory & Knowledge
    Base, and Settings & Mood (all 9 mascot emotions including waiting_user and loading_app)
  - Right Live Inspector Rail: Live Screen & Target preview/capture, inline Pending Agent Actions
    (1-click Approve/Deny), and Connected Tools & Integrations status
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Optional

from phoenix_v2.config import DOWNLOADS_DIR, MODELS_DIR, PhoenixConfig, TrustTier
from phoenix_v2.daemon.event_bus import Event, EventBus, EventType
from phoenix_v2.daemon.study_guard import format_duration_hms
from phoenix_v2.memory.db import PhoenixDB
from phoenix_v2.ui.phoenix_rig import HAS_PYQT6, MOOD_PRESETS, PhoenixRigWidget
from phoenix_v2.ui.rich_text import render_markdown_latex_html
from phoenix_v2.ui.ui_kit import apply_windows11_backdrop, make_icon_pixmap, make_vector_icon

if HAS_PYQT6:
    from PyQt6.QtCore import QEvent, QObject, QSize, Qt, QTimer, pyqtSignal  # type: ignore
    from PyQt6.QtGui import QColor, QImage, QPixmap  # type: ignore
    from PyQt6.QtWidgets import (  # type: ignore
        QCheckBox,
        QColorDialog,
        QComboBox,
        QFrame,
        QGraphicsDropShadowEffect,
        QGridLayout,
        QHBoxLayout,
        QInputDialog,
        QLabel,
        QLineEdit,
        QMainWindow,
        QMessageBox,
        QPlainTextEdit,
        QPushButton,
        QScrollArea,
        QSizePolicy,
        QStackedWidget,
        QVBoxLayout,
        QWidget,
    )


STARTER_PROMPTS = [
    "Read my screen",
    "Check unread WhatsApp",
    "Set brightness to 60%",
    "Set volume to 50%",
    "Check battery",
]

QUICK_REPLIES = [
    "Check unread WhatsApp",
    "Check battery",
    "Take a screenshot",
]

DEFAULT_ACCENT_COLOR = "#f59e0b"

ACCENT_PRESETS: list[tuple[str, str]] = [
    ("Amber", "#f59e0b"),
    ("Cobalt", "#3b82f6"),
    ("Violet", "#8b5cf6"),
    ("Emerald", "#10b981"),
    ("Rose", "#f43f5e"),
    ("Cyan", "#06b6d4"),
    ("Coral", "#f97316"),
    ("Slate", "#64748b"),
]

THEME_PALETTES: dict[str, dict[str, str]] = {
    "light": {
        "window_bg": "#eef2f7",
        "sidebar_bg": "#f8fafc",
        "topbar_bg": "#ffffff",
        "card_bg": "#ffffff",
        "card_grad_top": "#ffffff",
        "card_grad_bot": "#fbfdff",
        "card_alt_bg": "#f1f5f9",
        "card_top_hi": "#ffffff",
        "border": "#dde4ee",
        "border_strong": "#cbd5e1",
        "border_bevel": "#c2ccd9",
        "text_primary": "#0f172a",
        "text_secondary": "#475569",
        "text_muted": "#64748b",
        "accent": "#f59e0b",
        "accent_hover": "#d97706",
        "accent_text": "#0f172a",
        "accent_soft_bg": "rgba(245, 158, 11, 0.14)",
        "accent_soft_text": "#92400e",
        "nav_active_bg": "#ffffff",
        "nav_hover_bg": "#eef2f7",
        "session_active_bg": "#ffffff",
        "session_active_text": "#0f172a",
        "user_bubble_bg": "#2563eb",
        "user_bubble_text": "#ffffff",
        "user_meta_text": "#dbeafe",
        "bot_bubble_bg": "#ffffff",
        "bot_bubble_text": "#0f172a",
        "bot_bubble_border": "#dde4ee",
        "input_bg": "#ffffff",
        "ghost_top": "#ffffff",
        "ghost_bot": "#f1f5f9",
        "ghost_hover": "#e8eef6",
        "ghost_pressed": "#dde6f1",
        "chip_bg": "#ffffff",
        "chip_bot": "#f1f5f9",
        "chip_border": "#d5dde8",
        "chip_hover_bg": "#e9eff7",
        "dyn_chip_bg": "#f3e8ff",
        "dyn_chip_text": "#6b21a8",
        "dyn_chip_border": "#c084fc",
        "status_ok_bg": "#dcfce7",
        "status_ok_text": "#15803d",
        "status_warn_bg": "#fef3c7",
        "status_warn_text": "#b45309",
        "status_info_bg": "#e0e7ff",
        "status_info_text": "#3730a3",
        "error_bg": "#fef2f2",
        "error_border": "#fca5a5",
        "error_text": "#b91c1c",
        "seg_bg": "#e6ecf4",
        "seg_active_bg": "#ffffff",
        "badge_bg": "#ef4444",
        "badge_text": "#ffffff",
        "scrollbar_handle": "#c2ccd9",
    },
    "dark": {
        "window_bg": "#070d19",
        "sidebar_bg": "#0d1424",
        "topbar_bg": "#101828",
        "card_bg": "#141e31",
        "card_grad_top": "#18243a",
        "card_grad_bot": "#111a2b",
        "card_alt_bg": "#1b273d",
        "card_top_hi": "#2b3c58",
        "border": "#1f2d45",
        "border_strong": "#334663",
        "border_bevel": "#090f1c",
        "text_primary": "#f8fafc",
        "text_secondary": "#cbd5e1",
        "text_muted": "#94a3b8",
        "accent": "#f59e0b",
        "accent_hover": "#fbbf24",
        "accent_text": "#0f172a",
        "accent_soft_bg": "rgba(245, 158, 11, 0.18)",
        "accent_soft_text": "#fbbf24",
        "nav_active_bg": "#1a263c",
        "nav_hover_bg": "#152033",
        "session_active_bg": "#1a263c",
        "session_active_text": "#fbbf24",
        "user_bubble_bg": "#2563eb",
        "user_bubble_text": "#ffffff",
        "user_meta_text": "#bfdbfe",
        "bot_bubble_bg": "#141e31",
        "bot_bubble_text": "#f8fafc",
        "bot_bubble_border": "#263650",
        "input_bg": "#111a2b",
        "ghost_top": "#1f2d45",
        "ghost_bot": "#162134",
        "ghost_hover": "#273854",
        "ghost_pressed": "#121b2b",
        "chip_bg": "#1c2940",
        "chip_bot": "#152033",
        "chip_border": "#2f415e",
        "chip_hover_bg": "#263754",
        "dyn_chip_bg": "#3b0764",
        "dyn_chip_text": "#f3e8ff",
        "dyn_chip_border": "#a855f7",
        "status_ok_bg": "rgba(34, 197, 94, 0.16)",
        "status_ok_text": "#4ade80",
        "status_warn_bg": "rgba(245, 158, 11, 0.18)",
        "status_warn_text": "#fbbf24",
        "status_info_bg": "rgba(99, 102, 241, 0.22)",
        "status_info_text": "#a5b4fc",
        "error_bg": "rgba(239, 68, 68, 0.14)",
        "error_border": "#ef4444",
        "error_text": "#fca5a5",
        "seg_bg": "#0c1322",
        "seg_active_bg": "#1c2940",
        "badge_bg": "#ef4444",
        "badge_text": "#ffffff",
        "scrollbar_handle": "#334663",
    },
}


def normalize_hex_color(value: Optional[str], fallback: str = DEFAULT_ACCENT_COLOR) -> str:
    """Normalize a #RRGGBB hex string without regex; return fallback if invalid."""
    raw = str(value or "").strip().lower()
    if raw.startswith("#"):
        raw = raw[1:]
    if len(raw) == 6 and all(ch in "0123456789abcdef" for ch in raw):
        return f"#{raw}"
    return fallback


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = normalize_hex_color(hex_color)[1:]
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _mix_rgb(rgb: tuple[int, int, int], target: tuple[int, int, int], weight: float) -> str:
    w = max(0.0, min(1.0, float(weight)))
    r = int(round(rgb[0] * (1.0 - w) + target[0] * w))
    g = int(round(rgb[1] * (1.0 - w) + target[1] * w))
    b = int(round(rgb[2] * (1.0 - w) + target[2] * w))
    return f"#{r:02x}{g:02x}{b:02x}"


def build_accent_tokens(accent_color: Optional[str], theme: str) -> dict[str, str]:
    """Derive high-contrast gradient, bevel, soft-tint, and text tokens from any accent hex."""
    base = normalize_hex_color(accent_color)
    r, g, b = _hex_to_rgb(base)
    is_light = str(theme).strip().lower() == "light"

    lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
    accent_text = "#0f172a" if lum > 0.60 else "#ffffff"

    accent_light = _mix_rgb((r, g, b), (255, 255, 255), 0.16)
    accent_dark = _mix_rgb((r, g, b), (0, 0, 0), 0.20)
    accent_hover_top = _mix_rgb((r, g, b), (255, 255, 255), 0.25)
    accent_hover_bot = _mix_rgb((r, g, b), (255, 255, 255), 0.06) if not is_light else _mix_rgb((r, g, b), (0, 0, 0), 0.06)
    accent_pressed = _mix_rgb((r, g, b), (0, 0, 0), 0.24)
    accent_soft_bg = f"rgba({r}, {g}, {b}, {0.13 if is_light else 0.19})"
    accent_soft_border = f"rgba({r}, {g}, {b}, {0.34 if is_light else 0.42})"
    accent_soft_text = _mix_rgb((r, g, b), (0, 0, 0), 0.34) if is_light else _mix_rgb((r, g, b), (255, 255, 255), 0.30)

    return {
        "accent": base,
        "accent_light": accent_light,
        "accent_dark": accent_dark,
        "accent_hover": accent_hover_bot,
        "accent_hover_top": accent_hover_top,
        "accent_hover_bot": accent_hover_bot,
        "accent_pressed": accent_pressed,
        "accent_text": accent_text,
        "accent_soft_bg": accent_soft_bg,
        "accent_soft_border": accent_soft_border,
        "accent_soft_text": accent_soft_text,
        "session_active_text": accent_soft_text if not is_light else "#0f172a",
    }


def get_theme_palette(theme: str, accent_color: Optional[str] = None) -> dict[str, str]:
    """Return the normalized palette dictionary for 'light' or 'dark' with dynamic accent tokens."""
    norm_theme = "light" if str(theme).strip().lower() == "light" else "dark"
    pal = dict(THEME_PALETTES[norm_theme])
    pal.update(build_accent_tokens(accent_color or DEFAULT_ACCENT_COLOR, norm_theme))
    return pal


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


def _read_telemetry_summary() -> str:
    """Lightweight non-blocking system RAM & battery summary (0 VRAM)."""
    parts: list[str] = []
    try:
        from phoenix_v2.daemon.windows_sense import get_battery_status, get_system_ram_gb

        used, _avail, total = get_system_ram_gb()
        if total > 0:
            parts.append(f"RAM: {used:.1f} / {total:.0f} GB")
        batt = get_battery_status()
        if isinstance(batt, dict) and batt.get("percent") is not None:
            plug = " (Charging)" if batt.get("plugged_in") else ""
            parts.append(f"Battery: {batt['percent']}%{plug}")
    except Exception:
        pass
    parts.append("Local · Connected")
    return "  ·  ".join(parts)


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
            self.setWindowTitle("PHOENIX — AI Companion & Agent Hub")
            self.resize(1220, 760)
            self.setMinimumSize(900, 580)

            self._theme = (self.db.get_setting("theme", "dark") or "dark").strip().lower()
            if self._theme not in THEME_PALETTES:
                self._theme = "dark"
            self._accent_color = normalize_hex_color(self.db.get_setting("accent_color", DEFAULT_ACCENT_COLOR))
            self._backdrop = (self.db.get_setting("window_backdrop", "acrylic") or "acrylic").strip().lower()
            self._shadow_targets: list[tuple[Any, int, int]] = []
            self._accent_swatch_buttons: dict[str, QPushButton] = {}
            self._nav_icon_names: list[str] = []
            self._tool_icon_badges: list[tuple[QLabel, str]] = []
            self._current_session_id: Optional[str] = None
            self._stream_label: Optional[QLabel] = None
            self._stream_buffer: str = ""
            self._active_page_idx: int = 0
            self._inspector_visible: bool = True
            self._last_qr_options: list[str] = list(QUICK_REPLIES)
            self._last_qr_dynamic: bool = False
            self._status_state: str = "idle"
            self._status_text: str = "Ready · Monitoring Screen 1"

            cur_silent = (
                self.db.get_setting(
                    "silent_draft_mode",
                    "1" if (self.cfg and self.cfg.silent_draft_mode) else "0",
                )
                == "1"
            )
            saved_mode = self.db.get_setting("agent_mode", "")
            if saved_mode in ("autonomous", "assisted", "manual"):
                self._agent_mode = saved_mode
            else:
                self._agent_mode = "assisted" if cur_silent else "autonomous"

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
            self._update_mode_buttons()
            self._refresh_sessions_list()
            self._refresh_approvals()
            self._refresh_friends()
            self._refresh_memories()
            self._refresh_telemetry()

            self._telemetry_timer = QTimer(self)
            self._telemetry_timer.setInterval(8000)
            self._telemetry_timer.timeout.connect(self._refresh_telemetry)
            self._telemetry_timer.start()

            # Select most recent session or show clean starter screen
            sessions = self.db.list_sessions(limit=1)
            if sessions:
                self._load_session(sessions[0]["id"])
            else:
                self._render_empty_chat()

        def showEvent(self, event: Any) -> None:  # noqa: N802
            super().showEvent(event)
            self._apply_native_backdrop()
            try:
                if hasattr(self, "_telemetry_timer") and not self._telemetry_timer.isActive():
                    self._telemetry_timer.start(4000)
            except Exception:
                pass

        def changeEvent(self, event: Any) -> None:  # noqa: N802
            if event.type() == QEvent.Type.WindowStateChange and self.isMinimized():
                # Minimize cleanly to the Windows System Tray (leaving the Island visible)
                QTimer.singleShot(0, self.hide)
            super().changeEvent(event)

        def closeEvent(self, event: Any) -> None:  # noqa: N802
            try:
                if hasattr(self, "_telemetry_timer") and self._telemetry_timer.isActive():
                    self._telemetry_timer.stop()
            except Exception:
                pass
            event.ignore()
            self.hide()

        def _pal(self) -> dict[str, str]:
            return get_theme_palette(self._theme, self._accent_color)

        def _apply_native_backdrop(self) -> None:
            try:
                p = self._pal()
                apply_windows11_backdrop(
                    int(self.winId()),
                    dark=(self._theme != "light"),
                    caption_hex=p["topbar_bg"],
                    text_hex=p["text_primary"],
                    border_hex=p["border"],
                    backdrop=self._backdrop,
                )
            except Exception:
                pass

        def _refresh_icons(self) -> None:
            p = self._pal()
            icon_sz = QSize(15, 15)
            if hasattr(self, "btn_new_chat"):
                self.btn_new_chat.setIcon(make_vector_icon("plus", p["accent_text"], 15))
                self.btn_new_chat.setIconSize(icon_sz)
            if hasattr(self, "btn_theme_toggle"):
                is_light = self._theme == "light"
                self.btn_theme_toggle.setText("Dark" if is_light else "Light")
                self.btn_theme_toggle.setIcon(make_vector_icon("moon" if is_light else "sun", p["text_primary"], 15))
                self.btn_theme_toggle.setIconSize(icon_sz)
            if hasattr(self, "btn_inspector_toggle"):
                self.btn_inspector_toggle.setIcon(make_vector_icon("panel_right", p["text_primary"], 15))
                self.btn_inspector_toggle.setIconSize(icon_sz)
            if hasattr(self, "btn_top_settings"):
                self.btn_top_settings.setIcon(make_vector_icon("sliders", p["text_primary"], 15))
                self.btn_top_settings.setIconSize(icon_sz)
            if hasattr(self, "btn_recap"):
                self.btn_recap.setIcon(make_vector_icon("refresh", p["text_primary"], 14))
                self.btn_recap.setIconSize(QSize(14, 14))
            if hasattr(self, "btn_read_screen"):
                self.btn_read_screen.setIcon(make_vector_icon("screen", p["accent_text"], 14))
                self.btn_read_screen.setIconSize(QSize(14, 14))
            if hasattr(self, "btn_send"):
                self.btn_send.setIcon(make_vector_icon("send", p["accent_text"], 14))
                self.btn_send.setIconSize(QSize(14, 14))
            if hasattr(self, "btn_stop"):
                self.btn_stop.setIcon(make_vector_icon("stop", "#ffffff", 13))
                self.btn_stop.setIconSize(QSize(13, 13))
            if hasattr(self, "btn_custom_accent"):
                self.btn_custom_accent.setIcon(make_vector_icon("palette", p["text_primary"], 14))
                self.btn_custom_accent.setIconSize(QSize(14, 14))
            for lbl, icon_name in self._tool_icon_badges:
                try:
                    lbl.setPixmap(make_icon_pixmap(icon_name, p["accent_soft_text"], 15))
                    lbl.setStyleSheet(
                        f"background: {p['accent_soft_bg']}; border: 1px solid {p['accent_soft_border']}; "
                        f"border-radius: 8px;"
                    )
                except RuntimeError:
                    continue

        def _add_elevation(self, widget: QWidget, blur: int = 18, y_offset: int = 4) -> None:
            eff = QGraphicsDropShadowEffect(widget)
            eff.setBlurRadius(blur)
            eff.setOffset(0, y_offset)
            eff.setColor(QColor(15, 23, 42, 26) if self._theme == "light" else QColor(0, 0, 0, 115))
            widget.setGraphicsEffect(eff)
            self._shadow_targets.append((widget, blur, y_offset))

        def _refresh_shadows(self) -> None:
            alive: list[tuple[Any, int, int]] = []
            col = QColor(15, 23, 42, 26) if self._theme == "light" else QColor(0, 0, 0, 115)
            for w, blur, y_off in self._shadow_targets:
                try:
                    eff = w.graphicsEffect()
                    if isinstance(eff, QGraphicsDropShadowEffect):
                        eff.setBlurRadius(blur)
                        eff.setOffset(0, y_off)
                        eff.setColor(col)
                    alive.append((w, blur, y_off))
                except RuntimeError:
                    continue
            self._shadow_targets = alive

        # --- UI Construction ---
        def _build_ui(self) -> None:
            central = QWidget()
            central.setObjectName("RootWindow")
            self.setCentralWidget(central)
            outer = QHBoxLayout(central)
            outer.setContentsMargins(0, 0, 0, 0)
            outer.setSpacing(0)

            # 1. Left Sidebar
            self.sidebar = QFrame()
            self.sidebar.setFixedWidth(252)
            self.sidebar.setObjectName("Sidebar")
            sb = QVBoxLayout(self.sidebar)
            sb.setContentsMargins(14, 16, 14, 14)
            sb.setSpacing(10)

            # Brand header
            brand_row = QHBoxLayout()
            brand_row.setSpacing(10)
            self.rig = PhoenixRigWidget(size=38)
            brand_text = QVBoxLayout()
            brand_text.setContentsMargins(0, 0, 0, 0)
            brand_text.setSpacing(1)
            brand_lbl = QLabel("PHOENIX")
            brand_lbl.setObjectName("BrandTitle")
            brand_sub = QLabel("Companion Hub · v2.4")
            brand_sub.setObjectName("MutedLabel")
            brand_text.addWidget(brand_lbl)
            brand_text.addWidget(brand_sub)
            brand_row.addWidget(self.rig)
            brand_row.addLayout(brand_text, 1)
            sb.addLayout(brand_row)

            # Primary CTA
            self.btn_new_chat = QPushButton("  New Agent Task")
            self.btn_new_chat.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_new_chat.setObjectName("PrimaryBtn")
            self.btn_new_chat.setMinimumHeight(38)
            self.btn_new_chat.clicked.connect(self._start_new_chat)
            self._add_elevation(self.btn_new_chat, blur=14, y_offset=3)
            sb.addWidget(self.btn_new_chat)

            # Workspace Nav
            nav_hdr = QLabel("WORKSPACE")
            nav_hdr.setObjectName("SectionKicker")
            sb.addWidget(nav_hdr)

            self._nav_buttons: list[QPushButton] = []
            self._nav_icon_names = []
            self.appr_badge_lbl = QLabel("0")
            self.appr_badge_lbl.setObjectName("CountBadge")
            self.appr_badge_lbl.setVisible(False)
            self.appr_badge_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

            nav_specs = [
                ("chat", "  Agent Chat", 0),
                ("check_circle", "  Approvals Pending", 1),
                ("users", "  Friends / Whitelist", 2),
                ("brain", "  Memory && Knowledge", 3),
                ("sliders", "  Settings && Mood", 4),
                ("book_open", "  Study && Focus", 5),
            ]
            for icon_name, label, idx in nav_specs:
                self._nav_icon_names.append(icon_name)
                if idx == 1:
                    row_w = QWidget()
                    row_w.setObjectName("TransparentRow")
                    rl = QHBoxLayout(row_w)
                    rl.setContentsMargins(0, 0, 0, 0)
                    rl.setSpacing(4)
                    btn = QPushButton(label)
                    btn.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn.setObjectName("NavBtn")
                    btn.clicked.connect(lambda _c, i=idx: self._switch_page(i))
                    rl.addWidget(btn, 1)
                    rl.addWidget(self.appr_badge_lbl)
                    sb.addWidget(row_w)
                    self._nav_buttons.append(btn)
                else:
                    btn = QPushButton(label)
                    btn.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn.setObjectName("NavBtn")
                    btn.clicked.connect(lambda _c, i=idx: self._switch_page(i))
                    sb.addWidget(btn)
                    self._nav_buttons.append(btn)

            # Active Tasks & Conversations
            hist_hdr = QLabel("ACTIVE TASKS & CONVERSATIONS")
            hist_hdr.setObjectName("SectionKicker")
            sb.addWidget(hist_hdr)

            self.sess_scroll = QScrollArea()
            self.sess_scroll.setWidgetResizable(True)
            self.sess_scroll.setFrameShape(QFrame.Shape.NoFrame)
            self.sess_scroll.setObjectName("SidebarScroll")
            self.sess_container = QWidget()
            self.sess_container.setObjectName("SidebarScrollContent")
            self.sess_vbox = QVBoxLayout(self.sess_container)
            self.sess_vbox.setContentsMargins(0, 0, 0, 0)
            self.sess_vbox.setSpacing(4)
            self.sess_vbox.addStretch(1)
            self.sess_scroll.setWidget(self.sess_container)
            sb.addWidget(self.sess_scroll, 1)

            # Bottom Phoenix Companion Mini-Card
            self.companion_card = QFrame()
            self.companion_card.setObjectName("CompanionCard")
            self._add_elevation(self.companion_card, blur=14, y_offset=3)
            cc_lay = QHBoxLayout(self.companion_card)
            cc_lay.setContentsMargins(10, 8, 10, 8)
            cc_lay.setSpacing(8)
            self.mini_rig = PhoenixRigWidget(size=28)
            cc_txt = QVBoxLayout()
            cc_txt.setContentsMargins(0, 0, 0, 0)
            cc_txt.setSpacing(1)
            cc_title = QLabel("Phoenix Companion")
            cc_title.setObjectName("CardSubTitle")
            self.companion_status_lbl = QLabel("Monitoring Screen 1")
            self.companion_status_lbl.setObjectName("MutedLabel")
            cc_txt.addWidget(cc_title)
            cc_txt.addWidget(self.companion_status_lbl)
            cc_lay.addWidget(self.mini_rig)
            cc_lay.addLayout(cc_txt, 1)
            sb.addWidget(self.companion_card)

            outer.addWidget(self.sidebar)

            # 2. Right Shell (Top Bar + Center/Inspector Split)
            right_shell = QWidget()
            right_shell.setObjectName("MainArea")
            rs_lay = QVBoxLayout(right_shell)
            rs_lay.setContentsMargins(0, 0, 0, 0)
            rs_lay.setSpacing(0)

            rs_lay.addWidget(self._build_top_bar())

            body_row = QHBoxLayout()
            body_row.setContentsMargins(0, 0, 0, 0)
            body_row.setSpacing(0)

            # Center Stacked Workspace
            self.stack = QStackedWidget()
            self.stack.setObjectName("CenterStack")
            self.stack.addWidget(self._build_chat_page())       # 0
            self.stack.addWidget(self._build_approvals_page())  # 1
            self.stack.addWidget(self._build_friends_page())    # 2
            self.stack.addWidget(self._build_memory_page())     # 3
            self.stack.addWidget(self._build_settings_page())   # 4
            self.stack.addWidget(self._build_study_page())      # 5
            body_row.addWidget(self.stack, 1)

            # Right Live Inspector Rail
            self.inspector_rail = self._build_inspector_rail()
            body_row.addWidget(self.inspector_rail)

            rs_lay.addLayout(body_row, 1)
            outer.addWidget(right_shell, 1)

            self._switch_page(0)

        def _build_top_bar(self) -> QFrame:
            bar = QFrame()
            bar.setObjectName("TopBar")
            bar.setFixedHeight(60)
            hl = QHBoxLayout(bar)
            hl.setContentsMargins(18, 8, 18, 8)
            hl.setSpacing(12)

            # Left: Status pill + Telemetry
            st_col = QVBoxLayout()
            st_col.setContentsMargins(0, 0, 0, 0)
            st_col.setSpacing(2)
            self.status_badge = QLabel("● Ready · Monitoring Screen 1")
            self.status_badge.setObjectName("StatusPill")
            self.status_badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            self.telemetry_lbl = QLabel("Local · Connected")
            self.telemetry_lbl.setObjectName("TelemetryLabel")
            st_col.addWidget(self.status_badge)
            st_col.addWidget(self.telemetry_lbl)
            hl.addLayout(st_col)

            hl.addStretch(1)

            # Center: Segmented Mode Switcher
            seg_frame = QFrame()
            seg_frame.setObjectName("SegmentedWrap")
            seg_lay = QHBoxLayout(seg_frame)
            seg_lay.setContentsMargins(3, 3, 3, 3)
            seg_lay.setSpacing(2)
            self._mode_buttons: dict[str, QPushButton] = {}
            for key, label in [
                ("autonomous", "Autonomous Mode"),
                ("assisted", "Assisted Mode"),
                ("manual", "Manual"),
            ]:
                b = QPushButton(label)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setObjectName("SegBtn")
                b.clicked.connect(lambda _c, m=key: self._set_agent_mode(m))
                seg_lay.addWidget(b)
                self._mode_buttons[key] = b
            hl.addWidget(seg_frame)

            hl.addStretch(1)

            # Right: Quick Theme Toggle + Inspector Toggle + Settings
            self.btn_theme_toggle = QPushButton("Light")
            self.btn_theme_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_theme_toggle.setObjectName("GhostBtn")
            self.btn_theme_toggle.clicked.connect(self._toggle_theme_quick)
            hl.addWidget(self.btn_theme_toggle)

            self.btn_inspector_toggle = QPushButton(" Inspector")
            self.btn_inspector_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_inspector_toggle.setObjectName("GhostBtn")
            self.btn_inspector_toggle.clicked.connect(self._toggle_inspector)
            hl.addWidget(self.btn_inspector_toggle)

            self.btn_top_settings = QPushButton(" Settings")
            self.btn_top_settings.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_top_settings.setObjectName("GhostBtn")
            self.btn_top_settings.clicked.connect(lambda: self._switch_page(4))
            hl.addWidget(self.btn_top_settings)
            return bar

        def _build_inspector_rail(self) -> QFrame:
            rail = QFrame()
            rail.setObjectName("InspectorRail")
            rail.setFixedWidth(274)
            rl = QVBoxLayout(rail)
            rl.setContentsMargins(12, 14, 14, 14)
            rl.setSpacing(12)

            # Card 1: Live Screen & Target
            scr_card = QFrame()
            scr_card.setObjectName("Card")
            self._add_elevation(scr_card, blur=18, y_offset=4)
            sc_lay = QVBoxLayout(scr_card)
            sc_lay.setContentsMargins(12, 10, 12, 10)
            sc_lay.setSpacing(8)
            sc_hdr = QLabel("Live Screen & Target")
            sc_hdr.setObjectName("CardTitle")
            sc_lay.addWidget(sc_hdr)

            self.screen_preview_lbl = QLabel("Active Display Ready\nClick Re-capture for live preview")
            self.screen_preview_lbl.setObjectName("ScreenPreview")
            self.screen_preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.screen_preview_lbl.setFixedHeight(124)
            self.screen_preview_lbl.setWordWrap(True)
            sc_lay.addWidget(self.screen_preview_lbl)

            sc_btns = QHBoxLayout()
            sc_btns.setSpacing(6)
            self.btn_recap = QPushButton(" Re-capture")
            self.btn_recap.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_recap.setObjectName("GhostBtn")
            self.btn_recap.clicked.connect(self._capture_screen_preview)
            self.btn_read_screen = QPushButton(" Read Screen")
            self.btn_read_screen.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_read_screen.setObjectName("PrimaryBtn")
            self.btn_read_screen.clicked.connect(lambda: self._send_prompt("Read my screen"))
            sc_btns.addWidget(self.btn_recap, 1)
            sc_btns.addWidget(self.btn_read_screen, 1)
            sc_lay.addLayout(sc_btns)
            rl.addWidget(scr_card)

            # Card 2: Pending Agent Actions
            act_card = QFrame()
            act_card.setObjectName("Card")
            self._add_elevation(act_card, blur=18, y_offset=4)
            ac_lay = QVBoxLayout(act_card)
            ac_lay.setContentsMargins(12, 10, 12, 10)
            ac_lay.setSpacing(8)
            ac_hdr = QLabel("Pending Agent Actions")
            ac_hdr.setObjectName("CardTitle")
            ac_lay.addWidget(ac_hdr)
            self.rail_appr_vbox = QVBoxLayout()
            self.rail_appr_vbox.setContentsMargins(0, 0, 0, 0)
            self.rail_appr_vbox.setSpacing(6)
            self.rail_appr_vbox.addStretch(1)
            ac_lay.addLayout(self.rail_appr_vbox)
            rl.addWidget(act_card)

            # Card 3: Connected Tools & Integrations
            tools_card = QFrame()
            tools_card.setObjectName("Card")
            self._add_elevation(tools_card, blur=18, y_offset=4)
            tc_lay = QVBoxLayout(tools_card)
            tc_lay.setContentsMargins(12, 10, 12, 10)
            tc_lay.setSpacing(9)
            tc_hdr = QLabel("Connected Tools & Integrations")
            tc_hdr.setObjectName("CardTitle")
            tc_lay.addWidget(tc_hdr)

            self._tool_icon_badges = []
            tool_items = [
                ("eye", "Vision Sidecar", "Qwen3-VL · Ready"),
                ("chat", "WhatsApp Driver", "Connected"),
                ("globe", "Browser / Chrome", "Active"),
                ("terminal", "System Shell", "RAM Guard Active"),
            ]
            for icon_name, name, status in tool_items:
                row = QHBoxLayout()
                row.setSpacing(10)
                ic = QLabel()
                ic.setFixedSize(28, 28)
                ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
                self._tool_icon_badges.append((ic, icon_name))
                txt_col = QVBoxLayout()
                txt_col.setContentsMargins(0, 0, 0, 0)
                txt_col.setSpacing(1)
                n_lbl = QLabel(name)
                n_lbl.setObjectName("CardSubTitle")
                s_lbl = QLabel(status)
                s_lbl.setObjectName("ToolStatusOk")
                txt_col.addWidget(n_lbl)
                txt_col.addWidget(s_lbl)
                row.addWidget(ic)
                row.addLayout(txt_col, 1)
                tc_lay.addLayout(row)

            rl.addWidget(tools_card)
            rl.addStretch(1)
            return rail

        def _build_chat_page(self) -> QWidget:
            page = QWidget()
            page.setObjectName("PageWidget")
            lay = QVBoxLayout(page)
            lay.setContentsMargins(18, 14, 16, 14)
            lay.setSpacing(10)

            # Header bar with session title + rename + clear
            hdr = QHBoxLayout()
            hdr.setSpacing(8)
            title_col = QVBoxLayout()
            title_col.setContentsMargins(0, 0, 0, 0)
            title_col.setSpacing(2)
            self.chat_title_lbl = QLabel("New Chat")
            self.chat_title_lbl.setObjectName("PageTitle")
            self.chat_subtitle_lbl = QLabel("Local Windows 11 Agent · Zero-cloud execution")
            self.chat_subtitle_lbl.setObjectName("MutedLabel")
            title_col.addWidget(self.chat_title_lbl)
            title_col.addWidget(self.chat_subtitle_lbl)
            hdr.addLayout(title_col, 1)

            btn_rename = QPushButton("Rename")
            btn_rename.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_rename.setObjectName("GhostBtn")
            btn_rename.clicked.connect(self._rename_current_session)
            btn_clear = QPushButton("Clear Chat")
            btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_clear.setObjectName("GhostBtn")
            btn_clear.clicked.connect(self._clear_current_session)
            hdr.addWidget(btn_rename)
            hdr.addWidget(btn_clear)
            lay.addLayout(hdr)

            # Conversation thread scroll area
            self.chat_scroll = QScrollArea()
            self.chat_scroll.setWidgetResizable(True)
            self.chat_scroll.setFrameShape(QFrame.Shape.NoFrame)
            self.chat_scroll.setObjectName("TransparentScroll")
            self.chat_container = QWidget()
            self.chat_container.setObjectName("PageWidget")
            self.chat_vbox = QVBoxLayout(self.chat_container)
            self.chat_vbox.setContentsMargins(2, 4, 6, 4)
            self.chat_vbox.setSpacing(12)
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
            self.loading_lbl.setObjectName("LoadingBanner")
            lay.addWidget(self.loading_lbl)

            # Bottom Composer Card
            composer = QFrame()
            composer.setObjectName("ComposerCard")
            self._add_elevation(composer, blur=20, y_offset=4)
            inp_row = QHBoxLayout(composer)
            inp_row.setContentsMargins(10, 8, 10, 8)
            inp_row.setSpacing(8)
            self.chat_input = QLineEdit()
            self.chat_input.setObjectName("ComposerInput")
            self.chat_input.setPlaceholderText(
                'Ask Phoenix anything or give a PC command (e.g., "read my screen" or "set volume to 50%")...'
            )
            self.chat_input.returnPressed.connect(self._on_send_clicked)
            self.btn_send = QPushButton(" Send")
            self.btn_send.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_send.setObjectName("PrimaryBtn")
            self.btn_send.clicked.connect(self._on_send_clicked)
            self.btn_stop = QPushButton(" Stop")
            self.btn_stop.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_stop.setObjectName("DangerBtn")
            self.btn_stop.clicked.connect(lambda: self.bus.emit(EventType.STOP_REQUESTED, {}, source="main_app"))
            inp_row.addWidget(self.chat_input, 1)
            inp_row.addWidget(self.btn_send)
            inp_row.addWidget(self.btn_stop)
            lay.addWidget(composer)
            return page

        def _build_approvals_page(self) -> QWidget:
            page = QWidget()
            page.setObjectName("PageWidget")
            lay = QVBoxLayout(page)
            lay.setContentsMargins(20, 16, 20, 16)
            lay.setSpacing(12)

            title = QLabel("Approval Inbox")
            title.setObjectName("PageTitle")
            sub = QLabel("Review, edit, or approve drafts and desktop actions before Phoenix executes them.")
            sub.setObjectName("MutedLabel")
            lay.addWidget(title)
            lay.addWidget(sub)

            self.appr_scroll = QScrollArea()
            self.appr_scroll.setWidgetResizable(True)
            self.appr_scroll.setFrameShape(QFrame.Shape.NoFrame)
            self.appr_scroll.setObjectName("TransparentScroll")
            self.appr_container = QWidget()
            self.appr_container.setObjectName("PageWidget")
            self.appr_vbox = QVBoxLayout(self.appr_container)
            self.appr_vbox.setContentsMargins(0, 0, 4, 0)
            self.appr_vbox.setSpacing(10)
            self.appr_vbox.addStretch(1)
            self.appr_scroll.setWidget(self.appr_container)
            lay.addWidget(self.appr_scroll, 1)
            return page

        def _build_friends_page(self) -> QWidget:
            page = QWidget()
            page.setObjectName("PageWidget")
            lay = QVBoxLayout(page)
            lay.setContentsMargins(20, 16, 20, 16)
            lay.setSpacing(12)

            title = QLabel("Friends & Contact Whitelist")
            title.setObjectName("PageTitle")
            sub = QLabel("Control who Phoenix can reply to automatically vs. ask your approval first, plus per-contact tone notes.")
            sub.setObjectName("MutedLabel")
            lay.addWidget(title)
            lay.addWidget(sub)

            form_card = QFrame()
            form_card.setObjectName("Card")
            form = QHBoxLayout(form_card)
            form.setContentsMargins(12, 10, 12, 10)
            form.setSpacing(8)
            self.fr_name = QLineEdit()
            self.fr_name.setPlaceholderText("Contact name (e.g. Papa, Mummy Ji)")
            self.fr_app = QComboBox()
            self.fr_app.addItems(["whatsapp", "snapchat", "discord", "telegram", "instagram", "email"])
            self.fr_tier = QComboBox()
            self.fr_tier.addItems([
                TrustTier.TIER_1_FRIEND.value,
                TrustTier.TIER_2_BRIEF.value,
                TrustTier.TIER_3_APPROVAL.value,
            ])
            self.fr_style = QLineEdit()
            self.fr_style.setPlaceholderText("Reply style notes (e.g. Respectful, use 'aap')")
            btn_add = QPushButton("Save Contact")
            btn_add.setObjectName("PrimaryBtn")
            btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_add.clicked.connect(self._save_friend)
            form.addWidget(self.fr_name, 2)
            form.addWidget(self.fr_app, 1)
            form.addWidget(self.fr_tier, 2)
            form.addWidget(self.fr_style, 2)
            form.addWidget(btn_add)
            lay.addWidget(form_card)

            self.fr_scroll = QScrollArea()
            self.fr_scroll.setWidgetResizable(True)
            self.fr_scroll.setFrameShape(QFrame.Shape.NoFrame)
            self.fr_scroll.setObjectName("TransparentScroll")
            self.fr_container = QWidget()
            self.fr_container.setObjectName("PageWidget")
            self.fr_vbox = QVBoxLayout(self.fr_container)
            self.fr_vbox.setContentsMargins(0, 0, 4, 0)
            self.fr_vbox.setSpacing(8)
            self.fr_vbox.addStretch(1)
            self.fr_scroll.setWidget(self.fr_container)
            lay.addWidget(self.fr_scroll, 1)
            return page

        def _build_memory_page(self) -> QWidget:
            page = QWidget()
            page.setObjectName("PageWidget")
            lay = QVBoxLayout(page)
            lay.setContentsMargins(20, 16, 20, 16)
            lay.setSpacing(12)

            title = QLabel("Memory & Knowledge Base")
            title.setObjectName("PageTitle")
            sub = QLabel("Persistent facts and preferences Phoenix recalls across conversations.")
            sub.setObjectName("MutedLabel")
            lay.addWidget(title)
            lay.addWidget(sub)

            add_card = QFrame()
            add_card.setObjectName("Card")
            row = QHBoxLayout(add_card)
            row.setContentsMargins(12, 10, 12, 10)
            row.setSpacing(8)
            self.mem_input = QLineEdit()
            self.mem_input.setPlaceholderText("Add a fact or preference for Phoenix to remember...")
            self.mem_input.returnPressed.connect(self._add_memory)
            btn_add = QPushButton("Remember")
            btn_add.setObjectName("PrimaryBtn")
            btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_add.clicked.connect(self._add_memory)
            row.addWidget(self.mem_input, 1)
            row.addWidget(btn_add)
            lay.addWidget(add_card)

            self.mem_scroll = QScrollArea()
            self.mem_scroll.setWidgetResizable(True)
            self.mem_scroll.setFrameShape(QFrame.Shape.NoFrame)
            self.mem_scroll.setObjectName("TransparentScroll")
            self.mem_container = QWidget()
            self.mem_container.setObjectName("PageWidget")
            self.mem_vbox = QVBoxLayout(self.mem_container)
            self.mem_vbox.setContentsMargins(0, 0, 4, 0)
            self.mem_vbox.setSpacing(8)
            self.mem_vbox.addStretch(1)
            self.mem_scroll.setWidget(self.mem_container)
            lay.addWidget(self.mem_scroll, 1)
            return page

        def _build_settings_page(self) -> QWidget:
            outer_scroll = QScrollArea()
            outer_scroll.setWidgetResizable(True)
            outer_scroll.setFrameShape(QFrame.Shape.NoFrame)
            outer_scroll.setObjectName("TransparentScroll")

            page = QWidget()
            page.setObjectName("PageWidget")
            lay = QVBoxLayout(page)
            lay.setContentsMargins(20, 16, 20, 16)
            lay.setSpacing(14)

            title = QLabel("Settings, Model & Mascot Controls")
            title.setObjectName("PageTitle")
            sub = QLabel("Appearance, local GGUF brain selection, custom persona rules, and live mascot emotions.")
            sub.setObjectName("MutedLabel")
            lay.addWidget(title)
            lay.addWidget(sub)

            # Appearance & Safety Card
            c1 = QFrame()
            c1.setObjectName("Card")
            self._add_elevation(c1, blur=18, y_offset=4)
            c1_lay = QVBoxLayout(c1)
            c1_lay.setContentsMargins(16, 14, 16, 14)
            c1_lay.setSpacing(12)
            c1_hdr = QLabel("Appearance & Safety")
            c1_hdr.setObjectName("CardTitle")
            c1_lay.addWidget(c1_hdr)

            row1 = QHBoxLayout()
            row1.setSpacing(12)
            row1.addWidget(QLabel("Theme:"))
            self.theme_combo = QComboBox()
            self.theme_combo.addItems(["dark", "light"])
            self.theme_combo.setCurrentText(self._theme)
            self.theme_combo.currentTextChanged.connect(self._on_theme_changed)
            row1.addWidget(self.theme_combo)

            row1.addWidget(QLabel("Backdrop:"))
            self.backdrop_combo = QComboBox()
            self.backdrop_combo.addItems(["acrylic", "mica", "tabbed", "none"])
            self.backdrop_combo.setCurrentText(self._backdrop if self._backdrop in ("acrylic", "mica", "tabbed", "none") else "acrylic")
            self.backdrop_combo.currentTextChanged.connect(self._on_backdrop_changed)
            row1.addWidget(self.backdrop_combo)

            self.silent_draft_cb = QCheckBox("Silent Draft Mode (never pop WhatsApp until Approved)")
            cur_silent = (
                self.db.get_setting(
                    "silent_draft_mode",
                    "1" if (self.cfg and self.cfg.silent_draft_mode) else "0",
                )
                == "1"
            )
            self.silent_draft_cb.setChecked(cur_silent)
            self.silent_draft_cb.toggled.connect(self._on_silent_draft_toggled)
            row1.addWidget(self.silent_draft_cb)
            row1.addStretch(1)
            c1_lay.addLayout(row1)

            # Custom Accent Color Row
            accent_row = QHBoxLayout()
            accent_row.setSpacing(8)
            accent_row.addWidget(QLabel("Accent Color:"))
            self._accent_swatch_buttons = {}
            for name, hex_code in ACCENT_PRESETS:
                sw = QPushButton("")
                sw.setFixedSize(26, 26)
                sw.setToolTip(f"{name} ({hex_code})")
                sw.setCursor(Qt.CursorShape.PointingHandCursor)
                sw.clicked.connect(lambda _c, hx=hex_code: self._on_accent_changed(hx))
                accent_row.addWidget(sw)
                self._accent_swatch_buttons[hex_code] = sw

            self.btn_custom_accent = QPushButton(" Custom...")
            self.btn_custom_accent.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_custom_accent.setObjectName("GhostBtn")
            self.btn_custom_accent.clicked.connect(self._pick_custom_accent)
            accent_row.addWidget(self.btn_custom_accent)

            self.accent_hex_lbl = QLabel(self._accent_color.upper())
            self.accent_hex_lbl.setObjectName("MutedLabel")
            accent_row.addWidget(self.accent_hex_lbl)
            accent_row.addStretch(1)
            c1_lay.addLayout(accent_row)
            lay.addWidget(c1)

            # Brain Model & Custom Persona Card
            c2 = QFrame()
            c2.setObjectName("Card")
            self._add_elevation(c2, blur=18, y_offset=4)
            c2_lay = QVBoxLayout(c2)
            c2_lay.setContentsMargins(14, 12, 14, 12)
            c2_lay.setSpacing(10)
            c2_hdr = QLabel("Local Brain & Persona Instructions")
            c2_hdr.setObjectName("CardTitle")
            c2_lay.addWidget(c2_hdr)

            row2 = QHBoxLayout()
            row2.addWidget(QLabel("Brain Model (.gguf):"))
            self.model_combo = QComboBox()
            models = discover_available_models()
            if not models and self.cfg and self.cfg.brain_model_path:
                models = [str(self.cfg.brain_model_path)]
            self.model_combo.addItems(models or ["(No local .gguf models found)"])
            saved_model = self.db.get_setting(
                "selected_model",
                str(self.cfg.brain_model_path) if (self.cfg and self.cfg.brain_model_path) else "",
            )
            if saved_model in models:
                self.model_combo.setCurrentText(saved_model)
            self.model_combo.currentTextChanged.connect(self._on_model_changed)
            row2.addWidget(self.model_combo, 1)
            c2_lay.addLayout(row2)

            c2_lay.addWidget(QLabel("Custom System Instructions (appended to Phoenix's persona):"))
            self.sys_prompt_edit = QPlainTextEdit()
            self.sys_prompt_edit.setFixedHeight(92)
            self.sys_prompt_edit.setPlaceholderText("e.g., Always keep replies under 2 lines, use casual Hinglish...")
            self.sys_prompt_edit.setPlainText(self.db.get_setting("custom_system_prompt", ""))
            c2_lay.addWidget(self.sys_prompt_edit)

            btn_save_prompt = QPushButton("Save System Instructions")
            btn_save_prompt.setObjectName("PrimaryBtn")
            btn_save_prompt.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_save_prompt.clicked.connect(self._save_custom_prompt)
            c2_lay.addWidget(btn_save_prompt, alignment=Qt.AlignmentFlag.AlignLeft)
            lay.addWidget(c2)

            # Mascot Emotion Preview Card (all 9 moods, zero emoji)
            c3 = QFrame()
            c3.setObjectName("Card")
            self._add_elevation(c3, blur=18, y_offset=4)
            c3_lay = QVBoxLayout(c3)
            c3_lay.setContentsMargins(14, 12, 14, 12)
            c3_lay.setSpacing(10)
            c3_hdr = QLabel("Mascot Emotion Preview (syncs live with Dynamic Island)")
            c3_hdr.setObjectName("CardTitle")
            c3_lay.addWidget(c3_hdr)

            mood_grid = QGridLayout()
            mood_grid.setSpacing(8)
            mood_specs = [
                ("idle", "Chill", "#22c55e"),
                ("thinking", "Thinking", "#3b82f6"),
                ("working", "Working", "#f59e0b"),
                ("alert", "Alert", "#ef4444"),
                ("sleepy", "Sleepy", "#94a3b8"),
                ("celebrate", "Celebrate", "#ec4899"),
                ("listening", "Listening", "#06b6d4"),
                ("waiting_user", "Waiting", "#a855f7"),
                ("loading_app", "Loading App", "#f97316"),
            ]
            for idx, (mood_key, label, dot_color) in enumerate(mood_specs):
                b = QPushButton(f"  {label}")
                b.setIcon(make_vector_icon("dot", dot_color, 11))
                b.setIconSize(QSize(11, 11))
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setObjectName("ChipBtn")
                b.clicked.connect(lambda _c, m=mood_key: self._trigger_mood(m))
                mood_grid.addWidget(b, idx // 5, idx % 5)
            c3_lay.addLayout(mood_grid)
            lay.addWidget(c3)

            # Privacy & Data Card
            c4 = QFrame()
            c4.setObjectName("Card")
            self._add_elevation(c4, blur=18, y_offset=4)
            c4_lay = QHBoxLayout(c4)
            c4_lay.setContentsMargins(14, 12, 14, 12)
            c4_lay.setSpacing(10)
            p_txt = QVBoxLayout()
            p_title = QLabel("Privacy & Conversation History")
            p_title.setObjectName("CardTitle")
            p_sub = QLabel("Clear saved chat sessions while keeping your contacts and persistent memories safe.")
            p_sub.setObjectName("MutedLabel")
            p_txt.addWidget(p_title)
            p_txt.addWidget(p_sub)
            c4_lay.addLayout(p_txt, 1)
            btn_clear_all = QPushButton("Clear All Chat History")
            btn_clear_all.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_clear_all.setObjectName("DangerBtn")
            btn_clear_all.clicked.connect(self._clear_all_history)
            c4_lay.addWidget(btn_clear_all)
            lay.addWidget(c4)

            lay.addStretch(1)
            outer_scroll.setWidget(page)
            return outer_scroll

        # --- Theme Engine ---
        def _apply_theme(self, theme: str) -> None:
            self._theme = "light" if str(theme).strip().lower() == "light" else "dark"
            p = self._pal()

            if hasattr(self, "accent_hex_lbl"):
                self.accent_hex_lbl.setText(self._accent_color.upper())

            self.setStyleSheet(f"""
                QMainWindow, #RootWindow, #MainArea, #PageWidget, #CenterStack {{
                    background: {p['window_bg']};
                    color: {p['text_primary']};
                    font-family: 'Segoe UI Variable', 'Segoe UI', sans-serif;
                }}
                QWidget {{
                    color: {p['text_primary']};
                    font-family: 'Segoe UI Variable', 'Segoe UI', sans-serif;
                }}
                QLabel {{
                    background: transparent;
                    color: {p['text_primary']};
                }}
                #Sidebar {{
                    background: {p['sidebar_bg']};
                    border-right: 1px solid {p['border']};
                }}
                #SidebarScroll, #SidebarScrollContent, #TransparentScroll, #TransparentRow {{
                    background: transparent;
                    border: none;
                }}
                #TopBar {{
                    background: {p['topbar_bg']};
                    border-bottom: 1px solid {p['border']};
                }}
                #InspectorRail {{
                    background: {p['window_bg']};
                    border-left: 1px solid {p['border']};
                }}
                #Card, #CompanionCard, #ComposerCard {{
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                        stop:0 {p['card_grad_top']}, stop:1 {p['card_grad_bot']});
                    border: 1px solid {p['border']};
                    border-top: 1px solid {p['card_top_hi']};
                    border-bottom: 2px solid {p['border_bevel']};
                    border-radius: 13px;
                }}
                #BrandTitle {{
                    font-size: 16px;
                    font-weight: 900;
                    letter-spacing: 0.7px;
                    color: {p['text_primary']};
                }}
                #PageTitle {{
                    font-size: 19px;
                    font-weight: 800;
                    color: {p['text_primary']};
                }}
                #CardTitle {{
                    font-size: 13px;
                    font-weight: 800;
                    color: {p['text_primary']};
                }}
                #CardSubTitle {{
                    font-size: 12px;
                    font-weight: 700;
                    color: {p['text_primary']};
                }}
                #SectionKicker {{
                    font-size: 10px;
                    font-weight: 800;
                    letter-spacing: 0.6px;
                    color: {p['text_muted']};
                    margin-top: 6px;
                }}
                #MutedLabel {{
                    font-size: 11px;
                    color: {p['text_muted']};
                }}
                #TelemetryLabel {{
                    font-size: 11px;
                    color: {p['text_muted']};
                    padding-left: 2px;
                }}
                #ToolStatusOk {{
                    font-size: 11px;
                    font-weight: 600;
                    color: {p['status_ok_text']};
                }}
                #ScreenPreview {{
                    background: {p['card_alt_bg']};
                    border: 1px dashed {p['border_strong']};
                    border-radius: 9px;
                    color: {p['text_muted']};
                    font-size: 11px;
                }}
                #CountBadge {{
                    background: {p['badge_bg']};
                    color: {p['badge_text']};
                    border-radius: 10px;
                    padding: 2px 7px;
                    font-size: 11px;
                    font-weight: 800;
                    min-width: 18px;
                }}
                #SegmentedWrap {{
                    background: {p['seg_bg']};
                    border: 1px solid {p['border']};
                    border-top: 1px solid {p['border_strong']};
                    border-radius: 11px;
                }}
                #SegBtn {{
                    background: transparent;
                    color: {p['text_secondary']};
                    border: 1px solid transparent;
                    border-radius: 8px;
                    padding: 5px 12px;
                    font-size: 12px;
                    font-weight: 600;
                }}
                #SegBtn:hover {{
                    color: {p['text_primary']};
                }}
                #PrimaryBtn {{
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                        stop:0 {p['accent_light']}, stop:1 {p['accent']});
                    color: {p['accent_text']};
                    border: 1px solid {p['accent']};
                    border-top: 1px solid {p['accent_light']};
                    border-bottom: 2px solid {p['accent_dark']};
                    border-radius: 10px;
                    padding: 7px 15px;
                    font-size: 12px;
                    font-weight: 800;
                }}
                #PrimaryBtn:hover {{
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                        stop:0 {p['accent_hover_top']}, stop:1 {p['accent_hover_bot']});
                }}
                #PrimaryBtn:pressed {{
                    background: {p['accent_pressed']};
                    border-top: 2px solid {p['accent_dark']};
                    border-bottom: 1px solid {p['accent_dark']};
                    padding-top: 8px;
                    padding-bottom: 6px;
                }}
                #GhostBtn {{
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                        stop:0 {p['ghost_top']}, stop:1 {p['ghost_bot']});
                    color: {p['text_primary']};
                    border: 1px solid {p['border_strong']};
                    border-bottom: 2px solid {p['border_bevel']};
                    border-radius: 9px;
                    padding: 6px 12px;
                    font-size: 12px;
                    font-weight: 600;
                }}
                #GhostBtn:hover {{
                    background: {p['ghost_hover']};
                    border-color: {p['accent']};
                }}
                #GhostBtn:pressed {{
                    background: {p['ghost_pressed']};
                    padding-top: 7px;
                    padding-bottom: 5px;
                }}
                #DangerBtn {{
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                        stop:0 #f87171, stop:1 #dc2626);
                    color: #ffffff;
                    border: 1px solid #ef4444;
                    border-bottom: 2px solid #991b1b;
                    border-radius: 10px;
                    padding: 7px 14px;
                    font-size: 12px;
                    font-weight: 800;
                }}
                #DangerBtn:hover {{
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                        stop:0 #fb7185, stop:1 #b91c1c);
                }}
                #DangerBtn:pressed {{
                    background: #991b1b;
                    padding-top: 8px;
                    padding-bottom: 6px;
                }}
                #NavBtn {{
                    background: transparent;
                    color: {p['text_secondary']};
                    border: 1px solid transparent;
                    border-left: 3px solid transparent;
                    text-align: left;
                    padding: 8px 10px;
                    border-radius: 9px;
                    font-size: 13px;
                    font-weight: 600;
                }}
                #NavBtn:hover {{
                    background: {p['nav_hover_bg']};
                    color: {p['text_primary']};
                }}
                #ChipBtn {{
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                        stop:0 {p['chip_bg']}, stop:1 {p['chip_bot']});
                    color: {p['text_primary']};
                    border: 1px solid {p['chip_border']};
                    border-bottom: 2px solid {p['border_bevel']};
                    border-radius: 14px;
                    padding: 5px 12px;
                    font-size: 11px;
                    font-weight: 600;
                }}
                #ChipBtn:hover {{
                    background: {p['chip_hover_bg']};
                    border-color: {p['accent']};
                }}
                #ChipBtn:pressed {{
                    padding-top: 6px;
                    padding-bottom: 4px;
                }}
                #LoadingBanner {{
                    color: {p['accent_soft_text']};
                    background: {p['accent_soft_bg']};
                    border: 1px solid {p['accent_soft_border']};
                    border-radius: 9px;
                    padding: 5px 10px;
                    font-size: 12px;
                    font-weight: 700;
                }}
                QLineEdit, QPlainTextEdit, QComboBox {{
                    background: {p['input_bg']};
                    color: {p['text_primary']};
                    border: 1px solid {p['border_strong']};
                    border-top: 1px solid {p['border_bevel']};
                    border-radius: 9px;
                    padding: 7px 10px;
                    font-size: 13px;
                }}
                QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{
                    border: 1.5px solid {p['accent']};
                }}
                #ComposerInput {{
                    border: none;
                    background: transparent;
                    padding: 4px 6px;
                    font-size: 13px;
                }}
                QComboBox QAbstractItemView {{
                    background: {p['card_bg']};
                    color: {p['text_primary']};
                    border: 1px solid {p['border_strong']};
                    selection-background-color: {p['accent']};
                    selection-color: {p['accent_text']};
                }}
                QCheckBox {{
                    color: {p['text_primary']};
                    spacing: 6px;
                    font-size: 13px;
                }}
                QScrollBar:vertical {{
                    background: transparent;
                    width: 7px;
                    margin: 2px 0;
                }}
                QScrollBar::handle:vertical {{
                    background: {p['scrollbar_handle']};
                    border-radius: 3px;
                    min-height: 24px;
                }}
                QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                    height: 0px;
                }}
            """)

            self._refresh_shadows()
            self._refresh_icons()
            self._update_status_pill(self._status_state, self._status_text)
            self._update_nav_styles()
            self._update_mode_buttons()
            self._update_accent_swatches()
            self._set_quick_replies(self._last_qr_options, dynamic=self._last_qr_dynamic)
            self._apply_native_backdrop()

        def _on_backdrop_changed(self, backdrop: str) -> None:
            norm = str(backdrop or "acrylic").strip().lower()
            if norm not in ("acrylic", "mica", "tabbed", "none"):
                norm = "acrylic"
            self._backdrop = norm
            self.db.set_setting("window_backdrop", norm)
            self._apply_native_backdrop()

        def _update_accent_swatches(self) -> None:
            p = self._pal()
            ring = p["text_primary"]
            for hx, btn in self._accent_swatch_buttons.items():
                selected = hx.lower() == self._accent_color.lower()
                border_css = f"2.5px solid {ring}" if selected else f"1px solid {p['border_strong']}"
                btn.setStyleSheet(
                    f"QPushButton {{ background: {hx}; border: {border_css}; border-radius: 13px; }}"
                    f"QPushButton:hover {{ border: 2px solid {ring}; }}"
                )

        def _on_accent_changed(self, hex_color: str) -> None:
            norm = normalize_hex_color(hex_color, fallback=self._accent_color)
            self._accent_color = norm
            self.db.set_setting("accent_color", norm)
            self._apply_theme(self._theme)
            self._refresh_sessions_list()
            self._refresh_approvals()
            self._refresh_friends()
            self._refresh_memories()
            if self._current_session_id:
                self._load_session(self._current_session_id, switch_to_chat=False)
            self.bus.emit(EventType.SETTINGS_CHANGED, {"accent_color": norm}, source="main_app")

        def _pick_custom_accent(self) -> None:
            chosen = QColorDialog.getColor(QColor(self._accent_color), self, "Choose Phoenix Accent Color")
            if chosen.isValid():
                self._on_accent_changed(chosen.name())

        def _update_status_pill(self, state: str, text: str) -> None:
            self._status_state = state
            self._status_text = text
            p = self._pal()
            if state in ("waiting_user", "loading_app", "thinking", "working", "running", "executing"):
                bg, fg = p["status_warn_bg"], p["status_warn_text"]
                dot = "●"
            else:
                bg, fg = p["status_ok_bg"], p["status_ok_text"]
                dot = "●"
            display = text if text.startswith("●") else f"{dot} {text}"
            self.status_badge.setText(display)
            self.status_badge.setStyleSheet(
                f"background: {bg}; color: {fg}; border-radius: 11px; "
                f"padding: 3px 10px; font-size: 11px; font-weight: 700;"
            )
            if hasattr(self, "companion_status_lbl"):
                clean = text.lstrip("● ").strip()
                self.companion_status_lbl.setText(clean[:28])

        def _update_nav_styles(self) -> None:
            p = self._pal()
            icon_sz = QSize(16, 16)
            for idx, btn in enumerate(self._nav_buttons):
                icon_name = self._nav_icon_names[idx] if idx < len(self._nav_icon_names) else "dot"
                if idx == self._active_page_idx:
                    btn.setIcon(make_vector_icon(icon_name, p["accent"], 16))
                    btn.setIconSize(icon_sz)
                    btn.setStyleSheet(
                        f"background: {p['nav_active_bg']}; color: {p['text_primary']}; "
                        f"border: 1px solid {p['border']}; border-left: 3.5px solid {p['accent']}; "
                        f"border-bottom: 2px solid {p['border_bevel']}; "
                        f"text-align: left; padding: 8px 10px; border-radius: 9px; "
                        f"font-size: 13px; font-weight: 700;"
                    )
                else:
                    btn.setIcon(make_vector_icon(icon_name, p["text_secondary"], 16))
                    btn.setIconSize(icon_sz)
                    btn.setStyleSheet("")

        def _update_mode_buttons(self) -> None:
            p = self._pal()
            for key, btn in self._mode_buttons.items():
                if key == self._agent_mode:
                    btn.setStyleSheet(
                        f"background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {p['seg_active_bg']}, stop:1 {p['card_grad_bot']}); "
                        f"color: {p['text_primary']}; "
                        f"border: 1px solid {p['border_strong']}; border-bottom: 2px solid {p['border_bevel']}; "
                        f"border-radius: 8px; padding: 5px 12px; font-size: 12px; font-weight: 700;"
                    )
                else:
                    btn.setStyleSheet("")

        def _set_agent_mode(self, mode: str) -> None:
            self._agent_mode = mode
            self.db.set_setting("agent_mode", mode)
            silent = mode != "autonomous"
            if hasattr(self, "silent_draft_cb"):
                self.silent_draft_cb.blockSignals(True)
                self.silent_draft_cb.setChecked(silent)
                self.silent_draft_cb.blockSignals(False)
            self._on_silent_draft_toggled(silent)
            self._update_mode_buttons()

        def _toggle_theme_quick(self) -> None:
            next_theme = "dark" if self._theme == "light" else "light"
            self._on_theme_changed(next_theme)

        def _toggle_inspector(self) -> None:
            self._inspector_visible = not self._inspector_visible
            self.inspector_rail.setVisible(self._inspector_visible and self._active_page_idx == 0)

        def _refresh_telemetry(self) -> None:
            if hasattr(self, "telemetry_lbl"):
                self.telemetry_lbl.setText(_read_telemetry_summary())

        def _capture_screen_preview(self) -> None:
            try:
                from PIL import ImageGrab  # type: ignore

                img = ImageGrab.grab()
                img.thumbnail((360, 200))
                rgba = img.convert("RGBA")
                data = rgba.tobytes("raw", "RGBA")
                qimg = QImage(data, rgba.width, rgba.height, QImage.Format.Format_RGBA8888)
                pix = QPixmap.fromImage(qimg)
                self.screen_preview_lbl.setPixmap(
                    pix.scaled(
                        self.screen_preview_lbl.width() - 8,
                        self.screen_preview_lbl.height() - 8,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
            except Exception:
                self.screen_preview_lbl.setText("Screen capture unavailable\nClick Read Screen to ask Phoenix")

        # --- Navigation & Sessions ---
        def _switch_page(self, idx: int) -> None:
            self._active_page_idx = idx
            self.stack.setCurrentIndex(idx)
            self._update_nav_styles()
            if hasattr(self, "inspector_rail"):
                self.inspector_rail.setVisible(self._inspector_visible and idx == 0)
            if idx == 1:
                self._refresh_approvals()
            elif idx == 2:
                self._refresh_friends()
            elif idx == 3:
                self._refresh_memories()
            elif idx == 5:
                self._refresh_study_view()
                self.bus.emit(EventType.STUDY_COMMAND, {"cmd": "refresh"}, source="main_app")

        def _clear_layout(self, layout: QVBoxLayout) -> None:
            while layout.count() > 1:
                item = layout.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()

        def _refresh_sessions_list(self) -> None:
            self._clear_layout(self.sess_vbox)
            p = self._pal()
            sessions = self.db.list_sessions(limit=25)
            for s in sessions:
                row_w = QWidget()
                row_w.setObjectName("TransparentRow")
                rl = QHBoxLayout(row_w)
                rl.setContentsMargins(0, 1, 0, 1)
                rl.setSpacing(4)
                sid = s["id"]
                active = sid == self._current_session_id
                prefix = "● " if active else "○ "
                title_txt = s["title"][:24]
                btn = QPushButton(f"{prefix}{title_txt}")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                if active:
                    btn.setStyleSheet(
                        f"background: {p['session_active_bg']}; color: {p['session_active_text']}; "
                        f"border: 1px solid {p['border']}; border-radius: 8px; text-align: left; "
                        f"padding: 6px 9px; font-size: 12px; font-weight: 700;"
                    )
                else:
                    btn.setStyleSheet(
                        f"QPushButton {{ background: transparent; color: {p['text_secondary']}; "
                        f"border: none; border-radius: 8px; text-align: left; padding: 6px 9px; font-size: 12px; }}"
                        f"QPushButton:hover {{ background: {p['nav_hover_bg']}; color: {p['text_primary']}; }}"
                    )
                btn.clicked.connect(lambda _c, s_id=sid: self._load_session(s_id))

                btn_del = QPushButton("×")
                btn_del.setFixedSize(22, 22)
                btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_del.setStyleSheet(
                    f"QPushButton {{ background: transparent; color: {p['text_muted']}; border: none; font-weight: 800; border-radius: 6px; }}"
                    f"QPushButton:hover {{ background: {p['nav_hover_bg']}; color: #ef4444; }}"
                )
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

        def _load_session(self, session_id: str, *, switch_to_chat: bool = True) -> None:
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
            if switch_to_chat:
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
            box = QFrame()
            box.setObjectName("Card")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(24, 28, 24, 28)
            bl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            bl.setSpacing(12)

            hdr = QLabel("What should we tackle next?")
            hdr.setObjectName("PageTitle")
            hdr.setAlignment(Qt.AlignmentFlag.AlignCenter)
            sub = QLabel("Ask a question, read your active screen, or run a desktop task locally.")
            sub.setObjectName("MutedLabel")
            sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
            bl.addWidget(hdr)
            bl.addWidget(sub)

            chips_row = QHBoxLayout()
            chips_row.setSpacing(8)
            chips_row.addStretch(1)
            for p_txt in STARTER_PROMPTS:
                b = QPushButton(p_txt)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setObjectName("ChipBtn")
                b.clicked.connect(lambda _c, pr=p_txt: self._send_prompt(pr))
                chips_row.addWidget(b)
            chips_row.addStretch(1)
            bl.addLayout(chips_row)
            self.chat_vbox.insertWidget(0, box)

        def _add_message_bubble(self, text: str, is_user: bool, ts: Optional[float] = None) -> QLabel:
            # Remove starter welcome screen if present
            if self.chat_vbox.count() == 2:
                first_w = self.chat_vbox.itemAt(0).widget()
                if first_w and first_w.property("is_bubble") is None:
                    self._clear_layout(self.chat_vbox)

            p = self._pal()
            row = QWidget()
            row.setObjectName("TransparentRow")
            row.setProperty("is_bubble", True)
            hl = QHBoxLayout(row)
            hl.setContentsMargins(0, 0, 0, 0)

            card = QFrame()
            card.setObjectName("BubbleCard")
            card.setMaximumWidth(680)
            cl = QVBoxLayout(card)
            cl.setContentsMargins(14, 10, 14, 10)
            cl.setSpacing(5)

            meta = QLabel(f"{'Yatharth' if is_user else 'Phoenix'}  ·  {format_timestamp(ts)}")
            body = QLabel()
            if is_user:
                body.setTextFormat(Qt.TextFormat.PlainText)
                body.setText(text)
            else:
                body.setTextFormat(Qt.TextFormat.RichText)
                body.setText(render_markdown_latex_html(text, dark=(self._theme != "light")))
            body.setWordWrap(True)
            body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            cl.addWidget(meta)
            cl.addWidget(body)

            if is_user:
                card.setStyleSheet(
                    f"QFrame#BubbleCard {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #3b82f6, stop:1 #1d4ed8); "
                    f"color: {p['user_bubble_text']}; border: 1px solid #2563eb; border-bottom: 2px solid #1e40af; border-radius: 15px; }}"
                )
                meta.setStyleSheet(
                    f"font-size: 10px; font-weight: 700; color: {p['user_meta_text']}; background: transparent; border: none;"
                )
                body.setStyleSheet(
                    f"font-size: 13px; color: {p['user_bubble_text']}; background: transparent; border: none;"
                )
                self._add_elevation(card, blur=14, y_offset=3)
                hl.addStretch(1)
                hl.addWidget(card)
            else:
                card.setStyleSheet(
                    f"QFrame#BubbleCard {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {p['card_grad_top']}, stop:1 {p['card_grad_bot']}); "
                    f"color: {p['bot_bubble_text']}; border: 1px solid {p['bot_bubble_border']}; border-top: 1px solid {p['card_top_hi']}; "
                    f"border-bottom: 2px solid {p['border_bevel']}; border-radius: 15px; }}"
                )
                meta.setStyleSheet(
                    f"font-size: 10px; font-weight: 700; color: {p['text_muted']}; background: transparent; border: none;"
                )
                body.setStyleSheet(
                    f"font-size: 13px; color: {p['bot_bubble_text']}; background: transparent; border: none;"
                )
                self._add_elevation(card, blur=14, y_offset=3)
                hl.addWidget(card)
                hl.addStretch(1)

            self.chat_vbox.insertWidget(self.chat_vbox.count() - 1, row)
            QTimer.singleShot(
                30,
                Qt.TimerType.CoarseTimer,
                lambda: self.chat_scroll.verticalScrollBar().setValue(self.chat_scroll.verticalScrollBar().maximum()),
            )
            return body

        def _add_error_card(self, message: str, retry_prompt: str) -> None:
            p = self._pal()
            card = QFrame()
            card.setProperty("is_bubble", True)
            card.setStyleSheet(
                f"background: {p['error_bg']}; border: 1px solid {p['error_border']}; border-radius: 12px;"
            )
            hl = QHBoxLayout(card)
            hl.setContentsMargins(12, 9, 12, 9)
            hl.setSpacing(8)
            ic_lbl = QLabel()
            ic_lbl.setPixmap(make_icon_pixmap("alert", p["error_text"], 16))
            ic_lbl.setFixedSize(18, 18)
            hl.addWidget(ic_lbl)
            lbl = QLabel(message)
            lbl.setWordWrap(True)
            lbl.setStyleSheet(f"color: {p['error_text']}; font-size: 12px; font-weight: 600; background: transparent;")
            hl.addWidget(lbl, 1)
            if retry_prompt:
                btn = QPushButton(" Retry")
                btn.setIcon(make_vector_icon("refresh", "#ffffff", 13))
                btn.setIconSize(QSize(13, 13))
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setObjectName("DangerBtn")
                btn.clicked.connect(lambda _c, pr=retry_prompt: self._send_prompt(pr))
                hl.addWidget(btn)
            self.chat_vbox.insertWidget(self.chat_vbox.count() - 1, card)
            QTimer.singleShot(
                30,
                Qt.TimerType.CoarseTimer,
                lambda: self.chat_scroll.verticalScrollBar().setValue(self.chat_scroll.verticalScrollBar().maximum()),
            )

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
            if self._active_page_idx != 0:
                self._switch_page(0)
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
            if hasattr(self, "rail_appr_vbox"):
                self._clear_layout(self.rail_appr_vbox)
            pending = self.db.list_pending_approvals()
            p = self._pal()

            # Update sidebar badge
            if hasattr(self, "appr_badge_lbl"):
                self.appr_badge_lbl.setText(str(len(pending)))
                self.appr_badge_lbl.setVisible(bool(pending))

            # Update Right Inspector Rail inline approval card
            if hasattr(self, "rail_appr_vbox"):
                if not pending:
                    empty_r = QLabel("No actions awaiting approval.")
                    empty_r.setObjectName("MutedLabel")
                    empty_r.setWordWrap(True)
                    self.rail_appr_vbox.insertWidget(0, empty_r)
                else:
                    top = pending[0]
                    t_lbl = QLabel(f"{top['target']} · {top['risk_reason']}")
                    t_lbl.setObjectName("CardSubTitle")
                    t_lbl.setWordWrap(True)
                    c_lbl = QLabel(str(top["proposed_content"])[:120])
                    c_lbl.setObjectName("MutedLabel")
                    c_lbl.setWordWrap(True)
                    b_row = QWidget()
                    b_row.setObjectName("TransparentRow")
                    b_hl = QHBoxLayout(b_row)
                    b_hl.setContentsMargins(0, 4, 0, 0)
                    b_hl.setSpacing(6)
                    b_ok = QPushButton("Approve")
                    b_ok.setCursor(Qt.CursorShape.PointingHandCursor)
                    b_ok.setObjectName("PrimaryBtn")
                    b_ok.clicked.connect(
                        lambda _c, a=top["id"], txt=top["proposed_content"]: self._decide_approval(a, "APPROVED", txt)
                    )
                    b_no = QPushButton("Deny")
                    b_no.setCursor(Qt.CursorShape.PointingHandCursor)
                    b_no.setObjectName("GhostBtn")
                    b_no.clicked.connect(
                        lambda _c, a=top["id"], txt=top["proposed_content"]: self._decide_approval(a, "REJECTED", txt)
                    )
                    b_hl.addWidget(b_ok, 1)
                    b_hl.addWidget(b_no, 1)
                    self.rail_appr_vbox.insertWidget(0, t_lbl)
                    self.rail_appr_vbox.insertWidget(1, c_lbl)
                    self.rail_appr_vbox.insertWidget(2, b_row)

            if not pending:
                empty_card = QFrame()
                empty_card.setObjectName("Card")
                el = QVBoxLayout(empty_card)
                el.setContentsMargins(18, 20, 18, 20)
                lbl = QLabel("All caught up — no pending approvals right now.")
                lbl.setObjectName("MutedLabel")
                el.addWidget(lbl)
                self.appr_vbox.insertWidget(0, empty_card)
                return

            for item in pending:
                card = QFrame()
                card.setObjectName("Card")
                vl = QVBoxLayout(card)
                vl.setContentsMargins(14, 12, 14, 12)
                vl.setSpacing(8)
                hdr_lbl = QLabel(f"Target: {item['target']}  ·  {item['risk_reason']}")
                hdr_lbl.setObjectName("CardSubTitle")
                hdr_lbl.setWordWrap(True)
                vl.addWidget(hdr_lbl)
                edit = QLineEdit(item["proposed_content"])
                vl.addWidget(edit)
                brow = QHBoxLayout()
                brow.setSpacing(8)
                aid = item["id"]
                for label, dec, bg, fg in [
                    ("Approve", "APPROVED", "#16a34a", "#ffffff"),
                    ("Always Approve", "ALWAYS_APPROVE", "#2563eb", "#ffffff"),
                    ("Deny", "REJECTED", p["card_alt_bg"], p["error_text"]),
                ]:
                    b = QPushButton(label)
                    b.setCursor(Qt.CursorShape.PointingHandCursor)
                    border = f"1px solid {p['border_strong']}" if dec == "REJECTED" else "none"
                    b.setStyleSheet(
                        f"background: {bg}; color: {fg}; border: {border}; "
                        f"border-radius: 8px; padding: 6px 13px; font-size: 12px; font-weight: 700;"
                    )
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
            p = self._pal()
            contacts = self.db.list_contacts(limit=50)
            if not contacts:
                empty_card = QFrame()
                empty_card.setObjectName("Card")
                el = QVBoxLayout(empty_card)
                el.setContentsMargins(16, 16, 16, 16)
                lbl = QLabel("No whitelisted contacts yet. Add a contact above to customize trust tier and tone.")
                lbl.setObjectName("MutedLabel")
                el.addWidget(lbl)
                self.fr_vbox.insertWidget(0, empty_card)
                return
            for c in contacts:
                row = QFrame()
                row.setObjectName("Card")
                hl = QHBoxLayout(row)
                hl.setContentsMargins(14, 10, 14, 10)
                hl.setSpacing(10)

                info_col = QVBoxLayout()
                info_col.setContentsMargins(0, 0, 0, 0)
                info_col.setSpacing(3)

                top_line = QHBoxLayout()
                top_line.setSpacing(8)
                name_lbl = QLabel(str(c["name"]))
                name_lbl.setStyleSheet(f"font-size: 13px; font-weight: 700; color: {p['text_primary']};")
                app_pill = QLabel(str(c["app"]).capitalize())
                app_pill.setStyleSheet(
                    f"background: {p['chip_bg']}; color: {p['text_secondary']}; border: 1px solid {p['border']}; "
                    f"border-radius: 6px; padding: 1px 7px; font-size: 11px; font-weight: 600;"
                )
                tier_val = str(c["trust_tier"])
                if tier_val == TrustTier.TIER_1_FRIEND.value:
                    t_bg, t_fg = p["status_ok_bg"], p["status_ok_text"]
                elif tier_val == TrustTier.TIER_2_BRIEF.value:
                    t_bg, t_fg = p["status_warn_bg"], p["status_warn_text"]
                else:
                    t_bg, t_fg = p["status_info_bg"], p["status_info_text"]
                tier_pill = QLabel(tier_val)
                tier_pill.setStyleSheet(
                    f"background: {t_bg}; color: {t_fg}; border-radius: 6px; "
                    f"padding: 1px 8px; font-size: 11px; font-weight: 700;"
                )
                top_line.addWidget(name_lbl)
                top_line.addWidget(app_pill)
                top_line.addWidget(tier_pill)
                top_line.addStretch(1)
                info_col.addLayout(top_line)

                notes = str(c.get("style_notes") or "").strip()
                if notes:
                    notes_lbl = QLabel(f"Style: {notes}")
                    notes_lbl.setObjectName("MutedLabel")
                    notes_lbl.setWordWrap(True)
                    info_col.addWidget(notes_lbl)

                hl.addLayout(info_col, 1)

                btn = QPushButton("Remove")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setObjectName("GhostBtn")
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
            p = self._pal()
            mems = self.db.recent_memories(limit=40)
            if not mems:
                empty_card = QFrame()
                empty_card.setObjectName("Card")
                el = QVBoxLayout(empty_card)
                el.setContentsMargins(16, 16, 16, 16)
                lbl = QLabel("No saved memories yet.")
                lbl.setObjectName("MutedLabel")
                el.addWidget(lbl)
                self.mem_vbox.insertWidget(0, empty_card)
                return
            for m in mems:
                row = QFrame()
                row.setObjectName("Card")
                hl = QHBoxLayout(row)
                hl.setContentsMargins(14, 10, 14, 10)
                hl.setSpacing(10)
                lbl = QLabel(m["summary"])
                lbl.setWordWrap(True)
                lbl.setStyleSheet(f"font-size: 13px; color: {p['text_primary']};")
                hl.addWidget(lbl, 1)
                tags = str(m.get("tags") or "").strip()
                if tags:
                    tag_lbl = QLabel(tags)
                    tag_lbl.setStyleSheet(
                        f"background: {p['chip_bg']}; color: {p['text_muted']}; border-radius: 6px; "
                        f"padding: 2px 7px; font-size: 10px; font-weight: 600;"
                    )
                    hl.addWidget(tag_lbl)
                btn = QPushButton("×")
                btn.setFixedSize(26, 26)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setObjectName("GhostBtn")
                btn.clicked.connect(lambda _c, mid=int(m["id"]): self._delete_memory(mid))
                hl.addWidget(btn)
                self.mem_vbox.insertWidget(self.mem_vbox.count() - 1, row)

        def _delete_memory(self, mid: int) -> None:
            self.db.delete_memory(mid)
            self._refresh_memories()

        def _on_theme_changed(self, theme: str) -> None:
            norm = "light" if str(theme).strip().lower() == "light" else "dark"
            self.db.set_setting("theme", norm)
            if hasattr(self, "theme_combo") and self.theme_combo.currentText() != norm:
                self.theme_combo.blockSignals(True)
                self.theme_combo.setCurrentText(norm)
                self.theme_combo.blockSignals(False)
            self._apply_theme(norm)
            self._refresh_sessions_list()
            self._refresh_approvals()
            self._refresh_friends()
            self._refresh_memories()
            if self._current_session_id:
                self._load_session(self._current_session_id, switch_to_chat=False)
            self.bus.emit(EventType.SETTINGS_CHANGED, {"theme": norm}, source="main_app")

        def _on_silent_draft_toggled(self, checked: bool) -> None:
            self.db.set_setting("silent_draft_mode", "1" if checked else "0")
            if self.cfg is not None:
                self.cfg.silent_draft_mode = bool(checked)
            if not checked and self._agent_mode != "autonomous":
                self._agent_mode = "autonomous"
                self.db.set_setting("agent_mode", "autonomous")
                self._update_mode_buttons()
            elif checked and self._agent_mode == "autonomous":
                self._agent_mode = "assisted"
                self.db.set_setting("agent_mode", "assisted")
                self._update_mode_buttons()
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
            self._update_status_pill("idle", "Instructions saved")
            self.bus.emit(EventType.SETTINGS_CHANGED, {"custom_system_prompt": txt}, source="main_app")

        def _trigger_mood(self, mood: str) -> None:
            self.rig.set_mood(mood)
            if hasattr(self, "mini_rig"):
                self.mini_rig.set_mood(mood)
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
            self._last_qr_options = list(options) if options else list(QUICK_REPLIES)
            self._last_qr_dynamic = bool(dynamic and options)
            while self._qr_layout.count():
                item = self._qr_layout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.deleteLater()
            items = [str(o).strip() for o in options if str(o).strip()][:5] if options else list(QUICK_REPLIES)
            is_dyn = bool(dynamic and options)
            p = self._pal()
            for prompt in items:
                chip = QPushButton(prompt)
                chip.setCursor(Qt.CursorShape.PointingHandCursor)
                chip.setObjectName("ChipBtn")
                if is_dyn:
                    chip.setStyleSheet(
                        f"background: {p['dyn_chip_bg']}; color: {p['dyn_chip_text']}; "
                        f"border: 1px solid {p['dyn_chip_border']}; border-radius: 13px; "
                        f"padding: 5px 12px; font-size: 11px; font-weight: 700;"
                    )
                chip.clicked.connect(lambda _c, pr=prompt: self._send_prompt(pr))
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
                    self.loading_lbl.setText(f"● {label or 'Waiting for your reply...'}")
                    self.loading_lbl.setVisible(True)
                    self._update_status_pill(st, label or "Waiting for your reply...")
                    self.rig.set_mood("waiting_user")
                    self.mini_rig.set_mood("waiting_user")
                elif st == "loading_app":
                    self.loading_lbl.setText(f"● {label or 'Waiting for app to load...'}")
                    self.loading_lbl.setVisible(True)
                    self._update_status_pill(st, label or "Loading app...")
                    self.rig.set_mood("loading_app")
                    self.mini_rig.set_mood("loading_app")
                elif st in ("thinking", "working", "running", "executing"):
                    self.loading_lbl.setText(f"● {label or 'Thinking...'}")
                    self.loading_lbl.setVisible(True)
                    self._update_status_pill(st, label or "Working...")
                    mood = "thinking" if st == "thinking" else "working"
                    self.rig.set_mood(mood)
                    self.mini_rig.set_mood(mood)
                else:
                    self.loading_lbl.setVisible(False)
                    self._update_status_pill("idle", "Ready · Monitoring Screen 1")
                    self.rig.set_mood("idle")
                    self.mini_rig.set_mood("idle")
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
                    self._stream_label.setText(
                        render_markdown_latex_html(self._stream_buffer + "▌", dark=(self._theme != "light"))
                    )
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
            elif ev.type == EventType.USER_MESSAGE and ev.source != "main_app":
                ev_sid = ev.payload.get("session_id")
                txt = str(ev.payload.get("text", "")).strip()
                if txt and (not self._current_session_id or not ev_sid or ev_sid == self._current_session_id):
                    self._add_message_bubble(txt, is_user=True)
                self._refresh_sessions_list()
            elif ev.type == EventType.APPROVAL_REQUIRED:
                self._refresh_approvals()
            elif ev.type == EventType.SESSION_CHANGED and ev.source != "main_app":
                self._refresh_sessions_list()
            elif ev.type == EventType.STUDY_STATUS:
                self._apply_study_status(ev.payload or {})
            elif ev.type == EventType.STUDY_ALERT:
                msg = str((ev.payload or {}).get("message", "")).strip()
                if msg and hasattr(self, "study_alert_lbl"):
                    self.study_alert_lbl.setText(msg)
                    self.study_alert_lbl.setVisible(True)
                topic = str((ev.payload or {}).get("topic", "")).strip()
                if topic and hasattr(self, "qa_topic_input"):
                    self.qa_topic_input.setText(topic)

        def _build_study_page(self) -> QWidget:
            page = QWidget()
            page.setObjectName("WorkspacePage")
            outer = QVBoxLayout(page)
            outer.setContentsMargins(0, 0, 0, 0)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setObjectName("ChatScroll")
            body = QWidget()
            body.setObjectName("ChatScrollContent")
            vl = QVBoxLayout(body)
            vl.setContentsMargins(20, 16, 20, 16)
            vl.setSpacing(14)

            hdr = QLabel("Study & Focus Companion")
            hdr.setObjectName("PageTitle")
            sub = QLabel("Track study timers, block coding/tab distractions, log lecture vs. wasted video time, manage to-dos, and run post-lecture Q&A.")
            sub.setObjectName("PageSub")
            sub.setWordWrap(True)
            vl.addWidget(hdr)
            vl.addWidget(sub)

            self.study_alert_lbl = QLabel("")
            self.study_alert_lbl.setObjectName("InlineAlertBanner")
            self.study_alert_lbl.setWordWrap(True)
            self.study_alert_lbl.setVisible(False)
            vl.addWidget(self.study_alert_lbl)

            # 1. Study Timer & Focus Guard Card
            timer_card = QFrame()
            timer_card.setObjectName("Card")
            self._add_elevation(timer_card, blur=16, y_offset=3)
            tc = QVBoxLayout(timer_card)
            tc.setContentsMargins(16, 14, 16, 14)
            tc.setSpacing(10)

            top_r = QHBoxLayout()
            t_title = QLabel("STUDY TIMER & FOCUS GUARD")
            t_title.setObjectName("SectionKicker")
            self.study_state_lbl = QLabel("Idle")
            self.study_state_lbl.setObjectName("SubHint")
            top_r.addWidget(t_title)
            top_r.addStretch(1)
            top_r.addWidget(self.study_state_lbl)
            tc.addLayout(top_r)

            self.study_timer_lbl = QLabel("00:00")
            self.study_timer_lbl.setStyleSheet("font-size: 34px; font-weight: 800; letter-spacing: 1px;")
            tc.addWidget(self.study_timer_lbl)

            in_row = QHBoxLayout()
            in_row.setSpacing(8)
            self.study_subject_input = QLineEdit()
            self.study_subject_input.setObjectName("FormInput")
            self.study_subject_input.setPlaceholderText("Subject (e.g. Physics, Organic Chem)")
            self.study_topic_input = QLineEdit()
            self.study_topic_input.setObjectName("FormInput")
            self.study_topic_input.setPlaceholderText("Chapter / Lecture topic (optional)")
            in_row.addWidget(self.study_subject_input, 1)
            in_row.addWidget(self.study_topic_input, 2)
            tc.addLayout(in_row)

            btn_row = QHBoxLayout()
            btn_row.setSpacing(8)
            self.btn_study_start = QPushButton("Start Studying")
            self.btn_study_start.setObjectName("PrimaryBtn")
            self.btn_study_start.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_study_start.clicked.connect(self._on_study_start)

            self.btn_study_pause = QPushButton("Pause")
            self.btn_study_pause.setObjectName("GhostBtn")
            self.btn_study_pause.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_study_pause.clicked.connect(self._on_study_pause_toggle)

            self.btn_study_stop = QPushButton("Stop & Save")
            self.btn_study_stop.setObjectName("GhostBtn")
            self.btn_study_stop.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_study_stop.clicked.connect(lambda: self.bus.emit(EventType.STUDY_COMMAND, {"cmd": "stop"}, source="main_app"))

            self.chk_study_guard = QCheckBox("Block coding apps & tab switches")
            self.chk_study_guard.setChecked(self.db.get_setting("study_guard_enabled", "1") != "0")
            self.chk_study_guard.toggled.connect(
                lambda chk: self.bus.emit(EventType.STUDY_COMMAND, {"cmd": "toggle_guard", "enabled": chk}, source="main_app")
            )

            btn_row.addWidget(self.btn_study_start)
            btn_row.addWidget(self.btn_study_pause)
            btn_row.addWidget(self.btn_study_stop)
            btn_row.addStretch(1)
            btn_row.addWidget(self.chk_study_guard)
            tc.addLayout(btn_row)

            ov_row = QHBoxLayout()
            ov_row.setSpacing(8)
            self.study_cur_win_lbl = QLabel("Active video / tab: —")
            self.study_cur_win_lbl.setObjectName("SubHint")
            btn_mark_study = QPushButton("Mark as Study")
            btn_mark_study.setObjectName("ChipBtn")
            btn_mark_study.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_mark_study.clicked.connect(lambda: self.bus.emit(EventType.STUDY_COMMAND, {"cmd": "mark_study"}, source="main_app"))
            btn_mark_dist = QPushButton("Mark as Distraction")
            btn_mark_dist.setObjectName("ChipBtn")
            btn_mark_dist.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_mark_dist.clicked.connect(lambda: self.bus.emit(EventType.STUDY_COMMAND, {"cmd": "mark_distraction"}, source="main_app"))
            ov_row.addWidget(self.study_cur_win_lbl, 1)
            ov_row.addWidget(btn_mark_study)
            ov_row.addWidget(btn_mark_dist)
            tc.addLayout(ov_row)
            vl.addWidget(timer_card)

            # 2. Today's Video Waste vs. Lecture Tracker Card
            vid_card = QFrame()
            vid_card.setObjectName("Card")
            self._add_elevation(vid_card, blur=16, y_offset=3)
            vc = QVBoxLayout(vid_card)
            vc.setContentsMargins(16, 14, 16, 14)
            vc.setSpacing(8)
            v_title = QLabel("TODAY'S STUDY & VIDEO TRACKER")
            v_title.setObjectName("SectionKicker")
            vc.addWidget(v_title)

            stats_row = QHBoxLayout()
            stats_row.setSpacing(12)
            self.stat_focused_lbl = QLabel("Focused: 00:00")
            self.stat_focused_lbl.setStyleSheet("font-size: 13px; font-weight: 700;")
            self.stat_lecture_lbl = QLabel("Lectures: 00:00")
            self.stat_lecture_lbl.setStyleSheet("font-size: 13px; font-weight: 700;")
            self.stat_wasted_lbl = QLabel("Wasted Videos: 00:00")
            self.stat_wasted_lbl.setStyleSheet("font-size: 13px; font-weight: 700; color: #f43f5e;")
            stats_row.addWidget(self.stat_focused_lbl)
            stats_row.addWidget(self.stat_lecture_lbl)
            stats_row.addWidget(self.stat_wasted_lbl)
            stats_row.addStretch(1)
            vc.addLayout(stats_row)

            self.video_list_vbox = QVBoxLayout()
            self.video_list_vbox.setSpacing(4)
            self.video_list_vbox.addStretch(1)
            vc.addLayout(self.video_list_vbox)
            vl.addWidget(vid_card)

            # 3. Post-Lecture Q&A Card
            qa_card = QFrame()
            qa_card.setObjectName("Card")
            self._add_elevation(qa_card, blur=16, y_offset=3)
            qc = QVBoxLayout(qa_card)
            qc.setContentsMargins(16, 14, 16, 14)
            qc.setSpacing(8)
            q_title = QLabel("POST-LECTURE Q&A")
            q_title.setObjectName("SectionKicker")
            qc.addWidget(q_title)
            qa_row = QHBoxLayout()
            qa_row.setSpacing(8)
            self.qa_topic_input = QLineEdit()
            self.qa_topic_input.setObjectName("FormInput")
            self.qa_topic_input.setPlaceholderText("Lecture topic (auto-fills from your latest lecture)")
            btn_qa_phoenix = QPushButton("Quiz in Phoenix")
            btn_qa_phoenix.setObjectName("PrimaryBtn")
            btn_qa_phoenix.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_qa_phoenix.clicked.connect(self._on_start_qa_phoenix)
            btn_qa_gemini = QPushButton("Open Gemini Q&A")
            btn_qa_gemini.setObjectName("GhostBtn")
            btn_qa_gemini.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_qa_gemini.clicked.connect(self._on_start_qa_gemini)
            qa_row.addWidget(self.qa_topic_input, 1)
            qa_row.addWidget(btn_qa_phoenix)
            qa_row.addWidget(btn_qa_gemini)
            qc.addLayout(qa_row)
            vl.addWidget(qa_card)

            # 4. Study To-Do List & Break/Water Alarms Card
            todo_card = QFrame()
            todo_card.setObjectName("Card")
            self._add_elevation(todo_card, blur=16, y_offset=3)
            td = QVBoxLayout(todo_card)
            td.setContentsMargins(16, 14, 16, 14)
            td.setSpacing(8)
            td_title = QLabel("STUDY TO-DO LIST")
            td_title.setObjectName("SectionKicker")
            td.addWidget(td_title)

            td_add_row = QHBoxLayout()
            td_add_row.setSpacing(8)
            self.todo_title_input = QLineEdit()
            self.todo_title_input.setObjectName("FormInput")
            self.todo_title_input.setPlaceholderText("Add study task (e.g. Solve 25 Electrostatics PYQs)")
            self.todo_title_input.returnPressed.connect(self._on_add_todo)
            self.todo_subj_combo = QComboBox()
            self.todo_subj_combo.setObjectName("FormInput")
            self.todo_subj_combo.addItems(["Physics", "Chemistry", "Maths", "General"])
            btn_add_todo = QPushButton("Add Task")
            btn_add_todo.setObjectName("PrimaryBtn")
            btn_add_todo.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_add_todo.clicked.connect(self._on_add_todo)
            td_add_row.addWidget(self.todo_title_input, 2)
            td_add_row.addWidget(self.todo_subj_combo)
            td_add_row.addWidget(btn_add_todo)
            td.addLayout(td_add_row)

            self.todo_list_vbox = QVBoxLayout()
            self.todo_list_vbox.setSpacing(4)
            self.todo_list_vbox.addStretch(1)
            td.addLayout(self.todo_list_vbox)
            vl.addWidget(todo_card)

            # 5. Break & Hydration Alarms Card
            alarm_card = QFrame()
            alarm_card.setObjectName("Card")
            self._add_elevation(alarm_card, blur=16, y_offset=3)
            ac = QVBoxLayout(alarm_card)
            ac.setContentsMargins(16, 14, 16, 14)
            ac.setSpacing(8)
            a_title = QLabel("BREAK & HYDRATION ALARMS")
            a_title.setObjectName("SectionKicker")
            ac.addWidget(a_title)
            a_row = QHBoxLayout()
            a_row.setSpacing(8)
            self.alarm_study_input = QLineEdit(self.db.get_setting("study_block_min", "50"))
            self.alarm_study_input.setObjectName("FormInput")
            self.alarm_study_input.setFixedWidth(64)
            self.alarm_break_input = QLineEdit(self.db.get_setting("study_break_min", "10"))
            self.alarm_break_input.setObjectName("FormInput")
            self.alarm_break_input.setFixedWidth(64)
            self.alarm_water_input = QLineEdit(self.db.get_setting("study_water_min", "45"))
            self.alarm_water_input.setObjectName("FormInput")
            self.alarm_water_input.setFixedWidth(64)
            btn_save_alarms = QPushButton("Save Alarms")
            btn_save_alarms.setObjectName("GhostBtn")
            btn_save_alarms.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_save_alarms.clicked.connect(self._on_save_alarms)
            a_row.addWidget(QLabel("Study block (min):"))
            a_row.addWidget(self.alarm_study_input)
            a_row.addWidget(QLabel("Break (min):"))
            a_row.addWidget(self.alarm_break_input)
            a_row.addWidget(QLabel("Water every (min):"))
            a_row.addWidget(self.alarm_water_input)
            a_row.addStretch(1)
            a_row.addWidget(btn_save_alarms)
            ac.addLayout(a_row)
            vl.addWidget(alarm_card)

            vl.addStretch(1)
            scroll.setWidget(body)
            outer.addWidget(scroll, 1)
            self._study_is_paused = False
            self._refresh_study_view()
            return page

        def _on_study_start(self) -> None:
            subj = self.study_subject_input.text().strip() or "General Study"
            topic = self.study_topic_input.text().strip()
            self.bus.emit(EventType.STUDY_COMMAND, {"cmd": "start", "subject": subj, "topic": topic}, source="main_app")

        def _on_study_pause_toggle(self) -> None:
            cmd = "resume" if self._study_is_paused else "pause"
            self.bus.emit(EventType.STUDY_COMMAND, {"cmd": cmd}, source="main_app")

        def _on_add_todo(self) -> None:
            title = self.todo_title_input.text().strip()
            if not title:
                return
            subj = self.todo_subj_combo.currentText()
            self.todo_title_input.clear()
            self.db.add_todo(title, subject=subj)
            self._refresh_study_view()
            self.bus.emit(EventType.STUDY_COMMAND, {"cmd": "refresh"}, source="main_app")

        def _on_save_alarms(self) -> None:
            try:
                sb = int(self.alarm_study_input.text().strip())
                br = int(self.alarm_break_input.text().strip())
                wt = int(self.alarm_water_input.text().strip())
            except ValueError:
                return
            self.db.set_setting("study_block_min", str(max(5, min(180, sb))))
            self.db.set_setting("study_break_min", str(max(2, min(60, br))))
            self.db.set_setting("study_water_min", str(max(5, min(180, wt))))
            self.bus.emit(
                EventType.STUDY_COMMAND,
                {"cmd": "update_alarms", "study_block_min": sb, "break_min": br, "water_interval_min": wt},
                source="main_app",
            )

        def _on_start_qa_phoenix(self) -> None:
            topic = self.qa_topic_input.text().strip() or self.study_topic_input.text().strip()
            self._switch_page(0)
            self.bus.emit(
                EventType.STUDY_COMMAND,
                {"cmd": "start_qa_phoenix", "topic": topic, "session_id": self._current_session_id},
                source="main_app",
            )

        def _on_start_qa_gemini(self) -> None:
            topic = self.qa_topic_input.text().strip() or self.study_topic_input.text().strip()
            self.bus.emit(EventType.STUDY_COMMAND, {"cmd": "start_qa_gemini", "topic": topic}, source="main_app")

        def _refresh_study_view(self) -> None:
            today_study = self.db.get_today_study_stats()
            today_vids = self.db.get_today_video_stats()
            todos = self.db.list_todos(include_completed=True, limit=40)
            self._apply_study_status({
                "today_study": today_study,
                "today_videos": today_vids,
                "todos": todos,
            })

        def _apply_study_status(self, st: dict[str, Any]) -> None:
            if not hasattr(self, "study_timer_lbl"):
                return
            if "formatted_timer" in st:
                self.study_timer_lbl.setText(str(st["formatted_timer"]))
            if "status_label" in st:
                self.study_state_lbl.setText(str(st["status_label"]))
            if "paused" in st:
                self._study_is_paused = bool(st["paused"])
                self.btn_study_pause.setText("Resume" if self._study_is_paused else "Pause")
            if st.get("current_video_title") or st.get("current_window"):
                cur_txt = st.get("current_video_title") or st.get("current_window")
                cat = st.get("current_video_category")
                suffix = f" [{cat}]" if cat else ""
                self.study_cur_win_lbl.setText(f"Active: {str(cur_txt)[:58]}{suffix}")
            if st.get("latest_lecture") and not self.qa_topic_input.text().strip():
                self.qa_topic_input.setText(str(st["latest_lecture"]))

            ts = st.get("today_study") or {}
            tv = st.get("today_videos") or {}
            self.stat_focused_lbl.setText(f"Focused: {format_duration_hms(int(ts.get('focused_sec', 0)))}")
            self.stat_lecture_lbl.setText(f"Lectures: {format_duration_hms(int(tv.get('lecture_sec', 0)))}")
            self.stat_wasted_lbl.setText(f"Wasted Videos: {format_duration_hms(int(tv.get('wasted_sec', 0)))}")

            # Render recent videos
            self._clear_layout(self.video_list_vbox)
            recent_vids = tv.get("recent") or []
            if not recent_vids:
                lbl = QLabel("No videos tracked today yet.")
                lbl.setObjectName("SubHint")
                self.video_list_vbox.insertWidget(0, lbl)
            else:
                for v in recent_vids[:6]:
                    row = QWidget()
                    rl = QHBoxLayout(row)
                    rl.setContentsMargins(0, 2, 0, 2)
                    cat_tag = "LECTURE" if v.get("category") == "lecture" else "WASTED"
                    t_lbl = QLabel(f"[{cat_tag}] {str(v.get('title', ''))[:56]}")
                    d_lbl = QLabel(format_duration_hms(int(v.get("duration_sec", 0))))
                    d_lbl.setObjectName("SubHint")
                    rl.addWidget(t_lbl, 1)
                    rl.addWidget(d_lbl)
                    self.video_list_vbox.insertWidget(self.video_list_vbox.count() - 1, row)

            # Render todos
            self._clear_layout(self.todo_list_vbox)
            todos = st.get("todos") if "todos" in st else self.db.list_todos(include_completed=True, limit=40)
            if not todos:
                lbl = QLabel("No study tasks yet — add your first goal above.")
                lbl.setObjectName("SubHint")
                self.todo_list_vbox.insertWidget(0, lbl)
            else:
                for item in todos:
                    row = QWidget()
                    rl = QHBoxLayout(row)
                    rl.setContentsMargins(0, 2, 0, 2)
                    rl.setSpacing(8)
                    tid = int(item["id"])
                    chk = QCheckBox(f"{item['title']}  ({item['subject']})")
                    chk.setChecked(bool(item.get("completed")))
                    chk.toggled.connect(lambda _c, i=tid: self._on_toggle_todo_row(i))
                    del_b = QPushButton("Delete")
                    del_b.setObjectName("ChipBtn")
                    del_b.setCursor(Qt.CursorShape.PointingHandCursor)
                    del_b.clicked.connect(lambda _c, i=tid: self._on_delete_todo_row(i))
                    rl.addWidget(chk, 1)
                    rl.addWidget(del_b)
                    self.todo_list_vbox.insertWidget(self.todo_list_vbox.count() - 1, row)

        def _on_toggle_todo_row(self, todo_id: int) -> None:
            self.db.toggle_todo(todo_id)
            self._refresh_study_view()

        def _on_delete_todo_row(self, todo_id: int) -> None:
            self.db.delete_todo(todo_id)
            self._refresh_study_view()

    return PhoenixMainWindow()
