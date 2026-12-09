"""Immutable data contracts, validation, and Pydantic adapters for deterministic clip intelligence.

This module preserves compatibility with ``app.schemas.LocalHighlight`` without
modifying existing API contracts or assuming unverified cross-modal offsets.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Sequence

from app.media_timeline import TimelineAlignment

ENGINE_VERSION = "deterministic-ranker-v1"
MAX_INPUT_SEGMENTS = 5000
HARD_MAX_CLIP_SECONDS = 300.0
ALLOWED_CATEGORIES: tuple[str, ...] = (
    "overall",
    "funny",
    "emotional",
    "surprising",
    "informative",
    "reaction",
    "discussion",
    "story",
    "gameplay",
)


class DeterministicClipError(Exception):
    """Base exception for deterministic clip intelligence."""


class DeterministicClipInputError(DeterministicClipError, ValueError):
    """Raised when transcript segments or evaluation payloads are malformed."""


class DeterministicClipConfigError(DeterministicClipError, ValueError):
    """Raised when ranker weights, duration bounds, or alignment settings are invalid."""


def _require_finite_number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DeterministicClipConfigError(f"{name} must be a finite real number.")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise DeterministicClipConfigError(f"{name} must be finite.")
    return numeric


def _require_positive_int(value: Any, name: str, *, maximum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise DeterministicClipConfigError(f"{name} must be a positive integer.")
    if maximum is not None and value > maximum:
        raise DeterministicClipConfigError(f"{name} must be <= {maximum}.")
    return value


@dataclass(frozen=True)
class ScoringWeights:
    """Configurable, validated weights for explainable deterministic scoring."""

    semantic_density: float = 0.24
    narrative_completeness: float = 0.24
    discourse_clarity: float = 0.14
    boundary_quality: float = 0.18
    engagement_cues: float = 0.12
    duration_fit: float = 0.08

    def __post_init__(self) -> None:
        fields = (
            ("semantic_density", self.semantic_density),
            ("narrative_completeness", self.narrative_completeness),
            ("discourse_clarity", self.discourse_clarity),
            ("boundary_quality", self.boundary_quality),
            ("engagement_cues", self.engagement_cues),
            ("duration_fit", self.duration_fit),
        )
        total = 0.0
        for name, raw_val in fields:
            val = _require_finite_number(raw_val, f"weights.{name}")
            if val < 0.0:
                raise DeterministicClipConfigError(f"weights.{name} must be >= 0.0.")
            object.__setattr__(self, name, val)
            total += val
        if total <= 1e-9:
            raise DeterministicClipConfigError("At least one scoring weight must be strictly positive.")

    def total(self) -> float:
        return (
            self.semantic_density
            + self.narrative_completeness
            + self.discourse_clarity
            + self.boundary_quality
            + self.engagement_cues
            + self.duration_fit
        )

    def normalized(self) -> ScoringWeights:
        """Return a copy whose weights sum to 1.0."""
        s = self.total()
        return ScoringWeights(
            semantic_density=self.semantic_density / s,
            narrative_completeness=self.narrative_completeness / s,
            discourse_clarity=self.discourse_clarity / s,
            boundary_quality=self.boundary_quality / s,
            engagement_cues=self.engagement_cues / s,
            duration_fit=self.duration_fit / s,
        )

    def as_dict(self) -> dict[str, float]:
        return {
            "semantic_density": self.semantic_density,
            "narrative_completeness": self.narrative_completeness,
            "discourse_clarity": self.discourse_clarity,
            "boundary_quality": self.boundary_quality,
            "engagement_cues": self.engagement_cues,
            "duration_fit": self.duration_fit,
        }


@dataclass(frozen=True)
class TemporalAlignmentContext:
    """Explicit timestamp domain metadata.

    Unknown offsets default to ``None`` and are NEVER assumed to be ``0.0``.
    Cross-modal fusion is only permitted when ``offsets_verified=True`` and the
    corresponding modality offsets are explicitly finite numbers.
    """

    timeline_basis: str = "transcript_local_seconds"
    transcript_offset_seconds: float | None = None
    audio_offset_seconds: float | None = None
    video_offset_seconds: float | None = None
    offsets_verified: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.timeline_basis, str) or not self.timeline_basis.strip():
            raise DeterministicClipConfigError("timeline_basis must be a non-empty string.")
        if not isinstance(self.offsets_verified, bool):
            raise DeterministicClipConfigError("offsets_verified must be a boolean.")
        for attr in ("transcript_offset_seconds", "audio_offset_seconds", "video_offset_seconds"):
            raw = getattr(self, attr)
            if raw is not None:
                val = _require_finite_number(raw, attr)
                object.__setattr__(self, attr, val)
        if self.offsets_verified and self.transcript_offset_seconds is None:
            raise DeterministicClipConfigError(
                "transcript_offset_seconds cannot be None when offsets_verified=True."
            )

    def can_fuse_audio(self) -> bool:
        return (
            self.offsets_verified
            and self.transcript_offset_seconds is not None
            and self.audio_offset_seconds is not None
        )

    def can_fuse_video(self) -> bool:
        return (
            self.offsets_verified
            and self.transcript_offset_seconds is not None
            and self.video_offset_seconds is not None
        )

    def align_external_timestamp(self, timestamp_seconds: float, modality: str) -> float | None:
        """Convert an external audio/video timestamp into transcript time if verified.

        Returns ``None`` if offsets are unknown or unverified rather than assuming 0.0.
        """
        ts = _require_finite_number(timestamp_seconds, "timestamp_seconds")
        if modality == "audio":
            if not self.can_fuse_audio():
                return None
            alignment = TimelineAlignment(
                audio_offset_seconds=self.audio_offset_seconds,
                transcript_offset_seconds=self.transcript_offset_seconds,
            )
            player_seconds = alignment.to_media_time(ts, "audio")
            return alignment.from_media_time(player_seconds, "transcript")
        if modality == "video":
            if not self.can_fuse_video():
                return None
            alignment = TimelineAlignment(
                video_offset_seconds=self.video_offset_seconds,
                transcript_offset_seconds=self.transcript_offset_seconds,
            )
            player_seconds = alignment.to_media_time(ts, "video")
            return alignment.from_media_time(player_seconds, "transcript")
        raise DeterministicClipConfigError(f"Unsupported modality: {modality}")


@dataclass(frozen=True)
class RankerConfig:
    """Validated configuration for deterministic candidate generation, ranking, and deduplication."""

    min_duration_seconds: float = 15.0
    max_duration_seconds: float = 60.0
    target_duration_seconds: float = 35.0
    max_clips: int = 5
    max_input_segments: int = MAX_INPUT_SEGMENTS
    max_candidate_windows: int = 1500
    max_window_segments: int = 120
    min_pause_seconds: float = 0.40
    pre_roll_seconds: float = 0.20
    post_roll_seconds: float = 0.30
    allow_short_video_fallback: bool = True
    max_temporal_iou: float = 0.35
    max_shorter_overlap: float = 0.60
    lexical_duplicate_threshold: float = 0.75
    hard_lexical_duplicate_threshold: float = 0.90
    mmr_lambda: float = 0.78
    enable_speech_rate_heuristic: bool = True
    ideal_wpm_min: float = 100.0
    ideal_wpm_max: float = 200.0
    wpm_tolerance: float = 60.0
    weights: ScoringWeights = field(default_factory=ScoringWeights)

    def __post_init__(self) -> None:
        min_d = _require_finite_number(self.min_duration_seconds, "min_duration_seconds")
        max_d = _require_finite_number(self.max_duration_seconds, "max_duration_seconds")
        tgt_d = _require_finite_number(self.target_duration_seconds, "target_duration_seconds")
        if min_d <= 0.0:
            raise DeterministicClipConfigError("min_duration_seconds must be > 0.")
        if max_d > HARD_MAX_CLIP_SECONDS:
            raise DeterministicClipConfigError(
                f"max_duration_seconds must be <= {HARD_MAX_CLIP_SECONDS}s."
            )
        if not (min_d <= tgt_d <= max_d):
            raise DeterministicClipConfigError(
                "Duration bounds must satisfy 0 < min_duration_seconds <= target_duration_seconds <= max_duration_seconds."
            )

        max_clips = _require_positive_int(self.max_clips, "max_clips", maximum=50)
        max_segs = _require_positive_int(
            self.max_input_segments, "max_input_segments", maximum=MAX_INPUT_SEGMENTS
        )
        max_cands = _require_positive_int(
            self.max_candidate_windows, "max_candidate_windows", maximum=10000
        )
        max_win_segs = _require_positive_int(
            self.max_window_segments, "max_window_segments", maximum=1000
        )

        min_pause = _require_finite_number(self.min_pause_seconds, "min_pause_seconds")
        pre_roll = _require_finite_number(self.pre_roll_seconds, "pre_roll_seconds")
        post_roll = _require_finite_number(self.post_roll_seconds, "post_roll_seconds")
        if min_pause < 0.0 or pre_roll < 0.0 or post_roll < 0.0:
            raise DeterministicClipConfigError("Pause and roll margins must be >= 0.")

        if not isinstance(self.allow_short_video_fallback, bool):
            raise DeterministicClipConfigError("allow_short_video_fallback must be a boolean.")
        if not isinstance(self.enable_speech_rate_heuristic, bool):
            raise DeterministicClipConfigError("enable_speech_rate_heuristic must be a boolean.")

        tiou = _require_finite_number(self.max_temporal_iou, "max_temporal_iou")
        shorter = _require_finite_number(self.max_shorter_overlap, "max_shorter_overlap")
        lex_dup = _require_finite_number(
            self.lexical_duplicate_threshold, "lexical_duplicate_threshold"
        )
        hard_lex = _require_finite_number(
            self.hard_lexical_duplicate_threshold, "hard_lexical_duplicate_threshold"
        )
        mmr = _require_finite_number(self.mmr_lambda, "mmr_lambda")
        if not (0.0 < tiou <= 1.0):
            raise DeterministicClipConfigError("max_temporal_iou must be in (0, 1].")
        if not (0.0 < shorter <= 1.0):
            raise DeterministicClipConfigError("max_shorter_overlap must be in (0, 1].")
        if not (0.0 < lex_dup <= hard_lex <= 1.0):
            raise DeterministicClipConfigError(
                "Lexical thresholds must satisfy 0 < lexical_duplicate_threshold <= hard_lexical_duplicate_threshold <= 1."
            )
        if not (0.0 <= mmr <= 1.0):
            raise DeterministicClipConfigError("mmr_lambda must be in [0, 1].")

        wpm_min = _require_finite_number(self.ideal_wpm_min, "ideal_wpm_min")
        wpm_max = _require_finite_number(self.ideal_wpm_max, "ideal_wpm_max")
        wpm_tol = _require_finite_number(self.wpm_tolerance, "wpm_tolerance")
        if wpm_min <= 0.0 or wpm_max < wpm_min or wpm_tol <= 0.0:
            raise DeterministicClipConfigError(
                "Speech rate bounds must satisfy 0 < ideal_wpm_min <= ideal_wpm_max and wpm_tolerance > 0."
            )

        if not isinstance(self.weights, ScoringWeights):
            raise DeterministicClipConfigError("weights must be a ScoringWeights instance.")

        object.__setattr__(self, "min_duration_seconds", min_d)
        object.__setattr__(self, "max_duration_seconds", max_d)
        object.__setattr__(self, "target_duration_seconds", tgt_d)
        object.__setattr__(self, "max_clips", max_clips)
        object.__setattr__(self, "max_input_segments", max_segs)
        object.__setattr__(self, "max_candidate_windows", max_cands)
        object.__setattr__(self, "max_window_segments", max_win_segs)
        object.__setattr__(self, "min_pause_seconds", min_pause)
        object.__setattr__(self, "pre_roll_seconds", pre_roll)
        object.__setattr__(self, "post_roll_seconds", post_roll)
        object.__setattr__(self, "max_temporal_iou", tiou)
        object.__setattr__(self, "max_shorter_overlap", shorter)
        object.__setattr__(self, "lexical_duplicate_threshold", lex_dup)
        object.__setattr__(self, "hard_lexical_duplicate_threshold", hard_lex)
        object.__setattr__(self, "mmr_lambda", mmr)
        object.__setattr__(self, "ideal_wpm_min", wpm_min)
        object.__setattr__(self, "ideal_wpm_max", wpm_max)
        object.__setattr__(self, "wpm_tolerance", wpm_tol)


@dataclass(frozen=True)
class NormalizedWord:
    """Validated word-level timestamp token."""

    start: float
    end: float
    text: str


@dataclass(frozen=True)
class NormalizedSegment:
    """Validated transcript segment preserving original index and optional words."""

    index: int
    start: float
    end: float
    text: str
    words: tuple[NormalizedWord, ...] = ()
    avg_logprob: float | None = None

    @property
    def duration(self) -> float:
        return self.end - self.start


def normalize_transcript_segments(
    segments: Sequence[Any],
    *,
    max_segments: int = MAX_INPUT_SEGMENTS,
) -> list[NormalizedSegment]:
    """Validate and normalize raw dict or Pydantic ``TranscriptSegment`` items."""
    if isinstance(segments, (str, bytes)) or not isinstance(segments, Sequence):
        raise DeterministicClipInputError("Transcript segments must be a sequence.")
    if len(segments) > max_segments:
        raise DeterministicClipInputError(
            f"Transcript exceeds maximum allowed segments ({len(segments)} > {max_segments})."
        )

    normalized: list[NormalizedSegment] = []
    prev_start = -1.0
    for idx, raw in enumerate(segments):
        if isinstance(raw, dict):
            raw_start = raw.get("start")
            raw_end = raw.get("end")
            raw_text = raw.get("text")
            raw_words = raw.get("words") or ()
            raw_logprob = raw.get("avg_logprob")
        elif hasattr(raw, "start") and hasattr(raw, "end") and hasattr(raw, "text"):
            raw_start = getattr(raw, "start")
            raw_end = getattr(raw, "end")
            raw_text = getattr(raw, "text")
            raw_words = getattr(raw, "words", None) or ()
            raw_logprob = getattr(raw, "avg_logprob", None)
        else:
            raise DeterministicClipInputError(f"Segment at index {idx} has unsupported structure.")

        if isinstance(raw_start, bool) or isinstance(raw_end, bool):
            raise DeterministicClipInputError(f"Segment {idx} has boolean timestamps.")
        try:
            start = float(raw_start)
            end = float(raw_end)
        except (TypeError, ValueError) as exc:
            raise DeterministicClipInputError(f"Segment {idx} has non-numeric timestamps.") from exc

        if not math.isfinite(start) or not math.isfinite(end) or start < 0.0 or end <= start:
            raise DeterministicClipInputError(
                f"Segment {idx} has invalid timestamp bounds ({start}, {end})."
            )
        if start + 1e-6 < prev_start:
            raise DeterministicClipInputError(
                f"Segment {idx} starts before the previous segment ({start} < {prev_start})."
            )
        prev_start = start

        if not isinstance(raw_text, str):
            raise DeterministicClipInputError(f"Segment {idx} text must be a string.")
        text = " ".join(raw_text.split()).strip()[:2000]

        logprob: float | None = None
        if raw_logprob is not None and not isinstance(raw_logprob, bool):
            try:
                lp = float(raw_logprob)
                if math.isfinite(lp):
                    logprob = lp
            except (TypeError, ValueError):
                logprob = None

        words_list: list[NormalizedWord] = []
        if not isinstance(raw_words, Sequence) or isinstance(raw_words, (str, bytes)):
            raise DeterministicClipInputError(f"Segment {idx} words must be a sequence.")
        previous_word_start = -1.0
        previous_word_end = -1.0
        for w_idx, raw_word in enumerate(raw_words):
            if isinstance(raw_word, dict):
                ws, we, wt = raw_word.get("start"), raw_word.get("end"), raw_word.get("text")
            elif hasattr(raw_word, "start") and hasattr(raw_word, "end") and hasattr(raw_word, "text"):
                ws, we, wt = getattr(raw_word, "start"), getattr(raw_word, "end"), getattr(raw_word, "text")
            else:
                raise DeterministicClipInputError(
                    f"Word {w_idx} in segment {idx} has unsupported structure."
                )
            if isinstance(ws, bool) or isinstance(we, bool):
                raise DeterministicClipInputError(f"Word {w_idx} in segment {idx} has boolean timestamps.")
            try:
                w_start = float(ws)
                w_end = float(we)
            except (TypeError, ValueError) as exc:
                raise DeterministicClipInputError(
                    f"Word {w_idx} in segment {idx} has non-numeric timestamps."
                ) from exc
            if (
                not math.isfinite(w_start)
                or not math.isfinite(w_end)
                or w_start < 0.0
                or w_end < w_start
            ):
                raise DeterministicClipInputError(
                    f"Word {w_idx} in segment {idx} has invalid timestamp bounds ({w_start}, {w_end})."
                )
            if w_start < start - 0.05 or w_end > end + 0.05:
                raise DeterministicClipInputError(
                    f"Word {w_idx} in segment {idx} falls outside its segment timestamps."
                )
            # Allow small transcription rounding drift, but keep returned clip bounds
            # within the enclosing segment and media-relative transcript timeline.
            w_start = max(start, w_start)
            w_end = min(end, w_end)
            if w_end < w_start:
                raise DeterministicClipInputError(
                    f"Word {w_idx} in segment {idx} has invalid timestamp bounds after clamping."
                )
            if w_start + 1e-6 < previous_word_start or w_end + 1e-6 < previous_word_end:
                raise DeterministicClipInputError(
                    f"Word {w_idx} in segment {idx} is out of temporal order."
                )
            if not isinstance(wt, str):
                raise DeterministicClipInputError(f"Word {w_idx} in segment {idx} text must be string.")
            w_text = wt.strip()
            if w_text:
                words_list.append(NormalizedWord(start=w_start, end=w_end, text=w_text[:200]))
                previous_word_start = w_start
                previous_word_end = w_end

        normalized.append(
            NormalizedSegment(
                index=idx,
                start=start,
                end=end,
                text=text,
                words=tuple(words_list),
                avg_logprob=logprob,
            )
        )
    return normalized


@dataclass(frozen=True)
class DeterministicClipCandidate:
    """Explainable clip suggestion compatible with ``app.schemas.LocalHighlight``."""

    start_index: int
    end_index: int
    start_seconds: float
    end_seconds: float
    duration_seconds: float
    text: str
    category: str
    score: int
    raw_score: float
    rationale: str
    signal_breakdown: dict[str, float]
    reasons: tuple[str, ...]
    boundary_flags: dict[str, bool] = field(default_factory=dict)
    deduplication_meta: dict[str, float | None] = field(default_factory=dict)
    duplicate_of_start_seconds: float | None = None
    timeline_basis: str = "transcript_local_seconds"
    engine_version: str = ENGINE_VERSION

    def to_local_highlight_dict(self) -> dict[str, Any]:
        """Serialize strictly to the existing ``LocalHighlight`` field contract."""
        return {
            "start_index": self.start_index,
            "end_index": self.end_index,
            "start_seconds": round(self.start_seconds, 4),
            "end_seconds": round(self.end_seconds, 4),
            "text": self.text,
            "category": self.category,
            "score": self.score,
            "rationale": self.rationale,
            "duplicate_of_start_seconds": (
                round(self.duplicate_of_start_seconds, 4)
                if self.duplicate_of_start_seconds is not None
                else None
            ),
        }

    def to_local_highlight(self) -> Any:
        """Instantiate ``app.schemas.LocalHighlight`` preserving existing Pydantic schema."""
        from app.schemas import LocalHighlight

        return LocalHighlight(**self.to_local_highlight_dict())

    def to_explainable_dict(self) -> dict[str, Any]:
        """Serialize including internal explainability, boundary flags, and deduplication metadata."""
        payload = self.to_local_highlight_dict()
        payload.update(
            {
                "duration_seconds": round(self.duration_seconds, 4),
                "raw_score": round(self.raw_score, 6),
                "signal_breakdown": dict(self.signal_breakdown),
                "reasons": list(self.reasons),
                "boundary_flags": dict(self.boundary_flags),
                "deduplication_meta": dict(self.deduplication_meta),
                "timeline_basis": self.timeline_basis,
                "engine_version": self.engine_version,
            }
        )
        return payload