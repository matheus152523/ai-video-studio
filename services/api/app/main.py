from __future__ import annotations

import shutil
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import FastAPI, File, HTTPException, Response, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from .database import connect, data_directory, initialize_database
from .media import MAX_UPLOAD_BYTES, save_upload
from .schemas import HealthRead, MediaRead, ProjectCreate, ProjectRead, ProjectRename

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


@app.delete("/api/v1/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: str) -> Response:
    with connect() as connection:
        cursor = connection.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    if cursor.rowcount == 0:
        raise HTTPException(status_code=404, detail="Project not found")
    shutil.rmtree(data_directory() / "media" / project_id, ignore_errors=True)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
