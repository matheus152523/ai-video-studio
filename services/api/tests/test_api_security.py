from fastapi.testclient import TestClient

from app.main import app


def test_mutating_endpoint_requires_desktop_token_when_configured(monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_API_TOKEN", "a" * 64)
    client = TestClient(app)

    denied = client.post("/api/v1/projects/restore")
    assert denied.status_code == 401

    # The auth check runs before request validation or any project mutation.
    authorized = client.post(
        "/api/v1/projects/restore",
        headers={"Authorization": f"Bearer {'a' * 64}"},
    )
    assert authorized.status_code == 422


def test_reads_remain_available_to_player_without_mutation_token(monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_API_TOKEN", "b" * 64)
    response = TestClient(app).get("/api/v1/hardware")
    assert response.status_code == 200


def test_mutations_remain_available_for_direct_loopback_development(monkeypatch):
    monkeypatch.delenv("AI_VIDEO_STUDIO_API_TOKEN", raising=False)
    response = TestClient(app).post("/api/v1/projects/restore")
    assert response.status_code == 422



def test_cors_preflight_allows_authenticated_draft_saves(monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_API_TOKEN", "c" * 64)
    response = TestClient(app).options(
        "/api/v1/media/example/edit-draft",
        headers={
            "Origin": "tauri://localhost",
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )

    assert response.status_code == 200
    assert "PUT" in response.headers["access-control-allow-methods"]
    assert "authorization" in response.headers["access-control-allow-headers"].lower()
