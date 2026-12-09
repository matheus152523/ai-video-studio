from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import subprocess
from pathlib import Path, PurePosixPath
from fractions import Fraction
from uuid import uuid4

from fastapi import HTTPException, UploadFile

from .database import data_directory

MAX_UPLOAD_BYTES = 5 * 1024 * 1024 * 1024
ALLOWED_EXTENSIONS = {".mp4", ".mkv", ".mov", ".webm", ".m4v", ".avi"}
QUALITY_CRF = {"compact": 27, "standard": 20, "high": 17}
INPUT_FORMATS = {
    ".mp4": "mov",
    ".mkv": "matroska",
    ".mov": "mov",
    ".webm": "matroska",
    ".m4v": "mov",
    ".avi": "avi",
}


def _fraction_seconds(value: object) -> float | None:
    if value is None or str(value).casefold() in {"", "n/a", "nan", "inf", "+inf", "-inf"}:
        return None
    try:
        result = float(Fraction(str(value)))
    except (ValueError, ZeroDivisionError, OverflowError):
        try:
            result = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
    return result if math.isfinite(result) else None


def _frame_presentation_time(
    executable: str,
    path: Path,
    input_format: str,
    stream_index: int,
) -> tuple[float | None, int | None, str]:
    """Read presentation timestamps from the first decoded frames of a stream."""
    try:
        result = subprocess.run(
            [
                executable, "-v", "error", "-f", input_format,
                "-protocol_whitelist", "file,pipe,crypto,data",
                "-select_streams", str(stream_index),
                "-read_intervals", "%+#64", "-show_frames",
                "-show_entries", "frame=best_effort_timestamp,best_effort_timestamp_time,pts,pts_time",
                "-of", "json", str(path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if result.returncode == 0:
            frames = json.loads(result.stdout).get("frames", [])
            candidates: list[tuple[float, int | None]] = []
            for frame in frames:
                pts = frame.get("best_effort_timestamp", frame.get("pts"))
                pts_int = int(pts) if pts is not None and str(pts).casefold() != "n/a" else None
                seconds = _fraction_seconds(
                    frame.get("best_effort_timestamp_time", frame.get("pts_time"))
                )
                if seconds is not None:
                    candidates.append((seconds, pts_int))
            if candidates:
                # ffprobe emits decoded frames in presentation order, but taking
                # the minimum also handles reordered B-frames in the probe window.
                seconds, pts = min(candidates, key=lambda item: item[0])
                return seconds, pts, "first_decoded_presentation_timestamp"
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError, TypeError, ValueError):
        pass
    return None, None, "unavailable"


def _stream_timeline(
    executable: str,
    path: Path,
    input_format: str,
    stream: dict[str, object],
    media_origin_seconds: float | None,
) -> dict[str, object]:
    index = int(stream["index"])
    first_seconds, first_pts, basis = _frame_presentation_time(
        executable, path, input_format, index
    )
    time_base = str(stream.get("time_base")) if stream.get("time_base") else None
    if first_seconds is None:
        time_base_seconds = _fraction_seconds(time_base)
        start_pts = stream.get("start_pts")
        try:
            first_pts = int(start_pts) if start_pts is not None and str(start_pts).casefold() != "n/a" else None
        except (TypeError, ValueError, OverflowError):
            first_pts = None
        if first_pts is not None and time_base_seconds is not None:
            first_seconds = first_pts * time_base_seconds
            basis = "ffprobe_stream_start_pts"
        else:
            first_seconds = _fraction_seconds(stream.get("start_time"))
            basis = "ffprobe_stream_start_time" if first_seconds is not None else "unavailable"
    offset = (
        round(first_seconds - media_origin_seconds, 9)
        if first_seconds is not None and media_origin_seconds is not None
        else None
    )
    return {
        "stream_index": index,
        "time_base": time_base,
        "start_pts": stream.get("start_pts") if isinstance(stream.get("start_pts"), int) else None,
        "first_presentation_pts": first_pts,
        "first_presentation_seconds": round(first_seconds, 9) if first_seconds is not None else None,
        "offset_seconds": offset,
        "timestamp_basis": basis,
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
                "format=duration,start_time:stream=index,codec_type,codec_name,width,height,time_base,start_pts,start_time,duration",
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
        format_start = _fraction_seconds(data.get("format", {}).get("start_time"))
    except (KeyError, TypeError, ValueError, StopIteration, json.JSONDecodeError) as error:
        raise HTTPException(
            status_code=422,
            detail="ffprobe could not find valid video dimensions and duration.",
        ) from error

    if duration <= 0 or width <= 0 or height <= 0:
        raise HTTPException(status_code=422, detail="Video metadata is invalid.")

    video_timeline = _stream_timeline(executable, path, INPUT_FORMATS[path.suffix.lower()], video, format_start)
    audio_timeline = (
        _stream_timeline(executable, path, INPUT_FORMATS[path.suffix.lower()], audio_stream, format_start)
        if audio_stream else None
    )
    if format_start is None:
        known_starts = [
            item["first_presentation_seconds"]
            for item in (video_timeline, audio_timeline)
            if item and item["first_presentation_seconds"] is not None
        ]
        if known_starts:
            media_origin = min(float(value) for value in known_starts)
            for item in (video_timeline, audio_timeline):
                if item and item["first_presentation_seconds"] is not None:
                    item["offset_seconds"] = round(float(item["first_presentation_seconds"]) - media_origin, 9)
            origin_basis = "earliest_selected_stream_presentation_timestamp"
        else:
            media_origin = None
            origin_basis = "unavailable"
    else:
        media_origin = format_start
        origin_basis = "ffprobe_format_start_time"

    audio_offset = audio_timeline["offset_seconds"] if audio_timeline else None
    timeline_alignment = {
        "contract_version": "media-presentation-v1",
        "canonical_domain": "player_presentation_seconds",
        "media_origin_seconds": media_origin,
        "media_origin_basis": origin_basis,
        "audio_offset_seconds": audio_offset,
        "video_offset_seconds": video_timeline["offset_seconds"],
        "transcript_offset_seconds": audio_offset,
        "transcript_timestamp_basis": (
            "faster-whisper timestamps are local to the normalized WAV extracted from the first audio stream"
            if audio_timeline else "unavailable: media has no audio stream"
        ),
        "streams": {"video": video_timeline, "audio": audio_timeline},
    }

    return {
        "duration_seconds": duration,
        "width": width,
        "height": height,
        "video_codec": codec,
        "audio_codec": audio_codec,
        "timeline_alignment": timeline_alignment,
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
OUTPUT_DIMENSIONS: dict[str, tuple[int, int]] = {
    "9:16": (720, 1280),
    "16:9": (1280, 720),
    "1:1": (1080, 1080),
}


def resolve_output_dimensions(
    aspect_ratio: str,
    source_width: int,
    source_height: int,
) -> tuple[int, int]:
    """Return rendered output dimensions for a target aspect ratio."""
    if aspect_ratio in OUTPUT_DIMENSIONS:
        return OUTPUT_DIMENSIONS[aspect_ratio]
    if aspect_ratio == "original":
        return max(1, int(source_width)), max(1, int(source_height))
    raise HTTPException(status_code=422, detail="Unsupported output aspect ratio.")


def _framing_filter(width: int, height: int, fit_mode: str, focal_x: float, focal_y: float) -> str:
    import math

    if fit_mode not in {"fit", "fill"}:
        raise HTTPException(status_code=422, detail="Unsupported framing mode.")
    if not math.isfinite(focal_x) or not math.isfinite(focal_y) or not 0 <= focal_x <= 1 or not 0 <= focal_y <= 1:
        raise HTTPException(status_code=422, detail="Focal point values must be between 0 and 1.")
    if fit_mode == "fill":
        return (
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height}:(in_w-out_w)*{focal_x:.6f}:(in_h-out_h)*{focal_y:.6f},setsar=1"
        )
    return (
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1"
    )


def _subtitles_filter(subtitle_file: Path) -> str:
    if not subtitle_file.is_file():
        raise HTTPException(status_code=422, detail="The subtitle file is missing.")
    escaped = str(subtitle_file.resolve()).replace("\\", "/")
    escaped = escaped.replace(":", "\\:").replace("'", "\\'").replace(",", "\\,")
    return f"subtitles=filename='{escaped}'"


def _audio_track_filter(
    total_duration: float,
    timeline_start_seconds: float,
    requested_duration_seconds: float | None,
    fade_in_seconds: float,
    fade_out_seconds: float,
    gain: float,
) -> str:
    import math

    values = (total_duration, timeline_start_seconds, fade_in_seconds, fade_out_seconds, gain)
    if not all(math.isfinite(value) for value in values):
        raise HTTPException(status_code=422, detail="Audio track timing and gain values must be finite.")
    if total_duration <= 0 or timeline_start_seconds < 0 or timeline_start_seconds >= total_duration:
        raise HTTPException(status_code=422, detail="Audio track timeline start must be inside the exported video.")
    remaining = total_duration - timeline_start_seconds
    if requested_duration_seconds is None:
        track_duration = remaining
    else:
        if not math.isfinite(requested_duration_seconds) or requested_duration_seconds <= 0:
            raise HTTPException(status_code=422, detail="Audio track duration must be finite and greater than zero.")
        track_duration = min(requested_duration_seconds, remaining)
    if fade_in_seconds < 0 or fade_out_seconds < 0 or fade_in_seconds + fade_out_seconds > track_duration:
        raise HTTPException(status_code=422, detail="Audio fades cannot exceed the selected track duration.")

    filters = [f"[1:a:0]atrim=duration={track_duration:.6f},asetpts=PTS-STARTPTS,volume={gain:.4f}"]
    if fade_in_seconds > 0:
        filters.append(f"afade=t=in:st=0:d={fade_in_seconds:.6f}")
    if fade_out_seconds > 0:
        filters.append(f"afade=t=out:st={track_duration - fade_out_seconds:.6f}:d={fade_out_seconds:.6f}")
    delay_ms = round(timeline_start_seconds * 1000)
    filters.append(f"adelay={delay_ms}:all=1")
    filters.append(f"apad=whole_dur={total_duration:.6f}[atrack]")
    return ",".join(filters)

def render_clip(
    source: Path,
    destination: Path,
    start_seconds: float,
    end_seconds: float,
    aspect_ratio: str = "original",
    fit_mode: str = "fit",
    focal_x: float = 0.5,
    focal_y: float = 0.5,
    subtitle_file: Path | None = None,
    audio_source: Path | None = None,
    audio_start_seconds: float = 0.0,
    audio_gain: float = 0.5,
    source_audio_gain: float = 1.0,
    source_has_audio: bool = True,
    audio_timeline_start_seconds: float = 0.0,
    audio_duration_seconds: float | None = None,
    audio_fade_in_seconds: float = 0.0,
    audio_fade_out_seconds: float = 0.0,
    playback_speed: float = 1.0,
    quality_preset: str = "standard",
) -> int:
    import math

    if quality_preset not in QUALITY_CRF:
        raise HTTPException(status_code=422, detail="Unsupported export quality preset.")
    crf = QUALITY_CRF[quality_preset]
    if not math.isfinite(playback_speed) or not 0.5 <= playback_speed <= 2.0:
        raise HTTPException(status_code=422, detail="Playback speed must be between 0.5 and 2.0.")
    if not math.isfinite(start_seconds) or not math.isfinite(end_seconds):
        raise HTTPException(status_code=422, detail="Clip times must be finite numbers.")
    if start_seconds < 0 or end_seconds <= start_seconds:
        raise HTTPException(status_code=422, detail="Clip end must be after its start.")
    if aspect_ratio != "original" and aspect_ratio not in OUTPUT_DIMENSIONS:
        raise HTTPException(status_code=422, detail="Unsupported output aspect ratio.")
    if end_seconds - start_seconds > MAX_CLIP_SECONDS:
        raise HTTPException(
            status_code=422,
            detail="A clip may be at most 5 minutes long.",
        )
    output_duration = (end_seconds - start_seconds) / playback_speed
    if output_duration > MAX_CLIP_SECONDS:
        raise HTTPException(status_code=422, detail="A rendered clip may be at most 5 minutes long.")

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

    width_height = OUTPUT_DIMENSIONS.get(aspect_ratio)
    video_filter = None
    if width_height:
        width, height = width_height
        video_filter = _framing_filter(width, height, fit_mode, focal_x, focal_y)
    if subtitle_file:
        subtitle_filter = _subtitles_filter(subtitle_file)
        video_filter = f"{video_filter},{subtitle_filter}" if video_filter else subtitle_filter

    try:
        command = [
            executable, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-ss", f"{start_seconds:.6f}", "-f", input_format,
            "-protocol_whitelist", "file,pipe,crypto,data", "-i", str(source),
        ]
        if audio_source:
            if not math.isfinite(audio_start_seconds) or audio_start_seconds < 0:
                raise HTTPException(status_code=422, detail="Audio track start must be a finite non-negative number.")
            if not audio_source.is_file():
                raise HTTPException(status_code=410, detail="The selected audio media file is missing.")
            audio_input_format = INPUT_FORMATS.get(audio_source.suffix.lower())
            if not audio_input_format:
                raise HTTPException(status_code=422, detail="The selected audio media format is unsupported.")
            duration = end_seconds - start_seconds
            command.extend(["-ss", f"{audio_start_seconds:.6f}", "-f", audio_input_format, "-protocol_whitelist", "file,pipe,crypto,data", "-i", str(audio_source)])
            fallback_filter = video_filter if video_filter else "null"
            filters = [f"[0:v:0]{fallback_filter},setpts=PTS/{playback_speed:.6f}[vout]"]
            filters.append(_audio_track_filter(duration, audio_timeline_start_seconds, audio_duration_seconds, audio_fade_in_seconds, audio_fade_out_seconds, audio_gain))
            if source_has_audio:
                filters.append(f"[0:a:0]atrim=duration={duration:.6f},asetpts=PTS-STARTPTS,volume={source_audio_gain:.4f},apad=whole_dur={duration:.6f}[abase]")
                filters.append("[abase][atrack]amix=inputs=2:duration=shortest:dropout_transition=0:normalize=0,alimiter=limit=0.98[aout]")
            else:
                filters.append(f"[atrack]atrim=duration={duration:.6f}[aout]")
            filters.append(f"[aout]atempo={playback_speed:.6f}[aspeed]")
            command.extend(["-t", f"{output_duration:.6f}", "-filter_complex", ";".join(filters), "-map", "[vout]", "-map", "[aspeed]"])
        else:
            command.extend(["-t", f"{output_duration:.6f}", "-map", "0:v:0", "-map", "0:a:0?"])
            timed_video_filter = f"{video_filter},setpts=PTS/{playback_speed:.6f}" if video_filter else f"setpts=PTS/{playback_speed:.6f}"
            command.extend(["-vf", timed_video_filter])
        if source_has_audio and not audio_source:
            command.extend(["-af", f"atempo={playback_speed:.6f}"])
        command.extend(["-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(temporary_path)])
        result = subprocess.run(command, capture_output=True, text=True, timeout=900, check=False)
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
        expected_duration = output_duration
        if rendered_duration <= 0 or abs(rendered_duration - expected_duration) > max(0.35, expected_duration * 0.04):
            raise HTTPException(status_code=422, detail=f"Rendered clip duration {rendered_duration:.3f}s does not match the expected {expected_duration:.3f}s.")
        os.replace(temporary_path, destination)
        return destination.stat().st_size
    except Exception:
        temporary_path.unlink(missing_ok=True)
        destination.unlink(missing_ok=True)
        raise


def render_clip_sequence(
    source: Path,
    destination: Path,
    segments: list[dict[str, float]],
    aspect_ratio: str = "original",
    has_audio: bool = True,
    fit_mode: str = "fit",
    focal_x: float = 0.5,
    focal_y: float = 0.5,
    subtitle_file: Path | None = None,
    audio_source: Path | None = None,
    audio_start_seconds: float = 0.0,
    audio_gain: float = 0.5,
    source_audio_gain: float = 1.0,
    audio_timeline_start_seconds: float = 0.0,
    audio_duration_seconds: float | None = None,
    audio_fade_in_seconds: float = 0.0,
    audio_fade_out_seconds: float = 0.0,
    playback_speed: float = 1.0,
    quality_preset: str = "standard",
    transition: str = "cut",
    transition_duration_seconds: float = 0.25,
    media_origin_seconds: float = 0.0,
) -> int:
    import math

    if quality_preset not in QUALITY_CRF:
        raise HTTPException(status_code=422, detail="Unsupported export quality preset.")
    if transition not in {"cut", "crossfade"}:
        raise HTTPException(status_code=422, detail="Unsupported montage transition.")
    if not math.isfinite(media_origin_seconds):
        raise HTTPException(status_code=422, detail="Media timestamp origin must be finite.")
    if not math.isfinite(playback_speed) or not 0.5 <= playback_speed <= 2.0:
        raise HTTPException(status_code=422, detail="Playback speed must be between 0.5 and 2.0.")
    if aspect_ratio != "original" and aspect_ratio not in OUTPUT_DIMENSIONS:
        raise HTTPException(status_code=422, detail="Unsupported output aspect ratio.")
    if not 2 <= len(segments) <= 30:
        raise HTTPException(status_code=422, detail="A montage requires 2 to 30 intervals.")

    normalized: list[tuple[float, float]] = []
    lengths: list[float] = []
    for segment in segments:
        try:
            start = float(segment["start_seconds"])
            end = float(segment["end_seconds"])
        except (KeyError, TypeError, ValueError) as error:
            raise HTTPException(status_code=422, detail="Montage intervals are invalid.") from error
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
            raise HTTPException(status_code=422, detail="Montage interval times are invalid.")
        normalized.append((start, end))
        lengths.append(end - start)

    overlap = 0.0
    if transition == "crossfade":
        if not math.isfinite(transition_duration_seconds) or not 0.05 <= transition_duration_seconds <= 1.0:
            raise HTTPException(status_code=422, detail="Crossfade duration must be between 0.05 and 1 second.")
        if any(transition_duration_seconds >= length for length in lengths):
            raise HTTPException(status_code=422, detail="Crossfade duration must be shorter than every montage interval.")
        overlap = transition_duration_seconds
    total_duration = sum(lengths) - overlap * (len(lengths) - 1)
    if total_duration > MAX_CLIP_SECONDS:
        raise HTTPException(status_code=422, detail="A montage may be at most 5 minutes long.")
    output_duration = total_duration / playback_speed
    if output_duration > MAX_CLIP_SECONDS:
        raise HTTPException(status_code=422, detail="A rendered montage may be at most 5 minutes long.")

    configured = os.environ.get("AI_VIDEO_STUDIO_FFMPEG", "ffmpeg")
    executable = shutil.which(configured)
    if not executable:
        raise HTTPException(status_code=503, detail="FFmpeg was not found. Install FFmpeg and make ffmpeg available on PATH.")
    if not source.is_file():
        raise HTTPException(status_code=410, detail="The original media file is missing.")
    input_format = INPUT_FORMATS.get(source.suffix.lower())
    if not input_format:
        raise HTTPException(status_code=422, detail="The source media format is unsupported.")
    audio_input_format = None
    if audio_source:
        if not math.isfinite(audio_start_seconds) or audio_start_seconds < 0:
            raise HTTPException(status_code=422, detail="Audio track start must be a finite non-negative number.")
        if not audio_source.is_file():
            raise HTTPException(status_code=410, detail="The selected audio media file is missing.")
        audio_input_format = INPUT_FORMATS.get(audio_source.suffix.lower())
        if not audio_input_format:
            raise HTTPException(status_code=422, detail="The selected audio media format is unsupported.")

    filters: list[str] = []
    video_sources = "".join(f"[vsrc{index}]" for index in range(len(normalized)))
    filters.append(f"[0:v:0]split={len(normalized)}{video_sources}")
    if has_audio:
        audio_sources = "".join(f"[asrc{index}]" for index in range(len(normalized)))
        filters.append(f"[0:a:0]asplit={len(normalized)}{audio_sources}")
    video_labels: list[str] = []
    audio_labels: list[str] = []
    for index, (start, end) in enumerate(normalized):
        # FFmpeg rebases input timestamps to its presentation timeline when
        # -copyts is not used. Montage ranges use that player domain, so adding
        # media_origin_seconds would shift the trim a second time. Subtract the
        # requested range start (rather than STARTPTS) to retain measured
        # audio/video offsets within each cut.
        if transition == "crossfade":
            video_filter = f"trim=start={start:.6f}:end={end:.6f},setpts=PTS-{start:.6f}/TB,fps=30,settb=AVTB,format=yuv420p"
        else:
            video_filter = f"trim=start={start:.6f}:end={end:.6f},setpts=PTS-{start:.6f}/TB"
        filters.append(f"[vsrc{index}]{video_filter}[v{index}]")
        video_labels.append(f"v{index}")
        if has_audio:
            filters.append(f"[asrc{index}]atrim=start={start:.6f}:end={end:.6f},asetpts=PTS-{start:.6f}/TB[a{index}]")
            audio_labels.append(f"a{index}")

    video_label = "v0"
    if transition == "crossfade":
        accumulated = lengths[0]
        for index in range(1, len(lengths)):
            offset = accumulated - overlap
            next_label = f"vx{index}"
            filters.append(f"[{video_label}][v{index}]xfade=transition=fade:duration={overlap:.6f}:offset={offset:.6f}[{next_label}]")
            video_label = next_label
            accumulated += lengths[index] - overlap
    else:
        filters.append(f"{''.join(f'[{label}]' for label in video_labels)}concat=n={len(normalized)}:v=1:a=0[vcat]")
        video_label = "vcat"

    audio_label = "a0" if has_audio else None
    if has_audio and transition == "crossfade":
        for index in range(1, len(audio_labels)):
            next_label = f"ax{index}"
            filters.append(f"[{audio_label}][a{index}]acrossfade=d={overlap:.6f}:c1=tri:c2=tri[{next_label}]")
            audio_label = next_label
    elif has_audio:
        filters.append(f"{''.join(f'[{label}]' for label in audio_labels)}concat=n={len(normalized)}:v=0:a=1[acat]")
        audio_label = "acat"

    width_height = OUTPUT_DIMENSIONS.get(aspect_ratio)
    final_video_filter = _framing_filter(*width_height, fit_mode, focal_x, focal_y) if width_height else "setsar=1"
    if subtitle_file:
        final_video_filter = f"{final_video_filter},{_subtitles_filter(subtitle_file)}"
    filters.append(f"[{video_label}]{final_video_filter},setpts=PTS/{playback_speed:.6f}[vout]")
    if audio_source:
        filters.append(_audio_track_filter(total_duration, audio_timeline_start_seconds, audio_duration_seconds, audio_fade_in_seconds, audio_fade_out_seconds, audio_gain))
        if has_audio:
            filters.append(f"[{audio_label}]volume={source_audio_gain:.4f},apad=whole_dur={total_duration:.6f}[abase]")
            filters.append("[abase][atrack]amix=inputs=2:duration=shortest:dropout_transition=0:normalize=0,alimiter=limit=0.98[aout]")
        else:
            filters.append(f"[atrack]atrim=duration={total_duration:.6f}[aout]")
    if audio_source:
        filters.append(f"[aout]atempo={playback_speed:.6f}[aspeed]")
    elif has_audio:
        filters.append(f"[{audio_label}]atempo={playback_speed:.6f}[aspeed]")

    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = destination.with_name(f".{destination.stem}.partial.mp4")
    temporary_path.unlink(missing_ok=True)
    command = [
        executable, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-f", input_format, "-protocol_whitelist", "file,pipe,crypto,data",
        "-i", str(source),
    ]
    if audio_source:
        command.extend(["-ss", f"{audio_start_seconds:.6f}", "-f", audio_input_format, "-protocol_whitelist", "file,pipe,crypto,data", "-i", str(audio_source)])
    command.extend(["-t", f"{output_duration:.6f}", "-filter_complex", ";".join(filters), "-map", "[vout]"])
    if audio_source or has_audio:
        command.extend(["-map", "[aspeed]"])
    command.extend(["-c:v", "libx264", "-preset", "veryfast", "-crf", str(QUALITY_CRF[quality_preset]), "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(temporary_path)])
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=900, check=False)
    except subprocess.TimeoutExpired as error:
        temporary_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail="Montage rendering timed out.") from error
    except OSError as error:
        temporary_path.unlink(missing_ok=True)
        raise HTTPException(status_code=503, detail="Could not start FFmpeg.") from error
    if result.returncode != 0 or not temporary_path.is_file():
        temporary_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail="FFmpeg could not join these intervals. Check that the source codecs are supported.")
    try:
        rendered = probe_video(temporary_path)
        duration = float(rendered["duration_seconds"])
        if duration <= 0 or abs(duration - output_duration) > max(0.35, output_duration * 0.04):
            raise HTTPException(status_code=422, detail="Rendered montage duration is invalid.")
        os.replace(temporary_path, destination)
        return destination.stat().st_size
    except Exception:
        temporary_path.unlink(missing_ok=True)
        destination.unlink(missing_ok=True)
        raise


