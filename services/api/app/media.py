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
