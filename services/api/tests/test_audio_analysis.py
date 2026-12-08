import hashlib
import math
import os
import signal
import shutil
import subprocess
import struct
import threading
import time
import pytest
import random
import wave
from datetime import datetime, timezone

from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import audio_analysis, database
from app.main import app


def _write_portions(path, portions, sample_rate=16_000):
    channels = len(portions[0][1])
    total_duration = 0.0
    with wave.open(str(path), "wb") as output:
        output.setnchannels(channels)
        output.setsampwidth(2)
        output.setframerate(sample_rate)
        for duration, levels in portions:
            count = int(sample_rate * duration)
            samples = [
                int(32767 * level * math.sin(2 * math.pi * 440 * index / sample_rate))
                for index in range(count)
                for level in levels
            ]
            output.writeframes(struct.pack(f"<{len(samples)}h", *samples))
            total_duration += duration
    return total_duration


def _write_synthetic_audio(path):
    return _write_portions(path, [(0.4, (0.275,)), (0.8, (0.0,)), (0.4, (0.275,))])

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
    assert result["window_seconds"] == 1.0
    assert len(result["energy_windows"]) == 2
    assert all(window["end_seconds"] > window["start_seconds"] for window in result["energy_windows"])
    assert len(result["silence_intervals"]) == 1
    silence = result["silence_intervals"][0]
    assert abs(silence["start_seconds"] - 0.4) < 0.08
    assert abs(silence["end_seconds"] - 1.2) < 0.08
    assert abs((silence["end_seconds"] - silence["start_seconds"]) - 0.8) < 0.1


def test_windowed_energy_records_level_changes_with_timestamps(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    source = tmp_path / "quiet-loud-silence.wav"
    duration = _write_portions(source, [(0.5, (0.05,)), (0.5, (0.4,)), (0.5, (0.0,))])

    result = audio_analysis.analyze_audio(source, duration, window_seconds=0.5)

    windows = result["energy_windows"]
    assert len(windows) == 3
    assert [item["start_seconds"] for item in windows] == [0.0, 0.5, 1.0]
    assert windows[0]["relative_change_db"] is None
    assert windows[1]["change_direction"] == "increase"
    assert windows[1]["relative_change_db"] >= 10
    assert windows[2]["change_direction"] == "decrease"
    # CI measured -74.48 dBFS on Linux and Windows; keep margin for resampler residue.
    assert windows[2]["rms_dbfs"] < -70.0
    silence = result["silence_intervals"]
    assert len(silence) == 1
    assert abs(silence[0]["start_seconds"] - 1.0) < 0.05
    assert abs(silence[0]["end_seconds"] - 1.5) < 0.05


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

        changed_settings = client.post(url, json={"threshold_dbfs": -30, "min_silence_seconds": 0.2})
        assert changed_settings.status_code == 202
        changed_task = client.get(f"/api/v1/tasks/{changed_settings.json()['id']}/audio-analysis").json()
        assert changed_task["task"]["status"] == "completed"
        assert changed_task["analysis"]["cached"] is False
        assert len(calls) == 2

        changed_window = client.post(url, json={"threshold_dbfs": -42, "min_silence_seconds": 0.2, "window_seconds": 0.5})
        assert changed_window.status_code == 202
        window_task = client.get(f"/api/v1/tasks/{changed_window.json()['id']}/audio-analysis").json()
        assert window_task["analysis"]["window_seconds"] == 0.5
        assert window_task["analysis"]["cached"] is False
        assert len(calls) == 3

        precise_window = client.post(
            url, json={"threshold_dbfs": -42, "min_silence_seconds": 0.2, "window_seconds": 0.5001}
        )
        precise_result = client.get(f"/api/v1/tasks/{precise_window.json()['id']}/audio-analysis").json()
        assert precise_result["analysis"]["cached"] is False
        assert precise_result["analysis"]["window_seconds"] == 0.5001
        assert len(calls) == 4

        nearby_window = client.post(
            url, json={"threshold_dbfs": -42, "min_silence_seconds": 0.2, "window_seconds": 0.5004}
        )
        nearby_result = client.get(f"/api/v1/tasks/{nearby_window.json()['id']}/audio-analysis").json()
        assert nearby_result["analysis"]["cached"] is False
        assert nearby_result["analysis"]["window_seconds"] == 0.5004
        assert len(calls) == 5


def test_audio_analysis_cancels_running_decoder_and_does_not_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    database.initialize_database()
    scheduled = []
    started = threading.Event()

    def wait_for_cancel(source, duration, threshold, minimum, is_cancelled=None, **kwargs):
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



def test_fully_silent_audio_reports_the_stream_interval_and_no_finite_levels(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    source = tmp_path / "all-silence.wav"
    duration = _write_portions(source, [(1.6, (0.0,))])

    result = audio_analysis.analyze_audio(source, duration + 0.5, min_silence_seconds=0.2)

    assert result["rms_dbfs"] is None
    assert result["peak_dbfs"] is None
    assert len(result["silence_intervals"]) == 1
    interval = result["silence_intervals"][0]
    assert interval["start_seconds"] == 0
    assert abs(interval["end_seconds"] - duration) < 0.08


def test_initial_middle_and_trailing_silence_produce_separate_intervals(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    source = tmp_path / "several-pauses.wav"
    duration = _write_portions(
        source,
        [(0.4, (0.0,)), (0.3, (0.4,)), (0.5, (0.0,)), (0.3, (0.4,)), (0.3, (0.0,))],
    )

    result = audio_analysis.analyze_audio(source, duration, min_silence_seconds=0.2)

    intervals = result["silence_intervals"]
    assert len(intervals) == 3
    assert abs(intervals[0]["start_seconds"] - 0.0) < 0.05
    assert abs(intervals[0]["end_seconds"] - 0.4) < 0.08
    assert abs(intervals[1]["start_seconds"] - 0.7) < 0.08
    assert abs(intervals[1]["end_seconds"] - 1.2) < 0.08
    assert abs(intervals[2]["start_seconds"] - 1.5) < 0.08
    assert abs(intervals[2]["end_seconds"] - 1.8) < 0.08


def test_continuous_tone_has_no_silence_interval(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    source = tmp_path / "continuous-tone.wav"
    duration = _write_portions(source, [(1.2, (0.4,))])

    result = audio_analysis.analyze_audio(source, duration)

    assert result["silence_intervals"] == []


def test_stereo_analysis_does_not_mix_away_a_quiet_active_channel(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    source = tmp_path / "stereo-one-channel.wav"
    duration = _write_portions(
        source,
        [(0.4, (0.012, 0.0)), (0.8, (0.0, 0.0)), (0.4, (0.012, 0.0))],
    )

    result = audio_analysis.analyze_audio(source, duration, threshold_dbfs=-42, min_silence_seconds=0.2)

    assert len(result["silence_intervals"]) == 1
    interval = result["silence_intervals"][0]
    assert abs(interval["start_seconds"] - 0.4) < 0.08
    assert abs(interval["end_seconds"] - 1.2) < 0.08


def test_invalid_analysis_settings_and_corrupt_audio_fail_clearly(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    source = tmp_path / "broken.wav"
    source.write_bytes(b"not audio")

    with pytest.raises(HTTPException) as invalid:
        audio_analysis.analyze_audio(source, 1.0, threshold_dbfs=-120)
    assert "supported range" in str(invalid.value)

    with pytest.raises(audio_analysis.AudioAnalysisError):
        audio_analysis.analyze_audio(source, 1.0)


@pytest.mark.skipif(os.name == "nt", reason="POSIX executable shim is used to hold a real child process")
def test_cancel_terminates_a_running_subprocess(tmp_path, monkeypatch):
    source = tmp_path / "short.wav"
    _write_synthetic_audio(source)
    executable = tmp_path / "slow-ffmpeg"
    executable.write_text("#!/bin/sh\nexec sleep 30\n", encoding="utf-8")
    executable.chmod(0o700)
    monkeypatch.setenv("AI_VIDEO_STUDIO_FFMPEG", str(executable))

    child_started = threading.Event()
    cancel = threading.Event()
    outcome = []

    def inspect_cancel():
        child_started.set()
        return cancel.is_set()

    def run():
        try:
            audio_analysis.analyze_audio(source, 1.6, is_cancelled=inspect_cancel)
        except audio_analysis.AudioAnalysisCancelled:
            outcome.append("cancelled")

    worker = threading.Thread(target=run)
    worker.start()
    assert child_started.wait(timeout=3)
    cancel.set()
    worker.join(timeout=5)

    assert not worker.is_alive()
    assert outcome == ["cancelled"]

    

def test_steady_synthetic_background_noise_is_not_classified_as_silence(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    source = tmp_path / "background-noise.wav"
    sample_rate = 16_000
    generator = random.Random(42)
    samples = [int(generator.uniform(-0.04, 0.04) * 32767) for _ in range(sample_rate)]
    with wave.open(str(source), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(sample_rate)
        output.writeframes(struct.pack("<%dh" % len(samples), *samples))

    result = audio_analysis.analyze_audio(source, 1.0, threshold_dbfs=-42)

    assert result["silence_intervals"] == []


def test_identical_active_requests_share_one_task_but_changed_settings_do_not(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    database.initialize_database()
    scheduled = []
    monkeypatch.setattr("app.main.run_ai_task", lambda worker, *args: scheduled.append((worker, args)))

    with TestClient(app) as client:
        project_id, media_id, _ = _create_media(client, tmp_path)
        url = f"/api/v1/projects/{project_id}/media/{media_id}/audio-analysis"
        first = client.post(url, json={"threshold_dbfs": -42, "min_silence_seconds": 0.25})
        duplicate = client.post(url, json={"threshold_dbfs": -42, "min_silence_seconds": 0.25})
        distinct = client.post(url, json={"threshold_dbfs": -35, "min_silence_seconds": 0.25})

    assert first.status_code == duplicate.status_code == distinct.status_code == 202
    assert first.json()["id"] == duplicate.json()["id"]
    assert distinct.json()["id"] != first.json()["id"]
    assert len(scheduled) == 2


def test_audio_window_columns_migrate_existing_databases(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    with database.connect() as connection:
        connection.execute("""CREATE TABLE audio_analysis_cache (
            cache_key TEXT PRIMARY KEY, media_id TEXT NOT NULL, analyzer_version TEXT NOT NULL,
            threshold_dbfs REAL NOT NULL, min_silence_seconds REAL NOT NULL,
            result_json TEXT NOT NULL, created_at TEXT NOT NULL
        )""")
        connection.execute("""CREATE TABLE audio_analysis_jobs (
            task_id TEXT PRIMARY KEY, cache_key TEXT NOT NULL,
            threshold_dbfs REAL NOT NULL, min_silence_seconds REAL NOT NULL
        )""")

    database.initialize_database()

    with database.connect() as connection:
        cache_columns = {row["name"] for row in connection.execute("PRAGMA table_info(audio_analysis_cache)")}
        job_columns = {row["name"] for row in connection.execute("PRAGMA table_info(audio_analysis_jobs)")}
    assert "window_seconds" in cache_columns
    assert "window_seconds" in job_columns


def test_unfinished_audio_task_is_marked_failed_on_database_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    database.initialize_database()
    scheduled = []
    monkeypatch.setattr("app.main.run_ai_task", lambda worker, *args: scheduled.append((worker, args)))

    with TestClient(app) as client:
        project_id, media_id, _ = _create_media(client, tmp_path)
        response = client.post(f"/api/v1/projects/{project_id}/media/{media_id}/audio-analysis", json={})
        task_id = response.json()["id"]
        database.initialize_database()
        recovered = client.get(f"/api/v1/tasks/{task_id}")

    assert recovered.status_code == 200
    assert recovered.json()["status"] == "failed"
    assert scheduled


@pytest.mark.skipif(os.name == "nt", reason="POSIX executable shim is used to verify output limits")
def test_ffmpeg_stderr_is_bounded(tmp_path, monkeypatch):
    source = tmp_path / "short.wav"
    _write_synthetic_audio(source)
    executable = tmp_path / "noisy-ffmpeg"
    executable.write_text("#!/usr/bin/env python3\nimport sys\nsys.stderr.buffer.write(b'x' * (9 * 1024 * 1024))\n", encoding="utf-8")
    executable.chmod(0o700)
    monkeypatch.setenv("AI_VIDEO_STUDIO_FFMPEG", str(executable))

    with pytest.raises(audio_analysis.AudioAnalysisError, match="too many analysis events"):
        audio_analysis.analyze_audio(source, 1.6)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg is required to create an offset audio container")
def test_silence_timestamps_are_local_to_audio_stream_origin(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    source = tmp_path / "source.wav"
    _write_synthetic_audio(source)
    shifted = tmp_path / "shifted.mka"
    ffmpeg = shutil.which("ffmpeg")
    result = subprocess.run(
        [ffmpeg, "-nostdin", "-y", "-itsoffset", "0.5", "-i", str(source),
         "-map", "0:a:0", "-c:a", "pcm_s16le", str(shifted)],
        capture_output=True, text=True, timeout=20, check=False,
    )
    assert result.returncode == 0, result.stderr[-500:]

    analysis = audio_analysis.analyze_audio(shifted, 2.5, min_silence_seconds=0.2)

    assert len(analysis["silence_intervals"]) == 1
    silence = analysis["silence_intervals"][0]
    assert abs(silence["start_seconds"] - 0.4) < 0.1
    assert abs(silence["end_seconds"] - 1.2) < 0.1


@pytest.mark.skipif(os.name == "nt" or shutil.which("ffmpeg") is None, reason="POSIX signaling and FFmpeg are required")
def test_cancel_terminates_real_ffmpeg_process(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    source = tmp_path / "cancel-real-ffmpeg.wav"
    _write_synthetic_audio(source)
    started = threading.Event()
    cancel = threading.Event()
    outcome = []
    real_popen = subprocess.Popen

    def hold_real_ffmpeg(command, **kwargs):
        process = real_popen(command, **kwargs)
        os.kill(process.pid, signal.SIGSTOP)
        started.set()
        return process

    monkeypatch.setattr(audio_analysis.subprocess, "Popen", hold_real_ffmpeg)

    def inspect_cancel():
        return cancel.is_set()

    def run():
        try:
            audio_analysis.analyze_audio(source, 1.6, is_cancelled=inspect_cancel)
        except audio_analysis.AudioAnalysisCancelled:
            outcome.append("cancelled")

    worker = threading.Thread(target=run)
    worker.start()
    assert started.wait(timeout=5)
    cancel.set()
    worker.join(timeout=6)

    assert not worker.is_alive()
    assert outcome == ["cancelled"]


def test_audio_analysis_cache_keeps_only_recent_settings_per_media(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    database.initialize_database()
    monkeypatch.setattr(audio_analysis, "MAX_CACHED_RESULTS_PER_MEDIA", 1)
    monkeypatch.setattr("app.main.run_ai_task", lambda worker, *args: worker(*args))

    with TestClient(app) as client:
        project_id, media_id, _ = _create_media(client, tmp_path)
        url = f"/api/v1/projects/{project_id}/media/{media_id}/audio-analysis"
        first = client.post(url, json={"threshold_dbfs": -42, "min_silence_seconds": 0.2})
        second = client.post(url, json={"threshold_dbfs": -30, "min_silence_seconds": 0.2})
        first_result = client.get(f"/api/v1/tasks/{first.json()['id']}/audio-analysis")
        with database.connect() as connection:
            rows = connection.execute(
                "SELECT COUNT(*) AS count FROM audio_analysis_cache WHERE media_id=?",
                (media_id,),
            ).fetchone()["count"]

    assert first.status_code == second.status_code == 202
    assert first_result.status_code == 410
    assert rows == 1
