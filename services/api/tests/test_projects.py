from fastapi.testclient import TestClient

from app import database
from app.main import app


def test_project_lifecycle(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    database.initialize_database()

    with TestClient(app) as client:
        assert client.get("/api/v1/health").json() == {
            "status": "ok",
            "database": "connected",
        }

        created = client.post("/api/v1/projects", json={"name": "  First cut  "})
        assert created.status_code == 201
        project = created.json()
        assert project["name"] == "First cut"

        listed = client.get("/api/v1/projects")
        assert [item["id"] for item in listed.json()] == [project["id"]]

        renamed = client.patch(
            f"/api/v1/projects/{project['id']}", json={"name": "Final cut"}
        )
        assert renamed.status_code == 200
        assert renamed.json()["name"] == "Final cut"

        deleted = client.delete(f"/api/v1/projects/{project['id']}")
        assert deleted.status_code == 204
        assert client.get("/api/v1/projects").json() == []


def test_blank_project_name_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    with TestClient(app) as client:
        response = client.post("/api/v1/projects", json={"name": "   "})
    assert response.status_code == 422


def test_untrusted_browser_origin_is_blocked(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/projects",
            json={"name": "Should not be created"},
            headers={"Origin": "https://example.invalid"},
        )
    assert response.status_code == 403


def test_import_video_records_metadata_and_delete_removes_file(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda path: {
            "duration_seconds": 12.5,
            "width": 1920,
            "height": 1080,
            "video_codec": "h264",
            "audio_codec": "aac",
        },
    )

    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Import test"}).json()
        response = client.post(
            f"/api/v1/projects/{project['id']}/media",
            files={"file": ("source.mp4", b"local test bytes", "video/mp4")},
        )
        assert response.status_code == 201
        media = response.json()
        assert media["original_name"] == "source.mp4"
        assert media["duration_seconds"] == 12.5
        assert media["width"] == 1920
        assert len(media["sha256"]) == 64

        listed = client.get(f"/api/v1/projects/{project['id']}/media")
        assert [item["id"] for item in listed.json()] == [media["id"]]

        stored = next((tmp_path / "media" / project["id"]).iterdir())
        assert stored.is_file()

        deleted = client.delete(f"/api/v1/projects/{project['id']}")
        assert deleted.status_code == 204
        assert not (tmp_path / "media" / project["id"]).exists()


def test_import_rejects_unsupported_extension(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Import test"}).json()
        response = client.post(
            f"/api/v1/projects/{project['id']}/media",
            files={"file": ("script.txt", b"not video", "text/plain")},
        )
    assert response.status_code == 415


def test_media_request_limit_rejects_oversized_content_length(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    from app.media import MAX_UPLOAD_BYTES

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/projects/nonexistent/media",
            files={"file": ("source.mp4", b"small body", "video/mp4")},
            headers={"content-length": str(MAX_UPLOAD_BYTES + 1024 * 1024 + 1)},
        )
    assert response.status_code == 413
