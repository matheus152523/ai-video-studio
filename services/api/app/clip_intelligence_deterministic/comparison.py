"""Reproducible comparison harness against ``context-ranker-v1`` (``app.local_ai``).

Measures structural boundary integrity, duration compliance, pairwise overlap,
runtime latency, memory footprint, and interval overlap metrics (Precision@K,
Recall@K, mean matched tIoU) without claiming unmeasured editorial quality.
"""

from __future__ import annotations

import time
import tracemalloc
from typing import Any, Callable, Sequence

from app.clip_evaluation import evaluate_intervals, temporal_iou
from app.local_ai import ENGINE_VERSION as BASELINE_ENGINE_VERSION

from .contracts import ENGINE_VERSION, RankerConfig, TemporalAlignmentContext
from .deduplicator import compute_shorter_overlap_ratio
from .pipeline import suggest_deterministic_candidates

EDITORIAL_DISCLAIMER = (
    "Structural and synthetic fixture metrics verify determinism, boundary integrity, "
    "and overlap constraints only; they do not represent human-validated editorial quality."
)


def _compute_structural_metrics(
    predictions: Sequence[dict[str, Any]],
    config: RankerConfig,
) -> dict[str, Any]:
    count = len(predictions)
    if count == 0:
        return {
            "clip_count": 0,
            "duration_compliance_rate": None,
            "clean_boundary_rate": None,
            "max_pairwise_tiou": 0.0,
            "max_pairwise_shorter_overlap": 0.0,
        }

    in_duration = 0
    clean_boundaries = 0
    has_boundary_flags = False

    for pred in predictions:
        dur = float(pred["end_seconds"]) - float(pred["start_seconds"])
        if config.min_duration_seconds - 1e-6 <= dur <= config.max_duration_seconds + 1e-6:
            in_duration += 1
        flags = pred.get("boundary_flags")
        if isinstance(flags, dict):
            has_boundary_flags = True
            if (
                flags.get("aligned_end_sentence", False)
                and not flags.get("starts_with_continuation", False)
                and not flags.get("ends_mid_thought", False)
            ):
                clean_boundaries += 1

    max_tiou = 0.0
    max_shorter = 0.0
    for i in range(count):
        for j in range(i + 1, count):
            left = {"start_seconds": predictions[i]["start_seconds"], "end_seconds": predictions[i]["end_seconds"]}
            right = {"start_seconds": predictions[j]["start_seconds"], "end_seconds": predictions[j]["end_seconds"]}
            max_tiou = max(max_tiou, temporal_iou(left, right))
            max_shorter = max(max_shorter, compute_shorter_overlap_ratio(left, right))

    return {
        "clip_count": count,
        "duration_compliance_rate": round(in_duration / count, 4),
        "clean_boundary_rate": round(clean_boundaries / count, 4) if has_boundary_flags else None,
        "max_pairwise_tiou": round(max_tiou, 4),
        "max_pairwise_shorter_overlap": round(max_shorter, 4),
    }


def compare_rankers_on_cases(
    cases: Sequence[dict[str, Any]],
    *,
    config: RankerConfig | None = None,
    alignment: TemporalAlignmentContext | None = None,
    baseline_fn: Callable[[list[dict[str, Any]]], list[dict[str, Any]]] | None = None,
    baseline_label: str = BASELINE_ENGINE_VERSION,
    k_values: tuple[int, ...] = (1, 3, 5),
    iou_threshold: float = 0.5,
) -> dict[str, Any]:
    """Compare ``deterministic-ranker-v1`` against ``context-ranker-v1`` on evaluation cases.

    Each case dict follows ``docs/ai/clip-intelligence-evaluation.md``:
    ``{"id": str, "segments": list[dict], "relevant_intervals": list[dict]}``.
    """
    cfg = config or RankerConfig()
    align = alignment or TemporalAlignmentContext()
    case_reports: list[dict[str, Any]] = []

    for case in cases:
        case_id = str(case.get("id", "unnamed-case"))
        segments = list(case.get("segments", []))
        relevant = list(case.get("relevant_intervals", []))

        tracemalloc.start()
        t0 = time.perf_counter()
        det_candidates, det_diag = suggest_deterministic_candidates(
            segments,
            config=cfg,
            alignment=align,
        )
        det_elapsed_ms = (time.perf_counter() - t0) * 1000.0
        _, det_peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        det_preds = [c.to_explainable_dict() for c in det_candidates]
        det_struct = _compute_structural_metrics(det_preds, cfg)
        det_eval = evaluate_intervals(
            det_preds,
            relevant,
            k_values=k_values,
            iou_threshold=iou_threshold,
        )

        entry: dict[str, Any] = {
            "case_id": case_id,
            "deterministic": {
                "engine_version": ENGINE_VERSION,
                "elapsed_ms": round(det_elapsed_ms, 3),
                "peak_memory_kb": round(det_peak_bytes / 1024.0, 2),
                "diagnostics": det_diag,
                "structural_metrics": det_struct,
                "interval_evaluation": det_eval,
                "predictions": det_preds,
            },
        }

        if baseline_fn is not None:
            tracemalloc.start()
            b_t0 = time.perf_counter()
            base_preds = list(baseline_fn(segments))
            base_elapsed_ms = (time.perf_counter() - b_t0) * 1000.0
            _, base_peak_bytes = tracemalloc.get_traced_memory()
            tracemalloc.stop()

            base_struct = _compute_structural_metrics(base_preds, cfg)
            base_eval = evaluate_intervals(
                base_preds,
                relevant,
                k_values=k_values,
                iou_threshold=iou_threshold,
            )
            entry["baseline"] = {
                "engine_version": baseline_label,
                "elapsed_ms": round(base_elapsed_ms, 3),
                "peak_memory_kb": round(base_peak_bytes / 1024.0, 2),
                "structural_metrics": base_struct,
                "interval_evaluation": base_eval,
                "predictions": base_preds,
            }

        case_reports.append(entry)

    return {
        "deterministic_engine": ENGINE_VERSION,
        "baseline_engine": baseline_label if baseline_fn is not None else None,
        "case_count": len(case_reports),
        "editorial_validation_disclaimer": EDITORIAL_DISCLAIMER,
        "cases": case_reports,
    }