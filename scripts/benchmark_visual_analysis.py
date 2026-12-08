"""Reproducible local CPU benchmark for the visual scene analyzer.

Run from services/api with ``python ../../scripts/benchmark_visual_analysis.py``.
The script generates synthetic H.264 videos and reports observed wall time; it
does not claim editorial accuracy or represent real user media.
"""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# The API is an application source tree, not an installed Python package in
# CI (requirements-dev.lock intentionally excludes the project itself). When
# Python runs this file by path, sys.path[0] is scripts/, not services/api/.
# Resolve the API source directory relative to this script so the benchmark
# works identically regardless of the caller's working directory.
REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
API_SOURCE = REPOSITORY_ROOT / "services" / "api"
if not API_SOURCE.is_dir():
    raise RuntimeError(f"API source directory was not found: {API_SOURCE}")
sys.path.insert(0, str(API_SOURCE))

from app.visual_scene_analysis import analyze_video_scenes


CASES = ((15, 1280, 720), (15, 1920, 1080), (60, 1280, 720), (60, 1920, 1080))


def main() -> int:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        print("FFmpeg was not found on PATH.", file=sys.stderr)
        return 2
    rows = []
    with tempfile.TemporaryDirectory(prefix="ai-video-studio-visual-benchmark-") as folder:
        root = Path(folder)
        for seconds, width, height in CASES:
            source = root / f"synthetic-{seconds}s-{width}x{height}.mkv"
            command = [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", f"testsrc2=size={width}x{height}:rate=30:duration={seconds}",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", "-threads", "1", str(source),
            ]
            subprocess.run(command, check=True, capture_output=True, timeout=max(90, seconds * 10))
            started = time.perf_counter()
            result = analyze_video_scenes(source, float(seconds), sensitivity=0.6, minimum_event_gap_seconds=1)
            elapsed = time.perf_counter() - started
            rows.append({
                "duration_seconds": seconds,
                "resolution": f"{width}x{height}",
                "fps": 30,
                "codec": "H.264 (libx264)",
                "preset": "ultrafast",
                "crf": 30,
                "source_size_bytes": source.stat().st_size,
                "analysis_wall_seconds": round(elapsed, 3),
                "realtime_factor": round(seconds / elapsed, 3) if elapsed else None,
                "events": len(result["events"]),
            })
    ffmpeg_version = subprocess.run([ffmpeg, "-version"], check=True, capture_output=True, text=True).stdout.splitlines()[0]
    print(json.dumps({"os": platform.platform(), "cpu": platform.processor(), "python": platform.python_version(), "ffmpeg": ffmpeg_version, "results": rows}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
