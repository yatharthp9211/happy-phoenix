"""SQLite 3-layer memory, contact trust tiers, approvals, and task checkpoints."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from phoenix_v2.config import TrustTier


SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;

CREATE TABLE IF NOT EXISTS contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    app TEXT NOT NULL DEFAULT 'whatsapp',
    handle TEXT DEFAULT '',
    trust_tier TEXT NOT NULL DEFAULT 'TIER_3_APPROVAL',
    style_notes TEXT DEFAULT '',
    relationship_summary TEXT DEFAULT '',
    last_interaction_ts REAL DEFAULT 0,
    UNIQUE(name, app)
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contact_name TEXT NOT NULL,
    app TEXT NOT NULL,
    direction TEXT NOT NULL,
    content TEXT NOT NULL,
    auto_handled INTEGER NOT NULL DEFAULT 0,
    ts REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    target TEXT NOT NULL,
    proposed_content TEXT NOT NULL,
    context_json TEXT DEFAULT '{}',
    risk_reason TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'PENDING',
    created_ts REAL NOT NULL,
    resolved_ts REAL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS task_checkpoints (
    task_id TEXT PRIMARY KEY,
    goal TEXT NOT NULL,
    plan_json TEXT NOT NULL,
    current_step INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'RUNNING',
    last_observation TEXT DEFAULT '',
    retry_count INTEGER NOT NULL DEFAULT 0,
    created_ts REAL NOT NULL,
    updated_ts REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS episodic_memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    summary TEXT NOT NULL,
    tags TEXT DEFAULT '',
    ts REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    result TEXT NOT NULL,
    risk_tier TEXT NOT NULL,
    ts REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_summaries (
    app TEXT PRIMARY KEY,
    summary TEXT NOT NULL DEFAULT '',
    compacted_up_to_id INTEGER NOT NULL DEFAULT 0,
    updated_ts REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_sessions (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    created_ts REAL NOT NULL,
    updated_ts REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT '',
    updated_ts REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS study_sessions (
    id TEXT PRIMARY KEY,
    subject TEXT NOT NULL DEFAULT 'General Study',
    topic TEXT NOT NULL DEFAULT '',
    started_ts REAL NOT NULL,
    ended_ts REAL DEFAULT 0,
    focused_sec INTEGER NOT NULL DEFAULT 0,
    distracted_sec INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'ACTIVE'
);

CREATE TABLE IF NOT EXISTS study_todos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT 'General',
    completed INTEGER NOT NULL DEFAULT 0,
    created_ts REAL NOT NULL,
    completed_ts REAL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS video_activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    app_name TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'distraction',
    duration_sec INTEGER NOT NULL DEFAULT 0,
    day_key TEXT NOT NULL,
    last_seen_ts REAL NOT NULL,
    UNIQUE(title, day_key)
);

CREATE TABLE IF NOT EXISTS study_overrides (
    title_key TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    updated_ts REAL NOT NULL
);
"""


class PhoenixDB:
    """Thread-safe SQLite storage for PHOENIX v2."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SCHEMA_SQL)
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @staticmethod
    def _norm_contact_key(name: str) -> str:
        """Normalize contact names for alias matching (lowercase alphanumeric words only, emojis stripped)."""
        return " ".join("".join(ch.lower() if ch.isalnum() or ch.isspace() else " " for ch in (name or "")).split())

    def _find_contact_unlocked(self, name: str, app: str = "whatsapp") -> Optional[dict[str, Any]]:
        clean = (name or "").strip()
        app_l = (app or "whatsapp").lower().strip()
        if not clean:
            return None
        row = self._conn.execute(
            "SELECT * FROM contacts WHERE lower(name)=lower(?) AND lower(app)=lower(?)",
            (clean, app_l),
        ).fetchone()
        if row:
            return dict(row)
        target_key = self._norm_contact_key(clean)
        if not target_key:
            return None
        rows = self._conn.execute(
            "SELECT * FROM contacts WHERE lower(app)=lower(?)",
            (app_l,),
        ).fetchall()
        norm_matches = [dict(r) for r in rows if self._norm_contact_key(r["name"]) == target_key]
        if len(norm_matches) == 1:
            return norm_matches[0]
        # Unique word-prefix match (e.g. "udisha" -> "Udisha Mishra ✨" when unambiguous)
        prefix_matches = [
            dict(r)
            for r in rows
            if self._norm_contact_key(r["name"]).startswith(target_key + " ")
            or target_key.startswith(self._norm_contact_key(r["name"]) + " ")
        ]
        if len(prefix_matches) == 1:
            return prefix_matches[0]
        return None

    def upsert_contact(
        self,
        name: str,
        app: str = "whatsapp",
        trust_tier: TrustTier = TrustTier.TIER_3_APPROVAL,
        style_notes: str = "",
        relationship_summary: str = "",
        handle: str = "",
    ) -> None:
        with self._lock:
            existing = self._find_contact_unlocked(name, app)
            canonical_name = existing["name"] if existing else name.strip()
            self._conn.execute(
                """
                INSERT INTO contacts (name, app, handle, trust_tier, style_notes, relationship_summary, last_interaction_ts)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(name, app) DO UPDATE SET
                    trust_tier=excluded.trust_tier,
                    style_notes=CASE WHEN excluded.style_notes != '' THEN excluded.style_notes ELSE contacts.style_notes END,
                    relationship_summary=CASE WHEN excluded.relationship_summary != '' THEN excluded.relationship_summary ELSE contacts.relationship_summary END,
                    handle=CASE WHEN excluded.handle != '' THEN excluded.handle ELSE contacts.handle END,
                    last_interaction_ts=excluded.last_interaction_ts
                """,
                (canonical_name, app.lower().strip(), handle, trust_tier.value, style_notes, relationship_summary, time.time()),
            )
            self._conn.commit()

    def get_contact(self, name: str, app: str = "whatsapp") -> Optional[dict[str, Any]]:
        with self._lock:
            return self._find_contact_unlocked(name, app)

    def get_trust_tier(self, name: str, app: str = "whatsapp") -> TrustTier:
        contact = self.get_contact(name, app)
        if not contact:
            return TrustTier.TIER_3_APPROVAL
        try:
            return TrustTier(contact["trust_tier"])
        except ValueError:
            return TrustTier.TIER_3_APPROVAL

    def log_message(self, contact_name: str, app: str, direction: str, content: str, auto_handled: bool = False) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO messages (contact_name, app, direction, content, auto_handled, ts) VALUES (?, ?, ?, ?, ?, ?)",
                (contact_name, app.lower(), direction, content, int(auto_handled), time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def recent_messages(self, contact_name: str, app: str = "whatsapp", limit: int = 10) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM messages
                WHERE lower(contact_name)=lower(?) AND lower(app)=lower(?)
                ORDER BY ts DESC LIMIT ?
                """,
                (contact_name, app.lower(), limit),
            ).fetchall()
            return [dict(r) for r in reversed(rows)]

    def recent_chat_turns(self, limit: int = 24, app: str = "island_chat") -> list[dict[str, Any]]:
        """Return chronological multi-turn chat history for LLM context & UI restore."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, contact_name, direction, content, ts
                FROM messages
                WHERE lower(app)=lower(?)
                ORDER BY id DESC LIMIT ?
                """,
                (app.lower(), limit),
            ).fetchall()
        turns: list[dict[str, Any]] = []
        for r in reversed(rows):
            content = (r["content"] or "").strip()
            if not content:
                continue
            role = "user" if r["direction"] == "in" else "assistant"
            turns.append(
                {
                    "id": int(r["id"]),
                    "role": role,
                    "content": content,
                    "ts": float(r["ts"] or 0.0),
                }
            )
        return turns

    def uncompacted_chat_turns(self, app: str = "island_chat", after_id: int = 0) -> list[dict[str, Any]]:
        """Return chronological chat turns strictly newer than `after_id`."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, contact_name, direction, content, ts
                FROM messages
                WHERE lower(app)=lower(?) AND id > ?
                ORDER BY id ASC
                """,
                (app.lower(), int(after_id)),
            ).fetchall()
        turns: list[dict[str, Any]] = []
        for r in rows:
            content = (r["content"] or "").strip()
            if not content:
                continue
            role = "user" if r["direction"] == "in" else "assistant"
            turns.append(
                {
                    "id": int(r["id"]),
                    "role": role,
                    "content": content,
                    "ts": float(r["ts"] or 0.0),
                }
            )
        return turns

    def get_chat_summary(self, app: str = "island_chat") -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute(
                "SELECT app, summary, compacted_up_to_id, updated_ts FROM chat_summaries WHERE lower(app)=lower(?)",
                (app.lower(),),
            ).fetchone()
        if not row:
            return {"app": app.lower(), "summary": "", "compacted_up_to_id": 0, "updated_ts": 0.0}
        return dict(row)

    def save_chat_summary(self, summary: str, compacted_up_to_id: int, app: str = "island_chat") -> None:
        now = time.time()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO chat_summaries (app, summary, compacted_up_to_id, updated_ts)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(app) DO UPDATE SET
                    summary=excluded.summary,
                    compacted_up_to_id=excluded.compacted_up_to_id,
                    updated_ts=excluded.updated_ts
                """,
                (app.lower(), summary.strip(), int(compacted_up_to_id), now),
            )
            self._conn.commit()

    def clear_chat_history(self, app: str = "island_chat") -> int:
        """Delete stored chat turns and rolling summary for `app` without touching persistent memories."""
        with self._lock:
            cur = self._conn.execute("DELETE FROM messages WHERE lower(app)=lower(?)", (app.lower(),))
            self._conn.execute("DELETE FROM chat_summaries WHERE lower(app)=lower(?)", (app.lower(),))
            self._conn.commit()
            return int(cur.rowcount)

    # --- Multi-Session Chat Management & App Settings ---
    @staticmethod
    def session_app_key(session_id: str) -> str:
        return f"session:{session_id.strip()}"

    def create_session(self, title: str = "New Chat") -> dict[str, Any]:
        sid = str(uuid.uuid4())[:8]
        now = time.time()
        clean_title = (title or "New Chat").strip()[:64] or "New Chat"
        with self._lock:
            self._conn.execute(
                "INSERT INTO chat_sessions (id, title, created_ts, updated_ts) VALUES (?, ?, ?, ?)",
                (sid, clean_title, now, now),
            )
            self._conn.commit()
        return {"id": sid, "title": clean_title, "created_ts": now, "updated_ts": now}

    def list_sessions(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, title, created_ts, updated_ts FROM chat_sessions ORDER BY updated_ts DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            return [dict(r) for r in rows]

    def touch_session(self, session_id: str, auto_title_from: Optional[str] = None) -> None:
        now = time.time()
        with self._lock:
            row = self._conn.execute("SELECT title FROM chat_sessions WHERE id=?", (session_id,)).fetchone()
            if not row:
                title = " ".join((auto_title_from or "New Chat").split())[:48] or "New Chat"
                self._conn.execute(
                    "INSERT INTO chat_sessions (id, title, created_ts, updated_ts) VALUES (?, ?, ?, ?)",
                    (session_id, title, now, now),
                )
            else:
                cur_title = str(row["title"] or "")
                if auto_title_from and cur_title in ("", "New Chat"):
                    new_title = " ".join(auto_title_from.split())[:48]
                    self._conn.execute(
                        "UPDATE chat_sessions SET title=?, updated_ts=? WHERE id=?",
                        (new_title, now, session_id),
                    )
                else:
                    self._conn.execute("UPDATE chat_sessions SET updated_ts=? WHERE id=?", (now, session_id))
            self._conn.commit()

    def rename_session(self, session_id: str, new_title: str) -> bool:
        clean = " ".join((new_title or "").split()).strip()[:64]
        if not clean:
            return False
        with self._lock:
            cur = self._conn.execute(
                "UPDATE chat_sessions SET title=?, updated_ts=? WHERE id=?",
                (clean, time.time(), session_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def delete_session(self, session_id: str) -> bool:
        app_key = self.session_app_key(session_id)
        with self._lock:
            self._conn.execute("DELETE FROM messages WHERE lower(app)=lower(?)", (app_key,))
            self._conn.execute("DELETE FROM chat_summaries WHERE lower(app)=lower(?)", (app_key,))
            cur = self._conn.execute("DELETE FROM chat_sessions WHERE id=?", (session_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def clear_all_sessions(self) -> int:
        with self._lock:
            cur = self._conn.execute("DELETE FROM chat_sessions")
            self._conn.execute("DELETE FROM messages WHERE lower(app) LIKE 'session:%' OR lower(app)='island_chat'")
            self._conn.execute("DELETE FROM chat_summaries WHERE lower(app) LIKE 'session:%' OR lower(app)='island_chat'")
            self._conn.commit()
            return int(cur.rowcount)

    def get_setting(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._conn.execute("SELECT value FROM app_settings WHERE key=?", (key,)).fetchone()
            return str(row["value"]) if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO app_settings (key, value, updated_ts) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_ts=excluded.updated_ts
                """,
                (key, str(value), time.time()),
            )
            self._conn.commit()

    def list_contacts(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM contacts ORDER BY last_interaction_ts DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_contact(self, name: str, app: str = "whatsapp") -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM contacts WHERE lower(name)=lower(?) AND lower(app)=lower(?)",
                (name.strip(), app.lower().strip()),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def create_approval(
        self,
        kind: str,
        target: str,
        proposed_content: str,
        risk_reason: str = "",
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        aid = str(uuid.uuid4())[:8]
        now = time.time()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO approvals (id, kind, target, proposed_content, context_json, risk_reason, status, created_ts)
                VALUES (?, ?, ?, ?, ?, ?, 'PENDING', ?)
                """,
                (aid, kind, target, proposed_content, json.dumps(context or {}), risk_reason, now),
            )
            self._conn.commit()
        return {
            "id": aid,
            "kind": kind,
            "target": target,
            "proposed_content": proposed_content,
            "context": context or {},
            "risk_reason": risk_reason,
            "status": "PENDING",
            "created_ts": now,
        }

    def list_pending_approvals(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM approvals WHERE status='PENDING' ORDER BY created_ts ASC"
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["context"] = json.loads(d.pop("context_json") or "{}")
                out.append(d)
            return out

    def resolve_approval(self, approval_id: str, status: str, edited_content: str | None = None) -> Optional[dict[str, Any]]:
        with self._lock:
            if edited_content is not None:
                self._conn.execute(
                    "UPDATE approvals SET status=?, proposed_content=?, resolved_ts=? WHERE id=?",
                    (status, edited_content, time.time(), approval_id),
                )
            else:
                self._conn.execute(
                    "UPDATE approvals SET status=?, resolved_ts=? WHERE id=?",
                    (status, time.time(), approval_id),
                )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["context"] = json.loads(d.pop("context_json") or "{}")
            return d

    def resolve_approval_if_pending(
        self,
        approval_id: str,
        status: str,
        edited_content: str | None = None,
    ) -> Optional[dict[str, Any]]:
        """Atomically resolve an approval ONLY if it is currently PENDING.

        Returns None if the approval does not exist or was already resolved
        (preventing duplicate sends on double-click or replayed events).
        """
        with self._lock:
            if edited_content is not None:
                cur = self._conn.execute(
                    "UPDATE approvals SET status=?, proposed_content=?, resolved_ts=? WHERE id=? AND status='PENDING'",
                    (status, edited_content, time.time(), approval_id),
                )
            else:
                cur = self._conn.execute(
                    "UPDATE approvals SET status=?, resolved_ts=? WHERE id=? AND status='PENDING'",
                    (status, time.time(), approval_id),
                )
            self._conn.commit()
            if cur.rowcount == 0:
                return None
            row = self._conn.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["context"] = json.loads(d.pop("context_json") or "{}")
            return d

    def save_checkpoint(
        self,
        goal: str,
        plan: list[str],
        current_step: int = 0,
        status: str = "RUNNING",
        last_observation: str = "",
        retry_count: int = 0,
        task_id: str | None = None,
    ) -> str:
        tid = task_id or str(uuid.uuid4())[:8]
        now = time.time()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO task_checkpoints (task_id, goal, plan_json, current_step, status, last_observation, retry_count, created_ts, updated_ts)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    plan_json=excluded.plan_json,
                    current_step=excluded.current_step,
                    status=excluded.status,
                    last_observation=excluded.last_observation,
                    retry_count=excluded.retry_count,
                    updated_ts=excluded.updated_ts
                """,
                (tid, goal, json.dumps(plan), current_step, status, last_observation, retry_count, now, now),
            )
            self._conn.commit()
        return tid

    def get_checkpoint(self, task_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM task_checkpoints WHERE task_id=?", (task_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["plan"] = json.loads(d.pop("plan_json") or "[]")
            return d

    def add_memory(self, summary: str, tags: str = "") -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO episodic_memories (summary, tags, ts) VALUES (?, ?, ?)",
                (summary.strip(), tags.strip(), time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def add_memory_unique(self, summary: str, tags: str = "") -> Optional[int]:
        """Insert a persistent memory if an identical summary isn't already saved."""
        clean = " ".join((summary or "").split()).strip()
        if not clean:
            return None
        with self._lock:
            existing = self._conn.execute(
                "SELECT id FROM episodic_memories WHERE lower(summary)=lower(?) LIMIT 1",
                (clean,),
            ).fetchone()
            if existing:
                return None
            cur = self._conn.execute(
                "INSERT INTO episodic_memories (summary, tags, ts) VALUES (?, ?, ?)",
                (clean, tags.strip(), time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def delete_memory(self, memory_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM episodic_memories WHERE id=?", (int(memory_id),))
            self._conn.commit()
            return cur.rowcount > 0

    def forget_memories_matching(self, query: str) -> int:
        clean = (query or "").strip().lower()
        if not clean:
            return 0
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM episodic_memories WHERE lower(summary) LIKE ? OR lower(tags) LIKE ?",
                (f"%{clean}%", f"%{clean}%"),
            )
            self._conn.commit()
            return int(cur.rowcount)

    def recent_memories(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM episodic_memories ORDER BY ts DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in reversed(rows)]

    def log_audit(self, actor: str, action: str, result: str, risk_tier: str = "AUTO") -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO audit_log (actor, action, result, risk_tier, ts) VALUES (?, ?, ?, ?, ?)",
                (actor, action, result[:500], risk_tier, time.time()),
            )
            self._conn.commit()

    def get_briefing_since(self, since_ts: float) -> dict[str, Any]:
        with self._lock:
            auto_replies = self._conn.execute(
                "SELECT COUNT(*) FROM messages WHERE direction='out' AND auto_handled=1 AND ts >= ?",
                (since_ts,),
            ).fetchone()[0]
            pending_approvals = self._conn.execute(
                "SELECT COUNT(*) FROM approvals WHERE status='PENDING'"
            ).fetchone()[0]
            completed_tasks = self._conn.execute(
                "SELECT COUNT(*) FROM task_checkpoints WHERE status='DONE' AND updated_ts >= ?",
                (since_ts,),
            ).fetchone()[0]
        return {
            "auto_replies": int(auto_replies),
            "pending_approvals": int(pending_approvals),
            "completed_tasks": int(completed_tasks),
        }

    # -----------------------------------------------------------------------
    # Study Companion Suite: Sessions, To-Dos, Video Waste Tracker & Overrides
    # -----------------------------------------------------------------------

    @staticmethod
    def _day_key(ts: Optional[float] = None) -> str:
        return time.strftime("%Y-%m-%d", time.localtime(ts if ts is not None else time.time()))

    @staticmethod
    def _norm_title_key(title: str) -> str:
        return " ".join((title or "").strip().lower().split())[:180]

    def start_study_session(self, subject: str = "General Study", topic: str = "") -> dict[str, Any]:
        sid = str(uuid.uuid4())[:8]
        now = time.time()
        subj = " ".join((subject or "General Study").split()).strip()[:80] or "General Study"
        top = " ".join((topic or "").split()).strip()[:160]
        with self._lock:
            self._conn.execute(
                "UPDATE study_sessions SET status='COMPLETED', ended_ts=? WHERE status IN ('ACTIVE', 'PAUSED')",
                (now,),
            )
            self._conn.execute(
                """
                INSERT INTO study_sessions (id, subject, topic, started_ts, ended_ts, focused_sec, distracted_sec, status)
                VALUES (?, ?, ?, ?, 0, 0, 0, 'ACTIVE')
                """,
                (sid, subj, top, now),
            )
            self._conn.commit()
        return {
            "id": sid,
            "subject": subj,
            "topic": top,
            "started_ts": now,
            "ended_ts": 0.0,
            "focused_sec": 0,
            "distracted_sec": 0,
            "status": "ACTIVE",
        }

    def update_study_session(
        self,
        session_id: str,
        *,
        focused_sec: Optional[int] = None,
        distracted_sec: Optional[int] = None,
        topic: Optional[str] = None,
        status: Optional[str] = None,
        ended_ts: Optional[float] = None,
    ) -> bool:
        fields: list[str] = []
        vals: list[Any] = []
        if focused_sec is not None:
            fields.append("focused_sec=?")
            vals.append(max(0, int(focused_sec)))
        if distracted_sec is not None:
            fields.append("distracted_sec=?")
            vals.append(max(0, int(distracted_sec)))
        if topic is not None:
            fields.append("topic=?")
            vals.append(" ".join(topic.split()).strip()[:160])
        if status is not None:
            fields.append("status=?")
            vals.append(str(status).upper())
        if ended_ts is not None:
            fields.append("ended_ts=?")
            vals.append(float(ended_ts))
        if not fields:
            return False
        vals.append(session_id)
        with self._lock:
            cur = self._conn.execute(
                f"UPDATE study_sessions SET {', '.join(fields)} WHERE id=?",
                tuple(vals),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def get_active_study_session(self) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM study_sessions WHERE status IN ('ACTIVE', 'PAUSED') ORDER BY started_ts DESC LIMIT 1"
            ).fetchone()
            return dict(row) if row else None

    def get_today_study_stats(self, now_ts: Optional[float] = None) -> dict[str, Any]:
        now = now_ts if now_ts is not None else time.time()
        lt = time.localtime(now)
        day_start = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, lt.tm_wday, lt.tm_yday, lt.tm_isdst))
        with self._lock:
            row = self._conn.execute(
                """
                SELECT COUNT(*) AS sessions,
                       COALESCE(SUM(focused_sec), 0) AS focused_sec,
                       COALESCE(SUM(distracted_sec), 0) AS distracted_sec
                FROM study_sessions
                WHERE started_ts >= ?
                """,
                (day_start,),
            ).fetchone()
        return {
            "sessions": int(row["sessions"]) if row else 0,
            "focused_sec": int(row["focused_sec"]) if row else 0,
            "distracted_sec": int(row["distracted_sec"]) if row else 0,
        }

    def add_todo(self, title: str, subject: str = "General") -> dict[str, Any]:
        clean = " ".join((title or "").split()).strip()[:200]
        if not clean:
            raise ValueError("Todo title cannot be empty")
        subj = " ".join((subject or "General").split()).strip()[:60] or "General"
        now = time.time()
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO study_todos (title, subject, completed, created_ts, completed_ts) VALUES (?, ?, 0, ?, 0)",
                (clean, subj, now),
            )
            self._conn.commit()
            tid = int(cur.lastrowid)
        return {
            "id": tid,
            "title": clean,
            "subject": subj,
            "completed": 0,
            "created_ts": now,
            "completed_ts": 0.0,
        }

    def list_todos(self, include_completed: bool = True, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            if include_completed:
                rows = self._conn.execute(
                    "SELECT * FROM study_todos ORDER BY completed ASC, id DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM study_todos WHERE completed=0 ORDER BY id DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
            return [dict(r) for r in rows]

    def toggle_todo(self, todo_id: int, completed: Optional[bool] = None) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM study_todos WHERE id=?", (int(todo_id),)).fetchone()
            if not row:
                return None
            new_state = (1 if completed else 0) if completed is not None else (0 if row["completed"] else 1)
            comp_ts = time.time() if new_state else 0.0
            self._conn.execute(
                "UPDATE study_todos SET completed=?, completed_ts=? WHERE id=?",
                (new_state, comp_ts, int(todo_id)),
            )
            self._conn.commit()
            updated = self._conn.execute("SELECT * FROM study_todos WHERE id=?", (int(todo_id),)).fetchone()
            return dict(updated) if updated else None

    def delete_todo(self, todo_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM study_todos WHERE id=?", (int(todo_id),))
            self._conn.commit()
            return cur.rowcount > 0

    def record_video_activity(
        self,
        title: str,
        app_name: str = "",
        category: str = "distraction",
        duration_sec: int = 2,
        now_ts: Optional[float] = None,
    ) -> None:
        clean_title = " ".join((title or "").split()).strip()[:180]
        if not clean_title:
            return
        cat = "lecture" if str(category).strip().lower() == "lecture" else "distraction"
        now = now_ts if now_ts is not None else time.time()
        dk = self._day_key(now)
        dur = max(1, int(duration_sec))
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO video_activity (title, app_name, category, duration_sec, day_key, last_seen_ts)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(title, day_key) DO UPDATE SET
                    duration_sec = video_activity.duration_sec + excluded.duration_sec,
                    category = excluded.category,
                    app_name = CASE WHEN excluded.app_name != '' THEN excluded.app_name ELSE video_activity.app_name END,
                    last_seen_ts = excluded.last_seen_ts
                """,
                (clean_title, (app_name or "").strip()[:60], cat, dur, dk, now),
            )
            self._conn.commit()

    def reclassify_today_video(self, title: str, category: str, now_ts: Optional[float] = None) -> int:
        clean_title = " ".join((title or "").split()).strip()[:180]
        if not clean_title:
            return 0
        cat = "lecture" if str(category).strip().lower() == "lecture" else "distraction"
        dk = self._day_key(now_ts)
        with self._lock:
            cur = self._conn.execute(
                "UPDATE video_activity SET category=? WHERE lower(title)=lower(?) AND day_key=?",
                (cat, clean_title, dk),
            )
            self._conn.commit()
            return int(cur.rowcount)

    def get_today_video_stats(self, now_ts: Optional[float] = None, limit: int = 12) -> dict[str, Any]:
        dk = self._day_key(now_ts)
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM video_activity WHERE day_key=? ORDER BY last_seen_ts DESC LIMIT ?",
                (dk, int(limit)),
            ).fetchall()
            totals = self._conn.execute(
                """
                SELECT category, COALESCE(SUM(duration_sec), 0) AS total_sec
                FROM video_activity
                WHERE day_key=?
                GROUP BY category
                """,
                (dk,),
            ).fetchall()
        lecture_sec = 0
        wasted_sec = 0
        for r in totals:
            if r["category"] == "lecture":
                lecture_sec = int(r["total_sec"])
            else:
                wasted_sec += int(r["total_sec"])
        return {
            "day_key": dk,
            "lecture_sec": lecture_sec,
            "wasted_sec": wasted_sec,
            "recent": [dict(r) for r in rows],
        }

    def set_study_override(self, title: str, category: str) -> None:
        key = self._norm_title_key(title)
        if not key:
            return
        cat = "lecture" if str(category).strip().lower() == "lecture" else "distraction"
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO study_overrides (title_key, category, updated_ts)
                VALUES (?, ?, ?)
                ON CONFLICT(title_key) DO UPDATE SET category=excluded.category, updated_ts=excluded.updated_ts
                """,
                (key, cat, time.time()),
            )
            self._conn.commit()

    def get_study_override(self, title: str) -> Optional[str]:
        key = self._norm_title_key(title)
        if not key:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT category FROM study_overrides WHERE title_key=?",
                (key,),
            ).fetchone()
            return str(row["category"]) if row else None
