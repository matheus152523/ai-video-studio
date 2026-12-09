from __future__ import annotations

import json
import hashlib
import hmac
import ipaddress
import math
import os
import secrets
import stat
import mimetypes
import shutil
import sqlite3
import tempfile
import threading
import time
import zipfile
from pathlib import Path, PurePosixPath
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
from .clip_intelligence_deterministic import (
    ENGINE_VERSION as DETERMINISTIC_RANKER_VERSION,
    RankerConfig,
    TemporalAlignmentContext,
    suggest_deterministic_highlights,
)
from .media_timeline import TimelineAlignment
from .hardware import collect_hardware
from . import local_ai
from .ai_tasks import run_local_highlight_task, run_local_metadata_task
from .audio_analysis import ANALYZER_VERSION, run_audio_analysis_task
from .visual_scene_analysis import ANALYZER_VERSION as VISUAL_ANALYZER_VERSION, run_visual_analysis_task
from .media import MAX_UPLOAD_BYTES, probe_video, render_clip, render_clip_sequence, resolve_output_dimensions, save_upload
from .transcription import run_transcription_task, setup_error as transcription_setup_error
from .asr_metadata import ASRMetadataError, validate_asr_metadata
from .semantic_search import run_local_semantic_search
from .task_scheduler import AI_TASK_SCHEDULER, run_ai_task
from .schemas import (
    AudioAnalysisCreate,
    AudioAnalysisRead,
    AudioAnalysisTaskRead,
    VisualAnalysisCreate,
    VisualAnalysisRead,
    VisualAnalysisTaskRead,
    CollectionCreate,
    CollectionRead,
    ClipCreate,
    ClipSequenceCreate,
    ClipSequenceSegment,
    ClipDraftRead,
    ClipDraftUpdate,
    ClipMetadataCreate,
    ClipMetadataRead,
    EditCommandCreate,
    EditCommandPreviewRead,
    ClipRead,
    HealthRead,
    HardwareRead,
    LocalHighlightsRead,
    MediaRead,
    MediaTimelineAlignmentRead,
    ProjectCreate,
    ProjectRead,
    ProjectUpdate,
    TaskRead,
    TranscriptRead,
    TranscriptSegmentEdit,
    TranscriptSegmentHistoryRead,
    TranscriptSegmentRevisionRead,
    TranscriptSearchHit,
    SemanticSearchCreate,
    SemanticSearchHit,
    SemanticSearchJobRead,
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
API_TOKEN_ENV = "AI_VIDEO_STUDIO_API_TOKEN"
DEV_AUTH_BYPASS_ENV = "AI_VIDEO_STUDIO_DEV_AUTH_BYPASS"
API_SESSION_COOKIE = "ai-video-studio-session"
API_SESSION_TTL_SECONDS = 30 * 60
MAX_API_SESSIONS = 64
API_HEALTH_PATH = "/api/v1/health"
API_SESSION_PATH = "/api/v1/auth/session"


class LocalApiSessionStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[bytes, float] = {}

    @staticmethod
    def _now() -> float:
        return time.monotonic()

    @staticmethod
    def _digest(token: str) -> bytes:
        return hashlib.sha256(token.encode("utf-8")).digest()

    def _purge_expired(self, now: float) -> None:
        for digest, expires_at in list(self._sessions.items()):
            if expires_at <= now:
                self._sessions.pop(digest, None)

    def create(self) -> str:
        with self._lock:
            now = self._now()
            self._purge_expired(now)
            while len(self._sessions) >= MAX_API_SESSIONS:
                self._sessions.pop(next(iter(self._sessions)))
            token = secrets.token_urlsafe(32)
            self._sessions[self._digest(token)] = now + API_SESSION_TTL_SECONDS
            return token

    def authenticate(self, token: str | None) -> bytes | None:
        if not token or len(token) > 128:
            return None
        digest = self._digest(token)
        with self._lock:
            now = self._now()
            self._purge_expired(now)
            return digest if digest in self._sessions else None

    def renew(self, digest: bytes) -> str | None:
        with self._lock:
            now = self._now()
            self._purge_expired(now)
            if self._sessions.pop(digest, None) is None:
                return None
            token = secrets.token_urlsafe(32)
            self._sessions[self._digest(token)] = now + API_SESSION_TTL_SECONDS
            return token

    def revoke(self, digest: bytes) -> None:
        with self._lock:
            self._sessions.pop(digest, None)

    def clear(self) -> None:
        with self._lock:
            self._sessions.clear()


API_SESSIONS = LocalApiSessionStore()


def _configured_api_token() -> str | None:
    token = os.environ.get(API_TOKEN_ENV)
    if (
        token is None
        or len(token) != 64
        or any(character not in "0123456789abcdef" for character in token)
    ):
        return None
    return token


def _is_loopback_client(request: Request) -> bool:
    client = request.client
    if client is None:
        return False
    if client.host == "testclient":
        return bool(getattr(request.app.state, "test_loopback_auth_bypass", False))
    try:
        address = ipaddress.ip_address(client.host)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return address.is_loopback


def _development_auth_bypass(request: Request) -> bool:
    return os.environ.get(DEV_AUTH_BYPASS_ENV) == "1" and _is_loopback_client(request)


def _verify_bootstrap_token(request: Request) -> None:
    expected = _configured_api_token()
    if expected is None:
        raise HTTPException(status_code=503, detail="Local API authentication is not configured")
    authorization = request.headers.get("authorization", "")
    scheme, separator, supplied = authorization.partition(" ")
    if (
        not separator
        or scheme.lower() != "bearer"
        or not supplied
        or " " in supplied
        or not hmac.compare_digest(supplied, expected)
    ):
        raise HTTPException(status_code=401, detail="Authentication required for this local operation")


def _set_api_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        API_SESSION_COOKIE,
        token,
        max_age=API_SESSION_TTL_SECONDS,
        path="/api/v1",
        secure=True,
        httponly=True,
        samesite="none",
    )


class UploadSizeGuard:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        is_project_upload = (
            scope["type"] == "http"
            and scope["method"] == "POST"
            and ((scope["path"].startswith("/api/v1/projects/") and scope["path"].endswith("/media"))
                 or scope["path"] == "/api/v1/projects/restore")
        )
        if not is_project_upload:
            await self.app(scope, receive, send)
            return

        is_backup_restore = scope["path"] == "/api/v1/projects/restore"
        upload_limit = 50 * 1024 * 1024 * 1024 if is_backup_restore else MAX_UPLOAD_BYTES
        limit_with_multipart_overhead = upload_limit + 1024 * 1024
        headers = dict(scope.get("headers", []))
        try:
            declared_size = int(headers.get(b"content-length", b"0"))
        except ValueError:
            declared_size = 0

        too_large_response = JSONResponse(
            status_code=413,
            content={"detail": "The backup upload exceeds the 50 GiB limit." if is_backup_restore else "The upload request exceeds the 5 GiB limit."},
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


class LocalApiAuthMiddleware(BaseHTTPMiddleware):
    """Protect local API data with short-lived, process-local browser sessions."""

    async def dispatch(self, request: Request, call_next):
        method = request.method.upper()
        path = request.url.path
        if method == "OPTIONS" or (method == "GET" and path == API_HEALTH_PATH):
            return await call_next(request)

        if method == "POST" and path == API_SESSION_PATH:
            return await call_next(request)

        configured_token = os.environ.get(API_TOKEN_ENV)
        if configured_token is None and _development_auth_bypass(request):
            return await call_next(request)
        if _configured_api_token() is None:
            return JSONResponse(status_code=503, content={"detail": "Local API security is misconfigured"})

        session_digest = API_SESSIONS.authenticate(request.cookies.get(API_SESSION_COOKIE))
        if session_digest is None:
            return JSONResponse(status_code=401, content={"detail": "Authentication required for this local operation"})

        if method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")
            if origin not in ALLOWED_ORIGINS:
                return JSONResponse(status_code=403, content={"detail": "An authorized application origin is required"})

        request.state.api_session_digest = session_digest
        return await call_next(request)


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
    API_SESSIONS.clear()
    initialize_database()
    try:
        yield
    finally:
        API_SESSIONS.clear()


app = FastAPI(
    title="AI Video Studio Local API",
    version="0.1.0",
    description="Local-first project and media library API.",
    lifespan=lifespan,
)

app.add_middleware(UploadSizeGuard)
app.add_middleware(LocalApiAuthMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted(ALLOWED_ORIGINS),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
)
app.add_middleware(LocalOriginGuard)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def media_from_row(row) -> MediaRead:
    timeline = _validated_timeline_alignment(
        row["timeline_alignment_json"] if "timeline_alignment_json" in row.keys() else None
    )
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
        timeline_alignment=timeline,
    )


def _validated_timeline_alignment(raw: str | None) -> MediaTimelineAlignmentRead | None:
    if not raw:
        return None
    try:
        return MediaTimelineAlignmentRead.model_validate(json.loads(raw))
    except (TypeError, ValueError, json.JSONDecodeError):
        return None

def _validated_media_duration(raw: object) -> float:
    try:
        duration = float(raw)
    except (TypeError, ValueError, OverflowError) as error:
        raise HTTPException(status_code=409, detail="The physical media duration is unavailable.") from error
    if not math.isfinite(duration) or duration <= 0:
        raise HTTPException(status_code=409, detail="The physical media duration is unavailable.")
    return duration


def _ensure_media_timeline_alignment(connection, media_id: str) -> MediaTimelineAlignmentRead | None:
    row = connection.execute(
        "SELECT stored_path, timeline_alignment_json FROM media WHERE id=?", (media_id,)
    ).fetchone()
    if not row:
        return None
    alignment = _validated_timeline_alignment(row["timeline_alignment_json"])
    if alignment:
        return alignment
    source = Path(row["stored_path"])
    if not source.is_file():
        return None
    try:
        probed = probe_video(source).get("timeline_alignment")
        alignment = MediaTimelineAlignmentRead.model_validate(probed) if probed else None
    except (HTTPException, OSError, KeyError, TypeError, ValueError):
        return None
    if alignment:
        connection.execute(
            "UPDATE media SET timeline_alignment_json=? WHERE id=? AND timeline_alignment_json IS ?",
            (alignment.model_dump_json(), media_id, row["timeline_alignment_json"]),
        )
    return alignment


@app.get("/api/v1/hardware", response_model=HardwareRead)
def hardware_diagnostics() -> HardwareRead:
    """Return local resource details without transmitting them outside this device."""
    return HardwareRead(**collect_hardware())


@app.post("/api/v1/edit-command/preview", response_model=EditCommandPreviewRead)
def preview_local_edit_command(payload: EditCommandCreate) -> EditCommandPreviewRead:
    """Use only the configured local Ollama model to propose an allowlisted editor change."""
    try:
        model = local_ai.resolve_model()
        proposal = AI_TASK_SCHEDULER.run(local_ai.interpret_edit_command, payload.command, model)
    except local_ai.LocalAIInputError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except local_ai.LocalAIError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return EditCommandPreviewRead(command=payload.command, model_name=model.name, **proposal)


@app.get("/api/v1/health", response_model=HealthRead)
def health() -> HealthRead:
    with connect() as connection:
        connection.execute("SELECT 1")
    return HealthRead(status="ok", database="connected")


@app.post("/api/v1/auth/session", status_code=status.HTTP_201_CREATED)
def create_api_session(request: Request) -> Response:
    origin = request.headers.get("origin")
    if origin not in ALLOWED_ORIGINS:
        raise HTTPException(status_code=403, detail="An authorized application origin is required")
    _verify_bootstrap_token(request)
    token = API_SESSIONS.create()
    response = Response(
        content=json.dumps({"expires_in": API_SESSION_TTL_SECONDS}),
        media_type="application/json",
        status_code=status.HTTP_201_CREATED,
    )
    _set_api_session_cookie(response, token)
    return response


@app.post("/api/v1/auth/session/renew")
def renew_api_session(request: Request) -> Response:
    token = API_SESSIONS.renew(request.state.api_session_digest)
    if token is None:
        raise HTTPException(status_code=401, detail="Authentication required for this local operation")
    response = Response(
        content=json.dumps({"expires_in": API_SESSION_TTL_SECONDS}),
        media_type="application/json",
    )
    _set_api_session_cookie(response, token)
    return response


@app.delete("/api/v1/auth/session", status_code=status.HTTP_204_NO_CONTENT)
def revoke_api_session(request: Request, response: Response) -> Response:
    API_SESSIONS.revoke(request.state.api_session_digest)
    response.delete_cookie(
        API_SESSION_COOKIE,
        path="/api/v1",
        secure=True,
        httponly=True,
        samesite="none",
    )
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@app.get("/api/v1/collections", response_model=list[CollectionRead])
def list_collections() -> list[CollectionRead]:
    with connect() as connection:
        rows = connection.execute("SELECT id, name, created_at FROM collections ORDER BY name COLLATE NOCASE").fetchall()
        memberships = connection.execute("SELECT collection_id, project_id FROM collection_projects").fetchall()
    project_ids: dict[str, list[str]] = {}
    for row in memberships:
        project_ids.setdefault(row["collection_id"], []).append(row["project_id"])
    return [CollectionRead(id=row["id"], name=row["name"], created_at=row["created_at"], project_ids=project_ids.get(row["id"], [])) for row in rows]


@app.post("/api/v1/collections", response_model=CollectionRead, status_code=status.HTTP_201_CREATED)
def create_collection(payload: CollectionCreate) -> CollectionRead:
    collection_id = str(uuid4())
    created_at = now_iso()
    with connect() as connection:
        try:
            connection.execute("INSERT INTO collections (id, name, created_at) VALUES (?, ?, ?)", (collection_id, payload.name, created_at))
        except sqlite3.IntegrityError as error:
            raise HTTPException(status_code=409, detail="A collection with this name already exists.") from error
    return CollectionRead(id=collection_id, name=payload.name, created_at=created_at, project_ids=[])


@app.patch("/api/v1/collections/{collection_id}", response_model=CollectionRead)
def rename_collection(collection_id: str, payload: CollectionCreate) -> CollectionRead:
    with connect() as connection:
        row = connection.execute("SELECT id, created_at FROM collections WHERE id = ?", (collection_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Collection not found.")
        try:
            connection.execute("UPDATE collections SET name = ? WHERE id = ?", (payload.name, collection_id))
        except sqlite3.IntegrityError as error:
            raise HTTPException(status_code=409, detail="A collection with this name already exists.") from error
        project_rows = connection.execute("SELECT project_id FROM collection_projects WHERE collection_id = ? ORDER BY project_id", (collection_id,)).fetchall()
    return CollectionRead(id=collection_id, name=payload.name, created_at=row["created_at"], project_ids=[item["project_id"] for item in project_rows])


@app.delete("/api/v1/collections/{collection_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_collection(collection_id: str) -> Response:
    with connect() as connection:
        result = connection.execute("DELETE FROM collections WHERE id = ?", (collection_id,))
        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="Collection not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.post("/api/v1/collections/{collection_id}/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def add_project_to_collection(collection_id: str, project_id: str) -> Response:
    with connect() as connection:
        if not connection.execute("SELECT 1 FROM collections WHERE id = ?", (collection_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Collection not found.")
        if not connection.execute("SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Project not found.")
        connection.execute("INSERT OR IGNORE INTO collection_projects (collection_id, project_id, created_at) VALUES (?, ?, ?)", (collection_id, project_id, now_iso()))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.delete("/api/v1/collections/{collection_id}/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_project_from_collection(collection_id: str, project_id: str) -> Response:
    with connect() as connection:
        if not connection.execute("SELECT 1 FROM collections WHERE id = ?", (collection_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Collection not found.")
        connection.execute("DELETE FROM collection_projects WHERE collection_id = ? AND project_id = ?", (collection_id, project_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)

@app.get("/api/v1/projects", response_model=list[ProjectRead])
def list_projects() -> list[ProjectRead]:
    with connect() as connection:
        rows = connection.execute(
            "SELECT id, name, created_at, updated_at, is_favorite, is_archived, tags_json FROM projects ORDER BY is_favorite DESC, updated_at DESC"
        ).fetchall()
    return [
        ProjectRead(**{
            **dict(row),
            "is_favorite": bool(row["is_favorite"]),
            "is_archived": bool(row["is_archived"]),
            "tags": json.loads(row["tags_json"]),
        })
        for row in rows
    ]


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
def rename_project(project_id: str, payload: ProjectUpdate) -> ProjectRead:
    if payload.name is None and payload.is_favorite is None and payload.is_archived is None and payload.tags is None:
        raise HTTPException(status_code=422, detail="Provide a project name, favorite state, or tags to update.")
    updated = now_iso()
    with connect() as connection:
        row = connection.execute(
            "SELECT id, name, created_at, is_favorite, is_archived, tags_json FROM projects WHERE id = ?",
            (project_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Project not found")
        name = payload.name if payload.name is not None else row["name"]
        is_favorite = payload.is_favorite if payload.is_favorite is not None else bool(row["is_favorite"])
        is_archived = payload.is_archived if payload.is_archived is not None else bool(row["is_archived"])
        tags = payload.tags if payload.tags is not None else json.loads(row["tags_json"])
        connection.execute(
            "UPDATE projects SET name = ?, is_favorite = ?, is_archived = ?, tags_json = ?, updated_at = ? WHERE id = ?",
            (name, int(is_favorite), int(is_archived), json.dumps(tags, ensure_ascii=False), updated, project_id),
        )
        result = connection.execute(
            "SELECT id, name, created_at, updated_at, is_favorite, is_archived, tags_json FROM projects WHERE id = ?",
            (project_id,),
        ).fetchone()
    return ProjectRead(
        id=result["id"],
        name=result["name"],
        created_at=result["created_at"],
        updated_at=result["updated_at"],
        is_favorite=bool(result["is_favorite"]),
        is_archived=bool(result["is_archived"]),
        tags=json.loads(result["tags_json"]),
    )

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
                   duration_seconds, width, height, video_codec, audio_codec,
                   timeline_alignment_json, imported_at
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
                    duration_seconds, width, height, video_codec, audio_codec,
                    timeline_alignment_json, imported_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    json.dumps(saved["timeline_alignment"], separators=(",", ":"))
                    if isinstance(saved.get("timeline_alignment"), dict) else None,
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
        timeline_alignment=(
            MediaTimelineAlignmentRead.model_validate(saved["timeline_alignment"])
            if isinstance(saved.get("timeline_alignment"), dict) else None
        ),
    )






def transcript_from_row(row) -> TranscriptRead:
    import json

    segments = json.loads(row["segments_json"])
    metadata_raw = row["asr_metadata_json"] if "asr_metadata_json" in row.keys() else None
    asr_provenance = None
    if metadata_raw:
        try:
            envelope = validate_asr_metadata(json.loads(metadata_raw))
            if len(envelope["segments"]) != len(segments):
                raise ASRMetadataError("ASR metadata segment count does not match the transcript.")
        except (TypeError, ValueError, json.JSONDecodeError) as error:
            raise HTTPException(status_code=409, detail="Stored ASR metadata is invalid.") from error
        asr_provenance = {key: value for key, value in envelope.items() if key != "segments"}
        for index, segment in enumerate(segments):
            evidence = envelope["segments"][index]
            source_digest = hashlib.sha256(str(segment.get("text", "")).encode("utf-8")).hexdigest()
            matches_source = source_digest == evidence["source_text_sha256"]
            evidence_read = {**evidence, "text_matches_source": matches_source}
            if matches_source:
                word_metadata = {word["index"]: word for word in evidence["word_evidence"]}
                for word_index, word in enumerate(segment.get("words", [])):
                    item = word_metadata.get(word_index)
                    if item and "probability" in item:
                        word["probability"] = item["probability"]
            else:
                # Word timestamps and decoder evidence refer to the source text, not
                # a manually edited replacement. Keep the source evidence available
                # in the metadata contract but do not present stale words as current.
                segment["words"] = []
            segment["asr_metadata"] = evidence_read

    return TranscriptRead(
        id=row["id"],
        media_id=row["media_id"],
        language=row["language"],
        language_probability=row["language_probability"],
        model_name=row["model_name"],
        segments=segments,
        created_at=row["created_at"],
        timeline_alignment=(
            MediaTimelineAlignmentRead.model_validate(json.loads(row["timeline_alignment_json"]))
            if row["timeline_alignment_json"] else None
        ),
        asr_provenance=asr_provenance,
    )


def _editable_asr_envelope(raw: str | None, segment_count: int) -> dict | None:
    if not raw:
        return None
    try:
        envelope = validate_asr_metadata(json.loads(raw))
        if len(envelope["segments"]) != segment_count:
            raise ASRMetadataError("ASR metadata segment count does not match the transcript.")
        return envelope
    except (TypeError, ValueError, json.JSONDecodeError) as error:
        raise HTTPException(status_code=409, detail="Stored ASR metadata is invalid.") from error


def _preserve_source_words(envelope: dict | None, index: int, segment: dict) -> None:
    if envelope is None:
        return
    evidence = envelope["segments"][index]
    text_digest = hashlib.sha256(str(segment.get("text", "")).encode("utf-8")).hexdigest()
    if text_digest == evidence["source_text_sha256"] and segment.get("words") and "source_words" not in evidence:
        evidence["source_words"] = [
            {key: word[key] for key in ("start", "end", "text") if key in word}
            for word in segment["words"]
        ]


def transcript_response(connection, row) -> TranscriptRead:
    values = dict(row)
    if not values.get("timeline_alignment_json"):
        alignment = _ensure_media_timeline_alignment(connection, values["media_id"])
        if alignment:
            values["timeline_alignment_json"] = alignment.model_dump_json()
    return transcript_from_row(values)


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

    background_tasks.add_task(run_ai_task, run_transcription_task, task_id)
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



@app.post(
    "/api/v1/projects/{project_id}/media/{media_id}/audio-analysis",
    response_model=TaskRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_audio_analysis(
    project_id: str,
    media_id: str,
    payload: AudioAnalysisCreate,
    background_tasks: BackgroundTasks,
) -> TaskRead:
    import hashlib

    timestamp = now_iso()
    with connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        media = connection.execute(
            "SELECT id, project_id, stored_path, duration_seconds, audio_codec, sha256 FROM media WHERE id=? AND project_id=?",
            (media_id, project_id),
        ).fetchone()
        if not media:
            raise HTTPException(status_code=404, detail="Media not found in this project.")
        if media["audio_codec"] is None:
            raise HTTPException(status_code=422, detail="The selected media has no audio stream to analyze.")
        cache_key = hashlib.sha256(
            f"{media['id']}:{media['sha256']}:{ANALYZER_VERSION}:{payload.threshold_dbfs.hex()}:{payload.min_silence_seconds.hex()}:{payload.window_seconds.hex()}".encode("utf-8")
        ).hexdigest()
        active = connection.execute(
            """
            SELECT id, kind, project_id, media_id, status, progress, message,
                   error_message, result_id, created_at, updated_at
            FROM tasks WHERE kind='audio_analysis' AND media_id=? AND result_id=?
                AND status IN ('queued','running','cancel_requested')
            ORDER BY created_at DESC LIMIT 1
            """,
            (media_id, cache_key),
        ).fetchone()
        if active:
            return TaskRead(**dict(active))
        cached = connection.execute(
            "SELECT 1 FROM audio_analysis_cache WHERE cache_key=?",
            (cache_key,),
        ).fetchone()
        task_id = str(uuid4())
        connection.execute(
            """
            INSERT INTO tasks (
                id, kind, project_id, media_id, status, progress, message,
                error_message, result_id, created_at, updated_at
            ) VALUES (?, 'audio_analysis', ?, ?, ?, ?, ?, NULL, ?, ?, ?)
            """,
            (
                task_id, project_id, media_id, "completed" if cached else "queued",
                100 if cached else 0,
                "Resultado reutilizado do cache local." if cached else "Aguardando análise local de áudio.",
                cache_key, timestamp, timestamp,
            ),
        )
        if not cached:
            connection.execute(
                "INSERT INTO audio_analysis_jobs(task_id, cache_key, threshold_dbfs, min_silence_seconds, window_seconds) VALUES (?, ?, ?, ?, ?)",
                (task_id, cache_key, payload.threshold_dbfs, payload.min_silence_seconds, payload.window_seconds),
            )

    if not cached:
        background_tasks.add_task(run_ai_task, run_audio_analysis_task, task_id)
    return TaskRead(
        id=task_id, kind="audio_analysis", project_id=project_id, media_id=media_id,
        status="completed" if cached else "queued", progress=100 if cached else 0,
        message="Resultado reutilizado do cache local." if cached else "Aguardando análise local de áudio.",
        error_message=None, result_id=cache_key, created_at=timestamp, updated_at=timestamp,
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
        if row["kind"] not in ("transcription", "highlight_analysis", "audio_analysis", "visual_analysis"):
            raise HTTPException(status_code=409, detail="This task type cannot be cancelled.")
        if row["status"] in ("queued", "running"):
            next_status = "cancelled" if row["status"] == "queued" else "cancel_requested"
            task_label = {"highlight_analysis": "Analysis", "audio_analysis": "Audio analysis", "visual_analysis": "Visual analysis", "transcription": "Transcription"}[row["kind"]]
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



@app.get("/api/v1/tasks/{task_id}/audio-analysis", response_model=AudioAnalysisTaskRead)
def get_audio_analysis(task_id: str) -> AudioAnalysisTaskRead:
    with connect() as connection:
        task = connection.execute(
            """
            SELECT id, kind, project_id, media_id, status, progress, message,
                   error_message, result_id, created_at, updated_at
            FROM tasks WHERE id=?
            """,
            (task_id,),
        ).fetchone()
        if not task:
            raise HTTPException(status_code=404, detail="Task not found.")
        if task["kind"] != "audio_analysis":
            raise HTTPException(status_code=409, detail="This task does not contain audio analysis.")
        analysis = None
        if task["status"] == "completed":
            cached = connection.execute(
                "SELECT result_json FROM audio_analysis_cache WHERE cache_key=?",
                (task["result_id"],),
            ).fetchone()
            if not cached:
                raise HTTPException(status_code=410, detail="The local audio analysis result is no longer available.")
            result = json.loads(cached["result_json"])
            result["media_id"] = task["media_id"]
            result["cached"] = task["message"] == "Resultado reutilizado do cache local."
            analysis = AudioAnalysisRead(**result)
    return AudioAnalysisTaskRead(task=TaskRead(**dict(task)), analysis=analysis)


@app.post(
    "/api/v1/projects/{project_id}/media/{media_id}/visual-analysis",
    response_model=TaskRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_visual_analysis(
    project_id: str,
    media_id: str,
    payload: VisualAnalysisCreate,
    background_tasks: BackgroundTasks,
) -> TaskRead:
    timestamp = now_iso()
    with connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        media = connection.execute(
            "SELECT id, sha256 FROM media WHERE id=? AND project_id=?",
            (media_id, project_id),
        ).fetchone()
        if not media:
            raise HTTPException(status_code=404, detail="Media not found in this project.")
        cache_key = hashlib.sha256(
            f"{media['id']}:{media['sha256']}:{VISUAL_ANALYZER_VERSION}:{payload.sensitivity:.3f}:{payload.minimum_event_gap_seconds:.3f}".encode("utf-8")
        ).hexdigest()
        active = connection.execute(
            """SELECT id, kind, project_id, media_id, status, progress, message,
                      error_message, result_id, created_at, updated_at
               FROM tasks WHERE kind='visual_analysis' AND media_id=? AND result_id=?
                 AND status IN ('queued','running','cancel_requested')
               ORDER BY created_at DESC LIMIT 1""",
            (media_id, cache_key),
        ).fetchone()
        if active:
            return TaskRead(**dict(active))
        cached = connection.execute("SELECT 1 FROM visual_analysis_cache WHERE cache_key=?", (cache_key,)).fetchone()
        task_id = str(uuid4())
        connection.execute(
            """INSERT INTO tasks (
                   id, kind, project_id, media_id, status, progress, message,
                   error_message, result_id, created_at, updated_at
               ) VALUES (?, 'visual_analysis', ?, ?, ?, ?, ?, NULL, ?, ?, ?)""",
            (task_id, project_id, media_id, "completed" if cached else "queued",
             100 if cached else 0,
             "Resultado reutilizado do cache local." if cached else "Aguardando análise visual local.",
             cache_key, timestamp, timestamp),
        )
        if not cached:
            connection.execute(
                "INSERT INTO visual_analysis_jobs(task_id, cache_key, sensitivity, minimum_event_gap_seconds) VALUES (?, ?, ?, ?)",
                (task_id, cache_key, payload.sensitivity, payload.minimum_event_gap_seconds),
            )
    if not cached:
        background_tasks.add_task(run_ai_task, run_visual_analysis_task, task_id)
    return TaskRead(
        id=task_id, kind="visual_analysis", project_id=project_id, media_id=media_id,
        status="completed" if cached else "queued", progress=100 if cached else 0,
        message="Resultado reutilizado do cache local." if cached else "Aguardando análise visual local.",
        error_message=None, result_id=cache_key, created_at=timestamp, updated_at=timestamp,
    )


@app.get("/api/v1/tasks/{task_id}/visual-analysis", response_model=VisualAnalysisTaskRead)
def get_visual_analysis(task_id: str) -> VisualAnalysisTaskRead:
    with connect() as connection:
        task = connection.execute(
            """SELECT id, kind, project_id, media_id, status, progress, message,
                      error_message, result_id, created_at, updated_at
               FROM tasks WHERE id=?""",
            (task_id,),
        ).fetchone()
        if not task:
            raise HTTPException(status_code=404, detail="Task not found.")
        if task["kind"] != "visual_analysis":
            raise HTTPException(status_code=409, detail="This task does not contain visual analysis.")
        analysis = None
        if task["status"] == "completed":
            cached = connection.execute("SELECT result_json FROM visual_analysis_cache WHERE cache_key=?", (task["result_id"],)).fetchone()
            if not cached:
                raise HTTPException(status_code=410, detail="The local visual analysis result is no longer available.")
            result = json.loads(cached["result_json"])
            result["media_id"] = task["media_id"]
            result["cached"] = task["message"] == "Resultado reutilizado do cache local."
            analysis = VisualAnalysisRead(**result)
    return VisualAnalysisTaskRead(task=TaskRead(**dict(task)), analysis=analysis)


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
                   t.model_name, t.segments_json, t.asr_metadata_json,
                   t.created_at, m.timeline_alignment_json
            FROM transcriptions AS t
            JOIN media AS m ON m.id = t.media_id
            WHERE m.project_id = ?
            ORDER BY t.created_at DESC
            """,
            (project_id,),
        ).fetchall()
        responses = [transcript_response(connection, row) for row in rows]
    return responses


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


def semantic_job_from_row(row) -> SemanticSearchJobRead:
    results = json.loads(row["results_json"]) if row["results_json"] else []
    return SemanticSearchJobRead(
        id=row["id"],
        status=row["status"],
        progress=row["progress"],
        error_message=row["error_message"],
        results=results,
    )


@app.post(
    "/api/v1/search/semantic",
    response_model=SemanticSearchJobRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_semantic_search(
    payload: SemanticSearchCreate,
    background_tasks: BackgroundTasks,
) -> SemanticSearchJobRead:
    job_id = str(uuid4())
    timestamp = now_iso()
    with connect() as connection:
        connection.execute(
            """
            INSERT INTO semantic_search_jobs (
                id, query, limit_count, status, progress, results_json,
                error_message, created_at, updated_at
            ) VALUES (?, ?, ?, 'queued', 0, NULL, NULL, ?, ?)
            """,
            (job_id, payload.query, payload.limit, timestamp, timestamp),
        )
    background_tasks.add_task(run_ai_task, run_local_semantic_search, job_id)
    return SemanticSearchJobRead(
        id=job_id, status="queued", progress=0, error_message=None, results=[]
    )


@app.get("/api/v1/search/semantic/{job_id}", response_model=SemanticSearchJobRead)
def get_semantic_search(job_id: str) -> SemanticSearchJobRead:
    with connect() as connection:
        row = connection.execute(
            "SELECT id, status, progress, results_json, error_message FROM semantic_search_jobs WHERE id = ?",
            (job_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Semantic search job not found.")
    return semantic_job_from_row(row)


@app.post("/api/v1/search/semantic/{job_id}/cancel", response_model=SemanticSearchJobRead)
def cancel_semantic_search(job_id: str) -> SemanticSearchJobRead:
    with connect() as connection:
        row = connection.execute(
            "SELECT id, status, progress, results_json, error_message FROM semantic_search_jobs WHERE id = ?",
            (job_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Semantic search job not found.")
        if row["status"] == "queued":
            connection.execute(
                "UPDATE semantic_search_jobs SET status = 'cancelled', updated_at = ? WHERE id = ?",
                (now_iso(), job_id),
            )
        elif row["status"] == "running":
            connection.execute(
                "UPDATE semantic_search_jobs SET status = 'cancel_requested', updated_at = ? WHERE id = ?",
                (now_iso(), job_id),
            )
        row = connection.execute(
            "SELECT id, status, progress, results_json, error_message FROM semantic_search_jobs WHERE id = ?",
            (job_id,),
        ).fetchone()
    return semantic_job_from_row(row)


@app.get("/api/v1/transcriptions/{transcription_id}", response_model=TranscriptRead)
def get_transcription(transcription_id: str) -> TranscriptRead:
    with connect() as connection:
        row = connection.execute(
            """
            SELECT t.id, t.media_id, t.language, t.language_probability,
                   t.model_name, t.segments_json, t.asr_metadata_json,
                   t.created_at, m.timeline_alignment_json
            FROM transcriptions AS t JOIN media AS m ON m.id=t.media_id WHERE t.id = ?
            """,
            (transcription_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Transcription not found")
    with connect() as connection:
        return transcript_response(connection, row)




@app.get(
    "/api/v1/transcriptions/{transcription_id}/highlights",
    response_model=LocalHighlightsRead,
)
def get_local_highlights(
    transcription_id: str,
    ranker: Literal["deterministic", "legacy"] = Query(default="deterministic"),
) -> LocalHighlightsRead:
    import hashlib

    with connect() as connection:
        transcript = connection.execute(
            """SELECT t.media_id, t.segments_json, m.timeline_alignment_json, m.duration_seconds
               FROM transcriptions AS t JOIN media AS m ON m.id=t.media_id WHERE t.id=?""",
            (transcription_id,),
        ).fetchone()
        if not transcript:
            raise HTTPException(status_code=404, detail="Transcription not found")
        alignment = _validated_timeline_alignment(transcript["timeline_alignment_json"])
        if alignment is None:
            alignment = _ensure_media_timeline_alignment(connection, transcript["media_id"])
        fingerprint = hashlib.sha256(transcript["segments_json"].encode("utf-8")).hexdigest()
        engine_version = (
            DETERMINISTIC_RANKER_VERSION if ranker == "deterministic" else local_ai.ENGINE_VERSION
        )
        row = connection.execute(
            """
            SELECT model_name, engine_version, results_json, created_at
            FROM local_highlight_cache
            WHERE transcription_id=? AND transcript_fingerprint=? AND engine_version=?
            ORDER BY created_at DESC LIMIT 1
            """,
            (transcription_id, fingerprint, engine_version),
        ).fetchone()
        # Old projects may only contain legacy cache entries. Keep them readable,
        # and explicitly label the actual ranker in the response.
        if not row and ranker == "deterministic":
            row = connection.execute(
                """
                SELECT model_name, engine_version, results_json, created_at
                FROM local_highlight_cache
                WHERE transcription_id=? AND transcript_fingerprint=?
                ORDER BY created_at DESC LIMIT 1
                """,
                (transcription_id, fingerprint),
            ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="No local contextual analysis is saved for this transcript.")
    cached_highlights = json.loads(row["results_json"])
    offset = alignment.transcript_offset_seconds if alignment else None
    timestamp_basis = "transcript_local_seconds"
    timeline = None
    duration = None
    if offset is not None:
        try:
            offset = float(offset)
        except (TypeError, ValueError, OverflowError) as error:
            raise HTTPException(status_code=409, detail="Transcript-to-player alignment is invalid.") from error
        if not math.isfinite(offset):
            raise HTTPException(status_code=409, detail="Transcript-to-player alignment is invalid.")
        duration = _validated_media_duration(transcript["duration_seconds"])
        timeline = TimelineAlignment(transcript_offset_seconds=offset)
        timestamp_basis = "player_presentation_seconds"

    highlights = []
    for cached in cached_highlights:
        try:
            start = float(cached["start_seconds"])
            end = float(cached["end_seconds"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(start) or not math.isfinite(end) or end <= start:
            continue
        if timeline is not None and duration is not None:
            start = max(0.0, timeline.to_media_time(start, "transcript"))
            end = min(duration, timeline.to_media_time(end, "transcript"))
            if not math.isfinite(start) or not math.isfinite(end) or end <= start:
                continue
            start = min(duration, round(start, 3))
            end = min(duration, round(end, 3))
            if end <= start:
                continue
        item = dict(cached)
        item["start_seconds"] = start
        item["end_seconds"] = end
        duplicate = item.get("duplicate_of_start_seconds")
        if duplicate is not None and timeline is not None and duration is not None:
            try:
                duplicate_time = timeline.to_media_time(float(duplicate), "transcript")
            except (TypeError, ValueError, OverflowError):
                item["duplicate_of_start_seconds"] = None
            else:
                if math.isfinite(duplicate_time):
                    duplicate_time = min(duration, max(0.0, duplicate_time))
                    item["duplicate_of_start_seconds"] = min(duration, round(duplicate_time, 3))
                else:
                    item["duplicate_of_start_seconds"] = None
        elif duplicate is not None:
            try:
                duplicate_time = float(duplicate)
                item["duplicate_of_start_seconds"] = duplicate_time if math.isfinite(duplicate_time) else None
            except (TypeError, ValueError, OverflowError):
                item["duplicate_of_start_seconds"] = None
        highlights.append(item)

    resolved_ranker = (
        "deterministic"
        if row["engine_version"] == DETERMINISTIC_RANKER_VERSION
        else "legacy"
    )
    return LocalHighlightsRead(
        transcription_id=transcription_id,
        model_name=row["model_name"],
        ranker=resolved_ranker,
        transcript_fingerprint=fingerprint,
        generated_at=row["created_at"],
        cached=True,
        timestamp_basis=timestamp_basis,
        timeline_alignment=alignment,
        highlights=highlights,
    )



@app.post(
    "/api/v1/transcriptions/{transcription_id}/highlights",
    response_model=TaskRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_local_highlight_analysis(
    transcription_id: str,
    background_tasks: BackgroundTasks,
    ranker: Literal["deterministic", "legacy"] = Query(default="deterministic"),
) -> TaskRead:
    import hashlib

    engine_version = (
        DETERMINISTIC_RANKER_VERSION if ranker == "deterministic" else local_ai.ENGINE_VERSION
    )
    if ranker == "deterministic":
        model = local_ai.LocalModel(DETERMINISTIC_RANKER_VERSION, DETERMINISTIC_RANKER_VERSION)
    else:
        # Validate stored timing metadata before contacting the optional model
        # service; corrupt project metadata must produce a stable 409, not a
        # model-dependent response or an uncaught conversion error.
        with connect() as connection:
            preflight = connection.execute(
                """SELECT t.media_id, m.duration_seconds, m.timeline_alignment_json
                   FROM transcriptions AS t JOIN media AS m ON m.id=t.media_id
                   WHERE t.id=?""",
                (transcription_id,),
            ).fetchone()
            if not preflight:
                raise HTTPException(status_code=404, detail="Transcription not found")
            preflight_alignment = _validated_timeline_alignment(preflight["timeline_alignment_json"])
            if preflight_alignment is None:
                preflight_alignment = _ensure_media_timeline_alignment(
                    connection, preflight["media_id"]
                )
            if preflight_alignment is None or preflight_alignment.transcript_offset_seconds is None:
                raise HTTPException(
                    status_code=409,
                    detail="Transcript-to-player alignment is unknown. Reinspect or reimport this media before generating clips.",
                )
            _validated_media_duration(preflight["duration_seconds"])
            try:
                preflight_offset = float(preflight_alignment.transcript_offset_seconds)
            except (TypeError, ValueError, OverflowError) as error:
                raise HTTPException(status_code=409, detail="Transcript-to-player alignment is invalid.") from error
            if not math.isfinite(preflight_offset):
                raise HTTPException(status_code=409, detail="Transcript-to-player alignment is invalid.")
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
            SELECT t.id, t.media_id, t.segments_json, m.project_id,
                   m.duration_seconds, m.timeline_alignment_json
            FROM transcriptions AS t
            JOIN media AS m ON m.id=t.media_id
            WHERE t.id=?
            """,
            (transcription_id,),
        ).fetchone()
        if not transcript:
            raise HTTPException(status_code=404, detail="Transcription not found")
        alignment = _validated_timeline_alignment(transcript["timeline_alignment_json"])
        if alignment is None:
            alignment = _ensure_media_timeline_alignment(connection, transcript["media_id"])
        if alignment is None or alignment.transcript_offset_seconds is None:
            raise HTTPException(
                status_code=409,
                detail="Transcript-to-player alignment is unknown. Reinspect or reimport this media before generating clips.",
            )
        duration_seconds = _validated_media_duration(transcript["duration_seconds"])
        offset = alignment.transcript_offset_seconds
        try:
            offset = float(offset)
        except (TypeError, ValueError, OverflowError) as error:
            raise HTTPException(status_code=409, detail="Transcript-to-player alignment is invalid.") from error
        if not math.isfinite(offset):
            raise HTTPException(status_code=409, detail="Transcript-to-player alignment is invalid.")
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
            (transcription_id, fingerprint, model.digest, engine_version),
        ).fetchone()
        active = connection.execute(
            """
            SELECT t.id, t.kind, t.project_id, t.media_id, t.status, t.progress,
                   t.message, t.error_message, t.result_id, t.created_at, t.updated_at
            FROM tasks AS t
            JOIN local_highlight_jobs AS j ON j.task_id=t.id
            WHERE j.transcription_id=? AND j.model_name=? AND j.model_digest=?
              AND t.status IN ('queued','running','cancel_requested')
            ORDER BY t.created_at DESC LIMIT 1
            """,
            (transcription_id, model.name, model.digest),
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
                "Análise determinística local já está em cache." if cached else "Aguardando o ranker local.",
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
        background_tasks.add_task(run_ai_task, run_local_highlight_task, task_id)
    return TaskRead(**dict(task))



@app.get(
    "/api/v1/transcriptions/{transcription_id}/metadata",
    response_model=ClipMetadataRead,
)
def get_clip_metadata(
    transcription_id: str,
    start_seconds: float = Query(ge=0),
    end_seconds: float = Query(gt=0),
    style: Literal["balanced", "curiosity", "educational", "playful"] = "balanced",
) -> ClipMetadataRead:
    if not math.isfinite(start_seconds) or not math.isfinite(end_seconds) or end_seconds <= start_seconds:
        raise HTTPException(status_code=422, detail="The metadata interval must have a finite positive duration.")
    start_seconds = round(start_seconds, 3)
    end_seconds = round(end_seconds, 3)
    with connect() as connection:
        transcript = connection.execute(
            """SELECT t.media_id, t.segments_json, m.timeline_alignment_json
               FROM transcriptions AS t JOIN media AS m ON m.id=t.media_id WHERE t.id=?""",
            (transcription_id,),
        ).fetchone()
        if not transcript:
            raise HTTPException(status_code=404, detail="Transcription not found")
        fingerprint = hashlib.sha256(transcript["segments_json"].encode("utf-8")).hexdigest()
        row = connection.execute(
            """
            SELECT model_name, result_json, created_at
            FROM local_clip_metadata_cache
            WHERE transcription_id=? AND transcript_fingerprint=?
                AND start_seconds=? AND end_seconds=? AND style=? AND engine_version=?
            ORDER BY created_at DESC LIMIT 1
            """,
            (transcription_id, fingerprint, start_seconds, end_seconds, style, local_ai.METADATA_ENGINE_VERSION),
        ).fetchone()
        alignment = _validated_timeline_alignment(transcript["timeline_alignment_json"])
        if alignment is None:
            alignment = _ensure_media_timeline_alignment(connection, transcript["media_id"])
    if not row:
        raise HTTPException(status_code=404, detail="No local metadata proposal is saved for this interval.")
    return ClipMetadataRead(
        transcription_id=transcription_id,
        start_seconds=start_seconds,
        end_seconds=end_seconds,
        style=style,
        model_name=row["model_name"],
        transcript_fingerprint=fingerprint,
        generated_at=row["created_at"],
        cached=True,
        timeline_alignment=alignment,
        **json.loads(row["result_json"]),
    )


@app.post(
    "/api/v1/transcriptions/{transcription_id}/metadata",
    response_model=TaskRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_clip_metadata_generation(
    transcription_id: str,
    payload: ClipMetadataCreate,
    background_tasks: BackgroundTasks,
) -> TaskRead:
    try:
        model = local_ai.resolve_model()
    except local_ai.LocalAIError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error

    if payload.end_seconds - payload.start_seconds > local_ai.MAX_CLIP_SECONDS:
        raise HTTPException(status_code=422, detail=f"The selected interval cannot exceed {local_ai.MAX_CLIP_SECONDS} seconds.")
    start_seconds = round(payload.start_seconds, 3)
    end_seconds = round(payload.end_seconds, 3)
    task_id = str(uuid4())
    created_at = now_iso()
    with connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        transcript = connection.execute(
            """
            SELECT t.id, t.media_id, t.segments_json, m.project_id, m.timeline_alignment_json
            FROM transcriptions AS t
            JOIN media AS m ON m.id=t.media_id
            WHERE t.id=?
            """,
            (transcription_id,),
        ).fetchone()
        if not transcript:
            raise HTTPException(status_code=404, detail="Transcription not found")
        try:
            alignment = (
                MediaTimelineAlignmentRead.model_validate(json.loads(transcript["timeline_alignment_json"]))
                if transcript["timeline_alignment_json"] else None
            )
        except (TypeError, ValueError, json.JSONDecodeError):
            alignment = None
        transcript_offset = alignment.transcript_offset_seconds if alignment else None
        if transcript_offset is None:
            raise HTTPException(
                status_code=409,
                detail="Transcript-to-player alignment is unknown; local metadata cannot select a matching interval safely.",
            )
        segments = json.loads(transcript["segments_json"])
        local_start_seconds = start_seconds - transcript_offset
        local_end_seconds = end_seconds - transcript_offset
        selected = [
            segment for segment in segments
            if float(segment.get("end", 0)) > local_start_seconds
            and float(segment.get("start", 0)) < local_end_seconds
        ]
        if not selected:
            raise HTTPException(status_code=422, detail="The interval does not overlap any transcript text.")
        if len(selected) > 500 or sum(len(str(item.get("text", ""))) for item in selected) > 12000:
            raise HTTPException(status_code=422, detail="Select a shorter interval with at most 500 transcript segments and 12,000 characters.")
        fingerprint = hashlib.sha256(transcript["segments_json"].encode("utf-8")).hexdigest()
        cached = connection.execute(
            """
            SELECT 1 FROM local_clip_metadata_cache
            WHERE transcription_id=? AND transcript_fingerprint=? AND model_digest=?
                AND engine_version=? AND start_seconds=? AND end_seconds=? AND style=?
            """,
            (
                transcription_id, fingerprint, model.digest, local_ai.METADATA_ENGINE_VERSION,
                start_seconds, end_seconds, payload.style,
            ),
        ).fetchone()
        active = connection.execute(
            """
            SELECT t.id, t.kind, t.project_id, t.media_id, t.status, t.progress, t.message,
                   t.error_message, t.result_id, t.created_at, t.updated_at
            FROM tasks AS t
            JOIN local_clip_metadata_jobs AS j ON j.task_id=t.id
            WHERE j.transcription_id=? AND j.start_seconds=? AND j.end_seconds=? AND j.style=?
                AND j.transcript_fingerprint=? AND j.model_digest=? AND t.status IN ('queued','running','cancel_requested')
            ORDER BY t.created_at DESC LIMIT 1
            """,
            (transcription_id, start_seconds, end_seconds, payload.style, fingerprint, model.digest),
        ).fetchone()
        if active:
            return TaskRead(**dict(active))
        connection.execute(
            """
            INSERT INTO tasks (
                id, kind, project_id, media_id, status, progress, message,
                error_message, result_id, created_at, updated_at
            ) VALUES (?, 'metadata_generation', ?, ?, ?, ?, ?, NULL, ?, ?, ?)
            """,
            (
                task_id, transcript["project_id"], transcript["media_id"],
                "completed" if cached else "queued", 100 if cached else 0,
                "Metadados locais já estão em cache." if cached else "Aguardando o modelo local.",
                transcription_id if cached else None, created_at, created_at,
            ),
        )
        if not cached:
            connection.execute(
                """
                INSERT INTO local_clip_metadata_jobs (
                    task_id, transcription_id, transcript_fingerprint, model_name, model_digest,
                    start_seconds, end_seconds, style
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task_id, transcription_id, fingerprint, model.name, model.digest,
                    start_seconds, end_seconds, payload.style,
                ),
            )
        row = connection.execute(
            """
            SELECT id, kind, project_id, media_id, status, progress, message,
                   error_message, result_id, created_at, updated_at
            FROM tasks WHERE id=?
            """,
            (task_id,),
        ).fetchone()
    if not cached:
        background_tasks.add_task(run_ai_task, run_local_metadata_task, task_id)
    return TaskRead(**dict(row))



def _player_subtitle_interval(start_seconds: float, end_seconds: float, offset_seconds: float) -> tuple[float, float] | None:
    start = start_seconds + offset_seconds
    end = end_seconds + offset_seconds
    if end <= 0:
        return None
    start = max(0.0, start)
    if end <= start:
        return None
    return start, end


def subtitle_timestamp(seconds: float, separator: str) -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, millis = divmod(remainder, 1000)
    return f"{hours:02}:{minutes:02}:{whole_seconds:02}{separator}{millis:03}"


def _transcript_edit_response(connection, transcription_id: str) -> TranscriptRead:
    row = connection.execute(
        """SELECT t.id, t.media_id, t.language, t.language_probability,
                  t.model_name, t.segments_json, t.asr_metadata_json,
                  t.created_at, m.timeline_alignment_json
           FROM transcriptions AS t JOIN media AS m ON m.id=t.media_id WHERE t.id = ?""",
        (transcription_id,),
    ).fetchone()
    return transcript_response(connection, row)


def _move_transcript_segment_revision(
    transcription_id: str, segment_index: int, direction: int
) -> TranscriptRead:
    import json

    with connect() as connection:
        row = connection.execute(
            "SELECT segments_json, asr_metadata_json FROM transcriptions WHERE id = ?", (transcription_id,)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Transcription not found")
        segments = json.loads(row["segments_json"])
        asr_envelope = _editable_asr_envelope(row["asr_metadata_json"], len(segments))
        if segment_index < 0 or segment_index >= len(segments):
            raise HTTPException(status_code=404, detail="Transcript segment not found")
        state = connection.execute(
            """SELECT current_revision FROM transcript_segment_edit_state
               WHERE transcription_id = ? AND segment_index = ?""",
            (transcription_id, segment_index),
        ).fetchone()
        if not state:
            raise HTTPException(status_code=409, detail="No edit history is available for this segment")
        current = int(state["current_revision"])
        target = current + direction
        revision = connection.execute(
            """SELECT text FROM transcript_segment_edit_history
               WHERE transcription_id = ? AND segment_index = ? AND revision = ?""",
            (transcription_id, segment_index, target),
        ).fetchone()
        if not revision:
            action = "undo" if direction < 0 else "redo"
            raise HTTPException(status_code=409, detail=f"Nothing to {action} for this segment")
        segment = segments[segment_index]
        evidence = asr_envelope["segments"][segment_index] if asr_envelope else None
        target_digest = hashlib.sha256(str(revision["text"]).encode("utf-8")).hexdigest()
        if evidence and target_digest == evidence["source_text_sha256"]:
            segment["text"] = revision["text"]
            # Keep the legacy edit-history behavior: undo restores the source text
            # but does not re-enable word-timed editing or affect ranker inputs.
            # Original words and their evidence stay in the ASR envelope.
            segment["words"] = []
        else:
            _preserve_source_words(asr_envelope, segment_index, segment)
            segment["text"] = revision["text"]
            segment["words"] = []
        connection.execute(
            "UPDATE transcriptions SET segments_json = ?, asr_metadata_json = ? WHERE id = ?",
            (json.dumps(segments, ensure_ascii=False, separators=(",", ":")),
             json.dumps(asr_envelope, ensure_ascii=False, separators=(",", ":"), allow_nan=False) if asr_envelope else None,
             transcription_id),
        )
        connection.execute(
            """UPDATE transcript_segment_edit_state SET current_revision = ?
               WHERE transcription_id = ? AND segment_index = ?""",
            (target, transcription_id, segment_index),
        )
        connection.execute("DELETE FROM local_highlight_cache WHERE transcription_id = ?", (transcription_id,))
        return _transcript_edit_response(connection, transcription_id)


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
            "SELECT segments_json, asr_metadata_json FROM transcriptions WHERE id = ?", (transcription_id,)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Transcription not found")
        segments = json.loads(row["segments_json"])
        asr_envelope = _editable_asr_envelope(row["asr_metadata_json"], len(segments))
        if segment_index < 0 or segment_index >= len(segments):
            raise HTTPException(status_code=404, detail="Transcript segment not found")
        previous_text = str(segments[segment_index].get("text", ""))
        if previous_text != payload.text:
            state = connection.execute(
                """SELECT current_revision FROM transcript_segment_edit_state
                   WHERE transcription_id = ? AND segment_index = ?""",
                (transcription_id, segment_index),
            ).fetchone()
            if state:
                current = int(state["current_revision"])
            else:
                current = 0
                connection.execute(
                    """INSERT INTO transcript_segment_edit_history
                       (transcription_id, segment_index, revision, text, created_at)
                       VALUES (?, ?, 0, ?, ?)""",
                    (transcription_id, segment_index, previous_text, now_iso()),
                )
                connection.execute(
                    """INSERT INTO transcript_segment_edit_state
                       (transcription_id, segment_index, current_revision) VALUES (?, ?, 0)""",
                    (transcription_id, segment_index),
                )
            connection.execute(
                """DELETE FROM transcript_segment_edit_history
                   WHERE transcription_id = ? AND segment_index = ? AND revision > ?""",
                (transcription_id, segment_index, current),
            )
            next_revision = current + 1
            connection.execute(
                """INSERT INTO transcript_segment_edit_history
                   (transcription_id, segment_index, revision, text, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (transcription_id, segment_index, next_revision, payload.text, now_iso()),
            )
            connection.execute(
                """UPDATE transcript_segment_edit_state SET current_revision = ?
                   WHERE transcription_id = ? AND segment_index = ?""",
                (next_revision, transcription_id, segment_index),
            )
            _preserve_source_words(asr_envelope, segment_index, segments[segment_index])
            segments[segment_index]["text"] = payload.text
            segments[segment_index]["words"] = []
            connection.execute(
                "UPDATE transcriptions SET segments_json = ?, asr_metadata_json = ? WHERE id = ?",
                (json.dumps(segments, ensure_ascii=False, separators=(",", ":")),
                 json.dumps(asr_envelope, ensure_ascii=False, separators=(",", ":"), allow_nan=False) if asr_envelope else None,
                 transcription_id),
            )
            connection.execute("DELETE FROM local_highlight_cache WHERE transcription_id = ?", (transcription_id,))
        return _transcript_edit_response(connection, transcription_id)


@app.get(
    "/api/v1/transcriptions/{transcription_id}/edit-history",
    response_model=list[TranscriptSegmentHistoryRead],
)
def get_transcript_edit_history(transcription_id: str) -> list[TranscriptSegmentHistoryRead]:
    with connect() as connection:
        if not connection.execute("SELECT 1 FROM transcriptions WHERE id = ?", (transcription_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Transcription not found")
        states = connection.execute(
            """SELECT segment_index, current_revision FROM transcript_segment_edit_state
               WHERE transcription_id = ? ORDER BY segment_index""", (transcription_id,)
        ).fetchall()
        result = []
        for state in states:
            index, current = int(state["segment_index"]), int(state["current_revision"])
            rows = connection.execute(
                """SELECT revision, text, created_at FROM transcript_segment_edit_history
                   WHERE transcription_id = ? AND segment_index = ? ORDER BY revision""",
                (transcription_id, index),
            ).fetchall()
            result.append(TranscriptSegmentHistoryRead(
                transcription_id=transcription_id, segment_index=index,
                current_revision=current, can_undo=current > 0,
                can_redo=any(int(item["revision"]) > current for item in rows),
                revisions=[TranscriptSegmentRevisionRead(**dict(item)) for item in rows],
            ))
        return result


@app.post(
    "/api/v1/transcriptions/{transcription_id}/segments/{segment_index}/undo",
    response_model=TranscriptRead,
)
def undo_transcript_segment_edit(transcription_id: str, segment_index: int) -> TranscriptRead:
    return _move_transcript_segment_revision(transcription_id, segment_index, -1)


@app.post(
    "/api/v1/transcriptions/{transcription_id}/segments/{segment_index}/redo",
    response_model=TranscriptRead,
)
def redo_transcript_segment_edit(transcription_id: str, segment_index: int) -> TranscriptRead:
    return _move_transcript_segment_revision(transcription_id, segment_index, 1)


@app.get("/api/v1/transcriptions/{transcription_id}/subtitles")
def download_subtitles(
    transcription_id: str,
    format: Literal["srt", "vtt"] = "srt",
) -> Response:
    import json

    with connect() as connection:
        row = connection.execute(
            """
            SELECT t.media_id, t.segments_json, m.timeline_alignment_json
            FROM transcriptions AS t JOIN media AS m ON m.id=t.media_id
            WHERE t.id = ?
            """,
            (transcription_id,),
        ).fetchone()
        alignment = _ensure_media_timeline_alignment(connection, row["media_id"]) if row else None
    if not row:
        raise HTTPException(status_code=404, detail="Transcription not found")
    if alignment is None or alignment.transcript_offset_seconds is None:
        raise HTTPException(status_code=409, detail="Transcript timing cannot be aligned to the player timeline for this media.")

    segments = json.loads(row["segments_json"])
    blocks: list[str] = []
    for segment in segments:
        text = str(segment.get("text", "")).strip()
        if not text:
            continue
        interval = _player_subtitle_interval(
            float(segment["start"]), float(segment["end"]), alignment.transcript_offset_seconds
        )
        if interval is None:
            continue
        start, end = interval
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
            SELECT c.media_id, c.start_seconds, c.end_seconds, c.playback_speed, c.transition, c.transition_duration_seconds, c.segments_json AS clip_segments_json,
                   t.segments_json, m.timeline_alignment_json
            FROM clips AS c
            LEFT JOIN transcriptions AS t ON t.media_id = c.media_id
            JOIN media AS m ON m.id = c.media_id
            WHERE c.id = ?
            ORDER BY t.created_at DESC
            LIMIT 1
            """,
            (clip_id,),
        ).fetchone()
        alignment = _ensure_media_timeline_alignment(connection, clip["media_id"]) if clip else None
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    if clip["segments_json"] is None:
        raise HTTPException(status_code=404, detail="No transcript is available for this clip.")
    if alignment is None or alignment.transcript_offset_seconds is None:
        raise HTTPException(status_code=409, detail="Transcript timing cannot be aligned to the player timeline for this media.")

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
        range_start = float(montage_range["start_seconds"]) - alignment.transcript_offset_seconds
        range_end = float(montage_range["end_seconds"]) - alignment.transcript_offset_seconds
        for segment in source_segments:
            text = str(segment.get("text", "")).strip()
            if not text:
                continue
            start = max(range_start, float(segment["start"]))
            end = min(range_end, float(segment["end"]))
            if end <= start:
                continue
            output_start = output_offset + (start - range_start) / float(clip["playback_speed"])
            output_end = output_offset + (end - range_start) / float(clip["playback_speed"])
            separator = "," if format == "srt" else "."
            cue = (
                f"{subtitle_timestamp(output_start, separator)} --> "
                f"{subtitle_timestamp(output_end, separator)}\n{text}"
            )
            blocks.append((output_start, cue))
        if clip["transition"] == "crossfade" and montage_range is not montage_ranges[-1]:
            output_offset -= float(clip["transition_duration_seconds"]) / float(clip["playback_speed"])
        output_offset += (range_end - range_start) / float(clip["playback_speed"])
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
                   aspect_ratio, fit_mode, focal_x, focal_y, output_path, size_bytes, created_at, segments_json, playback_speed, quality_preset, transition, transition_duration_seconds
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
            duration_seconds=((sum(item["end_seconds"] - item["start_seconds"] for item in json.loads(row["segments_json"])) - (len(json.loads(row["segments_json"])) - 1) * row["transition_duration_seconds"] if row["transition"] == "crossfade" else sum(item["end_seconds"] - item["start_seconds"] for item in json.loads(row["segments_json"]))) if row["segments_json"] else row["end_seconds"] - row["start_seconds"]) / row["playback_speed"],
            playback_speed=row["playback_speed"],
            quality_preset=row["quality_preset"],
            transition=row["transition"],
            transition_duration_seconds=row["transition_duration_seconds"],
            aspect_ratio=row["aspect_ratio"],
            fit_mode=row["fit_mode"],
            focal_x=row["focal_x"],
            focal_y=row["focal_y"],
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
            "SELECT start_seconds, end_seconds, aspect_ratio, fit_mode, focal_x, focal_y, updated_at FROM clip_drafts WHERE media_id = ?",
            (media_id,),
        ).fetchone()
    if draft:
        return ClipDraftRead(
            media_id=media_id,
            start_seconds=draft["start_seconds"],
            end_seconds=draft["end_seconds"],
            aspect_ratio=draft["aspect_ratio"],
            fit_mode=draft["fit_mode"],
            focal_x=draft["focal_x"],
            focal_y=draft["focal_y"],
            saved=True,
            updated_at=draft["updated_at"],
        )
    return ClipDraftRead(
        media_id=media_id,
        start_seconds=0,
        end_seconds=min(float(media["duration_seconds"]), 30),
        aspect_ratio="original",
        fit_mode="fit",
        focal_x=0.5,
        focal_y=0.5,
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
            INSERT INTO clip_drafts (media_id, start_seconds, end_seconds, aspect_ratio, fit_mode, focal_x, focal_y, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(media_id) DO UPDATE SET
                start_seconds = excluded.start_seconds,
                end_seconds = excluded.end_seconds,
                aspect_ratio = excluded.aspect_ratio,
                fit_mode = excluded.fit_mode,
                focal_x = excluded.focal_x,
                focal_y = excluded.focal_y,
                updated_at = excluded.updated_at
            """,
            (media_id, payload.start_seconds, payload.end_seconds, payload.aspect_ratio, payload.fit_mode, payload.focal_x, payload.focal_y, updated_at),
        )
    return ClipDraftRead(
        media_id=media_id,
        start_seconds=payload.start_seconds,
        end_seconds=payload.end_seconds,
        aspect_ratio=payload.aspect_ratio,
        fit_mode=payload.fit_mode,
        focal_x=payload.focal_x,
        focal_y=payload.focal_y,
        saved=True,
        updated_at=updated_at,
    )


def create_ass_caption_file(
    media_id: str,
    ranges: list[dict[str, float]],
    directory: Path,
    highlight_words: bool = False,
    font_size: int = 62,
    position: str = "bottom",
    color: str = "#FFFFFF",
    highlight_color: str = "#FFFF00",
    transition: str = "cut",
    transition_duration_seconds: float = 0.0,
    play_res_x: int = 1920,
    play_res_y: int = 1080,
) -> Path:
    with connect() as connection:
        transcript = connection.execute(
            """
            SELECT t.segments_json, m.timeline_alignment_json
            FROM transcriptions AS t JOIN media AS m ON m.id=t.media_id
            WHERE t.media_id = ? ORDER BY t.created_at DESC LIMIT 1
            """,
            (media_id,),
        ).fetchone()
        alignment = _ensure_media_timeline_alignment(connection, media_id) if transcript else None
    if not transcript:
        raise HTTPException(status_code=422, detail="Transcribe this video before burning captions into the export.")
    if alignment is None or alignment.transcript_offset_seconds is None:
        raise HTTPException(status_code=409, detail="Transcript timing cannot be aligned to the player timeline for this media.")
    source_segments = json.loads(transcript["segments_json"])
    events: list[tuple[float, float, str]] = []
    offset = 0.0
    for item in ranges:
        range_start = float(item["start_seconds"]) - alignment.transcript_offset_seconds
        range_end = float(item["end_seconds"]) - alignment.transcript_offset_seconds
        for segment in source_segments:
            text = " ".join(str(segment.get("text", "")).split())
            if not text:
                continue
            start = max(range_start, float(segment["start"]))
            end = min(range_end, float(segment["end"]))
            if end <= start:
                continue
            escaped = text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")
            if highlight_words and isinstance(segment.get("words"), list) and segment["words"]:
                karaoke_words: list[str] = []
                can_use_karaoke = True
                for word in segment["words"]:
                    if not isinstance(word, dict):
                        can_use_karaoke = False
                        break
                    word_text = " ".join(str(word.get("text", "")).split())
                    if not word_text:
                        continue
                    raw_start_val = word.get("start")
                    raw_end_val = word.get("end")
                    if (
                        isinstance(raw_start_val, bool)
                        or isinstance(raw_end_val, bool)
                        or not isinstance(raw_start_val, (int, float))
                        or not isinstance(raw_end_val, (int, float))
                    ):
                        can_use_karaoke = False
                        break
                    raw_start = float(raw_start_val)
                    raw_end = float(raw_end_val)
                    if (
                        not math.isfinite(raw_start)
                        or not math.isfinite(raw_end)
                        or raw_end < raw_start
                    ):
                        can_use_karaoke = False
                        break
                    if raw_end > raw_start and (raw_end <= range_start or raw_start >= range_end):
                        continue
                    if raw_end == raw_start and (raw_start < range_start or raw_start > range_end):
                        continue
                    word_start = max(range_start, raw_start)
                    word_end = min(range_end, raw_end)
                    if word_end <= word_start:
                        # Zero-duration word inside the clip range cannot be highlighted
                        # individually without inventing timing; fall back to full segment text.
                        can_use_karaoke = False
                        break
                    duration_cs = max(1, int((word_end - word_start) * 100 + 0.5))
                    safe_word = word_text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")
                    karaoke_words.append(f"{{\\k{duration_cs}}}{safe_word}")
                if can_use_karaoke and karaoke_words:
                    escaped = " ".join(karaoke_words)
            events.append((offset + start - range_start, offset + end - range_start, escaped))
        if transition == "crossfade" and item is not ranges[-1]:
            offset -= transition_duration_seconds
        offset += range_end - range_start
    if not events:
        raise HTTPException(status_code=422, detail="The selected range contains no caption text.")

    def timestamp(seconds: float) -> str:
        total = max(0, int(seconds * 100 + 0.5))
        hours, remainder = divmod(total, 360000)
        minutes, remainder = divmod(remainder, 6000)
        whole_seconds, centiseconds = divmod(remainder, 100)
        return f"{hours}:{minutes:02}:{whole_seconds:02}.{centiseconds:02}"

    margin_h = max(24, round(play_res_x * 0.06))
    margin_v_edge = max(24, round(play_res_y * 0.065))
    alignments = {"top": (8, margin_v_edge), "center": (5, 0), "bottom": (2, margin_v_edge)}
    alignment, margin_v = alignments.get(position, alignments["bottom"])
    scaled_font_size = max(18, round(font_size * min(play_res_x, play_res_y) / 1080))
    scaled_outline = max(2, round(4 * min(play_res_x, play_res_y) / 1080))
    def ass_color(value: str) -> str:
        if len(value) != 7 or value[0] != "#" or any(char not in "0123456789abcdefABCDEF" for char in value[1:]):
            raise HTTPException(status_code=422, detail="Caption colors must use #RRGGBB format.")
        red, green, blue = value[1:3], value[3:5], value[5:7]
        return f"&H00{blue}{green}{red}"

    header = f"""[Script Info]
ScriptType: v4.00+
WrapStyle: 0
ScaledBorderAndShadow: yes
PlayResX: {play_res_x}
PlayResY: {play_res_y}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,{scaled_font_size},{ass_color(color)},{ass_color(highlight_color)},&H00000000,&H80000000,-1,0,1,{scaled_outline},1,{alignment},{margin_h},{margin_h},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"""
    lines = [header]
    for start, end, text in events:
        if end <= start:
            continue
        lines.append(f"Dialogue: 0,{timestamp(start)},{timestamp(end)},Default,,0,0,0,,{text}")
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f".captions-{uuid4()}.ass"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path

@app.post(
    "/api/v1/projects/{project_id}/media/{media_id}/clips",
    response_model=ClipRead,
    status_code=status.HTTP_201_CREATED,
)
def create_clip(project_id: str, media_id: str, payload: ClipCreate) -> ClipRead:
    with connect() as connection:
        source = connection.execute(
            """
            SELECT stored_path, duration_seconds, width, height, audio_codec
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
    audio_track = None
    if payload.audio_media_id:
        with connect() as connection:
            audio_track = connection.execute("SELECT stored_path, duration_seconds, audio_codec FROM media WHERE id = ? AND project_id = ?", (payload.audio_media_id, project_id)).fetchone()
        if not audio_track:
            raise HTTPException(status_code=404, detail="Audio media not found in this project.")
        if audio_track["audio_codec"] is None:
            raise HTTPException(status_code=422, detail="The selected media has no audio track.")
        if payload.audio_start_seconds >= audio_track["duration_seconds"]:
            raise HTTPException(status_code=422, detail="Audio track start must be before its source duration.")

    clip_id = str(uuid4())
    output_path = data_directory() / "exports" / project_id / f"{clip_id}.mp4"
    subtitle_file = None
    try:
        if payload.burn_captions:
            play_res_x, play_res_y = resolve_output_dimensions(
                payload.aspect_ratio,
                int(source["width"]),
                int(source["height"]),
            )
            subtitle_file = create_ass_caption_file(
                media_id,
                [{"start_seconds": payload.start_seconds, "end_seconds": payload.end_seconds}],
                output_path.parent,
                highlight_words=payload.caption_word_highlight,
                font_size=payload.caption_font_size,
                position=payload.caption_position,
                color=payload.caption_color,
                highlight_color=payload.caption_highlight_color,
                play_res_x=play_res_x,
                play_res_y=play_res_y,
            )
        size_bytes = render_clip(
            Path(source["stored_path"]),
            output_path,
            payload.start_seconds,
            payload.end_seconds,
            payload.aspect_ratio,
            fit_mode=payload.fit_mode,
            focal_x=payload.focal_x,
            focal_y=payload.focal_y,
            subtitle_file=subtitle_file,
            audio_source=Path(audio_track["stored_path"]) if audio_track else None,
            audio_start_seconds=payload.audio_start_seconds,
            audio_gain=payload.audio_gain,
            source_audio_gain=payload.source_audio_gain,
            audio_timeline_start_seconds=payload.audio_timeline_start_seconds,
            audio_duration_seconds=payload.audio_duration_seconds,
            audio_fade_in_seconds=payload.audio_fade_in_seconds,
            audio_fade_out_seconds=payload.audio_fade_out_seconds,
            source_has_audio=source["audio_codec"] is not None,
            playback_speed=payload.playback_speed,
            quality_preset=payload.quality_preset,
        )
    finally:
        if subtitle_file:
            subtitle_file.unlink(missing_ok=True)
    created_at = now_iso()
    try:
        with connect() as connection:
            connection.execute(
                """
                INSERT INTO clips (
                    id, project_id, media_id, start_seconds, end_seconds,
                    aspect_ratio, fit_mode, focal_x, focal_y, output_path, size_bytes, created_at, playback_speed, quality_preset
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    clip_id,
                    project_id,
                    media_id,
                    payload.start_seconds,
                    payload.end_seconds,
                    payload.aspect_ratio,
                    payload.fit_mode,
                    payload.focal_x,
                    payload.focal_y,
                    str(output_path),
                    size_bytes,
                    created_at,
                    payload.playback_speed,
                    payload.quality_preset,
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
        duration_seconds=(payload.end_seconds - payload.start_seconds) / payload.playback_speed,
        playback_speed=payload.playback_speed,
        quality_preset=payload.quality_preset,
        aspect_ratio=payload.aspect_ratio,
        fit_mode=payload.fit_mode,
        focal_x=payload.focal_x,
        focal_y=payload.focal_y,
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
            SELECT stored_path, duration_seconds, width, height, audio_codec, timeline_alignment_json
            FROM media WHERE id = ? AND project_id = ?
            """,
            (media_id, project_id),
        ).fetchone()
        alignment = _ensure_media_timeline_alignment(connection, media_id) if source else None
    if not source:
        raise HTTPException(status_code=404, detail="Media not found in this project.")
    if alignment is None or alignment.media_origin_seconds is None:
        raise HTTPException(status_code=409, detail="Montage export requires a measured source timestamp origin.")
    normalized = [
        {"start_seconds": item.start_seconds, "end_seconds": item.end_seconds}
        for item in payload.segments
    ]
    if any(item["end_seconds"] > source["duration_seconds"] for item in normalized):
        raise HTTPException(status_code=422, detail="A montage interval exceeds the source video duration.")
    raw_duration = sum(item["end_seconds"] - item["start_seconds"] for item in normalized)
    if payload.transition == "crossfade" and any(payload.transition_duration_seconds >= item["end_seconds"] - item["start_seconds"] for item in normalized):
        raise HTTPException(status_code=422, detail="Crossfade duration must be shorter than every montage interval.")
    overlap = payload.transition_duration_seconds if payload.transition == "crossfade" else 0.0
    total_duration = raw_duration - overlap * (len(normalized) - 1)
    if total_duration > 300:
        raise HTTPException(status_code=422, detail="A montage may be at most 5 minutes long.")
    audio_track = None
    if payload.audio_media_id:
        with connect() as connection:
            audio_track = connection.execute("SELECT stored_path, duration_seconds, audio_codec FROM media WHERE id = ? AND project_id = ?", (payload.audio_media_id, project_id)).fetchone()
        if not audio_track:
            raise HTTPException(status_code=404, detail="Audio media not found in this project.")
        if audio_track["audio_codec"] is None:
            raise HTTPException(status_code=422, detail="The selected media has no audio track.")
        if payload.audio_start_seconds >= audio_track["duration_seconds"]:
            raise HTTPException(status_code=422, detail="Audio track start must be before its source duration.")

    clip_id = str(uuid4())
    output_path = data_directory() / "exports" / project_id / f"{clip_id}.mp4"
    subtitle_file = None
    try:
        if payload.burn_captions:
            play_res_x, play_res_y = resolve_output_dimensions(
                payload.aspect_ratio,
                int(source["width"]),
                int(source["height"]),
            )
            subtitle_file = create_ass_caption_file(
                media_id,
                normalized,
                output_path.parent,
                highlight_words=payload.caption_word_highlight,
                font_size=payload.caption_font_size,
                position=payload.caption_position,
                color=payload.caption_color,
                highlight_color=payload.caption_highlight_color,
                transition=payload.transition,
                transition_duration_seconds=payload.transition_duration_seconds if payload.transition == "crossfade" else 0.0,
                play_res_x=play_res_x,
                play_res_y=play_res_y,
            )
        size_bytes = render_clip_sequence(
            Path(source["stored_path"]),
            output_path,
            normalized,
            payload.aspect_ratio,
            has_audio=source["audio_codec"] is not None,
            fit_mode=payload.fit_mode,
            focal_x=payload.focal_x,
            focal_y=payload.focal_y,
            subtitle_file=subtitle_file,
            audio_source=Path(audio_track["stored_path"]) if audio_track else None,
            audio_start_seconds=payload.audio_start_seconds,
            audio_gain=payload.audio_gain,
            source_audio_gain=payload.source_audio_gain,
            audio_timeline_start_seconds=payload.audio_timeline_start_seconds,
            audio_duration_seconds=payload.audio_duration_seconds,
            audio_fade_in_seconds=payload.audio_fade_in_seconds,
            audio_fade_out_seconds=payload.audio_fade_out_seconds,
            playback_speed=payload.playback_speed,
            quality_preset=payload.quality_preset,
            transition=payload.transition,
            transition_duration_seconds=payload.transition_duration_seconds,
            media_origin_seconds=alignment.media_origin_seconds,
        )
    finally:
        if subtitle_file:
            subtitle_file.unlink(missing_ok=True)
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
                    aspect_ratio, fit_mode, focal_x, focal_y, output_path, size_bytes, created_at, segments_json, playback_speed, quality_preset, transition, transition_duration_seconds
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    clip_id, project_id, media_id, clip_start, clip_end,
                    payload.aspect_ratio, payload.fit_mode, payload.focal_x, payload.focal_y, str(output_path), size_bytes, created_at, segments_json, payload.playback_speed, payload.quality_preset, payload.transition, overlap,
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
        duration_seconds=total_duration / payload.playback_speed,
        playback_speed=payload.playback_speed,
        quality_preset=payload.quality_preset,
        transition=payload.transition,
        transition_duration_seconds=overlap,
        aspect_ratio=payload.aspect_ratio,
        fit_mode=payload.fit_mode,
        focal_x=payload.focal_x,
        focal_y=payload.focal_y,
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


def _backup_safe_name(value: object) -> str:
    name = str(value).replace("\\", "/").split("/")[-1]
    return name if name not in ("", ".", "..") else "source-video.mp4"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


@app.post("/api/v1/projects/restore", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def restore_project_backup(file: UploadFile = File(...)) -> ProjectRead:
    root = data_directory().resolve()
    staging = root / "backups" / f"restore-{uuid4()}"
    staging.mkdir(parents=True, exist_ok=False)
    project_id = str(uuid4())
    now = now_iso()
    moved: list[Path] = []

    def invalid(detail: str = "The project backup is invalid or unsupported.") -> HTTPException:
        return HTTPException(status_code=422, detail=detail)

    try:
        file.file.seek(0)
        with zipfile.ZipFile(file.file) as archive:
            infos = archive.infolist()
            if not infos or len(infos) > 15002:
                raise invalid()
            entries = {}
            for info in infos:
                name = info.filename
                parts = PurePosixPath(name).parts
                mode = info.external_attr >> 16
                if (not name or "\\" in name or name.startswith("/")
                    or any(part in ("", ".", "..") for part in parts)
                    or stat.S_ISLNK(mode) or info.is_dir()
                    or info.flag_bits & 0x1 or info.compress_type != zipfile.ZIP_STORED
                    or name in entries):
                    raise invalid("The backup contains an unsafe or unsupported archive entry.")
                entries[name] = info
            if sum(x.file_size for x in infos) > 50 * 1024 * 1024 * 1024:
                raise invalid("The expanded backup exceeds the 50 GiB limit.")
            manifest_info = entries.get("manifest.json")
            if not manifest_info or manifest_info.file_size > 10 * 1024 * 1024:
                raise invalid()
            manifest = json.loads(archive.read(manifest_info).decode("utf-8"))
            if not isinstance(manifest, dict) or manifest.get("format_version") != 1:
                raise invalid("This backup version is not supported.")
            project = manifest.get("project")
            media = manifest.get("media")
            clips = manifest.get("clips", [])
            transcripts = manifest.get("transcriptions")
            drafts = manifest.get("clip_drafts", [])
            if (not isinstance(project, dict) or not isinstance(project.get("name"), str)
                or not project["name"].strip() or len(project["name"]) > 120
                or not isinstance(media, list) or len(media) > 5000
                or not isinstance(clips, list) or len(clips) > 10000
                or not isinstance(transcripts, list) or len(transcripts) > 5000
                or not isinstance(drafts, list) or len(drafts) > 5000):
                raise invalid()
            tags = project.get("tags", [])
            is_favorite = project.get("is_favorite", False)
            is_archived = project.get("is_archived", False)
            collection_names = project.get("collections", [])
            if (not isinstance(is_favorite, bool) or not isinstance(is_archived, bool) or not isinstance(collection_names, list)
                or any(not isinstance(name, str) or not name.strip() or len(name.strip()) > 120 for name in collection_names)
                or len({name.strip().casefold() for name in collection_names if isinstance(name, str)}) != len(collection_names)
                or not isinstance(tags, list) or len(tags) > 20
                or any(not isinstance(tag, str) or not tag.strip() or len(tag.strip()) > 32 for tag in tags)
                or len({tag.strip().casefold() for tag in tags if isinstance(tag, str)}) != len(tags)):
                raise invalid("The backup contains invalid project organization data.")

            expected = {"manifest.json"}
            media_ids: dict[str, str] = {}
            media_targets: dict[str, Path] = {}
            clip_ids: dict[str, str] = {}
            clip_targets: dict[str, Path] = {}
            extraction: list[tuple[str, Path, Path, str | None, int]] = []
            seen_ids: set[str] = set()

            def valid_id(value: object) -> bool:
                return (isinstance(value, str) and 1 <= len(value) <= 80
                    and all(ch.isalnum() or ch in "-_" for ch in value))

            for item in media:
                if not isinstance(item, dict):
                    raise invalid()
                source_id, original = item.get("id"), item.get("original_name")
                size, digest, duration = item.get("size_bytes"), item.get("sha256"), item.get("duration_seconds")
                if (not valid_id(source_id) or source_id in seen_ids or not isinstance(original, str)
                    or not isinstance(size, int) or size <= 0 or not isinstance(digest, str)
                    or len(digest) != 64 or any(ch not in "0123456789abcdefABCDEF" for ch in digest)
                    or not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration <= 0
                    or not isinstance(item.get("width"), int) or item["width"] <= 0
                    or not isinstance(item.get("height"), int) or item["height"] <= 0
                    or not isinstance(item.get("video_codec"), str) or not item["video_codec"]
                    or (item.get("audio_codec") is not None and not isinstance(item.get("audio_codec"), str))
                    or not isinstance(item.get("imported_at"), str)):
                    raise invalid()
                timeline = item.get("timeline_alignment")
                if timeline is not None:
                    try:
                        item["timeline_alignment"] = MediaTimelineAlignmentRead.model_validate(timeline).model_dump()
                    except (TypeError, ValueError):
                        raise invalid("The backup contains invalid media timeline metadata.") from None
                seen_ids.add(source_id)
                new_id = str(uuid4())
                media_ids[source_id] = new_id
                archive_name = f"media/{source_id}/{_backup_safe_name(original)}"
                info = entries.get(archive_name)
                if not info or info.file_size != size:
                    raise invalid("A source file is missing or does not match its manifest.")
                expected.add(archive_name)
                suffix = Path(_backup_safe_name(original)).suffix.lower()
                if suffix not in {".mp4", ".mkv", ".mov", ".webm", ".m4v", ".avi"}:
                    suffix = ".mp4"
                staged = staging / f"{new_id}{suffix}"
                target = root / "media" / project_id / f"{new_id}{suffix}"
                media_targets[source_id] = target
                extraction.append((archive_name, staged, target, digest, size))

            media_by_id = {item["id"]: item for item in media}
            for item in transcripts:
                if (not isinstance(item, dict) or not valid_id(item.get("id"))
                    or not isinstance(item.get("segments"), list)):
                    raise invalid()
                for segment in item["segments"]:
                    if (not isinstance(segment, dict)
                        or not isinstance(segment.get("start"), (int, float))
                        or not isinstance(segment.get("end"), (int, float))
                        or not math.isfinite(segment["start"]) or not math.isfinite(segment["end"])
                        or segment["start"] < 0 or segment["end"] <= segment["start"]
                        or not isinstance(segment.get("text"), str)
                        or not isinstance(segment.get("words", []), list)):
                        raise invalid("The backup contains an invalid transcript segment.")
                    for word in segment.get("words", []):
                        if (not isinstance(word, dict)
                            or isinstance(word.get("start"), bool)
                            or isinstance(word.get("end"), bool)
                            or not isinstance(word.get("start"), (int, float))
                            or not isinstance(word.get("end"), (int, float))
                            or not math.isfinite(word["start"]) or not math.isfinite(word["end"])
                            or word["start"] < 0 or word["end"] < word["start"]
                            or not isinstance(word.get("text"), str)):
                            raise invalid("The backup contains invalid word timestamps.")
                history = item.get("edit_history", [])
                if not isinstance(history, list) or len(history) > len(item["segments"]):
                    raise invalid("The backup contains invalid transcript edit history.")
                seen_history_indexes: set[int] = set()
                for entry in history:
                    if (not isinstance(entry, dict)
                        or not isinstance(entry.get("segment_index"), int)
                        or entry["segment_index"] < 0 or entry["segment_index"] >= len(item["segments"])
                        or entry["segment_index"] in seen_history_indexes
                        or not isinstance(entry.get("current_revision"), int)
                        or not isinstance(entry.get("revisions"), list) or not entry["revisions"]):
                        raise invalid("The backup contains invalid transcript edit history.")
                    seen_history_indexes.add(entry["segment_index"])
                    revisions = entry["revisions"]
                    if (any(not isinstance(revision, dict) or revision.get("revision") != position
                            or not isinstance(revision.get("text"), str) or len(revision["text"]) > 500
                            or not isinstance(revision.get("created_at"), str)
                            for position, revision in enumerate(revisions))
                        or entry["current_revision"] < 0 or entry["current_revision"] >= len(revisions)):
                        raise invalid("The backup contains invalid transcript edit history.")
            for draft in drafts:
                if not isinstance(draft, dict) or draft.get("media_id") not in media_ids:
                    raise invalid("The backup contains an invalid edit draft.")
                if (not isinstance(draft.get("start_seconds"), (int, float))
                    or not isinstance(draft.get("end_seconds"), (int, float))
                    or not math.isfinite(draft["start_seconds"]) or not math.isfinite(draft["end_seconds"])
                    or draft["start_seconds"] < 0 or draft["end_seconds"] <= draft["start_seconds"]
                    or draft["end_seconds"] > media_by_id[draft["media_id"]]["duration_seconds"]
                    or draft.get("aspect_ratio", "original") not in {"original", "9:16", "16:9", "1:1"}
                    or draft.get("fit_mode", "fit") not in {"fit", "fill"}
                    or not isinstance(draft.get("focal_x", 0.5), (int, float))
                    or not math.isfinite(draft.get("focal_x", 0.5)) or not 0 <= draft.get("focal_x", 0.5) <= 1
                    or not isinstance(draft.get("focal_y", 0.5), (int, float))
                    or not math.isfinite(draft.get("focal_y", 0.5)) or not 0 <= draft.get("focal_y", 0.5) <= 1):
                    raise invalid("The backup contains an invalid edit draft.")

            seen_ids.clear()
            for item in clips:
                if not isinstance(item, dict):
                    raise invalid()
                source_id, media_id = item.get("id"), item.get("media_id")
                size, start, end = item.get("size_bytes"), item.get("start_seconds"), item.get("end_seconds")
                if (not valid_id(source_id) or source_id in seen_ids or media_id not in media_ids
                    or not isinstance(size, int) or size <= 0
                    or not isinstance(start, (int, float)) or not math.isfinite(start)
                    or not isinstance(end, (int, float)) or not math.isfinite(end)
                    or start < 0 or end <= start
                    or item.get("aspect_ratio") not in {"original", "9:16", "16:9", "1:1"}
                    or item.get("fit_mode", "fit") not in {"fit", "fill"}
                    or item.get("quality_preset", "standard") not in {"compact", "standard", "high"}
                    or item.get("transition", "cut") not in {"cut", "crossfade"}
                    or isinstance(item.get("playback_speed", 1.0), bool)
                    or not isinstance(item.get("playback_speed", 1.0), (int, float))
                    or not math.isfinite(item.get("playback_speed", 1.0))
                    or not 0.5 <= item.get("playback_speed", 1.0) <= 2.0
                    or isinstance(item.get("transition_duration_seconds", 0.0), bool)
                    or not isinstance(item.get("transition_duration_seconds", 0.0), (int, float))
                    or not math.isfinite(item.get("transition_duration_seconds", 0.0))
                    or not 0 <= item.get("transition_duration_seconds", 0.0) <= 1.0
                    or not isinstance(item.get("focal_x", 0.5), (int, float))
                    or not math.isfinite(item.get("focal_x", 0.5)) or not 0 <= item.get("focal_x", 0.5) <= 1
                    or not isinstance(item.get("focal_y", 0.5), (int, float))
                    or not math.isfinite(item.get("focal_y", 0.5)) or not 0 <= item.get("focal_y", 0.5) <= 1):
                    raise invalid()
                if end > media_by_id[media_id]["duration_seconds"]:
                    raise invalid("An exported clip exceeds its source duration.")
                clip_digest = item.get("sha256")
                if clip_digest is not None and (
                    not isinstance(clip_digest, str)
                    or len(clip_digest) != 64
                    or any(ch not in "0123456789abcdefABCDEF" for ch in clip_digest)
                ):
                    raise invalid("An exported clip checksum is invalid.")
                segments_json = item.get("segments_json")
                if segments_json is not None:
                    montage_segments = json.loads(segments_json) if isinstance(segments_json, str) else None
                    if not isinstance(montage_segments, list) or not 2 <= len(montage_segments) <= 30:
                        raise invalid("The backup contains invalid montage segments.")
                    for segment in montage_segments:
                        if (not isinstance(segment, dict)
                            or not isinstance(segment.get("start_seconds"), (int, float))
                            or not isinstance(segment.get("end_seconds"), (int, float))
                            or not math.isfinite(segment["start_seconds"])
                            or not math.isfinite(segment["end_seconds"])
                            or segment["start_seconds"] < 0
                            or segment["end_seconds"] <= segment["start_seconds"]
                            or segment["end_seconds"] > media_by_id[media_id]["duration_seconds"]):
                            raise invalid("The backup contains invalid montage timestamps.")
                seen_ids.add(source_id)
                new_id = str(uuid4())
                clip_ids[source_id] = new_id
                archive_name = f"clips/{source_id}.mp4"
                info = entries.get(archive_name)
                if not info or info.file_size != size:
                    raise invalid("An exported clip is missing or does not match its manifest.")
                expected.add(archive_name)
                staged = staging / f"{new_id}.mp4"
                target = root / "exports" / project_id / f"{new_id}.mp4"
                clip_targets[source_id] = target
                extraction.append((archive_name, staged, target, clip_digest, size))

            if set(entries) != expected:
                raise invalid("The backup contains unreferenced archive entries.")
            if any(not isinstance(x, dict) or x.get("media_id") not in media_ids for x in transcripts):
                raise invalid()
            if any(not isinstance(x, dict) or x.get("media_id") not in media_ids for x in drafts):
                raise invalid()

            for archive_name, staged, _, digest_expected, size_expected in extraction:
                digest = hashlib.sha256()
                size = 0
                with archive.open(entries[archive_name]) as source, staged.open("wb") as destination:
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        size += len(chunk)
                        digest.update(chunk)
                        destination.write(chunk)
                if size != size_expected or (digest_expected and digest.hexdigest().casefold() != digest_expected.casefold()):
                    raise invalid("A file size or SHA-256 checksum does not match the backup manifest.")

        project_name = f"{project['name'].strip()} (restored)"[:120]
        for _, staged, target, _, _ in extraction:
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(staged, target)
            moved.append(target)

        restored = ProjectRead(id=project_id, name=project_name, created_at=now, updated_at=now, is_favorite=is_favorite, is_archived=is_archived, tags=tags)
        with connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "INSERT INTO projects (id, name, created_at, updated_at, is_favorite, is_archived, tags_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (project_id, project_name, now, now, int(is_favorite), int(is_archived), json.dumps(tags, ensure_ascii=False)),
            )
            for collection_name in collection_names:
                normalized_name = collection_name.strip()
                collection_row = connection.execute("SELECT id FROM collections WHERE name = ? COLLATE NOCASE", (normalized_name,)).fetchone()
                collection_id = collection_row["id"] if collection_row else str(uuid4())
                if not collection_row:
                    connection.execute("INSERT INTO collections (id, name, created_at) VALUES (?, ?, ?)", (collection_id, normalized_name, now))
                connection.execute("INSERT OR IGNORE INTO collection_projects (collection_id, project_id, created_at) VALUES (?, ?, ?)", (collection_id, project_id, now))
            for item in media:
                source_id = item["id"]
                connection.execute(
                    """INSERT INTO media (
                        id, project_id, original_name, stored_path, size_bytes, sha256,
                        duration_seconds, width, height, video_codec, audio_codec,
                        timeline_alignment_json, imported_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (media_ids[source_id], project_id, item["original_name"], str(media_targets[source_id]),
                     item["size_bytes"], item["sha256"], item["duration_seconds"], item["width"],
                     item["height"], item["video_codec"], item.get("audio_codec"),
                     json.dumps(item["timeline_alignment"], separators=(",", ":")) if item.get("timeline_alignment") else None,
                     item["imported_at"]),
                )
            transcript_ids: dict[str, str] = {}
            for item in transcripts:
                old_id = item.get("id")
                if not valid_id(old_id) or old_id in transcript_ids or not isinstance(item.get("segments"), list):
                    raise invalid()
                asr_metadata = item.get("asr_metadata")
                if asr_metadata is not None:
                    try:
                        asr_metadata = validate_asr_metadata(asr_metadata)
                        if len(asr_metadata["segments"]) != len(item["segments"]):
                            raise ASRMetadataError("ASR metadata segment count does not match the transcript.")
                    except (TypeError, ValueError) as error:
                        raise invalid("The backup contains invalid ASR metadata.") from error
                segments_json = json.dumps(item["segments"], ensure_ascii=False)
                asr_metadata_json = (
                    json.dumps(asr_metadata, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
                    if asr_metadata is not None else None
                )
                new_id = str(uuid4())
                transcript_ids[old_id] = new_id
                connection.execute(
                    """INSERT INTO transcriptions (
                        id, media_id, language, language_probability, model_name,
                        segments_json, asr_metadata_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (new_id, media_ids[item["media_id"]], item.get("language"),
                     item.get("language_probability"), str(item.get("model_name", "restored")),
                     segments_json, asr_metadata_json, item.get("created_at", now)),
                )
                for entry in item.get("edit_history", []):
                    segment_index = entry["segment_index"]
                    for revision in entry["revisions"]:
                        connection.execute(
                            """INSERT INTO transcript_segment_edit_history
                               (transcription_id, segment_index, revision, text, created_at)
                               VALUES (?, ?, ?, ?, ?)""",
                            (new_id, segment_index, revision["revision"], revision["text"], revision["created_at"]),
                        )
                    connection.execute(
                        """INSERT INTO transcript_segment_edit_state
                           (transcription_id, segment_index, current_revision) VALUES (?, ?, ?)""",
                        (new_id, segment_index, entry["current_revision"]),
                    )
            for item in clips:
                segments = item.get("segments_json")
                if segments is not None and (not isinstance(segments, str) or not isinstance(json.loads(segments), list)):
                    raise invalid()
                connection.execute(
                    """INSERT INTO clips (
                        id, project_id, media_id, start_seconds, end_seconds, aspect_ratio,
                        fit_mode, focal_x, focal_y, output_path, size_bytes, created_at, segments_json,
                        playback_speed, quality_preset, transition, transition_duration_seconds
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (clip_ids[item["id"]], project_id, media_ids[item["media_id"]],
                     item["start_seconds"], item["end_seconds"], item["aspect_ratio"],
                     item.get("fit_mode", "fit"), item.get("focal_x", 0.5), item.get("focal_y", 0.5),
                     str(clip_targets[item["id"]]), item["size_bytes"], item.get("created_at", now), segments,
                     item.get("playback_speed", 1.0), item.get("quality_preset", "standard"),
                     item.get("transition", "cut"), item.get("transition_duration_seconds", 0.0)),
                )
            for item in drafts:
                connection.execute(
                    """INSERT INTO clip_drafts (media_id, start_seconds, end_seconds, aspect_ratio, fit_mode, focal_x, focal_y, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (media_ids[item["media_id"]], item["start_seconds"], item["end_seconds"],
                     item.get("aspect_ratio", "original"), item.get("fit_mode", "fit"),
                     item.get("focal_x", 0.5), item.get("focal_y", 0.5), item.get("updated_at", now)),
                )
        return restored
    except HTTPException:
        for path in moved:
            path.unlink(missing_ok=True)
        raise
    except (zipfile.BadZipFile, OSError, UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError, ValueError, OverflowError) as error:
        for path in moved:
            path.unlink(missing_ok=True)
        raise invalid() from error
    except Exception:
        for path in moved:
            path.unlink(missing_ok=True)
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        file.file.close()


@app.get("/api/v1/projects/{project_id}/backup")
def backup_project(project_id: str) -> FileResponse:
    root = data_directory().resolve()
    with connect() as connection:
        project_row = connection.execute(
            "SELECT id, name, created_at, updated_at, is_favorite, is_archived, tags_json FROM projects WHERE id = ?",
            (project_id,),
        ).fetchone()
        collection_rows = connection.execute("SELECT c.name FROM collections AS c JOIN collection_projects AS cp ON cp.collection_id = c.id WHERE cp.project_id = ? ORDER BY c.name COLLATE NOCASE", (project_id,)).fetchall()
        if not project_row:
            raise HTTPException(status_code=404, detail="Project not found")
        media_rows = connection.execute(
            """
            SELECT id, original_name, size_bytes, sha256, duration_seconds,
                   width, height, video_codec, audio_codec, timeline_alignment_json,
                   imported_at, stored_path
            FROM media WHERE project_id = ? ORDER BY imported_at
            """,
            (project_id,),
        ).fetchall()
        clip_rows = connection.execute(
            """
            SELECT id, media_id, start_seconds, end_seconds, aspect_ratio, fit_mode, focal_x, focal_y,
                   size_bytes, created_at, segments_json, playback_speed, quality_preset, transition,
                   transition_duration_seconds, output_path
            FROM clips WHERE project_id = ? ORDER BY created_at
            """,
            (project_id,),
        ).fetchall()
        draft_rows = connection.execute(
            """
            SELECT d.media_id, d.start_seconds, d.end_seconds, d.aspect_ratio, d.fit_mode, d.focal_x, d.focal_y, d.updated_at
            FROM clip_drafts AS d JOIN media AS m ON m.id = d.media_id
            WHERE m.project_id = ?
            """,
            (project_id,),
        ).fetchall()
        transcription_rows = connection.execute(
            """
            SELECT t.id, t.media_id, t.language, t.language_probability,
                   t.model_name, t.segments_json, t.asr_metadata_json, t.created_at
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
        timeline_json = item.pop("timeline_alignment_json", None)
        if timeline_json:
            try:
                item["timeline_alignment"] = MediaTimelineAlignmentRead.model_validate(json.loads(timeline_json)).model_dump()
            except (TypeError, ValueError, json.JSONDecodeError):
                raise HTTPException(status_code=409, detail="Media timeline metadata is invalid; the project cannot be backed up.") from None
        else:
            item["timeline_alignment"] = None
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
        if output_path.stat().st_size != item["size_bytes"]:
            raise HTTPException(status_code=409, detail="An exported clip changed on disk; the project cannot be backed up.")
        item["sha256"] = _sha256_file(output_path)
        archive_files.append((f"clips/{item['id']}.mp4", output_path))
        clip_manifest.append(item)

    transcript_manifest = []
    with connect() as connection:
        for row in transcription_rows:
            history_rows = connection.execute(
                """SELECT h.segment_index, h.revision, h.text, h.created_at, s.current_revision
                   FROM transcript_segment_edit_history AS h
                   JOIN transcript_segment_edit_state AS s
                     ON s.transcription_id = h.transcription_id AND s.segment_index = h.segment_index
                   WHERE h.transcription_id = ? ORDER BY h.segment_index, h.revision""",
                (row["id"],),
            ).fetchall()
            by_segment: dict[int, dict] = {}
            for revision in history_rows:
                index = int(revision["segment_index"])
                group = by_segment.setdefault(index, {
                    "segment_index": index,
                    "current_revision": int(revision["current_revision"]),
                    "revisions": [],
                })
                group["revisions"].append({
                    "revision": int(revision["revision"]),
                    "text": revision["text"],
                    "created_at": revision["created_at"],
                })
            transcript_manifest.append({
                **{key: row[key] for key in ("id", "media_id", "language", "language_probability", "model_name", "created_at")},
                "segments": json.loads(row["segments_json"]),
                "asr_metadata": json.loads(row["asr_metadata_json"]) if row["asr_metadata_json"] else None,
                "edit_history": list(by_segment.values()),
            })

    manifest = {
        "format_version": 1,
        "project": {
            **{key: project_row[key] for key in ("id", "name", "created_at", "updated_at")},
            "is_favorite": bool(project_row["is_favorite"]),
            "is_archived": bool(project_row["is_archived"]),
            "tags": json.loads(project_row["tags_json"]),
            "collections": [row["name"] for row in collection_rows],
        },
        "media": media_manifest,
        "clips": clip_manifest,
        "transcriptions": transcript_manifest,
        "clip_drafts": [dict(row) for row in draft_rows],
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

