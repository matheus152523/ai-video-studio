"""Explicit conversions between stream-relative timestamps and media time.

The canonical time domain is the media presentation timeline. Audio analysis
currently preserves stream PTS, while visual scene analysis normalizes the
first decoded video frame to zero. Callers must supply measured stream offsets
before combining those results.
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


@dataclass(frozen=True)
class TimelineAlignment:
    """Offsets from each stream-local origin to the source media timeline.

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
        """Convert a source-local time to source media presentation time."""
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
            "canonical_domain": "source_media_presentation_seconds",
            "audio_offset_seconds": self.audio_offset_seconds,
            "video_offset_seconds": self.video_offset_seconds,
            "transcript_offset_seconds": self.transcript_offset_seconds,
            "editor_origin_seconds": self.editor_origin_seconds,
        }

