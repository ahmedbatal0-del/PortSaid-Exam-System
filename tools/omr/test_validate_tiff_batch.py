import csv
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from tools.omr.validate_tiff_batch import process_directory


class TiffBatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.scans = self.root / "scans"
        self.scans.mkdir()
        self.layout = self.root / "layout.json"
        self.layout.write_text(json.dumps({
            "questions": [{
                "question_no": 1,
                "options": {
                    "A": [0.10, 0.10, 0.30, 0.30],
                    "B": [0.55, 0.10, 0.30, 0.30],
                },
            }]
        }), encoding="utf-8")
        self.out = self.root / "out" / "predictions.csv"
        self.report = self.root / "out" / "report.json"

    def tearDown(self):
        self.temp.cleanup()

    def test_single_page_tiff_preflight_without_layout(self):
        Image.new("L", (200, 200), 255).save(self.scans / "scan-01.tiff", format="TIFF")
        code = process_directory(self.scans, None, None, self.report)
        self.assertEqual(code, 0)
        data = json.loads(self.report.read_text(encoding="utf-8"))
        self.assertTrue(data["all_files_passed_preflight"])
        self.assertFalse(data["omr_executed"])
        self.assertTrue(data["files"][0]["opencv_grayscale_read"])
        self.assertEqual(data["files"][0]["metadata"]["page_count"], 1)
        self.assertFalse(self.out.exists())

    def test_single_page_tiff_can_run_omr_with_layout(self):
        Image.new("L", (200, 200), 255).save(self.scans / "scan-01.tiff", format="TIFF")
        code = process_directory(self.scans, self.layout, self.out, self.report)
        self.assertEqual(code, 0)
        with self.out.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["sheet_id"], "TIFF-02-001")
        self.assertEqual(rows[0]["status"], "BLANK")
        data = json.loads(self.report.read_text(encoding="utf-8"))
        self.assertTrue(data["omr_executed"])

    def test_multipage_tiff_is_rejected_without_silent_first_page_processing(self):
        first = Image.new("L", (100, 100), 255)
        second = Image.new("L", (100, 100), 255)
        first.save(self.scans / "multi.tif", format="TIFF", save_all=True, append_images=[second])
        code = process_directory(self.scans, self.layout, self.out, self.report)
        self.assertEqual(code, 1)
        with self.out.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(rows[0]["status"], "REVIEW")
        self.assertIn("Multi-page TIFF", rows[0]["review_reason"])
        data = json.loads(self.report.read_text(encoding="utf-8"))
        self.assertEqual(data["failed_file_count"], 1)

    def test_corrupt_tiff_is_reported_as_review(self):
        (self.scans / "broken.tiff").write_bytes(b"not a TIFF")
        code = process_directory(self.scans, self.layout, self.out, self.report)
        self.assertEqual(code, 1)
        with self.out.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(rows[0]["status"], "REVIEW")
        self.assertTrue(rows[0]["review_reason"])


    def test_synthetic_mixed_tiff_batch_runs_against_explicit_layout(self):
        from tools.omr.synthetic_fixtures import make_image, layout_dict

        Image.fromarray(make_image()).save(self.scans / "synthetic-mixed.tiff", format="TIFF")
        self.layout.write_text(json.dumps(layout_dict()), encoding="utf-8")
        code = process_directory(self.scans, self.layout, self.out, self.report)
        self.assertEqual(code, 0)

        with self.out.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 6)
        self.assertEqual((rows[0]["status"], rows[0]["predicted_answer"]), ("ANSWER", "A"))
        self.assertEqual(rows[1]["status"], "BLANK")
        self.assertEqual(rows[2]["status"], "MULTIPLE")

        data = json.loads(self.report.read_text(encoding="utf-8"))
        self.assertTrue(data["omr_executed"])
        self.assertEqual(data["files"][0]["question_rows"], 6)
        self.assertEqual(data["dataset_type"], "SYNTHETIC_OR_AUTHORIZED_LOCAL_TEST_ONLY")


if __name__ == "__main__":
    unittest.main()
