import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("validate.py")


class ValidationCliTests(unittest.TestCase):
    def write_csv(self, path, header, rows):
        with path.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=header)
            writer.writeheader()
            writer.writerows(rows)

    def run_cli(self, reference_rows, prediction_rows):
        temp = tempfile.TemporaryDirectory()
        root = Path(temp.name)
        ref = root / "reference.csv"
        pred = root / "predictions.csv"
        out = root / "out"
        self.write_csv(ref, ["sheet_id", "question_no", "reference_status",
                             "reference_answer", "reference_marked_options", "option_labels",
                             "dataset_type", "split"], reference_rows)
        self.write_csv(pred, ["sheet_id", "question_no", "predicted_answer",
                              "status", "confidence", "marked_options"], prediction_rows)
        result = subprocess.run([sys.executable, str(SCRIPT), "--reference", str(ref),
                                 "--predictions", str(pred), "--out", str(out)],
                                capture_output=True, text=True)
        summary = json.loads((out / "summary.json").read_text()) if (out / "summary.json").exists() else None
        temp.cleanup()
        return result, summary

    def test_independent_human_reference_and_separate_dataset_groups(self):
        refs = [
            {"sheet_id":"S1","question_no":"1","reference_status":"ANSWER",
             "reference_answer":"A","reference_marked_options":"A","option_labels":"A;B;C;D","dataset_type":"SYNTHETIC","split":"TEST"},
            {"sheet_id":"F1","question_no":"1","reference_status":"BLANK",
             "reference_answer":"","reference_marked_options":"","option_labels":"A;B;C;D","dataset_type":"FIELD","split":"TEST"},
        ]
        preds = [
            {"sheet_id":"S1","question_no":"1","predicted_answer":"A","status":"ANSWER",
             "confidence":"0.8","marked_options":"A"},
            {"sheet_id":"F1","question_no":"1","predicted_answer":"","status":"BLANK",
             "confidence":"0","marked_options":""},
        ]
        result, summary = self.run_cli(refs, preds)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(set(summary["datasets"]), {"SYNTHETIC", "FIELD"})
        self.assertEqual(summary["datasets"]["SYNTHETIC"]["question_exact_match_rate"], 1.0)
        self.assertEqual(summary["datasets"]["FIELD"]["question_exact_match_rate"], 1.0)

    def test_missing_prediction_is_counted_not_silently_dropped(self):
        refs = [{"sheet_id":"S1","question_no":"1","reference_status":"ANSWER",
                 "reference_answer":"B","reference_marked_options":"B","option_labels":"A;B;C;D","dataset_type":"SYNTHETIC"}]
        result, summary = self.run_cli(refs, [])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(summary["datasets"]["SYNTHETIC"]["missing_predictions"], 1)
        self.assertEqual(summary["datasets"]["SYNTHETIC"]["question_exact_matches"], 0)

    def test_sheet_cannot_leak_across_splits(self):
        refs = [
            {"sheet_id":"S1","question_no":"1","reference_status":"ANSWER","reference_answer":"A",
             "reference_marked_options":"A","option_labels":"A;B;C;D","dataset_type":"SYNTHETIC","split":"CALIBRATION"},
            {"sheet_id":"S1","question_no":"2","reference_status":"ANSWER","reference_answer":"B",
             "reference_marked_options":"B","option_labels":"A;B;C;D","dataset_type":"SYNTHETIC","split":"TEST"},
        ]
        result, _ = self.run_cli(refs, [])
        self.assertEqual(result.returncode, 1)
        self.assertIn("multiple splits", result.stderr)

    def test_multiple_status_with_wrong_marked_options_is_not_exact_match(self):
        refs = [{"sheet_id":"S1","question_no":"1","reference_status":"MULTIPLE",
                 "reference_answer":"","reference_marked_options":"A;B",
                 "option_labels":"A;B;C;D","dataset_type":"SYNTHETIC"}]
        preds = [{"sheet_id":"S1","question_no":"1","predicted_answer":"","status":"MULTIPLE",
                  "confidence":"0","marked_options":"A;C"}]
        result, summary = self.run_cli(refs, preds)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(summary["datasets"]["SYNTHETIC"]["question_exact_matches"], 0)
        self.assertEqual(summary["datasets"]["SYNTHETIC"]["question_exact_match_rate"], 0.0)

    def test_review_reference_not_in_exact_match_denominator(self):
        refs = [{"sheet_id":"S1","question_no":"1","reference_status":"REVIEW",
                 "reference_answer":"","reference_marked_options":"","option_labels":"A;B;C;D","dataset_type":"SYNTHETIC"}]
        preds = [{"sheet_id":"S1","question_no":"1","predicted_answer":"","status":"REVIEW",
                  "confidence":"0.1","marked_options":""}]
        result, summary = self.run_cli(refs, preds)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNone(summary["datasets"]["SYNTHETIC"]["question_exact_match_rate"])


if __name__ == "__main__":
    unittest.main()
