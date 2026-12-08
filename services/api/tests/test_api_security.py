import io
import json
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import database
from desktop_entry import main as desktop_main, validate_packaged_api_token

from app.main import (
    API_SESSION_COOKIE,
    API_SESSION_TTL_SECONDS,
    API_TOKEN_ENV,
    DEV_AUTH_BYPASS_ENV,
    API_SESSIONS,
    app,
)

API_TOKEN = "a" * 64
ALLOWED_ORIGIN = "tauri://localhost"


@pytest.fixture
def authenticated_api_client(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setenv(API_TOKEN_ENV, API_TOKEN)
    monkeypatch.delenv(DEV_AUTH_BYPASS_ENV, raising=False)
    with TestClient(app, base_url="https://testserver") as client:
        yield client


def _create_session(client, token=API_TOKEN, origin=ALLOWED_ORIGIN):
    return client.post(
        "/api/v1/auth/session",
        headers={"Authorization": f"Bearer {token}", "Origin": origin},
    )


def test_only_health_is_available_without_authentication(monkeypatch):
    monkeypatch.delenv(API_TOKEN_ENV, raising=False)
    monkeypatch.delenv(DEV_AUTH_BYPASS_ENV, raising=False)
    with TestClient(app) as client:
        assert client.get("/api/v1/health").status_code == 200
        assert client.get("/api/v1/hardware").status_code == 503
        assert client.get("/api/v1/projects").status_code == 503
        assert client.get("/docs").status_code == 503


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/projects",
        "/api/v1/projects/project-id/media",
        "/api/v1/projects/project-id/clips",
        "/api/v1/projects/project-id/tasks",
        "/api/v1/transcriptions/transcript-id",
        "/api/v1/transcriptions/transcript-id/subtitles?format=srt",
        "/api/v1/media/media-id/file",
        "/api/v1/media/media-id/edit-draft",
        "/api/v1/clips/clip-id/preview",
        "/api/v1/clips/clip-id/file",
        "/api/v1/clips/clip-id/subtitles?format=vtt",
        "/api/v1/projects/project-id/backup",
        "/api/v1/hardware",
    ],
)
def test_sensitive_reads_require_an_authenticated_session(authenticated_api_client, path):
    response = authenticated_api_client.get(path)
    assert response.status_code == 401


def test_tauri_webview_can_read_authentication_errors_and_revoked_sessions(authenticated_api_client):
    headers = {"Origin": ALLOWED_ORIGIN}
    unauthenticated = authenticated_api_client.get("/api/v1/hardware", headers=headers)
    assert unauthenticated.status_code == 401
    assert unauthenticated.headers["access-control-allow-origin"] == ALLOWED_ORIGIN
    assert unauthenticated.headers["access-control-allow-credentials"] == "true"

    assert _create_session(authenticated_api_client).status_code == 201
    assert authenticated_api_client.delete("/api/v1/auth/session", headers=headers).status_code == 204
    revoked = authenticated_api_client.get("/api/v1/hardware", headers=headers)
    assert revoked.status_code == 401
    assert revoked.headers["access-control-allow-origin"] == ALLOWED_ORIGIN


def test_mutations_require_an_authenticated_session_before_validation(authenticated_api_client):
    response = authenticated_api_client.post("/api/v1/projects/restore")
    assert response.status_code == 401


def test_master_token_alone_does_not_authenticate_resource_reads_or_mutations(
    authenticated_api_client,
):
    headers = {
        "Authorization": f"Bearer {API_TOKEN}",
        "Origin": ALLOWED_ORIGIN,
    }

    assert authenticated_api_client.get("/api/v1/hardware", headers=headers).status_code == 401
    assert authenticated_api_client.post(
        "/api/v1/projects/restore",
        headers=headers,
        json={},
    ).status_code == 401


def test_bootstrap_rejects_malformed_credentials_and_untrusted_origins(authenticated_api_client):
    for authorization in ("", "Basic " + API_TOKEN, "Bearer malformed", "Bearer " + "b" * 64):
        headers = {"Origin": ALLOWED_ORIGIN}
        if authorization:
            headers["Authorization"] = authorization
        assert authenticated_api_client.post("/api/v1/auth/session", headers=headers).status_code == 401

    assert _create_session(authenticated_api_client, origin="https://attacker.example").status_code == 403
    assert _create_session(authenticated_api_client, origin="").status_code == 403


def test_invalid_configured_token_fails_closed(authenticated_api_client, monkeypatch):
    monkeypatch.setenv(API_TOKEN_ENV, "g" * 64)
    response = authenticated_api_client.post(
        "/api/v1/auth/session",
        headers={"Authorization": "Bearer " + ("g" * 64), "Origin": ALLOWED_ORIGIN},
    )
    assert response.status_code == 503
    assert authenticated_api_client.get("/api/v1/projects").status_code == 503


def test_session_cookie_is_http_only_secure_and_rotates_then_revokes(authenticated_api_client):
    created = _create_session(authenticated_api_client)
    assert created.status_code == 201
    assert created.json() == {"expires_in": API_SESSION_TTL_SECONDS}
    cookie_header = created.headers["set-cookie"].lower()
    assert "httponly" in cookie_header
    assert "secure" in cookie_header
    assert "samesite=none" in cookie_header
    assert API_TOKEN not in created.headers["set-cookie"]
    assert API_TOKEN not in str(created.request.url)

    old_token = authenticated_api_client.cookies.get(API_SESSION_COOKIE)
    assert authenticated_api_client.get("/api/v1/projects").status_code == 200

    renewed = authenticated_api_client.post(
        "/api/v1/auth/session/renew",
        headers={"Origin": ALLOWED_ORIGIN},
    )
    assert renewed.status_code == 200
    new_token = authenticated_api_client.cookies.get(API_SESSION_COOKIE)
    assert new_token and new_token != old_token

    authenticated_api_client.cookies.clear()
    authenticated_api_client.cookies.set(API_SESSION_COOKIE, old_token)
    assert authenticated_api_client.get("/api/v1/projects").status_code == 401
    authenticated_api_client.cookies.clear()
    authenticated_api_client.cookies.set(API_SESSION_COOKIE, new_token)
    assert authenticated_api_client.get("/api/v1/projects").status_code == 200

    revoked = authenticated_api_client.delete(
        "/api/v1/auth/session",
        headers={"Origin": ALLOWED_ORIGIN},
    )
    assert revoked.status_code == 204
    assert authenticated_api_client.get("/api/v1/projects").status_code == 401


def test_malformed_sessions_and_untrusted_or_missing_write_origins_are_rejected(
    authenticated_api_client
):
    assert _create_session(authenticated_api_client).status_code == 201
    valid_token = authenticated_api_client.cookies.get(API_SESSION_COOKIE)
    authenticated_api_client.cookies.clear()
    authenticated_api_client.cookies.set(API_SESSION_COOKIE, "malformed")
    assert authenticated_api_client.get("/api/v1/projects").status_code == 401

    authenticated_api_client.cookies.clear()
    authenticated_api_client.cookies.set(API_SESSION_COOKIE, valid_token)
    assert authenticated_api_client.get(
        "/api/v1/projects",
        headers={"Origin": "https://attacker.example"},
    ).status_code == 403
    assert authenticated_api_client.post(
        "/api/v1/projects",
        json={"name": "Missing origin"},
    ).status_code == 403


def test_expired_sessions_are_rejected_and_can_be_recreated(authenticated_api_client, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(API_SESSIONS, "_now", lambda: clock[0])
    assert _create_session(authenticated_api_client).status_code == 201
    clock[0] += API_SESSION_TTL_SECONDS + 1
    assert authenticated_api_client.get("/api/v1/projects").status_code == 401

    assert _create_session(authenticated_api_client).status_code == 201


def test_sessions_are_revoked_when_the_api_lifespan_restarts(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setenv(API_TOKEN_ENV, API_TOKEN)
    monkeypatch.delenv(DEV_AUTH_BYPASS_ENV, raising=False)
    with TestClient(app, base_url="https://testserver") as client:
        assert _create_session(client).status_code == 201
        stale_token = client.cookies.get(API_SESSION_COOKIE)

    with TestClient(app, base_url="https://testserver") as restarted:
        restarted.cookies.set(API_SESSION_COOKIE, stale_token)
        assert restarted.get("/api/v1/projects").status_code == 401
        restarted.cookies.clear()
        assert _create_session(restarted).status_code == 201
        assert restarted.get("/api/v1/projects").status_code == 200


def test_authenticated_range_subtitles_clip_and_backup_downloads(
    authenticated_api_client, monkeypatch, tmp_path
):
    source_bytes = b"synthetic authorized source bytes"
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda path: {
            "duration_seconds": 4.0,
            "width": 640,
            "height": 360,
            "video_codec": "h264",
            "audio_codec": "aac",
        },
    )
    assert _create_session(authenticated_api_client).status_code == 201
    project_response = authenticated_api_client.post(
        "/api/v1/projects",
        json={"name": "Range and backup test"},
        headers={"Origin": ALLOWED_ORIGIN},
    )
    assert project_response.status_code == 201
    project = project_response.json()
    imported = authenticated_api_client.post(
        f"/api/v1/projects/{project['id']}/media",
        files={"file": ("source.mp4", source_bytes, "video/mp4")},
        headers={"Origin": ALLOWED_ORIGIN},
    )
    assert imported.status_code == 201
    media = imported.json()

    ranged = authenticated_api_client.get(
        f"/api/v1/media/{media['id']}/file",
        headers={"Origin": ALLOWED_ORIGIN, "Range": "bytes=2-7"},
    )
    assert ranged.status_code == 206
    assert ranged.content == source_bytes[2:8]
    assert ranged.headers["content-range"].startswith("bytes 2-7/")

    transcript_id = "authenticated-transcript"
    clip_id = "authenticated-clip"
    clip_bytes = b"synthetic exported clip bytes"
    clip_path = tmp_path / "exports" / project["id"] / f"{clip_id}.mp4"
    clip_path.parent.mkdir(parents=True, exist_ok=True)
    clip_path.write_bytes(clip_bytes)
    alignment = {
        "contract_version": "media-presentation-v1",
        "canonical_domain": "player_presentation_seconds",
        "media_origin_seconds": 0.0,
        "media_origin_basis": "synthetic_fixture",
        "audio_offset_seconds": 0.0,
        "video_offset_seconds": 0.0,
        "transcript_offset_seconds": 0.0,
        "transcript_timestamp_basis": "synthetic_fixture",
        "streams": {},
    }
    with database.connect() as connection:
        connection.execute(
            "UPDATE media SET timeline_alignment_json = ? WHERE id = ?",
            (json.dumps(alignment), media["id"]),
        )
        connection.execute(
            """INSERT INTO transcriptions (
                id, media_id, language, language_probability, model_name, segments_json, created_at
            ) VALUES (?, ?, 'en', 1.0, 'synthetic', ?, '2026-12-08T00:00:00+00:00')""",
            (
                transcript_id,
                media["id"],
                json.dumps([{"start": 0.5, "end": 1.5, "text": "Synthetic caption", "words": []}]),
            ),
        )
        connection.execute(
            """INSERT INTO clips (
                id, project_id, media_id, start_seconds, end_seconds,
                output_path, size_bytes, created_at
            ) VALUES (?, ?, ?, 0.5, 1.5, ?, ?, '2026-12-08T00:00:00+00:00')""",
            (clip_id, project["id"], media["id"], str(clip_path), len(clip_bytes)),
        )

    subtitles = authenticated_api_client.get(
        f"/api/v1/transcriptions/{transcript_id}/subtitles?format=srt"
    )
    assert subtitles.status_code == 200
    assert "Synthetic caption" in subtitles.text
    assert "00:00:00,500 --> 00:00:01,500" in subtitles.text

    clip_subtitles = authenticated_api_client.get(
        f"/api/v1/clips/{clip_id}/subtitles?format=vtt"
    )
    assert clip_subtitles.status_code == 200
    assert clip_subtitles.text.startswith("WEBVTT\n")
    assert "Synthetic caption" in clip_subtitles.text
    assert "00:00:00.000 --> 00:00:01.000" in clip_subtitles.text

    clip_download = authenticated_api_client.get(f"/api/v1/clips/{clip_id}/file")
    assert clip_download.status_code == 200
    assert clip_download.content == clip_bytes
    assert "attachment" in clip_download.headers["content-disposition"]
    ranged_clip = authenticated_api_client.get(
        f"/api/v1/clips/{clip_id}/file",
        headers={"Range": "bytes=3-9"},
    )
    assert ranged_clip.status_code == 206
    assert ranged_clip.content == clip_bytes[3:10]

    backup = authenticated_api_client.get(f"/api/v1/projects/{project['id']}/backup")
    assert backup.status_code == 200
    assert backup.headers["content-type"].startswith("application/zip")
    with zipfile.ZipFile(io.BytesIO(backup.content)) as archive:
        names = archive.namelist()
        assert any(name.startswith(f"media/{media['id']}/") for name in names)
        assert f"clips/{clip_id}.mp4" in names
    with database.connect() as connection:
        source_path = connection.execute(
            "SELECT stored_path FROM media WHERE id = ?", (media["id"],)
        ).fetchone()["stored_path"]
    assert Path(source_path).read_bytes() == source_bytes


def test_cors_preflight_allows_only_configured_origins_with_credentials(
    authenticated_api_client
):
    allowed = authenticated_api_client.options(
        "/api/v1/media/media-id/edit-draft",
        headers={
            "Origin": ALLOWED_ORIGIN,
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == ALLOWED_ORIGIN
    assert allowed.headers["access-control-allow-credentials"] == "true"
    assert "authorization" in allowed.headers["access-control-allow-headers"].lower()

    rejected = authenticated_api_client.options(
        "/api/v1/media/media-id/edit-draft",
        headers={
            "Origin": "https://attacker.example",
            "Access-Control-Request-Method": "PUT",
        },
    )
    assert rejected.status_code == 403


def test_explicit_development_bypass_is_loopback_only(monkeypatch):
    monkeypatch.delenv(API_TOKEN_ENV, raising=False)
    monkeypatch.setenv(DEV_AUTH_BYPASS_ENV, "1")
    with TestClient(app, client=("127.0.0.1", 50000)) as local_client:
        assert local_client.get("/api/v1/projects").status_code == 200
    with TestClient(app, client=("192.0.2.1", 50000)) as remote_client:
        assert remote_client.get("/api/v1/projects").status_code == 503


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
