import json

import time

import pytest
from fastapi.testclient import TestClient

from app import database, local_ai
from app.main import app


def _test_transcript(client, source_bytes=None, segments=None):
    project = client.post("/api/v1/projects", json={"name": "Local AI test"}).json()
    media = client.post(
        f"/api/v1/projects/{project['id']}/media",
        files={"file": ("source.mp4", source_bytes or b"local synthetic media", "video/mp4")},
    )
    assert media.status_code == 201
    segments = segments or [
        {"start": 2.0, "end": 3.0, "text": "A character starts telling a story."},
        {"start": 3.0, "end": 5.0, "text": "The unexpected ending changes the meaning."},
        {"start": 5.0, "end": 6.0, "text": "Everyone laughs at the conclusion."},
    ]
    transcription_id = "local-ai-transcript"
    with database.connect() as connection:
        connection.execute(
            """
            INSERT INTO transcriptions (
                id, media_id, language, language_probability, model_name,
                segments_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                transcription_id,
                media.json()["id"],
                "en",
                0.99,
                "faster-whisper-local",
                json.dumps(segments),
                "2026-01-01T00:00:00+00:00",
            ),
        )
    return transcription_id


def test_local_ollama_adapter_uses_loopback_and_validates_json(monkeypatch):
    import http.client

    monkeypatch.setenv("AI_VIDEO_STUDIO_OLLAMA_MODEL", "editor")
    calls = []

    class FakeResponse:
        def __init__(self, status, payload):
            self.status = status
            self._payload = json.dumps(payload).encode()

        def read(self, _limit):
            return self._payload

    class FakeConnection:
        def __init__(self, host, port, timeout):
            calls.append({"host": host, "port": port, "timeout": timeout})

        def request(self, method, path, body=None, headers=None):
            calls[-1].update({"method": method, "path": path, "body": body, "headers": headers})

        def getresponse(self):
            if calls[-1]["path"] == "/api/tags":
                return FakeResponse(200, {"models": [{"name": "editor:latest", "digest": "digest-1"}]})
            return FakeResponse(
                200,
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "highlights": [
                                    {
                                        "start_index": 0,
                                        "end_index": 2,
                                        "category": "story",
                                        "score": 82,
                                        "rationale": "A complete story has an unexpected ending.",
                                    }
                                ]
                            }
                        )
                    }
                },
            )

        def close(self):
            pass

    monkeypatch.setattr(http.client, "HTTPConnection", FakeConnection)
    model = local_ai.resolve_model()
    suggestions = local_ai.suggest_highlights(
        [
            {"start": 0, "end": 1, "text": "Story begins."},
            {"start": 1, "end": 2, "text": "A twist follows."},
            {"start": 2, "end": 3, "text": "It ends clearly."},
        ],
        model,
    )

    assert model.name == "editor:latest"
    assert len(suggestions) == 1
    assert suggestions[0]["score"] == 82
    assert suggestions[0]["start_seconds"] == 0
    assert all(call["host"] == "127.0.0.1" and call["port"] == 11434 for call in calls)
    assert [call["path"] for call in calls] == ["/api/tags", "/api/chat"]
    assert json.loads(calls[1]["body"])["stream"] is False


def test_local_highlights_run_as_task_cache_and_invalidate_after_transcript_edit(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda path: {
            "duration_seconds": 30.0,
            "width": 1280,
            "height": 720,
            "video_codec": "h264",
            "audio_codec": "aac",
            "timeline_alignment": {
                "contract_version": "media-presentation-v1",
                "canonical_domain": "player_presentation_seconds",
                "media_origin_seconds": 0.0,
                "media_origin_basis": "fixture",
                "audio_offset_seconds": 0.0,
                "video_offset_seconds": 0.0,
                "transcript_offset_seconds": 0.0,
                "transcript_timestamp_basis": "fixture",
                "streams": {"audio": None, "video": None},
            },
        },
    )
    monkeypatch.setattr(local_ai, "resolve_model", lambda: local_ai.LocalModel("editor:latest", "digest-1"))
    generated = []

    def fake_suggest(segments, model, on_progress=None):
        generated.append([segment["text"] for segment in segments])
        if on_progress:
            on_progress(50)
        return [
            {
                "start_index": 0,
                "end_index": 2,
                "start_seconds": float(segments[0]["start"]),
                "end_seconds": float(segments[2]["end"]),
                "text": " ".join(segment["text"] for segment in segments),
                "category": "story",
                "score": 82,
                "rationale": "A complete story with a clear ending.",
            }
        ]

    monkeypatch.setattr(local_ai, "suggest_highlights", fake_suggest)
    with TestClient(app) as client:
        transcription_id = _test_transcript(client)
        started = client.post(f"/api/v1/transcriptions/{transcription_id}/highlights?ranker=legacy")
        assert started.status_code == 202, started.text
        task = started.json()
        for _ in range(100):
            state = client.get(f"/api/v1/tasks/{task['id']}")
            assert state.status_code == 200
            if state.json()["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.02)
        assert state.json()["status"] == "completed", state.text

        results = client.get(f"/api/v1/transcriptions/{transcription_id}/highlights?ranker=legacy")
        assert results.status_code == 200
        assert results.json()["cached"] is True
        assert results.json()["highlights"][0]["category"] == "story"
        assert len(generated) == 1

        cached_task = client.post(f"/api/v1/transcriptions/{transcription_id}/highlights?ranker=legacy")
        assert cached_task.status_code == 202
        assert cached_task.json()["status"] == "completed"
        assert len(generated) == 1

        edited = client.patch(
            f"/api/v1/transcriptions/{transcription_id}/segments/1",
            json={"text": "The ending changes after the reveal."},
        )
        assert edited.status_code == 200
        assert client.get(f"/api/v1/transcriptions/{transcription_id}/highlights?ranker=legacy").status_code == 404

        rerun = client.post(f"/api/v1/transcriptions/{transcription_id}/highlights?ranker=legacy")
        assert rerun.status_code == 202
        rerun_task = rerun.json()
        assert rerun_task["status"] in {"queued", "running", "completed"}
        # Background execution can be scheduled just after the request returns.
        # Observe the task through the public API rather than assuming the worker
        # finished before the response was serialized.
        for _ in range(50):
            rerun_state = client.get(f"/api/v1/tasks/{rerun_task['id']}")
            assert rerun_state.status_code == 200
            if rerun_state.json()["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.02)
        assert rerun_state.json()["status"] == "completed", rerun_state.text
        assert len(generated) == 2


def test_local_highlight_analysis_requires_a_configured_model(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda path: {
            "duration_seconds": 10.0,
            "width": 320,
            "height": 180,
            "video_codec": "h264",
            "audio_codec": None,
            "timeline_alignment": {
                "contract_version": "media-presentation-v1",
                "canonical_domain": "player_presentation_seconds",
                "media_origin_seconds": 0.0,
                "media_origin_basis": "fixture",
                "audio_offset_seconds": 0.0,
                "video_offset_seconds": 0.0,
                "transcript_offset_seconds": 0.0,
                "transcript_timestamp_basis": "fixture",
                "streams": {"audio": None, "video": None},
            },
        },
    )
    monkeypatch.setattr(
        local_ai,
        "resolve_model",
        lambda: (_ for _ in ()).throw(local_ai.LocalAIUnavailable("Configure um modelo local.")),
    )
    with TestClient(app) as client:
        transcription_id = _test_transcript(client)
        response = client.post(f"/api/v1/transcriptions/{transcription_id}/highlights?ranker=legacy")
        assert response.status_code == 503


def test_deterministic_highlights_run_without_ollama_and_stay_within_media_duration(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda path: {
            "duration_seconds": 30.0,
            "width": 1280,
            "height": 720,
            "video_codec": "h264",
            "audio_codec": "aac",
            "timeline_alignment": {
                "contract_version": "media-presentation-v1",
                "canonical_domain": "player_presentation_seconds",
                "media_origin_seconds": 0.0,
                "media_origin_basis": "fixture",
                "audio_offset_seconds": 0.5,
                "video_offset_seconds": 0.0,
                "transcript_offset_seconds": 0.5,
                "transcript_timestamp_basis": "fixture",
                "streams": {"audio": None, "video": None},
            },
        },
    )
    monkeypatch.setattr(
        local_ai,
        "resolve_model",
        lambda: (_ for _ in ()).throw(AssertionError("default ranker must not require Ollama")),
    )

    def fake_deterministic(segments, *, config=None, alignment=None, on_progress=None, **kwargs):
        if on_progress:
            on_progress(50.0)
        return [{
            "start_index": 0,
            "end_index": 0,
            "start_seconds": 28.0,
            "end_seconds": 36.0,
            "text": "A complete moment reaches the end.",
            "category": "story",
            "score": 82,
            "rationale": "A clear ending completes the story.",
        }]

    monkeypatch.setattr("app.ai_tasks.suggest_deterministic_highlights", fake_deterministic)
    with TestClient(app) as client:
        transcription_id = _test_transcript(client)
        started = client.post(f"/api/v1/transcriptions/{transcription_id}/highlights")
        assert started.status_code == 202, started.text
        task = started.json()
        assert task["status"] in {"queued", "running", "completed"}
        for _ in range(100):
            state = client.get(f"/api/v1/tasks/{task['id']}")
            if state.json()["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.02)
        assert state.json()["status"] == "completed", state.text

        result = client.get(f"/api/v1/transcriptions/{transcription_id}/highlights")
        assert result.status_code == 200, result.text
        payload = result.json()
        assert payload["model_name"] == "deterministic-ranker-v1"
        assert payload["timestamp_basis"] == "player_presentation_seconds"
        assert payload["highlights"][0]["start_seconds"] == 28.5
        assert payload["highlights"][0]["end_seconds"] == 30.0


@pytest.mark.parametrize(
    ("offset", "outside_interval", "inside_interval", "expected_interval"),
    [
        (2.0, (-5.0, -3.0), (1.0, 2.0), (3.0, 4.0)),
        (-2.0, (0.0, 1.0), (3.0, 4.0), (1.0, 2.0)),
    ],
)
def test_legacy_cache_fallback_is_labeled_and_filters_invalid_intervals(
    tmp_path, monkeypatch, offset, outside_interval, inside_interval, expected_interval
):
    import hashlib

    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    timeline_alignment = {
        "contract_version": "media-presentation-v1",
        "canonical_domain": "player_presentation_seconds",
        "media_origin_seconds": 0.0,
        "media_origin_basis": "fixture",
        "audio_offset_seconds": offset,
        "video_offset_seconds": 0.0,
        "transcript_offset_seconds": offset,
        "transcript_timestamp_basis": "fixture",
        "streams": {"audio": None, "video": None},
    }
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda path: {
            "duration_seconds": 30.0, "width": 1280, "height": 720,
            "video_codec": "h264", "audio_codec": "aac",
            "timeline_alignment": timeline_alignment,
        },
    )
    with TestClient(app) as client:
        transcription_id = _test_transcript(client)
        with database.connect() as connection:
            transcript = connection.execute(
                "SELECT media_id, segments_json FROM transcriptions WHERE id=?",
                (transcription_id,),
            ).fetchone()
            fingerprint = hashlib.sha256(transcript["segments_json"].encode("utf-8")).hexdigest()
            invalid = {
                "start_index": 0, "end_index": 0,
                "start_seconds": outside_interval[0], "end_seconds": outside_interval[1],
                "text": "outside media", "category": "story", "score": 70,
                "rationale": "Old cached result outside the media.",
            }
            valid = {
                "start_index": 0, "end_index": 1,
                "start_seconds": inside_interval[0], "end_seconds": inside_interval[1],
                "text": "valid interval", "category": "story", "score": 80,
                "rationale": "This interval remains inside the media.",
            }
            reversed_interval = dict(valid, start_seconds=5.0, end_seconds=4.0)
            connection.execute(
                """
                INSERT INTO local_highlight_cache (
                    transcription_id, transcript_fingerprint, model_digest, model_name,
                    engine_version, results_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    transcription_id, fingerprint, "legacy-fixture", "editor:latest",
                    local_ai.ENGINE_VERSION,
                    json.dumps([invalid, reversed_interval, valid]),
                    "2026-12-07T00:00:00+00:00",
                ),
            )

        fallback = client.get(f"/api/v1/transcriptions/{transcription_id}/highlights")
        assert fallback.status_code == 200, fallback.text
        payload = fallback.json()
        assert payload["ranker"] == "legacy"
        assert payload["model_name"] == "editor:latest"
        assert len(payload["highlights"]) == 1
        actual = payload["highlights"][0]
        assert (actual["start_seconds"], actual["end_seconds"]) == expected_interval

        explicit_legacy = client.get(
            f"/api/v1/transcriptions/{transcription_id}/highlights?ranker=legacy"
        )
        assert explicit_legacy.status_code == 200
        assert explicit_legacy.json()["ranker"] == "legacy"


@pytest.mark.parametrize("invalid_duration", ["not-a-duration", float("inf")])
def test_highlight_analysis_returns_409_for_invalid_persisted_duration(
    tmp_path, monkeypatch, invalid_duration
):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda path: {
            "duration_seconds": 30.0, "width": 1280, "height": 720,
            "video_codec": "h264", "audio_codec": "aac",
            "timeline_alignment": {
                "contract_version": "media-presentation-v1",
                "canonical_domain": "player_presentation_seconds",
                "media_origin_seconds": 0.0,
                "media_origin_basis": "fixture",
                "audio_offset_seconds": 0.0,
                "video_offset_seconds": 0.0,
                "transcript_offset_seconds": 0.0,
                "transcript_timestamp_basis": "fixture",
                "streams": {"audio": None, "video": None},
            },
        },
    )
    with TestClient(app) as client:
        transcription_id = _test_transcript(client)
        with database.connect() as connection:
            media_id = connection.execute(
                "SELECT media_id FROM transcriptions WHERE id=?", (transcription_id,)
            ).fetchone()["media_id"]
            connection.execute(
                "UPDATE media SET duration_seconds=? WHERE id=?",
                (invalid_duration, media_id),
            )
        response = client.post(f"/api/v1/transcriptions/{transcription_id}/highlights")
        assert response.status_code == 409, response.text


def test_invalid_deterministic_worker_input_is_diagnosed_without_echoing_transcript(tmp_path, monkeypatch):
    import hashlib
    from app.ai_tasks import run_local_highlight_task

    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda path: {
            "duration_seconds": 30.0, "width": 1280, "height": 720,
            "video_codec": "h264", "audio_codec": "aac",
            "timeline_alignment": {
                "contract_version": "media-presentation-v1",
                "canonical_domain": "player_presentation_seconds",
                "media_origin_seconds": 0.0,
                "media_origin_basis": "fixture",
                "audio_offset_seconds": 0.0,
                "video_offset_seconds": 0.0,
                "transcript_offset_seconds": 0.0,
                "transcript_timestamp_basis": "fixture",
                "streams": {"audio": None, "video": None},
            },
        },
    )
    private_text = "PRIVATE_TRANSCRIPT_SENTINEL"
    invalid_segments = [{"start": 7.0, "end": 6.0, "text": private_text}]
    with TestClient(app) as client:
        transcription_id = _test_transcript(client)
        task_id = "invalid-ranker-worker-input"
        timestamp = "2026-12-07T00:00:00+00:00"
        raw_segments = json.dumps(invalid_segments)
        fingerprint = hashlib.sha256(raw_segments.encode("utf-8")).hexdigest()
        with database.connect() as connection:
            transcript = connection.execute(
                "SELECT media_id FROM transcriptions WHERE id=?", (transcription_id,)
            ).fetchone()
            connection.execute(
                "UPDATE transcriptions SET segments_json=? WHERE id=?",
                (raw_segments, transcription_id),
            )
            media = connection.execute(
                "SELECT project_id FROM media WHERE id=?", (transcript["media_id"],)
            ).fetchone()
            connection.execute(
                """
                INSERT INTO tasks (
                    id, kind, project_id, media_id, status, progress, message,
                    error_message, result_id, created_at, updated_at
                ) VALUES (?, 'highlight_analysis', ?, ?, 'queued', 0, ?, NULL, NULL, ?, ?)
                """,
                (task_id, media["project_id"], transcript["media_id"], "Queued", timestamp, timestamp),
            )
            connection.execute(
                """
                INSERT INTO local_highlight_jobs (
                    task_id, transcription_id, transcript_fingerprint, model_name, model_digest
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    task_id, transcription_id, fingerprint,
                    "deterministic-ranker-v1", "deterministic-ranker-v1",
                ),
            )

        run_local_highlight_task(task_id)
        with database.connect() as connection:
            failed = connection.execute(
                "SELECT status, error_message FROM tasks WHERE id=?", (task_id,)
            ).fetchone()
        assert failed["status"] == "failed"
        assert "DeterministicClipInputError" in failed["error_message"]
        assert private_text not in failed["error_message"]


def test_offline_ranker_import_transcription_to_mp4_export(tmp_path, monkeypatch):
    import hashlib
    import shutil
    import subprocess
    from pathlib import Path

    from app.media import probe_video

    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("FFmpeg and ffprobe are required for the media integration check.")

    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    source = tmp_path / "ranker-source.mp4"
    subprocess.run(
        [
            ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=teal:s=160x120:r=24:d=72",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=72",
            "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            str(source),
        ],
        check=True,
        capture_output=True,
    )
    source_digest_before = hashlib.sha256(source.read_bytes()).hexdigest()
    segments = [
        {"start": 0.0, "end": 5.0, "text": "Olá pessoal, sejam bem-vindos ao episódio de hoje."},
        {"start": 6.0, "end": 12.0, "text": "Você já se perguntou por que tantos projetos de software atrasam?"},
        {"start": 12.2, "end": 20.0, "text": "O problema é que as equipes começam a codificar antes de validar os contratos de dados."},
        {"start": 20.3, "end": 28.0, "text": "Por isso que a arquitetura modular com testes determinísticos economiza semanas de retrabalho!"},
        {"start": 30.0, "end": 38.0, "text": "Vamos agora comentar sobre o clima desta semana na cidade."},
        {"start": 38.5, "end": 46.0, "text": "Parece que vai chover bastante durante a tarde."},
        {"start": 48.0, "end": 55.0, "text": "Na verdade, existe uma segunda técnica essencial para escalar sistemas locais."},
        {"start": 55.3, "end": 63.0, "text": "Quando você limita a geração de candidatos com complexidade linear, o processamento roda em milissegundos."},
        {"start": 63.2, "end": 71.0, "text": "Esse resultado garante previsibilidade mesmo em podcasts de três horas."},
    ]

    def fake_transcription_worker(task_id):
        with database.connect() as connection:
            task = connection.execute("SELECT media_id FROM tasks WHERE id=?", (task_id,)).fetchone()
            transcript_id = "offline-e2e-transcript"
            connection.execute(
                """
                INSERT INTO transcriptions (
                    id, media_id, language, language_probability, model_name,
                    segments_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (transcript_id, task["media_id"], "en", 0.99, "test-transcriber",
                 json.dumps(segments), "2026-12-07T00:00:00+00:00"),
            )
            connection.execute(
                "UPDATE tasks SET status='completed', progress=100, result_id=?, updated_at=? WHERE id=?",
                (transcript_id, "2026-12-07T00:00:00+00:00", task_id),
            )

    monkeypatch.setattr("app.main.transcription_setup_error", lambda: None)
    monkeypatch.setattr("app.main.run_transcription_task", fake_transcription_worker)
    monkeypatch.setattr(
        local_ai, "resolve_model",
        lambda: (_ for _ in ()).throw(AssertionError("offline path must not resolve Ollama")),
    )

    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Offline Creator Alpha"}).json()
        imported = client.post(
            f"/api/v1/projects/{project['id']}/media",
            files={"file": ("ranker-source.mp4", source.read_bytes(), "video/mp4")},
        )
        assert imported.status_code == 201, imported.text
        media = imported.json()

        transcription_task = client.post(
            f"/api/v1/projects/{project['id']}/media/{media['id']}/transcriptions"
        )
        assert transcription_task.status_code == 202, transcription_task.text
        for _ in range(100):
            state = client.get(f"/api/v1/tasks/{transcription_task.json()['id']}")
            assert state.status_code == 200, state.text
            if state.json()["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.02)
        assert state.json()["status"] == "completed", state.text
        transcript = client.get(f"/api/v1/transcriptions/{state.json()['result_id']}")
        assert transcript.status_code == 200, transcript.text
        transcription_id = transcript.json()["id"]

        started = client.post(f"/api/v1/transcriptions/{transcription_id}/highlights")
        assert started.status_code == 202, started.text
        task = started.json()
        for _ in range(100):
            state = client.get(f"/api/v1/tasks/{task['id']}")
            if state.json()["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.02)
        assert state.json()["status"] == "completed", state.text

        suggestions = client.get(f"/api/v1/transcriptions/{transcription_id}/highlights")
        assert suggestions.status_code == 200, suggestions.text
        assert suggestions.json()["timestamp_basis"] == "player_presentation_seconds"
        assert suggestions.json()["ranker"] == "deterministic"
        assert suggestions.json()["highlights"], "the real deterministic ranker should return a candidate"
        suggestion = suggestions.json()["highlights"][0]
        assert 0 <= suggestion["start_seconds"] < suggestion["end_seconds"] <= media["duration_seconds"]
        exported = client.post(
            f"/api/v1/projects/{project['id']}/media/{media['id']}/clips",
            json={"start_seconds": suggestion["start_seconds"], "end_seconds": suggestion["end_seconds"]},
        )
        assert exported.status_code == 201, exported.text
        clip_file = client.get(f"/api/v1/clips/{exported.json()['id']}/file")
        assert clip_file.status_code == 200
        assert len(clip_file.content) > 0
        with database.connect() as connection:
            output_path = connection.execute(
                "SELECT output_path FROM clips WHERE id=?", (exported.json()["id"],)
            ).fetchone()["output_path"]
        metadata = probe_video(Path(output_path))
        expected_duration = suggestion["end_seconds"] - suggestion["start_seconds"]
        assert abs(metadata["duration_seconds"] - expected_duration) < 0.15
        assert source.exists(), "export must leave the user-selected source in place"
        assert hashlib.sha256(source.read_bytes()).hexdigest() == source_digest_before


def test_queued_local_highlight_task_can_be_cancelled(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda path: {"duration_seconds": 30.0, "width": 1280, "height": 720,
                "video_codec": "h264", "audio_codec": "aac",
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
                }},
    )
    with TestClient(app) as client:
        transcription_id = _test_transcript(client)
        task_id = "queued-highlight-cancel"
        timestamp = "2026-01-01T00:00:00+00:00"
        with database.connect() as connection:
            media_id = connection.execute(
                "SELECT media_id FROM transcriptions WHERE id=?", (transcription_id,)
            ).fetchone()["media_id"]
            project_id = connection.execute(
                "SELECT project_id FROM media WHERE id=?", (media_id,)
            ).fetchone()["project_id"]
            connection.execute(
                """INSERT INTO tasks (id, kind, project_id, media_id, status, progress,
                   message, error_message, result_id, created_at, updated_at)
                   VALUES (?, 'highlight_analysis', ?, ?, 'queued', 0, 'Waiting', NULL, NULL, ?, ?)""",
                (task_id, project_id, media_id, timestamp, timestamp),
            )
        response = client.post(f"/api/v1/tasks/{task_id}/cancel")
        assert response.status_code == 200
        assert response.json()["status"] == "cancelled"
        assert "Analysis cancelled" in response.json()["message"]


def test_clip_subtitles_are_clipped_and_rebased_to_export_time(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda path: {"duration_seconds": 30.0, "width": 1280, "height": 720,
                "video_codec": "h264", "audio_codec": "aac",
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
                }},
    )
    with TestClient(app) as client:
        transcription_id = _test_transcript(client)
        clip_id = "caption-export-test"
        timestamp = "2026-01-01T00:00:00+00:00"
        with database.connect() as connection:
            transcript = connection.execute(
                "SELECT media_id FROM transcriptions WHERE id=?", (transcription_id,)
            ).fetchone()
            media = connection.execute(
                "SELECT project_id FROM media WHERE id=?", (transcript["media_id"],)
            ).fetchone()
            connection.execute(
                """INSERT INTO clips (id, project_id, media_id, start_seconds, end_seconds,
                   aspect_ratio, output_path, size_bytes, created_at)
                   VALUES (?, ?, ?, 2.5, 5.5, 'original', 'clip.mp4', 10, ?)""",
                (clip_id, media["project_id"], transcript["media_id"], timestamp),
            )
        srt = client.get(f"/api/v1/clips/{clip_id}/subtitles?format=srt")
        assert srt.status_code == 200
        assert "00:00:00,000 --> 00:00:00,500" in srt.text
        assert "00:00:00,500 --> 00:00:02,500" in srt.text
        assert "00:00:02,500 --> 00:00:03,000" in srt.text
        assert srt.text.count("--> ") == 3
        vtt = client.get(f"/api/v1/clips/{clip_id}/subtitles?format=vtt")
        assert vtt.status_code == 200
        assert vtt.text.startswith("WEBVTT")
        assert "00:00:00.000 --> 00:00:00.500" in vtt.text


def test_local_embedding_uses_ollama_api_and_validates_vectors(monkeypatch):
    from app import local_ai

    requests = []

    def fake_request(method, path, payload=None):
        requests.append((method, path, payload))
        return {"embeddings": [[0.25, -0.5], [1.0, 0.0]]}

    monkeypatch.setattr(local_ai, "_request_json", fake_request)
    model = local_ai.LocalModel(name="local-embed", digest="digest")
    vectors = local_ai.embed_texts(["first text", "second text"], model)
    assert vectors == [[0.25, -0.5], [1.0, 0.0]]
    assert requests == [(
        "POST",
        "/api/embed",
        {
            "model": "local-embed",
            "input": ["first text", "second text"],
            "truncate": True,
            "keep_alive": "5m",
        },
    )]

    monkeypatch.setattr(
        local_ai,
        "_request_json",
        lambda *args, **kwargs: {"embeddings": [[float("nan")]]},
    )
    with pytest.raises(local_ai.LocalAIInvalidResponse):
        local_ai.embed_texts(["valid"], model)


def test_repeated_text_highlights_are_flagged_without_being_removed(monkeypatch):
    segments = [
        {"start": 0, "end": 1, "text": "The unexpected ending changes the story"},
        {"start": 1, "end": 2, "text": "for everyone watching"},
        {"start": 2, "end": 3, "text": "today"},
        {"start": 20, "end": 21, "text": "The unexpected ending changes the story"},
        {"start": 21, "end": 22, "text": "for everyone watching"},
        {"start": 22, "end": 23, "text": "tonight"},
    ]
    monkeypatch.setattr(
        local_ai,
        "_propose_chunk",
        lambda chunk, model: [
            {"start_index": 0, "end_index": 2, "category": "overall", "score": 92, "rationale": "A complete moment with a clear ending."},
            {"start_index": 3, "end_index": 5, "category": "overall", "score": 84, "rationale": "A second moment with similar wording."},
        ],
    )
    suggestions = local_ai.suggest_highlights(
        segments,
        local_ai.LocalModel("editor:latest", "test-digest"),
    )

    assert len(suggestions) == 2
    assert suggestions[0].get("duplicate_of_start_seconds") is None
    assert suggestions[1]["duplicate_of_start_seconds"] == suggestions[0]["start_seconds"]
    assert not local_ai._is_textual_duplicate(
        suggestions[0]["text"],
        "A completely different topic appears in a separate recording.",
    )

def test_local_clip_metadata_is_validated_cached_and_retrievable(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda path: {"duration_seconds": 30.0, "width": 1280, "height": 720,
                      "video_codec": "h264", "audio_codec": "aac",
                      "timeline_alignment": {
                          "contract_version": "media-presentation-v1",
                          "canonical_domain": "player_presentation_seconds",
                          "media_origin_seconds": 0.0,
                          "media_origin_basis": "fixture",
                          "audio_offset_seconds": 0.5,
                          "video_offset_seconds": 0.25,
                          "transcript_offset_seconds": 0.5,
                          "transcript_timestamp_basis": "fixture",
                          "streams": {"audio": None, "video": None},
                      }},
    )
    model = local_ai.LocalModel("editor:latest", "metadata-digest")
    monkeypatch.setattr(local_ai, "resolve_model", lambda: model)
    received = []

    def fake_generate(segments, current_model, style):
        received.append((segments, current_model, style))
        return {
            "titles": ["A clear moment", "Why the ending changed", "A useful story"],
            "description": "A short description grounded in the selected transcript.",
            "hashtags": ["podcast", "story"],
            "keywords": ["story", "ending"],
            "thumbnail_idea": "A simple frame showing the speaker at the reveal.",
            "classification": "Story",
        }

    monkeypatch.setattr(local_ai, "generate_clip_metadata", fake_generate)
    with TestClient(app) as client:
        transcription_id = _test_transcript(client)
        started = client.post(
            f"/api/v1/transcriptions/{transcription_id}/metadata",
            json={"start_seconds": 2.5, "end_seconds": 6.5, "style": "curiosity"},
        )
        assert started.status_code == 202, started.text
        task_id = started.json()["id"]
        for _ in range(100):
            state = client.get(f"/api/v1/tasks/{task_id}")
            assert state.status_code == 200
            if state.json()["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.02)
        assert state.json()["status"] == "completed", state.text
        assert [segment["text"] for segment in received[0][0]] == [
            "A character starts telling a story.",
            "The unexpected ending changes the meaning.",
            "Everyone laughs at the conclusion.",
        ]
        assert received[0][1] == model
        assert received[0][2] == "curiosity"

        params = {"start_seconds": 2.5, "end_seconds": 6.5, "style": "curiosity"}
        saved = client.get(f"/api/v1/transcriptions/{transcription_id}/metadata", params=params)
        assert saved.status_code == 200, saved.text
        assert saved.json()["cached"] is True
        assert saved.json()["titles"][0] == "A clear moment"
        assert saved.json()["hashtags"] == ["podcast", "story"]

        cached_task = client.post(
            f"/api/v1/transcriptions/{transcription_id}/metadata",
            json=params,
        )
        assert cached_task.status_code == 202
        assert cached_task.json()["status"] == "completed"
        assert len(received) == 1

        invalid = client.post(
            f"/api/v1/transcriptions/{transcription_id}/metadata",
            json={"start_seconds": 1, "end_seconds": 302},
        )
        assert invalid.status_code == 422

def test_clip_metadata_model_output_is_structured_and_bounded(monkeypatch):
    response = {
        "message": {
            "content": json.dumps({
                "titles": ["A clear title", "A curious question", "A useful takeaway"],
                "description": "A concise description.",
                "hashtags": ["#podcast", "story"],
                "keywords": ["interview", "story"],
                "thumbnail_idea": "Speaker reacting during the reveal.",
                "classification": "Interview",
            })
        }
    }
    requests = []
    monkeypatch.setattr(local_ai, "_request_json", lambda method, path, payload: requests.append((method, path, payload)) or response)
    model = local_ai.LocalModel("editor:latest", "digest")
    result = local_ai.generate_clip_metadata(
        [{"start": 1, "end": 2, "text": "The guest explains the result."}],
        model,
        "educational",
    )
    assert result["titles"] == ["A clear title", "A curious question", "A useful takeaway"]
    assert result["hashtags"] == ["podcast", "story"]
    assert requests[0][0:2] == ("POST", "/api/chat")
    assert requests[0][2]["stream"] is False
    assert "what the viewer can learn" in requests[0][2]["messages"][1]["content"]

    invalid_payload = {**json.loads(response["message"]["content"]), "titles": ["Only one"]}
    invalid = {"message": {"content": json.dumps(invalid_payload)}}
    monkeypatch.setattr(local_ai, "_request_json", lambda *args, **kwargs: invalid)
    with pytest.raises(local_ai.LocalAIInvalidResponse):
        local_ai.generate_clip_metadata(
            [{"start": 1, "end": 2, "text": "The guest explains the result."}],
            model,
        )


def test_editor_command_interpreter_returns_allowlisted_proposals(monkeypatch):
    calls = []
    raw = {
        "action": "increase_caption_size", "amount": 12,
        "aspect_ratio": "original", "fit_mode": "fit", "reason": "Aumenta a leitura das legendas.",
    }
    monkeypatch.setattr(local_ai, "_request_json", lambda method, path, payload: (
        calls.append((method, path, payload)) or {"message": {"content": json.dumps(raw)}}
    ))
    proposal = local_ai.interpret_edit_command("  Aumente as legendas  ", local_ai.LocalModel("editor", "digest"))
    assert proposal == raw
    assert calls[0][0:2] == ("POST", "/api/chat")
    assert calls[0][2]["format"]["properties"]["action"]["enum"] == sorted(local_ai.EDIT_COMMAND_ACTIONS)
    user_prompt = calls[0][2]["messages"][1]["content"]
    assert '"Aumente as legendas"' in user_prompt
    assert "transcription" not in user_prompt.lower()
    assert "video bytes" not in user_prompt.lower()


def test_editor_command_interpreter_rejects_malformed_model_output(monkeypatch):
    monkeypatch.setattr(local_ai, "_request_json", lambda *_: {
        "message": {"content": json.dumps({
            "action": ["delete_all"], "amount": 0, "aspect_ratio": "original",
            "fit_mode": "fit", "reason": "Unsupported action",
        })}
    })
    with pytest.raises(local_ai.LocalAIInvalidResponse):
        local_ai.interpret_edit_command("Faça algo", local_ai.LocalModel("editor", "digest"))


def test_editor_command_interpreter_bounds_input(monkeypatch):
    monkeypatch.setattr(local_ai, "_request_json", lambda *_: pytest.fail("Model must not be called"))
    with pytest.raises(local_ai.LocalAIInputError):
        local_ai.interpret_edit_command("x", local_ai.LocalModel("editor", "digest"))
    with pytest.raises(local_ai.LocalAIInputError):
        local_ai.interpret_edit_command("x" * 301, local_ai.LocalModel("editor", "digest"))


def test_editor_command_preview_route_uses_only_local_interpreter(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    model = local_ai.LocalModel("editor", "local-digest")
    calls = []
    scheduler_calls = []
    class InlineScheduler:
        def run(self, function, *args):
            scheduler_calls.append(function.__name__)
            return function(*args)
    monkeypatch.setattr("app.main.AI_TASK_SCHEDULER", InlineScheduler())
    monkeypatch.setattr("app.main.local_ai.resolve_model", lambda: model)
    monkeypatch.setattr("app.main.local_ai.interpret_edit_command", lambda command, selected: (
        calls.append((command, selected.name)) or {
            "action": "set_aspect_ratio", "amount": 0, "aspect_ratio": "9:16",
            "fit_mode": "fill", "reason": "Cria uma versão vertical.",
        }
    ))
    with TestClient(app) as client:
        response = client.post("/api/v1/edit-command/preview", json={"command": "  Faça vertical  "})
    assert response.status_code == 200, response.text
    assert calls == [("Faça vertical", "editor")]
    assert scheduler_calls == ["<lambda>"]
    assert response.json()["model_name"] == "editor"
    assert response.json()["aspect_ratio"] == "9:16"


def test_editor_command_preview_route_reports_missing_local_model(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr("app.main.local_ai.resolve_model", lambda: (_ for _ in ()).throw(local_ai.LocalAIUnavailable("Ollama indisponível")))
    with TestClient(app) as client:
        response = client.post("/api/v1/edit-command/preview", json={"command": "Aumente legendas"})
    assert response.status_code == 503
    assert response.json()["detail"] == "Ollama indisponível"
