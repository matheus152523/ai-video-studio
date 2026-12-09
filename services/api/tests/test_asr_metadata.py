from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from types import SimpleNamespace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import database, transcription
from app.main import app
from app.asr_metadata import (
    ASRMetadataError,
    capture_segment_metadata,
    capture_transcription_metadata,
    effective_decode_parameters,
    validate_asr_metadata,
)


def _segment(**overrides):
    values = {
        "start": 1.23456,
        "end": 2.34567,
        "avg_logprob": -0.2,
        "no_speech_prob": 0.0,
        "compression_ratio": 1.4,
        "temperature": 0.0,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _word(**overrides):
    values = {"start": 1.23456, "end": 1.75, "word": "hello", "probability": 0.0}
    values.update(overrides)
    return SimpleNamespace(**values)


def test_segment_capture_preserves_values_nulls_absence_zero_and_words():
    segment = _segment(avg_logprob=0.0, no_speech_prob=None)
    value = capture_segment_metadata(segment, "Hello", [_word(), _word(word="world", probability=None)], 0)

    assert value["schema_version"] == 1
    assert value["source_text_sha256"] == hashlib.sha256(b"Hello").hexdigest()
    assert value["timestamp_domain"] == "transcription_audio_relative_seconds"
    assert value["raw_timing"] == {"start_seconds": 1.23456, "end_seconds": 2.34567}
    assert value["signals"] == {
        "avg_logprob": 0.0,
        "no_speech_prob": None,
        "compression_ratio": 1.4,
        "temperature": 0.0,
    }
    assert value["word_evidence"][0]["probability"] == 0.0
    assert value["word_evidence"][1]["probability"] is None
    assert "probability" not in capture_segment_metadata(
        segment, "Hello", [SimpleNamespace(start=1, end=2, word="hello")], 0
    )["word_evidence"][0]


def test_capture_does_not_invent_unavailable_fields():
    segment = SimpleNamespace(start=0, end=1)
    captured = capture_segment_metadata(segment, "speech", [], 0)
    assert captured["signals"] == {}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("avg_logprob", float("nan")),
        ("avg_logprob", float("inf")),
        ("avg_logprob", 0.01),
        ("no_speech_prob", -0.1),
        ("no_speech_prob", 1.01),
        ("compression_ratio", float("inf")),
        ("temperature", 1.1),
        ("temperature", True),
    ],
)
def test_capture_rejects_invalid_segment_signals(field, value):
    with pytest.raises(ASRMetadataError):
        capture_segment_metadata(_segment(**{field: value}), "speech", [], 0)


@pytest.mark.parametrize(
    ("start", "end"),
    [(float("nan"), 1), (0, float("inf")), (2, 1), (-0.1, 1)],
)
def test_capture_rejects_invalid_timestamps(start, end):
    with pytest.raises(ASRMetadataError):
        capture_segment_metadata(_segment(start=start, end=end), "speech", [], 0)


def test_word_probabilities_and_timestamps_are_validated():
    with pytest.raises(ASRMetadataError):
        capture_segment_metadata(_segment(), "speech", [_word(probability=float("nan"))], 0)
    with pytest.raises(ASRMetadataError):
        capture_segment_metadata(_segment(), "speech", [_word(start=2, end=1)], 0)


def test_decode_parameters_capture_explicit_values_and_pinned_defaults(tmp_path):
    def transcribe(audio, *, language=None, beam_size=5, temperature=(0.0, 0.2), vad_filter=True):
        return audio

    parameters = effective_decode_parameters(
        transcribe, {"beam_size": 3, "vad_filter": True}
    )
    assert parameters == {
        "language": None,
        "beam_size": 3,
        "temperature": [0.0, 0.2],
        "vad_filter": True,
    }

    model_path = tmp_path / "small-local"
    model_path.mkdir()
    (model_path / "config.json").write_text("{}", encoding="utf-8")
    provenance = capture_transcription_metadata(
        model_name=model_path.name,
        model_path=model_path,
        transcribe_method=transcribe,
        explicit_parameters={"beam_size": 3, "vad_filter": True},
        info=SimpleNamespace(language="en", language_probability=0.0),
    )
    provenance["segments"] = [capture_segment_metadata(_segment(), "speech", [], 0)]
    checked = validate_asr_metadata(provenance)
    assert checked["language_probability"] == 0.0
    assert checked["model"]["identifier"] == "small-local"
    assert checked["segments"][0]["signals"]["avg_logprob"] == -0.2


def test_validator_rejects_non_finite_json_values():
    metadata = {
        "schema_version": 1,
        "provider": "faster-whisper",
        "provider_version": "1.2.1",
        "model": {"identifier": "small", "version": None, "revision": None, "asset_state_sha256": None},
        "model_load_parameters": {},
        "decode_parameters": {},
        "timestamp_domain": "transcription_audio_relative_seconds",
        "segments": [capture_segment_metadata(_segment(), "speech", [], 0)],
    }
    metadata["segments"][0]["signals"]["avg_logprob"] = float("nan")
    with pytest.raises(ASRMetadataError):
        validate_asr_metadata(metadata)
    with pytest.raises(ValueError):
        json.dumps(metadata, allow_nan=False)


def test_transcribe_media_captures_segment_and_word_metadata(tmp_path, monkeypatch):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"synthetic")
    model_path = tmp_path / "small-local"
    model_path.mkdir()
    (model_path / "model.bin").write_bytes(b"weights")
    (model_path / "config.json").write_text("{}", encoding="utf-8")
    (model_path / "tokenizer.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("AI_VIDEO_STUDIO_WHISPER_MODEL", str(model_path))
    monkeypatch.setattr(transcription, "setup_error", lambda: None)
    monkeypatch.setattr(transcription.shutil, "which", lambda _: "ffmpeg")
    monkeypatch.setattr(transcription, "data_directory", lambda: tmp_path / "data")
    monkeypatch.setattr(transcription, "_load_pcm16_mono_wav", lambda *args, **kwargs: object())
    monkeypatch.setattr(transcription, "_schedule_whisper_model_expiry", lambda _model: None)

    class FakeProcess:
        returncode = 0

        def poll(self):
            return 0

    def fake_popen(arguments, **kwargs):
        Path(arguments[-1]).write_bytes(b"temporary wav")
        return FakeProcess()

    monkeypatch.setattr(transcription.subprocess, "Popen", fake_popen)
    word = _word()
    segment = _segment(text=" Hello ", words=[word])
    info = SimpleNamespace(language="en", language_probability=0.0)

    class FakeModel:
        def transcribe(self, audio, *, beam_size=5, vad_filter=True, word_timestamps=False):
            assert audio is not None
            return iter([segment]), info

    class FakeWhisperModel:
        __module__ = "faster_whisper.fake"

    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=FakeWhisperModel))
    monkeypatch.setattr(transcription, "_get_cached_whisper_model", lambda *_: FakeModel())

    result = transcription.transcribe_media(source, 3.0)
    assert result["segments"][0]["text"] == "Hello"
    assert result["segments"][0]["start"] == 1.235
    asr = result["asr_metadata"]
    assert asr["provider"] == "faster-whisper"
    assert asr["model"]["identifier"] == "small-local"
    assert asr["model_load_parameters"]["device"] == "cpu"
    assert asr["model_load_parameters"]["compute_type"] == "int8"
    assert 1 <= asr["model_load_parameters"]["cpu_threads"] <= 8
    assert asr["decode_parameters"]["beam_size"] == 5
    assert asr["decode_parameters"]["word_timestamps"] is True
    assert asr["language_probability"] == 0.0
    evidence = asr["segments"][0]
    assert evidence["raw_timing"] == {"start_seconds": 1.23456, "end_seconds": 2.34567}
    assert evidence["signals"]["no_speech_prob"] == 0.0
    assert evidence["word_evidence"][0]["probability"] == 0.0
    assert evidence["word_evidence"][0]["raw_timing"]["start_seconds"] == 1.23456


def test_old_sqlite_transcription_table_gets_additive_nullable_metadata_column(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    path = tmp_path / "studio.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute(
            """CREATE TABLE transcriptions (
               id TEXT PRIMARY KEY, media_id TEXT NOT NULL, language TEXT,
               language_probability REAL, model_name TEXT NOT NULL,
               segments_json TEXT NOT NULL, created_at TEXT NOT NULL)"""
        )
        connection.execute(
            "INSERT INTO transcriptions VALUES ('old', 'media', 'en', NULL, 'local', '[]', 'date')"
        )

    database.initialize_database()
    with database.connect() as connection:
        columns = {row["name"]: row for row in connection.execute("PRAGMA table_info(transcriptions)")}
        assert "asr_metadata_json" in columns
        assert columns["asr_metadata_json"]["notnull"] == 0
        assert connection.execute("SELECT segments_json FROM transcriptions WHERE id='old'").fetchone()[0] == "[]"


def _persisted_transcript_fixture(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda _path: {"duration_seconds": 3.0, "width": 160, "height": 90,
                       "video_codec": "h264", "audio_codec": "aac"},
    )
    project = None
    media = None
    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "ASR evidence"}).json()
        media_response = client.post(
            f"/api/v1/projects/{project['id']}/media",
            files={"file": ("source.mp4", b"synthetic local video", "video/mp4")},
        )
        assert media_response.status_code == 201, media_response.text
        media = media_response.json()

        text = "Recognized source"
        segment = {"start": 0.0, "end": 1.25, "text": text,
                   "words": [{"start": 0.0, "end": 0.6, "text": "Recognized"},
                             {"start": 0.61, "end": 1.25, "text": "source"}]}
        metadata = {
            "schema_version": 1,
            "provider": "faster-whisper",
            "provider_version": "1.2.1",
            "model": {"identifier": "tiny-local", "version": None, "revision": None,
                      "asset_state_sha256": None},
            "model_load_parameters": {"device": "cpu", "compute_type": "int8",
                                      "cpu_threads": 4, "num_workers": 1,
                                      "local_files_only": True},
            "decode_parameters": {"beam_size": 5, "word_timestamps": True},
            "timestamp_domain": "transcription_audio_relative_seconds",
            "language": "en",
            "language_probability": 0.0,
            "segments": [{
                "schema_version": 1,
                "source_text_sha256": hashlib.sha256(text.encode()).hexdigest(),
                "timestamp_domain": "transcription_audio_relative_seconds",
                "raw_timing": {"start_seconds": 0.0, "end_seconds": 1.25},
                "signals": {"avg_logprob": 0.0, "no_speech_prob": None,
                            "compression_ratio": 1.0, "temperature": 0.0},
                "word_evidence": [
                    {"index": 0,
                     "raw_timing": {"start_seconds": 0.0, "end_seconds": 0.6}, "probability": 0.0},
                    {"index": 1,
                     "raw_timing": {"start_seconds": 0.61, "end_seconds": 1.25}, "probability": None},
                ],
            }],
        }
        metadata = validate_asr_metadata(metadata)
        with database.connect() as connection:
            connection.execute(
                """INSERT INTO transcriptions
                   (id, media_id, language, language_probability, model_name,
                    segments_json, asr_metadata_json, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                ("asr-transcript", media["id"], "en", 0.0, "tiny-local",
                 json.dumps([segment], separators=(",", ":")),
                 json.dumps(metadata, separators=(",", ":"), allow_nan=False),
                 "2026-12-09T00:00:00+00:00"),
            )
        yield client, project, media, segment, metadata


def test_persistence_manual_edit_undo_redo_and_ranker_compatibility(tmp_path, monkeypatch):
    from app.clip_intelligence_deterministic.contracts import normalize_transcript_segments

    for client, _project, _media, original_segment, _metadata in _persisted_transcript_fixture(tmp_path, monkeypatch):
        url = "/api/v1/transcriptions/asr-transcript"
        response = client.get(url)
        assert response.status_code == 200, response.text
        transcript = response.json()
        assert transcript["asr_provenance"]["provider_version"] == "1.2.1"
        evidence = transcript["segments"][0]["asr_metadata"]
        assert evidence["text_matches_source"] is True
        assert evidence["signals"] == {"avg_logprob": 0.0, "no_speech_prob": None,
                                       "compression_ratio": 1.0, "temperature": 0.0}
        assert transcript["segments"][0]["words"][0]["probability"] == 0.0
        assert transcript["segments"][0]["words"][1]["probability"] is None
        raw = database.connect()
        try:
            stored_segments = json.loads(raw.execute(
                "SELECT segments_json FROM transcriptions WHERE id='asr-transcript'"
            ).fetchone()[0])
        finally:
            raw.close()
        assert stored_segments[0] == original_segment
        assert "asr_metadata" not in stored_segments[0]
        assert normalize_transcript_segments([original_segment]) == normalize_transcript_segments(transcript["segments"])

        edited = client.patch(f"{url}/segments/0", json={"text": "Corrected manually"}).json()
        assert edited["segments"][0]["words"] == []
        assert edited["segments"][0]["asr_metadata"]["text_matches_source"] is False
        assert edited["segments"][0]["asr_metadata"]["signals"]["avg_logprob"] == 0.0
        with database.connect() as connection:
            stored_segments = json.loads(connection.execute(
                "SELECT segments_json FROM transcriptions WHERE id='asr-transcript'"
            ).fetchone()[0])
            stored_metadata = json.loads(connection.execute(
                "SELECT asr_metadata_json FROM transcriptions WHERE id='asr-transcript'"
            ).fetchone()[0])
        assert stored_segments[0]["words"] == []
        assert stored_metadata["segments"][0]["source_words"] == original_segment["words"]

        undone = client.post(f"{url}/segments/0/undo").json()
        assert undone["segments"][0]["text"] == original_segment["text"]
        assert undone["segments"][0]["asr_metadata"]["text_matches_source"] is True
        assert undone["segments"][0]["words"] == []
        assert undone["segments"][0]["asr_metadata"]["source_words"] == original_segment["words"]
        redone = client.post(f"{url}/segments/0/redo").json()
        assert redone["segments"][0]["asr_metadata"]["text_matches_source"] is False
        assert redone["segments"][0]["words"] == []


def test_backup_restore_preserves_asr_metadata_and_old_backup_remains_supported(tmp_path, monkeypatch):
    for client, project, _media, _segment, metadata in _persisted_transcript_fixture(tmp_path, monkeypatch):
        import io
        import zipfile

        backup = client.get(f"/api/v1/projects/{project['id']}/backup")
        assert backup.status_code == 200, backup.text
        with zipfile.ZipFile(io.BytesIO(backup.content)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
        assert manifest["transcriptions"][0]["asr_metadata"] == metadata

        restored = client.post(
            "/api/v1/projects/restore",
            files={"file": ("backup.zip", backup.content, "application/zip")},
        )
        assert restored.status_code == 201, restored.text
        transcript = client.get(
            f"/api/v1/projects/{restored.json()['id']}/transcriptions"
        ).json()[0]
        assert transcript["asr_provenance"]["model"]["identifier"] == "tiny-local"
        assert transcript["segments"][0]["asr_metadata"]["signals"]["no_speech_prob"] is None

        # A format_version=1 backup created before this field existed remains valid.
        legacy_buffer = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(backup.content)) as source_archive:
            entries = {name: source_archive.read(name) for name in source_archive.namelist()}
        legacy_manifest = json.loads(entries["manifest.json"])
        legacy_manifest["transcriptions"][0].pop("asr_metadata", None)
        entries["manifest.json"] = json.dumps(legacy_manifest).encode("utf-8")
        with zipfile.ZipFile(legacy_buffer, "w", compression=zipfile.ZIP_STORED) as legacy_archive:
            for name, payload in entries.items():
                legacy_archive.writestr(name, payload)
        legacy_restored = client.post(
            "/api/v1/projects/restore",
            files={"file": ("legacy.zip", legacy_buffer.getvalue(), "application/zip")},
        )
        assert legacy_restored.status_code == 201, legacy_restored.text
        old_transcript = client.get(
            f"/api/v1/projects/{legacy_restored.json()['id']}/transcriptions"
        ).json()[0]
        assert old_transcript["asr_provenance"] is None
        assert old_transcript["segments"][0]["asr_metadata"] is None


def test_asr_metadata_survives_application_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.media.probe_video",
        lambda _path: {"duration_seconds": 2.0, "width": 160, "height": 90,
                       "video_codec": "h264", "audio_codec": "aac"},
    )
    source_text = "persisted"
    metadata = validate_asr_metadata({
        "schema_version": 1,
        "provider": "faster-whisper",
        "provider_version": "1.2.1",
        "model": {"identifier": "small-local", "version": None, "revision": None,
                  "asset_state_sha256": None},
        "model_load_parameters": {"device": "cpu", "compute_type": "int8"},
        "decode_parameters": {"beam_size": 5},
        "timestamp_domain": "transcription_audio_relative_seconds",
        "segments": [{
            "schema_version": 1,
            "source_text_sha256": hashlib.sha256(source_text.encode()).hexdigest(),
            "timestamp_domain": "transcription_audio_relative_seconds",
            "raw_timing": {"start_seconds": 0.0, "end_seconds": 1.0},
            "signals": {"avg_logprob": 0.0},
            "word_evidence": [],
        }],
    })
    with TestClient(app) as first_run:
        project = first_run.post("/api/v1/projects", json={"name": "Restart persistence"}).json()
        media_response = first_run.post(
            f"/api/v1/projects/{project['id']}/media",
            files={"file": ("source.mp4", b"synthetic", "video/mp4")},
        )
        media = media_response.json()
        with database.connect() as connection:
            connection.execute(
                """INSERT INTO transcriptions
                   (id, media_id, language, language_probability, model_name,
                    segments_json, asr_metadata_json, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                ("restart-transcript", media["id"], "en", None, "small-local",
                 json.dumps([{"start": 0, "end": 1, "text": source_text, "words": []}]),
                 json.dumps(metadata), "2026-12-09T00:00:00+00:00"),
            )

    with TestClient(app) as restarted:
        response = restarted.get("/api/v1/transcriptions/restart-transcript")
        assert response.status_code == 200, response.text
        assert response.json()["asr_provenance"]["model"]["identifier"] == "small-local"
        assert response.json()["segments"][0]["asr_metadata"]["signals"]["avg_logprob"] == 0.0
