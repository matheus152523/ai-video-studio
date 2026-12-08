from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable

from fastapi import HTTPException

from .database import connect
from .audio_window_metrics import DEFAULT_WINDOW_SECONDS, MAX_WINDOW_SECONDS, MIN_WINDOW_SECONDS, parse_energy_windows
from .media_timeline import source_timeline_evidence

ANALYZER_VERSION = "ffmpeg-audio-window-v2-local-pts"
DEFAULT_THRESHOLD_DBFS = -42.0
DEFAULT_MIN_SILENCE_SECONDS = 0.25
MAX_ANALYSIS_LOG_BYTES = 8 * 1024 * 1024
MAX_SILENCE_INTERVALS = 20_000
MAX_CACHED_RESULTS_PER_MEDIA = 10


class AudioAnalysisError(Exception):
    pass


class AudioAnalysisCancelled(Exception):
    pass


def _finite(value: float, name: str) -> float:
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
        process.wait(timeout=3)


def analyze_audio(
    source: Path,
    duration_seconds: float,
    threshold_dbfs: float = DEFAULT_THRESHOLD_DBFS,
    min_silence_seconds: float = DEFAULT_MIN_SILENCE_SECONDS,
    is_cancelled: Callable[[], bool] | None = None,
    window_seconds: float = DEFAULT_WINDOW_SECONDS,
) -> dict[str, object]:
    duration_seconds = _finite(duration_seconds, "Media duration")
    threshold_dbfs = _finite(threshold_dbfs, "Silence threshold")
    min_silence_seconds = _finite(min_silence_seconds, "Minimum silence")
    window_seconds = _finite(window_seconds, "Energy window")
    if duration_seconds <= 0 or not -80 <= threshold_dbfs <= -10 or not 0.1 <= min_silence_seconds <= 30 or not MIN_WINDOW_SECONDS <= window_seconds <= MAX_WINDOW_SECONDS:
        raise HTTPException(status_code=422, detail="Audio analysis settings are outside the supported range.")
    if not source.is_file():
        raise AudioAnalysisError("The local media file is missing.")
    configured = os.environ.get("AI_VIDEO_STUDIO_FFMPEG", "ffmpeg")
    executable = shutil.which(configured)
    if not executable:
        raise AudioAnalysisError("FFmpeg is not installed or is unavailable on PATH.")
    executable = str(Path(executable).resolve())

    window_samples = round(window_seconds * 8000)
    filter_chain = (
        "aformat=sample_rates=8000,asetpts=PTS-STARTPTS,"
        f"silencedetect=noise={threshold_dbfs:.2f}dB:d={min_silence_seconds:.3f},"
        "astats@global=metadata=0:reset=0,"
        f"asetnsamples=n={window_samples}:p=0,"
        "astats@window=metadata=1:reset=1:measure_perchannel=none:measure_overall=RMS_level+Peak_level,"
        "ametadata=mode=print:file=energy-windows.txt"
    )
    command = [
        executable, "-nostdin", "-hide_banner", "-loglevel", "info", "-nostats", "-copyts",
        "-protocol_whitelist", "file,pipe,crypto,data", "-i", str(source.resolve()),
        "-map", "0:a:0", "-ar", "8000", "-af", filter_chain, "-f", "null", "-",
    ]
    timeout_seconds = min(3600.0, max(300.0, duration_seconds * 6 + 30))
    started = time.monotonic()
    try:
        with tempfile.TemporaryDirectory(prefix="ai-video-audio-windows-") as metadata_directory:
            metadata_path = Path(metadata_directory) / "energy-windows.txt"
            with tempfile.TemporaryFile(mode="w+t", encoding="utf-8", errors="replace") as log_file:
                process = subprocess.Popen(
                    command, stdout=subprocess.DEVNULL, stderr=log_file, text=True, cwd=metadata_directory
                )
                while process.poll() is None:
                    if is_cancelled and is_cancelled():
                        _stop_process(process)
                        raise AudioAnalysisCancelled()
                    if time.monotonic() - started > timeout_seconds:
                        _stop_process(process)
                        raise AudioAnalysisError("Local audio analysis timed out.")
                    if os.fstat(log_file.fileno()).st_size > MAX_ANALYSIS_LOG_BYTES:
                        _stop_process(process)
                        raise AudioAnalysisError("FFmpeg produced too many analysis events; increase the minimum silence duration.")
                    if metadata_path.exists() and metadata_path.stat().st_size > MAX_ANALYSIS_LOG_BYTES:
                        _stop_process(process)
                        raise AudioAnalysisError("FFmpeg produced too many energy windows to store safely.")
                    time.sleep(0.1)
                if os.fstat(log_file.fileno()).st_size > MAX_ANALYSIS_LOG_BYTES:
                    raise AudioAnalysisError("FFmpeg produced too many analysis events; increase the minimum silence duration.")
                if metadata_path.exists() and metadata_path.stat().st_size > MAX_ANALYSIS_LOG_BYTES:
                    raise AudioAnalysisError("FFmpeg produced too many energy windows to store safely.")
                log_file.seek(0)
                output = log_file.read()
            metadata_output = metadata_path.read_text(encoding="utf-8", errors="replace") if metadata_path.exists() else ""
    except AudioAnalysisCancelled:
        raise
    except AudioAnalysisError:
        raise
    except OSError as error:
        raise AudioAnalysisError("FFmpeg could not analyze the local audio.") from error
    finally:
        if "process" in locals() and process.poll() is None:
            _stop_process(process)

    if process.returncode != 0:
        raise AudioAnalysisError("FFmpeg could not analyze this audio stream.")

    silence_intervals: list[dict[str, float]] = []
    pending_start: float | None = None
    start_pattern = re.compile(r"silence_start:\s*(-?\d+(?:\.\d+)?)")
    end_pattern = re.compile(r"silence_end:\s*(-?\d+(?:\.\d+)?)")
    duration_pattern = re.compile(r"silence_duration:\s*(\d+(?:\.\d+)?)")
    for line in output.splitlines():
        start_match = start_pattern.search(line)
        if start_match:
            pending_start = max(0.0, min(duration_seconds, float(start_match.group(1))))
        end_match = end_pattern.search(line)
        if end_match:
            end = max(0.0, min(duration_seconds, float(end_match.group(1))))
            duration_match = duration_pattern.search(line)
            start = pending_start if pending_start is not None else (
                end - float(duration_match.group(1)) if duration_match else end
            )
            start = max(0.0, min(end, start))
            if end - start >= min_silence_seconds:
                if len(silence_intervals) >= MAX_SILENCE_INTERVALS:
                    raise AudioAnalysisError("Audio contains too many separate silence intervals to return safely.")
                silence_intervals.append({
                    "start_seconds": round(start, 3),
                    "end_seconds": round(end, 3),
                    "duration_seconds": round(end - start, 3),
                })
            pending_start = None
    # FFmpeg reports the terminal PTS for a silence interval at end-of-stream.
    # Never extend it to the video's duration because audio may end earlier.

    global_stats = "\n".join(line for line in output.splitlines() if "astats@global" in line)
    rms_values = re.findall(r"RMS level dB:\s*(-?inf|-?\d+(?:\.\d+)?)", global_stats, re.IGNORECASE)
    peak_values = re.findall(r"Peak level dB:\s*(-?inf|-?\d+(?:\.\d+)?)", global_stats, re.IGNORECASE)
    try:
        energy_windows = parse_energy_windows(metadata_output, duration_seconds, window_seconds)
    except ValueError as error:
        raise AudioAnalysisError("FFmpeg returned invalid or excessive energy-window metadata.") from error

    def finite_level(values: list[str]) -> float | None:
        if not values or values[-1].casefold() in {"inf", "-inf"}:
            return None
        value = float(values[-1])
        return round(value, 2) if math.isfinite(value) else None

    return {
        "duration_seconds": round(duration_seconds, 3),
        "sample_rate_hz": 8000,
        "threshold_dbfs": threshold_dbfs,
        "minimum_silence_seconds": min_silence_seconds,
        "window_seconds": window_seconds,
        "energy_windows": energy_windows,
        "rms_dbfs": finite_level(rms_values),
        "peak_dbfs": finite_level(peak_values),
        "silence_intervals": silence_intervals,
        "analyzer_version": ANALYZER_VERSION,
        "timestamp_basis": "audio timestamps normalized to the first decoded sample",
    }


def _task_is_cancelled(task_id: str) -> bool:
    with connect() as connection:
        row = connection.execute("SELECT status FROM tasks WHERE id=?", (task_id,)).fetchone()
    return not row or row["status"] in {"cancel_requested", "cancelled"}


def run_audio_analysis_task(task_id: str) -> None:
    from datetime import datetime, timezone

    now = lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    with connect() as connection:
        # Serialize the queued -> running/cache transition against cancellation.
        connection.execute("BEGIN IMMEDIATE")
        task = connection.execute(
            """
            SELECT t.id, t.status, t.media_id, t.result_id, j.threshold_dbfs,
                   j.min_silence_seconds, j.window_seconds, m.stored_path, m.duration_seconds,
                   m.timeline_alignment_json
            FROM tasks t
            JOIN audio_analysis_jobs j ON j.task_id=t.id
            JOIN media m ON m.id=t.media_id
            WHERE t.id=? AND t.kind='audio_analysis'
            """,
            (task_id,),
        ).fetchone()
        if not task or task["status"] != "queued":
            return
        cache = connection.execute(
            "SELECT result_json FROM audio_analysis_cache WHERE cache_key=?",
            (task["result_id"],),
        ).fetchone()
        if cache:
            connection.execute(
                "UPDATE tasks SET status='completed', progress=100, message='Resultado reutilizado do cache local.', error_message=NULL, updated_at=? WHERE id=? AND status='queued'",
                (now(), task_id),
            )
            return
        started_task = connection.execute(
            "UPDATE tasks SET status='running', progress=0, message='Medindo energia e silêncio no áudio local.', updated_at=? WHERE id=? AND status='queued'",
            (now(), task_id),
        )
        if started_task.rowcount != 1:
            return

    try:
        result = analyze_audio(
            Path(task["stored_path"]),
            float(task["duration_seconds"]),
            float(task["threshold_dbfs"]),
            float(task["min_silence_seconds"]),
            is_cancelled=lambda: _task_is_cancelled(task_id),
            window_seconds=float(task["window_seconds"]),
        )
        if _task_is_cancelled(task_id):
            raise AudioAnalysisCancelled()
        result["media_id"] = task["media_id"]
        timeline = json.loads(task["timeline_alignment_json"]) if task["timeline_alignment_json"] else None
        result["timeline_alignment"] = source_timeline_evidence(
            timeline, "audio", str(result["timestamp_basis"])
        )
        result["cached"] = False
        with connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            current = connection.execute("SELECT status FROM tasks WHERE id=?", (task_id,)).fetchone()
            if not current or current["status"] != "running":
                if current and current["status"] == "cancel_requested":
                    connection.execute(
                        "UPDATE tasks SET status='cancelled', progress=0, message='Análise de áudio cancelada.', error_message=NULL, updated_at=? WHERE id=?",
                        (now(), task_id),
                    )
                return
            connection.execute(
                """
                INSERT OR IGNORE INTO audio_analysis_cache (
                    cache_key, media_id, analyzer_version, threshold_dbfs,
                    min_silence_seconds, window_seconds, result_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task["result_id"], task["media_id"], ANALYZER_VERSION,
                    task["threshold_dbfs"], task["min_silence_seconds"], task["window_seconds"],
                    json.dumps(result, separators=(",", ":")), now(),
                ),
            )
            connection.execute(
                """
                DELETE FROM audio_analysis_cache
                WHERE media_id=? AND cache_key NOT IN (
                    SELECT cache_key FROM audio_analysis_cache
                    WHERE media_id=?
                    ORDER BY created_at DESC, rowid DESC
                    LIMIT ?
                )
                """,
                (task["media_id"], task["media_id"], MAX_CACHED_RESULTS_PER_MEDIA),
            )
            connection.execute(
                "UPDATE tasks SET status='completed', progress=100, message='Análise local de energia e silêncio concluída.', error_message=NULL, updated_at=? WHERE id=? AND status='running'",
                (now(), task_id),
            )
    except AudioAnalysisCancelled:
        with connect() as connection:
            connection.execute(
                "UPDATE tasks SET status='cancelled', progress=0, message='Análise de áudio cancelada.', error_message=NULL, updated_at=? WHERE id=? AND status IN ('running','cancel_requested')",
                (now(), task_id),
            )
    except Exception as error:
        message = error.args[0] if isinstance(error, AudioAnalysisError) and error.args else "Análise local de áudio falhou."
        with connect() as connection:
            connection.execute(
                """
                UPDATE tasks
                SET status=CASE WHEN status='cancel_requested' THEN 'cancelled' ELSE 'failed' END,
                    progress=0,
                    message=CASE WHEN status='cancel_requested' THEN 'Análise de áudio cancelada.' ELSE 'Análise local de áudio falhou.' END,
                    error_message=CASE WHEN status='cancel_requested' THEN NULL ELSE ? END,
                    updated_at=?
                WHERE id=? AND status IN ('running','cancel_requested')
                """,
                (str(message)[:200], now(), task_id),
            )
