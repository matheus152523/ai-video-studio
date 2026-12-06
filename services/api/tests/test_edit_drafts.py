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
        assert default.json()["fit_mode"] == "fit"
        assert default.json()["focal_x"] == 0.5
        assert default.json()["focal_y"] == 0.5

        saved = client.put(
            f"/api/v1/media/{media_id}/edit-draft",
            json={"start_seconds": 12.5, "end_seconds": 48.0, "aspect_ratio": "1:1", "fit_mode": "fill", "focal_x": 0.8, "focal_y": 0.25},
        )
        assert saved.status_code == 200
        assert saved.json()["saved"] is True
        assert saved.json()["start_seconds"] == 12.5

        restored = client.get(f"/api/v1/media/{media_id}/edit-draft")
        assert restored.status_code == 200
        assert restored.json()["start_seconds"] == 12.5
        assert restored.json()["end_seconds"] == 48.0
        assert restored.json()["aspect_ratio"] == "1:1"
        assert restored.json()["fit_mode"] == "fill"
        assert restored.json()["focal_x"] == 0.8
        assert restored.json()["focal_y"] == 0.25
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

def test_legacy_clip_tables_gain_default_aspect_ratio_without_recreating_data(tmp_path, monkeypatch):
    import sqlite3

    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    database_file = tmp_path / "studio.sqlite3"
    with sqlite3.connect(database_file) as connection:
        connection.executescript(
            """
            CREATE TABLE projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            INSERT INTO projects VALUES ('legacy-project', 'Legacy', '2026-01-01', '2026-01-01');
            CREATE TABLE clips (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                media_id TEXT NOT NULL,
                start_seconds REAL NOT NULL,
                end_seconds REAL NOT NULL,
                output_path TEXT NOT NULL UNIQUE,
                size_bytes INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE clip_drafts (
                media_id TEXT PRIMARY KEY,
                start_seconds REAL NOT NULL,
                end_seconds REAL NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )

    from app import database

    database.initialize_database()
    with database.connect() as connection:
        project_columns = {
            row["name"]: row for row in connection.execute("PRAGMA table_info(projects)")
        }
        legacy_project = connection.execute(
            "SELECT is_favorite, tags_json FROM projects WHERE id = 'legacy-project'"
        ).fetchone()
        clip_columns = {
            row["name"]: row for row in connection.execute("PRAGMA table_info(clips)")
        }
        draft_columns = {
            row["name"]: row for row in connection.execute("PRAGMA table_info(clip_drafts)")
        }
    assert project_columns["is_favorite"]["dflt_value"] == "0"
    assert project_columns["tags_json"]["dflt_value"] == "'[]'"
    assert tuple(legacy_project) == (0, "[]")
    assert clip_columns["aspect_ratio"]["dflt_value"] == "'original'"
    assert draft_columns["aspect_ratio"]["dflt_value"] == "'original'"
    assert clip_columns["fit_mode"]["dflt_value"] == "'fit'"
    assert clip_columns["focal_x"]["dflt_value"] == "0.5"
    assert clip_columns["focal_y"]["dflt_value"] == "0.5"
    assert draft_columns["fit_mode"]["dflt_value"] == "'fit'"
    assert draft_columns["focal_x"]["dflt_value"] == "0.5"
    assert draft_columns["focal_y"]["dflt_value"] == "0.5"
