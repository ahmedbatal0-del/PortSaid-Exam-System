from pathlib import Path
import tempfile
import unittest

try:
    from .validate_field_manifest import FIELDS, validate_manifest
except ImportError:
    from validate_field_manifest import FIELDS, validate_manifest


def write_manifest(path: Path, rows):
    import csv
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def valid_row(sheet="FIELD-001", group="GROUP-001", split="CALIBRATION"):
    return {
        "sheet_id": sheet,
        "group_split_key": group,
        "template_id": "PSU-OMR-A4",
        "template_version": "1",
        "scanner_code": "SCN-01",
        "scanner_model": "ScannerModel-X",
        "dpi": "300",
        "color_mode": "grayscale",
        "file_format": "PNG",
        "compression": "lossless",
        "pen_category": "blue_ballpoint",
        "mark_condition": "clear_mark",
        "paper_condition": "clean",
        "orientation_condition": "normal",
        "dataset_type": "FIELD",
        "split": split,
    }


class FieldManifestValidationTests(unittest.TestCase):
    def test_accepts_valid_metadata_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.csv"
            write_manifest(path, [valid_row(), valid_row("FIELD-002", "GROUP-002", "TEST")])
            report = validate_manifest(path)
            self.assertTrue(report["valid"])
            self.assertEqual(report["sheet_count"], 2)
            self.assertEqual(report["split_counts"], {"CALIBRATION": 1, "TEST": 1})

    def test_rejects_same_group_across_splits(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.csv"
            write_manifest(path, [
                valid_row("FIELD-001", "SAME-GROUP", "CALIBRATION"),
                valid_row("FIELD-002", "SAME-GROUP", "TEST"),
            ])
            with self.assertRaisesRegex(ValueError, "leaks across splits"):
                validate_manifest(path)

    def test_rejects_unapproved_extra_identity_columns(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.csv"
            with path.open("w", encoding="utf-8", newline="") as stream:
                import csv
                writer = csv.DictWriter(stream, fieldnames=list(FIELDS) + ["student_name"])
                writer.writeheader()
                row = valid_row()
                row["student_name"] = "Example"
                writer.writerow(row)
            with self.assertRaisesRegex(ValueError, "unexpected"):
                validate_manifest(path)

    def test_rejects_template_placeholders(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.csv"
            row = valid_row()
            row["scanner_model"] = "MODEL-TO-BE-RECORDED"
            write_manifest(path, [row])
            with self.assertRaisesRegex(ValueError, "placeholder"):
                validate_manifest(path)


if __name__ == "__main__":
    unittest.main()
