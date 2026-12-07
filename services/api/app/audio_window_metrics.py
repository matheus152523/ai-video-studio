"""Bounded parsing of FFmpeg per-window audio statistics."""

from __future__ import annotations

import math
import re

DEFAULT_WINDOW_SECONDS = 1.0
MIN_WINDOW_SECONDS = 0.25
MAX_WINDOW_SECONDS = 5.0
ENERGY_FLOOR_DBFS = -120.0
INTENSITY_CHANGE_THRESHOLD_DB = 6.0
MAX_ENERGY_WINDOWS = 25_000

_FRAME = re.compile(r"\bframe:\s*\d+\s+pts:\s*\S+\s+pts_time:\s*(N/A|-?\d+(?:\.\d+)?)")
_RMS = re.compile(r"lavfi\.astats\.Overall\.RMS_level\s*=\s*(\S+)", re.IGNORECASE)
_PEAK = re.compile(r"lavfi\.astats\.Overall\.Peak_level\s*=\s*(\S+)", re.IGNORECASE)


def _level(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        parsed = float(value)
    except ValueError:
        return None
    if math.isnan(parsed) or parsed == math.inf:
        return None
    if parsed == -math.inf:
        return ENERGY_FLOOR_DBFS
    return round(max(ENERGY_FLOOR_DBFS, parsed), 2)


def parse_energy_windows(
    metadata: str,
    duration_seconds: float,
    window_seconds: float,
) -> list[dict[str, float | str | None]]:
    """Parse ametadata print output without retaining unbounded intermediate data."""
    if not math.isfinite(duration_seconds) or duration_seconds <= 0:
        raise ValueError("duration_seconds must be finite and positive")
    if not math.isfinite(window_seconds) or not MIN_WINDOW_SECONDS <= window_seconds <= MAX_WINDOW_SECONDS:
        raise ValueError("window_seconds is outside the supported range")

    frames: list[dict[str, float | None]] = []
    current: dict[str, float | None] | None = None

    def flush() -> None:
        nonlocal current
        if current is None:
            return
        if current["start_seconds"] is not None and current["rms_dbfs"] is not None and current["peak_dbfs"] is not None:
            frames.append(current)
            if len(frames) > MAX_ENERGY_WINDOWS:
                raise ValueError("too many audio energy windows")
        current = None

    for line in metadata.splitlines():
        frame = _FRAME.search(line)
        if frame:
            flush()
            pts = frame.group(1)
            try:
                timestamp = float(pts) if pts != "N/A" else None
            except ValueError:
                timestamp = None
            current = {
                "start_seconds": timestamp if timestamp is not None and math.isfinite(timestamp) else None,
                "rms_dbfs": None,
                "peak_dbfs": None,
            }
            continue
        if current is None:
            continue
        rms = _RMS.search(line)
        peak = _PEAK.search(line)
        if rms:
            current["rms_dbfs"] = _level(rms.group(1))
        if peak:
            current["peak_dbfs"] = _level(peak.group(1))
    flush()

    output: list[dict[str, float | str | None]] = []
    previous_start = -math.inf
    previous_rms: float | None = None
    for index, frame in enumerate(frames):
        start = float(frame["start_seconds"])
        if start < previous_start:
            continue
        next_start = float(frames[index + 1]["start_seconds"]) if index + 1 < len(frames) else start + window_seconds
        end = min(start + window_seconds, next_start, duration_seconds)
        if end <= start:
            continue
        rms_dbfs = float(frame["rms_dbfs"])
        peak_dbfs = float(frame["peak_dbfs"])
        change = round(rms_dbfs - previous_rms, 2) if previous_rms is not None else None
        direction = None
        if change is not None:
            direction = "increase" if change >= INTENSITY_CHANGE_THRESHOLD_DB else (
                "decrease" if change <= -INTENSITY_CHANGE_THRESHOLD_DB else "steady"
            )
        output.append({
            "start_seconds": round(start, 3),
            "end_seconds": round(end, 3),
            "rms_dbfs": rms_dbfs,
            "peak_dbfs": peak_dbfs,
            "relative_change_db": change,
            "change_direction": direction,
        })
        previous_start = start
        previous_rms = rms_dbfs
    return output

