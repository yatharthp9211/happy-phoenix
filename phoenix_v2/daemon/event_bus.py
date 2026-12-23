"""Thread-safe + asyncio-friendly Event Bus for PHOENIX v2."""

from __future__ import annotations

import asyncio
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable


class EventType(str, Enum):
    NOTIFICATION = "NOTIFICATION"
    USER_MESSAGE = "USER_MESSAGE"
    VOICE_INPUT = "VOICE_INPUT"
    PLAN_CREATED = "PLAN_CREATED"
    STEP_UPDATE = "STEP_UPDATE"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    APPROVAL_DECISION = "APPROVAL_DECISION"
    ASSISTANT_REPLY = "ASSISTANT_REPLY"
    ASSISTANT_STREAM_START = "ASSISTANT_STREAM_START"
    ASSISTANT_STREAM_CHUNK = "ASSISTANT_STREAM_CHUNK"
    ASSISTANT_STREAM_END = "ASSISTANT_STREAM_END"
    STATUS_CHANGE = "STATUS_CHANGE"
    BRIEFING_READY = "BRIEFING_READY"
    STOP_REQUESTED = "STOP_REQUESTED"
    SESSION_CHANGED = "SESSION_CHANGED"
    SETTINGS_CHANGED = "SETTINGS_CHANGED"
    OPEN_MAIN_APP = "OPEN_MAIN_APP"
    MOOD_OVERRIDE = "MOOD_OVERRIDE"
    QUICK_REPLIES = "QUICK_REPLIES"
    ERROR_OCCURRED = "ERROR_OCCURRED"
    STUDY_STATUS = "STUDY_STATUS"
    STUDY_ALERT = "STUDY_ALERT"
    STUDY_COMMAND = "STUDY_COMMAND"
    THOUGHT_BUBBLE = "THOUGHT_BUBBLE"


@dataclass
class Event:
    type: EventType
    payload: dict[str, Any] = field(default_factory=dict)
    source: str = "system"
    timestamp: float = field(default_factory=time.time)


Subscriber = Callable[[Event], Any]


class EventBus:
    """Lightweight pub/sub bus safe across PyQt6, background threads, and asyncio."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._subscribers: dict[EventType, list[Subscriber]] = defaultdict(list)
        self._wildcard: list[Subscriber] = []
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self, event_type: EventType | None, callback: Subscriber) -> None:
        with self._lock:
            if event_type is None:
                if callback not in self._wildcard:
                    self._wildcard.append(callback)
            else:
                if callback not in self._subscribers[event_type]:
                    self._subscribers[event_type].append(callback)

    def unsubscribe(self, event_type: EventType | None, callback: Subscriber) -> None:
        with self._lock:
            target = self._wildcard if event_type is None else self._subscribers[event_type]
            if callback in target:
                target.remove(callback)

    def emit(self, event_type: EventType, payload: dict[str, Any] | None = None, source: str = "system") -> Event:
        event = Event(type=event_type, payload=payload or {}, source=source)
        with self._lock:
            callbacks = list(self._subscribers.get(event_type, ())) + list(self._wildcard)

        for cb in callbacks:
            try:
                if asyncio.iscoroutinefunction(cb):
                    if self._loop and self._loop.is_running():
                        asyncio.run_coroutine_threadsafe(cb(event), self._loop)
                    else:
                        asyncio.run(cb(event))
                else:
                    cb(event)
            except Exception as exc:
                print(f"[EVENT_BUS] subscriber {getattr(cb, '__name__', cb)} failed on {event_type}: {exc}")
        return event
