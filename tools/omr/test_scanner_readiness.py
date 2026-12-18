import unittest

try:
    from .scanner_readiness import evaluate_readiness
except ImportError:
    from scanner_readiness import evaluate_readiness


class ScannerReadinessTests(unittest.TestCase):
    def setUp(self):
        self.policy = {
            "criteria_id": "UNIVERSITY-APPROVED-001",
            "approved_by": "Authorized Committee",
            "approval_reference": "Official decision reference",
            "approved_at": "2026-12-14",
            "template_id": "PSU-OMR-A4",
            "template_version": "1",
            "scanner_criteria": [{
                "scanner_code": "SCN-01",
                "scanner_model": "Scanner-X",
                "min_test_sheets": 20,
                "min_scored_questions": 400,
                "max_silent_misreads": 0,
                "min_sheets_per_stratum": 1,
                "required_strata": {"dpi": ["300"], "color_mode": ["grayscale"]},
                "min_registration_success_rate": 0.99,
                "max_review_or_nonanswer_rate": 0.10,
            }],
        }
        self.benchmark = {
            "template_scopes": [{"template_id": "PSU-OMR-A4", "template_version": "1"}],
            "manifest_strata_by_scanner_and_split": {
                "SCN-01 | Scanner-X | TEST": {
                    "dpi": {"300": 25},
                    "color_mode": {"grayscale": 25},
                }
            },
            "by_scanner_and_split": {
                "SCN-01 | Scanner-X | TEST": {
                    "sheet_count": 25,
                    "manifest_sheet_count": 25,
                    "metrics_sheet_count": 25,
                    "missing_metrics_sheet_count": 0,
                    "registration_attempt_count": 25,
                    "registration_success_rate": 1.0,
                    "processing_ms": {"count": 25},
                    "question_validation": {
                        "scored_question_count": 500,
                        "silent_misread_count": 0,
                        "review_or_nonanswer_rate": 0.05,
                    },
                }
            },
        }

    def test_meets_explicit_approved_criteria_but_does_not_authorize_production(self):
        result = evaluate_readiness(self.benchmark, self.policy)
        self.assertEqual(result["overall_status"], "TECHNICALLY_ELIGIBLE_FOR_REVIEW")
        self.assertEqual(result["authorization"], "NOT_GRANTED")

    def test_missing_criteria_returns_not_assessed(self):
        result = evaluate_readiness(self.benchmark, None)
        self.assertEqual(result["overall_status"], "NOT_ASSESSED")
        self.assertEqual(result["authorization"], "NOT_GRANTED")

    def test_missing_required_stratum_returns_insufficient_evidence(self):
        self.benchmark["manifest_strata_by_scanner_and_split"][
            "SCN-01 | Scanner-X | TEST"
        ]["color_mode"] = {}
        result = evaluate_readiness(self.benchmark, self.policy)
        self.assertEqual(result["overall_status"], "INSUFFICIENT_EVIDENCE")

    def test_sample_below_minimum_returns_insufficient_evidence(self):
        metrics = self.benchmark["by_scanner_and_split"]["SCN-01 | Scanner-X | TEST"]
        metrics["manifest_sheet_count"] = 10
        metrics["sheet_count"] = 10
        metrics["metrics_sheet_count"] = 10
        metrics["registration_attempt_count"] = 10
        result = evaluate_readiness(self.benchmark, self.policy)
        self.assertEqual(result["overall_status"], "INSUFFICIENT_EVIDENCE")

    def test_silent_misread_fails_zero_tolerance_policy(self):
        self.benchmark["by_scanner_and_split"]["SCN-01 | Scanner-X | TEST"][
            "question_validation"]["silent_misread_count"] = 1
        result = evaluate_readiness(self.benchmark, self.policy)
        self.assertEqual(result["scanner_results"][0]["status"],
                         "NOT_READY")

    def test_missing_test_data_fails_closed(self):
        self.benchmark["by_scanner_and_split"] = {}
        result = evaluate_readiness(self.benchmark, self.policy)
        self.assertEqual(result["scanner_results"][0]["status"],
                         "INSUFFICIENT_EVIDENCE")
        self.assertEqual(result["overall_status"], "INSUFFICIENT_EVIDENCE")

    def test_missing_metrics_for_manifest_sheet_fails_closed(self):
        metrics = self.benchmark["by_scanner_and_split"]["SCN-01 | Scanner-X | TEST"]
        metrics["manifest_sheet_count"] = 25
        metrics["metrics_sheet_count"] = 24
        metrics["missing_metrics_sheet_count"] = 1
        result = evaluate_readiness(self.benchmark, self.policy)
        failed = {check["criterion"] for check in result["scanner_results"][0]["checks"]
                  if not check["passed"]}
        self.assertIn("all_manifest_sheets_have_metrics", failed)
        self.assertEqual(result["overall_status"], "INSUFFICIENT_EVIDENCE")

    def test_template_mismatch_returns_not_assessed(self):
        self.benchmark["template_scopes"][0]["template_version"] = "2"
        result = evaluate_readiness(self.benchmark, self.policy)
        self.assertEqual(result["overall_status"], "NOT_ASSESSED")

    def test_unapproved_or_incomplete_criteria_return_not_assessed(self):
        self.policy["approval_reference"] = ""
        result = evaluate_readiness(self.benchmark, self.policy)
        self.assertEqual(result["overall_status"], "NOT_ASSESSED")


if __name__ == "__main__":
    unittest.main()
