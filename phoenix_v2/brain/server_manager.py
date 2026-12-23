"""Dual llama-server.exe manager: 8B/9B GPU Brain (8123) + 2B CPU Vision Sidecar (8124).

Zero restarts of the GPU brain: vision runs on-demand on CPU (-ngl 0) using
Liquid-Fusion-VL-2B or Qwen3-VL-2B whenever Windows UIA cannot see a canvas.
"""

from __future__ import annotations

import atexit
import base64
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

try:
    import requests  # type: ignore
except ImportError:
    requests = None  # type: ignore

from phoenix_v2.config import LOGS_DIR, PhoenixConfig


class GPUNotAvailableError(RuntimeError):
    """Raised when require_gpu=True and no active NVIDIA GPU is detected."""


def detect_nvidia_gpu() -> tuple[bool, str]:
    """Return (True, gpu_name) only if an active NVIDIA GPU is powered on and visible."""
    exe = shutil.which("nvidia-smi") or r"C:\Windows\System32\nvidia-smi.exe"
    if not exe or not Path(exe).is_file():
        return False, "nvidia-smi not found"
    try:
        proc = subprocess.run(
            [exe, "--query-gpu=name,memory.total", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = (proc.stdout or "").strip()
        if proc.returncode == 0 and out and "no devices" not in out.lower():
            return True, out.splitlines()[0].strip()
        err = (proc.stderr or out or "No active NVIDIA GPU").strip()
        return False, err.splitlines()[0]
    except Exception as exc:
        return False, f"GPU check failed: {exc}"


_WIN_JOB_HANDLE = None


def _attach_kill_on_close_job(proc: subprocess.Popen[bytes]) -> None:
    """Bind child llama-server.exe to a Windows Job Object with KILL_ON_JOB_CLOSE.

    Guarantees Windows kills llama-server.exe and frees 100% VRAM the instant
    Python exits—even if the user clicks the terminal X button or kills Python.
    """
    global _WIN_JOB_HANDLE
    import sys

    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        if _WIN_JOB_HANDLE is None:
            job = kernel32.CreateJobObjectW(None, None)
            if not job:
                return

            class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD),
                ]

            class IO_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("ReadOperationCount", ctypes.c_uint64),
                    ("WriteOperationCount", ctypes.c_uint64),
                    ("OtherOperationCount", ctypes.c_uint64),
                    ("ReadTransferCount", ctypes.c_uint64),
                    ("WriteTransferCount", ctypes.c_uint64),
                    ("OtherTransferCount", ctypes.c_uint64),
                ]

            class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                    ("IoInfo", IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            ok = kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
            if not ok:
                return
            _WIN_JOB_HANDLE = job

        kernel32.AssignProcessToJobObject(_WIN_JOB_HANDLE, int(proc._handle))
    except Exception:
        pass


class _LlamaInstance:
    def __init__(
        self,
        name: str,
        server_path: Optional[Path],
        model_path: Optional[Path],
        port: int,
        ctx: int,
        ngl: int,
        mmproj_path: Optional[Path] = None,
        threads: Optional[int] = None,
    ) -> None:
        self.name = name
        self.server_path = server_path
        self.model_path = model_path
        self.mmproj_path = mmproj_path
        self.port = port
        self.ctx = ctx
        self.ngl = ngl
        self.threads = threads
        self.base_url = f"http://127.0.0.1:{port}"
        self.proc: Optional[subprocess.Popen[bytes]] = None
        self._log_fp = None
        self._lock = threading.Lock()
        self._log_path = LOGS_DIR / f"llama_{name}.log"

    def build_cmd(self) -> list[str]:
        cmd = [
            str(self.server_path),
            "-m", str(self.model_path),
            "--port", str(self.port),
            "--ctx-size", str(self.ctx),
            "-ngl", str(self.ngl),
            "--flash-attn", "on",
            "--jinja",
            "--cache-type-k", "q8_0",
            "--cache-type-v", "q8_0",
            "--parallel", "1",
            "--no-webui",
        ]
        if self.threads:
            cmd += ["--threads", str(self.threads)]
        if self.mmproj_path:
            cmd += ["--mmproj", str(self.mmproj_path)]
        return cmd

    def is_healthy(self, timeout: float = 2.0) -> bool:
        try:
            r = requests.get(f"{self.base_url}/health", timeout=timeout)
            return r.status_code == 200
        except Exception:
            return False

    def start(self, wait_seconds: float = 120.0) -> bool:
        with self._lock:
            if self.is_healthy(timeout=1.0):
                return True
            if not self.server_path or not self.server_path.is_file():
                raise RuntimeError(f"[{self.name}] Missing llama-server.exe (set PHOENIX_LLAMA_SERVER).")
            if not self.model_path or not self.model_path.is_file():
                raise RuntimeError(f"[{self.name}] Missing model GGUF: {self.model_path}")
            self.stop_locked()
            self._log_fp = open(self._log_path, "ab", buffering=0)
            self._log_fp.write(f"\n=== spawn {self.name} {time.strftime('%Y-%m-%d %H:%M:%S')} ===\n".encode())
            self.proc = subprocess.Popen(
                self.build_cmd(),
                stdout=self._log_fp,
                stderr=self._log_fp,
                cwd=str(self.server_path.parent),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            _attach_kill_on_close_job(self.proc)
        deadline = time.time() + wait_seconds
        while time.time() < deadline:
            if self.is_healthy(timeout=1.5):
                return True
            if self.proc and self.proc.poll() is not None:
                raise RuntimeError(f"[{self.name}] llama-server exited early (code {self.proc.returncode}). Check {self._log_path}")
            time.sleep(0.5)
        raise TimeoutError(f"[{self.name}] llama-server did not become healthy within {wait_seconds}s")

    def stop_locked(self) -> None:
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=5)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
        self.proc = None
        if self._log_fp:
            try:
                self._log_fp.close()
            except Exception:
                pass
            self._log_fp = None

    def stop(self) -> None:
        with self._lock:
            self.stop_locked()


class DualServerManager:
    """Manages GPU Brain (Port 8123) and lazy CPU Vision Sidecar (Port 8124)."""

    def __init__(
        self,
        cfg: PhoenixConfig,
        gpu_check_fn: Optional[Callable[[], tuple[bool, str]]] = None,
    ) -> None:
        self.cfg = cfg
        self._gpu_check_fn = gpu_check_fn or detect_nvidia_gpu
        self.brain = _LlamaInstance(
            name="brain_gpu",
            server_path=cfg.llama_server_path,
            model_path=cfg.brain_model_path,
            port=cfg.brain_port,
            ctx=cfg.brain_ctx,
            ngl=cfg.brain_ngl,
            mmproj_path=None,
        )
        self.vision = _LlamaInstance(
            name="vision_cpu",
            server_path=cfg.llama_server_path,
            model_path=cfg.vision_model_path,
            mmproj_path=cfg.vision_mmproj_path,
            port=cfg.vision_port,
            ctx=cfg.vision_ctx,
            ngl=0,
            threads=cfg.vision_threads,
        )
        self._vision_idle_lock = threading.Lock()
        self._vision_idle_timer: Optional[threading.Timer] = None
        atexit.register(self.shutdown)

    def has_gpu(self) -> tuple[bool, str]:
        return self._gpu_check_fn()

    def _assert_gpu_if_required(self) -> None:
        if self.cfg.require_gpu:
            ok, info = self.has_gpu()
            if not ok:
                raise GPUNotAvailableError(
                    f"[GPU-GUARD] No active NVIDIA GPU detected ({info}). "
                    "Refusing to run any model on CPU/battery. Switch GPU on or set PHOENIX_REQUIRE_GPU=0."
                )

    def start_brain(self) -> bool:
        self._assert_gpu_if_required()
        return self.brain.start()

    def restart_brain(self, model_path: Optional[Path] = None) -> bool:
        """Stop the active brain llama-server and restart it with an updated GGUF model."""
        if model_path is not None:
            self.cfg.brain_model_path = Path(model_path)
            self.brain.model_path = Path(model_path)
        self.brain.stop()
        return self.start_brain()

    def _touch_vision_idle_timer(self) -> None:
        """Reset the idle auto-unload timer so the CPU vision sidecar frees RAM after inactivity."""
        timeout_s = int(getattr(self.cfg, "vision_idle_timeout_sec", 90) or 0)
        if timeout_s <= 0:
            return
        with self._vision_idle_lock:
            if self._vision_idle_timer is not None:
                try:
                    self._vision_idle_timer.cancel()
                except Exception:
                    pass
            t = threading.Timer(timeout_s, self._auto_unload_vision)
            t.daemon = True
            t.start()
            self._vision_idle_timer = t

    def _auto_unload_vision(self) -> None:
        with self._vision_idle_lock:
            self._vision_idle_timer = None
        try:
            if self.vision.proc is not None and self.vision.proc.poll() is None:
                self.vision.stop()
        except Exception:
            pass

    def ensure_vision(self) -> bool:
        self._assert_gpu_if_required()
        if self.vision.is_healthy(timeout=1.0):
            self._touch_vision_idle_timer()
            return True
        if not self.cfg.vision_model_path:
            return False
        # Smart pre-vision RAM trim: if free RAM is tight, trim idle background apps before loading VLM
        try:
            from phoenix_v2.daemon.windows_sense import get_system_ram_gb, trim_background_ram

            _, avail_gb, tot_gb = get_system_ram_gb()
            min_free = float(getattr(self.cfg, "vision_min_free_ram_gb", 4.5) or 0.0)
            if tot_gb > 0 and avail_gb < min_free:
                trim_background_ram(skip_foreground=True)
        except Exception:
            pass
        ok = self.vision.start(wait_seconds=60.0)
        if ok:
            self._touch_vision_idle_timer()
        return ok

    def chat(
        self,
        messages: list[dict[str, Any]],
        temperature: float = 0.6,
        max_tokens: int = 1536,
        stop: Optional[list[str]] = None,
        enable_thinking: Optional[bool] = None,
    ) -> str:
        payload: dict[str, Any] = {
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if stop:
            payload["stop"] = stop
        if enable_thinking is not None:
            payload["chat_template_kwargs"] = {"enable_thinking": enable_thinking}
        r = requests.post(f"{self.brain.base_url}/v1/chat/completions", json=payload, timeout=120)
        r.raise_for_status()
        r.encoding = "utf-8"
        data = r.json()
        msg = data["choices"][0]["message"]
        content = (msg.get("content") or "").strip()
        if not content:
            reasoning = (msg.get("reasoning_content") or "").strip()
            if reasoning:
                # Model exhausted max_tokens inside <think>; synthesize a clean final answer
                # instead of dumping raw unfinished scratchpad monologue to the user.
                try:
                    fin_msgs = list(messages) + [
                        {
                            "role": "assistant",
                            "content": f"Draft scratchpad:\n{reasoning[-3500:]}",
                        },
                        {
                            "role": "user",
                            "content": (
                                "Finish the final step if needed and present only the clean, "
                                "concise final answer clearly. Do not repeat the scratchpad."
                            ),
                        },
                    ]
                    fin_payload: dict[str, Any] = {
                        "messages": fin_msgs,
                        "temperature": 0.1,
                        "max_tokens": 512,
                        "stream": False,
                        "chat_template_kwargs": {"enable_thinking": False},
                    }
                    fr = requests.post(
                        f"{self.brain.base_url}/v1/chat/completions",
                        json=fin_payload,
                        timeout=60,
                    )
                    fr.raise_for_status()
                    fr.encoding = "utf-8"
                    fin_content = (fr.json()["choices"][0]["message"].get("content") or "").strip()
                    if fin_content:
                        return fin_content
                except Exception:
                    pass
                content = reasoning
        return content

    def chat_with_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        temperature: float = 0.4,
        max_tokens: int = 1536,
        enable_thinking: Optional[bool] = False,
    ) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
        """Call /v1/chat/completions with OpenAI-format tools and return (content, tool_calls, raw_msg)."""
        import json as _json

        payload: dict[str, Any] = {
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if enable_thinking is not None:
            payload["chat_template_kwargs"] = {"enable_thinking": enable_thinking}

        r = requests.post(f"{self.brain.base_url}/v1/chat/completions", json=payload, timeout=120)
        r.raise_for_status()
        r.encoding = "utf-8"
        data = r.json()
        msg = data["choices"][0]["message"]
        content = (msg.get("content") or "").strip()
        raw_calls = msg.get("tool_calls") or []

        parsed_calls: list[dict[str, Any]] = []
        for idx, tc in enumerate(raw_calls):
            fn = tc.get("function") or {}
            name = str(fn.get("name") or "").strip()
            if not name:
                continue
            raw_args = fn.get("arguments")
            if isinstance(raw_args, dict):
                args = raw_args
            elif isinstance(raw_args, str) and raw_args.strip():
                try:
                    args = _json.loads(raw_args)
                    if not isinstance(args, dict):
                        args = {}
                except Exception:
                    args = {}
            else:
                args = {}
            parsed_calls.append(
                {
                    "id": str(tc.get("id") or f"call_{idx}"),
                    "name": name,
                    "arguments": args,
                }
            )

        if not content and not parsed_calls:
            reasoning = (msg.get("reasoning_content") or "").strip()
            if reasoning:
                try:
                    fin_msgs = list(messages) + [
                        {"role": "assistant", "content": f"Draft scratchpad:\n{reasoning[-3500:]}"},
                        {
                            "role": "user",
                            "content": (
                                "Finish the final step if needed and present only the clean, "
                                "concise final answer clearly. Do not repeat the scratchpad."
                            ),
                        },
                    ]
                    fin_payload: dict[str, Any] = {
                        "messages": fin_msgs,
                        "temperature": 0.1,
                        "max_tokens": 512,
                        "stream": False,
                        "chat_template_kwargs": {"enable_thinking": False},
                    }
                    fr = requests.post(
                        f"{self.brain.base_url}/v1/chat/completions",
                        json=fin_payload,
                        timeout=60,
                    )
                    fr.raise_for_status()
                    fr.encoding = "utf-8"
                    fin_content = (fr.json()["choices"][0]["message"].get("content") or "").strip()
                    if fin_content:
                        content = fin_content
                except Exception:
                    pass
                if not content:
                    content = reasoning

        return (content, parsed_calls, msg)

    def chat_stream(
        self,
        messages: list[dict[str, Any]],
        temperature: float = 0.7,
        max_tokens: int = 1536,
        on_chunk: Optional[Callable[[str], None]] = None,
        enable_thinking: Optional[bool] = False,
    ) -> str:
        """Stream live tokens over SSE from llama-server, filtering internal <think> tags."""
        import json as _json

        payload: dict[str, Any] = {
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        if enable_thinking is not None:
            payload["chat_template_kwargs"] = {"enable_thinking": enable_thinking}

        acc: list[str] = []
        in_think = False
        pending_tag = ""

        with requests.post(
            f"{self.brain.base_url}/v1/chat/completions",
            json=payload,
            timeout=120,
            stream=True,
        ) as r:
            r.raise_for_status()
            for raw_line in r.iter_lines(decode_unicode=False):
                if not raw_line:
                    continue
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    obj = _json.loads(data_str)
                except Exception:
                    continue
                choices = obj.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                piece = delta.get("content")
                if not piece:
                    continue

                buf = pending_tag + piece
                pending_tag = ""
                while buf:
                    if in_think:
                        end_idx = buf.find("</think>")
                        if end_idx != -1:
                            in_think = False
                            buf = buf[end_idx + len("</think>") :]
                        else:
                            if len(buf) > 10:
                                buf = buf[-10:]
                            pending_tag = buf
                            buf = ""
                    else:
                        start_idx = buf.find("<think>")
                        if start_idx != -1:
                            visible = buf[:start_idx]
                            if visible:
                                acc.append(visible)
                                if on_chunk:
                                    on_chunk(visible)
                            in_think = True
                            buf = buf[start_idx + len("<think>") :]
                        elif "<" in buf and buf.endswith(("<", "<t", "<th", "<thi", "<thin", "<think")):
                            cut = buf.rfind("<")
                            visible = buf[:cut]
                            if visible:
                                acc.append(visible)
                                if on_chunk:
                                    on_chunk(visible)
                            pending_tag = buf[cut:]
                            buf = ""
                        else:
                            acc.append(buf)
                            if on_chunk:
                                on_chunk(buf)
                            buf = ""

        if pending_tag and not in_think:
            acc.append(pending_tag)
            if on_chunk:
                on_chunk(pending_tag)
        return "".join(acc).strip()

    def vision_ground(self, image_bytes: bytes, target_description: str) -> str:
        if not self.ensure_vision():
            return "VISION_UNAVAILABLE"
        b64 = base64.b64encode(image_bytes).decode("ascii")
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a precise UI grounding engine. Return ONLY normalized decimal "
                    "coordinates in the format `click at 0.xxx 0.yyy` for the requested element, "
                    "or `NOT_FOUND` if absent."
                ),
            },
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": f"Locate: {target_description}"},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                ],
            },
        ]
        r = requests.post(
            f"{self.vision.base_url}/v1/chat/completions",
            json={"messages": messages, "temperature": 0.0, "max_tokens": 32, "stream": False},
            timeout=60,
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"].strip()

    def vision_pick_som_box(
        self,
        annotated_image_bytes: bytes,
        target_description: str,
        max_id: int,
        timeout: float = 45.0,
    ) -> Optional[int]:
        """Ask Liquid-Fusion-VL-2B to pick a single numbered Set-of-Mark box (1..max_id)."""
        if max_id <= 0 or not self.ensure_vision():
            return None
        from phoenix_v2.hands.vision_som import parse_box_number

        b64 = base64.b64encode(annotated_image_bytes).decode("ascii")
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a Windows desktop UI selector. The screenshot has red boxes with yellow "
                    f"numbered tags from 1 to {max_id}. Reply with ONLY the single integer box number "
                    "that matches the user's target UI element, or 0 if not visible. No words."
                ),
            },
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": f"Target UI element to click: {target_description}"},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                ],
            },
        ]
        r = requests.post(
            f"{self.vision.base_url}/v1/chat/completions",
            json={"messages": messages, "temperature": 0.0, "max_tokens": 16, "stream": False},
            timeout=timeout,
        )
        r.raise_for_status()
        txt = r.json()["choices"][0]["message"]["content"].strip()
        return parse_box_number(txt, max_id=max_id)

    def vision_describe(
        self,
        image_bytes: bytes,
        prompt: str,
        max_tokens: int = 280,
        timeout: float = 60.0,
    ) -> str:
        """Read visual screen state, math equations, diagrams, or toggle states via Liquid-Fusion-VL-2B."""
        if not self.ensure_vision():
            return "VISION_UNAVAILABLE"
        b64 = base64.b64encode(image_bytes).decode("ascii")
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a concise, accurate Windows screen reader. Report exactly what is visible: "
                    "exact equations/fractions/options, toggle states (On vs Off), active buttons, or error text. "
                    "Never invent text or guess details that aren't visible."
                ),
            },
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                ],
            },
        ]
        r = requests.post(
            f"{self.vision.base_url}/v1/chat/completions",
            json={"messages": messages, "temperature": 0.0, "max_tokens": max_tokens, "stream": False},
            timeout=timeout,
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"].strip()

    def shutdown(self) -> None:
        with self._vision_idle_lock:
            if self._vision_idle_timer is not None:
                try:
                    self._vision_idle_timer.cancel()
                except Exception:
                    pass
                self._vision_idle_timer = None
        self.brain.stop()
        self.vision.stop()
