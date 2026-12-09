import hashlib
import threading
import time
from pathlib import Path

from fastapi.testclient import TestClient

from app import database, transcription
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


def test_project_backup_contains_local_media_and_manifest(tmp_path, monkeypatch):
    import io
    import json
    import zipfile

    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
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

    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Backup test"}).json()
        imported = client.post(
            f"/api/v1/projects/{project['id']}/media",
            files={"file": ("source.mp4", b"authorized local media", "video/mp4")},
        )
        assert imported.status_code == 201
        media = imported.json()
        with database.connect() as connection:
            connection.execute(
                """
                INSERT INTO transcriptions (
                    id, media_id, language, language_probability, model_name, segments_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "backup-transcript", media["id"], "en", 0.99, "local-test",
                    '[{"start":0.0,"end":1.0,"text":"Local words","words":[]}]',
                    "2026-01-01T00:00:00+00:00",
                ),
            )

        response = client.get(f"/api/v1/projects/{project['id']}/backup")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("application/zip")
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            names = archive.namelist()
            assert any(name.startswith(f"media/{media['id']}/") for name in names)
            manifest = json.loads(archive.read("manifest.json"))
            assert manifest["project"]["name"] == "Backup test"
            assert manifest["media"][0]["sha256"] == media["sha256"]
            assert manifest["transcriptions"][0]["segments"][0]["text"] == "Local words"
            assert str(tmp_path) not in archive.read("manifest.json").decode("utf-8")


def test_project_backup_rejects_paths_outside_local_data(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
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

    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Unsafe path"}).json()
        imported = client.post(
            f"/api/v1/projects/{project['id']}/media",
            files={"file": ("source.mp4", b"local media", "video/mp4")},
        ).json()
        with database.connect() as connection:
            connection.execute(
                "UPDATE media SET stored_path = ? WHERE id = ?",
                (str(tmp_path.parent / "outside.mp4"), imported["id"]),
            )
        response = client.get(f"/api/v1/projects/{project['id']}/backup")
        assert response.status_code == 409


def test_project_backup_round_trips_through_restore(tmp_path, monkeypatch):
    import io
    import json
    import zipfile

    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda path: {
            "duration_seconds": 4.0, "width": 640, "height": 360,
            "video_codec": "h264", "audio_codec": "aac",
        },
    )
    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Round trip"}).json()
        collection = client.post("/api/v1/collections", json={"name": "Campaign"}).json()
        attached = client.post(f"/api/v1/collections/{collection['id']}/projects/{project['id']}")
        assert attached.status_code == 204
        assert client.post(f"/api/v1/collections/{collection['id']}/projects/{project['id']}").status_code == 204
        organized = client.patch(
            f"/api/v1/projects/{project['id']}",
            json={"is_favorite": True, "is_archived": True, "tags": ["review", "release"]},
        )
        assert organized.status_code == 200
        assert organized.json()["is_archived"] is True
        media = client.post(
            f"/api/v1/projects/{project['id']}/media",
            files={"file": ("source.mp4", b"authorized source bytes", "video/mp4")},
        ).json()
        clip_bytes = b"restored clip bytes"
        clip_path = tmp_path / "exports" / project["id"] / "roundtrip-clip.mp4"
        clip_path.parent.mkdir(parents=True, exist_ok=True)
        clip_path.write_bytes(clip_bytes)
        with database.connect() as connection:
            connection.execute(
                """INSERT INTO clips (
                    id, project_id, media_id, start_seconds, end_seconds, aspect_ratio,
                    fit_mode, focal_x, focal_y, output_path, size_bytes, created_at, segments_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                ("roundtrip-clip", project["id"], media["id"], 0.5, 2.0, "9:16", "fill", 0.8, 0.25,
                 str(clip_path), len(clip_bytes), "2026-01-01T00:00:00+00:00", None),
            )
            connection.execute(
                """INSERT INTO transcriptions (
                    id, media_id, language, language_probability, model_name, segments_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                ("roundtrip-transcript", media["id"], "en", 0.99, "test-model",
                 '[{"start":0.0,"end":1.0,"text":"Restored words","words":[]}]', "2026-01-01T00:00:00+00:00"),
            )
            connection.execute(
                """INSERT INTO transcript_segment_edit_history
                   (transcription_id, segment_index, revision, text, created_at)
                   VALUES (?, 0, 0, ?, ?), (?, 0, 1, ?, ?)""",
                ("roundtrip-transcript", "Original text", "2026-01-01T00:00:00+00:00",
                 "roundtrip-transcript", "Restored words", "2026-01-01T00:01:00+00:00"),
            )
            connection.execute(
                """INSERT INTO transcript_segment_edit_state
                   (transcription_id, segment_index, current_revision) VALUES (?, 0, 1)""",
                ("roundtrip-transcript",),
            )
            connection.execute(
                """INSERT INTO clip_drafts (media_id, start_seconds, end_seconds, aspect_ratio, fit_mode, focal_x, focal_y, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (media["id"], 0.5, 2.0, "9:16", "fill", 0.8, 0.25, "2026-01-01T00:00:00+00:00"),
            )
        backup = client.get(f"/api/v1/projects/{project['id']}/backup")
        assert backup.status_code == 200
        restored = client.post(
            "/api/v1/projects/restore",
            files={"file": ("project.zip", backup.content, "application/zip")},
        )
        assert restored.status_code == 201, restored.text
        restored_project = restored.json()
        assert restored_project["id"] != project["id"]
        assert restored_project["name"] == "Round trip (restored)"
        assert restored_project["is_favorite"] is True
        assert restored_project["is_archived"] is True
        assert restored_project["tags"] == ["review", "release"]
        restored_collections = client.get("/api/v1/collections").json()
        assert len(restored_collections) == 1
        assert restored_project["id"] in restored_collections[0]["project_ids"]
        unarchived = client.patch(f"/api/v1/projects/{restored_project['id']}", json={"is_archived": False})
        assert unarchived.status_code == 200
        assert unarchived.json()["is_archived"] is False
        media_response = client.get(f"/api/v1/projects/{restored_project['id']}/media")
        assert len(media_response.json()) == 1
        restored_media = media_response.json()[0]
        assert restored_media["id"] != media["id"]
        assert client.get(f"/api/v1/media/{restored_media['id']}/file").content == b"authorized source bytes"
        transcripts = client.get(f"/api/v1/projects/{restored_project['id']}/transcriptions").json()
        assert transcripts[0]["segments"][0]["text"] == "Restored words"
        restored_history = client.get(f"/api/v1/transcriptions/{transcripts[0]['id']}/edit-history").json()
        assert restored_history[0]["can_undo"] is True
        assert [item["text"] for item in restored_history[0]["revisions"]] == ["Original text", "Restored words"]
        restored_undo = client.post(f"/api/v1/transcriptions/{transcripts[0]['id']}/segments/0/undo")
        assert restored_undo.status_code == 200
        assert restored_undo.json()["segments"][0]["text"] == "Original text"
        restored_clips = client.get(f"/api/v1/projects/{restored_project['id']}/clips").json()
        assert len(restored_clips) == 1
        assert restored_clips[0]["aspect_ratio"] == "9:16"
        assert (restored_clips[0]["fit_mode"], restored_clips[0]["focal_x"], restored_clips[0]["focal_y"]) == ("fill", 0.8, 0.25)
        assert client.get(f"/api/v1/clips/{restored_clips[0]['id']}/file").content == clip_bytes
        with database.connect() as connection:
            draft = connection.execute(
                "SELECT start_seconds, end_seconds, aspect_ratio, fit_mode, focal_x, focal_y FROM clip_drafts WHERE media_id = ?",
                (restored_media["id"],),
            ).fetchone()
        assert tuple(draft) == (0.5, 2.0, "9:16", "fill", 0.8, 0.25)


def test_project_restore_rejects_unsafe_zip_entries(tmp_path, monkeypatch):
    import io
    import zipfile

    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    archive_bytes = io.BytesIO()
    with zipfile.ZipFile(archive_bytes, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr("manifest.json", "{}")
        archive.writestr("../escape.txt", b"no")
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/projects/restore",
            files={"file": ("unsafe.zip", archive_bytes.getvalue(), "application/zip")},
        )
        assert response.status_code == 422
        assert client.get("/api/v1/projects").json() == []
        assert not (tmp_path.parent / "escape.txt").exists()


def test_project_backup_checks_export_integrity_and_accepts_legacy_backups(tmp_path, monkeypatch):
    import io
    import json
    import zipfile

    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda path: {
            "duration_seconds": 4.0, "width": 640, "height": 360,
            "video_codec": "h264", "audio_codec": "aac",
        },
    )
    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Integrity test"}).json()
        media = client.post(
            f"/api/v1/projects/{project['id']}/media",
            files={"file": ("source.mp4", b"synthetic source bytes", "video/mp4")},
        ).json()
        clip_bytes = b"synthetic export bytes"
        clip_path = tmp_path / "exports" / project["id"] / "clip.mp4"
        clip_path.parent.mkdir(parents=True, exist_ok=True)
        clip_path.write_bytes(clip_bytes)
        with database.connect() as connection:
            connection.execute(
                """INSERT INTO clips (
                    id, project_id, media_id, start_seconds, end_seconds,
                    output_path, size_bytes, created_at
                ) VALUES (?, ?, ?, 0, 1, ?, ?, '2026-12-08T00:00:00+00:00')""",
                ("integrity-clip", project["id"], media["id"], str(clip_path), len(clip_bytes)),
            )

        backup = client.get(f"/api/v1/projects/{project['id']}/backup")
        assert backup.status_code == 200
        with zipfile.ZipFile(io.BytesIO(backup.content)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            assert manifest["clips"][0]["sha256"] == hashlib.sha256(clip_bytes).hexdigest()
            names = archive.namelist()
            corrupted_clip = bytearray(archive.read("clips/integrity-clip.mp4"))
            corrupted_clip[0] ^= 1
            corrupted = io.BytesIO()
            with zipfile.ZipFile(corrupted, "w", compression=zipfile.ZIP_STORED) as target:
                for name in names:
                    target.writestr(
                        name,
                        bytes(corrupted_clip) if name == "clips/integrity-clip.mp4" else archive.read(name),
                    )

        rejected = client.post(
            "/api/v1/projects/restore",
            files={"file": ("corrupted.zip", corrupted.getvalue(), "application/zip")},
        )
        assert rejected.status_code == 422
        assert "checksum" in rejected.json()["detail"].lower()
        with database.connect() as connection:
            assert connection.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 1
            assert connection.execute("SELECT COUNT(*) FROM clips").fetchone()[0] == 1
        assert not list((tmp_path / "backups").glob("restore-*"))

        with zipfile.ZipFile(io.BytesIO(backup.content)) as archive:
            legacy_manifest = json.loads(archive.read("manifest.json"))
            legacy_manifest["clips"][0].pop("sha256")
            legacy = io.BytesIO()
            with zipfile.ZipFile(legacy, "w", compression=zipfile.ZIP_STORED) as target:
                for name in archive.namelist():
                    payload = (
                        json.dumps(legacy_manifest).encode("utf-8")
                        if name == "manifest.json"
                        else archive.read(name)
                    )
                    target.writestr(name, payload)

        legacy_restored = client.post(
            "/api/v1/projects/restore",
            files={"file": ("legacy.zip", legacy.getvalue(), "application/zip")},
        )
        assert legacy_restored.status_code == 201, legacy_restored.text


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


def test_preview_and_render_clip_from_synthetic_video(tmp_path, monkeypatch):
    import shutil
    import subprocess

    import pytest

    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("FFmpeg and ffprobe are required for the media integration check.")

    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    source = tmp_path / "synthetic.mp4"
    subprocess.run(
        [
            ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=red:s=80x90:r=12:d=2",
            "-f", "lavfi", "-i", "color=c=blue:s=80x90:r=12:d=2",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=2",
            "-filter_complex", "[0:v][1:v]hstack=inputs=2[v]",
            "-map", "[v]", "-map", "2:a:0", "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", str(source),
        ],
        check=True,
        capture_output=True,
    )
    selected_source_digest = hashlib.sha256(source.read_bytes()).digest()

    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Render test"}).json()
        imported = client.post(
            f"/api/v1/projects/{project['id']}/media",
            files={"file": ("synthetic.mp4", source.read_bytes(), "video/mp4")},
        )
        assert imported.status_code == 201
        media = imported.json()
        with database.connect() as connection:
            stored_source_path = Path(connection.execute(
                "SELECT stored_path FROM media WHERE id = ?", (media["id"],)
            ).fetchone()["stored_path"])
        stored_source_digest = hashlib.sha256(stored_source_path.read_bytes()).digest()

        captions_without_transcript = client.post(
            f"/api/v1/projects/{project['id']}/media/{media['id']}/clips",
            json={"start_seconds": 0.1, "end_seconds": 0.4, "burn_captions": True, "caption_word_highlight": True, "caption_font_size": 72, "caption_position": "top", "caption_color": "#00FF00", "caption_highlight_color": "#FF00FF", "audio_media_id": media["id"], "audio_start_seconds": 0.2, "audio_gain": 0.35, "source_audio_gain": 0.75},
        )
        assert captions_without_transcript.status_code == 422

        preview = client.get(f"/api/v1/media/{media['id']}/file")
        assert preview.status_code == 200
        assert len(preview.content) > 0

        exported = client.post(
            f"/api/v1/projects/{project['id']}/media/{media['id']}/clips",
            json={"start_seconds": 0.5, "end_seconds": 1.5},
        )
        assert exported.status_code == 201, exported.text
        clip = exported.json()
        assert clip["duration_seconds"] == 1.0
        assert clip["size_bytes"] > 0

        listed = client.get(f"/api/v1/projects/{project['id']}/clips")
        assert [item["id"] for item in listed.json()] == [clip["id"]]

        vertical = client.post(
            f"/api/v1/projects/{project['id']}/media/{media['id']}/clips",
            json={"start_seconds": 0.5, "end_seconds": 1.5, "aspect_ratio": "9:16"},
        )
        assert vertical.status_code == 201, vertical.text
        assert vertical.json()["aspect_ratio"] == "9:16"
        with database.connect() as connection:
            vertical_row = connection.execute(
                "SELECT output_path FROM clips WHERE id = ?", (vertical.json()["id"],)
            ).fetchone()
        from app.media import probe_video
        vertical_meta = probe_video(Path(vertical_row["output_path"]))
        assert (vertical_meta["width"], vertical_meta["height"]) == (720, 1280)

        fast_clip = client.post(
            f"/api/v1/projects/{project['id']}/media/{media['id']}/clips",
            json={"start_seconds": 0.5, "end_seconds": 1.5, "playback_speed": 2},
        )
        assert fast_clip.status_code == 201, fast_clip.text
        assert fast_clip.json()["duration_seconds"] == 0.5
        with database.connect() as connection:
            fast_path = connection.execute("SELECT output_path FROM clips WHERE id = ?", (fast_clip.json()["id"],)).fetchone()["output_path"]
        fast_meta = probe_video(Path(fast_path))
        assert abs(fast_meta["duration_seconds"] - 0.5) < 0.1

        compact_clip = client.post(
            f"/api/v1/projects/{project['id']}/media/{media['id']}/clips",
            json={"start_seconds": 0.5, "end_seconds": 1.5, "quality_preset": "compact"},
        )
        assert compact_clip.status_code == 201, compact_clip.text
        assert compact_clip.json()["quality_preset"] == "compact"

        filled = client.post(
            f"/api/v1/projects/{project['id']}/media/{media['id']}/clips",
            json={"start_seconds": 0.5, "end_seconds": 1.5, "aspect_ratio": "9:16", "fit_mode": "fill", "focal_x": 1, "focal_y": 0.25},
        )
        assert filled.status_code == 201, filled.text
        assert (filled.json()["fit_mode"], filled.json()["focal_x"], filled.json()["focal_y"]) == ("fill", 1, 0.25)
        with database.connect() as connection:
            filled_row = connection.execute("SELECT output_path FROM clips WHERE id = ?", (filled.json()["id"],)).fetchone()
        filled_meta = probe_video(Path(filled_row["output_path"]))
        assert (filled_meta["width"], filled_meta["height"]) == (720, 1280)
        filled_left = client.post(
            f"/api/v1/projects/{project['id']}/media/{media['id']}/clips",
            json={"start_seconds": 0.5, "end_seconds": 1.5, "aspect_ratio": "9:16", "fit_mode": "fill", "focal_x": 0, "focal_y": 0.25},
        )
        assert filled_left.status_code == 201, filled_left.text

        def center_pixel(clip_id):
            with database.connect() as connection:
                path = connection.execute("SELECT output_path FROM clips WHERE id = ?", (clip_id,)).fetchone()["output_path"]
            return subprocess.run(
                [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-i", path,
                 "-vf", "format=rgb24,crop=1:1:360:640", "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"],
                check=True, capture_output=True,
            ).stdout

        left_rgb = center_pixel(filled_left.json()["id"])
        right_rgb = center_pixel(filled.json()["id"])
        assert len(left_rgb) == 3 and len(right_rgb) == 3
        assert left_rgb[0] > left_rgb[2] + 100
        assert right_rgb[2] > right_rgb[0] + 100
        invalid_crossfade = client.post(
            f"/api/v1/projects/{project['id']}/media/{media['id']}/montages",
            json={
                "segments": [
                    {"start_seconds": 1.0, "end_seconds": 1.4},
                    {"start_seconds": 0.1, "end_seconds": 0.5},
                ],
                "transition": "crossfade",
                "transition_duration_seconds": 0.4,
            },
        )
        assert invalid_crossfade.status_code == 422

        montage = client.post(
            f"/api/v1/projects/{project['id']}/media/{media['id']}/montages",
            json={
                "segments": [
                    {"start_seconds": 1.0, "end_seconds": 1.4},
                    {"start_seconds": 0.1, "end_seconds": 0.5},
                ],
                "aspect_ratio": "original",
                "playback_speed": 2,
                "transition": "crossfade",
                "transition_duration_seconds": 0.1,
            },
        )
        assert montage.status_code == 201, montage.text
        montage_payload = montage.json()
        assert len(montage_payload["segments"]) == 2
        assert abs(montage_payload["duration_seconds"] - 0.35) < 0.05
        assert montage_payload["transition"] == "crossfade"
        assert montage_payload["transition_duration_seconds"] == 0.1
        montage_download = client.get(f"/api/v1/clips/{montage_payload['id']}/file")
        assert montage_download.status_code == 200
        assert len(montage_download.content) == montage_payload["size_bytes"]
        preview = client.get(f"/api/v1/clips/{montage_payload['id']}/preview")
        assert preview.status_code == 200
        assert preview.headers["content-type"].startswith("video/mp4")
        assert "inline" in preview.headers["content-disposition"]
        assert preview.content == montage_download.content
        with database.connect() as connection:
            connection.execute(
                """
                INSERT INTO transcriptions (
                    id, media_id, language, language_probability, model_name, segments_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "montage-caption-test", media["id"], "en", 0.99, "test-model",
                    '[{"start":0.1,"end":0.3,"text":"Opening","words":[{"start":0.1,"end":0.2,"text":"Open"},{"start":0.2,"end":0.3,"text":"ing"}]},'
                    '{"start":0.5,"end":0.6,"text":"Removed gap"},'
                    '{"start":1.1,"end":1.3,"text":"Ending","words":[{"start":1.1,"end":1.2,"text":"End"},{"start":1.2,"end":1.3,"text":"ing"}]}]',
                    "2026-01-01T00:00:00+00:00",
                ),
            )
        montage_srt = client.get(f"/api/v1/clips/{montage_payload['id']}/subtitles?format=srt")
        assert montage_srt.status_code == 200
        assert "00:00:00,050 --> 00:00:00,150" in montage_srt.text
        assert "00:00:00,150 --> 00:00:00,250" in montage_srt.text
        assert "Removed gap" not in montage_srt.text

        burned_clip = client.post(
            f"/api/v1/projects/{project['id']}/media/{media['id']}/clips",
            json={"start_seconds": 0.1, "end_seconds": 0.4, "playback_speed": 1.5, "burn_captions": True, "audio_media_id": media["id"], "audio_start_seconds": 0.2, "audio_gain": 0.35, "source_audio_gain": 0.75, "audio_timeline_start_seconds": 0.05, "audio_duration_seconds": 0.2, "audio_fade_in_seconds": 0.05, "audio_fade_out_seconds": 0.05},
        )
        assert burned_clip.status_code == 201, burned_clip.text
        burned_clip_download = client.get(f"/api/v1/clips/{burned_clip.json()['id']}/file")
        assert burned_clip_download.status_code == 200
        assert len(burned_clip_download.content) == burned_clip.json()["size_bytes"]

        burned_montage = client.post(
            f"/api/v1/projects/{project['id']}/media/{media['id']}/montages",
            json={
                "segments": [
                    {"start_seconds": 0.1, "end_seconds": 0.4},
                    {"start_seconds": 1.1, "end_seconds": 1.4},
                ],
                "burn_captions": True,
                "caption_word_highlight": True,
                "audio_media_id": media["id"],
                "audio_start_seconds": 0.1,
                "audio_gain": 0.25,
                "source_audio_gain": 0.8,
                "audio_timeline_start_seconds": 0.1,
                "audio_duration_seconds": 0.4,
                "audio_fade_in_seconds": 0.1,
                "audio_fade_out_seconds": 0.1,
            },
        )
        assert burned_montage.status_code == 201, burned_montage.text
        burned_montage_download = client.get(f"/api/v1/clips/{burned_montage.json()['id']}/file")
        assert burned_montage_download.status_code == 200
        assert len(burned_montage_download.content) == burned_montage.json()["size_bytes"]
        export_dir = tmp_path / "exports" / project["id"]
        assert not list(export_dir.glob("*.ass"))

        invalid_audio_position = client.post(
            f"/api/v1/projects/{project['id']}/media/{media['id']}/clips",
            json={"start_seconds": 0.1, "end_seconds": 0.4, "audio_media_id": media["id"], "audio_timeline_start_seconds": 0.31},
        )
        assert invalid_audio_position.status_code == 422
        invalid_caption_color = client.post(
            f"/api/v1/projects/{project['id']}/media/{media['id']}/clips",
            json={"start_seconds": 0.5, "end_seconds": 1.5, "caption_color": "red"},
        )
        assert invalid_caption_color.status_code == 422
        invalid_aspect = client.post(
            f"/api/v1/projects/{project['id']}/media/{media['id']}/clips",
            json={"start_seconds": 0.5, "end_seconds": 1.5, "aspect_ratio": "4:3"},
        )
        assert invalid_aspect.status_code == 422

        download = client.get(f"/api/v1/clips/{clip['id']}/file")
        assert download.status_code == 200
        assert len(download.content) == clip["size_bytes"]
        with database.connect() as connection:
            clip_path = Path(connection.execute(
                "SELECT output_path FROM clips WHERE id = ?", (clip["id"],)
            ).fetchone()["output_path"])
        assert clip_path.is_file()
        deleted_clip = client.delete(f"/api/v1/clips/{clip['id']}")
        assert deleted_clip.status_code == 204
        assert not clip_path.exists()
        assert client.get(f"/api/v1/clips/{clip['id']}/file").status_code == 404
        assert client.get(f"/api/v1/media/{media['id']}/file").status_code == 200
        assert hashlib.sha256(source.read_bytes()).digest() == selected_source_digest
        assert hashlib.sha256(stored_source_path.read_bytes()).digest() == stored_source_digest


def test_local_transcription_task_and_saved_transcript(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda path: {
            "duration_seconds": 2.0,
            "width": 160,
            "height": 90,
            "video_codec": "h264",
            "audio_codec": "aac",
            "timeline_alignment": {
                "contract_version": "media-presentation-v1",
                "canonical_domain": "player_presentation_seconds",
                "media_origin_seconds": 0.0,
                "media_origin_basis": "test fixture",
                "audio_offset_seconds": 0.0,
                "video_offset_seconds": 0.0,
                "transcript_offset_seconds": 0.0,
                "transcript_timestamp_basis": "test fixture",
                "streams": {"audio": None, "video": None},
            },
        },
    )
    monkeypatch.setattr("app.main.transcription_setup_error", lambda: None)

    def fake_transcribe(path, duration, on_progress):
        assert path.is_file()
        assert duration == 2.0
        on_progress(50)
        return {
            "language": "pt",
            "language_probability": 0.99,
            "model_name": "test-local-model",
            "segments": [
                {
                    "start": 0.0,
                    "end": 1.0,
                    "text": "Olá mundo.",
                    "words": [
                        {"start": 0.0, "end": 0.4, "text": "Olá"},
                        {"start": 0.5, "end": 1.0, "text": "mundo."},
                    ],
                }
            ],
        }

    monkeypatch.setattr("app.transcription.transcribe_media", fake_transcribe)

    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Transcript test"}).json()
        imported = client.post(
            f"/api/v1/projects/{project['id']}/media",
            files={"file": ("source.mp4", b"local test bytes", "video/mp4")},
        )
        assert imported.status_code == 201
        media = imported.json()

        started = client.post(
            f"/api/v1/projects/{project['id']}/media/{media['id']}/transcriptions"
        )
        assert started.status_code == 202
        task_id = started.json()["id"]

        for _ in range(100):
            task_response = client.get(f"/api/v1/tasks/{task_id}")
            assert task_response.status_code == 200
            task = task_response.json()
            if task["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.02)
        assert task["status"] == "completed", task
        assert task["progress"] == 100
        assert task["result_id"]

        transcripts = client.get(
            f"/api/v1/projects/{project['id']}/transcriptions"
        ).json()
        assert len(transcripts) == 1
        assert transcripts[0]["language"] == "pt"
        assert transcripts[0]["segments"][0]["text"] == "Olá mundo."
        assert len(transcripts[0]["segments"][0]["words"]) == 2

        fetched = client.get(f"/api/v1/transcriptions/{task['result_id']}")
        assert fetched.status_code == 200
        assert fetched.json()["model_name"] == "test-local-model"

        edited = client.patch(
            f"/api/v1/transcriptions/{task['result_id']}/segments/0",
            json={"text": "Bom dia."},
        )
        assert edited.status_code == 200
        assert edited.json()["segments"][0]["text"] == "Bom dia."
        assert edited.json()["segments"][0]["words"] == []

        srt = client.get(
            f"/api/v1/transcriptions/{task['result_id']}/subtitles?format=srt"
        )
        assert srt.status_code == 200
        assert "00:00:00,000 --> 00:00:01,000" in srt.text
        assert "Bom dia." in srt.text

        vtt = client.get(
            f"/api/v1/transcriptions/{task['result_id']}/subtitles?format=vtt"
        )
        assert vtt.status_code == 200
        assert vtt.text.startswith("WEBVTT\n")
        assert "00:00:00.000 --> 00:00:01.000" in vtt.text

        blank_edit = client.patch(
            f"/api/v1/transcriptions/{task['result_id']}/segments/0",
            json={"text": "   "},
        )
        assert blank_edit.status_code == 422


def test_running_transcription_stops_at_next_segment_boundary(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace

    import pytest

    model_directory = tmp_path / "model"
    model_directory.mkdir()
    (model_directory / "model.bin").write_bytes(b"synthetic model fixture")
    (model_directory / "config.json").write_text("{}", encoding="utf-8")
    (model_directory / "tokenizer.json").write_text("{}", encoding="utf-8")
    source = tmp_path / "source.mp4"
    source.write_bytes(b"synthetic")
    monkeypatch.setenv("AI_VIDEO_STUDIO_WHISPER_MODEL", str(model_directory))
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AI_VIDEO_STUDIO_FFMPEG", sys.executable)
    monkeypatch.setattr("app.transcription.setup_error", lambda: None)

    class FakeModel:
        def __init__(self, *args, **kwargs):
            pass

        def transcribe(self, *args, **kwargs):
            first = SimpleNamespace(start=0.0, end=1.0, text="First", words=[])
            second = SimpleNamespace(start=1.0, end=2.0, text="Second", words=[])
            return iter([first, second]), SimpleNamespace(language="en", language_probability=1.0)

    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=FakeModel))

    class FinishedProcess:
        returncode = 0

        def poll(self):
            return self.returncode

    def fake_ffmpeg(arguments, **kwargs):
        import wave

        with wave.open(str(arguments[-1]), "wb") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(16000)
            wav_file.writeframes(b"\x00\x00" * 160)
        return FinishedProcess()

    monkeypatch.setattr("app.transcription.subprocess.Popen", fake_ffmpeg)
    from app.transcription import LocalTranscriptionCancelled, transcribe_media

    with pytest.raises(LocalTranscriptionCancelled):
        transcribe_media(source, 2.0, lambda progress: progress > 0)


def test_transcription_requires_a_configured_local_model(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda path: {
            "duration_seconds": 2.0,
            "width": 160,
            "height": 90,
            "video_codec": "h264",
            "audio_codec": "aac",
        },
    )
    monkeypatch.setattr(
        "app.main.transcription_setup_error",
        lambda: "Set AI_VIDEO_STUDIO_WHISPER_MODEL to a local model directory.",
    )

    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Offline model"}).json()
        imported = client.post(
            f"/api/v1/projects/{project['id']}/media",
            files={"file": ("source.mp4", b"local test bytes", "video/mp4")},
        )
        media = imported.json()
        response = client.post(
            f"/api/v1/projects/{project['id']}/media/{media['id']}/transcriptions"
        )
        assert response.status_code == 503
        assert "AI_VIDEO_STUDIO_WHISPER_MODEL" in response.json()["detail"]

    with database.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 0


def test_queued_transcription_can_be_cancelled_without_starting(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from uuid import uuid4

    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda path: {
            "duration_seconds": 2.0,
            "width": 160,
            "height": 90,
            "video_codec": "h264",
            "audio_codec": "aac",
        },
    )

    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Cancel test"}).json()
        imported = client.post(
            f"/api/v1/projects/{project['id']}/media",
            files={"file": ("source.mp4", b"local test bytes", "video/mp4")},
        )
        media = imported.json()
        task_id = str(uuid4())
        timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with database.connect() as connection:
            connection.execute(
                """
                INSERT INTO tasks (
                    id, kind, project_id, media_id, status, progress, message,
                    created_at, updated_at
                ) VALUES (?, 'transcription', ?, ?, 'queued', 0, 'Waiting', ?, ?)
                """,
                (task_id, project["id"], media["id"], timestamp, timestamp),
            )

        cancelled = client.post(f"/api/v1/tasks/{task_id}/cancel")
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"
        listed = client.get(f"/api/v1/projects/{project['id']}/tasks")
        assert listed.status_code == 200
        assert any(task["id"] == task_id and task["status"] == "cancelled" for task in listed.json())

        from app.transcription import run_transcription_task

        run_transcription_task(task_id)
        with database.connect() as connection:
            transcript_count = connection.execute(
                "SELECT COUNT(*) FROM transcriptions"
            ).fetchone()[0]
        assert transcript_count == 0

        running_task_id = str(uuid4())
        with database.connect() as connection:
            connection.execute(
                """
                INSERT INTO tasks (
                    id, kind, project_id, media_id, status, progress, message,
                    created_at, updated_at
                ) VALUES (?, 'transcription', ?, ?, 'running', 20, 'Transcribing', ?, ?)
                """,
                (running_task_id, project["id"], media["id"], timestamp, timestamp),
            )
        pending_cancel = client.post(f"/api/v1/tasks/{running_task_id}/cancel")
        assert pending_cancel.status_code == 200
        assert pending_cancel.json()["status"] == "cancel_requested"
        assert "waiting" in pending_cancel.json()["message"].lower()


def test_transcription_worker_does_not_resurrect_a_task_cancelled_before_start(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from uuid import uuid4

    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda path: {
            "duration_seconds": 2.0,
            "width": 160,
            "height": 90,
            "video_codec": "h264",
            "audio_codec": "aac",
        },
    )
    task_selected = threading.Event()
    continue_worker = threading.Event()
    transcribed = []
    worker_errors = []
    original_connect = transcription.connect

    class CursorProxy:
        def __init__(self, cursor, query):
            self.cursor = cursor
            self.query = query

        def fetchone(self):
            row = self.cursor.fetchone()
            if (
                "SELECT id, project_id, media_id, status FROM tasks" in self.query
                and threading.current_thread().name == "transcription-worker"
            ):
                task_selected.set()
                if not continue_worker.wait(timeout=5):
                    raise TimeoutError("Test did not release transcription worker.")
            return row

        def __getattr__(self, name):
            return getattr(self.cursor, name)

    class ConnectionProxy:
        def __init__(self, connection):
            self.connection = connection

        def __enter__(self):
            self.connection.__enter__()
            return self

        def __exit__(self, *args):
            return self.connection.__exit__(*args)

        def execute(self, query, *args, **kwargs):
            cursor = self.connection.execute(query, *args, **kwargs)
            if (
                "SELECT id, project_id, media_id, status FROM tasks" in query
                and threading.current_thread().name == "transcription-worker"
            ):
                return CursorProxy(cursor, query)
            return cursor

        def __getattr__(self, name):
            return getattr(self.connection, name)

    def delayed_connect():
        return ConnectionProxy(original_connect())

    def fake_transcribe(path, duration, on_progress):
        transcribed.append(True)
        return {
            "language": "en",
            "language_probability": 1.0,
            "model_name": "synthetic",
            "segments": [{"start": 0.0, "end": 1.0, "text": "synthetic", "words": []}],
        }

    monkeypatch.setattr(transcription, "connect", delayed_connect)
    monkeypatch.setattr(transcription, "transcribe_media", fake_transcribe)

    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Cancel race"}).json()
        media = client.post(
            f"/api/v1/projects/{project['id']}/media",
            files={"file": ("source.mp4", b"synthetic source", "video/mp4")},
        ).json()
        task_id = str(uuid4())
        timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with database.connect() as connection:
            connection.execute(
                """INSERT INTO tasks (
                    id, kind, project_id, media_id, status, progress, message, created_at, updated_at
                ) VALUES (?, 'transcription', ?, ?, 'queued', 0, 'Waiting', ?, ?)""",
                (task_id, project["id"], media["id"], timestamp, timestamp),
            )

        def run_worker():
            try:
                transcription.run_transcription_task(task_id)
            except Exception as error:
                worker_errors.append(error)

        worker = threading.Thread(target=run_worker, name="transcription-worker")
        worker.start()
        try:
            assert task_selected.wait(timeout=3)
            cancelled = client.post(f"/api/v1/tasks/{task_id}/cancel")
            assert cancelled.status_code == 200
            assert cancelled.json()["status"] == "cancelled"
        finally:
            continue_worker.set()
            worker.join(timeout=5)

        assert not worker.is_alive()
        assert worker_errors == []
        assert transcribed == []
        with database.connect() as connection:
            task = connection.execute(
                "SELECT status FROM tasks WHERE id = ?", (task_id,)
            ).fetchone()
            transcript_count = connection.execute(
                "SELECT COUNT(*) FROM transcriptions WHERE media_id = ?", (media["id"],)
            ).fetchone()[0]
        assert task["status"] == "cancelled"
        assert transcript_count == 0


def test_transcription_cancels_audio_extraction_subprocess(tmp_path, monkeypatch):
    import subprocess
    import sys

    data_directory = tmp_path / "data"
    data_directory.mkdir()
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(data_directory))
    monkeypatch.setenv("AI_VIDEO_STUDIO_WHISPER_MODEL", str(tmp_path))
    monkeypatch.setenv("AI_VIDEO_STUDIO_FFMPEG", sys.executable)
    monkeypatch.setattr(transcription, "setup_error", lambda: None)
    source = tmp_path / "synthetic.mp4"
    source.write_bytes(b"synthetic source")
    child_started = threading.Event()
    cancel = threading.Event()
    children = []
    outcome = []
    worker_errors = []
    real_popen = subprocess.Popen

    def hold_process(command, **kwargs):
        process = real_popen([sys.executable, "-c", "import time; time.sleep(30)"], **kwargs)
        children.append(process)
        child_started.set()
        return process

    monkeypatch.setattr(transcription.subprocess, "Popen", hold_process)

    def run_transcription():
        try:
            transcription.transcribe_media(source, 2.0, lambda progress: cancel.is_set())
        except transcription.LocalTranscriptionCancelled:
            outcome.append("cancelled")
        except Exception as error:
            worker_errors.append(error)

    worker = threading.Thread(target=run_transcription, name="transcription-process-test")
    worker.start()
    try:
        assert child_started.wait(timeout=3)
        cancel.set()
    finally:
        cancel.set()
        worker.join(timeout=5)

    assert not worker.is_alive()
    assert outcome == ["cancelled"]
    assert worker_errors == []
    assert children and children[0].poll() is not None
    assert list((data_directory / ".transcription-tmp").iterdir()) == []
    assert transcription.INFERENCE_LOCK.acquire(blocking=False)
    transcription.INFERENCE_LOCK.release()


def test_local_transcription_model_requires_weights(tmp_path, monkeypatch):
    model_directory = tmp_path / "model"
    model_directory.mkdir()
    (model_directory / "config.json").write_text("{}", encoding="utf-8")
    (model_directory / "tokenizer.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("AI_VIDEO_STUDIO_WHISPER_MODEL", str(model_directory))
    monkeypatch.setattr("app.transcription.importlib.util.find_spec", lambda name: object())

    from app.transcription import setup_error

    assert setup_error() == (
        "The local model must include model.bin, config.json, and tokenizer.json to run without downloads."
    )


def test_restart_marks_unfinished_transcription_as_failed(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from uuid import uuid4

    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    database.initialize_database()
    project_id = str(uuid4())
    media_id = str(uuid4())
    task_id = str(uuid4())
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")

    with database.connect() as connection:
        connection.execute(
            "INSERT INTO projects (id, name, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (project_id, "Restart", timestamp, timestamp),
        )
        connection.execute(
            """
            INSERT INTO media (
                id, project_id, original_name, stored_path, size_bytes, sha256,
                duration_seconds, width, height, video_codec, audio_codec, imported_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                media_id, project_id, "source.mp4", str(tmp_path / "source.mp4"),
                10, "0" * 64, 2.0, 160, 90, "h264", "aac", timestamp,
            ),
        )
        connection.execute(
            """
            INSERT INTO tasks (
                id, kind, project_id, media_id, status, progress, message,
                created_at, updated_at
            ) VALUES (?, 'transcription', ?, ?, 'running', 20, 'Working', ?, ?)
            """,
            (task_id, project_id, media_id, timestamp, timestamp),
        )
        cancel_task_id = str(uuid4())
        connection.execute(
            """
            INSERT INTO tasks (
                id, kind, project_id, media_id, status, progress, message,
                created_at, updated_at
            ) VALUES (?, 'transcription', ?, ?, 'cancel_requested', 20, 'Cancellation requested', ?, ?)
            """,
            (cancel_task_id, project_id, media_id, timestamp, timestamp),
        )

    database.initialize_database()
    with database.connect() as connection:
        task = connection.execute(
            "SELECT status, error_message FROM tasks WHERE id = ?", (task_id,)
        ).fetchone()
    assert task["status"] == "failed"
    assert "restart" in task["error_message"].lower()
    with database.connect() as connection:
        cancelled = connection.execute(
            "SELECT status, error_message FROM tasks WHERE id = ?", (cancel_task_id,)
        ).fetchone()
    assert cancelled["status"] == "cancelled"
    assert cancelled["error_message"] is None


def test_project_cannot_be_deleted_until_local_task_stops(tmp_path, monkeypatch):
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
        project = client.post("/api/v1/projects", json={"name": "Active task"}).json()
        imported = client.post(
            f"/api/v1/projects/{project['id']}/media",
            files={"file": ("source.mp4", b"local test bytes", "video/mp4")},
        )
        assert imported.status_code == 201
        media = imported.json()
        task_id = "active-transcription"

        with database.connect() as connection:
            connection.execute(
                """
                INSERT INTO tasks (
                    id, kind, project_id, media_id, status, progress, message,
                    created_at, updated_at
                ) VALUES (?, 'transcription', ?, ?, 'running', 20, 'Transcribing', ?, ?)
                """,
                (task_id, project["id"], media["id"], "2026-12-06T00:00:00+00:00", "2026-12-06T00:00:00+00:00"),
            )

        stored = next((tmp_path / "media" / project["id"]).iterdir())
        assert stored.is_file()
        blocked = client.delete(f"/api/v1/projects/{project['id']}")
        assert blocked.status_code == 409
        assert client.get("/api/v1/projects").json()[0]["id"] == project["id"]
        assert stored.is_file()

        with database.connect() as connection:
            connection.execute(
                "UPDATE tasks SET status = 'cancel_requested' WHERE id = ?",
                (task_id,),
            )
        still_blocked = client.delete(f"/api/v1/projects/{project['id']}")
        assert still_blocked.status_code == 409
        assert stored.is_file()

        with database.connect() as connection:
            connection.execute(
                "UPDATE tasks SET status = 'cancelled' WHERE id = ?",
                (task_id,),
            )
        deleted = client.delete(f"/api/v1/projects/{project['id']}")
        assert deleted.status_code == 204
        assert not (tmp_path / "media" / project["id"]).exists()


def test_project_restore_rejects_malformed_edit_draft(tmp_path, monkeypatch):
    import io
    import json
    import zipfile

    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    manifest = {
        "format_version": 1,
        "project": {"name": "Malformed draft"},
        "media": [],
        "clips": [],
        "transcriptions": [],
        "clip_drafts": ["not-an-object"],
    }
    archive_bytes = io.BytesIO()
    with zipfile.ZipFile(archive_bytes, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/projects/restore",
            files={"file": ("malformed.zip", archive_bytes.getvalue(), "application/zip")},
        )
        assert response.status_code == 422
        assert client.get("/api/v1/projects").json() == []


def test_project_favorites_and_tags_persist_and_normalize(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Organized"}).json()
        assert project["is_favorite"] is False
        assert project["tags"] == []
        updated = client.patch(
            f"/api/v1/projects/{project['id']}",
            json={"is_favorite": True, "tags": ["Highlights", " review ", "highlights", ""]},
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["is_favorite"] is True
        assert updated.json()["tags"] == ["Highlights", "review"]
        listed = client.get("/api/v1/projects").json()
        assert listed[0]["id"] == project["id"]
        assert listed[0]["is_favorite"] is True
        cleared = client.patch(f"/api/v1/projects/{project['id']}", json={"tags": []})
        assert cleared.status_code == 200
        assert cleared.json()["tags"] == []
        assert cleared.json()["is_favorite"] is True
        invalid_empty = client.patch(f"/api/v1/projects/{project['id']}", json={})
        assert invalid_empty.status_code == 422


def test_collection_membership_and_deletion_preserve_projects(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Collection member"}).json()
        collection = client.post("/api/v1/collections", json={"name": "Review queue"}).json()
        assert collection["project_ids"] == []
        assert client.post(f"/api/v1/collections/{collection['id']}/projects/{project['id']}").status_code == 204
        listed = client.get("/api/v1/collections").json()
        assert listed[0]["project_ids"] == [project["id"]]
        renamed = client.patch(f"/api/v1/collections/{collection['id']}", json={"name": "Ready to review"})
        assert renamed.status_code == 200
        assert renamed.json()["name"] == "Ready to review"
        removed = client.delete(f"/api/v1/collections/{collection['id']}/projects/{project['id']}")
        assert removed.status_code == 204
        assert client.get("/api/v1/collections").json()[0]["project_ids"] == []
        assert client.get("/api/v1/projects").json()[0]["id"] == project["id"]
        deleted = client.delete(f"/api/v1/collections/{collection['id']}")
        assert deleted.status_code == 204
        assert client.get("/api/v1/collections").json() == []

def test_transcript_segment_edit_history_undo_redo_and_branching(tmp_path, monkeypatch):
    import json

    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda path: {
            "duration_seconds": 4.0, "width": 640, "height": 360,
            "video_codec": "h264", "audio_codec": "aac",
        },
    )
    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Transcript history"}).json()
        media = client.post(
            f"/api/v1/projects/{project['id']}/media",
            files={"file": ("source.mp4", b"local media bytes", "video/mp4")},
        ).json()
        with database.connect() as connection:
            connection.execute(
                """INSERT INTO transcriptions (
                    id, media_id, language, language_probability, model_name, segments_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                ("history-transcript", media["id"], "en", 0.99, "test-model",
                 json.dumps([{"start": 0, "end": 1, "text": "Original",
                              "words": [{"start": 0, "end": 1, "text": "Original"}]}]),
                 "2026-01-01T00:00:00+00:00"),
            )
        edit = client.patch(
            "/api/v1/transcriptions/history-transcript/segments/0", json={"text": "First edit"}
        )
        assert edit.status_code == 200
        assert edit.json()["segments"][0]["words"] == []
        history_url = "/api/v1/transcriptions/history-transcript/edit-history"
        history = client.get(history_url).json()[0]
        assert history["can_undo"] is True and history["can_redo"] is False
        assert [item["text"] for item in history["revisions"]] == ["Original", "First edit"]

        undo = client.post("/api/v1/transcriptions/history-transcript/segments/0/undo")
        assert undo.status_code == 200
        assert undo.json()["segments"][0]["text"] == "Original"
        assert undo.json()["segments"][0]["words"] == []
        assert client.get(history_url).json()[0]["can_redo"] is True

        redo = client.post("/api/v1/transcriptions/history-transcript/segments/0/redo")
        assert redo.status_code == 200
        assert redo.json()["segments"][0]["text"] == "First edit"
        assert client.post("/api/v1/transcriptions/history-transcript/segments/0/redo").status_code == 409

        client.post("/api/v1/transcriptions/history-transcript/segments/0/undo")
        branch = client.patch(
            "/api/v1/transcriptions/history-transcript/segments/0", json={"text": "Replacement"}
        )
        assert branch.status_code == 200
        assert client.post("/api/v1/transcriptions/history-transcript/segments/0/redo").status_code == 409
        assert [item["text"] for item in client.get(history_url).json()[0]["revisions"]] == [
            "Original", "Replacement"
        ]


def test_project_backup_restore_accepts_zero_duration_word_timestamps_and_preserves_clip_settings(
    tmp_path, monkeypatch
):
    import json

    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda path: {
            "duration_seconds": 10.0,
            "width": 1280,
            "height": 720,
            "video_codec": "h264",
            "audio_codec": "aac",
        },
    )
    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Word timestamps backup"}).json()
        media = client.post(
            f"/api/v1/projects/{project['id']}/media",
            files={"file": ("source.mp4", b"authorized source bytes", "video/mp4")},
        ).json()
        clip_path = tmp_path / "exports" / project["id"] / "zero-dur-clip.mp4"
        clip_path.parent.mkdir(parents=True, exist_ok=True)
        clip_bytes = b"clip bytes"
        clip_path.write_bytes(clip_bytes)
        with database.connect() as connection:
            connection.execute(
                """INSERT INTO transcriptions (
                    id, media_id, language, language_probability, model_name, segments_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    "zero-word-transcript",
                    media["id"],
                    "pt",
                    0.98,
                    "faster-whisper-small",
                    json.dumps(
                        [
                            {
                                "start": 0.0,
                                "end": 2.0,
                                "text": "a tua galera",
                                "words": [
                                    {"start": 0.68, "end": 0.68, "text": " a"},
                                    {"start": 0.68, "end": 0.68, "text": " tua"},
                                    {"start": 0.68, "end": 0.92, "text": " galera"},
                                ],
                            }
                        ]
                    ),
                    "2026-12-09T00:00:00+00:00",
                ),
            )
            connection.execute(
                """INSERT INTO clips (
                    id, project_id, media_id, start_seconds, end_seconds, aspect_ratio,
                    fit_mode, focal_x, focal_y, output_path, size_bytes, created_at,
                    segments_json, playback_speed, quality_preset, transition, transition_duration_seconds
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    "zero-word-clip",
                    project["id"],
                    media["id"],
                    0.5,
                    6.0,
                    "9:16",
                    "fill",
                    0.4,
                    0.6,
                    str(clip_path),
                    len(clip_bytes),
                    "2026-12-09T00:00:00+00:00",
                    json.dumps([{"start_seconds": 0.5, "end_seconds": 3.0}, {"start_seconds": 4.0, "end_seconds": 6.0}]),
                    1.25,
                    "compact",
                    "crossfade",
                    0.25,
                ),
            )

        backup = client.get(f"/api/v1/projects/{project['id']}/backup")
        assert backup.status_code == 200
        restored = client.post(
            "/api/v1/projects/restore",
            files={"file": ("backup.zip", backup.content, "application/zip")},
        )
        assert restored.status_code == 201, restored.text
        restored_clips = client.get(f"/api/v1/projects/{restored.json()['id']}/clips").json()
        assert len(restored_clips) == 1
        assert restored_clips[0]["playback_speed"] == 1.25
        assert restored_clips[0]["quality_preset"] == "compact"
        assert restored_clips[0]["transition"] == "crossfade"
        assert restored_clips[0]["transition_duration_seconds"] == 0.25


def test_project_restore_accepts_legacy_backup_without_new_clip_export_fields_and_preserves_security(
    tmp_path, monkeypatch
):
    import io
    import json
    import zipfile

    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda path: {
            "duration_seconds": 10.0,
            "width": 1280,
            "height": 720,
            "video_codec": "h264",
            "audio_codec": "aac",
        },
    )
    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Legacy export fields"}).json()
        media = client.post(
            f"/api/v1/projects/{project['id']}/media",
            files={"file": ("source.mp4", b"authorized source bytes", "video/mp4")},
        ).json()
        clip_path = tmp_path / "exports" / project["id"] / "legacy-clip.mp4"
        clip_path.parent.mkdir(parents=True, exist_ok=True)
        clip_bytes = b"legacy clip bytes"
        clip_path.write_bytes(clip_bytes)
        with database.connect() as connection:
            connection.execute(
                """INSERT INTO clips (
                    id, project_id, media_id, start_seconds, end_seconds, aspect_ratio,
                    fit_mode, focal_x, focal_y, output_path, size_bytes, created_at,
                    playback_speed, quality_preset, transition, transition_duration_seconds
                ) VALUES (?, ?, ?, 1.0, 5.0, '9:16', 'fill', 0.5, 0.5, ?, ?, ?, 1.5, 'high', 'crossfade', 0.3)""",
                ("legacy-clip", project["id"], media["id"], str(clip_path), len(clip_bytes), "2026-01-01T00:00:00+00:00"),
            )

        backup = client.get(f"/api/v1/projects/{project['id']}/backup")
        assert backup.status_code == 200

        def rewrite_manifest(mutate):
            with zipfile.ZipFile(io.BytesIO(backup.content)) as archive:
                manifest = json.loads(archive.read("manifest.json"))
                mutate(manifest)
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as target:
                    for name in archive.namelist():
                        payload = (
                            json.dumps(manifest).encode("utf-8")
                            if name == "manifest.json"
                            else archive.read(name)
                        )
                        target.writestr(name, payload)
                return buf.getvalue()

        # Strip all four newer clip export fields to simulate an older format_version=1 backup.
        legacy_zip = rewrite_manifest(
            lambda m: [
                m["clips"][0].pop(field, None)
                for field in ("playback_speed", "quality_preset", "transition", "transition_duration_seconds")
            ]
        )
        restored = client.post(
            "/api/v1/projects/restore",
            files={"file": ("legacy-no-new-fields.zip", legacy_zip, "application/zip")},
        )
        assert restored.status_code == 201, restored.text
        restored_clips = client.get(f"/api/v1/projects/{restored.json()['id']}/clips").json()
        assert len(restored_clips) == 1
        assert restored_clips[0]["playback_speed"] == 1.0
        assert restored_clips[0]["quality_preset"] == "standard"
        assert restored_clips[0]["transition"] == "cut"
        assert restored_clips[0]["transition_duration_seconds"] == 0.0
        assert restored_clips[0]["duration_seconds"] == 4.0

        # Security and strict validation remain enforced for malformed clip settings and unsafe archive entries.
        for bad_mutator in (
            lambda m: m["clips"][0].update({"playback_speed": 5.0}),
            lambda m: m["clips"][0].update({"playback_speed": True}),
            lambda m: m["clips"][0].update({"quality_preset": "ultra"}),
            lambda m: m["clips"][0].update({"transition": "wipe"}),
            lambda m: m["clips"][0].update({"transition_duration_seconds": 2.5}),
        ):
            bad_zip = rewrite_manifest(bad_mutator)
            rejected = client.post(
                "/api/v1/projects/restore",
                files={"file": ("invalid-settings.zip", bad_zip, "application/zip")},
            )
            assert rejected.status_code == 422

        # Path traversal entry in legacy ZIP is still rejected.
        with zipfile.ZipFile(io.BytesIO(legacy_zip)) as archive:
            traversal_buf = io.BytesIO()
            with zipfile.ZipFile(traversal_buf, "w", compression=zipfile.ZIP_STORED) as target:
                for name in archive.namelist():
                    target.writestr(name, archive.read(name))
                target.writestr("../escape.txt", b"unsafe")
        assert client.post(
            "/api/v1/projects/restore",
            files={"file": ("traversal.zip", traversal_buf.getvalue(), "application/zip")},
        ).status_code == 422
