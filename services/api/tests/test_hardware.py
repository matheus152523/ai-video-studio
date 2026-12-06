from app import hardware
from app.main import app
from app.task_scheduler import AI_TASK_SCHEDULER
from fastapi.testclient import TestClient


class FakeMemory:
    total = 16 * 1024**3
    available = 6 * 1024**3


class FakeDiskUsage:
    free = 50 * 1024**3


def test_hardware_diagnostics_are_local_and_report_resource_snapshot(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(hardware.psutil, "virtual_memory", lambda: FakeMemory())
    monkeypatch.setattr(hardware.os, "cpu_count", lambda: 8)
    monkeypatch.setattr(hardware.platform, "system", lambda: "TestOS")
    monkeypatch.setattr(hardware.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(hardware.platform, "processor", lambda: "Test CPU")
    monkeypatch.setattr(hardware.shutil, "which", lambda _: None)
    monkeypatch.setattr(hardware.shutil, "disk_usage", lambda _: FakeDiskUsage())

    with TestClient(app) as client:
        response = client.get("/api/v1/hardware")

    assert response.status_code == 200
    report = response.json()
    assert report == {
        "operating_system": "TestOS",
        "architecture": "x86_64",
        "processor": "Test CPU",
        "logical_cpu_count": 8,
        "memory_total_bytes": 16 * 1024**3,
        "memory_available_bytes": 6 * 1024**3,
        "data_disk_free_bytes": FakeDiskUsage.free,
        "nvidia_gpu_detected": False,
        "gpus": [],
        "cuda_runtime_available": None,
        "ai_task_concurrency_limit": AI_TASK_SCHEDULER.concurrency,
    }


def test_hardware_diagnostics_parse_nvidia_smi_without_shell(monkeypatch):
    class Result:
        returncode = 0
        stdout = "NVIDIA Test GPU, 8192, 555.1\n"
        stderr = ""

    calls = []
    monkeypatch.setattr(hardware.shutil, "which", lambda _: "nvidia-smi")
    monkeypatch.setattr(hardware.subprocess, "run", lambda *args, **kwargs: calls.append((args, kwargs)) or Result())

    detected, devices = hardware._detect_nvidia_gpus()

    assert detected is True
    assert devices == [
        {
            "name": "NVIDIA Test GPU",
            "memory_total_bytes": 8192 * 1024**2,
            "driver_version": "555.1",
        }
    ]
    assert calls[0][1]["shell"] is False
    assert calls[0][1]["timeout"] == 2
