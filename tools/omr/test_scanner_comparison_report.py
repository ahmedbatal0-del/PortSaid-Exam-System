import tempfile
import unittest
from pathlib import Path

try:
    from .scanner_comparison_report import build_report, render_markdown
except ImportError:
    from scanner_comparison_report import build_report, render_markdown


def benchmark():
    return {
        "report_type": "FIELD_SCANNER_OPERATIONAL_BENCHMARK",
        "overall_descriptive_only": {"sheet_count": 99},
        "template_scopes": [{"template_id": "PSU-OMR-A4", "template_version": "1"}],
        "by_split": {"CALIBRATION": {"sheet_count": 2}, "TEST": {"sheet_count": 3}},
        "by_scanner_and_conditions": {"one": {}, "two": {}},
        "condition_dimensions": ["dpi", "pen_category", "split"],
        "by_scanner_and_split": {
            "SCN-A | Model A | CALIBRATION": {
                "manifest_sheet_count": 2, "metrics_sheet_count": 2,
                "missing_metrics_sheet_count": 0, "registration_attempt_count": 2,
                "registration_success_rate": None,
                "question_validation": {
                    "question_count": 40, "scored_question_count": 40,
                    "exact_match_rate": 0.975, "silent_misread_count": 1,
                    "silent_misread_rate": 0.025, "review_or_nonanswer_rate": 0.05,
                },
                "processing_ms": {"p95_nearest_rank": 500},
            },
            "SCN-A | Model A | TEST": {
                "manifest_sheet_count": 3, "metrics_sheet_count": 2,
                "missing_metrics_sheet_count": 1, "registration_attempt_count": 2,
                "registration_success_rate": 0.5,
                "question_validation": {
                    "question_count": 20, "scored_question_count": 18,
                    "exact_match_rate": 0.9, "silent_misread_count": 2,
                    "silent_misread_rate": 0.1, "review_or_nonanswer_rate": 0.2,
                },
                "processing_ms": {"p95_nearest_rank": 800},
            },
        },
    }


class ScannerComparisonReportTests(unittest.TestCase):
    def test_combines_split_outputs_and_preserves_missing_denominator(self):
        report = build_report(benchmark())
        self.assertEqual(report["dataset_type"], "FIELD")
        self.assertEqual(report["evidence_status"], "FIELD_EVIDENCE_PRESENT")
        self.assertEqual(report["coverage"]["manifest_sheet_count"], 5)
        self.assertEqual(report["coverage"]["metrics_sheet_count"], 4)
        self.assertEqual(report["coverage"]["missing_metrics_sheet_count"], 1)
        test_row = next(row for row in report["scanner_comparison"] if row["split"] == "TEST")
        self.assertEqual(test_row["missing_metrics_sheet_count"], 1)
        self.assertEqual(test_row["silent_misread_count"], 2)
        self.assertNotIn("overall_descriptive_only", report)
        markdown = render_markdown(report)
        self.assertIn("CALIBRATION", markdown)
        self.assertIn("TEST", markdown)
        self.assertIn("غير متاح", markdown)

    def test_rejects_synthetic_benchmark(self):
        data = benchmark()
        data["report_type"] = "SYNTHETIC_SCANNER_BENCHMARK"
        with self.assertRaisesRegex(ValueError, "FIELD scanner"):
            build_report(data)

    def test_rejects_synthetic_or_wrong_readiness_scope(self):
        readiness = {
            "report_type": "FIELD_SCANNER_CRITERIA_ASSESSMENT",
            "dataset_type": "SYNTHETIC",
            "test_split_only": True,
        }
        with self.assertRaisesRegex(ValueError, "FIELD/TEST-only"):
            build_report(benchmark(), readiness=readiness)

    def test_rejects_bad_stratified_report_type(self):
        with self.assertRaisesRegex(ValueError, "FIELD_ONLY_STRATIFIED_VALIDATION"):
            build_report(benchmark(), stratified={"report_type": "SYNTHETIC"})

    def test_empty_field_evidence_is_explicit(self):
        data = benchmark()
        data["by_scanner_and_split"] = {}
        data["by_scanner_and_conditions"] = {}
        report = build_report(data)
        self.assertEqual(report["evidence_status"], "NO_FIELD_EVIDENCE")
        self.assertEqual(report["coverage"]["manifest_sheet_count"], 0)


if __name__ == "__main__":
    unittest.main()
