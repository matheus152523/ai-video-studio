"""Explicit conversions between stream-relative timestamps and player time.

The canonical time domain is player presentation seconds. Audio and visual
analysis return stream-local timestamps normalized to their first decoded
sample/frame; callers need measured offsets before comparing those results.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

TimelineSource = Literal["audio", "video", "transcript"]
TIMELINE_CONTRACT_VERSION = "media-presentation-v1"


def _finite(value: float, name: str) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    return value


def source_timeline_evidence(
    metadata: dict[str, object] | None,
    source: TimelineSource,
    timestamp_basis: str,
) -> dict[str, object]:
    """Describe a source-local result's mapping without inventing missing offsets."""
    offset = metadata.get(f"{source}_offset_seconds") if metadata else None
    if isinstance(offset, bool) or not isinstance(offset, (int, float)) or not math.isfinite(offset):
        offset = None
    return {
        "contract_version": TIMELINE_CONTRACT_VERSION,
        "source": source,
        "source_time_domain": f"{source}_local_seconds",
        "canonical_domain": "player_presentation_seconds",
        "offset_to_canonical_seconds": float(offset) if offset is not None else None,
        "offset_status": "measured" if offset is not None else "unknown",
        "timestamp_basis": timestamp_basis,
        "media_origin_seconds": metadata.get("media_origin_seconds") if metadata else None,
    }


@dataclass(frozen=True)
class TimelineAlignment:
    """Offsets from each stream-local origin to player presentation seconds.

    Offsets are measured in seconds. An offset may be negative when a stream's
    first presentation timestamp precedes media time zero. ``None`` means the
    offset is unknown; conversions then fail instead of silently assuming that
    two modalities share an origin.
    """

    audio_offset_seconds: float | None = None
    video_offset_seconds: float | None = None
    transcript_offset_seconds: float | None = None
    editor_origin_seconds: float = 0.0

    def __post_init__(self) -> None:
        for name in (
            "audio_offset_seconds",
            "video_offset_seconds",
            "transcript_offset_seconds",
            "editor_origin_seconds",
        ):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _finite(value, name))

    def _offset(self, source: TimelineSource) -> float:
        offset = getattr(self, f"{source}_offset_seconds")
        if offset is None:
            raise ValueError(f"The {source} offset to media time is unknown")
        return offset

    def to_media_time(self, seconds: float, source: TimelineSource) -> float:
        """Convert a source-local timestamp to the player's canonical time."""
        return _finite(seconds, "timestamp") + self._offset(source)

    def from_media_time(self, seconds: float, source: TimelineSource) -> float:
        """Convert source media presentation time to a source-local time."""
        return _finite(seconds, "timestamp") - self._offset(source)

    def media_to_editor_time(self, seconds: float) -> float:
        """Convert source media time to the editor's current timeline origin."""
        return _finite(seconds, "timestamp") - self.editor_origin_seconds

    def editor_to_media_time(self, seconds: float) -> float:
        return _finite(seconds, "timestamp") + self.editor_origin_seconds

    def as_evidence(self) -> dict[str, float | str | None]:
        """Return serializable provenance for a fused analysis result."""
        return {
            "contract_version": TIMELINE_CONTRACT_VERSION,
            "canonical_domain": "player_presentation_seconds",
            "audio_offset_seconds": self.audio_offset_seconds,
            "video_offset_seconds": self.video_offset_seconds,
            "transcript_offset_seconds": self.transcript_offset_seconds,
            "editor_origin_seconds": self.editor_origin_seconds,
        }

