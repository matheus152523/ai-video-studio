#!/usr/bin/env python3
"""Local terminal helper for candidate grades; never reads media or calls models."""
import argparse
import csv
import json
from pathlib import Path

GRADES = {
    "en": {0: "not useful", 1: "weak", 2: "good", 3: "strong"},
    "pt": {0: "não útil", 1: "fraco", 2: "bom", 3: "forte"},
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    annotate = sub.add_parser("annotate", help="rate candidates interactively")
    annotate.add_argument("dataset", type=Path)
    annotate.add_argument("--annotator-id", required=True, help="Use a pseudonymous local ID")
    annotate.add_argument("--language", choices=GRADES, default="pt")
    annotate.add_argument("--output", type=Path, required=True)
    export = sub.add_parser("export", help="export existing annotations")
    export.add_argument("dataset", type=Path)
    export.add_argument("--format", choices=("json", "csv"), required=True)
    export.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    data = json.loads(args.dataset.read_text(encoding="utf-8"))
    if args.command == "annotate":
        labels = GRADES[args.language]
        for case in data.get("cases", []):
            ratings = {}
            rationales = {}
            for candidate in sorted(case.get("candidates", []), key=lambda item: (item.get("rank", 10**9), item["id"])):
                print(f"\nCase {case['case_id']} / candidate {candidate['id']} rank {candidate.get('rank')}: "
                      f"{candidate['start_seconds']:.2f}-{candidate['end_seconds']:.2f}s")
                print(" / ".join(f"{grade}={label}" for grade, label in labels.items()))
                value = input("Grade (Enter to skip): ").strip()
                if value:
                    grade = int(value)
                    if grade not in labels:
                        raise ValueError("grade must be 0, 1, 2, or 3")
                    ratings[candidate["id"]] = grade
                    rationale = input("Rationale (optional, no private quotes): ").strip()
                    if rationale:
                        rationales[candidate["id"]] = rationale
            proposed_references = []
            while input("Add a proposed reference interval for this case? [y/N]: ").strip().lower() == "y":
                start = float(input("Start in player_presentation_seconds: "))
                end = float(input("End in player_presentation_seconds: "))
                proposed_references.append({
                    "id": f"{case['case_id']}-{args.annotator_id}-ref-{len(proposed_references) + 1}",
                    "start_seconds": start, "end_seconds": end,
                    "category": input("Editorial category (optional): ").strip(),
                    "rationale": input("Short rationale (no private quotes): ").strip(),
                })
            if ratings or proposed_references:
                annotation = {
                    "annotator_id": args.annotator_id, "language": args.language,
                    "candidate_ratings": ratings
                }
                if rationales:
                    annotation["rationales"] = rationales
                if proposed_references:
                    annotation["proposed_references"] = proposed_references
                case.setdefault("annotations", []).append(annotation)
        args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    else:
        rows = []
        for case in data.get("cases", []):
            for annotation in case.get("annotations", []):
                for candidate_id, grade in annotation.get("candidate_ratings", {}).items():
                    rows.append({"case_id": case.get("case_id"), "source_id": case.get("source_id"),
                                 "annotator_id": annotation.get("annotator_id"), "candidate_id": candidate_id,
                                 "relevance_grade": grade})
        if args.format == "json":
            args.output.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        else:
            with args.output.open("w", newline="", encoding="utf-8-sig") as handle:
                writer = csv.DictWriter(handle, fieldnames=["case_id", "source_id", "annotator_id", "candidate_id", "relevance_grade"])
                writer.writeheader()
                writer.writerows(rows)
    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
