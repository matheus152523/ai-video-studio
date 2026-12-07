import array
import json
import shutil
import subprocess

import pytest

from app import media


def _make_origin_fixture(path, origin_seconds):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg is required for the media timeline export check.")
    subprocess.run(
        [
            ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-copyts",
            "-f", "lavfi", "-i", "color=c=red:s=96x96:r=12:d=2",
            "-f", "lavfi", "-i", "color=c=green:s=96x96:r=12:d=2",
            "-f", "lavfi", "-i", "color=c=blue:s=96x96:r=12:d=2",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2",
            "-f", "lavfi", "-i", "sine=frequency=880:sample_rate=48000:duration=2",
            "-f", "lavfi", "-i", "sine=frequency=1320:sample_rate=48000:duration=2",
            "-filter_complex",
            "[0:v][1:v][2:v]concat=n=3:v=1:a=0,format=yuv420p[vc];"
            "[3:a][4:a][5:a]concat=n=3:v=0:a=1[ac]"
            + (
                f";[vc]setpts=PTS{origin_seconds:+.6f}/TB[v];"
                f"[ac]asetpts=PTS{origin_seconds:+.6f}/TB[a]"
                if origin_seconds < 0 else
                ";[vc]null[v];[ac]anull[a]"
            ),
            "-map", "[v]", "-map", "[a]", "-avoid_negative_ts", "disabled",
            "-output_ts_offset", f"{max(0.0, origin_seconds):+.6f}",
            "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency", "-bf", "0",
            "-c:a", "pcm_s16le", str(path),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    return path


def _format_and_stream_probe(source):
    ffprobe = shutil.which("ffprobe")
    assert ffprobe
    result = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries",
         "format=start_time,duration:stream=index,codec_type,time_base,start_pts,start_time",
         "-of", "json", str(source)],
        check=True, capture_output=True, text=True, timeout=30,
    )
    return json.loads(result.stdout)


def _frame_rgb(ffmpeg, path, seconds):
    result = subprocess.run(
        [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-ss", str(seconds),
         "-i", str(path), "-frames:v", "1", "-vf", "scale=1:1:flags=area,format=rgb24",
         "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"],
        check=True, capture_output=True, timeout=30,
    )
    assert len(result.stdout) == 3
    return tuple(result.stdout)


def _audio_frequency(ffmpeg, path, seconds):
    result = subprocess.run(
        [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-i", str(path),
         "-ss", str(seconds), "-t", "0.4", "-map", "0:a:0", "-ac", "1", "-ar", "8000",
         "-f", "s16le", "pipe:1"],
        check=True, capture_output=True, timeout=30,
    )
    samples = array.array("h")
    samples.frombytes(result.stdout[: len(result.stdout) - len(result.stdout) % 2])
    crossings = sum((a < 0 <= b) or (a > 0 >= b) for a, b in zip(samples, samples[1:]))
    return crossings * 8000 / (2 * max(1, len(samples) - 1))


def _subtitle_white_pixels(ffmpeg, path, seconds):
    result = subprocess.run(
        [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-ss", str(seconds),
         "-i", str(path), "-frames:v", "1", "-vf", "format=rgb24", "-pix_fmt", "rgb24",
         "-f", "rawvideo", "pipe:1"],
        check=True, capture_output=True, timeout=30,
    )
    pixels = array.array("B", result.stdout)
    return sum(1 for i in range(0, len(pixels) - 2, 3) if pixels[i] > 200 and pixels[i + 1] > 200 and pixels[i + 2] > 200)


def _write_test_ass(path):
    path.write_text(
        """[Script Info]
ScriptType: v4.00+
PlayResX: 96
PlayResY: 96

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,22,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,1,1,0,2,4,4,6,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.20,0:00:00.70,Default,,0,0,0,,SYNC
""",
        encoding="utf-8",
    )


def test_render_clip_sequence_selects_player_ranges_for_positive_negative_and_zero_origins(tmp_path, monkeypatch, capsys):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg is required for the media timeline export check.")
    monkeypatch.setenv("AI_VIDEO_STUDIO_FFMPEG", ffmpeg)

    for origin in (0.0, 3.0, -0.25):
        suffix = ".mkv" if origin < 0 else ".mov"
        source = _make_origin_fixture(tmp_path / f"origin-{origin:+.0f}{suffix}", origin)
        metadata = media.probe_video(source)
        measured_origin = metadata["timeline_alignment"]["media_origin_seconds"]
        raw_probe = _format_and_stream_probe(source)
        streams = metadata["timeline_alignment"]["streams"]
        with capsys.disabled():
            print("TIMELINE_FIXTURE " + json.dumps({
                "requested_stream_origin": origin,
                "format_start_time": raw_probe.get("format", {}).get("start_time"),
                "format_duration": raw_probe.get("format", {}).get("duration"),
                "negative_origin_represented": (
                    origin < 0 and float(raw_probe.get("format", {}).get("start_time", 0)) < 0
                ),
                "stream_probe": raw_probe.get("streams", []),
                "first_decoded_video": streams["video"],
                "first_decoded_audio": streams["audio"],
                "media_origin_seconds": measured_origin,
                "origin_basis": metadata["timeline_alignment"]["media_origin_basis"],
            }, sort_keys=True), flush=True)
        if origin >= 0:
            assert measured_origin == pytest.approx(origin, abs=0.1)
        elif float(raw_probe.get("format", {}).get("start_time", 0)) < 0:
            assert measured_origin == pytest.approx(origin, abs=0.1)

        captions = tmp_path / f"captions-{origin:+.0f}.ass"
        _write_test_ass(captions)
        for transition in ("cut", "crossfade"):
            destination = tmp_path / f"render-{origin:+.0f}-{transition}.mp4"
            segments = [{"start_seconds": 1.0, "end_seconds": 2.0}, {"start_seconds": 3.0, "end_seconds": 4.0}]
            media.render_clip_sequence(
                source,
                destination,
                segments,
                has_audio=True,
                subtitle_file=captions,
                transition=transition,
                transition_duration_seconds=0.2,
                media_origin_seconds=measured_origin,
            )

            first_rgb = _frame_rgb(ffmpeg, destination, 0.3)
            second_output_time = 1.35
            second_source_time = 1.55 if transition == "crossfade" else second_output_time
            second_rgb = _frame_rgb(ffmpeg, destination, second_output_time)
            expected_first_rgb = _frame_rgb(ffmpeg, source, 1.3)
            expected_second_rgb = _frame_rgb(ffmpeg, source, 3.55 if transition == "crossfade" else 3.35)
            assert max(abs(a - b) for a, b in zip(first_rgb, expected_first_rgb)) < 45, (origin, transition, first_rgb, expected_first_rgb)
            assert max(abs(a - b) for a, b in zip(second_rgb, expected_second_rgb)) < 45, (origin, transition, second_rgb, expected_second_rgb)

            low_frequency = _audio_frequency(ffmpeg, destination, 0.3)
            high_frequency = _audio_frequency(ffmpeg, destination, second_output_time)
            expected_low_frequency = _audio_frequency(ffmpeg, source, 1.3)
            expected_high_frequency = _audio_frequency(ffmpeg, source, 3.55 if transition == "crossfade" else 3.35)
            caption_at_expected_time = _subtitle_white_pixels(ffmpeg, destination, 0.45)
            caption_after_expected_time = _subtitle_white_pixels(ffmpeg, destination, 1.35)
            with capsys.disabled():
                print("TIMELINE_RENDER " + json.dumps({
                    "origin": origin, "transition": transition,
                    "first_scene_rgb": first_rgb, "expected_first_scene_rgb": expected_first_rgb,
                    "second_scene_rgb": second_rgb, "expected_second_scene_rgb": expected_second_rgb,
                    "audio_hz_at_0_3": low_frequency, "expected_audio_hz_at_0_3": expected_low_frequency,
                    "audio_hz_at_1_35": high_frequency, "expected_audio_hz_at_1_35": expected_high_frequency,
                    "caption_white_pixels_at_0_45": caption_at_expected_time,
                    "caption_white_pixels_at_1_35": caption_after_expected_time,
                }, sort_keys=True), flush=True)
            assert low_frequency == pytest.approx(expected_low_frequency, abs=40)
            assert high_frequency == pytest.approx(expected_high_frequency, abs=55)
            assert caption_at_expected_time > 5
            assert caption_after_expected_time == 0
        if origin < 0 and float(raw_probe.get("format", {}).get("start_time", 0)) < 0:
            # The first video sample is delayed by 250 ms relative to audio.
            # Begin both edits before it and ensure the rendered timeline keeps
            # that gap instead of resetting each stream to its own first sample.
            for transition in ("cut", "crossfade"):
                early_destination = tmp_path / f"render-early-{transition}.mp4"
                media.render_clip_sequence(
                    source,
                    early_destination,
                    [{"start_seconds": 0.0, "end_seconds": 1.0}, {"start_seconds": 1.0, "end_seconds": 2.0}],
                    has_audio=True,
                    subtitle_file=captions,
                    transition=transition,
                    transition_duration_seconds=0.2,
                    media_origin_seconds=measured_origin,
                )
                early_alignment = media.probe_video(early_destination)["timeline_alignment"]
                early_video = early_alignment["streams"]["video"]
                early_audio = early_alignment["streams"]["audio"]
                with capsys.disabled():
                    print("TIMELINE_EARLY_TRACK " + json.dumps({
                        "transition": transition,
                        "source_video_offset_seconds": streams["video"]["offset_seconds"],
                        "source_audio_offset_seconds": streams["audio"]["offset_seconds"],
                        "export_video": early_video,
                        "export_audio": early_audio,
                    }, sort_keys=True), flush=True)
                assert early_alignment["video_offset_seconds"] == pytest.approx(
                    streams["video"]["offset_seconds"], abs=0.06
                )
                assert early_alignment["audio_offset_seconds"] == pytest.approx(
                    streams["audio"]["offset_seconds"], abs=0.06
                )
                assert early_video["first_presentation_seconds"] - early_audio["first_presentation_seconds"] >= 0.18
                early_frame = _frame_rgb(ffmpeg, early_destination, 0.4)
                expected_early_frame = _frame_rgb(ffmpeg, source, 0.4)
                assert max(abs(a - b) for a, b in zip(early_frame, expected_early_frame)) < 45
                assert _audio_frequency(ffmpeg, early_destination, 0.1) == pytest.approx(
                    _audio_frequency(ffmpeg, source, 0.1), abs=40
                )
                assert _subtitle_white_pixels(ffmpeg, early_destination, 0.45) > 5
                assert _subtitle_white_pixels(ffmpeg, early_destination, 0.9) == 0

