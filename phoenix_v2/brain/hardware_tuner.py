"""Hardware-Aware Auto-Tuner for PHOENIX v2.

Detects GPU VRAM, System RAM, and CPU threads on first launch (or via `--tune`)
and computes the optimal llama-server quantization, context window, KV cache,
and optional MoE CPU-offload settings for any Windows laptop.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
from dataclasses import asdict, dataclass
from typing import Any, Optional


@dataclass
class HardwareProfile:
    gpu_available: bool
    gpu_name: str
    vram_total_mb: int
    vram_free_mb: int
    ram_total_gb: float
    ram_free_gb: float
    cpu_threads: int
    tier: str
    recommended_brain: str
    recommended_ctx: int
    kv_cache_type: str
    n_gpu_layers: int
    moe_cpu_layers: Optional[int]
    notes: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class _MEMORYSTATUSEX(ctypes.Structure):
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


def _read_system_ram_gb() -> tuple[float, float]:
    """Return (total_gb, available_gb) using Windows GlobalMemoryStatusEx."""
    if os.name == "nt":
        try:
            stat = _MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                total = round(stat.ullTotalPhys / (1024**3), 2)
                avail = round(stat.ullAvailPhys / (1024**3), 2)
                return (total, avail)
        except Exception:
            pass
    return (16.0, 8.0)


def _read_nvidia_gpu() -> tuple[bool, str, int, int]:
    """Return (available, gpu_name, total_vram_mb, free_vram_mb)."""
    try:
        flags = 0x08000000 if os.name == "nt" else 0
        proc = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.free",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=4,
            creationflags=flags,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            parts = [p.strip() for p in proc.stdout.strip().splitlines()[0].split(",")]
            if len(parts) >= 3:
                return (True, parts[0], int(float(parts[1])), int(float(parts[2])))
    except Exception:
        pass
    return (False, "None (Battery / Eco / iGPU)", 0, 0)


def detect_hardware_profile() -> HardwareProfile:
    """Detect local GPU/RAM/CPU and return the optimal PHOENIX v2 runtime tier."""
    gpu_ok, gpu_name, vram_total, vram_free = _read_nvidia_gpu()
    ram_total, ram_free = _read_system_ram_gb()
    threads = max(4, (os.cpu_count() or 8) - 2)

    if not gpu_ok or vram_total < 3500:
        return HardwareProfile(
            gpu_available=False,
            gpu_name=gpu_name,
            vram_total_mb=vram_total,
            vram_free_mb=vram_free,
            ram_total_gb=ram_total,
            ram_free_gb=ram_free,
            cpu_threads=threads,
            tier="BATTERY_OR_IGPU_GUARD",
            recommended_brain="GPU-Guard Active (0 models on battery) or BitNet-b1.58-2B-4T (CPU opt-in)",
            recommended_ctx=4096,
            kv_cache_type="q8_0",
            n_gpu_layers=0,
            moe_cpu_layers=None,
            notes="GPU-Guard keeps battery drain at zero; plug in / enable dGPU for full Cortex.",
        )

    if vram_total >= 11500:
        return HardwareProfile(
            gpu_available=True,
            gpu_name=gpu_name,
            vram_total_mb=vram_total,
            vram_free_mb=vram_free,
            ram_total_gb=ram_total,
            ram_free_gb=ram_free,
            cpu_threads=threads,
            tier="GPU_12GB_PLUS_PRO",
            recommended_brain="TwIL-8B-Q6_K or Qwen3-14B-Q4_K_M",
            recommended_ctx=32768,
            kv_cache_type="q8_0",
            n_gpu_layers=99,
            moe_cpu_layers=None,
            notes="Full-VRAM high-precision brain with 32K context.",
        )

    if vram_total >= 7500:
        return HardwareProfile(
            gpu_available=True,
            gpu_name=gpu_name,
            vram_total_mb=vram_total,
            vram_free_mb=vram_free,
            ram_total_gb=ram_total,
            ram_free_gb=ram_free,
            cpu_threads=threads,
            tier="GPU_8GB_BALANCED",
            recommended_brain="TwIL-8B-Q4_K_M (5.35 GB) or Qwen3-30B-A3B UD-Q2_K_XL",
            recommended_ctx=24576,
            kv_cache_type="q8_0",
            n_gpu_layers=99,
            moe_cpu_layers=20 if ram_total >= 15.0 else None,
            notes="Fits Q4_K_M 8B with generous 24K KV cache on 8 GB VRAM.",
        )

    if vram_total >= 5500:
        moe_layers = 28 if ram_total >= 15.0 else None
        return HardwareProfile(
            gpu_available=True,
            gpu_name=gpu_name,
            vram_total_mb=vram_total,
            vram_free_mb=vram_free,
            ram_total_gb=ram_total,
            ram_free_gb=ram_free,
            cpu_threads=threads,
            tier="GPU_6GB_SWEET_SPOT",
            recommended_brain="TwIL-8B.i1-Q3_K_M (4.35 GB, 37+ tok/s pure GPU)",
            recommended_ctx=16384,
            kv_cache_type="q8_0",
            n_gpu_layers=99,
            moe_cpu_layers=moe_layers,
            notes=(
                "Optimal 6 GB VRAM tier: 100% GPU layers + 16K Q8_0 flash-attn KV cache (~5.3 GB peak). "
                "Optional MoE Gear-3 (Qwen3-30B-A3B UD-Q2_K_XL, --n-cpu-moe 28) supported when >=10 GB RAM free."
            ),
        )

    return HardwareProfile(
        gpu_available=True,
        gpu_name=gpu_name,
        vram_total_mb=vram_total,
        vram_free_mb=vram_free,
        ram_total_gb=ram_total,
        ram_free_gb=ram_free,
        cpu_threads=threads,
        tier="GPU_4GB_COMPACT",
        recommended_brain="Qwen3.5-4B-Q4_K_M (~3.3 GB) or TwIL-8B-IQ2_M",
        recommended_ctx=8192,
        kv_cache_type="q8_0",
        n_gpu_layers=99,
        moe_cpu_layers=None,
        notes="Compact 4 GB VRAM preset keeps Windows DWM stable with 8K KV cache.",
    )
