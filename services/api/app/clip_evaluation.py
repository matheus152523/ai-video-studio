"""Small, deterministic evaluation metrics for annotated clip intervals."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Any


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


def validate_dataset(dataset: dict[str, Any]) -> list[str]:
    """Validate evaluation dataset v1. Returns all human-readable errors."""
    errors: list[str] = []
    if not isinstance(dataset, dict):
        return ["dataset must be an object"]
    if dataset.get("schema_version") != 1:
        errors.append("schema_version must be 1")
    if not isinstance(dataset.get("dataset_id"), str) or not dataset["dataset_id"].strip():
        errors.append("dataset_id must be a non-empty string")
    if dataset.get("timebase") != "player_presentation_seconds":
        errors.append("timebase must be player_presentation_seconds")
    sources = dataset.get("sources")
    cases = dataset.get("cases")
    systems = dataset.get("systems")
    if not isinstance(sources, list) or not isinstance(cases, list) or not isinstance(systems, list):
        return errors + ["sources, systems, and cases must be arrays"]
    source_map: dict[str, dict] = {}
    groups: dict[str, str] = {}
    for i, source in enumerate(sources):
        if not isinstance(source, dict):
            errors.append(f"sources[{i}] must be an object")
            continue
        sid = source.get("source_id")
        if not isinstance(sid, str) or not sid or sid in source_map:
            errors.append(f"sources[{i}].source_id must be unique and non-empty")
            continue
        source_map[sid] = source
        for key in ("source_group_id", "partition", "license"):
            if not isinstance(source.get(key), str) or not source[key].strip():
                errors.append(f"sources[{i}].{key} must be a non-empty string")
        duration = source.get("duration_seconds")
        if not isinstance(duration, (int, float)) or isinstance(duration, bool) or not math.isfinite(duration) or duration <= 0:
            errors.append(f"sources[{i}].duration_seconds must be finite and positive")
        group = source.get("source_group_id")
        part = source.get("partition")
        if not isinstance(part, str) or part not in {"train", "validation", "test", "exploratory"}:
            errors.append(f"sources[{i}].partition is not a supported split")
        if isinstance(group, str) and isinstance(part, str):
            prior = groups.setdefault(group, part)
            if prior != part:
                errors.append(f"source_group_id {group!r} leaks across partitions")
    system_ids: set[str] = set()
    for i, system in enumerate(systems):
        if not isinstance(system, dict):
            errors.append(f"systems[{i}] must be an object")
            continue
        sid = system.get("system_id")
        if not isinstance(sid, str) or not sid or sid in system_ids:
            errors.append(f"systems[{i}].system_id must be unique and non-empty")
        else:
            system_ids.add(sid)
        for key in ("name", "version", "code_digest", "license"):
            if not isinstance(system.get(key), str) or not system[key].strip():
                errors.append(f"systems[{i}].{key} must be a non-empty string")
        if system.get("model_name") and not system.get("model_digest"):
            errors.append(f"systems[{i}].model_digest is required when model_name is set")
        if not isinstance(system.get("parameters", {}), dict):
            errors.append(f"systems[{i}].parameters must be an object")
    case_ids: set[str] = set()
    for i, case in enumerate(cases):
        prefix = f"cases[{i}]"
        if not isinstance(case, dict):
            errors.append(f"{prefix} must be an object")
            continue
        cid = case.get("case_id")
        if not isinstance(cid, str) or not cid or cid in case_ids:
            errors.append(f"{prefix}.case_id must be unique and non-empty")
        else:
            case_ids.add(cid)
        source_id = case.get("source_id")
        source = source_map.get(source_id) if isinstance(source_id, str) else None
        if source is None:
            errors.append(f"{prefix}.source_id does not reference a declared source")
        duration = source.get("duration_seconds") if source else None
        for list_name in ("candidates", "references"):
            records = case.get(list_name)
            if not isinstance(records, list):
                errors.append(f"{prefix}.{list_name} must be an array")
                continue
            seen: set[str] = set()
            ranks: set[tuple[str, int]] = set()
            for j, item in enumerate(records):
                where = f"{prefix}.{list_name}[{j}]"
                if not isinstance(item, dict):
                    errors.append(f"{where} must be an object")
                    continue
                iid = item.get("id")
                if not isinstance(iid, str) or not iid or iid in seen:
                    errors.append(f"{where}.id must be unique and non-empty")
                else:
                    seen.add(iid)
                for field in ("start_seconds", "end_seconds"):
                    value = item.get(field)
                    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
                        errors.append(f"{where}.{field} must be finite")
                start, end = item.get("start_seconds"), item.get("end_seconds")
                if isinstance(start, (int, float)) and isinstance(end, (int, float)):
                    if start < 0 or end <= start or (duration is not None and end > duration):
                        errors.append(f"{where} interval must be positive and within source duration")
                if list_name == "candidates":
                    system_id, rank = item.get("system_id"), item.get("rank")
                    if not isinstance(system_id, str) or system_id not in system_ids:
                        errors.append(f"{where}.system_id is undeclared")
                    if not isinstance(rank, int) or isinstance(rank, bool) or rank < 1:
                        errors.append(f"{where}.rank must be a positive integer")
                    elif (system_id, rank) in ranks:
                        errors.append(f"{where} has a duplicate system/rank")
                    else:
                        ranks.add((system_id, rank))
                grade = item.get("relevance_grade")
                if grade is not None and (not isinstance(grade, int) or isinstance(grade, bool) or grade not in range(4)):
                    errors.append(f"{where}.relevance_grade must be an integer from 0 to 3")
        annotations = case.get("annotations", [])
        if not isinstance(annotations, list):
            errors.append(f"{prefix}.annotations must be an array")
            continue
        annotator_ids: set[str] = set()
        for j, annotation in enumerate(annotations):
            if not isinstance(annotation, dict) or not isinstance(annotation.get("annotator_id"), str) or not annotation["annotator_id"].strip():
                errors.append(f"{prefix}.annotations[{j}] needs a non-empty annotator_id")
                continue
            annotator_key = annotation["annotator_id"].strip().casefold()
            if annotator_key in annotator_ids:
                errors.append(f"{prefix}.annotations[{j}] duplicates annotator_id in this case")
            else:
                annotator_ids.add(annotator_key)
            ratings = annotation.get("candidate_ratings", {})
            if not isinstance(ratings, dict):
                errors.append(f"{prefix}.annotations[{j}].candidate_ratings must be an object")
            elif any(not isinstance(g, int) or isinstance(g, bool) or g not in range(4) for g in ratings.values()):
                errors.append(f"{prefix}.annotations[{j}] ratings must be integers from 0 to 3")
            elif not {key for key in ratings} <= {
                item.get("id") for item in case.get("candidates", []) if isinstance(item, dict)
            }:
                errors.append(f"{prefix}.annotations[{j}] refers to an unknown candidate")
            rationales = annotation.get("rationales", {})
            candidate_ids = {item.get("id") for item in case.get("candidates", []) if isinstance(item, dict)}
            if not isinstance(rationales, dict) or not set(rationales) <= candidate_ids or any(
                not isinstance(value, str) for value in rationales.values()
            ):
                errors.append(f"{prefix}.annotations[{j}].rationales must map known candidates to strings")
            proposed = annotation.get("proposed_references", [])
            if not isinstance(proposed, list):
                errors.append(f"{prefix}.annotations[{j}].proposed_references must be an array")
            else:
                proposed_ids: set[str] = set()
                for r_index, ref in enumerate(proposed):
                    where = f"{prefix}.annotations[{j}].proposed_references[{r_index}]"
                    if not isinstance(ref, dict):
                        errors.append(f"{where} must be an object")
                        continue
                    ref_id = ref.get("id")
                    start, end = ref.get("start_seconds"), ref.get("end_seconds")
                    if not isinstance(ref_id, str) or not ref_id or ref_id in proposed_ids:
                        errors.append(f"{where}.id must be unique and non-empty")
                    else:
                        proposed_ids.add(ref_id)
                    if any(not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) for value in (start, end)):
                        errors.append(f"{where} bounds must be finite numbers")
                    elif start < 0 or end <= start or (duration is not None and end > duration):
                        errors.append(f"{where} interval must be positive and within source duration")
        if "evaluated_system_ids" in case:
            evaluated = case["evaluated_system_ids"]
            if (not isinstance(evaluated, list)
                    or any(not isinstance(system_id, str) or not system_id for system_id in evaluated)
                    or len(set(evaluated)) != len(evaluated)):
                errors.append(f"{prefix}.evaluated_system_ids must be a unique array of system IDs")
            else:
                unknown = set(evaluated) - system_ids
                if unknown:
                    errors.append(f"{prefix}.evaluated_system_ids contains undeclared systems")
                candidate_systems = {
                    item.get("system_id") for item in case.get("candidates", [])
                    if isinstance(item, dict) and isinstance(item.get("system_id"), str)
                }
                if not candidate_systems <= set(evaluated):
                    errors.append(f"{prefix}.evaluated_system_ids omits a system with recorded candidates")
    return errors


def evaluate_ranked_case(candidates: list[dict], references: list[dict], *, k_values=(1, 3, 5), iou_threshold=0.5) -> dict:
    """Evaluate one system's ranked proposals against adjudicated references.

    Legacy candidate lists without system_id remain supported. A mixed-system
    list is rejected so independent rankings cannot consume each other's slots.
    """
    declared_systems = [candidate.get("system_id") for candidate in candidates if "system_id" in candidate]
    if declared_systems and (
        len(declared_systems) != len(candidates)
        or any(not isinstance(system_id, str) or not system_id for system_id in declared_systems)
        or len(set(declared_systems)) > 1
    ):
        raise ValueError("evaluate_ranked_case accepts one system at a time")
    ordered = sorted(candidates, key=lambda c: (c.get("rank", 10**9), c["id"]))
    refs = sorted(references, key=lambda r: r["id"])
    result = evaluate_intervals(ordered, refs, k_values=tuple(k_values), iou_threshold=iou_threshold)
    at_k = result["at_k"]
    for k in k_values:
        selected = ordered[:k]
        remaining = set(range(len(refs)))
        matches = []
        dcg = 0.0
        for rank, candidate in enumerate(selected, 1):
            options = [(temporal_iou(candidate, refs[idx]), idx) for idx in remaining]
            overlap, idx = max(options, default=(0.0, -1))
            if idx >= 0 and overlap >= iou_threshold:
                remaining.remove(idx)
                matches.append((candidate, refs[idx], overlap))
        # A missing grade is unknown, not irrelevant. Full candidate-pool labels
        # are required so the ideal ranking cannot be distorted by unlabeled items.
        grades_complete = all(
            isinstance(candidate.get("relevance_grade"), int)
            and not isinstance(candidate.get("relevance_grade"), bool)
            and candidate["relevance_grade"] in range(4)
            for candidate in candidates
        )
        if grades_complete:
            for rank, candidate in enumerate(selected, 1):
                gain = 2 ** candidate["relevance_grade"] - 1
                dcg += gain / math.log2(rank + 1)
            ideal = sorted((c["relevance_grade"] for c in candidates), reverse=True)[:k]
            idcg = sum((2**grade - 1) / math.log2(rank + 1) for rank, grade in enumerate(ideal, 1))
            ndcg = dcg / idcg if idcg else None
        else:
            ndcg = None
        errors = [{
            "start_absolute_error_seconds": abs(c["start_seconds"] - r["start_seconds"]),
            "end_absolute_error_seconds": abs(c["end_seconds"] - r["end_seconds"]),
            "duration_absolute_error_seconds": abs((c["end_seconds"] - c["start_seconds"]) - (r["end_seconds"] - r["start_seconds"])),
        } for c, r, _ in matches]
        at_k[str(k)].update({
            "ndcg_at_k": ndcg,
            "boundary_errors": {
                key: (sum(row[key] for row in errors) / len(errors) if errors else None)
                for key in ("start_absolute_error_seconds", "end_absolute_error_seconds", "duration_absolute_error_seconds")
            },
            "false_positives": len(selected) - len(matches),
            "false_negatives": len(remaining),
        })
    return result


def evaluate_case_by_system(
    candidates: list[dict],
    references: list[dict],
    *,
    evaluated_system_ids: list[str] | None = None,
    k_values=(1, 3, 5),
    iou_threshold=0.5,
) -> dict[str, dict]:
    """Return independent metrics for each evaluated system, including empty output."""
    candidate_system_ids = {candidate["system_id"] for candidate in candidates}
    system_ids = sorted(candidate_system_ids | set(evaluated_system_ids or []))
    results = {}
    for system_id in system_ids:
        system_candidates = [candidate for candidate in candidates if candidate["system_id"] == system_id]
        results[system_id] = {
            "candidate_count": len(system_candidates),
            **evaluate_ranked_case(
                system_candidates,
                references,
                k_values=k_values,
                iou_threshold=iou_threshold,
            ),
        }
    return results


def nominal_agreement(annotations: list[dict]) -> dict:
    """Compute Krippendorff's alpha for exact nominal relevance grades."""
    units: dict[str, list[int]] = defaultdict(list)
    for annotation in annotations:
        for candidate_id, grade in annotation.get("candidate_ratings", {}).items():
            if isinstance(grade, int) and not isinstance(grade, bool) and grade in range(4):
                units[candidate_id].append(grade)
    units = {key: values for key, values in units.items() if len(values) >= 2}
    ratings_count = sum(len(values) for values in units.values())
    if not ratings_count:
        return {"metric": "krippendorff_alpha_nominal_exact_grade", "alpha": None, "units": len(units), "paired_ratings": 0}
    # Krippendorff's coincidence matrix weights each unit by 1/(n_u - 1).
    # Without this correction, units with more annotators contribute quadratically
    # and bias alpha when annotation counts differ between candidates.
    observed_disagreement = 0.0
    for values in units.values():
        unit_count = len(values)
        observed_disagreement += sum(a != b for a in values for b in values) / (unit_count - 1)
    observed = observed_disagreement / ratings_count
    counts = Counter(value for values in units.values() for value in values)
    total = sum(counts.values())
    expected = 1 - sum(count * (count - 1) for count in counts.values()) / (total * (total - 1)) if total > 1 else 0.0
    # Alpha is undefined when expected disagreement is zero, even if all ratings agree.
    alpha = 1 - observed / expected if expected else None
    raw_pairs = sum(1 for values in units.values() for i, a in enumerate(values) for b in values[i + 1:])
    raw_agreement = (sum(sum(a == b for i, a in enumerate(values) for b in values[i + 1:]) for values in units.values()) / raw_pairs) if raw_pairs else None
    return {"metric": "krippendorff_alpha_nominal_exact_grade", "alpha": alpha, "units": len(units), "paired_ratings": raw_pairs, "raw_agreement": raw_agreement}

