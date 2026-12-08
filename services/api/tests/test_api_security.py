import pytest
from fastapi.testclient import TestClient

from app.main import app
from desktop_entry import main as desktop_main, validate_packaged_api_token


def test_mutating_endpoint_requires_desktop_token_when_configured(monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_API_TOKEN", "a" * 64)
    client = TestClient(app)
    assert client.post("/api/v1/projects/restore").status_code == 401
    authorized = client.post(
        "/api/v1/projects/restore",
        headers={"Authorization": f"Bearer {'a' * 64}"},
    )
    assert authorized.status_code == 422


def test_reads_remain_available_to_player_without_mutation_token(monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_API_TOKEN", "b" * 64)
    assert TestClient(app).get("/api/v1/hardware").status_code == 200


def test_mutations_remain_available_for_direct_loopback_development(monkeypatch):
    monkeypatch.delenv("AI_VIDEO_STUDIO_API_TOKEN", raising=False)
    assert TestClient(app).post("/api/v1/projects/restore").status_code == 422


def test_packaged_entrypoint_rejects_missing_or_malformed_token(monkeypatch, capsys):
    monkeypatch.delenv("AI_VIDEO_STUDIO_API_TOKEN", raising=False)
    monkeypatch.setattr("desktop_entry.uvicorn.run", lambda *args, **kwargs: pytest.fail("API started"))
    assert desktop_main([]) == 2
    assert "token" in capsys.readouterr().err.lower()

    monkeypatch.setenv("AI_VIDEO_STUDIO_API_TOKEN", "not-a-token")
    assert desktop_main([]) == 2
    assert "not-a-token" not in capsys.readouterr().err


def test_packaged_entrypoint_starts_only_with_256_bit_hex_token(monkeypatch):
    calls = []
    monkeypatch.setenv("AI_VIDEO_STUDIO_API_TOKEN", "d" * 64)
    monkeypatch.setattr("desktop_entry.uvicorn.run", lambda *args, **kwargs: calls.append((args, kwargs)))
    assert desktop_main([]) == 0
    assert len(calls) == 1
    assert calls[0][1]["host"] == "127.0.0.1"


def test_packaged_token_validator_rejects_non_64_character_values():
    for token in (None, "", "a" * 63, "a" * 65, "g" * 64):
        with pytest.raises(ValueError):
            validate_packaged_api_token(token)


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
