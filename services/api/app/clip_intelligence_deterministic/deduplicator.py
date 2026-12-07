"""Combined deduplication using temporal IoU, shorter-interval overlap, and lexical similarity."""

from __future__ import annotations

from dataclasses import replace
from typing import Sequence

from app.clip_evaluation import temporal_iou

from .contracts import DeterministicClipCandidate, RankerConfig
from .ranker import tokenize_words


def compute_shorter_overlap_ratio(left: dict[str, float], right: dict[str, float]) -> float:
    """Return ``intersection / min(duration_left, duration_right)`` in [0, 1].

    Unlike ``temporal_iou`` alone, this catches nested sub-clips completely
    contained inside a much longer selected interval.
    """
    a0, a1 = float(left["start_seconds"]), float(left["end_seconds"])
    b0, b1 = float(right["start_seconds"]), float(right["end_seconds"])
    intersection = max(0.0, min(a1, b1) - max(a0, b0))
    shorter = min(a1 - a0, b1 - b0)
    if shorter <= 0.0:
        return 0.0
    return intersection / shorter


def compute_lexical_similarity(left_text: str, right_text: str) -> float:
    """Compute normalized token Jaccard similarity in [0, 1]."""
    left_tokens = {t for t in tokenize_words(left_text) if len(t) > 1}
    right_tokens = {t for t in tokenize_words(right_text) if len(t) > 1}
    if not left_tokens or not right_tokens:
        return 0.0
    if left_tokens == right_tokens:
        return 1.0
    union = left_tokens | right_tokens
    return len(left_tokens & right_tokens) / len(union)


def deduplicate_and_select(
    scored_candidates: Sequence[DeterministicClipCandidate],
    config: RankerConfig,
) -> list[DeterministicClipCandidate]:
    """Select up to ``config.max_clips`` non-redundant candidates via MMR + multi-criteria filtering.

    Combines:
    1. Temporal IoU (``temporal_iou <= config.max_temporal_iou``)
    2. Shorter-interval containment ratio (``shorter_overlap <= config.max_shorter_overlap``)
    3. Lexical Jaccard similarity (hard suppression at ``hard_lexical_duplicate_threshold``,
       flagging ``duplicate_of_start_seconds`` at ``lexical_duplicate_threshold``, and
       Maximal Marginal Relevance diversity weighting via ``mmr_lambda``).
    """
    if not scored_candidates:
        return []

    remaining = list(scored_candidates)
    selected: list[DeterministicClipCandidate] = []

    while remaining and len(selected) < config.max_clips:
        if not selected:
            first = remaining.pop(0)
            selected.append(
                replace(
                    first,
                    deduplication_meta={
                        "max_tiou_with_selected": 0.0,
                        "max_shorter_overlap_with_selected": 0.0,
                        "max_lexical_similarity_with_selected": 0.0,
                        "duplicate_of_start_seconds": None,
                    },
                )
            )
            continue

        best_idx = -1
        best_mmr = -1e9
        best_meta: dict[str, float | None] | None = None
        best_dup_start: float | None = None

        next_remaining: list[DeterministicClipCandidate] = []
        for cand in remaining:
            cand_interval = {
                "start_seconds": cand.start_seconds,
                "end_seconds": cand.end_seconds,
            }
            max_tiou = 0.0
            max_shorter = 0.0
            max_lex = 0.0
            dup_start: float | None = None
            rejected = False

            for prev in selected:
                prev_interval = {
                    "start_seconds": prev.start_seconds,
                    "end_seconds": prev.end_seconds,
                }
                tiou = temporal_iou(cand_interval, prev_interval)
                shorter = compute_shorter_overlap_ratio(cand_interval, prev_interval)
                lex = compute_lexical_similarity(cand.text, prev.text)

                if tiou > config.max_temporal_iou:
                    rejected = True
                    break
                if shorter > config.max_shorter_overlap:
                    rejected = True
                    break
                if lex >= config.hard_lexical_duplicate_threshold:
                    rejected = True
                    break

                if tiou > max_tiou:
                    max_tiou = tiou
                if shorter > max_shorter:
                    max_shorter = shorter
                if lex > max_lex:
                    max_lex = lex
                if lex >= config.lexical_duplicate_threshold and dup_start is None:
                    dup_start = prev.start_seconds

            if rejected:
                continue

            idx_in_next = len(next_remaining)
            next_remaining.append(cand)

            mmr_score = (
                config.mmr_lambda * cand.raw_score
                - (1.0 - config.mmr_lambda) * max_lex
            )
            if mmr_score > best_mmr:
                best_mmr = mmr_score
                best_idx = idx_in_next
                best_dup_start = dup_start
                best_meta = {
                    "max_tiou_with_selected": round(max_tiou, 4),
                    "max_shorter_overlap_with_selected": round(max_shorter, 4),
                    "max_lexical_similarity_with_selected": round(max_lex, 4),
                    "duplicate_of_start_seconds": (
                        round(dup_start, 4) if dup_start is not None else None
                    ),
                }

        if best_idx < 0 or best_meta is None:
            break

        chosen = next_remaining.pop(best_idx)
        selected.append(
            replace(
                chosen,
                duplicate_of_start_seconds=best_dup_start,
                deduplication_meta=best_meta,
            )
        )
        remaining = next_remaining

    return selected