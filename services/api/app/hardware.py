from __future__ import annotations

import csv
import os
import platform
import shutil
import subprocess
from pathlib import Path

import psutil

from .database import data_directory
from .task_scheduler import AI_TASK_SCHEDULER


def _existing_data_location() -> Path:
    path = data_directory()
    while not path.exists() and path != path.parent:
        path = path.parent
    return path


def _detect_nvidia_gpus() -> tuple[bool, list[dict[str, object]]]:
    executable = shutil.which("nvidia-smi")
    if not executable:
        return False, []
    try:
        result = subprocess.run(
            [
                executable,
                "--query-gpu=name,memory.total,driver_version",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
            shell=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False, []
    if result.returncode != 0:
        return False, []

    devices: list[dict[str, object]] = []
    for row in csv.reader(result.stdout.splitlines(), skipinitialspace=True):
        if not row:
            continue
        try:
            memory_bytes = int(float(row[1]) * 1024 * 1024) if row[1].strip() else None
        except (IndexError, ValueError):
            memory_bytes = None
        devices.append(
            {
                "name": row[0].strip(),
                "memory_total_bytes": memory_bytes,
                "driver_version": row[2].strip() if len(row) > 2 else None,
            }
        )
    return bool(devices), devices


def collect_hardware() -> dict[str, object]:
    """Collect a small, read-only resource snapshot; never scan files or benchmark devices."""
    memory = psutil.virtual_memory()
    try:
        disk_free = shutil.disk_usage(_existing_data_location()).free
    except OSError:
        disk_free = None
    nvidia_detected, gpus = _detect_nvidia_gpus()

    # A visible NVIDIA driver does not prove that a CUDA inference backend is installed.
    # Keep that distinct so the UI does not promise acceleration it cannot currently use.
    return {
        "operating_system": platform.system(),
        "architecture": platform.machine(),
        "processor": platform.processor() or platform.machine(),
        "logical_cpu_count": os.cpu_count() or 1,
        "memory_total_bytes": int(memory.total),
        "memory_available_bytes": int(memory.available),
        "data_disk_free_bytes": int(disk_free) if disk_free is not None else None,
        "nvidia_gpu_detected": nvidia_detected,
        "gpus": gpus,
        "cuda_runtime_available": None,
        "ai_task_concurrency_limit": AI_TASK_SCHEDULER.concurrency,
    }
