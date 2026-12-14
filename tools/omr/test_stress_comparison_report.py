from pathlib import Path
import tempfile
import unittest

try:
    from .paper_artifact_stress import generate
    from .stress_comparison_report import summarize
except ImportError:
    from paper_artifact_stress import generate
    from stress_comparison_report import summarize


class StressComparisonReportTests(unittest.TestCase):
    def test_report_separates_mark_detection_from_blank_false_positives(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            generate(root / "fixture")
            report = summarize(
                root / "fixture" / "paper_artifact_stress.csv",
                root / "report",
            )
            self.assertEqual(report["report_type"], "SYNTHETIC_DIAGNOSTIC_ONLY")
            self.assertFalse(report["comparator_is_production_threshold"])
            self.assertEqual(report["raw"]["mark_options"], 3)
            self.assertEqual(report["raw"]["blank_options"], 33)
            self.assertEqual(report["raw"]["true_positive"], 1)
            self.assertEqual(report["clahe"]["true_positive"], 3)
            self.assertEqual(report["raw"]["false_positive"], 4)
            self.assertEqual(report["clahe"]["false_positive"], 4)
            self.assertTrue((root / "report" / "stress_comparison_summary.json").exists())
            self.assertTrue((root / "report" / "stress_comparison_by_scenario.csv").exists())

    def test_rejects_invalid_reference_labels(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "bad.csv"
            source.write_text(
                "scenario,reference_type,raw_dark_ratio,clahe_dark_ratio\n"
                "x,UNKNOWN,0.1,0.2\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                summarize(source, root / "out")


if __name__ == "__main__":
    unittest.main()
