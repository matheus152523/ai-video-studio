#!/usr/bin/env python3
"""Evaluate precomputed candidates; never loads a model or accesses a network."""
import argparse
import csv
import hashlib
import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "api"))
from app.clip_evaluation import evaluate_case_by_system, nominal_agreement, validate_dataset

TOOL_VERSION = "1.0.0"


def run(dataset: dict, *, k_values=(1, 3, 5), iou_threshold=0.5) -> dict:
    errors = validate_dataset(dataset)
    if errors:
        raise ValueError("invalid dataset: " + "; ".join(errors))
    cases = []
    declared_system_ids = {system["system_id"] for system in dataset["systems"]}
    for case in dataset["cases"]:
        recorded_system_ids = {candidate["system_id"] for candidate in case["candidates"]}
        # Older datasets had no explicit coverage field. Keep evaluating systems
        # present in their candidates, and label the rest as unreported rather than
        # claiming that they ran and returned zero candidates.
        evaluated_system_ids = case.get("evaluated_system_ids", sorted(recorded_system_ids))
        unreported_system_ids = sorted(declared_system_ids - set(evaluated_system_ids))
        cases.append({
            "case_id": case["case_id"], "source_id": case["source_id"],
            "partition": next(s["partition"] for s in dataset["sources"] if s["source_id"] == case["source_id"]),
            "evaluated_system_ids": evaluated_system_ids,
            "unreported_system_ids": unreported_system_ids,
            "system_results": evaluate_case_by_system(
                case["candidates"], case["references"],
                evaluated_system_ids=evaluated_system_ids,
                k_values=k_values, iou_threshold=iou_threshold
            ),
            "agreement": nominal_agreement(case.get("annotations", [])),
        })
    return {"report_version": 2, "tool_version": TOOL_VERSION, "python_version": platform.python_version(),
            "dataset_id": dataset["dataset_id"], "dataset_schema_version": dataset["schema_version"],
            "systems": dataset["systems"], "parameters": {"k_values": list(k_values), "iou_threshold": iou_threshold,
            "matching": "ranked greedy one-to-one", "timebase": dataset["timebase"]},
            "cases": cases}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--k", type=int, nargs="+", default=[1, 3, 5])
    parser.add_argument("--iou-threshold", type=float, default=0.5)
    args = parser.parse_args()
    raw = args.dataset.read_bytes()
    try:
        dataset = json.loads(raw.decode("utf-8"))
        report = run(dataset, k_values=tuple(args.k), iou_threshold=args.iou_threshold)
    except (UnicodeError, json.JSONDecodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    report["dataset_sha256"] = hashlib.sha256(raw).hexdigest()
    report["generated_at_utc"] = datetime.now(timezone.utc).isoformat()
    report["dataset_protocol_version"] = dataset.get("protocol_version", "unspecified")
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if args.csv:
        with args.csv.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(["case_id", "source_id", "partition", "system_id", "evaluation_status", "candidate_count", "k", "precision_at_k", "recall_at_k", "ndcg_at_k", "mean_matched_iou", "start_mae_seconds", "end_mae_seconds"])
            for case in report["cases"]:
                for system_id, metrics in case["system_results"].items():
                    for k, values in metrics["at_k"].items():
                        bounds = values["boundary_errors"]
                        writer.writerow([case["case_id"], case["source_id"], case["partition"], system_id, "evaluated", metrics["candidate_count"], k, values["precision_at_k"], values["recall_at_k"], values["ndcg_at_k"], values["mean_matched_iou"], bounds["start_absolute_error_seconds"], bounds["end_absolute_error_seconds"]])
                for system_id in case["unreported_system_ids"]:
                    writer.writerow([case["case_id"], case["source_id"], case["partition"], system_id, "unreported", "", "", "", "", "", "", "", ""])
    print(f"Wrote report for {len(report['cases'])} cases; dataset sha256={report['dataset_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
