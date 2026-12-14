from pathlib import Path
import tempfile
import unittest

import cv2

try:
    from .synthetic_fixtures import generate
    from .threshold_diagnostics import diagnose
except ImportError:
    from synthetic_fixtures import generate
    from threshold_diagnostics import diagnose


class ThresholdDiagnosticsTests(unittest.TestCase):
    def test_sweep_is_diagnostic_and_reports_all_options(self):
        with tempfile.TemporaryDirectory() as directory:
            image, layout, _reference = generate(Path(directory))
            rows = diagnose(image, layout, [160, 200])
            self.assertEqual(len(rows), 24)  # 6 questions x 4 options
            faint_b = next(row for row in rows
                           if row["question_no"] == "4" and row["option"] == "B")
            self.assertEqual(float(faint_b["ink_ratio_at_160"]), 0.0)
            self.assertGreater(float(faint_b["ink_ratio_at_200"]), 0.0)

    def test_invalid_image_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            _image, layout, _reference = generate(Path(directory))
            with self.assertRaises(ValueError):
                diagnose(Path(directory) / "missing.png", layout, [160])


if __name__ == "__main__":
    unittest.main()
