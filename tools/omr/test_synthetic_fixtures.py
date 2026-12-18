import tempfile
import unittest
from pathlib import Path

from synthetic_fixtures import run


class SyntheticFixtureTests(unittest.TestCase):
    def test_fixture_is_reproducible_and_reports_challenging_cases(self):
        with tempfile.TemporaryDirectory() as temp:
            first = run(Path(temp) / "first")
            second = run(Path(temp) / "second")
            self.assertEqual(first["fixture_id"], "SYN-MIXED-001")
            self.assertEqual(first["datasets"]["SYNTHETIC"]["reference_questions"], 6)
            self.assertEqual(first["datasets"]["SYNTHETIC"]["question_exact_match_rate"],
                             second["datasets"]["SYNTHETIC"]["question_exact_match_rate"])
            self.assertIn("not a field validation", first["warning"])
            self.assertEqual(len(first["fixture_cases"]), 6)
            self.assertEqual(len(first["question_results"]), 6)
            self.assertTrue(all("predicted_marked_options" in row for row in first["question_results"]))

    def test_faint_mark_is_not_misrepresented_as_success(self):
        with tempfile.TemporaryDirectory() as temp:
            summary = run(Path(temp))
            self.assertGreater(summary["datasets"]["SYNTHETIC"]["question_error_rate"], 0.0)
            self.assertGreater(summary["datasets"]["SYNTHETIC"]["option_confusion"]["fn"], 0)


if __name__ == "__main__":
    unittest.main()
