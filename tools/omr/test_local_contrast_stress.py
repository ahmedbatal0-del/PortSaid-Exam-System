from pathlib import Path
import csv
import tempfile
import unittest

try:
    from .local_contrast_stress import SCENARIOS, run_diagnostics
except ImportError:
    from local_contrast_stress import SCENARIOS, run_diagnostics


class LocalContrastStressTests(unittest.TestCase):
    def test_generates_mark_and_blank_measurements(self):
        with tempfile.TemporaryDirectory() as directory:
            rows = run_diagnostics(Path(directory))
            self.assertEqual(len(rows), len(SCENARIOS) * 4)
            self.assertEqual(sum(row["reference_type"] == "MARK" for row in rows),
                             len([s for s in SCENARIOS if s[1] is not None]))
            self.assertEqual(sum(row["reference_type"] == "BLANK" for row in rows),
                             len(rows) - len([s for s in SCENARIOS if s[1] is not None]))
            self.assertTrue((Path(directory) / "local_contrast_stress_matrix.png").exists())
            self.assertTrue((Path(directory) / "local_contrast_stress_matrix.csv").exists())
            for row in rows:
                self.assertGreaterEqual(float(row["raw_dark_ratio"]), 0.0)
                self.assertLessEqual(float(row["raw_dark_ratio"]), 1.0)
                self.assertGreaterEqual(float(row["clahe_dark_ratio"]), 0.0)
                self.assertLessEqual(float(row["clahe_dark_ratio"]), 1.0)

    def test_reference_labels_do_not_call_blank_noise_a_mark(self):
        with tempfile.TemporaryDirectory() as directory:
            rows = run_diagnostics(Path(directory))
            blank_noise = [r for r in rows if r["scenario"].startswith("blank_noise")]
            self.assertTrue(blank_noise)
            self.assertTrue(all(r["reference_type"] == "BLANK" for r in blank_noise))
            self.assertTrue(all(r["option"] != "B" or r["reference_type"] == "BLANK"
                                for r in blank_noise))


if __name__ == "__main__":
    unittest.main()
