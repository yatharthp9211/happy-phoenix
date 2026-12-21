"""24/7 Laptop Watchdog: Keep-Awake, Health Recovery, Away Briefing & Sleep Consolidation."""

from __future__ import annotations

import ctypes
import datetime
import sys
import threading
import time
from typing import Callable, Optional

from phoenix_v2.config import PhoenixConfig
from phoenix_v2.daemon.event_bus import EventBus, EventType
from phoenix_v2.memory.db import PhoenixDB


ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def set_system_keep_awake(enabled: bool) -> bool:
    """Prevent Windows sleep while unattended (display may still turn off)."""
    if sys.platform != "win32":
        return False
    try:
        flags = (ES_CONTINUOUS | ES_SYSTEM_REQUIRED) if enabled else ES_CONTINUOUS
        ctypes.windll.kernel32.SetThreadExecutionState(flags)
        return True
    except Exception:
        return False


class PhoenixWatchdog:
    """Monitors 24/7 health, triggers overnight consolidation, and builds welcome-back briefings."""

    def __init__(
        self,
        cfg: PhoenixConfig,
        db: PhoenixDB,
        bus: EventBus,
        health_check_fn: Optional[Callable[[], bool]] = None,
        restart_fn: Optional[Callable[[], None]] = None,
        consolidate_fn: Optional[Callable[[], str]] = None,
    ) -> None:
        self.cfg = cfg
        self.db = db
        self.bus = bus
        self.health_check_fn = health_check_fn
        self.restart_fn = restart_fn
        self.consolidate_fn = consolidate_fn
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_consolidation_day: Optional[datetime.date] = None
        self._away_since: float = time.time()

    def start(self) -> None:
        set_system_keep_awake(True)
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="phoenix-watchdog", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        set_system_keep_awake(False)

    def mark_user_returned(self) -> dict[str, int]:
        """Compute welcome-back briefing since user went away and emit to Dynamic Island."""
        briefing = self.db.get_briefing_since(self._away_since)
        self._away_since = time.time()
        self.bus.emit(EventType.BRIEFING_READY, briefing, source="watchdog")
        return briefing

    def _loop(self) -> None:
        consecutive_failures = 0
        while not self._stop.is_set():
            # 1. Server health watchdog
            if self.health_check_fn:
                try:
                    healthy = self.health_check_fn()
                except Exception:
                    healthy = False
                if healthy:
                    consecutive_failures = 0
                else:
                    consecutive_failures += 1
                    if consecutive_failures >= 2 and self.restart_fn:
                        self.bus.emit(EventType.STATUS_CHANGE, {"state": "recovering", "color": "red"})
                        try:
                            self.restart_fn()
                            consecutive_failures = 0
                            self.bus.emit(EventType.STATUS_CHANGE, {"state": "idle", "color": "green"})
                        except Exception as exc:
                            print(f"[WATCHDOG] restart failed: {exc}")

            # 2. Overnight Sleep Consolidation (default 3:00 AM)
            now = datetime.datetime.now()
            if (
                now.hour == self.cfg.sleep_consolidation_hour
                and self._last_consolidation_day != now.date()
                and self.consolidate_fn
            ):
                try:
                    summary = self.consolidate_fn()
                    if summary:
                        self.db.add_memory(summary, tags="sleep_consolidation")
                    self._last_consolidation_day = now.date()
                except Exception as exc:
                    print(f"[WATCHDOG] sleep consolidation error: {exc}")

            self._stop.wait(15.0)
