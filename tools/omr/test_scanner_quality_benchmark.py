from pathlib import Path
import csv
import tempfile
import unittest

try:
    from .scanner_quality_benchmark import METRIC_FIELDS, build_benchmark
    from .validate_field_manifest import FIELDS
except ImportError:
    from scanner_quality_benchmark import METRIC_FIELDS, build_benchmark
    from validate_field_manifest import FIELDS


def manifest_row(sheet, group, scanner="SCN-01", model="Scanner-X", split="CALIBRATION"):
    return {
        "sheet_id": sheet, "group_split_key": group,
        "template_id": "PSU-OMR-A4", "template_version": "1",
        "scanner_code": scanner, "scanner_model": model,
        "dpi": "300", "color_mode": "grayscale", "file_format": "PNG",
        "compression": "lossless", "pen_category": "blue_ballpoint",
        "mark_condition": "clear_mark", "paper_condition": "clean",
        "orientation_condition": "normal", "dataset_type": "FIELD",
        "split": split,
    }


def metric_row(sheet, status="RECEIVED", registration="SUCCESS", reason=""):
    return {
        "sheet_id": sheet, "capture_status": status,
        "registration_status": registration,
        "registration_failure_reason": reason,
        "processing_ms": "450", "output_image_width": "2480",
        "output_image_height": "3508", "detected_fiducials": "4",
    }


def question_row(sheet, q=1, exact="true"):
    return {
        "dataset_type": "FIELD", "sheet_id": sheet, "question_no": str(q),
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


class ScannerQualityBenchmarkTests(unittest.TestCase):
    def test_benchmark_groups_by_scanner_and_reports_operational_metrics(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, metrics, questions = (
                root / "manifest.csv", root / "metrics.csv", root / "questions.csv"
            )
            write_csv(manifest, [
                manifest_row("FIELD-001", "GROUP-001", "SCN-01", "Scanner-X"),
                manifest_row("FIELD-002", "GROUP-002", "SCN-02", "Scanner-Y", "TEST"),
            ], FIELDS)
            write_csv(metrics, [
                metric_row("FIELD-001"),
                metric_row("FIELD-002", "REJECTED", "FAILED", "fiducial_not_found"),
            ], METRIC_FIELDS)
            qrows = [question_row("FIELD-001"), question_row("FIELD-002", exact="false")]
            write_csv(questions, qrows, list(qrows[0]))
            report = build_benchmark(manifest, metrics, questions, root / "out")
            self.assertEqual(report["report_type"], "FIELD_SCANNER_OPERATIONAL_BENCHMARK")
            self.assertEqual(len(report["by_scanner"]), 2)
            self.assertEqual(len(report["by_scanner_and_conditions"]), 2)
            self.assertEqual(set(report["by_scanner_and_split"]), {
                "SCN-01 | Scanner-X | CALIBRATION", "SCN-02 | Scanner-Y | TEST",
            })
            self.assertEqual(set(report["by_split"]), {"CALIBRATION", "TEST"})
            self.assertIn("overall_descriptive_only", report)
            self.assertNotIn("overall", report)
            self.assertEqual(report["condition_dimensions"], [
                "scanner_code", "scanner_model", "dpi", "color_mode", "file_format",
                "compression", "pen_category", "mark_condition", "paper_condition",
                "orientation_condition", "template_id", "template_version", "split",
            ])
            first = report["by_scanner"]["SCN-01 | Scanner-X"]
            self.assertEqual(first["registration_success_rate"], 1.0)
            self.assertEqual(first["question_validation"]["exact_match_rate"], 1.0)
            second = report["by_scanner"]["SCN-02 | Scanner-Y"]
            self.assertEqual(second["registration_failure_reasons"]["fiducial_not_found"], 1)
            self.assertEqual(second["question_validation"]["silent_misread_count"], 1)
            self.assertEqual(report["template_scopes"], [
                {"template_id": "PSU-OMR-A4", "template_version": "1"}
            ])
            self.assertEqual(
                report["manifest_strata_by_scanner_and_split"]
                ["SCN-02 | Scanner-Y | TEST"]["dpi"]["300"], 1
            )
            self.assertTrue((root / "out" / "scanner_quality_benchmark.json").exists())
            self.assertTrue((root / "out" / "scanner_quality_benchmark.csv").exists())
            split_csv = root / "out" / "scanner_split_benchmark.csv"
            self.assertTrue(split_csv.exists())
            with split_csv.open("r", encoding="utf-8-sig", newline="") as stream:
                split_rows = list(csv.DictReader(stream))
            self.assertEqual({row["split"] for row in split_rows}, {"CALIBRATION", "TEST"})
            condition_csv = root / "out" / "scanner_condition_benchmark.csv"
            self.assertTrue(condition_csv.exists())
            with condition_csv.open("r", encoding="utf-8-sig", newline="") as stream:
                condition_rows = list(csv.DictReader(stream))
            self.assertEqual(len(condition_rows), 2)
            self.assertEqual({row["pen_category"] for row in condition_rows},
                             {"blue_ballpoint"})

    def test_manifest_denominator_includes_sheets_missing_metrics(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, metrics, questions = (
                root / "manifest.csv", root / "metrics.csv", root / "questions.csv"
            )
            write_csv(manifest, [
                manifest_row("FIELD-001", "GROUP-001", split="TEST"),
                manifest_row("FIELD-002", "GROUP-002", split="TEST"),
            ], FIELDS)
            write_csv(metrics, [metric_row("FIELD-001")], METRIC_FIELDS)
            qrows = [question_row("FIELD-001"), question_row("FIELD-002")]
            write_csv(questions, qrows, list(qrows[0]))
            report = build_benchmark(manifest, metrics, questions, root / "out")
            summary = report["by_scanner_and_split"]["SCN-01 | Scanner-X | TEST"]
            self.assertEqual(summary["manifest_sheet_count"], 2)
            self.assertEqual(summary["metrics_sheet_count"], 1)
            self.assertEqual(summary["missing_metrics_sheet_count"], 1)

    def test_rejects_failed_registration_without_reason(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, metrics, questions = (
                root / "manifest.csv", root / "metrics.csv", root / "questions.csv"
            )
            write_csv(manifest, [manifest_row("FIELD-001", "GROUP-001")], FIELDS)
            write_csv(metrics, [metric_row("FIELD-001", registration="FAILED")], METRIC_FIELDS)
            q = [question_row("FIELD-001")]
            write_csv(questions, q, list(q[0]))
            with self.assertRaisesRegex(ValueError, "requires reason"):
                build_benchmark(manifest, metrics, questions, root / "out")

    def test_rejects_unexpected_identity_columns(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, metrics, questions = (
                root / "manifest.csv", root / "metrics.csv", root / "questions.csv"
            )
            write_csv(manifest, [manifest_row("FIELD-001", "GROUP-001")], FIELDS)
            write_csv(metrics, [metric_row("FIELD-001")],
                      list(METRIC_FIELDS) + ["student_name"])
            q = [question_row("FIELD-001")]
            write_csv(questions, q, list(q[0]))
            with self.assertRaisesRegex(ValueError, "unexpected columns"):
                build_benchmark(manifest, metrics, questions, root / "out")


if __name__ == "__main__":
    unittest.main()
