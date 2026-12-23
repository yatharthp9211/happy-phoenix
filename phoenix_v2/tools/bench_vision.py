r"""CPU Speed & Accuracy Benchmark for Qwen3-VL-4B (or any GGUF VLM + mmproj).

Runs strictly on CPU (-ngl 0, 0 GB VRAM) on an isolated port (default 8125) so
it never disturbs Phoenix's live 8B GPU brain on port 8123.

Measures:
  1. Cold boot time (GGUF + mmproj load until /health == 200)
  2. Set-of-Mark box pick latency (max_tokens=16) at 640px and 960px
  3. Visual screen_read latency (max_tokens=120) at 960px + live output preview

Usage:
  .\phoenix_v2\.venv\Scripts\python.exe -m phoenix_v2.tools.bench_vision
  .\phoenix_v2\.venv\Scripts\python.exe -m phoenix_v2.tools.bench_vision --model path\to\model.gguf --mmproj path\to\mmproj.gguf
"""

from __future__ import annotations

import argparse
import base64
import io
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Optional

import requests  # type: ignore

from phoenix_v2.config import DOWNLOADS_DIR, MODELS_DIR, discover_llama_server
from phoenix_v2.hands.vision_som import (
    capture_downscaled_screen_png,
    collect_uia_boxes,
    draw_som_overlay,
    parse_box_number,
)


def _find_qwen3vl_pair(
    model_arg: Optional[str],
    mmproj_arg: Optional[str],
) -> tuple[Optional[Path], Optional[Path]]:
    search_dirs = [MODELS_DIR / "vision", DOWNLOADS_DIR, Path.home() / "Downloads"]
    model_path = Path(model_arg) if model_arg else None
    mmproj_path = Path(mmproj_arg) if mmproj_arg else None

    if model_path is None:
        for d in search_dirs:
            if not d.is_dir():
                continue
            hits = sorted(
                [p for p in d.glob("*Qwen3*VL*4B*.gguf") if "mmproj" not in p.name.lower()],
                key=lambda p: -p.stat().st_size,
            )
            if hits:
                model_path = hits[0]
                break

    if mmproj_path is None:
        for d in search_dirs:
            if not d.is_dir():
                continue
            hits = sorted(
                [p for p in d.glob("*mmproj*Qwen3*VL*4B*.gguf")],
                key=lambda p: -p.stat().st_size,
            )
            if hits:
                mmproj_path = hits[0]
                break

    return (model_path, mmproj_path)


def _resize_png(pil_img: Any, max_width: int) -> bytes:
    img = pil_img.copy()
    if img.width > max_width:
        scale = max_width / float(img.width)
        img = img.resize((max_width, max(1, int(img.height * scale))))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _wait_health(base_url: str, proc: subprocess.Popen[bytes], timeout: float = 90.0) -> tuple[bool, str]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            return (False, f"llama-server exited early (code {proc.returncode})")
        try:
            r = requests.get(f"{base_url}/health", timeout=1.5)
            if r.status_code == 200:
                return (True, "ok")
        except Exception:
            pass
        time.sleep(0.3)
    return (False, f"timed out after {timeout:.0f}s")


def _call_vision(base_url: str, png_bytes: bytes, sys_prompt: str, user_text: str, max_tokens: int) -> dict[str, Any]:
    b64 = base64.b64encode(png_bytes).decode("ascii")
    payload = {
        "messages": [
            {"role": "system", "content": sys_prompt},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": user_text},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                ],
            },
        ],
        "temperature": 0.0,
        "max_tokens": max_tokens,
        "stream": False,
    }
    t0 = time.perf_counter()
    r = requests.post(f"{base_url}/v1/chat/completions", json=payload, timeout=180)
    wall_ms = (time.perf_counter() - t0) * 1000.0
    r.raise_for_status()
    data = r.json()
    timings = data.get("timings") or {}
    text = (data["choices"][0]["message"].get("content") or "").strip()
    return {
        "wall_ms": wall_ms,
        "prompt_ms": float(timings.get("prompt_ms", 0.0) or 0.0),
        "prompt_n": int(timings.get("prompt_n", 0) or 0),
        "prompt_tps": float(timings.get("prompt_per_second", 0.0) or 0.0),
        "pred_ms": float(timings.get("predicted_ms", 0.0) or 0.0),
        "pred_n": int(timings.get("predicted_n", 0) or 0),
        "pred_tps": float(timings.get("predicted_per_second", 0.0) or 0.0),
        "text": text,
    }


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark Qwen3-VL-4B CPU sidecar speed & output.")
    parser.add_argument("--model", default=None, help="Path to VLM .gguf file")
    parser.add_argument("--mmproj", default=None, help="Path to matching mmproj .gguf file")
    parser.add_argument("--server", default=None, help="Path to llama-server.exe")
    parser.add_argument("--port", type=int, default=8125, help="Temporary HTTP port (default 8125)")
    parser.add_argument("--threads", type=int, default=max(4, (os.cpu_count() or 8) - 2), help="CPU threads")
    parser.add_argument("--ctx", type=int, default=4096, help="Context size")
    args = parser.parse_args(argv)

    server_path = Path(args.server) if args.server else discover_llama_server()
    model_path, mmproj_path = _find_qwen3vl_pair(args.model, args.mmproj)

    if not server_path or not server_path.is_file():
        print("[BENCH] ERROR: llama-server.exe not found. Pass --server path\\to\\llama-server.exe")
        return 1
    if not model_path or not model_path.is_file():
        print("[BENCH] ERROR: Qwen3VL-4B .gguf not found in phoenix_v2/models/vision or Downloads. Pass --model ...")
        return 1
    if not mmproj_path or not mmproj_path.is_file():
        print("[BENCH] ERROR: mmproj-Qwen3VL-4B .gguf not found. Pass --mmproj ...")
        return 1

    print(f"=== PHOENIX v2 VISION BENCHMARK (CPU -ngl 0, threads={args.threads}) ===")
    print(f"  Server : {server_path}")
    print(f"  Model  : {model_path.name} ({model_path.stat().st_size / (1024**3):.2f} GB)")
    print(f"  MMProj : {mmproj_path.name} ({mmproj_path.stat().st_size / (1024**2):.0f} MB)")

    # Capture current screen once so all width tests use the exact same frame
    png960, pil_img, mon_l, mon_t, mon_w, mon_h = capture_downscaled_screen_png(max_width=960)
    if not png960 or pil_img is None:
        print("[BENCH] ERROR: Could not capture screen.")
        return 1
    boxes = collect_uia_boxes(max_boxes=25)
    som640 = draw_som_overlay(pil_img, boxes, mon_l, mon_t, mon_w, mon_h, max_width=640) if boxes else _resize_png(pil_img, 640)
    som960 = draw_som_overlay(pil_img, boxes, mon_l, mon_t, mon_w, mon_h, max_width=960) if boxes else png960
    print(f"  Frame  : {mon_w}x{mon_h} -> {len(boxes)} UIA SoM boxes detected\n")

    def _get_sys_ram_gb() -> tuple[float, float, float]:
        """Return (used_gb, avail_gb, total_gb) via Win32 GlobalMemoryStatusEx."""
        try:
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            st = MEMORYSTATUSEX()
            st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                gb = 1024.0 ** 3
                tot = st.ullTotalPhys / gb
                avail = st.ullAvailPhys / gb
                return (tot - avail, avail, tot)
        except Exception:
            pass
        return (0.0, 0.0, 0.0)

    def _get_proc_ram_mb(handle: Any) -> tuple[float, float]:
        """Return (rss_mb, peak_rss_mb) for a Windows process handle via GetProcessMemoryInfo."""
        try:
            import ctypes
            from ctypes import wintypes

            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            pmc = PROCESS_MEMORY_COUNTERS()
            pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
            if ctypes.windll.psapi.GetProcessMemoryInfo(int(handle), ctypes.byref(pmc), pmc.cb):
                mb = 1024.0 ** 2
                return (pmc.WorkingSetSize / mb, pmc.PeakWorkingSetSize / mb)
        except Exception:
            pass
        return (0.0, 0.0)

    sys_used0, sys_avail0, sys_tot = _get_sys_ram_gb()
    if sys_tot > 0:
        print(f"  [RAM 0]   System RAM before boot: {sys_used0:.2f} / {sys_tot:.2f} GB used ({sys_avail0:.2f} GB free)")

    cmd = [
        str(server_path),
        "-m", str(model_path),
        "--mmproj", str(mmproj_path),
        "--host", "127.0.0.1",
        "--port", str(args.port),
        "-ngl", "0",
        "-c", str(args.ctx),
        "-t", str(args.threads),
        "--no-webui",
    ]
    base_url = f"http://127.0.0.1:{args.port}"
    t_boot0 = time.perf_counter()
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        cwd=str(server_path.parent),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )

    try:
        ok, status = _wait_health(base_url, proc, timeout=90.0)
        boot_ms = (time.perf_counter() - t_boot0) * 1000.0
        if not ok:
            err_tail = ""
            try:
                err_tail = (proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else "")[-600:]
            except Exception:
                pass
            print(f"[FAIL] Cold boot failed ({status}):\n{err_tail}")
            return 1
        rss_b, peak_b = _get_proc_ram_mb(proc._handle)
        print(f"  [BOOT]    Cold load ready in {boot_ms / 1000.0:.2f} s ({boot_ms:.0f} ms) | RSS={rss_b:.0f} MB (peak={peak_b:.0f} MB)")

        # Test 1: Set-of-Mark pick at 640px (fast click tier)
        max_id = max(1, len(boxes))
        som_sys = (
            f"You are a Windows desktop UI selector. Red boxes have yellow numbered tags 1 to {max_id}. "
            "Reply with ONLY the integer box number matching the target, or 0 if absent."
        )
        r1 = _call_vision(base_url, som640, som_sys, "Target UI element to click: close or minimize button", max_tokens=16)
        p1 = parse_box_number(r1["text"], max_id=max_id)
        rss1, peak1 = _get_proc_ram_mb(proc._handle)
        print(
            f"  [SoM 640] wall={r1['wall_ms']/1000:.2f}s | prefill={r1['prompt_ms']/1000:.2f}s ({r1['prompt_n']} tok, {r1['prompt_tps']:.1f} t/s) "
            f"| decode={r1['pred_ms']/1000:.2f}s ({r1['pred_n']} tok, {r1['pred_tps']:.1f} t/s) | raw={r1['text']!r} -> box=#{p1} | RSS={rss1:.0f} MB"
        )

        # Test 2: Set-of-Mark pick at 960px (high-res click tier)
        r2 = _call_vision(base_url, som960, som_sys, "Target UI element to click: close or minimize button", max_tokens=16)
        p2 = parse_box_number(r2["text"], max_id=max_id)
        rss2, peak2 = _get_proc_ram_mb(proc._handle)
        print(
            f"  [SoM 960] wall={r2['wall_ms']/1000:.2f}s | prefill={r2['prompt_ms']/1000:.2f}s ({r2['prompt_n']} tok, {r2['prompt_tps']:.1f} t/s) "
            f"| decode={r2['pred_ms']/1000:.2f}s ({r2['pred_n']} tok, {r2['pred_tps']:.1f} t/s) | raw={r2['text']!r} -> box=#{p2} | RSS={rss2:.0f} MB"
        )

        # Test 3: Visual screen_read at 960px
        read_sys = "You are a concise Windows screen reader. State clearly what window/content is visible in 2 short sentences."
        r3 = _call_vision(base_url, png960, read_sys, "What is currently visible on this screen?", max_tokens=100)
        rss3, peak3 = _get_proc_ram_mb(proc._handle)
        sys_used1, sys_avail1, _ = _get_sys_ram_gb()
        print(
            f"  [READ960] wall={r3['wall_ms']/1000:.2f}s | prefill={r3['prompt_ms']/1000:.2f}s ({r3['prompt_n']} tok, {r3['prompt_tps']:.1f} t/s) "
            f"| decode={r3['pred_ms']/1000:.2f}s ({r3['pred_n']} tok, {r3['pred_tps']:.1f} t/s) | RSS={rss3:.0f} MB"
        )
        print(f"            output: {r3['text'][:220]}")
        print(
            f"  [RAM END] Vision process peak RSS={peak3:.0f} MB ({peak3/1024:.2f} GB) "
            f"| System RAM: {sys_used1:.2f} / {sys_tot:.2f} GB used ({sys_avail1:.2f} GB free, delta={sys_used1 - sys_used0:+.2f} GB)"
        )
        return 0
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()


if __name__ == "__main__":
    sys.exit(main())
