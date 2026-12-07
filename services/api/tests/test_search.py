import time

import pytest
from fastapi.testclient import TestClient
from types import SimpleNamespace
from app import database
from app.main import app


def test_saved_transcript_search_returns_local_timestamp_matches(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda path: {
            "duration_seconds": 12.5,
            "width": 1280,
            "height": 720,
            "video_codec": "h264",
            "audio_codec": "aac",
        },
    )

    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Search project"}).json()
        media = client.post(
            f"/api/v1/projects/{project['id']}/media",
            files={"file": ("episode.mp4", b"synthetic media", "video/mp4")},
        ).json()
        with database.connect() as connection:
            connection.execute(
                """INSERT INTO transcriptions
                   (id, media_id, language, language_probability, model_name, segments_json, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                ("transcript-1", media["id"], "pt", 0.99, "local-test",
                 '[{"start": 2.25, "end": 4.5, "text": "Este é um Momento importante."},'
                 ' {"start": 7.0, "end": 8.0, "text": "Outra fala."}]',
                 "2026-12-06T00:00:00+00:00"),
            )

        response = client.get("/api/v1/search", params={"q": "momento"})
        assert response.status_code == 200
        assert response.json() == [
            {
                "transcription_id": "transcript-1",
                "media_id": media["id"],
                "media_name": "episode.mp4",
                "project_id": project["id"],
                "project_name": "Search project",
                "language": "pt",
                "start_seconds": 2.25,
                "end_seconds": 4.5,
                "text": "Este é um Momento importante.",
            }
        ]


def test_saved_transcript_search_limits_query_and_result_count(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    with TestClient(app) as client:
        short = client.get("/api/v1/search", params={"q": "a"})
        long = client.get("/api/v1/search", params={"q": "x" * 121})
        assert short.status_code == 422
        assert long.status_code == 422


def test_semantic_search_uses_local_embeddings_and_reuses_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda path: {
            "duration_seconds": 12.5, "width": 1280, "height": 720,
            "video_codec": "h264", "audio_codec": "aac",
        },
    )
    calls = []

    def fake_embed(texts, model):
        calls.append(list(texts))
        vectors = []
        for text in texts:
            normalized = text.casefold()
            if "pasta" in normalized:
                vectors.append([1.0, 0.0])
            elif "massa" in normalized or "macarr" in normalized:
                vectors.append([0.9, 0.1])
            else:
                vectors.append([0.0, 1.0])
        return vectors

    monkeypatch.setattr(
        "app.semantic_search.local_ai.resolve_embedding_model",
        lambda: SimpleNamespace(name="local-test-embed", digest="digest-v1"),
    )
    monkeypatch.setattr("app.semantic_search.local_ai.embed_texts", fake_embed)

    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Semantic search"}).json()
        media = client.post(
            f"/api/v1/projects/{project['id']}/media",
            files={"file": ("episode.mp4", b"synthetic media", "video/mp4")},
        ).json()
        with database.connect() as connection:
            connection.execute(
                """INSERT INTO transcriptions
                   (id, media_id, language, language_probability, model_name, segments_json, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                ("semantic-transcript", media["id"], "pt", 0.99, "local-test",
                 '[{"start": 2.0, "end": 4.0, "text": "Ele prepara macarrão em casa."},'
                 ' {"start": 7.0, "end": 8.0, "text": "O time venceu a partida."}]',
                 "2026-12-06T00:00:00+00:00"),
            )

        started = client.post("/api/v1/search/semantic", json={"query": "pasta", "limit": 2})
        assert started.status_code == 202
        job_id = started.json()["id"]
        for _ in range(100):
            job = client.get(f"/api/v1/search/semantic/{job_id}")
            assert job.status_code == 200
            job_payload = job.json()
            if job_payload["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.02)
        results = job_payload["results"]
        assert job_payload["status"] == "completed", job_payload
        assert results[0]["text"] == "Ele prepara macarrão em casa."
        assert results[0]["similarity"] > results[1]["similarity"]
        assert len(calls) == 2  # query and the initial transcript batch

        cached = client.post("/api/v1/search/semantic", json={"query": "pasta", "limit": 2}).json()
        for _ in range(100):
            cached_job = client.get(f"/api/v1/search/semantic/{cached['id']}").json()
            if cached_job["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.02)
        assert cached_job["status"] == "completed", cached_job
        assert len(calls) == 3  # cached segment vectors; only query is embedded again
        with database.connect() as connection:
            assert connection.execute("SELECT COUNT(*) FROM semantic_embeddings").fetchone()[0] == 2

def test_semantic_search_cancel_before_worker_start_is_preserved(tmp_path, monkeypatch):
    from app.semantic_search import run_local_semantic_search

    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    with TestClient(app) as client:
        with database.connect() as connection:
            connection.execute(
                """INSERT INTO semantic_search_jobs
                   (id, query, limit_count, status, progress, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                ("cancel-before-start", "assunto", 10, "running", 1,
                 "2026-12-06T00:00:00+00:00", "2026-12-06T00:00:00+00:00"),
            )
        cancelled = client.post("/api/v1/search/semantic/cancel-before-start/cancel")
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancel_requested"
        monkeypatch.setattr(
            "app.semantic_search.local_ai.resolve_embedding_model",
            lambda: pytest.fail("A cancelled search must not load an embedding model"),
        )

        run_local_semantic_search("cancel-before-start")
        result = client.get("/api/v1/search/semantic/cancel-before-start")
        assert result.status_code == 200
        assert result.json()["status"] == "cancelled"
        assert result.json()["results"] == []


