#!/usr/bin/env python3
"""Run the current Ollama-backed highlight ranker on local annotations.

The dataset contains transcript segments and human annotations, not media.
No media or transcript is uploaded: the ranker uses the locally installed
Ollama model configured by AI_VIDEO_STUDIO_OLLAMA_MODEL.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

API_ROOT = Path(__file__).resolve().parents[1] / "services" / "api"
sys.path.insert(0, str(API_ROOT))
MAX_DATASET_BYTES = 16 * 1024 * 1024
MAX_CASES = 1000

from app import clip_evaluation, local_ai  # noqa: E402


def evaluate_dataset(dataset: dict, model_name: str | None = None) -> dict:
    if not isinstance(dataset, dict) or dataset.get("schema_version") != 1 or not isinstance(dataset.get("cases"), list):
        raise ValueError("dataset must use schema_version 1 and contain cases")
    if len(dataset["cases"]) > MAX_CASES:
        raise ValueError(f"dataset may contain at most {MAX_CASES} cases")
    if model_name:
        os.environ["AI_VIDEO_STUDIO_OLLAMA_MODEL"] = model_name
    model = local_ai.resolve_model()
    rows = []
    for case in dataset["cases"]:
        if not isinstance(case, dict) or not isinstance(case.get("segments"), list):
            raise ValueError("each case must include transcript segments")
        if len(case["segments"]) > local_ai.MAX_SEGMENTS:
            raise ValueError("a case contains too many transcript segments")
        source_license = case.get("source_license")
        if not isinstance(source_license, str) or not source_license.strip() or len(source_license) > 500:
            raise ValueError("each case must document source authorization and license")
        annotations = case.get("relevant_intervals")
        if not isinstance(annotations, list) or len(annotations) > 1000:
            raise ValueError("each case must include relevant_intervals, even when empty")
        suggestions = local_ai.suggest_highlights(case["segments"], model)
        intervals = [
            {"start_seconds": item["start_seconds"], "end_seconds": item["end_seconds"]}
            for item in suggestions
        ]
        rows.append({
            "case_id": str(case.get("id", "unnamed")),
            "predictions": suggestions,
            "metrics": clip_evaluation.evaluate_intervals(intervals, annotations),
        })
    return {
        "schema_version": 1,
        "baseline_algorithm": local_ai.ENGINE_VERSION,
        "model_name": model.name,
        "model_digest": model.digest,
        "dataset_id": dataset.get("dataset_id"),
        "cases": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path, help="UTF-8 JSON annotation dataset")
    parser.add_argument("--model", help="Expected name of the already-installed local Ollama model")
    parser.add_argument("--output", type=Path, help="Write report JSON to this local path")
    args = parser.parse_args()
    try:
        if args.dataset.stat().st_size > MAX_DATASET_BYTES:
            raise ValueError(f"dataset may not exceed {MAX_DATASET_BYTES} bytes")
        dataset = json.loads(args.dataset.read_text(encoding="utf-8"))
        report = evaluate_dataset(dataset, args.model)
    except (OSError, json.JSONDecodeError, ValueError, local_ai.LocalAIError) as error:
        parser.error(str(error))
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + os.linesep
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

