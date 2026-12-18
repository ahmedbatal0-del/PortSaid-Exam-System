#!/usr/bin/env python3
"""Validate metadata-only FIELD OMR manifest CSVs before analysis.

The tool does not read or upload student images and does not validate image
contents. It rejects unexpected columns to reduce accidental PII inclusion.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from collections import defaultdict
from pathlib import Path

FIELDS = (
    "sheet_id", "group_split_key", "template_id", "template_version",
    "scanner_code", "scanner_model", "dpi", "color_mode", "file_format",
    "compression", "pen_category", "mark_condition", "paper_condition",
    "orientation_condition", "dataset_type", "split",
)
ALLOWED_COLOR_MODES = {"grayscale", "color", "bitonal"}
ALLOWED_FORMATS = {"PNG", "TIFF", "TIF", "JPEG", "JPG", "PDF"}
ALLOWED_SPLITS = {"CALIBRATION", "TEST"}
PLACEHOLDERS = {"MODEL-TO-BE-RECORDED", "FIELD-ANON-0001", "GROUP-ANON-0001"}


def validate_manifest(path: Path) -> dict:
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        headers = tuple(reader.fieldnames or ())
        missing = sorted(set(FIELDS) - set(headers))
        extra = sorted(set(headers) - set(FIELDS))
        if missing or extra:
            raise ValueError(f"Manifest columns invalid; missing={missing}, unexpected={extra}")
        rows = list(reader)

    if not rows:
        raise ValueError("Manifest contains no FIELD rows")

    seen_sheets: set[str] = set()
    group_splits: dict[str, str] = {}
    by_split = defaultdict(int)
    for line_no, row in enumerate(rows, start=2):
        values = {field: (row.get(field) or "").strip() for field in FIELDS}
        empty = [field for field, value in values.items() if not value]
        if empty:
            raise ValueError(f"Row {line_no}: empty required fields: {empty}")
        for field in ("sheet_id", "group_split_key", "scanner_code", "template_id"):
            if not re.fullmatch(r"[A-Za-z0-9_-]{3,80}", values[field]):
                raise ValueError(f"Row {line_no}: invalid identifier format in {field}")
        if values["sheet_id"] in seen_sheets:
            raise ValueError(f"Row {line_no}: duplicate sheet_id {values['sheet_id']}")
        seen_sheets.add(values["sheet_id"])
        if any(value.upper() in PLACEHOLDERS for value in values.values()):
            raise ValueError(f"Row {line_no}: replace template placeholder values before FIELD use")
        if values["dataset_type"].upper() != "FIELD":
            raise ValueError(f"Row {line_no}: dataset_type must be FIELD")
        split = values["split"].upper()
        if split not in ALLOWED_SPLITS:
            raise ValueError(f"Row {line_no}: split must be CALIBRATION or TEST")
        previous = group_splits.setdefault(values["group_split_key"], split)
        if previous != split:
            raise ValueError(
                f"Row {line_no}: group_split_key {values['group_split_key']} leaks across splits"
            )
        try:
            dpi = int(values["dpi"])
            version = int(values["template_version"])
        except ValueError as exc:
            raise ValueError(f"Row {line_no}: dpi and template_version must be integers") from exc
        if dpi <= 0 or version <= 0:
            raise ValueError(f"Row {line_no}: dpi and template_version must be positive")
        if values["color_mode"].lower() not in ALLOWED_COLOR_MODES:
            raise ValueError(f"Row {line_no}: unsupported color_mode")
        if values["file_format"].upper() not in ALLOWED_FORMATS:
            raise ValueError(f"Row {line_no}: unsupported file_format")
        by_split[split] += 1

    return {
        "valid": True,
        "dataset_type": "FIELD",
        "sheet_count": len(rows),
        "split_counts": dict(sorted(by_split.items())),
        "unique_group_count": len(group_splits),
        "pii_policy": "strict fixed column allowlist; no student identity columns",
        "warning": (
            "Metadata validation only. It does not inspect images, prove anonymization, "
            "or authorize data collection/use."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate a metadata-only FIELD OMR manifest.")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = validate_manifest(args.input)
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
