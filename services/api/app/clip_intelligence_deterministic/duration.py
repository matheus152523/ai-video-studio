"""Duration constraint enforcement and target-duration fit scoring without mid-sentence cuts."""

from __future__ import annotations

import math
from typing import Sequence

from .boundaries import (
    RefinedWindow,
    compute_exact_speech_bounds,
    ends_mid_thought,
    extract_window_text,
)
from .candidates import compute_inter_segment_gaps, has_sentence_closure
from .contracts import NormalizedSegment, RankerConfig


def compute_duration_fit(duration_seconds: float, config: RankerConfig) -> float:
    """Smooth Gaussian bell in [0, 1] peaking at ``config.target_duration_seconds``."""
    half_span = max(5.0, (config.max_duration_seconds - config.min_duration_seconds) * 0.5)
    z = (duration_seconds - config.target_duration_seconds) / half_span
    return math.exp(-0.5 * (z * z))


def apply_duration_constraints(
    window: RefinedWindow,
    segments: Sequence[NormalizedSegment],
    config: RankerConfig,
    *,
    gaps: Sequence[float] | None = None,
) -> tuple[RefinedWindow | None, float]:
    """Enforce ``[min_duration_seconds, max_duration_seconds]`` preserving clean boundaries.

    If a window exceeds ``max_duration_seconds``, it steps ``end_index`` backward
    only to valid sentence/pause boundaries rather than slicing mid-sentence.
    Returns ``(None, 0.0)`` when no valid bounded span exists.
    """
    n = len(segments)
    if n == 0 or not window.text:
        return None, 0.0
    if gaps is None:
        gaps = compute_inter_segment_gaps(segments)

    duration = window.end_seconds - window.start_seconds
    is_short_fallback = window.boundary_flags.get("short_video_fallback", False)

    if duration < config.min_duration_seconds:
        if is_short_fallback and config.allow_short_video_fallback and duration > 0.0:
            return window, compute_duration_fit(duration, config)
        return None, 0.0

    if duration <= config.max_duration_seconds:
        return window, compute_duration_fit(duration, config)

    best_end_idx: int | None = None
    for candidate_end in range(window.end_index - 1, window.start_index - 1, -1):
        speech_start, speech_end, _ = compute_exact_speech_bounds(
            segments, window.start_index, candidate_end
        )
        start_ts = window.start_seconds
        if candidate_end >= n - 1:
            post_roll = config.post_roll_seconds
        else:
            avail_gap = max(0.0, segments[candidate_end + 1].start - speech_end)
            post_roll = min(config.post_roll_seconds, avail_gap * 0.5)
        end_ts = speech_end + post_roll
        cand_dur = end_ts - start_ts

        if cand_dur > config.max_duration_seconds:
            continue
        if cand_dur < config.min_duration_seconds:
            break

        has_clean_exit = (
            has_sentence_closure(segments[candidate_end].text)
            or (candidate_end + 1 < n and gaps[candidate_end + 1] >= config.min_pause_seconds)
            or candidate_end == window.start_index
        )
        if has_clean_exit:
            best_end_idx = candidate_end
            break
        if best_end_idx is None:
            best_end_idx = candidate_end

    if best_end_idx is None:
        return None, 0.0

    speech_start, speech_end, used_words = compute_exact_speech_bounds(
        segments, window.start_index, best_end_idx
    )
    if best_end_idx >= n - 1:
        post_roll = config.post_roll_seconds
    else:
        avail_gap = max(0.0, segments[best_end_idx + 1].start - speech_end)
        post_roll = min(config.post_roll_seconds, avail_gap * 0.5)

    final_end = max(window.start_seconds + 1e-3, speech_end + post_roll)
    final_dur = final_end - window.start_seconds
    if not (config.min_duration_seconds <= final_dur <= config.max_duration_seconds):
        return None, 0.0

    new_text = extract_window_text(segments, window.start_index, best_end_idx)
    if not new_text:
        return None, 0.0

    updated_flags = dict(window.boundary_flags)
    updated_flags["aligned_end_sentence"] = has_sentence_closure(segments[best_end_idx].text)
    updated_flags["aligned_end_pause"] = best_end_idx == n - 1 or (
        best_end_idx + 1 < n and gaps[best_end_idx + 1] >= config.min_pause_seconds
    )
    updated_flags["ends_mid_thought"] = ends_mid_thought(segments[best_end_idx].text)
    updated_flags["used_word_timestamps"] = used_words

    adjusted = RefinedWindow(
        start_index=window.start_index,
        end_index=best_end_idx,
        start_seconds=window.start_seconds,
        end_seconds=final_end,
        text=new_text,
        anchor_reason=window.anchor_reason,
        boundary_flags=updated_flags,
        timeline_basis=window.timeline_basis,
    )
    return adjusted, compute_duration_fit(final_dur, config)