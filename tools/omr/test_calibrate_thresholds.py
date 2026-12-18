from pathlib import Path
import csv
import json
import tempfile
import unittest

import cv2
import numpy as np

try:
    from .calibrate_thresholds import calibrate, parse_grid
    from .validate_field_manifest import FIELDS
except ImportError:
    from calibrate_thresholds import calibrate, parse_grid
    from validate_field_manifest import FIELDS


def manifest_row(sheet, group, split):
    return {
        "sheet_id": sheet, "group_split_key": group,
        "template_id": "PSU-OMR-A4", "template_version": "1",
        "scanner_code": "SCN-01", "scanner_model": "Scanner-X",
        "dpi": "300", "color_mode": "grayscale", "file_format": "PNG",
        "compression": "lossless", "pen_category": "blue_ballpoint",
        "mark_condition": "clear_mark", "paper_condition": "clean",
        "orientation_condition": "aligned", "dataset_type": "FIELD",
        "split": split,
    }


def write_csv(path, rows, fields):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


class CalibrationGridTests(unittest.TestCase):
    def test_grid_runs_on_calibration_only_and_never_opens_test_images(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / "manifest.csv"
            references = root / "references.csv"
            scans = root / "secure-scans"
            scans.mkdir()
            layout_path = root / "layout.json"
            out = root / "out"
            write_csv(manifest, [
                manifest_row("FIELD-001", "GROUP-001", "CALIBRATION"),
                manifest_row("FIELD-002", "GROUP-002", "TEST"),
            ], FIELDS)
            ref = [{
                "sheet_id": "FIELD-001", "question_no": "1",
                "reference_status": "ANSWER", "reference_answer": "A",
                "reference_marked_options": "A", "option_labels": "A;B",
                "dataset_type": "FIELD", "split": "CALIBRATION",
            }]
            write_csv(references, ref, list(ref[0]))
            layout = {"questions": [{"question_no": 1, "options": {
                "A": [0.0, 0.0, 0.5, 1.0], "B": [0.5, 0.0, 0.5, 1.0]
            }}]}
            layout_path.write_text(json.dumps(layout), encoding="utf-8")
            image = np.full((100, 100), 255, dtype=np.uint8)
            cv2.circle(image, (25, 50), 15, 0, -1)
            self.assertTrue(cv2.imwrite(str(scans / "FIELD-001.png"), image))
            summary = calibrate(
                manifest, references, scans, layout_path, out,
                (130, 190), (0.12, 0.24), (0.04, 0.08),
            )
            self.assertEqual(summary["calibration_sheet_count"], 1)
            self.assertEqual(summary["candidate_count"], 16)
            self.assertEqual(summary["candidate_grid"]["preprocessing"], ["raw", "clahe"])
            with (out / "calibration_candidate_grid.csv").open(
                "r", encoding="utf-8-sig", newline=""
            ) as stream:
                candidate_rows = list(csv.DictReader(stream))
            self.assertEqual({row["preprocessing"] for row in candidate_rows}, {"raw", "clahe"})
            self.assertFalse(summary["test_split_read_or_scored"])
            self.assertFalse(summary["production_thresholds_changed"])
            self.assertFalse(summary["automatic_candidate_selection"])
            self.assertTrue((out / "calibration_candidate_grid.csv").exists())
            self.assertTrue((out / "calibration_summary.json").exists())

    def test_rejects_identity_columns_in_reference_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / "manifest.csv"
            references = root / "references.csv"
            scans = root / "scans"
            scans.mkdir()
            layout = root / "layout.json"
            write_csv(manifest, [manifest_row("FIELD-001", "GROUP-001", "CALIBRATION")], FIELDS)
            ref = [{
                "sheet_id": "FIELD-001", "question_no": "1",
                "reference_status": "ANSWER", "reference_answer": "A",
                "reference_marked_options": "A", "option_labels": "A;B",
                "dataset_type": "FIELD", "student_name": "must-not-appear",
            }]
            write_csv(references, ref, list(ref[0]))
            layout.write_text(json.dumps({"questions": [{"question_no": 1, "options": {
                "A": [0, 0, .5, 1], "B": [.5, 0, .5, 1]
            }}]}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unexpected columns"):
                calibrate(manifest, references, scans, layout, root / "out",
                          (160,), (.18,), (.06,))

    def test_rejects_synthetic_reference_data(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / "manifest.csv"
            references = root / "references.csv"
            scans = root / "scans"
            scans.mkdir()
            layout = root / "layout.json"
            write_csv(manifest, [manifest_row("FIELD-001", "GROUP-001", "CALIBRATION")], FIELDS)
            ref = [{
                "sheet_id": "FIELD-001", "question_no": "1",
                "reference_status": "ANSWER", "reference_answer": "A",
                "reference_marked_options": "A", "option_labels": "A;B",
                "dataset_type": "SYNTHETIC",
            }]
            write_csv(references, ref, list(ref[0]))
            layout.write_text(json.dumps({"questions": [{"question_no": 1, "options": {
                "A": [0, 0, .5, 1], "B": [.5, 0, .5, 1]
            }}]}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "FIELD reference rows only"):
                calibrate(manifest, references, scans, layout, root / "out",
                          (160,), (.18,), (.06,))

    def test_rejects_reference_from_test_sheet(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / "manifest.csv"
            references = root / "references.csv"
            scans = root / "scans"
            scans.mkdir()
            layout = root / "layout.json"
            write_csv(manifest, [
                manifest_row("FIELD-001", "GROUP-001", "CALIBRATION"),
                manifest_row("FIELD-002", "GROUP-002", "TEST"),
            ], FIELDS)
            ref = [{
                "sheet_id": "FIELD-002", "question_no": "1",
                "reference_status": "ANSWER", "reference_answer": "A",
                "reference_marked_options": "A", "option_labels": "A;B",
                "dataset_type": "FIELD",
            }]
            write_csv(references, ref, list(ref[0]))
            layout.write_text(json.dumps({"questions": [{"question_no": 1, "options": {
                "A": [0, 0, .5, 1], "B": [.5, 0, .5, 1]
            }}]}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "not in the CALIBRATION split"):
                calibrate(manifest, references, scans, layout, root / "out",
                          (160,), (.18,), (.06,))

    def test_grid_parser_rejects_out_of_range_values(self):
        with self.assertRaises(ValueError):
            parse_grid("0.1,1.2", "mark-ratio")
        with self.assertRaises(ValueError):
            parse_grid("160,160", "dark-threshold")


if __name__ == "__main__":
    unittest.main()
