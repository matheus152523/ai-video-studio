"""Small, deterministic evaluation metrics for annotated clip intervals."""

from __future__ import annotations

import math


def temporal_iou(left: dict, right: dict) -> float:
    """Intersection-over-union for two half-open time intervals."""
    a0, a1 = float(left["start_seconds"]), float(left["end_seconds"])
    b0, b1 = float(right["start_seconds"]), float(right["end_seconds"])
    values = (a0, a1, b0, b1)
    if not all(math.isfinite(value) for value in values):
        raise ValueError("interval bounds must be finite")
    if a0 < 0 or b0 < 0 or a1 <= a0 or b1 <= b0:
        raise ValueError("intervals must be non-negative and have positive duration")
    intersection = max(0.0, min(a1, b1) - max(a0, b0))
    union = max(a1, b1) - min(a0, b0)
    return intersection / union if union else 0.0


def evaluate_intervals(
    predictions: list[dict],
    relevant_intervals: list[dict],
    *,
    k_values: tuple[int, ...] = (1, 3, 5),
    iou_threshold: float = 0.5,
) -> dict:
    """Greedy one-to-one matching, in prediction rank order, at each K."""
    if not math.isfinite(iou_threshold) or not 0 < iou_threshold <= 1:
        raise ValueError("iou_threshold must be in (0, 1]")
    if any(k <= 0 for k in k_values):
        raise ValueError("K values must be positive")
    for interval in [*predictions, *relevant_intervals]:
        # Validate intervals even when K is zero or a list is empty.
        temporal_iou(interval, interval)

    results: dict[str, dict[str, float | int | None]] = {}
    for k in k_values:
        selected = predictions[:k]
        remaining = set(range(len(relevant_intervals)))
        matched = 0
        matched_ious: list[float] = []
        for prediction in selected:
            overlaps = [
                (temporal_iou(prediction, relevant_intervals[index]), index)
                for index in remaining
            ]
            best_iou, best_index = max(overlaps, default=(0.0, -1))
            if best_index >= 0 and best_iou >= iou_threshold:
                matched += 1
                matched_ious.append(best_iou)
                remaining.remove(best_index)
        results[str(k)] = {
            "precision_at_k": matched / k,
            "recall_at_k": matched / len(relevant_intervals) if relevant_intervals else None,
            "matched": matched,
            "predictions_considered": len(selected),
            "annotations": len(relevant_intervals),
            "mean_matched_iou": sum(matched_ious) / len(matched_ious) if matched_ious else None,
        }
    return {
        "iou_threshold": iou_threshold,
        "matching": "ranked greedy one-to-one",
        "at_k": results,
    }

