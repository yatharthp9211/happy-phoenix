"""Windows 11 Multi-Backend Notification Listener Daemon + Trust-Tier Message Triage.

Backends (automatic fallback, 0 VRAM):
  1. WinRT UserNotificationListener (when packaged/MSIX with ALLOWED access).
  2. Live UIA Toast Banner Watcher (0 permissions, polls Windows 11 toast popups
     every 0.4s via UIAutomationInitializerInThread).
  3. Windows Notification Database (wpndatabase.db) read-only SQLite watcher
     (catches toasts even if dismissed quickly or under Focus Assist).

Shared messaging-app filter and 45s deduplication ensure each incoming message
(WhatsApp, Discord, Telegram, Instagram, Snapchat, Email, etc.) fires once.
"""

from __future__ import annotations

import asyncio
import os
import re
import sqlite3
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from phoenix_v2.config import TrustTier
from phoenix_v2.daemon.event_bus import EventBus, EventType
from phoenix_v2.memory.db import PhoenixDB

try:
    from winrt.windows.ui.notifications import KnownNotificationBindings, NotificationKinds  # type: ignore
    from winrt.windows.ui.notifications.management import (  # type: ignore
        UserNotificationListener,
        UserNotificationListenerAccessStatus,
    )
    HAS_WINRT = True
except ImportError:
    HAS_WINRT = False

try:
    import uiautomation as auto  # type: ignore
    HAS_UIA = True
except ImportError:
    auto = None
    HAS_UIA = False


_OTP_SPAM_RE = re.compile(
    r"\b(otp|one[- ]time password|verification code|2fa|security code|"
    r"offer|discount|sale|cashback|newsletter|unsubscribe|battery low|windows update)\b",
    re.I,
)

_APP_NORMALIZE = {
    "whatsapp": "whatsapp",
    "discord": "discord",
    "telegram": "telegram",
    "instagram": "instagram",
    "snapchat": "snapchat",
    "outlook": "email",
    "mail": "email",
    "gmail": "email",
    "teams": "teams",
    "slack": "slack",
    "phone link": "phone_link",
    "yourphone": "phone_link",
    "messages": "messages",
}

MESSAGING_APPS = frozenset(_APP_NORMALIZE.values())

_TOAST_CHROME_LABELS = frozenset({
    "new notification",
    "notification",
    "type a reply",
    "send",
    "reply",
    "dismiss",
    "close",
    "more options",
    "settings",
    "mark as read",
    "mute",
    "expand",
    "collapse",
    "app icon",
    "notification settings",
    "...",
    "×",
    "x",
})

_TOAST_WINDOW_NAMES = frozenset({
    "new notification",
    "notification",
})


@dataclass
class IncomingNotification:
    notif_id: int
    app: str
    sender: str
    body: str


def normalize_app_name(raw_app: str) -> str:
    low = (raw_app or "").lower()
    for key, canon in _APP_NORMALIZE.items():
        if key in low:
            return canon
    return low.strip() or "unknown"


def is_messaging_app(app_name: str) -> bool:
    return normalize_app_name(app_name) in MESSAGING_APPS


_SYSTEM_SENDERS = frozenset({
    "",
    "whatsapp",
    "whatsapp desktop",
    "whatsapp beta",
    "telegram",
    "discord",
    "instagram",
    "snapchat",
    "slack",
    "teams",
    "microsoft teams",
    "phone link",
    "messages",
    "outlook",
    "gmail",
    "mail",
    "new notification",
    "notification",
})

_SYSTEM_BODY_RE = re.compile(
    r"^(?:checking for (?:new )?messages|you may have new messages|\d+\s+new messages?|"
    r"\d+\s+messages?\s+from\s+\d+\s+chats?|syncing.*|backing up.*|restoring messages.*|"
    r"connecting\.{0,3}|waiting for this message.*|whatsapp web is currently active)$",
    re.I,
)


_PUA_RE = re.compile(r"[\ue000-\uf8ff]+")


def _strip_icon_glyphs(text: str) -> str:
    return " ".join(_PUA_RE.sub(" ", text or "").split()).strip()


def is_noise_notification(sender: str, body: str) -> bool:
    s_clean = _strip_icon_glyphs(sender)
    b_clean = _strip_icon_glyphs(body)
    s_low = s_clean.lower()
    b_low = b_clean.lower()
    if s_low in _SYSTEM_SENDERS:
        return True
    if not any(ch.isalnum() for ch in s_clean):
        return True
    if not b_clean:
        return True
    if "via phone link" in b_low or b_low == "whatsapp private":
        return True
    if _SYSTEM_BODY_RE.match(s_low) or _SYSTEM_BODY_RE.match(b_low):
        return True
    combined = f"{s_clean} {b_clean}"
    return bool(_OTP_SPAM_RE.search(combined))


def _clean_toast_strings(raw_texts: list[str]) -> list[str]:
    cleaned: list[str] = []
    for t in raw_texts:
        s = _strip_icon_glyphs(t)
        if not s:
            continue
        if s.lower() in _TOAST_CHROME_LABELS:
            continue
        if cleaned and cleaned[-1] == s:
            continue
        cleaned.append(s)
    return cleaned


def parse_toast_texts(
    raw_texts: list[str],
    *,
    by_automation_id: Optional[dict[str, str]] = None,
    notif_id: int = 0,
) -> Optional[IncomingNotification]:
    """Parse Windows 11 UIA toast text elements into an IncomingNotification.

    Supports both explicit AutomationIds (AppNameText/TitleText/MessageText)
    and positional text lists like ["WhatsApp", "Mummy Ji 🥰🥰", "Hi", "Type a reply", "Send"].
    """
    ids = by_automation_id or {}
    app_raw = _strip_icon_glyphs(ids.get("AppNameText") or ids.get("HeaderTitleText") or "")
    title_raw = _strip_icon_glyphs(ids.get("TitleText") or "")
    msg_raw = _strip_icon_glyphs(ids.get("MessageText") or "")

    if app_raw and (title_raw or msg_raw):
        app = normalize_app_name(app_raw)
        if app not in MESSAGING_APPS:
            return None
        sender = title_raw.strip()
        if not sender:
            return None
        body = msg_raw
        return IncomingNotification(notif_id=notif_id, app=app, sender=sender, body=body)

    texts = _clean_toast_strings(raw_texts)
    if len(texts) < 2:
        return None

    # Find which element names a known messaging app (usually texts[0])
    app_idx = -1
    for i, item in enumerate(texts[:3]):
        if is_messaging_app(item):
            app_idx = i
            break
    if app_idx < 0:
        return None

    app = normalize_app_name(texts[app_idx])
    rest = [t for i, t in enumerate(texts) if i != app_idx]
    if not rest:
        return None

    sender = rest[0].strip()
    if not sender:
        return None
    body = " ".join(rest[1:]).strip()
    return IncomingNotification(notif_id=notif_id, app=app, sender=sender, body=body)


def parse_wpn_xml(
    primary_id: str,
    payload: bytes | str,
    *,
    notif_id: int = 0,
) -> Optional[IncomingNotification]:
    """Parse a Windows wpndatabase.db Notification XML payload."""
    app = normalize_app_name(primary_id or "")
    if app not in MESSAGING_APPS:
        return None

    if isinstance(payload, bytes):
        if b"\x00<" in payload or b"<\x00" in payload:
            xml_str = payload.decode("utf-16le", errors="ignore")
        else:
            xml_str = payload.decode("utf-8", errors="replace")
    else:
        xml_str = str(payload or "")
    xml_str = xml_str.replace("\x00", "").strip()
    if not xml_str:
        return None
    start_idx = xml_str.find("<")
    if start_idx > 0:
        xml_str = xml_str[start_idx:]

    try:
        root = ET.fromstring(xml_str)
    except ET.ParseError:
        return None

    texts: list[str] = []
    for elem in root.iter():
        tag = elem.tag.split("}")[-1].lower()
        if tag == "text" and elem.text and elem.text.strip():
            texts.append(elem.text.strip())

    texts = _clean_toast_strings(texts)
    if not texts:
        return None
    sender = texts[0]
    body = " ".join(texts[1:]).strip()
    return IncomingNotification(notif_id=notif_id, app=app, sender=sender, body=body)


class NotificationListenerDaemon:
    """Listens to Windows 11 notifications (WinRT -> Live UIA Toast + WPN DB fallback)."""

    def __init__(
        self,
        bus: EventBus,
        db: PhoenixDB,
        poll_interval: float = 0.4,
        dedup_ttl: float = 45.0,
    ) -> None:
        self.bus = bus
        self.db = db
        self.poll_interval = poll_interval
        self.dedup_ttl = dedup_ttl
        self._seen_ids: set[int] = set()
        self._seen_wpn_ids: set[int] = set()
        self._recent_sigs: dict[tuple[str, str, str], float] = {}
        self._dedup_lock = threading.Lock()
        self._sig_counter = 1000
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._winrt_thread: Optional[threading.Thread] = None
        self.active_backend: str = "none"

    @property
    def available(self) -> bool:
        return HAS_WINRT or HAS_UIA or (os.name == "nt")

    def start(self) -> bool:
        if not self.available:
            return False
        if self._thread and self._thread.is_alive():
            return True
        self._stop.clear()
        self._thread = threading.Thread(target=self._run_loop, name="phoenix-notif", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()

    def _is_duplicate_and_mark(self, app: str, sender: str, body: str, now: Optional[float] = None) -> bool:
        with self._dedup_lock:
            ts = time.monotonic() if now is None else now
            expired = [k for k, t in self._recent_sigs.items() if (ts - t) > self.dedup_ttl]
            for k in expired:
                self._recent_sigs.pop(k, None)

            sig = (normalize_app_name(app), (sender or "").strip().lower(), (body or "").strip().lower())
            if sig in self._recent_sigs:
                return True
            self._recent_sigs[sig] = ts
            return False

    def _next_id(self) -> int:
        with self._dedup_lock:
            self._sig_counter += 1
            return self._sig_counter

    def _run_loop(self) -> None:
        # Always run Live UIA Toast + WPN DB watchers alongside WinRT (never let WinRT silence the fallbacks)
        if HAS_WINRT:
            def _winrt_worker() -> None:
                try:
                    asyncio.run(self._try_winrt_poll())
                except Exception as exc:
                    self._log_debug(f"WinRT worker note: {exc}")
            self._winrt_thread = threading.Thread(target=_winrt_worker, name="phoenix-winrt-notif", daemon=True)
            self._winrt_thread.start()
        self._run_zero_permission_watchers()

    async def _try_winrt_poll(self) -> bool:
        """Returns True if WinRT ran to completion, False if access was denied."""
        listener = UserNotificationListener.current
        access = await listener.request_access_async()
        if access != UserNotificationListenerAccessStatus.ALLOWED:
            print(
                f"[NOTIF] WinRT denied for unpackaged Python ({access}) -> "
                "using Live UIA Toast + WPN DB watcher (zero permissions)."
            )
            return False

        self.active_backend = "winrt+uia_toast+wpn_db"
        self._log_debug("WinRT listener ALLOWED (running alongside UIA Toast + WPN DB)")
        try:
            initial = await listener.get_notifications_async(NotificationKinds.TOAST)
            for n in initial:
                self._seen_ids.add(int(n.id))
            self._log_debug(f"WinRT seeded {len(self._seen_ids)} existing toasts")
        except Exception as exc:
            self._log_debug(f"WinRT seed note: {exc}")

        while not self._stop.is_set():
            try:
                notifs = await listener.get_notifications_async(NotificationKinds.TOAST)
                for n in notifs:
                    nid = int(n.id)
                    if nid in self._seen_ids:
                        continue
                    self._seen_ids.add(nid)
                    parsed = self._parse_winrt_toast(n)
                    if parsed and not self._is_duplicate_and_mark(parsed.app, parsed.sender, parsed.body):
                        msg = f"[NOTIF] WinRT [{parsed.app}] {parsed.sender}: {parsed.body}"
                        print(msg)
                        self._log_debug(msg)
                        self.handle_incoming(parsed)
            except Exception as exc:
                self._log_debug(f"WinRT poll error: {exc}")
            await asyncio.sleep(max(1.0, self.poll_interval))
        return True

    def _wpn_db_path(self) -> Optional[Path]:
        candidates: list[Path] = []
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            candidates.append(Path(local_app) / "Microsoft" / "Windows" / "Notifications" / "wpndatabase.db")
        user_prof = os.environ.get("USERPROFILE")
        if user_prof:
            candidates.append(
                Path(user_prof) / "AppData" / "Local" / "Microsoft" / "Windows" / "Notifications" / "wpndatabase.db"
            )
        for path in candidates:
            try:
                if path.exists():
                    return path
            except OSError:
                continue
        return None

    def _run_zero_permission_watchers(self) -> None:
        self.active_backend = "uia_toast+wpn_db"
        wpn_path = self._wpn_db_path()
        self._wpn_snap_dir: Optional[Path] = None
        self._last_wpn_stat: Optional[tuple[int, int, int, int]] = None
        self._wpn_err_count: int = 0
        if wpn_path:
            self._seed_wpn_db(wpn_path)
            print(f"[NOTIF] WPN DB WAL-snapshot watcher armed ({wpn_path}).")
        else:
            print("[NOTIF] WPN DB not found in LOCALAPPDATA; relying on Live UIA Toast watcher.")
        if HAS_UIA:
            print("[NOTIF] Live UIA Toast banner watcher armed (0.4s poll).")

        if HAS_UIA and auto is not None:
            with auto.UIAutomationInitializerInThread():
                self._poll_loop_inner(wpn_path, use_uia=True)
        else:
            self._poll_loop_inner(wpn_path, use_uia=False)

    def _poll_loop_inner(self, wpn_path: Optional[Path], use_uia: bool) -> None:
        tick = 0
        while not self._stop.is_set():
            if use_uia:
                try:
                    for notif in self._scan_uia_toasts():
                        if not self._is_duplicate_and_mark(notif.app, notif.sender, notif.body):
                            print(f"[NOTIF] Live Toast [{notif.app}] {notif.sender}: {notif.body}")
                            self.handle_incoming(notif)
                except Exception as exc:
                    if tick % 50 == 0:
                        print(f"[NOTIF] UIA toast scan note: {exc}")

            if wpn_path and (tick % 4 == 0):
                try:
                    for notif in self._poll_wpn_db(wpn_path):
                        if not self._is_duplicate_and_mark(notif.app, notif.sender, notif.body):
                            msg = f"[NOTIF] WPN DB [{notif.app}] {notif.sender}: {notif.body}"
                            print(msg)
                            self._log_debug(msg)
                            self.handle_incoming(notif)
                except Exception as exc:
                    self._wpn_err_count += 1
                    if self._wpn_err_count == 1 or self._wpn_err_count % 50 == 0:
                        msg = f"[NOTIF] WPN DB poll error (#{self._wpn_err_count}): {exc}"
                        print(msg)
                        self._log_debug(msg)

            tick += 1
            self._stop.wait(self.poll_interval)

    def _scan_uia_toasts(self) -> list[IncomingNotification]:
        if auto is None:
            return []
        found: list[IncomingNotification] = []
        root = auto.GetRootControl()
        for win in root.GetChildren():
            try:
                wname = (win.Name or "").strip().lower()
                wclass = (win.ClassName or "").strip()
            except Exception:
                continue
            is_toast_win = (wname in _TOAST_WINDOW_NAMES) or (
                wclass == "Windows.UI.Core.CoreWindow" and "notification" in wname
            )
            if not is_toast_win:
                continue

            raw_texts: list[str] = []
            by_aid: dict[str, str] = {}
            self._collect_toast_texts(win, raw_texts, by_aid, depth=0, max_depth=8)
            parsed = parse_toast_texts(raw_texts, by_automation_id=by_aid, notif_id=self._next_id())
            if parsed:
                found.append(parsed)
        return found

    def _collect_toast_texts(
        self,
        ctrl: Any,
        out_texts: list[str],
        by_aid: dict[str, str],
        depth: int,
        max_depth: int,
    ) -> None:
        if depth > max_depth or len(out_texts) >= 16:
            return
        try:
            ctype = ctrl.ControlTypeName
            name = (ctrl.Name or "").strip()
            aid = (ctrl.AutomationId or "").strip()
            if ctype == "TextControl" and name:
                out_texts.append(name)
                if aid and aid not in by_aid:
                    by_aid[aid] = name
            for child in ctrl.GetChildren():
                self._collect_toast_texts(child, out_texts, by_aid, depth + 1, max_depth)
        except Exception:
            return

    def _wpn_stat_key(self, db_path: Path) -> tuple[int, int, int, int]:
        def _sig(p: Path) -> tuple[int, int]:
            try:
                st = p.stat()
                return (int(st.st_mtime_ns), int(st.st_size))
            except OSError:
                return (0, 0)

        db_m, db_s = _sig(db_path)
        wal_m, wal_s = _sig(Path(str(db_path) + "-wal"))
        return (db_m, db_s, wal_m, wal_s)

    def _snapshot_wpn_db(self, db_path: Path) -> Path:
        """Copy wpndatabase.db + WAL/SHM into a temp folder so SQLite replays live WAL writes without locking WpnUserService."""
        import shutil
        import tempfile

        if getattr(self, "_wpn_snap_dir", None) is None:
            self._wpn_snap_dir = Path(tempfile.gettempdir()) / "phoenix_wpn_snap"
        snap_dir: Path = self._wpn_snap_dir
        snap_dir.mkdir(parents=True, exist_ok=True)

        snap_db = snap_dir / "wpndatabase.db"
        shutil.copyfile(db_path, snap_db)
        for suffix in ("-wal", "-shm"):
            src = Path(str(db_path) + suffix)
            dst = Path(str(snap_db) + suffix)
            if src.exists():
                try:
                    shutil.copyfile(src, dst)
                except OSError:
                    pass
            elif dst.exists():
                try:
                    dst.unlink()
                except OSError:
                    pass
        return snap_db

    @staticmethod
    def _log_debug(line: str) -> None:
        try:
            from phoenix_v2.config import LOGS_DIR

            LOGS_DIR.mkdir(parents=True, exist_ok=True)
            with (LOGS_DIR / "notif_debug.log").open("a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%H:%M:%S')} {line}\n")
        except Exception:
            pass

    def _seed_wpn_db(self, db_path: Path) -> None:
        try:
            snap_db = self._snapshot_wpn_db(db_path)
            conn = sqlite3.connect(str(snap_db), timeout=1.0)
            try:
                cur = conn.execute("SELECT Id FROM Notification WHERE LOWER(Type) = 'toast'")
                rows = cur.fetchall()
                for (nid,) in rows:
                    self._seen_wpn_ids.add(int(nid))
                self._log_debug(f"Seeded WPN DB ({db_path}): {len(rows)} existing toasts")
            finally:
                conn.close()
        except Exception as exc:
            msg = f"[NOTIF] WPN DB seed warning: {exc}"
            print(msg)
            self._log_debug(msg)

    def _poll_wpn_db(self, db_path: Path) -> list[IncomingNotification]:
        # Always snapshot without relying on NTFS st_mtime/st_size (Windows memory-mapped WAL writes don't update stat immediately)
        results: list[IncomingNotification] = []
        snap_db = self._snapshot_wpn_db(db_path)
        conn = sqlite3.connect(str(snap_db), timeout=1.0)
        try:
            cur = conn.execute(
                """
                SELECT n.Id, COALESCE(h.PrimaryId, ''), n.Payload
                FROM Notification n
                LEFT JOIN NotificationHandler h ON n.HandlerId = h.RecordId
                WHERE LOWER(n.Type) = 'toast'
                ORDER BY n.Id DESC
                LIMIT 20
                """
            )
            rows = cur.fetchall()
        finally:
            conn.close()

        for nid, primary_id, payload in reversed(rows):
            nid_int = int(nid)
            if nid_int in self._seen_wpn_ids:
                continue
            self._seen_wpn_ids.add(nid_int)
            parsed = parse_wpn_xml(primary_id or "", payload or b"", notif_id=nid_int)
            if parsed:
                results.append(parsed)
        return results

    def _parse_winrt_toast(self, n: Any) -> Optional[IncomingNotification]:
        try:
            disp = ""
            aumid = ""
            try:
                disp = str(n.app_info.display_info.display_name or "")
            except Exception:
                pass
            try:
                aumid = str(getattr(n.app_info, "app_user_model_id", "") or "")
            except Exception:
                pass
            app_name = normalize_app_name(f"{disp} {aumid}")
            if app_name not in MESSAGING_APPS:
                return None
            binding = n.notification.visual.get_binding(KnownNotificationBindings.toast_generic)
            if not binding:
                return None
            texts = [t.text.strip() for t in binding.get_text_elements() if getattr(t, "text", "").strip()]
            if not texts:
                return None
            sender = texts[0]
            body = " ".join(texts[1:]) if len(texts) > 1 else ""
            return IncomingNotification(notif_id=int(n.id), app=app_name, sender=sender, body=body)
        except Exception:
            return None

    def handle_incoming(self, notif: IncomingNotification) -> dict[str, Any]:
        """Classify notification by OTP/noise filter + SQLite Contact Trust Tier."""
        if is_noise_notification(notif.sender, notif.body):
            self.db.log_audit("notif_daemon", f"ignored:{notif.app}:{notif.sender}", notif.body, "AUTO")
            return {"action": "IGNORE", "tier": TrustTier.TIER_4_IGNORE.value}

        tier = self.db.get_trust_tier(notif.sender, notif.app)
        self.db.log_message(notif.sender, notif.app, "in", notif.body, auto_handled=(tier == TrustTier.TIER_1_FRIEND))

        payload = {
            "notif_id": notif.notif_id,
            "app": notif.app,
            "sender": notif.sender,
            "body": notif.body,
            "trust_tier": tier.value,
        }
        self.bus.emit(EventType.NOTIFICATION, payload, source="notif_daemon")
        return {"action": "EMITTED", "tier": tier.value}

    def read_live_wpn_toasts(self, limit: int = 8) -> list[IncomingNotification]:
        """Read current live messaging toasts directly from Windows wpndatabase.db (read-only WAL snapshot)."""
        wpn_path = self._wpn_db_path()
        if not wpn_path:
            return []
        found: list[IncomingNotification] = []
        try:
            snap_db = self._snapshot_wpn_db(wpn_path)
            conn = sqlite3.connect(str(snap_db), timeout=1.0)
            try:
                cur = conn.execute(
                    """
                    SELECT n.Id, COALESCE(h.PrimaryId, ''), n.Payload
                    FROM Notification n
                    LEFT JOIN NotificationHandler h ON n.HandlerId = h.RecordId
                    WHERE LOWER(n.Type) = 'toast'
                    ORDER BY n.Id DESC
                    LIMIT ?
                    """,
                    (limit * 3,),
                )
                rows = cur.fetchall()
            finally:
                conn.close()
            for nid, primary_id, payload in rows:
                parsed = parse_wpn_xml(primary_id or "", payload or b"", notif_id=int(nid))
                if parsed and not is_noise_notification(parsed.sender, parsed.body):
                    found.append(parsed)
                    if len(found) >= limit:
                        break
        except Exception:
            pass
        return found

    def read_recent_summary(self) -> str:
        sections: list[str] = []
        pending = self.db.list_pending_approvals()
        if pending:
            lines = [f"- [{p['target']}] {p['proposed_content'][:120]}" for p in pending[:8]]
            sections.append("Pending approvals / drafts:\n" + "\n".join(lines))
        live_toasts = self.read_live_wpn_toasts(limit=6)
        if live_toasts:
            tlines = [f"- [{t.app}] {t.sender}: {t.body[:120]}" for t in live_toasts]
            sections.append("Active Windows notifications:\n" + "\n".join(tlines))
        if not sections:
            return "No unread pending notifications requiring action."
        return "\n\n".join(sections)
