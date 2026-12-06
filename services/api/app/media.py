from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path, PurePosixPath
from uuid import uuid4

from fastapi import HTTPException, UploadFile

from .database import data_directory

MAX_UPLOAD_BYTES = 5 * 1024 * 1024 * 1024
ALLOWED_EXTENSIONS = {".mp4", ".mkv", ".mov", ".webm", ".m4v", ".avi"}
INPUT_FORMATS = {
    ".mp4": "mov",
    ".mkv": "matroska",
    ".mov": "mov",
    ".webm": "matroska",
    ".m4v": "mov",
    ".avi": "avi",
}


def probe_video(path: Path) -> dict[str, object]:
    configured = os.environ.get("AI_VIDEO_STUDIO_FFPROBE", "ffprobe")
    executable = shutil.which(configured)
    if not executable:
        raise HTTPException(
            status_code=503,
            detail="ffprobe was not found. Install FFmpeg and make ffprobe available on PATH.",
        )

    width_height = output_sizes.get(aspect_ratio)
    video_filter = None
    if width_height:
        width, height = width_height
        video_filter = (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1"
        )

    try:
        result = subprocess.run(
            [
                executable,
                "-v", "error",
                "-f", INPUT_FORMATS[path.suffix.lower()],
                "-protocol_whitelist", "file,pipe,crypto,data",
                "-show_entries",
                "format=duration:stream=codec_type,codec_name,width,height",
                "-of", "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise HTTPException(status_code=422, detail="Video inspection timed out.") from error
    except OSError as error:
        raise HTTPException(status_code=503, detail="Could not start ffprobe.") from error

    if result.returncode != 0:
        raise HTTPException(status_code=422, detail="The uploaded file is not a readable video.")

    try:
        data = json.loads(result.stdout)
        streams = data.get("streams", [])
        video = next(stream for stream in streams if stream.get("codec_type") == "video")
        duration = float(data["format"]["duration"])
        width = int(video["width"])
        height = int(video["height"])
        codec = str(video["codec_name"])
        audio_stream = next(
            (stream for stream in streams if stream.get("codec_type") == "audio"),
            None,
        )
        audio_codec = str(audio_stream["codec_name"]) if audio_stream else None
    except (KeyError, TypeError, ValueError, StopIteration, json.JSONDecodeError) as error:
        raise HTTPException(
            status_code=422,
            detail="ffprobe could not find valid video dimensions and duration.",
        ) from error

    if duration <= 0 or width <= 0 or height <= 0:
        raise HTTPException(status_code=422, detail="Video metadata is invalid.")

    return {
        "duration_seconds": duration,
        "width": width,
        "height": height,
        "video_codec": codec,
        "audio_codec": audio_codec,
    }


def save_upload(upload: UploadFile, project_id: str) -> dict[str, object]:
    try:
        raw_name = (upload.filename or "").replace("\\", "/")
        original_name = PurePosixPath(raw_name).name.strip()
        suffix = Path(original_name).suffix.lower()
        if not original_name or suffix not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=415,
                detail="Supported file extensions: MP4, MKV, MOV, WebM, M4V, and AVI.",
            )

        media_id = str(uuid4())
        media_root = data_directory() / "media"
        incoming = media_root / ".incoming"
        incoming.mkdir(parents=True, exist_ok=True)
        temporary_path = incoming / f"{media_id}{suffix}"
        final_directory = media_root / project_id
        final_path = final_directory / f"{media_id}{suffix}"
        digest = hashlib.sha256()
        size = 0

        try:
            with temporary_path.open("xb") as output:
                while chunk := upload.file.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_UPLOAD_BYTES:
                        raise HTTPException(
                            status_code=413,
                            detail="The file exceeds the 5 GiB upload limit.",
                        )
                    digest.update(chunk)
                    output.write(chunk)

            if size == 0:
                raise HTTPException(status_code=422, detail="The uploaded file is empty.")

            metadata = probe_video(temporary_path)
            final_directory.mkdir(parents=True, exist_ok=True)
            os.replace(temporary_path, final_path)
            return {
                "id": media_id,
                "original_name": original_name,
                "stored_path": str(final_path),
                "size_bytes": size,
                "sha256": digest.hexdigest(),
                **metadata,
            }
        except Exception:
            temporary_path.unlink(missing_ok=True)
            final_path.unlink(missing_ok=True)
            raise
    finally:
        upload.file.close()


MAX_CLIP_SECONDS = 300


def render_clip(
    source: Path,
    destination: Path,
    start_seconds: float,
    end_seconds: float,
    aspect_ratio: str = "original",
) -> int:
    import math

    if not math.isfinite(start_seconds) or not math.isfinite(end_seconds):
        raise HTTPException(status_code=422, detail="Clip times must be finite numbers.")
    if start_seconds < 0 or end_seconds <= start_seconds:
        raise HTTPException(status_code=422, detail="Clip end must be after its start.")
    output_sizes = {"9:16": (720, 1280), "16:9": (1280, 720), "1:1": (1080, 1080)}
    if aspect_ratio != "original" and aspect_ratio not in output_sizes:
        raise HTTPException(status_code=422, detail="Unsupported output aspect ratio.")
    if end_seconds - start_seconds > MAX_CLIP_SECONDS:
        raise HTTPException(
            status_code=422,
            detail="A clip may be at most 5 minutes long.",
        )

    configured = os.environ.get("AI_VIDEO_STUDIO_FFMPEG", "ffmpeg")
    executable = shutil.which(configured)
    if not executable:
        raise HTTPException(
            status_code=503,
            detail="FFmpeg was not found. Install FFmpeg and make ffmpeg available on PATH.",
        )
    if not source.is_file():
        raise HTTPException(status_code=410, detail="The original media file is missing.")

    input_format = INPUT_FORMATS.get(source.suffix.lower())
    if not input_format:
        raise HTTPException(status_code=422, detail="The source media format is unsupported.")

    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = destination.with_name(f".{destination.stem}.partial.mp4")
    temporary_path.unlink(missing_ok=True)

    try:
        result = subprocess.run(
            [
                executable,
                "-nostdin",
                "-hide_banner",
                "-loglevel", "error",
                "-y",
                "-ss", f"{start_seconds:.6f}",
                "-f", input_format,
                "-protocol_whitelist", "file,pipe,crypto,data",
                "-i", str(source),
                "-t", f"{end_seconds - start_seconds:.6f}",
                "-map", "0:v:0",
                "-map", "0:a:0?",
                *(["-vf", video_filter] if video_filter else []),
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-crf", "20",
                "-c:a", "aac",
                "-b:a", "160k",
                "-movflags", "+faststart",
                str(temporary_path),
            ],
            capture_output=True,
            text=True,
            timeout=900,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        temporary_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail="Clip rendering timed out.") from error
    except OSError as error:
        temporary_path.unlink(missing_ok=True)
        raise HTTPException(status_code=503, detail="Could not start FFmpeg.") from error

    if result.returncode != 0 or not temporary_path.is_file():
        temporary_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=422,
            detail="FFmpeg could not render this clip. Check that the source codecs are supported.",
        )

    try:
        rendered_metadata = probe_video(temporary_path)
        rendered_duration = float(rendered_metadata["duration_seconds"])
        if rendered_duration <= 0 or rendered_duration > (end_seconds - start_seconds) + 0.25:
            raise HTTPException(status_code=422, detail="Rendered clip duration is invalid.")
        os.replace(temporary_path, destination)
        return destination.stat().st_size
    except Exception:
        temporary_path.unlink(missing_ok=True)
        destination.unlink(missing_ok=True)
        raise
