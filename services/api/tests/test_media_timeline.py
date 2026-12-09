import hashlib
import json
import os
import shutil
import subprocess
import unittest
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app import database, media
from app.main import app, create_ass_caption_file, _player_subtitle_interval
from app.media_timeline import TimelineAlignment, source_timeline_evidence


class TimelineAlignmentTests(unittest.TestCase):
    def test_player_subtitle_interval_clips_or_drops_negative_presentation_times(self):
        self.assertIsNone(_player_subtitle_interval(0.25, 0.75, -1.0))
        self.assertEqual(_player_subtitle_interval(0.5, 1.5, -1.0), (0.0, 0.5))
        self.assertEqual(_player_subtitle_interval(1.0, 2.0, -0.5), (0.5, 1.5))

    def test_stream_offsets_map_to_one_media_timeline(self):
        alignment = TimelineAlignment(
            audio_offset_seconds=0.5,
            video_offset_seconds=1.25,
            transcript_offset_seconds=0.5,
            editor_origin_seconds=2.0,
        )
        audio_media = alignment.to_media_time(4.0, "audio")
        video_media = alignment.to_media_time(3.25, "video")
        transcript_media = alignment.to_media_time(4.0, "transcript")
        self.assertEqual(audio_media, 4.5)
        self.assertEqual(video_media, 4.5)
        self.assertEqual(transcript_media, audio_media)
        self.assertEqual(alignment.media_to_editor_time(video_media), 2.5)
        self.assertEqual(alignment.editor_to_media_time(2.5), video_media)

    def test_negative_stream_offset_is_valid_and_round_trips(self):
        alignment = TimelineAlignment(audio_offset_seconds=-0.125)
        media_time = alignment.to_media_time(0.2, "audio")
        self.assertAlmostEqual(media_time, 0.075)
        self.assertAlmostEqual(alignment.from_media_time(media_time, "audio"), 0.2)

    def test_unknown_offset_never_defaults_to_zero(self):
        with self.assertRaisesRegex(ValueError, "offset.*unknown"):
            TimelineAlignment().to_media_time(1.0, "video")

    def test_non_finite_offsets_and_timestamps_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "finite"):
            TimelineAlignment(video_offset_seconds=float("nan"))
        with self.assertRaisesRegex(ValueError, "finite"):
            TimelineAlignment(audio_offset_seconds=0).to_media_time(float("inf"), "audio")

    def test_serialized_provenance_declares_time_domain_and_unknowns(self):
        evidence = TimelineAlignment(video_offset_seconds=1.25).as_evidence()
        self.assertEqual(evidence["canonical_domain"], "player_presentation_seconds")
        self.assertEqual(evidence["video_offset_seconds"], 1.25)
        self.assertIsNone(evidence["audio_offset_seconds"])


def _ffmpeg() -> str:
    executable = shutil.which(os.environ.get("AI_VIDEO_STUDIO_FFMPEG", "ffmpeg"))
    if not executable:
        pytest.skip("FFmpeg is not installed")
    return executable


def _write_offset_vfr_multistream(path):
    subprocess.run(
        [
            _ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=10:duration=2",
            "-itsoffset", "0.5", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2",
            "-f", "lavfi", "-i", "sine=frequency=880:sample_rate=48000:duration=2",
            "-filter:v:0", "setpts=PTS+0.2/TB+0.2*floor(N/5)/TB",
            "-map", "0:v:0", "-map", "1:a:0", "-map", "2:a:0",
            "-fps_mode:v", "vfr", "-c:v", "ffv1", "-c:a", "pcm_s16le", str(path),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    return path


def test_probe_extracts_offsets_from_first_presentation_timestamps_with_vfr_and_multiple_tracks(tmp_path):
    source = _write_offset_vfr_multistream(tmp_path / "offset-vfr-multi.mkv")

    metadata = media.probe_video(source)
    alignment = metadata["timeline_alignment"]
    streams = alignment["streams"]

    assert streams["video"]["stream_index"] == 0
    assert streams["audio"]["stream_index"] == 1
    assert streams["video"]["timestamp_basis"] == "first_decoded_presentation_timestamp"
    assert streams["audio"]["timestamp_basis"] == "first_decoded_presentation_timestamp"
    assert alignment["video_offset_seconds"] == pytest.approx(0.2, abs=0.02)
    assert alignment["audio_offset_seconds"] == pytest.approx(0.5, abs=0.02)
    assert alignment["transcript_offset_seconds"] == alignment["audio_offset_seconds"]

    # The generated video uses variable PTS increments; offsets must come from
    # frame timestamps rather than a nominal FPS calculation.
    ffprobe = shutil.which(os.environ.get("AI_VIDEO_STUDIO_FFPROBE", "ffprobe"))
    if not ffprobe:
        pytest.skip("ffprobe is not installed")
    packet_data = subprocess.run(
        [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_packets",
         "-show_entries", "packet=pts_time", "-of", "json", str(source)],
        check=True, capture_output=True, text=True, timeout=30,
    )
    pts = [float(packet["pts_time"]) for packet in json.loads(packet_data.stdout)["packets"][:12]]
    increments = [round(right - left, 3) for left, right in zip(pts, pts[1:])]
    assert any(increment > 0.15 for increment in increments)


def test_media_import_persists_alignment_and_transcript_api_returns_it(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path / "data"))
    database.initialize_database()
    source = _write_offset_vfr_multistream(tmp_path / "import-offset.mkv")

    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Timeline import"}).json()
        uploaded = client.post(
            f"/api/v1/projects/{project['id']}/media",
            files={"file": (source.name, source.read_bytes(), "video/x-matroska")},
        )
        assert uploaded.status_code == 201, uploaded.text
        media_payload = uploaded.json()
        assert media_payload["timeline_alignment"]["video_offset_seconds"] == pytest.approx(0.2, abs=0.02)

        listed = client.get(f"/api/v1/projects/{project['id']}/media").json()
        assert listed[0]["timeline_alignment"] == media_payload["timeline_alignment"]

        transcript_id = "timeline-transcript"
        segments_json = json.dumps([{"start": 1.0, "end": 2.0, "text": "A useful fact."}])
        fingerprint = hashlib.sha256(segments_json.encode("utf-8")).hexdigest()
        export_path = tmp_path / "data" / "exports" / project["id"] / "timeline-clip.mp4"
        export_path.parent.mkdir(parents=True, exist_ok=True)
        clip_bytes = b"fixture clip"
        export_path.write_bytes(clip_bytes)
        with database.connect() as connection:
            connection.execute(
                """INSERT INTO transcriptions
                   (id, media_id, language, language_probability, model_name, segments_json, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (transcript_id, media_payload["id"], "en", 0.9, "fixture", segments_json,
                 datetime.now(timezone.utc).isoformat()),
            )
            connection.execute(
                """INSERT INTO local_highlight_cache (
                    transcription_id, transcript_fingerprint, model_digest, model_name,
                    engine_version, results_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (transcript_id, fingerprint, "fixture-digest", "fixture-model", "context-ranker-v1",
                 json.dumps([{
                     "start_index": 0, "end_index": 0, "start_seconds": 1.0,
                     "end_seconds": 2.0, "text": "A useful fact.", "category": "informative",
                     "score": 80, "rationale": "A clear useful point.",
                 }]), datetime.now(timezone.utc).isoformat()),
            )
        transcript = client.get(f"/api/v1/transcriptions/{transcript_id}")
        assert transcript.status_code == 200
        assert transcript.json()["timeline_alignment"]["transcript_offset_seconds"] == pytest.approx(0.5, abs=0.02)
        subtitles = client.get(f"/api/v1/transcriptions/{transcript_id}/subtitles?format=srt")
        assert subtitles.status_code == 200, subtitles.text
        assert "00:00:01,500 --> 00:00:02,500" in subtitles.text

        with database.connect() as connection:
            connection.execute(
                """INSERT INTO clips (
                    id, project_id, media_id, start_seconds, end_seconds,
                    output_path, size_bytes, created_at
                ) VALUES (?, ?, ?, 1.5, 2.5, ?, ?, ?)""",
                ("timeline-clip", project["id"], media_payload["id"],
                 str(export_path), len(clip_bytes), datetime.now(timezone.utc).isoformat()),
            )
        clip_subtitles = client.get("/api/v1/clips/timeline-clip/subtitles?format=srt")
        assert clip_subtitles.status_code == 200, clip_subtitles.text
        assert "00:00:00,000 --> 00:00:01,000" in clip_subtitles.text

        caption_file = create_ass_caption_file(
            media_payload["id"],
            [{"start_seconds": 1.5, "end_seconds": 2.5}],
            tmp_path / "captions",
        )
        assert "Dialogue: 0,0:00:00.00,0:00:01.00" in caption_file.read_text(encoding="utf-8")
        caption_file.unlink()

        highlights = client.get(f"/api/v1/transcriptions/{transcript_id}/highlights")
        assert highlights.status_code == 200, highlights.text
        assert highlights.json()["timestamp_basis"] == "player_presentation_seconds"
        assert highlights.json()["highlights"][0]["start_seconds"] == pytest.approx(1.5, abs=0.02)
        assert highlights.json()["highlights"][0]["score"] == 80

        backup = client.get(f"/api/v1/projects/{project['id']}/backup")
        assert backup.status_code == 200, backup.text
        restored = client.post(
            "/api/v1/projects/restore",
            files={"file": ("project.zip", backup.content, "application/zip")},
        )
        assert restored.status_code == 201, restored.text
        restored_media = client.get(f"/api/v1/projects/{restored.json()['id']}/media").json()[0]
        assert restored_media["timeline_alignment"] == media_payload["timeline_alignment"]
        restored_transcripts = client.get(
            f"/api/v1/projects/{restored.json()['id']}/transcriptions"
        ).json()
        assert restored_transcripts[0]["timeline_alignment"] == media_payload["timeline_alignment"]


def test_audio_analysis_returns_audio_local_timestamps_with_media_offset(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path / "data"))
    database.initialize_database()
    source = _write_offset_vfr_multistream(tmp_path / "audio-offset.mkv")
    metadata = media.probe_video(source)
    project = {"id": "audio-offset-project"}
    media_id = "audio-offset-media"
    with database.connect() as connection:
        connection.execute(
            "INSERT INTO projects (id, name, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (project["id"], "Audio offset", "now", "now"),
        )
        connection.execute(
            """INSERT INTO media (
                id, project_id, original_name, stored_path, size_bytes, sha256,
                duration_seconds, width, height, video_codec, audio_codec,
                timeline_alignment_json, imported_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (media_id, project["id"], source.name, str(source), source.stat().st_size,
             hashlib.sha256(source.read_bytes()).hexdigest(), metadata["duration_seconds"],
             metadata["width"], metadata["height"], metadata["video_codec"], metadata["audio_codec"],
             json.dumps(metadata["timeline_alignment"]), datetime.now(timezone.utc).isoformat()),
        )
    monkeypatch.setattr("app.main.run_ai_task", lambda worker, *args: worker(*args))

    with TestClient(app) as client:
        response = client.post(
            f"/api/v1/projects/{project['id']}/media/{media_id}/audio-analysis", json={}
        )
        assert response.status_code == 202, response.text
        result = client.get(f"/api/v1/tasks/{response.json()['id']}/audio-analysis").json()["analysis"]

    assert result["energy_windows"][0]["start_seconds"] == pytest.approx(0.0, abs=0.02)
    assert result["timeline_alignment"]["offset_to_canonical_seconds"] == pytest.approx(0.5, abs=0.02)
    assert result["timeline_alignment"]["offset_status"] == "measured"


def test_unknown_or_invalid_offsets_remain_unusable_for_fusion():
    unknown = source_timeline_evidence(None, "video", "normalized frame timestamps")
    assert unknown["offset_status"] == "unknown"
    assert unknown["offset_to_canonical_seconds"] is None
    with pytest.raises(ValueError, match="unknown"):
        TimelineAlignment(video_offset_seconds=None).to_media_time(1.0, "video")


def test_ass_captions_wrap_and_scale_for_vertical_aspect_ratio(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path / "data"))
    database.initialize_database()
    with database.connect() as connection:
        connection.execute(
            "INSERT INTO projects (id, name, created_at, updated_at) VALUES (?, ?, ?, ?)",
            ("ass-proj", "ASS Layout", "now", "now"),
        )
        connection.execute(
            """INSERT INTO media (
                id, project_id, original_name, stored_path, size_bytes, sha256,
                duration_seconds, width, height, video_codec, audio_codec,
                timeline_alignment_json, imported_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "ass-media",
                "ass-proj",
                "source.mp4",
                str(tmp_path / "source.mp4"),
                123,
                "a" * 64,
                10.0,
                1920,
                1080,
                "h264",
                "aac",
                json.dumps({
                    "contract_version": "media-presentation-v1",
                    "canonical_domain": "player_presentation_seconds",
                    "media_origin_seconds": 0.0,
                    "media_origin_basis": "ffprobe_format_start_time",
                    "audio_offset_seconds": 0.0,
                    "video_offset_seconds": 0.0,
                    "transcript_offset_seconds": 0.0,
                    "transcript_timestamp_basis": "test",
                    "streams": {"video": None, "audio": None},
                }),
                "now",
            ),
        )
        connection.execute(
            """INSERT INTO transcriptions (
                id, media_id, language, language_probability, model_name, segments_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                "ass-tr",
                "ass-media",
                "pt",
                0.99,
                "faster-whisper-small",
                json.dumps([{"start": 0.0, "end": 2.0, "text": "Legenda longa para teste vertical 9:16", "words": []}]),
                "now",
            ),
        )

    assert media.resolve_output_dimensions("9:16", 1920, 1080) == (720, 1280)
    assert media.resolve_output_dimensions("1:1", 1920, 1080) == (1080, 1080)
    assert media.resolve_output_dimensions("original", 1920, 1080) == (1920, 1080)

    play_x, play_y = media.resolve_output_dimensions("9:16", 1920, 1080)
    caption_file = create_ass_caption_file(
        "ass-media",
        [{"start_seconds": 0.0, "end_seconds": 2.0}],
        tmp_path / "captions",
        font_size=62,
        play_res_x=play_x,
        play_res_y=play_y,
    )
    ass_text = caption_file.read_text(encoding="utf-8")
    assert "WrapStyle: 0" in ass_text
    assert "PlayResX: 720" in ass_text
    assert "PlayResY: 1280" in ass_text
    assert "Style: Default,Arial,41," in ass_text


def test_ass_word_highlight_preserves_zero_duration_words_and_keeps_valid_karaoke(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path / "data"))
    database.initialize_database()
    with database.connect() as connection:
        connection.execute(
            "INSERT INTO projects (id, name, created_at, updated_at) VALUES (?, ?, ?, ?)",
            ("p1-ass", "P1 ASS", "now", "now"),
        )
        connection.execute(
            """INSERT INTO media (
                id, project_id, original_name, stored_path, size_bytes, sha256,
                duration_seconds, width, height, video_codec, audio_codec,
                timeline_alignment_json, imported_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "p1-media",
                "p1-ass",
                "source.mp4",
                str(tmp_path / "source.mp4"),
                123,
                "a" * 64,
                5.0,
                1920,
                1080,
                "h264",
                "aac",
                json.dumps({
                    "contract_version": "media-presentation-v1",
                    "canonical_domain": "player_presentation_seconds",
                    "media_origin_seconds": 0.0,
                    "media_origin_basis": "ffprobe_format_start_time",
                    "audio_offset_seconds": 0.0,
                    "video_offset_seconds": 0.0,
                    "transcript_offset_seconds": 0.0,
                    "transcript_timestamp_basis": "test",
                    "streams": {"video": None, "audio": None},
                }),
                "now",
            ),
        )
        segments = [
            {
                "start": 0.0,
                "end": 1.8,
                "text": "Mas quem vai ser a tua galera?",
                "words": [
                    {"start": 0.0, "end": 0.2, "text": "Mas"},
                    {"start": 0.2, "end": 0.4, "text": "quem"},
                    {"start": 0.4, "end": 0.5, "text": "vai"},
                    {"start": 0.5, "end": 0.68, "text": "ser"},
                    {"start": 0.68, "end": 0.68, "text": "a"},
                    {"start": 0.68, "end": 0.68, "text": "tua"},
                    {"start": 0.68, "end": 1.8, "text": "galera?"},
                ],
            },
            {
                "start": 2.0,
                "end": 3.5,
                "text": "Ação rápida em português!",
                "words": [
                    {"start": 2.0, "end": 2.4, "text": "Ação"},
                    {"start": 2.4, "end": 2.9, "text": "rápida"},
                    {"start": 2.9, "end": 3.1, "text": "em"},
                    {"start": 3.1, "end": 3.5, "text": "português!"},
                ],
            },
        ]
        connection.execute(
            """INSERT INTO transcriptions (
                id, media_id, language, language_probability, model_name, segments_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            ("p1-tr", "p1-media", "pt", 0.99, "faster-whisper-small", json.dumps(segments, ensure_ascii=False), "now"),
        )
        clip_path = tmp_path / "data" / "exports" / "p1-ass" / "p1-clip.mp4"
        clip_path.parent.mkdir(parents=True, exist_ok=True)
        clip_path.write_bytes(b"synthetic")
        connection.execute(
            """INSERT INTO clips (
                id, project_id, media_id, start_seconds, end_seconds,
                output_path, size_bytes, created_at
            ) VALUES (?, ?, ?, 0.0, 4.0, ?, ?, ?)""",
            ("p1-clip", "p1-ass", "p1-media", str(clip_path), 9, "now"),
        )

    caption_file = create_ass_caption_file(
        "p1-media",
        [{"start_seconds": 0.0, "end_seconds": 4.0}],
        tmp_path / "captions",
        highlight_words=True,
        play_res_x=720,
        play_res_y=1280,
    )
    dialogue_lines = [
        line for line in caption_file.read_text(encoding="utf-8").splitlines()
        if line.startswith("Dialogue:")
    ]
    assert len(dialogue_lines) == 2
    # Segment with zero-duration words falls back to integral text without omitting words or inventing timing.
    assert dialogue_lines[0].endswith(",,Mas quem vai ser a tua galera?")
    assert "{\\k" not in dialogue_lines[0]
    # Segment with strictly positive word durations keeps karaoke tags.
    assert dialogue_lines[1].endswith(",,{\\k40}Ação {\\k50}rápida {\\k20}em {\\k40}português!")

    with TestClient(app) as client:
        for url in (
            "/api/v1/transcriptions/p1-tr/subtitles?format=srt",
            "/api/v1/transcriptions/p1-tr/subtitles?format=vtt",
            "/api/v1/clips/p1-clip/subtitles?format=srt",
            "/api/v1/clips/p1-clip/subtitles?format=vtt",
        ):
            response = client.get(url)
            assert response.status_code == 200, response.text
            assert "Mas quem vai ser a tua galera?" in response.text
            assert "Ação rápida em português!" in response.text


def _inspect_rendered_caption_frame(video_path, timestamp_seconds: float, width: int, height: int) -> dict[str, int]:
    """Decode one RGB24 frame via FFmpeg and measure caption pixels, yellow highlight, and edge margin containment."""
    raw = subprocess.run(
        [
            _ffmpeg(), "-nostdin", "-hide_banner", "-loglevel", "error",
            "-ss", f"{timestamp_seconds:.3f}", "-i", str(video_path),
            "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
        ],
        check=True,
        capture_output=True,
        timeout=30,
    ).stdout
    assert len(raw) == width * height * 3

    bright_count = 0
    yellow_count = 0
    edge_bright_count = 0
    min_y = height
    max_y = -1
    edge_band = max(8, width // 60)

    # Captions sit in the lower half for bottom alignment; scan full height to detect any overflow.
    for y in range(height):
        row_offset = y * width * 3
        for x in range(width):
            idx = row_offset + x * 3
            r, g, b = raw[idx], raw[idx + 1], raw[idx + 2]
            if r > 180 and g > 180:
                bright_count += 1
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
                if b < 80:
                    yellow_count += 1
                if x < edge_band or x >= width - edge_band:
                    edge_bright_count += 1
    return {
        "bright_pixels": bright_count,
        "yellow_pixels": yellow_count,
        "edge_bright_pixels": edge_bright_count,
        "vertical_span": (max_y - min_y + 1) if max_y >= min_y else 0,
    }


@pytest.mark.parametrize(
    ("source_size", "aspect_ratio", "expected_dims"),
    [
        ((1920, 1080), "9:16", (720, 1280)),
        ((1920, 1080), "1:1", (1080, 1080)),
        ((1920, 1080), "16:9", (1280, 720)),
        ((1280, 720), "original", (1280, 720)),
        ((1920, 1080), "original", (1920, 1080)),
    ],
)
def test_real_ffmpeg_ass_rendering_across_aspects_resolutions_and_captions(
    tmp_path, monkeypatch, source_size, aspect_ratio, expected_dims
):
    src_w, src_h = source_size
    monkeypatch.setenv("AI_VIDEO_STUDIO_DATA_DIR", str(tmp_path / "data"))
    database.initialize_database()
    source = tmp_path / f"src_{src_w}x{src_h}.mp4"
    subprocess.run(
        [
            _ffmpeg(), "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"color=c=0x081420:s={src_w}x{src_h}:r=24:d=2",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=2",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", str(source),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    meta = media.probe_video(source)
    with database.connect() as connection:
        connection.execute(
            "INSERT INTO projects (id, name, created_at, updated_at) VALUES ('p-ren', 'Render QA', 'now', 'now')"
        )
        connection.execute(
            """INSERT INTO media (
                id, project_id, original_name, stored_path, size_bytes, sha256,
                duration_seconds, width, height, video_codec, audio_codec,
                timeline_alignment_json, imported_at
            ) VALUES (?, 'p-ren', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'now')""",
            (
                "m-ren", source.name, str(source), source.stat().st_size, "b" * 64,
                meta["duration_seconds"], meta["width"], meta["height"],
                meta["video_codec"], meta["audio_codec"], json.dumps(meta["timeline_alignment"]),
            ),
        )
        segments = [
            {
                "start": 0.0,
                "end": 1.0,
                "text": "Atenção: não omitir a tua coração e ação longa com acentuação PT-BR!",
                "words": [
                    {"start": 0.0, "end": 0.2, "text": "Atenção:"},
                    {"start": 0.2, "end": 0.35, "text": "não"},
                    {"start": 0.35, "end": 0.5, "text": "omitir"},
                    {"start": 0.5, "end": 0.5, "text": "a"},
                    {"start": 0.5, "end": 0.5, "text": "tua"},
                    {"start": 0.5, "end": 1.0, "text": "coração e ação longa com acentuação PT-BR!"},
                ],
            },
            {
                "start": 1.0,
                "end": 2.0,
                "text": "Destaque palavra por palavra em português válido!",
                "words": [
                    {"start": 1.0, "end": 1.2, "text": "Destaque"},
                    {"start": 1.2, "end": 1.4, "text": "palavra"},
                    {"start": 1.4, "end": 1.5, "text": "por"},
                    {"start": 1.5, "end": 1.65, "text": "palavra"},
                    {"start": 1.65, "end": 1.75, "text": "em"},
                    {"start": 1.75, "end": 1.9, "text": "português"},
                    {"start": 1.9, "end": 2.0, "text": "válido!"},
                ],
            },
        ]
        connection.execute(
            """INSERT INTO transcriptions (
                id, media_id, language, language_probability, model_name, segments_json, created_at
            ) VALUES ('t-ren', 'm-ren', 'pt', 0.99, 'small', ?, 'now')""",
            (json.dumps(segments, ensure_ascii=False),),
        )

    play_x, play_y = media.resolve_output_dimensions(aspect_ratio, src_w, src_h)
    assert (play_x, play_y) == expected_dims
    ass_file = create_ass_caption_file(
        "m-ren",
        [{"start_seconds": 0.0, "end_seconds": 2.0}],
        tmp_path / "ass",
        highlight_words=True,
        font_size=62,
        position="bottom",
        color="#FFFFFF",
        highlight_color="#FFFF00",
        play_res_x=play_x,
        play_res_y=play_y,
    )
    rendered = tmp_path / f"out_{aspect_ratio.replace(':', '_')}_{src_w}x{src_h}.mp4"
    media.render_clip(
        source,
        rendered,
        0.0,
        2.0,
        aspect_ratio=aspect_ratio,
        fit_mode="fill",
        subtitle_file=ass_file,
    )
    probed = media.probe_video(rendered)
    assert (probed["width"], probed["height"]) == expected_dims

    # Frame at t=0.5s exercises zero-duration word integral fallback + long PT-BR text wrapping & containment.
    fallback_stats = _inspect_rendered_caption_frame(rendered, 0.5, expected_dims[0], expected_dims[1])
    assert fallback_stats["bright_pixels"] > 200
    assert fallback_stats["edge_bright_pixels"] == 0
    if aspect_ratio == "9:16":
        # Long PT-BR sentence wraps onto multiple lines inside 720px width.
        assert fallback_stats["vertical_span"] > 55

    # Frame at t=1.5s exercises word-by-word karaoke highlight (both white spoken + yellow upcoming pixels).
    karaoke_stats = _inspect_rendered_caption_frame(rendered, 1.5, expected_dims[0], expected_dims[1])
    assert karaoke_stats["bright_pixels"] > 200
    assert karaoke_stats["yellow_pixels"] > 50
    assert karaoke_stats["edge_bright_pixels"] == 0


if __name__ == "__main__":
    unittest.main()

