from __future__ import annotations

import os
import logging
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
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
        self._executor = ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="ai-video-studio-ai")
        self._futures: set[Future[Any]] = set()
        self._futures_lock = threading.Lock()

    def submit(self, task: Callable[..., Any], *args: Any, **kwargs: Any) -> Future[Any]:
        future = self._executor.submit(self.run, task, *args, **kwargs)
        with self._futures_lock:
            self._futures.add(future)
        future.add_done_callback(self._on_task_done)
        return future

    def _on_task_done(self, future: Future[Any]) -> None:
        with self._futures_lock:
            self._futures.discard(future)
        error = future.exception()
        if error is not None:
            logging.getLogger(__name__).error(
                "An AI worker stopped unexpectedly (%s).", type(error).__name__
            )

    def shutdown(self, wait: bool = True) -> None:
        self._executor.shutdown(wait=wait)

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
    AI_TASK_SCHEDULER.submit(task, *args, **kwargs)
