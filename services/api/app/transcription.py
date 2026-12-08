from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from uuid import uuid4

from .database import connect, data_directory
from .media import INPUT_FORMATS

INFERENCE_LOCK = threading.Lock()


class LocalTranscriptionError(RuntimeError):
    pass


class LocalTranscriptionCancelled(RuntimeError):
    pass


def setup_error() -> str | None:
    if importlib.util.find_spec("faster_whisper") is None:
        return 'Local transcription is optional. Install it with: pip install -e ".[transcription]".'
    configured = os.environ.get("AI_VIDEO_STUDIO_WHISPER_MODEL")
    if not configured:
        return "Set AI_VIDEO_STUDIO_WHISPER_MODEL to a local faster-whisper model directory."
    model_path = Path(configured).expanduser()
    if not model_path.is_dir():
        return "The configured local transcription model directory does not exist."
    if not all(
        (model_path / file_name).is_file()
        for file_name in ("model.bin", "config.json", "tokenizer.json")
    ):
        return "The local model must include model.bin, config.json, and tokenizer.json to run without downloads."
    return None


def transcribe_media(
    source_path: Path,
    duration_seconds: float,
    on_progress: Callable[[float], bool | None] | None = None,
) -> dict[str, object]:
    error = setup_error()
    if error:
        raise LocalTranscriptionError(error)

    configured = os.environ.get("AI_VIDEO_STUDIO_WHISPER_MODEL")
    model_path = Path(configured).expanduser()
    ffmpeg_config = os.environ.get("AI_VIDEO_STUDIO_FFMPEG", "ffmpeg")
    ffmpeg = shutil.which(ffmpeg_config)
    if not ffmpeg:
        raise LocalTranscriptionError("FFmpeg was not found. Install it and make ffmpeg available on PATH.")
    input_format = INPUT_FORMATS.get(source_path.suffix.lower())
    if not input_format:
        raise LocalTranscriptionError("The source video format is not supported for transcription.")
    if not source_path.is_file():
        raise LocalTranscriptionError("The source video file is missing.")

    temp_directory = data_directory() / ".transcription-tmp"
    temp_directory.mkdir(parents=True, exist_ok=True)
    audio_path = temp_directory / f"{uuid4()}.wav"
    acquired_inference_lock = False

    try:
        while not INFERENCE_LOCK.acquire(timeout=0.5):
            if on_progress and on_progress(0):
                raise LocalTranscriptionCancelled("Transcription cancellation requested.")
        acquired_inference_lock = True
        if on_progress and on_progress(0):
            raise LocalTranscriptionCancelled("Transcription cancellation requested.")

        process = subprocess.Popen(
            [
                ffmpeg,
                "-nostdin",
                "-hide_banner",
                "-loglevel", "error",
                "-y",
                "-f", input_format,
                "-protocol_whitelist", "file,pipe,crypto,data",
                "-i", str(source_path),
                "-map", "0:a:0",
                "-vn",
                "-ac", "1",
                "-ar", "16000",
                "-c:a", "pcm_s16le",
                "-af", "asetpts=PTS-STARTPTS",
                str(audio_path),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + 900
        try:
            while process.poll() is None:
                if on_progress and on_progress(0):
                    raise LocalTranscriptionCancelled("Transcription cancellation requested.")
                if time.monotonic() >= deadline:
                    raise LocalTranscriptionError("Audio extraction exceeded its 15-minute limit.")
                time.sleep(0.5)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()

        if on_progress and on_progress(0):
            raise LocalTranscriptionCancelled("Transcription cancellation requested.")
        if process.returncode != 0 or not audio_path.is_file() or audio_path.stat().st_size == 0:
            raise LocalTranscriptionError(
                "FFmpeg could not extract an audio track. Check that the source has readable audio."
            )

        from faster_whisper import WhisperModel

        if on_progress and on_progress(0):
            raise LocalTranscriptionCancelled("Transcription cancellation requested.")
        model = WhisperModel(
            str(model_path),
            device="cpu",
            compute_type="int8",
            cpu_threads=max(1, min(os.cpu_count() or 1, 8)),
            num_workers=1,
            local_files_only=True,
        )
        if on_progress and on_progress(0):
            raise LocalTranscriptionCancelled("Transcription cancellation requested.")
        segments, info = model.transcribe(
            str(audio_path),
            beam_size=5,
            vad_filter=True,
            word_timestamps=True,
        )

        result_segments: list[dict[str, object]] = []
        for segment in segments:
            words = [
                {
                    "start": round(float(word.start), 3),
                    "end": round(float(word.end), 3),
                    "text": str(word.word),
                }
                for word in (segment.words or [])
            ]
            result_segments.append(
                {
                    "start": round(float(segment.start), 3),
                    "end": round(float(segment.end), 3),
                    "text": str(segment.text).strip(),
                    "words": words,
                }
            )
            if on_progress and duration_seconds > 0:
                progress = min(95.0, max(1.0, float(segment.end) / duration_seconds * 95.0))
                if on_progress(round(progress, 1)):
                    raise LocalTranscriptionCancelled("Transcription cancellation requested.")

        if on_progress and on_progress(0):
            raise LocalTranscriptionCancelled("Transcription cancellation requested.")
        return {
            "language": getattr(info, "language", None),
            "language_probability": getattr(info, "language_probability", None),
            "model_name": model_path.name,
            "segments": result_segments,
        }
    finally:
        try:
            audio_path.unlink(missing_ok=True)
        finally:
            if acquired_inference_lock:
                INFERENCE_LOCK.release()


def finish_transcription_failure(task_id: str, error_message: str) -> None:
    with connect() as connection:
        row = connection.execute(
            "SELECT status FROM tasks WHERE id = ?", (task_id,)
        ).fetchone()
        if not row or row["status"] not in ("running", "cancel_requested"):
            return
        if row["status"] == "cancel_requested":
            connection.execute(
                """
                UPDATE tasks SET status = 'cancelled',
                    message = 'Transcription cancelled.',
                    error_message = NULL, updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND status = 'cancel_requested'
                """,
                (task_id,),
            )
        else:
            connection.execute(
                """
                UPDATE tasks SET status = 'failed', message = 'Transcription failed.',
                    error_message = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND status = 'running'
                """,
                (error_message, task_id),
            )


def run_transcription_task(task_id: str) -> None:
    with connect() as connection:
        task = connection.execute(
            "SELECT id, project_id, media_id, status FROM tasks WHERE id = ? AND kind = 'transcription'",
            (task_id,),
        ).fetchone()
        if not task or task["status"] != "queued":
            return
        source = connection.execute(
            "SELECT stored_path, duration_seconds FROM media WHERE id = ? AND project_id = ?",
            (task["media_id"], task["project_id"]),
        ).fetchone()
        if not source:
            connection.execute(
                """
                UPDATE tasks SET status = 'failed', message = 'Transcription failed.',
                    error_message = 'The source media could not be found.', updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND status = 'queued'
                """,
                (task_id,),
            )
            return
        started = connection.execute(
            "UPDATE tasks SET status = 'running', progress = 0, message = 'Transcribing on this device.', updated_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'queued'",
            (task_id,),
        )
        if started.rowcount != 1:
            return

    def update_progress(progress: float) -> bool:
        with connect() as connection:
            if progress <= 0:
                row = connection.execute(
                    "SELECT status FROM tasks WHERE id = ?", (task_id,)
                ).fetchone()
                return not row or row["status"] != "running"
            cursor = connection.execute(
                "UPDATE tasks SET progress = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'running'",
                (max(0.0, min(95.0, progress)), task_id),
            )
            return cursor.rowcount == 0

    try:
        transcript = transcribe_media(
            Path(source["stored_path"]),
            float(source["duration_seconds"]),
            update_progress,
        )
        transcript_id = str(uuid4())
        created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        encoded_segments = json.dumps(
            transcript["segments"],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        with connect() as connection:
            current = connection.execute(
                "SELECT status FROM tasks WHERE id = ?", (task_id,)
            ).fetchone()
            if not current or current["status"] != "running":
                if current and current["status"] == "cancel_requested":
                    connection.execute(
                        """
                        UPDATE tasks SET status = 'cancelled',
                            message = 'Transcription cancelled.',
                            error_message = NULL, updated_at = CURRENT_TIMESTAMP
                        WHERE id = ? AND status = 'cancel_requested'
                        """,
                        (task_id,),
                    )
                return
            connection.execute(
                """
                INSERT INTO transcriptions (
                    id, media_id, language, language_probability, model_name,
                    segments_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    transcript_id,
                    task["media_id"],
                    transcript["language"],
                    transcript["language_probability"],
                    transcript["model_name"],
                    encoded_segments,
                    created_at,
                ),
            )
            connection.execute(
                """
                UPDATE tasks SET status = 'completed', progress = 100,
                    message = 'Transcription complete.', error_message = NULL,
                    result_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (transcript_id, created_at, task_id),
            )
    except LocalTranscriptionCancelled:
        with connect() as connection:
            connection.execute(
                """
                UPDATE tasks SET status = 'cancelled', message = 'Transcription cancelled.',
                    error_message = NULL, updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND status IN ('running', 'cancel_requested', 'cancelled')
                """,
                (task_id,),
            )
    except LocalTranscriptionError as error:
        message = str(error).strip() or "Local transcription failed."
        finish_transcription_failure(task_id, message[:500])
    except Exception:
        message = "Transcription failed. Check the local model files and available memory."
        finish_transcription_failure(task_id, message)
