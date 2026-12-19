import csv
import json
import tempfile
import unittest
from pathlib import Path

from synthetic_fixtures import generate
from threshold_sweep import sweep


class ThresholdSweepTests(unittest.TestCase):
    def test_sweep_reports_metrics_without_changing_production_defaults(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            image, layout, reference = generate(root)
            report = sweep(image, layout, reference, [160, 190, 200])
            self.assertTrue(report["diagnostic_only"])
            self.assertFalse(report["production_threshold_changed"])
            self.assertEqual(report["dataset_type"], "SYNTHETIC")
            by_threshold = {row["dark_pixel_threshold"]: row for row in report["thresholds"]}
            self.assertAlmostEqual(by_threshold[160]["question_exact_match_rate"], 5 / 6, places=5)
            self.assertGreaterEqual(by_threshold[200]["question_exact_match_rate"],
                                    by_threshold[160]["question_exact_match_rate"])
            self.assertEqual(len(report["thresholds"]), 3)

    def test_rejects_mixed_dataset_reference(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            image, layout, reference = generate(root)
            with reference.open("a", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=[
                    "sheet_id", "question_no", "reference_status", "reference_answer",
                    "reference_marked_options", "option_labels", "dataset_type", "split"
                ])
                writer.writerow({
                    "sheet_id": "FIELD-001", "question_no": "1",
                    "reference_status": "ANSWER", "reference_answer": "A",
                    "reference_marked_options": "A", "option_labels": "A;B;C;D",
                    "dataset_type": "FIELD", "split": "TEST"
                })
            with self.assertRaisesRegex(ValueError, "exactly one dataset_type"):
                sweep(image, layout, reference, [160])


if __name__ == "__main__":
    unittest.main()
