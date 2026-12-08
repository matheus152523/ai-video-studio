"""Bounded, anchor-guided multi-scale candidate window generation.

Computational Complexity for Long Transcripts (N segments, max cap C_max):
- Precomputation of cumulative durations and inter-segment pauses: O(N) time, O(N) space.
- Anchor identification: O(N) time, O(N) space.
- Forward multi-scale expansion per anchor: bounded by ``max_window_segments`` (W)
  and ``max_duration_seconds * 1.35``, yielding at most O(N * W) raw windows.
- Deterministic uniform-stride capping: if raw windows exceed ``max_candidate_windows``
  (C_max), counts then deterministically replays the stream to retain <= C_max windows in O(raw_count) time and O(C_max) additional space.
- Overall worst-case complexity: O(N * W) time (two passes for capping), O(N + C_max) space.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

from .contracts import NormalizedSegment, RankerConfig

_SENTENCE_END_RE = re.compile(r"[.!?…]+[\"\')\]]*$")
_HOOK_START_RE = re.compile(
    r"^(?:como|por\s+que|qual|quais|você\s+sabia|olha\s+só|o\s+segredo|"
    r"o\s+problema\s+é|ninguém|imagine|how|why|what\s+if|did\s+you\s+know|"
    r"the\s+secret|here's\s+why|cómo|por\s+qué|sabías\s+que)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RawWindow:
    """Unrefined inclusive segment index span [start_index, end_index]."""

    start_index: int
    end_index: int
    anchor_reason: str


def compute_inter_segment_gaps(segments: Sequence[NormalizedSegment]) -> list[float]:
    """Return pause duration (seconds) immediately preceding each segment index i."""
    n = len(segments)
    if n == 0:
        return []
    gaps = [0.0] * n
    for i in range(1, n):
        gaps[i] = max(0.0, segments[i].start - segments[i - 1].end)
    return gaps


def has_sentence_closure(text: str) -> bool:
    stripped = text.strip()
    return bool(stripped and _SENTENCE_END_RE.search(stripped))


def has_hook_opening(text: str) -> bool:
    stripped = text.strip()
    return bool(stripped and _HOOK_START_RE.search(stripped))


def generate_candidate_windows(
    segments: Sequence[NormalizedSegment],
    config: RankerConfig,
) -> tuple[list[RawWindow], dict[str, int]]:
    """Generate bounded multi-scale candidate windows across a transcript.

    Returns ``(windows, stats)`` where ``stats`` records raw vs. capped counts
    for complexity auditing.
    """
    n = len(segments)
    if n == 0:
        return [], {
            "segment_count": 0,
            "anchor_count": 0,
            "raw_windows_generated": 0,
            "windows_after_cap": 0,
        }

    gaps = compute_inter_segment_gaps(segments)
    total_span = segments[-1].end - segments[0].start

    if total_span < config.min_duration_seconds:
        if config.allow_short_video_fallback:
            return (
                [RawWindow(start_index=0, end_index=n - 1, anchor_reason="short_video_fallback")],
                {
                    "segment_count": n,
                    "anchor_count": 1,
                    "raw_windows_generated": 1,
                    "windows_after_cap": 1,
                },
            )
        return [], {
            "segment_count": n,
            "anchor_count": 0,
            "raw_windows_generated": 0,
            "windows_after_cap": 0,
        }

    adaptive_stride = max(1, n // max(1, config.max_candidate_windows // 3))
    anchors: list[tuple[int, str]] = []
    for i, seg in enumerate(segments):
        if not seg.text:
            continue
        if i == 0:
            anchors.append((i, "transcript_start"))
        elif gaps[i] >= config.min_pause_seconds:
            anchors.append((i, "pause_boundary"))
        elif has_sentence_closure(segments[i - 1].text):
            anchors.append((i, "sentence_boundary"))
        elif has_hook_opening(seg.text):
            anchors.append((i, "discourse_hook"))
        elif i % adaptive_stride == 0:
            anchors.append((i, "uniform_stride"))

    if not anchors:
        anchors.append((0, "transcript_start"))

    target_scales = (
        max(config.min_duration_seconds * 0.75, config.target_duration_seconds * 0.65),
        config.target_duration_seconds,
        min(config.max_duration_seconds * 1.25, config.target_duration_seconds * 1.35),
    )
    min_expand_dur = config.min_duration_seconds * 0.60
    max_expand_dur = min(300.0, config.max_duration_seconds * 1.35)

    def iter_raw_windows():
        # Anchors are unique segment indices, and each anchor visits each end index
        # once, so every (start, end) span is emitted at most once.
        for start_idx, reason in anchors:
            start_ts = segments[start_idx].start
            max_end_idx = min(n - 1, start_idx + config.max_window_segments - 1)
            scale_cursor = 0

            for end_idx in range(start_idx, max_end_idx + 1):
                span_dur = segments[end_idx].end - start_ts
                if span_dur > max_expand_dur:
                    break
                if span_dur < min_expand_dur:
                    continue

                emitted_for_scale = False
                while scale_cursor < len(target_scales) and span_dur >= target_scales[scale_cursor]:
                    emitted_for_scale = True
                    scale_cursor += 1

                is_natural_stop = (
                    has_sentence_closure(segments[end_idx].text)
                    or (end_idx + 1 < n and gaps[end_idx + 1] >= config.min_pause_seconds)
                    or end_idx == n - 1
                )

                if emitted_for_scale or is_natural_stop:
                    yield RawWindow(
                        start_index=start_idx,
                        end_index=end_idx,
                        anchor_reason=reason,
                    )

    # Count first so intermediate windows are never accumulated in memory.
    # A second deterministic pass retains the same uniform-stride cap as before.
    raw_count = sum(1 for _ in iter_raw_windows())
    cap = config.max_candidate_windows
    if raw_count <= cap:
        raw_windows = list(iter_raw_windows())
    else:
        selected_indices = {
            (idx * raw_count) // cap
            for idx in range(cap)
        }
        raw_windows = [
            window
            for idx, window in enumerate(iter_raw_windows())
            if idx in selected_indices
        ]

    return raw_windows, {
        "segment_count": n,
        "anchor_count": len(anchors),
        "raw_windows_generated": raw_count,
        "windows_after_cap": len(raw_windows),
    }
