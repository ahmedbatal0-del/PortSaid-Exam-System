from pathlib import Path
import csv
import tempfile
import unittest
import json
import sys
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

try:
    from . import field_stratified_report as report_module
    from .field_stratified_report import build_report
    from .validate_field_manifest import FIELDS
except ImportError:
    import field_stratified_report as report_module
    from field_stratified_report import build_report
    from validate_field_manifest import FIELDS


def manifest_row(sheet, group, scanner="SCN-01"):
    return {
        "sheet_id": sheet, "group_split_key": group,
        "template_id": "PSU-OMR-A4", "template_version": "1",
        "scanner_code": scanner, "scanner_model": "Model-X",
        "dpi": "300", "color_mode": "grayscale", "file_format": "PNG",
        "compression": "lossless", "pen_category": "blue_ballpoint",
        "mark_condition": "clear_mark", "paper_condition": "clean",
        "orientation_condition": "normal", "dataset_type": "FIELD",
        "split": "CALIBRATION",
    }


def question_row(sheet, question, exact="true", dataset="FIELD"):
    return {
        "dataset_type": dataset, "sheet_id": sheet, "question_no": str(question),
        "reference_status": "ANSWER", "reference_answer": "A",
        "reference_marked_options": "A", "option_labels": "A;B;C;D",
        "predicted_status": "ANSWER", "predicted_answer": "A",
        "predicted_marked_options": "A", "exact_match": exact,
        "confidence_heuristic": "0.91",
    }


def write_csv(path, rows, fields):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


class FieldStratifiedReportTests(unittest.TestCase):
    def test_report_stratifies_by_scanner_and_bootstraps_clusters(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / "manifest.csv"
            questions = root / "questions.csv"
            write_csv(manifest, [
                manifest_row("FIELD-001", "GROUP-001", "SCN-01"),
                manifest_row("FIELD-002", "GROUP-002", "SCN-02"),
            ], FIELDS)
            fields = list(question_row("FIELD-001", 1))
            write_csv(questions, [
                question_row("FIELD-001", 1, "true"),
                question_row("FIELD-001", 2, "false"),
                question_row("FIELD-002", 1, "true"),
                question_row("FIELD-002", 2, "true"),
            ], fields)
            report = build_report(questions, manifest, root / "out", 200, 17)
            self.assertEqual(report["report_type"], "FIELD_ONLY_STRATIFIED_VALIDATION")
            self.assertEqual(report["overall_descriptive_only"]["question_count"], 4)
            self.assertEqual(report["overall_descriptive_only"]["question_exact_matches"], 3)
            self.assertEqual(report["overall_descriptive_only"]["question_exact_match_cluster_ci_95"]["cluster_count"], 2)
            self.assertIn("CALIBRATION", report["by_split"])
            self.assertIn("split", report["stratified_by"])
            self.assertIn("SCN-01", report["stratified_by"]["scanner_code"])
            self.assertTrue((root / "out" / "field_stratified_summary.json").exists())
            self.assertTrue((root / "out" / "field_stratified_summary.csv").exists())

    def test_review_reference_is_excluded_from_option_confusion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / "manifest.csv"
            questions = root / "questions.csv"
            write_csv(manifest, [manifest_row("FIELD-001", "GROUP-001")], FIELDS)
            row = question_row("FIELD-001", 1, "not_scored")
            row.update({
                "reference_status": "REVIEW",
                "reference_answer": "",
                "reference_marked_options": "",
                "predicted_status": "REVIEW",
                "predicted_answer": "",
                "predicted_marked_options": "",
            })
            write_csv(questions, [row], list(row))
            report = build_report(questions, manifest, root / "out", 100, 1)
            confusion = report["overall_descriptive_only"]["option_confusion"]
            self.assertEqual(confusion, {"tp": 0, "fp": 0, "fn": 0, "tn": 0})
            self.assertEqual(report["overall_descriptive_only"]["review_reference_count"], 1)

    def test_cli_prints_existing_overall_descriptive_key(self):
        expected = {
            "report_type": "FIELD_ONLY_STRATIFIED_VALIDATION",
            "overall_descriptive_only": {"question_count": 0},
            "by_split": {"CALIBRATION": {
                "question_count": 0, "question_exact_match_rate": None
            }},
        }
        argv = [
            "field_stratified_report.py", "--questions", "questions.csv",
            "--manifest", "manifest.csv", "--out", "out",
            "--bootstrap-repetitions", "100",
        ]
        output = StringIO()
        with patch.object(sys, "argv", argv), \
             patch.object(report_module, "build_report", return_value=expected), \
             redirect_stdout(output):
            self.assertEqual(report_module.main(), 0)
        rendered = json.loads(output.getvalue())
        self.assertEqual(rendered["overall_descriptive_only"], {"question_count": 0})
        self.assertIn("CALIBRATION", rendered["by_split"])

    def test_rejects_synthetic_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / "manifest.csv"
            questions = root / "questions.csv"
            write_csv(manifest, [manifest_row("FIELD-001", "GROUP-001")], FIELDS)
            row = question_row("FIELD-001", 1, dataset="SYNTHETIC")
            write_csv(questions, [row], list(row))
            with self.assertRaisesRegex(ValueError, "FIELD rows only"):
                build_report(questions, manifest, root / "out", 100, 1)

    def test_rejects_question_missing_manifest_sheet(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / "manifest.csv"
            questions = root / "questions.csv"
            write_csv(manifest, [manifest_row("FIELD-001", "GROUP-001")], FIELDS)
            row = question_row("FIELD-999", 1)
            write_csv(questions, [row], list(row))
            with self.assertRaisesRegex(ValueError, "missing from manifest"):
                build_report(questions, manifest, root / "out", 100, 1)


if __name__ == "__main__":
    unittest.main()
