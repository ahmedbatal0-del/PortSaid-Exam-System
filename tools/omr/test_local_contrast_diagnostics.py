from pathlib import Path
import math
import tempfile
import unittest

try:
    from .synthetic_fixtures import generate
    from .local_contrast_diagnostics import diagnose_local_contrast
except ImportError:
    from synthetic_fixtures import generate
    from local_contrast_diagnostics import diagnose_local_contrast


class LocalContrastDiagnosticsTests(unittest.TestCase):
    def test_reports_raw_and_clahe_signals_without_predictions(self):
        with tempfile.TemporaryDirectory() as directory:
            image, layout, _reference = generate(Path(directory))
            rows = diagnose_local_contrast(image, layout)
            self.assertEqual(len(rows), 24)
            faint = next(row for row in rows
                         if row["question_no"] == "4" and row["option"] == "B")
            for key in ("raw_dark_ratio", "clahe_dark_ratio",
                        "raw_mean_intensity", "clahe_mean_intensity"):
                self.assertTrue(math.isfinite(float(faint[key])))
            self.assertNotIn("predicted_answer", faint)
            self.assertNotIn("status", faint)

    def test_invalid_parameters_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            image, layout, _reference = generate(Path(directory))
            with self.assertRaises(ValueError):
                diagnose_local_contrast(image, layout, threshold=300)


if __name__ == "__main__":
    unittest.main()
