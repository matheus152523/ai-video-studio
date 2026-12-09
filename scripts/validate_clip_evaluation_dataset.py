#!/usr/bin/env python3
"""Validate a local clip evaluation dataset without extra packages."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "api"))
from app.clip_evaluation import validate_dataset


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    args = parser.parse_args()
    try:
        data = json.loads(args.dataset.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(f"invalid JSON input: {exc}", file=sys.stderr)
        return 2
    errors = validate_dataset(data)
    if errors:
        print("Dataset invalid:")
        print("\n".join(f"- {error}" for error in errors))
        return 1
    print(f"Dataset valid: schema v1, {len(data['sources'])} sources, {len(data['cases'])} cases")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
