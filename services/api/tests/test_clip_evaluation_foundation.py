import copy
import csv
import json
import tempfile
import sys
import unittest
from pathlib import Path
import subprocess

from app.clip_evaluation import evaluate_case_by_system, evaluate_ranked_case, nominal_agreement, validate_dataset


FIXTURE = Path(__file__).parent / "fixtures" / "clip_evaluation" / "synthetic-v1.json"
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))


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

    def test_nominal_alpha_uses_coincidence_weighting_for_unequal_annotator_counts(self):
        # Unit one has two ratings (A,A); unit two has three (A,B,B).
        # Krippendorff's coincidence weighting yields Do=.4, De=.6, alpha=1/3.
        result = nominal_agreement([
            {"candidate_ratings": {"unit-1": 1, "unit-2": 1}},
            {"candidate_ratings": {"unit-1": 1, "unit-2": 0}},
            {"candidate_ratings": {"unit-2": 0}},
        ])
        self.assertAlmostEqual(result["alpha"], 1 / 3)
        self.assertEqual(result["paired_ratings"], 4)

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
            csv_text = csv_output.read_text(encoding="utf-8-sig")
            self.assertTrue(csv_text.startswith("case_id,source_id,partition,system_id,"))
            self.assertIn(",baseline,", csv_text)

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

    def test_multi_system_evaluation_keeps_rankings_and_matching_independent(self):
        fixture = FIXTURE.parent / "synthetic-multi-system-v1.json"
        data = json.loads(fixture.read_text(encoding="utf-8"))
        self.assertEqual(validate_dataset(data), [])
        case = data["cases"][0]
        report = evaluate_case_by_system(case["candidates"], case["references"], k_values=(1,))
        self.assertEqual(set(report), {"system-a", "system-b"})
        self.assertEqual(report["system-a"]["at_k"]["1"]["matched"], 1)
        self.assertEqual(report["system-b"]["at_k"]["1"]["matched"], 1)
        with self.assertRaisesRegex(ValueError, "one system"):
            evaluate_ranked_case(case["candidates"], case["references"], k_values=(1,))

    def test_missing_adjudicated_grades_produce_null_ndcg_not_zero(self):
        fixture = FIXTURE.parent / "synthetic-ungraded-v1.json"
        data = json.loads(fixture.read_text(encoding="utf-8"))
        self.assertEqual(validate_dataset(data), [])
        case = data["cases"][0]
        score = evaluate_case_by_system(case["candidates"], case["references"], k_values=(1,))["system-a"]["at_k"]["1"]
        self.assertIsNone(score["ndcg_at_k"])
        self.assertEqual(score["precision_at_k"], 1.0)
        partially_graded = copy.deepcopy(data["cases"][0]["candidates"])
        partially_graded.append({
            "id": "candidate-b", "system_id": "system-a", "rank": 2,
            "start_seconds": 5, "end_seconds": 8, "relevance_grade": 2,
        })
        partial_score = evaluate_case_by_system(
            partially_graded, data["cases"][0]["references"], k_values=(1,)
        )["system-a"]["at_k"]["1"]
        self.assertIsNone(partial_score["ndcg_at_k"])
        report = self._run_report(data)
        system_result = report["cases"][0]["system_results"]["system-a"]["at_k"]["1"]
        self.assertIsNone(system_result["ndcg_at_k"])
        self.assertEqual(report["report_version"], 2)
        with tempfile.TemporaryDirectory() as temp:
            dataset_path = Path(temp) / "ungraded.json"
            report_path = Path(temp) / "report.json"
            csv_path = Path(temp) / "report.csv"
            dataset_path.write_text(json.dumps(data), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "scripts/evaluate_clip_dataset.py", str(dataset_path),
                 "--output", str(report_path), "--csv", str(csv_path), "--k", "1"],
                cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            cli_report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertIsNone(cli_report["cases"][0]["system_results"]["system-a"]["at_k"]["1"]["ndcg_at_k"])
            with csv_path.open(encoding="utf-8-sig", newline="") as handle:
                csv_row = next(csv.DictReader(handle))
            self.assertEqual(csv_row["system_id"], "system-a")
            self.assertEqual(csv_row["ndcg_at_k"], "")

    def test_duplicate_annotator_id_is_invalid_but_distinct_annotators_are_valid(self):
        invalid_path = FIXTURE.parent / "synthetic-duplicate-annotator-v1-invalid.json"
        invalid = json.loads(invalid_path.read_text(encoding="utf-8"))
        self.assertTrue(any("duplicates annotator_id" in error for error in validate_dataset(invalid)))
        valid = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(validate_dataset(valid), [])
        second_case = copy.deepcopy(valid["cases"][0])
        second_case["case_id"] = "case-with-same-reviewer"
        second_case["annotations"] = [{"annotator_id": "reviewer-a", "candidate_ratings": {"candidate-a": 2}}]
        valid["cases"].append(second_case)
        self.assertEqual(validate_dataset(valid), [])

    def test_legacy_single_system_without_system_id_keeps_metrics_shape(self):
        score = evaluate_ranked_case(
            [{"id": "legacy-1", "start_seconds": 1, "end_seconds": 4}],
            [{"id": "legacy-ref", "start_seconds": 1, "end_seconds": 4}],
            k_values=(1,),
        )
        self.assertEqual(score["at_k"]["1"]["matched"], 1)
        self.assertIsNone(score["at_k"]["1"]["ndcg_at_k"])

    def test_report_and_csv_keep_systems_distinct(self):
        fixture = FIXTURE.parent / "synthetic-multi-system-v1.json"
        with tempfile.TemporaryDirectory() as temp:
            output, csv_output = Path(temp) / "report.json", Path(temp) / "report.csv"
            result = subprocess.run(
                [sys.executable, "scripts/evaluate_clip_dataset.py", str(fixture),
                 "--output", str(output), "--csv", str(csv_output), "--k", "1"],
                cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            report = json.loads(output.read_text(encoding="utf-8"))
            system_results = report["cases"][0]["system_results"]
            self.assertEqual(set(system_results), {"system-a", "system-b"})
            self.assertEqual(system_results["system-a"]["at_k"]["1"]["matched"], 1)
            self.assertEqual(system_results["system-b"]["at_k"]["1"]["matched"], 1)
            rows = csv_output.read_text(encoding="utf-8-sig").splitlines()
            self.assertIn("system_id", rows[0])
            self.assertIn(",system-a,", rows[1])
            self.assertIn(",system-b,", rows[2])

    def test_zero_candidate_system_is_evaluated_and_legacy_coverage_is_unreported(self):
        fixture = FIXTURE.parent / "synthetic-zero-candidate-v1.json"
        data = json.loads(fixture.read_text(encoding="utf-8"))
        self.assertEqual(validate_dataset(data), [])
        report = self._run_report(data)
        case = report["cases"][0]
        self.assertEqual(case["evaluated_system_ids"], ["system-a", "system-b"])
        self.assertEqual(case["unreported_system_ids"], [])
        empty = case["system_results"]["system-b"]
        self.assertEqual(empty["candidate_count"], 0)
        self.assertEqual(empty["at_k"]["1"]["precision_at_k"], 0.0)
        self.assertEqual(empty["at_k"]["1"]["recall_at_k"], 0.0)

        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "dataset.json"
            output, csv_output = Path(temp) / "report.json", Path(temp) / "report.csv"
            source.write_text(json.dumps(data), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "scripts/evaluate_clip_dataset.py", str(source),
                 "--output", str(output), "--csv", str(csv_output), "--k", "1"],
                cwd=ROOT, text=True, capture_output=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            rows = list(csv.DictReader(csv_output.open(encoding="utf-8-sig", newline="")))
            empty_row = next(row for row in rows if row["system_id"] == "system-b")
            self.assertEqual(empty_row["evaluation_status"], "evaluated")
            self.assertEqual(empty_row["candidate_count"], "0")
            self.assertEqual(empty_row["precision_at_k"], "0.0")

            legacy = copy.deepcopy(data)
            legacy["cases"][0].pop("evaluated_system_ids")
            legacy_report = self._run_report(legacy)["cases"][0]
            self.assertEqual(legacy_report["unreported_system_ids"], ["system-b"])
            self.assertNotIn("system-b", legacy_report["system_results"])

    def test_evaluated_system_ids_are_validated_and_must_cover_candidates(self):
        data = json.loads((FIXTURE.parent / "synthetic-zero-candidate-v1.json").read_text(encoding="utf-8"))
        case = data["cases"][0]
        case["evaluated_system_ids"] = ["system-a", "system-a"]
        self.assertTrue(any("unique array" in error for error in validate_dataset(data)))
        case["evaluated_system_ids"] = ["unknown"]
        self.assertTrue(any("undeclared systems" in error for error in validate_dataset(data)))
        case["evaluated_system_ids"] = ["system-b"]
        self.assertTrue(any("omits a system" in error for error in validate_dataset(data)))

    @staticmethod
    def _run_report(dataset):
        from evaluate_clip_dataset import run
        return run(dataset, k_values=(1,))


if __name__ == "__main__":
    unittest.main()
