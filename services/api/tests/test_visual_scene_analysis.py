import hashlib
import shutil
import subprocess
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import database, visual_scene_analysis
from app.main import app


def _ffmpeg() -> str:
    configured = __import__("os").environ.get("AI_VIDEO_STUDIO_FFMPEG", "ffmpeg")
    executable = shutil.which(configured)
    if not executable:
        pytest.skip("FFmpeg is not installed")
    return executable


def _write_video(path, colors: tuple[str, ...], seconds: float = 1.0, width: int = 320, height: int = 180, fps: int = 10, timestamp_offset: float = 0.0) -> float:
    inputs = []
    for color in colors:
        inputs.extend(["-f", "lavfi", "-i", f"color=c={color}:s={width}x{height}:r={fps}:d={seconds}"])
    concat = f"concat=n={len(colors)}:v=1:a=0,format=yuv420p[v]"
    subprocess.run(
        [_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", *inputs,
         "-filter_complex", concat, "-map", "[v]", "-c:v", "ffv1",
         "-output_ts_offset", str(timestamp_offset), str(path)],
        check=True, capture_output=True, timeout=30,
    )
    return seconds * len(colors)


def test_scene_analyzer_detects_cut_with_normalized_timestamps(tmp_path):
    source = tmp_path / "two-scenes.mkv"
    duration = _write_video(source, ("red", "blue"))

    result = visual_scene_analysis.analyze_video_scenes(source, duration)

    assert result["analyzer_version"] == visual_scene_analysis.ANALYZER_VERSION
    assert result["evidence"]["video_stream"] == "first video stream"
    assert len(result["events"]) == 1
    event = result["events"][0]
    assert event["event_type"] == "scene_change"
    assert 0.8 <= event["timestamp_seconds"] <= 1.2
    assert 0 < event["intensity"] <= 1


def test_scene_analyzer_normalizes_nonzero_start_and_handles_low_frame_rate(tmp_path):
    source = tmp_path / "offset-low-rate.mkv"
    duration = _write_video(source, ("red", "blue"), width=640, height=360, fps=12, timestamp_offset=4.0)

    result = visual_scene_analysis.analyze_video_scenes(source, duration)

    assert len(result["events"]) == 1
    assert abs(result["events"][0]["timestamp_seconds"] - 1.0) < 0.2


def test_scene_analyzer_uses_presentation_timestamps_for_variable_frame_rate(tmp_path):
    source = tmp_path / "variable-frame-rate.mkv"
    filter_complex = (
        "[0:v]setpts=PTS+0.03*floor(N/5)/TB[a];"
        "[1:v]setpts=PTS+0.03*floor(N/5)/TB[b];"
        "[a][b]concat=n=2:v=1:a=0,format=yuv420p[v]"
    )
    subprocess.run(
        [_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", "color=c=red:s=320x180:r=10:d=1",
         "-f", "lavfi", "-i", "color=c=blue:s=320x180:r=10:d=1",
         "-filter_complex", filter_complex, "-map", "[v]", "-fps_mode", "vfr",
         "-c:v", "ffv1", str(source)],
        check=True, capture_output=True, timeout=30,
    )

    result = visual_scene_analysis.analyze_video_scenes(source, 2.3)

    assert len(result["events"]) == 1
    assert 0.9 <= result["events"][0]["timestamp_seconds"] <= 1.35


def test_scene_analyzer_returns_empty_result_for_single_static_scene(tmp_path):
    source = tmp_path / "single-scene.mkv"
    duration = _write_video(source, ("black",), seconds=1.5)

    result = visual_scene_analysis.analyze_video_scenes(source, duration)

    assert result["events"] == []


def test_scene_analyzer_detects_multiple_separated_cuts(tmp_path):
    source = tmp_path / "three-scenes.mkv"
    duration = _write_video(source, ("red", "blue", "green"))

    result = visual_scene_analysis.analyze_video_scenes(source, duration, minimum_event_gap_seconds=0.2)

    assert len(result["events"]) == 2
    assert result["events"][0]["timestamp_seconds"] < result["events"][1]["timestamp_seconds"]


def test_scene_analyzer_does_not_flag_small_motion_as_scene_cut(tmp_path):
    source = tmp_path / "moving-test-pattern.mkv"
    subprocess.run(
        [_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
         "testsrc2=size=320x180:rate=10:duration=2", "-c:v", "ffv1", str(source)],
        check=True, capture_output=True, timeout=30,
    )

    result = visual_scene_analysis.analyze_video_scenes(source, 2.0)

    assert result["events"] == []


def test_scene_analyzer_rejects_file_without_video_stream(tmp_path):
    source = tmp_path / "invalid-media.mkv"
    source.write_text("not a video", encoding="utf-8")

    with pytest.raises(visual_scene_analysis.VisualAnalysisError):
        visual_scene_analysis.analyze_video_scenes(source, 1.0)


def test_scene_analyzer_cancels_ffmpeg_subprocess(tmp_path):
    source = tmp_path / "cancel-video.mkv"
    _write_video(source, ("red", "blue", "green"), seconds=2.0)

    with pytest.raises(visual_scene_analysis.VisualAnalysisCancelled):
        visual_scene_analysis.analyze_video_scenes(source, 6.0, is_cancelled=lambda: True)


def test_scene_event_parser_deduplicates_close_events_and_keeps_strongest():
    log = """[Parsed_metadata_3] frame: 10 pts: 100 pts_time:1.000000
[Parsed_metadata_3] lavfi.scd.score=20.000
[Parsed_metadata_3] frame: 12 pts: 150 pts_time:1.500000
[Parsed_metadata_3] lavfi.scd.score=40.000
"""

    events = visual_scene_analysis._read_scene_events(log, 3.0, 1.0)

    assert len(events) == 1
    assert events[0]["timestamp_seconds"] == 1.5
    assert events[0]["intensity"] == 0.4


@pytest.mark.parametrize("values", [
    (0.0, 1.0),
    (1.0, 0.0),
    (float("nan"), 1.0),
    (0.5, float("inf")),
])
def test_scene_analysis_rejects_invalid_parameters(tmp_path, values):
    with pytest.raises(HTTPException):
        visual_scene_analysis.analyze_video_scenes(tmp_path / "missing.mkv", 2.0, values[0], values[1])


def _register_media(client, tmp_path):
    project = client.post("/api/v1/projects", json={"name": "Visual scene test"}).json()
    source = tmp_path / "scene.mkv"
    duration = _write_video(source, ("red", "green"))
    media_id = "visual-scene-test"
    with database.connect() as connection:
        connection.execute(
            """INSERT INTO media (
                id, project_id, original_name, stored_path, size_bytes, sha256,
                duration_seconds, width, height, video_codec, audio_codec, imported_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (media_id, project["id"], source.name, str(source), source.stat().st_size,
             hashlib.sha256(source.read_bytes()).hexdigest(), duration, 320, 180,
             "ffv1", None, datetime.now(timezone.utc).isoformat()),
        )
    return project["id"], media_id


def test_visual_analysis_endpoint_persists_and_reuses_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    database.initialize_database()
    monkeypatch.setattr("app.main.run_ai_task", lambda worker, *args: worker(*args))

    with TestClient(app) as client:
        project_id, media_id = _register_media(client, tmp_path)
        url = f"/api/v1/projects/{project_id}/media/{media_id}/visual-analysis"
        started = client.post(url, json={})
        assert started.status_code == 202, started.text
        first = client.get(f"/api/v1/tasks/{started.json()['id']}/visual-analysis")
        assert first.status_code == 200, first.text
        assert first.json()["analysis"]["events"]
        second = client.post(url, json={})
        assert second.status_code == 202
        cached = client.get(f"/api/v1/tasks/{second.json()['id']}/visual-analysis")
        assert cached.json()["analysis"]["cached"] is True
        changed = client.post(url, json={"sensitivity": 0.7, "minimum_event_gap_seconds": 1.0})
        assert changed.status_code == 202
        recalculated = client.get(f"/api/v1/tasks/{changed.json()['id']}/visual-analysis")
        assert recalculated.json()["analysis"]["cached"] is False


def test_visual_analysis_rejects_invalid_sensitivity_before_queueing(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    database.initialize_database()

    with TestClient(app) as client:
        project_id, media_id = _register_media(client, tmp_path)
        response = client.post(
            f"/api/v1/projects/{project_id}/media/{media_id}/visual-analysis",
            json={"sensitivity": 2},
        )

    assert response.status_code == 422

