from pathlib import Path
import tempfile
import unittest

try:
    from .paper_artifact_stress import CASES, generate
except ImportError:
    from paper_artifact_stress import CASES, generate


class PaperArtifactStressTests(unittest.TestCase):
    def test_generates_deterministic_mark_and_blank_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            rows = generate(Path(directory), seed=1234)
            self.assertEqual(len(rows), len(CASES) * 4)
            self.assertEqual(sum(r["reference_type"] == "MARK" for r in rows),
                             sum(case[1] == "MARK" for case in CASES))
            self.assertTrue((Path(directory) / "paper_artifact_stress.png").exists())
            self.assertTrue((Path(directory) / "paper_artifact_stress.csv").exists())
            for row in rows:
                for field in ("raw_dark_ratio", "clahe_dark_ratio"):
                    value = float(row[field])
                    self.assertGreaterEqual(value, 0.0)
                    self.assertLessEqual(value, 1.0)

    def test_repeated_seed_produces_same_measurements(self):
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            a = generate(Path(first), seed=77)
            b = generate(Path(second), seed=77)
            self.assertEqual(a, b)

    def test_blank_artifact_scenarios_remain_reference_blanks(self):
        with tempfile.TemporaryDirectory() as directory:
            rows = generate(Path(directory))
            artifact_rows = [r for r in rows if r["scenario"].startswith("blank_")]
            self.assertTrue(artifact_rows)
            self.assertTrue(all(r["reference_type"] == "BLANK" for r in artifact_rows))


if __name__ == "__main__":
    unittest.main()
