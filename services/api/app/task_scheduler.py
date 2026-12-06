from __future__ import annotations

import os
import threading
from collections.abc import Callable
from typing import Any

DEFAULT_AI_TASK_CONCURRENCY = 1
MAX_AI_TASK_CONCURRENCY = 8
ENVIRONMENT_VARIABLE = "AI_VIDEO_STUDIO_MAX_CONCURRENT_AI_TASKS"


def parse_ai_task_concurrency(value: str | None) -> int:
    if value is None or not value.strip():
        return DEFAULT_AI_TASK_CONCURRENCY
    try:
        limit = int(value)
    except ValueError as error:
        raise ValueError(f"{ENVIRONMENT_VARIABLE} must be an integer between 1 and {MAX_AI_TASK_CONCURRENCY}.") from error
    if not 1 <= limit <= MAX_AI_TASK_CONCURRENCY:
        raise ValueError(f"{ENVIRONMENT_VARIABLE} must be between 1 and {MAX_AI_TASK_CONCURRENCY}.")
    return limit


class TaskScheduler:
    """A process-local cap for resource-intensive AI jobs."""

    def __init__(self, concurrency: int) -> None:
        if not 1 <= concurrency <= MAX_AI_TASK_CONCURRENCY:
            raise ValueError(f"concurrency must be between 1 and {MAX_AI_TASK_CONCURRENCY}.")
        self.concurrency = concurrency
        self._slots = threading.BoundedSemaphore(concurrency)

    def run(self, task: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        with self._slots:
            return task(*args, **kwargs)


try:
    AI_TASK_SCHEDULER = TaskScheduler(
        parse_ai_task_concurrency(os.environ.get(ENVIRONMENT_VARIABLE))
    )
except ValueError as error:
    raise RuntimeError(str(error)) from error


def run_ai_task(task: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Run a queued task only after a local concurrency slot becomes available."""
    return AI_TASK_SCHEDULER.run(task, *args, **kwargs)
