from fastapi.testclient import TestClient

from app.main import app


def test_clip_edit_draft_autosave_persists_and_checks_source_bounds(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda path: {
            "duration_seconds": 90.0,
            "width": 1280,
            "height": 720,
            "video_codec": "h264",
            "audio_codec": "aac",
        },
    )

    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Draft test"}).json()
        media_response = client.post(
            f"/api/v1/projects/{project['id']}/media",
            files={"file": ("source.mp4", b"synthetic media", "video/mp4")},
        )
        assert media_response.status_code == 201
        media_id = media_response.json()["id"]

        default = client.get(f"/api/v1/media/{media_id}/edit-draft")
        assert default.status_code == 200
        assert default.json()["saved"] is False
        assert default.json()["start_seconds"] == 0
        assert default.json()["end_seconds"] == 30
        assert default.json()["aspect_ratio"] == "original"

        saved = client.put(
            f"/api/v1/media/{media_id}/edit-draft",
            json={"start_seconds": 12.5, "end_seconds": 48.0, "aspect_ratio": "1:1"},
        )
        assert saved.status_code == 200
        assert saved.json()["saved"] is True
        assert saved.json()["start_seconds"] == 12.5

        restored = client.get(f"/api/v1/media/{media_id}/edit-draft")
        assert restored.status_code == 200
        assert restored.json()["start_seconds"] == 12.5
        assert restored.json()["end_seconds"] == 48.0
        assert restored.json()["aspect_ratio"] == "1:1"
        assert restored.json()["saved"] is True

        out_of_bounds = client.put(
            f"/api/v1/media/{media_id}/edit-draft",
            json={"start_seconds": 80, "end_seconds": 91},
        )
        assert out_of_bounds.status_code == 422

        reversed_range = client.put(
            f"/api/v1/media/{media_id}/edit-draft",
            json={"start_seconds": 30, "end_seconds": 20},
        )
        assert reversed_range.status_code == 422
