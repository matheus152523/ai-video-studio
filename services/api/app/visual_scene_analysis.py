from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
from queue import Empty, Queue
from threading import Thread
from pathlib import Path
from typing import Callable

from fastapi import HTTPException

from .database import connect
from .media_timeline import source_timeline_evidence

ANALYZER_VERSION = "ffmpeg-scdet-scene-v2-timeline-evidence"
DEFAULT_SENSITIVITY = 0.6
DEFAULT_MIN_EVENT_GAP_SECONDS = 1.0
MAX_ANALYSIS_LOG_BYTES = 8 * 1024 * 1024
MAX_SCENE_EVENTS = 20_000
MAX_CACHED_RESULTS_PER_MEDIA = 10


class VisualAnalysisError(Exception):
    pass


class VisualAnalysisCancelled(Exception):
    pass


def _validate(value: float, name: str) -> float:
    if not math.isfinite(value):
        raise HTTPException(status_code=422, detail=f"{name} must be finite.")
    return value


def _stop_process(process: subprocess.Popen) -> None:
    try:
        process.terminate()
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        try:
            process.kill()
        except ProcessLookupError:
            pass
        process.wait()


def _read_scene_events(log: str, duration_seconds: float, minimum_gap: float) -> list[dict[str, float | str]]:
    frame_pattern = re.compile(r"\bframe:\s*-?\d+")
    timestamp_pattern = re.compile(r"pts_time:\s*(-?\d+(?:\.\d+)?)")
    score_pattern = re.compile(r"lavfi\.scd\.score\s*[=:]\s*(-?\d+(?:\.\d+)?)", re.IGNORECASE)
    events: list[dict[str, float | str]] = []
    pending_timestamp: float | None = None
    last_timestamp = -math.inf
    for line in log.splitlines():
        # A metadata score belongs to the frame record immediately before it.
        # Clear an older timestamp even when this frame reports N/A or malformed PTS.
        if frame_pattern.search(line):
            pending_timestamp = None
        timestamp_match = timestamp_pattern.search(line)
        if timestamp_match:
            parsed_timestamp = float(timestamp_match.group(1))
            if math.isfinite(parsed_timestamp) and 0 <= parsed_timestamp < duration_seconds:
                pending_timestamp = parsed_timestamp
        score_match = score_pattern.search(line)
        if not score_match or pending_timestamp is None:
            continue
        timestamp = pending_timestamp
        raw_score = float(score_match.group(1))
        if not math.isfinite(raw_score) or timestamp < last_timestamp:
            pending_timestamp = None
            continue
        score = max(0.0, min(100.0, raw_score))
        last_timestamp = timestamp
        timestamp = round(timestamp, 3)
        if timestamp >= duration_seconds:
            timestamp = round(max(0.0, duration_seconds - 0.001), 3)
        candidate: dict[str, float | str] = {
            "timestamp_seconds": round(timestamp, 3),
            "event_type": "scene_change",
            "intensity": round(score / 100.0, 4),
        }
        if events and timestamp - float(events[-1]["timestamp_seconds"]) < minimum_gap:
            # Keep one marker for a burst of nearly coincident decoder events.
            if score > float(events[-1]["intensity"]) * 100:
                events[-1] = candidate
        else:
            if len(events) >= MAX_SCENE_EVENTS:
                raise VisualAnalysisError("The video contains too many scene changes to return safely.")
            events.append(candidate)
        pending_timestamp = None
    return events


def analyze_video_scenes(
    source: Path,
    duration_seconds: float,
    sensitivity: float = DEFAULT_SENSITIVITY,
    minimum_event_gap_seconds: float = DEFAULT_MIN_EVENT_GAP_SECONDS,
    is_cancelled: Callable[[], bool] | None = None,
    on_progress: Callable[[float], None] | None = None,
) -> dict[str, object]:
    duration_seconds = _validate(duration_seconds, "Media duration")
    sensitivity = _validate(sensitivity, "Scene sensitivity")
    minimum_event_gap_seconds = _validate(minimum_event_gap_seconds, "Minimum event gap")
    if duration_seconds <= 0 or not 0.1 <= sensitivity <= 0.9 or not 0.1 <= minimum_event_gap_seconds <= 30:
        raise HTTPException(status_code=422, detail="Visual analysis settings are outside the supported range.")
    if not source.is_file():
        raise VisualAnalysisError("The local video file is missing.")
    configured = os.environ.get("AI_VIDEO_STUDIO_FFMPEG", "ffmpeg")
    executable = shutil.which(configured)
    if not executable:
        raise VisualAnalysisError("FFmpeg is not installed or is unavailable on PATH.")

    # Higher sensitivity maps to a lower scdet threshold. Resize before analysis
    # so CPU and memory use are bounded even for 4K sources.
    threshold = 24.0 - sensitivity * 25.0
    filter_chain = (
        "scale=640:360:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=area,"
        "setpts=PTS-STARTPTS,"
        f"scdet=threshold={threshold:.2f}:sc_pass=1,"
        "metadata=mode=print:key=lavfi.scd.score"
    )
    command = [
        executable, "-nostdin", "-hide_banner", "-loglevel", "info", "-nostats", "-progress", "pipe:1",
        "-protocol_whitelist", "file,pipe,crypto,data", "-i", str(source),
        "-map", "0:v:0", "-an", "-vf", filter_chain, "-f", "null", "-",
    ]
    timeout_seconds = min(3600.0, max(300.0, duration_seconds * 6 + 30))
    started = time.monotonic()
    try:
        with tempfile.TemporaryFile(mode="w+t", encoding="utf-8", errors="replace") as log_file:
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=log_file, text=True)
            progress_lines: Queue[str] = Queue()

            def read_progress() -> None:
                assert process.stdout is not None
                for line in process.stdout:
                    progress_lines.put(line.strip())

            reader = Thread(target=read_progress, name="visual-analysis-progress", daemon=True)
            reader.start()
            try:
                while process.poll() is None:
                    try:
                        line = progress_lines.get(timeout=0.1)
                        if on_progress and line.startswith("out_time_us="):
                            try:
                                elapsed = int(line.partition("=")[2]) / 1_000_000
                            except ValueError:
                                elapsed = 0.0
                            on_progress(max(0.0, min(0.99, elapsed / duration_seconds)))
                    except Empty:
                        pass
                    if is_cancelled and is_cancelled():
                        raise VisualAnalysisCancelled()
                    if time.monotonic() - started > timeout_seconds:
                        raise VisualAnalysisError("Local visual analysis timed out.")
                    if os.fstat(log_file.fileno()).st_size > MAX_ANALYSIS_LOG_BYTES:
                        raise VisualAnalysisError("FFmpeg produced too many visual events; reduce sensitivity or increase the minimum event gap.")
            finally:
                if process.poll() is None:
                    _stop_process(process)
                reader.join(timeout=2)
                if process.stdout:
                    process.stdout.close()
            if os.fstat(log_file.fileno()).st_size > MAX_ANALYSIS_LOG_BYTES:
                raise VisualAnalysisError("FFmpeg produced too many visual events; reduce sensitivity or increase the minimum event gap.")
            log_file.seek(0)
            output = log_file.read()
    except VisualAnalysisCancelled:
        raise
    except VisualAnalysisError:
        raise
    except OSError as error:
        raise VisualAnalysisError("FFmpeg could not analyze the local video.") from error

    if process.returncode != 0:
        raise VisualAnalysisError("FFmpeg could not analyze this video stream; confirm FFmpeg supports the scdet filter.")

    events = _read_scene_events(output, duration_seconds, minimum_event_gap_seconds)
    return {
        "duration_seconds": round(duration_seconds, 3),
        "sensitivity": sensitivity,
        "minimum_event_gap_seconds": minimum_event_gap_seconds,
        "events": events,
        "analyzer_version": ANALYZER_VERSION,
        "evidence": {"method": "ffmpeg-scdet", "video_stream": "first video stream", "timestamp_basis": "first decoded video frame is 0; presentation timestamps are retained after normalization", "analysis_max_dimension": 640},
        "limitations": ["A scene change is a visual boundary, not a measure of interest or quality.", "Motion and lighting changes can produce false positives; gradual transitions may not be detected consistently."],
    }


def _task_is_cancelled(task_id: str) -> bool:
    with connect() as connection:
        row = connection.execute("SELECT status FROM tasks WHERE id=?", (task_id,)).fetchone()
    return not row or row["status"] in {"cancel_requested", "cancelled"}


def run_visual_analysis_task(task_id: str) -> None:
    from datetime import datetime, timezone

    now = lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    with connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        task = connection.execute(
            """SELECT t.id, t.status, t.media_id, t.result_id, j.sensitivity,
                      j.minimum_event_gap_seconds, m.stored_path, m.duration_seconds,
                      m.timeline_alignment_json
               FROM tasks t JOIN visual_analysis_jobs j ON j.task_id=t.id
               JOIN media m ON m.id=t.media_id WHERE t.id=? AND t.kind='visual_analysis'""",
            (task_id,),
        ).fetchone()
        if not task or task["status"] != "queued":
            return
        cached = connection.execute("SELECT 1 FROM visual_analysis_cache WHERE cache_key=?", (task["result_id"],)).fetchone()
        if cached:
            connection.execute("UPDATE tasks SET status='completed', progress=100, message='Resultado reutilizado do cache local.', error_message=NULL, updated_at=? WHERE id=? AND status='queued'", (now(), task_id))
            return
        updated = connection.execute("UPDATE tasks SET status='running', progress=0, message='Analisando mudanças de cena no vídeo local.', updated_at=? WHERE id=? AND status='queued'", (now(), task_id))
        if updated.rowcount != 1:
            return

    try:
        last_progress_write = 0.0

        def report_progress(fraction: float) -> None:
            nonlocal last_progress_write
            moment = time.monotonic()
            if moment - last_progress_write < 0.5:
                return
            last_progress_write = moment
            duration = float(task["duration_seconds"])
            processed = min(duration, max(0.0, duration * fraction))
            with connect() as connection:
                connection.execute(
                    "UPDATE tasks SET progress=?, message=?, updated_at=? WHERE id=? AND status='running'",
                    (round(fraction * 100, 1), f"Analisando vídeo local: {processed:.1f} de {duration:.1f} s.", now(), task_id),
                )

        result = analyze_video_scenes(Path(task["stored_path"]), float(task["duration_seconds"]), float(task["sensitivity"]), float(task["minimum_event_gap_seconds"]), is_cancelled=lambda: _task_is_cancelled(task_id), on_progress=report_progress)
        if _task_is_cancelled(task_id):
            raise VisualAnalysisCancelled()
        result["media_id"] = task["media_id"]
        timeline = json.loads(task["timeline_alignment_json"]) if task["timeline_alignment_json"] else None
        result["timeline_alignment"] = source_timeline_evidence(
            timeline,
            "video",
            "video event timestamps are local to the first decoded frame (setpts=PTS-STARTPTS)",
        )
        result["cached"] = False
        with connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            current = connection.execute("SELECT status FROM tasks WHERE id=?", (task_id,)).fetchone()
            if not current or current["status"] != "running":
                if current and current["status"] == "cancel_requested":
                    connection.execute("UPDATE tasks SET status='cancelled', progress=0, message='Análise visual cancelada.', error_message=NULL, updated_at=? WHERE id=?", (now(), task_id))
                return
            connection.execute("INSERT OR IGNORE INTO visual_analysis_cache(cache_key, media_id, analyzer_version, sensitivity, minimum_event_gap_seconds, result_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)", (task["result_id"], task["media_id"], ANALYZER_VERSION, task["sensitivity"], task["minimum_event_gap_seconds"], json.dumps(result, separators=(",", ":")), now()))
            connection.execute("DELETE FROM visual_analysis_cache WHERE media_id=? AND cache_key NOT IN (SELECT cache_key FROM visual_analysis_cache WHERE media_id=? ORDER BY created_at DESC, rowid DESC LIMIT ?)", (task["media_id"], task["media_id"], MAX_CACHED_RESULTS_PER_MEDIA))
            connection.execute("UPDATE tasks SET status='completed', progress=100, message='Análise visual local concluída.', error_message=NULL, updated_at=? WHERE id=? AND status='running'", (now(), task_id))
    except VisualAnalysisCancelled:
        with connect() as connection:
            connection.execute("UPDATE tasks SET status='cancelled', progress=0, message='Análise visual cancelada.', error_message=NULL, updated_at=? WHERE id=? AND status IN ('running','cancel_requested')", (now(), task_id))
    except Exception as error:
        message = error.args[0] if isinstance(error, VisualAnalysisError) and error.args else "Análise visual local falhou."
        with connect() as connection:
            connection.execute("""UPDATE tasks SET status=CASE WHEN status='cancel_requested' THEN 'cancelled' ELSE 'failed' END, progress=0, message=CASE WHEN status='cancel_requested' THEN 'Análise visual cancelada.' ELSE 'Análise visual local falhou.' END, error_message=CASE WHEN status='cancel_requested' THEN NULL ELSE ? END, updated_at=? WHERE id=? AND status IN ('running','cancel_requested')""", (str(message)[:200], now(), task_id))
