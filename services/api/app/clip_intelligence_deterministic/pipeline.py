"""End-to-end deterministic clip intelligence orchestrator.

Runs 100% locally on CPU using Python standard library primitives, requiring
no Ollama daemon, no GPU, no internet access, and no new external packages.
"""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from typing import Any, Callable, Sequence

from .boundaries import refine_narrative_boundaries
from .candidates import compute_inter_segment_gaps, generate_candidate_windows
from .contracts import (
    ENGINE_VERSION,
    DeterministicClipCandidate,
    DeterministicClipError,
    DeterministicClipInputError,
    RankerConfig,
    TemporalAlignmentContext,
    normalize_transcript_segments,
)
from .deduplicator import deduplicate_and_select
from .duration import apply_duration_constraints
from .ranker import score_candidates


class DeterministicClipCancelled(DeterministicClipError):
    """Raised when cooperative cancellation callback returns True."""


def compute_transcript_fingerprint(segments: Sequence[Any]) -> str:
    """Compute a deterministic SHA-256 fingerprint of normalized transcript content."""
    normalized = normalize_transcript_segments(segments)
    canonical = [
        {"start": round(s.start, 4), "end": round(s.end, 4), "text": s.text}
        for s in normalized
    ]
    raw = json.dumps(canonical, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def suggest_deterministic_candidates(
    segments: Sequence[Any],
    *,
    config: RankerConfig | None = None,
    alignment: TemporalAlignmentContext | None = None,
    external_audio_events: Sequence[dict[str, Any]] | None = None,
    external_video_events: Sequence[dict[str, Any]] | None = None,
    on_progress: Callable[[float], bool] | None = None,
) -> tuple[list[DeterministicClipCandidate], dict[str, Any]]:
    """Run the full deterministic pipeline and return typed candidates plus diagnostics."""
    t0 = time.perf_counter()
    cfg = config or RankerConfig()
    align = alignment or TemporalAlignmentContext()

    if on_progress and on_progress(5.0):
        raise DeterministicClipCancelled("Análise determinística cancelada.")

    normalized = normalize_transcript_segments(segments, max_segments=cfg.max_input_segments)
    if not normalized:
        raise DeterministicClipInputError("A análise determinística requer ao menos 1 segmento.")

    skipped_unverified_audio = bool(external_audio_events) and not align.can_fuse_audio()
    skipped_unverified_video = bool(external_video_events) and not align.can_fuse_video()

    if all(not seg.text for seg in normalized):
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return [], {
            "engine_version": ENGINE_VERSION,
            "timeline_basis": align.timeline_basis,
            "offsets_verified": align.offsets_verified,
            "unverified_cross_modal_offsets_skipped": skipped_unverified_audio or skipped_unverified_video,
            "segment_count": len(normalized),
            "anchor_count": 0,
            "raw_windows_generated": 0,
            "windows_after_cap": 0,
            "valid_duration_candidates": 0,
            "selected_count": 0,
            "elapsed_ms": round(elapsed_ms, 3),
        }

    if on_progress and on_progress(20.0):
        raise DeterministicClipCancelled("Análise determinística cancelada.")

    gaps = compute_inter_segment_gaps(normalized)
    raw_windows, gen_stats = generate_candidate_windows(normalized, cfg)

    if on_progress and on_progress(45.0):
        raise DeterministicClipCancelled("Análise determinística cancelada.")

    seen_refined: set[tuple[int, int]] = set()
    valid_candidates = []
    for raw_win in raw_windows:
        refined = refine_narrative_boundaries(
            raw_win,
            normalized,
            cfg,
            align,
            gaps=gaps,
        )
        adjusted, duration_fit = apply_duration_constraints(
            refined,
            normalized,
            cfg,
            gaps=gaps,
        )
        if adjusted is None:
            continue
        span_key = (adjusted.start_index, adjusted.end_index)
        if span_key in seen_refined:
            continue
        seen_refined.add(span_key)
        valid_candidates.append((adjusted, duration_fit))

    if on_progress and on_progress(75.0):
        raise DeterministicClipCancelled("Análise determinística cancelada.")

    scored = score_candidates(valid_candidates, normalized, cfg, align)
    selected = deduplicate_and_select(scored, cfg)

    if on_progress and on_progress(100.0):
        raise DeterministicClipCancelled("Análise determinística cancelada.")

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    diagnostics: dict[str, Any] = {
        "engine_version": ENGINE_VERSION,
        "timeline_basis": align.timeline_basis,
        "offsets_verified": align.offsets_verified,
        "unverified_cross_modal_offsets_skipped": skipped_unverified_audio or skipped_unverified_video,
        **gen_stats,
        "valid_duration_candidates": len(valid_candidates),
        "selected_count": len(selected),
        "elapsed_ms": round(elapsed_ms, 3),
    }
    return selected, diagnostics


def suggest_deterministic_highlights(
    segments: Sequence[Any],
    *,
    config: RankerConfig | None = None,
    alignment: TemporalAlignmentContext | None = None,
    external_audio_events: Sequence[dict[str, Any]] | None = None,
    external_video_events: Sequence[dict[str, Any]] | None = None,
    on_progress: Callable[[float], bool] | None = None,
    return_explainable: bool = False,
) -> list[dict[str, Any]]:
    """Suggest highlights returning dicts compatible with ``LocalHighlight`` (or explainable dicts)."""
    candidates, _ = suggest_deterministic_candidates(
        segments,
        config=config,
        alignment=alignment,
        external_audio_events=external_audio_events,
        external_video_events=external_video_events,
        on_progress=on_progress,
    )
    if return_explainable:
        return [cand.to_explainable_dict() for cand in candidates]
    return [cand.to_local_highlight_dict() for cand in candidates]


def build_local_highlights_read(
    transcription_id: str,
    segments: Sequence[Any],
    *,
    config: RankerConfig | None = None,
    alignment: TemporalAlignmentContext | None = None,
    cached: bool = False,
) -> Any:
    """Build an ``app.schemas.LocalHighlightsRead`` instance preserving existing Pydantic schema."""
    from app.schemas import LocalHighlightsRead

    candidates, _ = suggest_deterministic_candidates(
        segments,
        config=config,
        alignment=alignment,
    )
    return LocalHighlightsRead(
        transcription_id=transcription_id,
        model_name=ENGINE_VERSION,
        transcript_fingerprint=compute_transcript_fingerprint(segments),
        generated_at=datetime.now(timezone.utc).isoformat(),
        cached=cached,
        highlights=[cand.to_local_highlight() for cand in candidates],
    )