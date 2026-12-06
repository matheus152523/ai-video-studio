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
