from fastapi.testclient import TestClient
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
