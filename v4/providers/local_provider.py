"""
OrQuanta Local Compute / GPU Provider Adapter
=============================================

Provides honest local hardware discovery (NVIDIA CUDA via torch/nvidia-smi,
or bounded CPU execution when explicitly selected via provider='local').
Never fabricates fake GPUs or fake cloud capacity.
"""
from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from typing import Any

from .base_provider import (
    BaseGPUProvider,
    GPUInstance,
    GPUMetrics,
    InsufficientCapacityError,
    ProviderError,
    SpotPrice,
)

logger = logging.getLogger("orquanta.providers.local")


def _detect_local_hardware() -> tuple[bool, list[dict[str, Any]]]:
    """Return (cuda_execution_ready, cuda_gpu_list) for the current host."""
    try:
        from ..system.capabilities import _probe_local_gpu
        hw = _probe_local_gpu()
        return bool(hw.get("cuda_execution_ready")), list(hw.get("gpus") or [])
    except Exception:
        return False, []


def _detect_host_hardware_details() -> dict[str, Any]:
    """Return full host capability metadata dict."""
    try:
        from ..system.capabilities import _probe_local_gpu
        return _probe_local_gpu()
    except Exception:
        return {"cpu_cores": os.cpu_count() or 1, "nvidia_driver_detected": False, "cuda_execution_ready": False}


def _detect_host_ram_gb() -> float:
    """Best-effort actual host physical RAM in GB (never fabricated)."""
    try:
        if os.name == "nt":
            import ctypes
            class _MEMSTAT(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]
            st = _MEMSTAT()
            st.dwLength = ctypes.sizeof(_MEMSTAT)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                return round(st.ullTotalPhys / (1024 ** 3), 2)
        elif hasattr(os, "sysconf"):
            pages = os.sysconf("SC_PHYS_PAGES")
            page_sz = os.sysconf("SC_PAGE_SIZE")
            if pages > 0 and page_sz > 0:
                return round((pages * page_sz) / (1024 ** 3), 2)
    except Exception:
        pass
    return 0.0


class LocalGPUProvider(BaseGPUProvider):
    """Real local compute adapter (CUDA GPU when attached, CPU fallback if explicitly allowed)."""

    PROVIDER_NAME = "local"

    def __init__(self) -> None:
        self._instances: dict[str, GPUInstance] = {}
        self._processes: dict[str, subprocess.Popen[str]] = {}

    async def is_available(self) -> bool:
        """Local compute host itself is always reachable (CPU fallback exists even without CUDA)."""
        return True

    def is_configured(self) -> bool:
        return True

    async def list_instances(self, region: str | None = None) -> list[GPUInstance]:
        return list(self._instances.values())

    async def get_spot_prices(
        self, gpu_type: str, regions: list[str] | None = None
    ) -> list[SpotPrice]:
        has_gpu, gpus = _detect_local_hardware()
        if not has_gpu:
            # Be completely honest: if user asked for H100/A100 and no local GPU exists,
            # only report CPU fallback at $0.00 when gpu_type is CPU/LOCAL; otherwise empty.
            if gpu_type.upper() not in ("CPU", "LOCAL"):
                return []
            return [
                SpotPrice(
                    provider="local",
                    region="localhost",
                    gpu_type="CPU",
                    instance_type=f"local-cpu-{os.cpu_count() or 1}c",
                    current_price_usd_hr=0.0,
                    on_demand_price_usd_hr=0.0,
                    availability="high",
                    interruption_rate_pct=0.0,
                )
            ]

        first = gpus[0]
        return [
            SpotPrice(
                provider="local",
                region="localhost",
                gpu_type=first.get("name", gpu_type),
                instance_type=f"local-cuda-x{len(gpus)}",
                current_price_usd_hr=0.0,
                on_demand_price_usd_hr=0.0,
                availability="high",
                interruption_rate_pct=0.0,
            )
        ]

    async def spin_up(
        self,
        gpu_type: str,
        gpu_count: int = 1,
        region: str = "localhost",
        spot: bool = False,
        tags: dict[str, str] | None = None,
    ) -> GPUInstance:
        has_gpu, gpus = _detect_local_hardware()
        hw_details = _detect_host_hardware_details()
        if gpu_type.upper() not in ("CPU", "LOCAL") and not has_gpu:
            allow_cpu = os.getenv("ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK", "false").lower() == "true"
            if not allow_cpu:
                raise InsufficientCapacityError(
                    f"No local CUDA GPU installed for {gpu_count}x {gpu_type}. "
                    "Attach an NVIDIA GPU locally, set ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK=true, or configure a cloud provider."
                )

        if has_gpu and gpu_count > len(gpus):
            raise InsufficientCapacityError(
                f"Requested {gpu_count} local GPUs, but only {len(gpus)} attached."
            )

        inst_id = f"local-{uuid.uuid4().hex[:10]}"
        is_gpu_exec = has_gpu and gpu_type.upper() != "CPU"
        vram_gb = int(round(gpus[0]["vram_gb"])) if is_gpu_exec else 0
        ram_gb = _detect_host_ram_gb()
        unavail_reason = None
        if not is_gpu_exec:
            if hw_details.get("nvidia_driver_detected") and not has_gpu:
                unavail_reason = (
                    f"NVIDIA driver detected via nvidia-smi, but torch ({hw_details.get('torch_version')}) "
                    "lacks active CUDA execution (torch.cuda.is_available() == False)."
                )
            elif not has_gpu:
                unavail_reason = "CUDA GPU runtime unavailable on host; executed cleanly on local CPU."
            else:
                unavail_reason = "CPU execution explicitly requested via gpu_type='CPU'."

        inst = GPUInstance(
            instance_id=inst_id,
            provider="local",
            region="localhost",
            gpu_type=gpus[0]["name"] if is_gpu_exec else "CPU",
            gpu_count=min(gpu_count, len(gpus)) if is_gpu_exec else 0,
            vram_gb=vram_gb,
            vcpus=os.cpu_count() or 1,
            ram_gb=ram_gb,
            hourly_cost_usd=0.0,
            status="running",
            public_ip="127.0.0.1",
            spot=False,
            tags=tags or {},
            raw={
                "cuda_available": has_gpu,
                "is_gpu_execution": is_gpu_exec,
                "execution_mode": "local_cuda_gpu" if is_gpu_exec else "local_cpu",
                "gpus": gpus if is_gpu_exec else [],
                "nvidia_driver_detected": bool(hw_details.get("nvidia_driver_detected")),
                "torch_version": hw_details.get("torch_version"),
                "torch_cuda_build": hw_details.get("torch_cuda_build"),
                "cpu_cores": os.cpu_count() or 1,
                "ram_gb": ram_gb,
                "gpu_execution_unavailable_reason": unavail_reason,
            },
        )
        self._instances[inst_id] = inst
        return inst

    async def terminate(self, instance_id: str, region: str | None = None) -> bool:
        proc = self._processes.pop(instance_id, None)
        if proc and proc.poll() is None:
            proc.terminate()
        inst = self._instances.get(instance_id)
        if inst:
            inst.status = "terminated"
        return inst is not None

    async def get_metrics(self, instance_id: str, region: str | None = None) -> list[GPUMetrics]:
        inst = self._instances.get(instance_id)
        if inst and not (inst.raw or {}).get("is_gpu_execution"):
            return []
        has_gpu, gpus = _detect_local_hardware()
        if not has_gpu:
            return []
        metrics: list[GPUMetrics] = []
        try:
            import torch  # type: ignore
            for idx, info in enumerate(gpus):
                free_b, total_b = torch.cuda.mem_get_info(idx)
                used_gb = round((total_b - free_b) / (1024 ** 3), 2)
                total_gb = round(total_b / (1024 ** 3), 2)
                metrics.append(
                    GPUMetrics(
                        instance_id=instance_id,
                        provider="local",
                        gpu_index=idx,
                        memory_used_gb=used_gb,
                        memory_total_gb=total_gb,
                        memory_utilization_pct=round((used_gb / total_gb * 100.0) if total_gb else 0.0, 1),
                    )
                )
        except Exception as exc:
            logger.debug(f"[LocalProvider] metrics read skipped: {exc}")
        return metrics

    async def run_local_script(
        self, instance_id: str, script: str, timeout_s: int = 60
    ) -> tuple[int, str, str]:
        """Run a bounded Python CUDA or CPU workload script locally in an isolated temp dir."""
        import shutil

        inst = self._instances.get(instance_id)
        is_gpu_exec = bool((inst.raw or {}).get("is_gpu_execution")) if inst else False
        stripped = (script or "").strip()
        is_boilerplate_bash = stripped.startswith("#!/bin/bash") and (
            "=== OrQuanta GPU Job ===" in stripped or "[OrQuanta] Job " in stripped
        )
        if not stripped or is_boilerplate_bash:
            if is_gpu_exec:
                script = (
                    "import time, torch\n"
                    "assert torch.cuda.is_available(), 'CUDA runtime not available'\n"
                    "t0 = time.perf_counter()\n"
                    "a = torch.randn((512, 512), device='cuda')\n"
                    "b = torch.randn((512, 512), device='cuda')\n"
                    "assert a.device.type == 'cuda' and b.device.type == 'cuda', 'Tensors not on CUDA'\n"
                    "c = a @ b\n"
                    "assert c.device.type == 'cuda'\n"
                    "torch.cuda.synchronize()\n"
                    "dt_ms = (time.perf_counter() - t0) * 1000\n"
                    "mem_mb = torch.cuda.memory_allocated(0) / (1024 * 1024)\n"
                    "print(f'OrQuanta CUDA execution OK device={torch.cuda.get_device_name(0)} tensor_device={c.device} cuda_build={torch.version.cuda} mem_alloc_mb={mem_mb:.2f} shape={tuple(c.shape)} elapsed_ms={dt_ms:.2f}')\n"
                )
            else:
                script = (
                    "import os, platform\n"
                    "print('OrQuanta local CPU execution OK on', platform.node(), 'cpus=', os.cpu_count())\n"
                )
            stripped = script.strip()

        is_custom_bash = stripped.startswith("#!/bin/bash") or stripped.startswith("#!/usr/bin/env bash")
        with tempfile.TemporaryDirectory(prefix="orq-local-") as tmpdir:
            if is_custom_bash:
                bash_bin = shutil.which("bash")
                if not bash_bin:
                    return 1, "", "Local bash script provided, but 'bash' is not available on this host; provide a Python script."
                script_path = os.path.join(tmpdir, "job.sh")
                cmd = [bash_bin, script_path]
            else:
                script_path = os.path.join(tmpdir, "job.py")
                cmd = [sys.executable, script_path]

            with open(script_path, "w", encoding="utf-8") as fh:
                fh.write(script)

            def _exec() -> tuple[int, str, str]:
                proc = subprocess.Popen(
                    cmd,
                    cwd=tmpdir,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                self._processes[instance_id] = proc
                try:
                    out, err = proc.communicate(timeout=timeout_s)
                    return proc.returncode or 0, out, err
                except subprocess.TimeoutExpired:
                    proc.kill()
                    out, err = proc.communicate()
                    return 124, out, (err or "") + f"\nTimed out after {timeout_s}s"
                finally:
                    self._processes.pop(instance_id, None)

            return await asyncio.to_thread(_exec)
