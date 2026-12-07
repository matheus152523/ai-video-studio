import hashlib
import math
import struct
import threading
import time
import wave
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app import audio_analysis, database
from app.main import app


def _write_synthetic_audio(path):
    sample_rate = 16_000
    portions = [(0.4, True), (0.8, False), (0.4, True)]
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(sample_rate)
        for duration, has_tone in portions:
            count = int(sample_rate * duration)
            samples = [
                int(9000 * math.sin(2 * math.pi * 440 * index / sample_rate)) if has_tone else 0
                for index in range(count)
            ]
            output.writeframes(struct.pack(f"<{count}h", *samples))
    return 1.6


def _create_media(client, tmp_path, with_audio=True):
    project = client.post("/api/v1/projects", json={"name": "Audio analysis test"}).json()
    media_id = "audio-test-media" if with_audio else "silent-test-media"
    path = tmp_path / f"{media_id}.wav"
    duration = _write_synthetic_audio(path)
    codec = "pcm_s16le" if with_audio else None
    with database.connect() as connection:
        connection.execute(
            """
            INSERT INTO media (
                id, project_id, original_name, stored_path, size_bytes, sha256,
                duration_seconds, width, height, video_codec, audio_codec, imported_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                media_id, project["id"], path.name, str(path), path.stat().st_size,
                hashlib.sha256(path.read_bytes()).hexdigest(), duration, 16_000, 1,
                "pcm_s16le", codec, datetime.now(timezone.utc).isoformat(),
            ),
        )
    return project["id"], media_id, path


def test_analyze_audio_finds_synthetic_silence_and_energy_levels(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    source = tmp_path / "tone-silence-tone.wav"
    duration = _write_synthetic_audio(source)

    result = audio_analysis.analyze_audio(
        source, duration, threshold_dbfs=-42, min_silence_seconds=0.2
    )

    assert result["duration_seconds"] == 1.6
    assert result["sample_rate_hz"] == 8000
    assert result["rms_dbfs"] is not None
    assert result["peak_dbfs"] is not None
    assert len(result["silence_intervals"]) == 1
    silence = result["silence_intervals"][0]
    assert abs(silence["start_seconds"] - 0.4) < 0.08
    assert abs(silence["end_seconds"] - 1.2) < 0.08
    assert abs((silence["end_seconds"] - silence["start_seconds"]) - 0.8) < 0.1


def test_audio_analysis_rejects_media_without_audio_before_queueing(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    database.initialize_database()

    with TestClient(app) as client:
        project_id, media_id, _ = _create_media(client, tmp_path, with_audio=False)
        response = client.post(
            f"/api/v1/projects/{project_id}/media/{media_id}/audio-analysis",
            json={},
        )

    assert response.status_code == 422
    assert "no audio stream" in response.json()["detail"]


def test_audio_analysis_caches_results_by_media_and_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    database.initialize_database()
    original = audio_analysis.analyze_audio
    calls = []

    def counted(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(audio_analysis, "analyze_audio", counted)
    monkeypatch.setattr("app.main.run_ai_task", lambda worker, *args: worker(*args))

    with TestClient(app) as client:
        project_id, media_id, _ = _create_media(client, tmp_path)
        url = f"/api/v1/projects/{project_id}/media/{media_id}/audio-analysis"
        first = client.post(url, json={"threshold_dbfs": -42, "min_silence_seconds": 0.2})
        assert first.status_code == 202, first.text
        first_task = client.get(f"/api/v1/tasks/{first.json()['id']}/audio-analysis").json()
        assert first_task["task"]["status"] == "completed"
        assert first_task["analysis"]["cached"] is False
        assert len(first_task["analysis"]["silence_intervals"]) == 1

        second = client.post(url, json={"threshold_dbfs": -42, "min_silence_seconds": 0.2})
        assert second.status_code == 202, second.text
        second_task = client.get(f"/api/v1/tasks/{second.json()['id']}/audio-analysis").json()
        assert second_task["task"]["status"] == "completed"
        assert second_task["analysis"]["cached"] is True
        assert second_task["analysis"]["media_id"] == media_id
        assert len(calls) == 1


def test_audio_analysis_cancels_running_decoder_and_does_not_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    database.initialize_database()
    scheduled = []
    started = threading.Event()

    def wait_for_cancel(source, duration, threshold, minimum, is_cancelled=None):
        started.set()
        while not is_cancelled():
            time.sleep(0.01)
        raise audio_analysis.AudioAnalysisCancelled()

    monkeypatch.setattr(audio_analysis, "analyze_audio", wait_for_cancel)
    monkeypatch.setattr("app.main.run_ai_task", lambda worker, *args: scheduled.append((worker, args)))

    with TestClient(app) as client:
        project_id, media_id, _ = _create_media(client, tmp_path)
        response = client.post(
            f"/api/v1/projects/{project_id}/media/{media_id}/audio-analysis",
            json={},
        )
        assert response.status_code == 202
        task_id = response.json()["id"]
        worker, args = scheduled[0]
        thread = threading.Thread(target=worker, args=args)
        thread.start()
        assert started.wait(timeout=2)

        cancel = client.post(f"/api/v1/tasks/{task_id}/cancel")
        assert cancel.status_code == 200
        assert cancel.json()["status"] == "cancel_requested"
        thread.join(timeout=3)
        assert not thread.is_alive()

        current = client.get(f"/api/v1/tasks/{task_id}")
        assert current.json()["status"] == "cancelled"
        with database.connect() as connection:
            cached = connection.execute(
                "SELECT COUNT(*) AS count FROM audio_analysis_cache"
            ).fetchone()["count"]
        assert cached == 0
