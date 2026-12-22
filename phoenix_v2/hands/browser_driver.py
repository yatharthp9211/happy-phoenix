"""Tier 1 Browser Hands: Playwright persistent-profile / CDP driver.

All Playwright sync API operations are marshalled onto a single dedicated
worker thread so calling BrowserDriver from different background threads never
triggers greenlet cross-thread crashes.
"""

from __future__ import annotations

import queue
import threading
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

try:
    from playwright.sync_api import sync_playwright  # type: ignore
except ImportError:
    sync_playwright = None

_ALLOWED_SCHEMES = {"http", "https"}


def _validate_http_url(raw_url: str) -> tuple[bool, str]:
    """Validate and normalize a URL to http/https only; reject dangerous schemes."""
    cleaned = (raw_url or "").strip()
    if not cleaned:
        return False, "Empty URL"
    parsed = urlparse(cleaned)
    if not parsed.scheme:
        # Handle bare hostnames like "example.com" or "youtube.com/watch?v=1"
        cleaned = "https://" + cleaned
        parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in _ALLOWED_SCHEMES:
        return False, f"Unsupported URL scheme '{scheme}'"
    if not parsed.netloc:
        return False, f"Invalid URL host in '{cleaned}'"
    return True, cleaned


class BrowserDriver:
    """Thread-safe lazy Playwright browser controller using a persistent local profile."""

    def __init__(self, user_data_dir: Path) -> None:
        self.user_data_dir = user_data_dir
        self._pw: Any = None
        self._ctx: Any = None
        self._page: Any = None
        self._lock = threading.Lock()
        self._queue: "queue.Queue[tuple[Callable[[], Any], threading.Event, list[Any]] | None]" = queue.Queue()
        self._worker: threading.Thread | None = None

    @property
    def available(self) -> bool:
        return sync_playwright is not None

    def _ensure_worker(self) -> None:
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return
            self._worker = threading.Thread(
                target=self._worker_loop,
                name="phoenix-playwright-worker",
                daemon=True,
            )
            self._worker.start()

    def _worker_loop(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                self._close_on_worker()
                return
            fn, done_ev, box = item
            try:
                box.append((True, fn()))
            except Exception as exc:
                box.append((False, exc))
            finally:
                done_ev.set()

    def _call_on_worker(self, fn: Callable[[], Any], timeout: float = 35.0) -> Any:
        self._ensure_worker()
        done_ev = threading.Event()
        box: list[Any] = []
        self._queue.put((fn, done_ev, box))
        if not done_ev.wait(timeout=timeout):
            raise TimeoutError("Playwright worker timed out")
        ok, val = box[0]
        if not ok:
            raise val
        return val

    def _ensure_started_on_worker(self) -> bool:
        if self._page is not None:
            return True
        if not sync_playwright:
            return False
        self.user_data_dir.mkdir(parents=True, exist_ok=True)
        self._pw = sync_playwright().start()
        self._ctx = self._pw.chromium.launch_persistent_context(
            str(self.user_data_dir),
            headless=False,
            viewport={"width": 1280, "height": 800},
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--disable-session-crashed-bubble",
            ],
        )
        self._page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        return True

    def _close_on_worker(self) -> None:
        try:
            if self._ctx:
                self._ctx.close()
            if self._pw:
                self._pw.stop()
        except Exception:
            pass
        self._ctx = None
        self._pw = None
        self._page = None

    def ensure_started(self) -> bool:
        if not sync_playwright:
            return False
        return bool(self._call_on_worker(self._ensure_started_on_worker))

    def navigate(self, url: str) -> str:
        ok, normalized = _validate_http_url(url)
        if not ok:
            return f"BLOCKED_URL: {normalized}"
        if not sync_playwright:
            import webbrowser
            webbrowser.open(normalized)
            return f"Opened {normalized} in default browser (Playwright not installed)"

        def _nav() -> str:
            if not self._ensure_started_on_worker():
                import webbrowser
                webbrowser.open(normalized)
                return f"Opened {normalized} in default browser (Playwright not installed)"
            self._page.goto(normalized, wait_until="domcontentloaded", timeout=20000)
            return f"Navigated to {normalized} (title: {self._page.title()})"

        return str(self._call_on_worker(_nav))

    @property
    def has_active_page(self) -> bool:
        return bool(sync_playwright is not None and self._worker is not None and self._worker.is_alive() and self._page is not None)

    def run_on_page(
        self,
        fn: Callable[[Any], Any],
        *,
        ensure_started: bool = True,
        timeout: float = 30.0,
    ) -> Any:
        """Execute a Playwright callback on the dedicated single worker thread."""
        if not sync_playwright:
            raise RuntimeError("Playwright not installed")

        def _task() -> Any:
            if ensure_started:
                if not self._ensure_started_on_worker():
                    raise RuntimeError("Playwright failed to start")
            elif self._page is None:
                raise RuntimeError("NO_ACTIVE_PAGE")
            return fn(self._page)

        return self._call_on_worker(_task, timeout=timeout)

    def read_page_text(self, max_chars: int = 2500) -> str:
        if not sync_playwright or self._worker is None or not self._worker.is_alive():
            return "NO_ACTIVE_PAGE"

        def _read() -> str:
            if not self._page:
                return "NO_ACTIVE_PAGE"
            text = self._page.inner_text("body")
            return text[:max_chars]

        return str(self._call_on_worker(_read))

    def close(self) -> None:
        with self._lock:
            worker = self._worker
            self._worker = None
        if worker is not None and worker.is_alive():
            self._queue.put(None)
            worker.join(timeout=5.0)
        else:
            self._close_on_worker()
