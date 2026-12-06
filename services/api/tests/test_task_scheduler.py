from concurrent.futures import ThreadPoolExecutor
from threading import Event
import time

import pytest

from app.main import app
from app.task_scheduler import AI_TASK_SCHEDULER, TaskScheduler, parse_ai_task_concurrency
from fastapi.testclient import TestClient


def test_task_scheduler_limits_concurrent_work():
    scheduler = TaskScheduler(1)
    first_started = Event()
    second_started = Event()
    release_first = Event()

    def first():
        first_started.set()
        assert release_first.wait(timeout=2)

    def second():
        second_started.set()

    with ThreadPoolExecutor(max_workers=2) as executor:
        first_future = executor.submit(scheduler.run, first)
        assert first_started.wait(timeout=1)
        second_future = executor.submit(scheduler.run, second)
        assert not second_started.wait(timeout=0.1)
        release_first.set()
        first_future.result(timeout=1)
        second_future.result(timeout=1)

    assert second_started.is_set()


@pytest.mark.parametrize(("raw", "expected"), [(None, 1), ("", 1), ("1", 1), ("8", 8)])
def test_task_concurrency_configuration_accepts_supported_values(raw, expected):
    assert parse_ai_task_concurrency(raw) == expected


@pytest.mark.parametrize("raw", ["0", "9", "-1", "many"])
def test_task_concurrency_configuration_rejects_invalid_values(raw):
    with pytest.raises(ValueError):
        parse_ai_task_concurrency(raw)


def test_hardware_diagnostics_report_active_task_limit(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    with TestClient(app) as client:
        response = client.get("/api/v1/hardware")
    assert response.status_code == 200
    assert response.json()["ai_task_concurrency_limit"] == AI_TASK_SCHEDULER.concurrency
