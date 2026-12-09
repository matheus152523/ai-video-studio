import copy
import json
import sys
import unittest
from pathlib import Path
import subprocess

from app.clip_evaluation import evaluate_ranked_case, nominal_agreement, validate_dataset


FIXTURE = Path(__file__).parent / "fixtures" / "clip_evaluation" / "synthetic-v1.json"
ROOT = Path(__file__).resolve().parents[3]


class EvaluationFoundationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dataset = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def test_synthetic_fixture_is_valid(self):
        self.assertEqual(validate_dataset(self.dataset), [])

    def test_rejects_source_group_leakage_and_out_of_bounds(self):
        data = copy.deepcopy(self.dataset)
        data["sources"].append({
            **data["sources"][0], "source_id": "source-copy", "partition": "train"
        })
        data["cases"].append({"case_id": "case-copy", "source_id": "source-copy", "candidates": [], "references": []})
        self.assertTrue(any("leaks across partitions" in error for error in validate_dataset(data)))
        data["sources"][1]["partition"] = "test"
        data["cases"][1]["candidates"] = [{
            "id": "too-long", "system_id": "baseline", "rank": 1,
            "start_seconds": 19, "end_seconds": 21
        }]
        self.assertTrue(any("within source duration" in error for error in validate_dataset(data)))

    def test_ranked_matching_is_one_to_one_and_boundary_metrics_are_reported(self):
        score = evaluate_ranked_case(
            [
                {"id": "p1", "rank": 1, "start_seconds": 0, "end_seconds": 10, "relevance_grade": 3},
                {"id": "p2", "rank": 2, "start_seconds": 1, "end_seconds": 9, "relevance_grade": 1},
            ],
            [{"id": "r1", "start_seconds": 0, "end_seconds": 10}],
            k_values=(2,),
        )["at_k"]["2"]
        self.assertEqual(score["matched"], 1)
        self.assertEqual(score["false_positives"], 1)
        self.assertEqual(score["false_negatives"], 0)
        self.assertAlmostEqual(score["boundary_errors"]["start_absolute_error_seconds"], 0)
        self.assertEqual(score["ndcg_at_k"], 1)

    def test_nominal_agreement_reports_alpha_and_raw_agreement(self):
        report = nominal_agreement([
            {"candidate_ratings": {"a": 3, "b": 0}},
            {"candidate_ratings": {"a": 3, "b": 1}},
        ])
        self.assertEqual(report["units"], 2)
        self.assertEqual(report["raw_agreement"], 0.5)
        self.assertIsNotNone(report["alpha"])

    def test_missing_pairwise_ratings_have_undefined_alpha(self):
        self.assertIsNone(nominal_agreement([{"candidate_ratings": {"a": 3}}])["alpha"])

    def test_alpha_undefined_when_expected_disagreement_is_zero(self):
        result = nominal_agreement([
            {"candidate_ratings": {"a": 3, "b": 3}},
            {"candidate_ratings": {"a": 3, "b": 3}},
        ])
        self.assertIsNone(result["alpha"])
        self.assertEqual(result["raw_agreement"], 1.0)

    def test_local_validator_and_report_cli(self):
        import tempfile

        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "report.json"
            csv_output = Path(temp) / "report.csv"
            validated = subprocess.run(
                [sys.executable, "scripts/validate_clip_evaluation_dataset.py", str(FIXTURE)],
                cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(validated.returncode, 0, validated.stderr + validated.stdout)
            evaluated = subprocess.run(
                [sys.executable, "scripts/evaluate_clip_dataset.py", str(FIXTURE),
                 "--output", str(output), "--csv", str(csv_output)],
                cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(evaluated.returncode, 0, evaluated.stderr + evaluated.stdout)
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(len(report["dataset_sha256"]), 64)
            self.assertTrue(report["cases"])
            self.assertTrue(csv_output.read_text(encoding="utf-8-sig").startswith("case_id,"))

    def test_annotation_cli_records_ratings_rationales_and_proposed_reference(self):
        import tempfile

        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "dataset.json"
            output = Path(temp) / "annotated.json"
            source.write_text(json.dumps(self.dataset), encoding="utf-8")
            answers = "3\nclear payoff\n1\nweak ending\ny\n2\n6\nreaction\nclear context\nn\n"
            result = subprocess.run(
                [sys.executable, "scripts/annotate_clip_dataset.py", "annotate", str(source),
                 "--annotator-id", "local-reviewer", "--language", "en", "--output", str(output)],
                cwd=ROOT, input=answers, text=True, capture_output=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            annotated = json.loads(output.read_text(encoding="utf-8"))
            annotation = annotated["cases"][0]["annotations"][-1]
            self.assertEqual(annotation["candidate_ratings"]["candidate-a"], 3)
            self.assertEqual(annotation["rationales"]["candidate-a"], "clear payoff")
            self.assertEqual(annotation["proposed_references"][0]["start_seconds"], 2.0)
            self.assertEqual(validate_dataset(annotated), [])


if __name__ == "__main__":
    unittest.main()
