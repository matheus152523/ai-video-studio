import unittest

from app.clip_evaluation import evaluate_intervals, temporal_iou


class ClipEvaluationTests(unittest.TestCase):
    def test_iou_uses_interval_overlap(self):
        self.assertAlmostEqual(
            temporal_iou(
                {"start_seconds": 0, "end_seconds": 10},
                {"start_seconds": 5, "end_seconds": 15},
            ),
            1 / 3,
        )

    def test_ranked_one_to_one_precision_and_recall(self):
        annotations = [
            {"start_seconds": 0, "end_seconds": 10},
            {"start_seconds": 20, "end_seconds": 30},
        ]
        predictions = [
            {"start_seconds": 1, "end_seconds": 9},
            {"start_seconds": 2, "end_seconds": 8},
            {"start_seconds": 21, "end_seconds": 29},
        ]
        score = evaluate_intervals(predictions, annotations, k_values=(1, 3))
        self.assertEqual(score["at_k"]["1"]["matched"], 1)
        self.assertEqual(score["at_k"]["3"]["matched"], 2)
        self.assertAlmostEqual(score["at_k"]["3"]["precision_at_k"], 2 / 3)
        self.assertEqual(score["at_k"]["3"]["recall_at_k"], 1.0)

    def test_empty_annotations_have_undefined_recall(self):
        score = evaluate_intervals([], [], k_values=(1,))
        self.assertIsNone(score["at_k"]["1"]["recall_at_k"])
        self.assertEqual(score["at_k"]["1"]["precision_at_k"], 0)

    def test_invalid_intervals_and_thresholds_are_rejected(self):
        with self.assertRaises(ValueError):
            temporal_iou({"start_seconds": 2, "end_seconds": 1}, {"start_seconds": 0, "end_seconds": 1})
        with self.assertRaises(ValueError):
            evaluate_intervals([], [], iou_threshold=0)


if __name__ == "__main__":
    unittest.main()

