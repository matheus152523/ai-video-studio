from __future__ import annotations

import json
import mimetypes
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Literal
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import BackgroundTasks, FastAPI, File, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from starlette.background import BackgroundTask
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from .database import connect, data_directory, initialize_database
from .hardware import collect_hardware
from . import local_ai
from .ai_tasks import run_local_highlight_task
from .media import MAX_UPLOAD_BYTES, render_clip, render_clip_sequence, save_upload
from .transcription import run_transcription_task, setup_error as transcription_setup_error
from .schemas import (
    ClipCreate,
    ClipSequenceCreate,
    ClipSequenceSegment,
    ClipDraftRead,
    ClipDraftUpdate,
    ClipRead,
    HealthRead,
    HardwareRead,
    LocalHighlightsRead,
    MediaRead,
    ProjectCreate,
    ProjectRead,
    ProjectRename,
    TaskRead,
    TranscriptRead,
    TranscriptSegmentEdit,
    TranscriptSearchHit,
)

ALLOWED_ORIGINS = {
    "http://localhost:1420",
    "http://127.0.0.1:1420",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://tauri.localhost",
    "https://tauri.localhost",
    "tauri://localhost",
}


class UploadSizeGuard:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        is_media_upload = (
            scope["type"] == "http"
            and scope["method"] == "POST"
            and scope["path"].startswith("/api/v1/projects/")
            and scope["path"].endswith("/media")
        )
        if not is_media_upload:
            await self.app(scope, receive, send)
            return

        limit_with_multipart_overhead = MAX_UPLOAD_BYTES + 1024 * 1024
        headers = dict(scope.get("headers", []))
        try:
            declared_size = int(headers.get(b"content-length", b"0"))
        except ValueError:
            declared_size = 0

        too_large_response = JSONResponse(
            status_code=413,
            content={"detail": "The upload request exceeds the 5 GiB limit."},
        )
        if declared_size > limit_with_multipart_overhead:
            await too_large_response(scope, receive, send)
            return

        received_size = 0
        oversized = False
        response_sent = False

        async def limited_receive():
            nonlocal received_size, oversized, response_sent
            if oversized:
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] == "http.request":
                received_size += len(message.get("body", b""))
                if received_size > limit_with_multipart_overhead:
                    oversized = True
                    response_sent = True
                    await too_large_response(scope, receive, send)
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message):
            if not oversized:
                await send(message)

        await self.app(scope, limited_receive, guarded_send)


class LocalOriginGuard(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        origin = request.headers.get("origin")
        if origin and origin not in ALLOWED_ORIGINS:
            return JSONResponse(
                status_code=403,
                content={"detail": "Origin is not allowed to access the local API"},
            )
        return await call_next(request)


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database()
    yield


app = FastAPI(
    title="AI Video Studio Local API",
    version="0.1.0",
    description="Local-first project and media library API.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted(ALLOWED_ORIGINS),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type"],
)
app.add_middleware(UploadSizeGuard)
app.add_middleware(LocalOriginGuard)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def media_from_row(row) -> MediaRead:
    return MediaRead(
        id=row["id"],
        project_id=row["project_id"],
        original_name=row["original_name"],
        size_bytes=row["size_bytes"],
        sha256=row["sha256"],
        duration_seconds=row["duration_seconds"],
        width=row["width"],
        height=row["height"],
        video_codec=row["video_codec"],
        audio_codec=row["audio_codec"],
        imported_at=row["imported_at"],
    )


@app.get("/api/v1/hardware", response_model=HardwareRead)
def hardware_diagnostics() -> HardwareRead:
    """Return local resource details without transmitting them outside this device."""
    return HardwareRead(**collect_hardware())


@app.get("/api/v1/health", response_model=HealthRead)
def health() -> HealthRead:
    with connect() as connection:
        connection.execute("SELECT 1")
    return HealthRead(status="ok", database="connected")


@app.get("/api/v1/projects", response_model=list[ProjectRead])
def list_projects() -> list[ProjectRead]:
    with connect() as connection:
        rows = connection.execute(
            "SELECT id, name, created_at, updated_at FROM projects ORDER BY updated_at DESC"
        ).fetchall()
    return [ProjectRead(**dict(row)) for row in rows]


@app.post(
    "/api/v1/projects",
    response_model=ProjectRead,
    status_code=status.HTTP_201_CREATED,
)
def create_project(payload: ProjectCreate) -> ProjectRead:
    created = now_iso()
    project = ProjectRead(
        id=str(uuid4()),
        name=payload.name,
        created_at=created,
        updated_at=created,
    )
    with connect() as connection:
        connection.execute(
            "INSERT INTO projects (id, name, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (project.id, project.name, project.created_at, project.updated_at),
        )
    return project


@app.patch("/api/v1/projects/{project_id}", response_model=ProjectRead)
def rename_project(project_id: str, payload: ProjectRename) -> ProjectRead:
    updated = now_iso()
    with connect() as connection:
        cursor = connection.execute(
            "UPDATE projects SET name = ?, updated_at = ? WHERE id = ?",
            (payload.name, updated, project_id),
        )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Project not found")
        row = connection.execute(
            "SELECT id, name, created_at, updated_at FROM projects WHERE id = ?",
            (project_id,),
        ).fetchone()
    return ProjectRead(**dict(row))


@app.get("/api/v1/projects/{project_id}/media", response_model=list[MediaRead])
def list_project_media(project_id: str) -> list[MediaRead]:
    with connect() as connection:
        exists = connection.execute(
            "SELECT 1 FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Project not found")
        rows = connection.execute(
            """
            SELECT id, project_id, original_name, size_bytes, sha256,
                   duration_seconds, width, height, video_codec, audio_codec, imported_at
            FROM media WHERE project_id = ? ORDER BY imported_at DESC
            """,
            (project_id,),
        ).fetchall()
    return [media_from_row(row) for row in rows]


@app.post(
    "/api/v1/projects/{project_id}/media",
    response_model=MediaRead,
    status_code=status.HTTP_201_CREATED,
)
def import_project_media(
    project_id: str,
    file: UploadFile = File(...),
) -> MediaRead:
    with connect() as connection:
        exists = connection.execute(
            "SELECT 1 FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
    if not exists:
        raise HTTPException(status_code=404, detail="Project not found")

    saved = save_upload(file, project_id)
    imported_at = now_iso()
    try:
        with connect() as connection:
            connection.execute(
                """
                INSERT INTO media (
                    id, project_id, original_name, stored_path, size_bytes, sha256,
                    duration_seconds, width, height, video_codec, audio_codec, imported_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    saved["id"],
                    project_id,
                    saved["original_name"],
                    saved["stored_path"],
                    saved["size_bytes"],
                    saved["sha256"],
                    saved["duration_seconds"],
                    saved["width"],
                    saved["height"],
                    saved["video_codec"],
                    saved["audio_codec"],
                    imported_at,
                ),
            )
            connection.execute(
                "UPDATE projects SET updated_at = ? WHERE id = ?",
                (imported_at, project_id),
            )
    except Exception:
        from pathlib import Path

        Path(str(saved["stored_path"])).unlink(missing_ok=True)
        raise

    return MediaRead(
        id=str(saved["id"]),
        project_id=project_id,
        original_name=str(saved["original_name"]),
        size_bytes=int(saved["size_bytes"]),
        sha256=str(saved["sha256"]),
        duration_seconds=float(saved["duration_seconds"]),
        width=int(saved["width"]),
        height=int(saved["height"]),
        video_codec=str(saved["video_codec"]),
        audio_codec=(
            str(saved["audio_codec"]) if saved["audio_codec"] is not None else None
        ),
        imported_at=imported_at,
    )






def transcript_from_row(row) -> TranscriptRead:
    import json

    return TranscriptRead(
        id=row["id"],
        media_id=row["media_id"],
        language=row["language"],
        language_probability=row["language_probability"],
        model_name=row["model_name"],
        segments=json.loads(row["segments_json"]),
        created_at=row["created_at"],
    )


@app.post(
    "/api/v1/projects/{project_id}/media/{media_id}/transcriptions",
    response_model=TaskRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_transcription(
    project_id: str,
    media_id: str,
    background_tasks: BackgroundTasks,
) -> TaskRead:
    setup_problem = transcription_setup_error()
    if setup_problem:
        raise HTTPException(status_code=503, detail=setup_problem)

    with connect() as connection:
        source = connection.execute(
            "SELECT 1 FROM media WHERE id = ? AND project_id = ?",
            (media_id, project_id),
        ).fetchone()
        if not source:
            raise HTTPException(status_code=404, detail="Media not found in this project.")
        active = connection.execute(
            """
            SELECT id FROM tasks
            WHERE media_id = ? AND kind = 'transcription'
                AND status IN ('queued', 'running', 'cancel_requested')
            LIMIT 1
            """,
            (media_id,),
        ).fetchone()
        if active:
            raise HTTPException(status_code=409, detail="A transcription is already active for this video.")

        task_id = str(uuid4())
        timestamp = now_iso()
        connection.execute(
            """
            INSERT INTO tasks (
                id, kind, project_id, media_id, status, progress, message,
                error_message, result_id, created_at, updated_at
            ) VALUES (?, 'transcription', ?, ?, 'queued', 0, 'Waiting for the local worker.', NULL, NULL, ?, ?)
            """,
            (task_id, project_id, media_id, timestamp, timestamp),
        )

    background_tasks.add_task(run_transcription_task, task_id)
    return TaskRead(
        id=task_id,
        kind="transcription",
        project_id=project_id,
        media_id=media_id,
        status="queued",
        progress=0,
        message="Waiting for the local worker.",
        error_message=None,
        result_id=None,
        created_at=timestamp,
        updated_at=timestamp,
    )


@app.post("/api/v1/tasks/{task_id}/cancel", response_model=TaskRead)
def cancel_task(task_id: str) -> TaskRead:
    with connect() as connection:
        row = connection.execute(
            """
            SELECT id, kind, project_id, media_id, status, progress, message,
                   error_message, result_id, created_at, updated_at
            FROM tasks WHERE id = ?
            """,
            (task_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Task not found")
        if row["kind"] not in ("transcription", "highlight_analysis"):
            raise HTTPException(status_code=409, detail="This task type cannot be cancelled.")
        if row["status"] in ("queued", "running"):
            next_status = "cancelled" if row["status"] == "queued" else "cancel_requested"
            task_label = "Analysis" if row["kind"] == "highlight_analysis" else "Transcription"
            next_message = (
                f"{task_label} cancelled before it started."
                if next_status == "cancelled"
                else f"Cancellation requested; waiting for the local {task_label.lower()} worker to stop."
            )
            connection.execute(
                """
                UPDATE tasks SET status = ?, message = ?,
                    error_message = NULL, updated_at = ?
                WHERE id = ? AND status IN ('queued', 'running')
                """,
                (next_status, next_message, now_iso(), task_id),
            )
            row = connection.execute(
                """
                SELECT id, kind, project_id, media_id, status, progress, message,
                       error_message, result_id, created_at, updated_at
                FROM tasks WHERE id = ?
                """,
                (task_id,),
            ).fetchone()
    return TaskRead(**dict(row))


@app.get("/api/v1/tasks/{task_id}", response_model=TaskRead)
def get_task(task_id: str) -> TaskRead:
    with connect() as connection:
        row = connection.execute(
            """
            SELECT id, kind, project_id, media_id, status, progress, message,
                   error_message, result_id, created_at, updated_at
            FROM tasks WHERE id = ?
            """,
            (task_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Task not found")
    return TaskRead(**dict(row))


@app.get("/api/v1/projects/{project_id}/tasks", response_model=list[TaskRead])
def list_project_tasks(project_id: str) -> list[TaskRead]:
    with connect() as connection:
        exists = connection.execute(
            "SELECT 1 FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Project not found")
        rows = connection.execute(
            """
            SELECT id, kind, project_id, media_id, status, progress, message,
                   error_message, result_id, created_at, updated_at
            FROM tasks WHERE project_id = ?
            ORDER BY created_at DESC LIMIT 100
            """,
            (project_id,),
        ).fetchall()
    return [TaskRead(**dict(row)) for row in rows]


@app.get(
    "/api/v1/projects/{project_id}/transcriptions",
    response_model=list[TranscriptRead],
)
def list_project_transcriptions(project_id: str) -> list[TranscriptRead]:
    with connect() as connection:
        exists = connection.execute(
            "SELECT 1 FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Project not found")
        rows = connection.execute(
            """
            SELECT t.id, t.media_id, t.language, t.language_probability,
                   t.model_name, t.segments_json, t.created_at
            FROM transcriptions AS t
            JOIN media AS m ON m.id = t.media_id
            WHERE m.project_id = ?
            ORDER BY t.created_at DESC
            """,
            (project_id,),
        ).fetchall()
    return [transcript_from_row(row) for row in rows]


@app.get("/api/v1/search", response_model=list[TranscriptSearchHit])
def search_transcripts(
    q: str = Query(min_length=2, max_length=120),
    limit: int = Query(default=100, ge=1, le=250),
) -> list[TranscriptSearchHit]:
    """Search saved transcript text locally; this is literal matching, not semantic ranking."""
    needle = q.strip().casefold()
    if len(needle) < 2:
        raise HTTPException(status_code=422, detail="Search text must contain at least two characters.")
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT t.id AS transcription_id, t.media_id, m.original_name,
                   p.id AS project_id, p.name AS project_name, t.language,
                   t.segments_json
            FROM transcriptions AS t
            JOIN media AS m ON m.id = t.media_id
            JOIN projects AS p ON p.id = m.project_id
            ORDER BY t.created_at DESC
            """
        ).fetchall()

    matches: list[TranscriptSearchHit] = []
    for row in rows:
        for segment in json.loads(row["segments_json"]):
            text = str(segment.get("text", ""))
            if needle not in text.casefold():
                continue
            matches.append(
                TranscriptSearchHit(
                    transcription_id=row["transcription_id"],
                    media_id=row["media_id"],
                    media_name=row["original_name"],
                    project_id=row["project_id"],
                    project_name=row["project_name"],
                    language=row["language"],
                    start_seconds=float(segment["start"]),
                    end_seconds=float(segment["end"]),
                    text=text,
                )
            )
            if len(matches) >= limit:
                return matches
    return matches


@app.get("/api/v1/transcriptions/{transcription_id}", response_model=TranscriptRead)
def get_transcription(transcription_id: str) -> TranscriptRead:
    with connect() as connection:
        row = connection.execute(
            """
            SELECT id, media_id, language, language_probability,
                   model_name, segments_json, created_at
            FROM transcriptions WHERE id = ?
            """,
            (transcription_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Transcription not found")
    return transcript_from_row(row)




@app.get(
    "/api/v1/transcriptions/{transcription_id}/highlights",
    response_model=LocalHighlightsRead,
)
def get_local_highlights(transcription_id: str) -> LocalHighlightsRead:
    import hashlib

    with connect() as connection:
        transcript = connection.execute(
            "SELECT segments_json FROM transcriptions WHERE id=?",
            (transcription_id,),
        ).fetchone()
        if not transcript:
            raise HTTPException(status_code=404, detail="Transcription not found")
        fingerprint = hashlib.sha256(transcript["segments_json"].encode("utf-8")).hexdigest()
        row = connection.execute(
            """
            SELECT model_name, results_json, created_at
            FROM local_highlight_cache
            WHERE transcription_id=? AND transcript_fingerprint=?
            ORDER BY created_at DESC LIMIT 1
            """,
            (transcription_id, fingerprint),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="No local contextual analysis is saved for this transcript.")
    return LocalHighlightsRead(
        transcription_id=transcription_id,
        model_name=row["model_name"],
        transcript_fingerprint=fingerprint,
        generated_at=row["created_at"],
        cached=True,
        highlights=json.loads(row["results_json"]),
    )


@app.post(
    "/api/v1/transcriptions/{transcription_id}/highlights",
    response_model=TaskRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_local_highlight_analysis(
    transcription_id: str,
    background_tasks: BackgroundTasks,
) -> TaskRead:
    import hashlib

    try:
        model = local_ai.resolve_model()
    except local_ai.LocalAIError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error

    task_id = str(uuid4())
    created_at = now_iso()
    with connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        transcript = connection.execute(
            """
            SELECT t.id, t.media_id, t.segments_json, m.project_id
            FROM transcriptions AS t
            JOIN media AS m ON m.id=t.media_id
            WHERE t.id=?
            """,
            (transcription_id,),
        ).fetchone()
        if not transcript:
            raise HTTPException(status_code=404, detail="Transcription not found")
        segments = json.loads(transcript["segments_json"])
        if not segments:
            raise HTTPException(status_code=422, detail="The transcript has no segments to analyze.")
        if len(segments) > local_ai.MAX_SEGMENTS:
            raise HTTPException(
                status_code=422,
                detail=f"The local analysis limit is {local_ai.MAX_SEGMENTS} transcript segments.",
            )
        fingerprint = hashlib.sha256(transcript["segments_json"].encode("utf-8")).hexdigest()
        cached = connection.execute(
            """
            SELECT 1 FROM local_highlight_cache
            WHERE transcription_id=? AND transcript_fingerprint=?
                AND model_digest=? AND engine_version=?
            """,
            (transcription_id, fingerprint, model.digest, local_ai.ENGINE_VERSION),
        ).fetchone()
        active = connection.execute(
            """
            SELECT t.id, t.kind, t.project_id, t.media_id, t.status, t.progress,
                   t.message, t.error_message, t.result_id, t.created_at, t.updated_at
            FROM tasks AS t
            JOIN local_highlight_jobs AS j ON j.task_id=t.id
            WHERE j.transcription_id=? AND t.status IN ('queued','running','cancel_requested')
            ORDER BY t.created_at DESC LIMIT 1
            """,
            (transcription_id,),
        ).fetchone()
        if active:
            return TaskRead(**dict(active))
        connection.execute(
            """
            INSERT INTO tasks (
                id, kind, project_id, media_id, status, progress, message,
                error_message, result_id, created_at, updated_at
            ) VALUES (?, 'highlight_analysis', ?, ?, ?, ?, ?, NULL, ?, ?, ?)
            """,
            (
                task_id,
                transcript["project_id"],
                transcript["media_id"],
                "completed" if cached else "queued",
                100 if cached else 0,
                "Análise contextual local já está em cache." if cached else "Aguardando o modelo local.",
                transcription_id if cached else None,
                created_at,
                created_at,
            ),
        )
        connection.execute(
            """
            INSERT INTO local_highlight_jobs (
                task_id, transcription_id, transcript_fingerprint, model_name, model_digest
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (task_id, transcription_id, fingerprint, model.name, model.digest),
        )
        task = connection.execute(
            """
            SELECT id, kind, project_id, media_id, status, progress, message,
                   error_message, result_id, created_at, updated_at
            FROM tasks WHERE id=?
            """,
            (task_id,),
        ).fetchone()
    if not cached:
        background_tasks.add_task(run_local_highlight_task, task_id)
    return TaskRead(**dict(task))


def subtitle_timestamp(seconds: float, separator: str) -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, millis = divmod(remainder, 1000)
    return f"{hours:02}:{minutes:02}:{whole_seconds:02}{separator}{millis:03}"


@app.patch(
    "/api/v1/transcriptions/{transcription_id}/segments/{segment_index}",
    response_model=TranscriptRead,
)
def edit_transcript_segment(
    transcription_id: str,
    segment_index: int,
    payload: TranscriptSegmentEdit,
) -> TranscriptRead:
    import json

    with connect() as connection:
        row = connection.execute(
            """
            SELECT id, media_id, language, language_probability,
                   model_name, segments_json, created_at
            FROM transcriptions WHERE id = ?
            """,
            (transcription_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Transcription not found")
        segments = json.loads(row["segments_json"])
        if segment_index < 0 or segment_index >= len(segments):
            raise HTTPException(status_code=404, detail="Transcript segment not found")
        segments[segment_index]["text"] = payload.text
        encoded = json.dumps(segments, ensure_ascii=False, separators=(",", ":"))
        connection.execute(
            "UPDATE transcriptions SET segments_json = ? WHERE id = ?",
            (encoded, transcription_id),
        )
        connection.execute(
            "DELETE FROM local_highlight_cache WHERE transcription_id = ?",
            (transcription_id,),
        )
        updated = connection.execute(
            """
            SELECT id, media_id, language, language_probability,
                   model_name, segments_json, created_at
            FROM transcriptions WHERE id = ?
            """,
            (transcription_id,),
        ).fetchone()
    return transcript_from_row(updated)


@app.get("/api/v1/transcriptions/{transcription_id}/subtitles")
def download_subtitles(
    transcription_id: str,
    format: Literal["srt", "vtt"] = "srt",
) -> Response:
    import json

    with connect() as connection:
        row = connection.execute(
            "SELECT segments_json FROM transcriptions WHERE id = ?",
            (transcription_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Transcription not found")

    segments = json.loads(row["segments_json"])
    blocks: list[str] = []
    for segment in segments:
        text = str(segment.get("text", "")).strip()
        if not text:
            continue
        start = float(segment["start"])
        end = float(segment["end"])
        if end <= start:
            continue
        separator = "," if format == "srt" else "."
        cue = (
            f"{subtitle_timestamp(start, separator)} --> "
            f"{subtitle_timestamp(end, separator)}\n{text}"
        )
        blocks.append(cue)

    if format == "vtt":
        body = "WEBVTT\n\n" + "\n\n".join(blocks)
        media_type = "text/vtt; charset=utf-8"
    else:
        numbered = [f"{index}\n{block}" for index, block in enumerate(blocks, start=1)]
        body = "\n\n".join(numbered)
        media_type = "application/x-subrip; charset=utf-8"

    return Response(
        content=body,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="transcription-{transcription_id}.{format}"'
        },
    )


@app.get("/api/v1/clips/{clip_id}/subtitles")
def download_clip_subtitles(
    clip_id: str,
    format: Literal["srt", "vtt"] = "srt",
) -> Response:
    with connect() as connection:
        clip = connection.execute(
            """
            SELECT c.media_id, c.start_seconds, c.end_seconds, c.segments_json AS clip_segments_json,
                   t.segments_json
            FROM clips AS c
            LEFT JOIN transcriptions AS t ON t.media_id = c.media_id
            WHERE c.id = ?
            ORDER BY t.created_at DESC
            LIMIT 1
            """,
            (clip_id,),
        ).fetchone()
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    if clip["segments_json"] is None:
        raise HTTPException(status_code=404, detail="No transcript is available for this clip.")

    blocks: list[tuple[float, str]] = []
    source_segments = json.loads(clip["segments_json"])
    if clip["clip_segments_json"]:
        montage_ranges = json.loads(clip["clip_segments_json"])
    else:
        montage_ranges = [{
            "start_seconds": float(clip["start_seconds"]),
            "end_seconds": float(clip["end_seconds"]),
        }]
    output_offset = 0.0
    for montage_range in montage_ranges:
        range_start = float(montage_range["start_seconds"])
        range_end = float(montage_range["end_seconds"])
        for segment in source_segments:
            text = str(segment.get("text", "")).strip()
            if not text:
                continue
            start = max(range_start, float(segment["start"]))
            end = min(range_end, float(segment["end"]))
            if end <= start:
                continue
            output_start = output_offset + start - range_start
            output_end = output_offset + end - range_start
            separator = "," if format == "srt" else "."
            cue = (
                f"{subtitle_timestamp(output_start, separator)} --> "
                f"{subtitle_timestamp(output_end, separator)}\n{text}"
            )
            blocks.append((output_start, cue))
        output_offset += range_end - range_start
    blocks.sort(key=lambda item: item[0])
    cues = [item[1] for item in blocks]

    if format == "vtt":
        body = "WEBVTT\n\n" + "\n\n".join(cues)
        media_type = "text/vtt; charset=utf-8"
    else:
        body = "\n\n".join(
            f"{index}\n{block}" for index, block in enumerate(cues, start=1)
        )
        media_type = "application/x-subrip; charset=utf-8"
    return Response(
        content=body,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="clip-{clip_id}.{format}"'},
    )


@app.get("/api/v1/media/{media_id}/file")
def preview_media(media_id: str) -> FileResponse:
    with connect() as connection:
        row = connection.execute(
            "SELECT original_name, stored_path FROM media WHERE id = ?",
            (media_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Media not found")
    path = Path(row["stored_path"])
    if not path.is_file():
        raise HTTPException(status_code=410, detail="The original media file is missing.")
    media_type = mimetypes.guess_type(row["original_name"])[0] or "application/octet-stream"
    return FileResponse(
        path,
        media_type=media_type,
        filename=row["original_name"],
        content_disposition_type="inline",
    )


@app.get("/api/v1/projects/{project_id}/clips", response_model=list[ClipRead])
def list_project_clips(project_id: str) -> list[ClipRead]:
    with connect() as connection:
        exists = connection.execute(
            "SELECT 1 FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Project not found")
        rows = connection.execute(
            """
            SELECT id, project_id, media_id, start_seconds, end_seconds,
                   aspect_ratio, output_path, size_bytes, created_at, segments_json
            FROM clips WHERE project_id = ? ORDER BY created_at DESC
            """,
            (project_id,),
        ).fetchall()
    return [
        ClipRead(
            id=row["id"],
            project_id=row["project_id"],
            media_id=row["media_id"],
            start_seconds=row["start_seconds"],
            end_seconds=row["end_seconds"],
            duration_seconds=sum(item["end_seconds"] - item["start_seconds"] for item in json.loads(row["segments_json"])) if row["segments_json"] else row["end_seconds"] - row["start_seconds"],
            aspect_ratio=row["aspect_ratio"],
            file_name=Path(row["output_path"]).name,
            size_bytes=row["size_bytes"],
            created_at=row["created_at"],
            segments=[ClipSequenceSegment(**item) for item in json.loads(row["segments_json"])] if row["segments_json"] else [],
        )
        for row in rows
    ]


@app.get("/api/v1/media/{media_id}/edit-draft", response_model=ClipDraftRead)
def get_clip_edit_draft(media_id: str) -> ClipDraftRead:
    with connect() as connection:
        media = connection.execute(
            "SELECT duration_seconds FROM media WHERE id = ?", (media_id,)
        ).fetchone()
        if not media:
            raise HTTPException(status_code=404, detail="Media not found.")
        draft = connection.execute(
            "SELECT start_seconds, end_seconds, aspect_ratio, updated_at FROM clip_drafts WHERE media_id = ?",
            (media_id,),
        ).fetchone()
    if draft:
        return ClipDraftRead(
            media_id=media_id,
            start_seconds=draft["start_seconds"],
            end_seconds=draft["end_seconds"],
            aspect_ratio=draft["aspect_ratio"],
            saved=True,
            updated_at=draft["updated_at"],
        )
    return ClipDraftRead(
        media_id=media_id,
        start_seconds=0,
        end_seconds=min(float(media["duration_seconds"]), 30),
        aspect_ratio="original",
        saved=False,
        updated_at=None,
    )


@app.put("/api/v1/media/{media_id}/edit-draft", response_model=ClipDraftRead)
def save_clip_edit_draft(media_id: str, payload: ClipDraftUpdate) -> ClipDraftRead:
    with connect() as connection:
        media = connection.execute(
            "SELECT duration_seconds FROM media WHERE id = ?", (media_id,)
        ).fetchone()
        if not media:
            raise HTTPException(status_code=404, detail="Media not found.")
        if payload.end_seconds <= payload.start_seconds:
            raise HTTPException(status_code=422, detail="Edit end must be greater than its start.")
        if payload.end_seconds > media["duration_seconds"]:
            raise HTTPException(status_code=422, detail="Edit end must not exceed the source duration.")
        updated_at = now_iso()
        connection.execute(
            """
            INSERT INTO clip_drafts (media_id, start_seconds, end_seconds, aspect_ratio, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(media_id) DO UPDATE SET
                start_seconds = excluded.start_seconds,
                end_seconds = excluded.end_seconds,
                aspect_ratio = excluded.aspect_ratio,
                updated_at = excluded.updated_at
            """,
            (media_id, payload.start_seconds, payload.end_seconds, payload.aspect_ratio, updated_at),
        )
    return ClipDraftRead(
        media_id=media_id,
        start_seconds=payload.start_seconds,
        end_seconds=payload.end_seconds,
        aspect_ratio=payload.aspect_ratio,
        saved=True,
        updated_at=updated_at,
    )


@app.post(
    "/api/v1/projects/{project_id}/media/{media_id}/clips",
    response_model=ClipRead,
    status_code=status.HTTP_201_CREATED,
)
def create_clip(project_id: str, media_id: str, payload: ClipCreate) -> ClipRead:
    with connect() as connection:
        source = connection.execute(
            """
            SELECT stored_path, duration_seconds
            FROM media WHERE id = ? AND project_id = ?
            """,
            (media_id, project_id),
        ).fetchone()
    if not source:
        raise HTTPException(status_code=404, detail="Media not found in this project.")
    if payload.end_seconds > source["duration_seconds"]:
        raise HTTPException(
            status_code=422,
            detail="Clip end must not exceed the source video duration.",
        )

    clip_id = str(uuid4())
    output_path = data_directory() / "exports" / project_id / f"{clip_id}.mp4"
    size_bytes = render_clip(
        Path(source["stored_path"]),
        output_path,
        payload.start_seconds,
        payload.end_seconds,
        payload.aspect_ratio,
    )
    created_at = now_iso()
    try:
        with connect() as connection:
            connection.execute(
                """
                INSERT INTO clips (
                    id, project_id, media_id, start_seconds, end_seconds,
                    aspect_ratio, output_path, size_bytes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    clip_id,
                    project_id,
                    media_id,
                    payload.start_seconds,
                    payload.end_seconds,
                    payload.aspect_ratio,
                    str(output_path),
                    size_bytes,
                    created_at,
                ),
            )
    except Exception:
        output_path.unlink(missing_ok=True)
        raise

    return ClipRead(
        id=clip_id,
        project_id=project_id,
        media_id=media_id,
        start_seconds=payload.start_seconds,
        end_seconds=payload.end_seconds,
        duration_seconds=payload.end_seconds - payload.start_seconds,
        aspect_ratio=payload.aspect_ratio,
        file_name=output_path.name,
        size_bytes=size_bytes,
        created_at=created_at,
    )


@app.post(
    "/api/v1/projects/{project_id}/media/{media_id}/montages",
    response_model=ClipRead,
    status_code=status.HTTP_201_CREATED,
)
def create_montage(project_id: str, media_id: str, payload: ClipSequenceCreate) -> ClipRead:
    with connect() as connection:
        source = connection.execute(
            """
            SELECT stored_path, duration_seconds, audio_codec
            FROM media WHERE id = ? AND project_id = ?
            """,
            (media_id, project_id),
        ).fetchone()
    if not source:
        raise HTTPException(status_code=404, detail="Media not found in this project.")
    normalized = [
        {"start_seconds": item.start_seconds, "end_seconds": item.end_seconds}
        for item in payload.segments
    ]
    if any(item["end_seconds"] > source["duration_seconds"] for item in normalized):
        raise HTTPException(status_code=422, detail="A montage interval exceeds the source video duration.")
    total_duration = sum(item["end_seconds"] - item["start_seconds"] for item in normalized)
    if total_duration > 300:
        raise HTTPException(status_code=422, detail="A montage may be at most 5 minutes long.")

    clip_id = str(uuid4())
    output_path = data_directory() / "exports" / project_id / f"{clip_id}.mp4"
    size_bytes = render_clip_sequence(
        Path(source["stored_path"]),
        output_path,
        normalized,
        payload.aspect_ratio,
        has_audio=source["audio_codec"] is not None,
    )
    created_at = now_iso()
    segments_json = json.dumps(normalized, separators=(",", ":"))
    clip_start = min(item["start_seconds"] for item in normalized)
    clip_end = max(item["end_seconds"] for item in normalized)
    try:
        with connect() as connection:
            connection.execute(
                """
                INSERT INTO clips (
                    id, project_id, media_id, start_seconds, end_seconds,
                    aspect_ratio, output_path, size_bytes, created_at, segments_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    clip_id, project_id, media_id, clip_start, clip_end,
                    payload.aspect_ratio, str(output_path), size_bytes, created_at, segments_json,
                ),
            )
    except Exception:
        output_path.unlink(missing_ok=True)
        raise
    return ClipRead(
        id=clip_id,
        project_id=project_id,
        media_id=media_id,
        start_seconds=clip_start,
        end_seconds=clip_end,
        duration_seconds=total_duration,
        aspect_ratio=payload.aspect_ratio,
        file_name=output_path.name,
        size_bytes=size_bytes,
        created_at=created_at,
        segments=payload.segments,
    )


@app.delete("/api/v1/clips/{clip_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_clip(clip_id: str) -> Response:
    with connect() as connection:
        row = connection.execute("SELECT output_path FROM clips WHERE id = ?", (clip_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Clip not found")
        output_path = Path(row["output_path"])
        export_root = (data_directory() / "exports").resolve()
        resolved_path = output_path.resolve()
        if not resolved_path.is_relative_to(export_root):
            raise HTTPException(status_code=500, detail="The clip output path is outside the exports directory.")
        connection.execute("DELETE FROM clips WHERE id = ?", (clip_id,))
    resolved_path.unlink(missing_ok=True)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/api/v1/clips/{clip_id}/preview")
def preview_clip(clip_id: str) -> FileResponse:
    with connect() as connection:
        row = connection.execute(
            "SELECT output_path FROM clips WHERE id = ?", (clip_id,)
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Clip not found")
    path = Path(row["output_path"])
    if not path.is_file():
        raise HTTPException(status_code=410, detail="The rendered clip file is missing.")
    return FileResponse(
        path,
        media_type="video/mp4",
        filename=path.name,
        content_disposition_type="inline",
    )


@app.get("/api/v1/clips/{clip_id}/file")
def download_clip(clip_id: str) -> FileResponse:
    with connect() as connection:
        row = connection.execute(
            "SELECT output_path FROM clips WHERE id = ?", (clip_id,)
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Clip not found")
    path = Path(row["output_path"])
    if not path.is_file():
        raise HTTPException(status_code=410, detail="The rendered clip file is missing.")
    return FileResponse(
        path,
        media_type="video/mp4",
        filename=path.name,
        content_disposition_type="attachment",
    )


@app.get("/api/v1/projects/{project_id}/backup")
def backup_project(project_id: str) -> FileResponse:
    root = data_directory().resolve()
    with connect() as connection:
        project_row = connection.execute(
            "SELECT id, name, created_at, updated_at FROM projects WHERE id = ?",
            (project_id,),
        ).fetchone()
        if not project_row:
            raise HTTPException(status_code=404, detail="Project not found")
        media_rows = connection.execute(
            """
            SELECT id, original_name, size_bytes, sha256, duration_seconds,
                   width, height, video_codec, audio_codec, imported_at, stored_path
            FROM media WHERE project_id = ? ORDER BY imported_at
            """,
            (project_id,),
        ).fetchall()
        clip_rows = connection.execute(
            """
            SELECT id, media_id, start_seconds, end_seconds, aspect_ratio,
                   size_bytes, created_at, segments_json, output_path
            FROM clips WHERE project_id = ? ORDER BY created_at
            """,
            (project_id,),
        ).fetchall()
        transcription_rows = connection.execute(
            """
            SELECT t.id, t.media_id, t.language, t.language_probability,
                   t.model_name, t.segments_json, t.created_at
            FROM transcriptions AS t JOIN media AS m ON m.id = t.media_id
            WHERE m.project_id = ? ORDER BY t.created_at
            """,
            (project_id,),
        ).fetchall()

    archive_files: list[tuple[str, Path]] = []
    media_manifest = []
    for row in media_rows:
        item = dict(row)
        source_path = Path(item.pop("stored_path")).resolve()
        if not source_path.is_relative_to(root):
            raise HTTPException(status_code=409, detail="A media file is outside the local data directory.")
        if not source_path.is_file():
            raise HTTPException(status_code=409, detail="A media file is missing; the project cannot be backed up.")
        safe_name = item["original_name"].replace("\\", "/").split("/")[-1]
        if safe_name in ("", ".", ".."):
            safe_name = "source-video"
        archive_files.append((f"media/{item['id']}/{safe_name}", source_path))
        media_manifest.append(item)

    clip_manifest = []
    for row in clip_rows:
        item = dict(row)
        output_path = Path(item.pop("output_path")).resolve()
        if not output_path.is_relative_to(root):
            raise HTTPException(status_code=409, detail="An export is outside the local data directory.")
        if not output_path.is_file():
            raise HTTPException(status_code=409, detail="An exported clip is missing; the project cannot be backed up.")
        archive_files.append((f"clips/{item['id']}.mp4", output_path))
        clip_manifest.append(item)

    manifest = {
        "format_version": 1,
        "project": dict(project_row),
        "media": media_manifest,
        "clips": clip_manifest,
        "transcriptions": [
            {
                **{key: row[key] for key in ("id", "media_id", "language", "language_probability", "model_name", "created_at")},
                "segments": json.loads(row["segments_json"]),
            }
            for row in transcription_rows
        ],
        "notes": "Local project backup. Original media and exports are included when present.",
    }

    backup_directory = root / "backups"
    backup_directory.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        prefix=f"project-{project_id}-", suffix=".zip", dir=backup_directory, delete=False
    )
    archive_path = Path(handle.name)
    handle.close()
    try:
        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_STORED) as archive:
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            for archive_name, source_path in archive_files:
                archive.write(source_path, archive_name)
    except Exception:
        archive_path.unlink(missing_ok=True)
        raise

    return FileResponse(
        archive_path,
        media_type="application/zip",
        filename=f"ai-video-studio-project-{project_id}.zip",
        background=BackgroundTask(archive_path.unlink, missing_ok=True),
    )


@app.delete("/api/v1/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: str) -> Response:
    with connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        active_task = connection.execute(
            """
            SELECT 1 FROM tasks
            WHERE project_id = ? AND status IN ('queued', 'running', 'cancel_requested')
            LIMIT 1
            """,
            (project_id,),
        ).fetchone()
        if active_task:
            raise HTTPException(
                status_code=409,
                detail="Cannot delete a project while a local task is active. Cancel it and wait until it stops.",
            )
        cursor = connection.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    if cursor.rowcount == 0:
        raise HTTPException(status_code=404, detail="Project not found")
    shutil.rmtree(data_directory() / "media" / project_id, ignore_errors=True)
    shutil.rmtree(data_directory() / "exports" / project_id, ignore_errors=True)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
