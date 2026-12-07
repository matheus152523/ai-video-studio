"""Independent deterministic clip intelligence module (Issue #8).

Provides offline, CPU-only, reproducible candidate generation, narrative boundary
refinement, duration control, explainable weighted scoring, and multi-criteria
deduplication while preserving ``context-ranker-v1`` and existing Pydantic schemas.
"""

from .comparison import EDITORIAL_DISCLAIMER, compare_rankers_on_cases
from .contracts import (
    ALLOWED_CATEGORIES,
    ENGINE_VERSION,
    HARD_MAX_CLIP_SECONDS,
    MAX_INPUT_SEGMENTS,
    DeterministicClipCandidate,
    DeterministicClipConfigError,
    DeterministicClipError,
    DeterministicClipInputError,
    NormalizedSegment,
    NormalizedWord,
    RankerConfig,
    ScoringWeights,
    TemporalAlignmentContext,
)
from .pipeline import (
    DeterministicClipCancelled,
    build_local_highlights_read,
    compute_transcript_fingerprint,
    suggest_deterministic_candidates,
    suggest_deterministic_highlights,
)

__all__ = [
    "ALLOWED_CATEGORIES",
    "DeterministicClipCancelled",
    "DeterministicClipCandidate",
    "DeterministicClipConfigError",
    "DeterministicClipError",
    "DeterministicClipInputError",
    "EDITORIAL_DISCLAIMER",
    "ENGINE_VERSION",
    "HARD_MAX_CLIP_SECONDS",
    "MAX_INPUT_SEGMENTS",
    "NormalizedSegment",
    "NormalizedWord",
    "RankerConfig",
    "ScoringWeights",
    "TemporalAlignmentContext",
    "build_local_highlights_read",
    "compare_rankers_on_cases",
    "compute_transcript_fingerprint",
    "suggest_deterministic_candidates",
    "suggest_deterministic_highlights",
]