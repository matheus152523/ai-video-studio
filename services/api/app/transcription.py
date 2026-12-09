from __future__ import annotations

import gc
import importlib.util
import json
import os
import shutil
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from .database import connect, data_directory
from .media import INPUT_FORMATS
from .asr_metadata import (
    capture_segment_metadata,
    capture_transcription_metadata,
    validate_asr_metadata,
)

INFERENCE_LOCK = threading.Lock()

WHISPER_MODEL_IDLE_TTL_SECONDS = 120.0
_WHISPER_MODEL_CACHE_LOCK = threading.Lock()
_WHISPER_MODEL_CACHE: Any | None = None
_WHISPER_MODEL_CACHE_KEY: tuple[object, ...] | None = None
_WHISPER_MODEL_CACHE_TIMER: threading.Timer | None = None
_WHISPER_MODEL_CACHE_GENERATION = 0


def _whisper_model_load_parameters() -> dict[str, object]:
    return {
        "device": "cpu",
        "compute_type": "int8",
        "cpu_threads": max(1, min(os.cpu_count() or 1, 8)),
        "num_workers": 1,
        "local_files_only": True,
    }


def _model_cache_key(model_path: Path) -> tuple[object, ...]:
    resolved = model_path.expanduser().resolve()
    file_state = []
    for name in ("model.bin", "config.json", "tokenizer.json"):
        stat = (resolved / name).stat()
        file_state.append((name, stat.st_size, stat.st_mtime_ns))
    return (str(resolved), *file_state)


def clear_whisper_model_cache() -> None:
    """Drop the one cached local model and release Python references."""
    global _WHISPER_MODEL_CACHE, _WHISPER_MODEL_CACHE_KEY
    global _WHISPER_MODEL_CACHE_TIMER, _WHISPER_MODEL_CACHE_GENERATION
    with _WHISPER_MODEL_CACHE_LOCK:
        timer = _WHISPER_MODEL_CACHE_TIMER
        if timer:
            timer.cancel()
        model = _WHISPER_MODEL_CACHE
        _WHISPER_MODEL_CACHE = None
        _WHISPER_MODEL_CACHE_KEY = None
        _WHISPER_MODEL_CACHE_TIMER = None
        _WHISPER_MODEL_CACHE_GENERATION += 1
    del model
    gc.collect()


def _expire_whisper_model_cache(generation: int) -> None:
    global _WHISPER_MODEL_CACHE, _WHISPER_MODEL_CACHE_KEY
    global _WHISPER_MODEL_CACHE_TIMER, _WHISPER_MODEL_CACHE_GENERATION
    with _WHISPER_MODEL_CACHE_LOCK:
        if generation != _WHISPER_MODEL_CACHE_GENERATION:
            return
        model = _WHISPER_MODEL_CACHE
        _WHISPER_MODEL_CACHE = None
        _WHISPER_MODEL_CACHE_KEY = None
        _WHISPER_MODEL_CACHE_TIMER = None
        _WHISPER_MODEL_CACHE_GENERATION += 1
    del model
    gc.collect()


def _get_cached_whisper_model(model_path: Path, model_factory: Callable[..., Any]) -> Any:
    global _WHISPER_MODEL_CACHE, _WHISPER_MODEL_CACHE_KEY
    global _WHISPER_MODEL_CACHE_TIMER, _WHISPER_MODEL_CACHE_GENERATION
    key = _model_cache_key(model_path)
    with _WHISPER_MODEL_CACHE_LOCK:
        if _WHISPER_MODEL_CACHE is not None and _WHISPER_MODEL_CACHE_KEY == key:
            if _WHISPER_MODEL_CACHE_TIMER:
                _WHISPER_MODEL_CACHE_TIMER.cancel()
            _WHISPER_MODEL_CACHE_TIMER = None
            _WHISPER_MODEL_CACHE_GENERATION += 1
            return _WHISPER_MODEL_CACHE

        timer = _WHISPER_MODEL_CACHE_TIMER
        if timer:
            timer.cancel()
        old_model = _WHISPER_MODEL_CACHE
        _WHISPER_MODEL_CACHE = None
        _WHISPER_MODEL_CACHE_KEY = None
        _WHISPER_MODEL_CACHE_TIMER = None
        _WHISPER_MODEL_CACHE_GENERATION += 1
        del old_model
        gc.collect()

        model = model_factory(key[0], **_whisper_model_load_parameters())
        _WHISPER_MODEL_CACHE = model
        _WHISPER_MODEL_CACHE_KEY = key
        return model


def _schedule_whisper_model_expiry(model: Any) -> None:
    global _WHISPER_MODEL_CACHE_TIMER, _WHISPER_MODEL_CACHE_GENERATION
    with _WHISPER_MODEL_CACHE_LOCK:
        if model is not _WHISPER_MODEL_CACHE:
            return
        if _WHISPER_MODEL_CACHE_TIMER:
            _WHISPER_MODEL_CACHE_TIMER.cancel()
        _WHISPER_MODEL_CACHE_GENERATION += 1
        timer = threading.Timer(
            WHISPER_MODEL_IDLE_TTL_SECONDS,
            _expire_whisper_model_cache,
            args=(_WHISPER_MODEL_CACHE_GENERATION,),
        )
        timer.daemon = True
        _WHISPER_MODEL_CACHE_TIMER = timer
        timer.start()


class LocalTranscriptionError(RuntimeError):
    pass


class LocalTranscriptionCancelled(RuntimeError):
    pass


def setup_error() -> str | None:
    if importlib.util.find_spec("faster_whisper") is None:
        return "Local transcription is optional. From services/api, install the locked runtime with: python -m pip install --require-hashes -r requirements-transcription.lock."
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


_WAV_DECODE_CHUNK_FRAMES = 16000 * 60
_PCM16_TO_FLOAT32_SCALE = 1.0 / 32768.0


def _load_pcm16_mono_wav(audio_path: Path, *, allow_path_fallback: bool = False) -> Any:
    """Validate and load FFmpeg's 16 kHz mono PCM16 WAV as float32 samples without PyAV."""
    import wave

    try:
        file_size = audio_path.stat().st_size
        with wave.open(str(audio_path), "rb") as wav_file:
            if (
                wav_file.getnchannels() != 1
                or wav_file.getsampwidth() != 2
                or wav_file.getframerate() != 16000
            ):
                raise LocalTranscriptionError(
                    "FFmpeg produced an unexpected temporary WAV format for transcription."
                )
            expected_frames = wav_file.getnframes()
            if expected_frames <= 0:
                raise LocalTranscriptionError(
                    "FFmpeg produced an empty temporary audio file for transcription."
                )
            expected_bytes = expected_frames * 2
            if expected_bytes > file_size:
                raise LocalTranscriptionError(
                    "FFmpeg produced a truncated or incomplete temporary audio file for transcription."
                )

            try:
                import numpy as np
            except ImportError as error:
                # Validate declared vs actual payload before reporting missing NumPy
                # so truncated/corrupt WAV files always raise the true audio error.
                frames_read = 0
                while frames_read < expected_frames:
                    to_read = min(_WAV_DECODE_CHUNK_FRAMES, expected_frames - frames_read)
                    chunk = wav_file.readframes(to_read)
                    if not chunk:
                        break
                    if len(chunk) % 2 != 0:
                        raise LocalTranscriptionError(
                            "FFmpeg produced a truncated temporary audio file for transcription."
                        )
                    frames_read += len(chunk) // 2
                if frames_read != expected_frames:
                    raise LocalTranscriptionError(
                        "FFmpeg produced a truncated or incomplete temporary audio file for transcription."
                    )
                if not allow_path_fallback:
                    raise LocalTranscriptionError(
                        "NumPy is required to load extracted audio for local transcription."
                    ) from error
                return str(audio_path)

            samples = np.empty(expected_frames, dtype=np.float32)
            scale = np.float32(_PCM16_TO_FLOAT32_SCALE)
            offset = 0
            while offset < expected_frames:
                to_read = min(_WAV_DECODE_CHUNK_FRAMES, expected_frames - offset)
                chunk = wav_file.readframes(to_read)
                if not chunk:
                    break
                if len(chunk) % 2 != 0:
                    raise LocalTranscriptionError(
                        "FFmpeg produced a truncated temporary audio file for transcription."
                    )
                count = len(chunk) // 2
                if offset + count > expected_frames:
                    raise LocalTranscriptionError(
                        "FFmpeg produced an inconsistent temporary audio file for transcription."
                    )
                target = samples[offset : offset + count]
                target[:] = np.frombuffer(chunk, dtype="<i2")
                target *= scale
                offset += count
            if offset != expected_frames:
                raise LocalTranscriptionError(
                    "FFmpeg produced a truncated or incomplete temporary audio file for transcription."
                )
            return samples
    except LocalTranscriptionError:
        raise
    except (wave.Error, EOFError, OSError) as error:
        raise LocalTranscriptionError(
            "FFmpeg produced an invalid or unreadable temporary audio file for transcription."
        ) from error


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
    model: Any | None = None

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
        model = _get_cached_whisper_model(model_path, WhisperModel)
        if on_progress and on_progress(0):
            raise LocalTranscriptionCancelled("Transcription cancellation requested.")
        is_real_whisper = getattr(WhisperModel, "__module__", "").startswith("faster_whisper")
        audio_input = _load_pcm16_mono_wav(
            audio_path,
            allow_path_fallback=not is_real_whisper,
        )
        decode_parameters = {
            "beam_size": 5,
            "vad_filter": True,
            "word_timestamps": True,
        }
        segments, info = model.transcribe(audio_input, **decode_parameters)

        model_name = model_path.name
        asr_metadata = capture_transcription_metadata(
            model_name=model_name,
            model_path=model_path,
            transcribe_method=model.transcribe,
            explicit_parameters=decode_parameters,
            model_load_parameters=_whisper_model_load_parameters(),
            info=info,
        )
        asr_metadata["segments"] = []

        result_segments: list[dict[str, object]] = []
        for segment_index, segment in enumerate(segments):
            segment_text = str(segment.text).strip()
            raw_words = list(segment.words or [])
            segment_metadata = capture_segment_metadata(
                segment, segment_text, raw_words, segment_index
            )
            asr_metadata["segments"].append(segment_metadata)
            words = [
                {
                    "start": round(float(word.start), 3),
                    "end": round(float(word.end), 3),
                    "text": str(word.word),
                }
                for word in raw_words
            ]
            result_segments.append(
                {
                    "start": round(float(segment.start), 3),
                    "end": round(float(segment.end), 3),
                    "text": segment_text,
                    "words": words,
                }
            )
            if on_progress and duration_seconds > 0:
                progress = min(95.0, max(1.0, float(segment.end) / duration_seconds * 95.0))
                if on_progress(round(progress, 1)):
                    raise LocalTranscriptionCancelled("Transcription cancellation requested.")

        if on_progress and on_progress(0):
            raise LocalTranscriptionCancelled("Transcription cancellation requested.")
        asr_metadata = validate_asr_metadata(asr_metadata)
        return {
            "language": getattr(info, "language", None),
            "language_probability": getattr(info, "language_probability", None),
            "model_name": model_name,
            "segments": result_segments,
            "asr_metadata": asr_metadata,
        }
    finally:
        try:
            audio_path.unlink(missing_ok=True)
        finally:
            try:
                if acquired_inference_lock:
                    INFERENCE_LOCK.release()
            finally:
                if model is not None:
                    _schedule_whisper_model_expiry(model)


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
            allow_nan=False,
        )
        asr_metadata = transcript.get("asr_metadata")
        if asr_metadata is not None:
            asr_metadata = validate_asr_metadata(asr_metadata)
        encoded_asr_metadata = (
            json.dumps(asr_metadata, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            if asr_metadata is not None else None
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
                    segments_json, asr_metadata_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    transcript_id,
                    task["media_id"],
                    transcript["language"],
                    transcript["language_probability"],
                    transcript["model_name"],
                    encoded_segments,
                    encoded_asr_metadata,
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
