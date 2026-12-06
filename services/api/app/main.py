from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Response, status
from fastapi.middleware.cors import CORSMiddleware

from .database import connect, initialize_database
from .schemas import HealthRead, ProjectCreate, ProjectRead, ProjectRename


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database()
    yield


app = FastAPI(
    title="AI Video Studio Local API",
    version="0.1.0",
    description="Local-first project library API.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:1420",
        "http://127.0.0.1:1420",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "tauri://localhost",
        "https://tauri.localhost",
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type"],
)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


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


@app.delete("/api/v1/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: str) -> Response:
    with connect() as connection:
        cursor = connection.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    if cursor.rowcount == 0:
        raise HTTPException(status_code=404, detail="Project not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
