import array
import shutil
import subprocess

import pytest

from app import media


def _make_origin_fixture(path, origin_seconds):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg is required for the media timeline export check.")
    shift = f"{origin_seconds:+.6f}/TB"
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
            "[0:v][1:v][2:v]concat=n=3:v=1:a=0,setpts=PTS" + shift + ",format=yuv420p[v];"
            "[3:a][4:a][5:a]concat=n=3:v=0:a=1,asetpts=PTS" + shift + "[a]",
            "-map", "[v]", "-map", "[a]", "-avoid_negative_ts", "disabled",
            "-c:v", "ffv1", "-c:a", "pcm_s16le", str(path),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    return path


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


def test_render_clip_sequence_selects_player_ranges_for_positive_negative_and_zero_origins(tmp_path, monkeypatch):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg is required for the media timeline export check.")
    monkeypatch.setenv("AI_VIDEO_STUDIO_FFMPEG", ffmpeg)

    for origin in (-3.0, 0.0, 3.0):
        source = _make_origin_fixture(tmp_path / f"origin-{origin:+.0f}.mkv", origin)
        metadata = media.probe_video(source)
        measured_origin = metadata["timeline_alignment"]["media_origin_seconds"]
        assert measured_origin == pytest.approx(origin, abs=0.1)

        captions = tmp_path / f"captions-{origin:+.0f}.ass"
        _write_test_ass(captions)
        for transition in ("cut", "crossfade"):
            destination = tmp_path / f"render-{origin:+.0f}-{transition}.mp4"
            media.render_clip_sequence(
                source,
                destination,
                [{"start_seconds": 1.0, "end_seconds": 2.0}, {"start_seconds": 3.0, "end_seconds": 4.0}],
                has_audio=True,
                subtitle_file=captions,
                transition=transition,
                transition_duration_seconds=0.2,
                media_origin_seconds=measured_origin,
            )

            first_rgb = _frame_rgb(ffmpeg, destination, 0.3)
            second_rgb = _frame_rgb(ffmpeg, destination, 1.35)
            assert first_rgb[0] > first_rgb[1] * 1.5 and first_rgb[0] > first_rgb[2] * 1.5, (origin, transition, first_rgb)
            assert second_rgb[1] > second_rgb[0] * 1.5 and second_rgb[1] > second_rgb[2] * 1.5, (origin, transition, second_rgb)

            assert _audio_frequency(ffmpeg, destination, 0.3) == pytest.approx(440, abs=40)
            assert _audio_frequency(ffmpeg, destination, 1.35) == pytest.approx(880, abs=55)
            assert _subtitle_white_pixels(ffmpeg, destination, 0.45) > 5
            assert _subtitle_white_pixels(ffmpeg, destination, 1.35) == 0
