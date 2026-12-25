#!/usr/bin/env python3
"""Build the draft normalized layout for a single-sided A4, 120-question OMR sheet.

This is a design prototype. Coordinates must be rendered, printed and field-tested
before the template is approved for operational examinations.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

PAGE_WIDTH_MM = 210.0
PAGE_HEIGHT_MM = 297.0
QUESTION_COUNT = 120
OPTIONS = ("A", "B", "C", "D")
COLUMN_X_CENTERS = (
    (0.120, 0.165, 0.210, 0.255),
    (0.430, 0.475, 0.520, 0.565),
    (0.740, 0.785, 0.830, 0.875),
)
COLUMN_NUMBER_X = (0.085, 0.395, 0.705)
FIRST_ROW_Y = 0.220
ROW_PITCH = 0.0165
ROI_WIDTH = 0.020
ROI_HEIGHT = 0.014


def build_layout() -> dict:
    questions = []
    for question_no in range(1, QUESTION_COUNT + 1):
        column = (question_no - 1) // 40
        row = (question_no - 1) % 40
        center_y = FIRST_ROW_Y + row * ROW_PITCH
        options = {}
        for option, center_x in zip(OPTIONS, COLUMN_X_CENTERS[column]):
            options[option] = [
                round(center_x - ROI_WIDTH / 2, 6),
                round(center_y - ROI_HEIGHT / 2, 6),
                ROI_WIDTH,
                ROI_HEIGHT,
            ]
        questions.append({"question_no": question_no, "options": options})

    return {
        "coordinate_system": "normalized",
        "page": {"width_mm": PAGE_WIDTH_MM, "height_mm": PAGE_HEIGHT_MM},
        "design": {
            "status": "DRAFT_NOT_APPROVED",
            "question_count": QUESTION_COUNT,
            "option_labels": list(OPTIONS),
            "columns": 3,
            "questions_per_column": 40,
            "question_number_x": list(COLUMN_NUMBER_X),
            "first_row_center_y": FIRST_ROW_Y,
            "row_pitch": ROW_PITCH,
            "bubble_roi_width": ROI_WIDTH,
            "bubble_roi_height": ROI_HEIGHT,
            "bubble_diameter_factor": 0.78,
            "omr_measurement_fraction": 0.60,
        },
        "fiducials": [
            {"id": "tl", "roi": [0.018, 0.018, 0.025, 0.021]},
            {"id": "tr", "roi": [0.957, 0.018, 0.025, 0.021]},
            {"id": "bl", "roi": [0.018, 0.961, 0.025, 0.021]},
            {"id": "br", "roi": [0.957, 0.961, 0.025, 0.021]},
        ],
        "identity": {"qr_roi": [0.805, 0.055, 0.145, 0.145]},
        "questions": questions,
    }


def validate_layout(layout: dict) -> None:
    assert len(layout["questions"]) == QUESTION_COUNT
    assert [q["question_no"] for q in layout["questions"]] == list(range(1, 121))
    regions = [(f"fiducial:{m['id']}", m["roi"]) for m in layout["fiducials"]]
    regions.append(("identity:qr", layout["identity"]["qr_roi"]))
    for question in layout["questions"]:
        assert tuple(question["options"]) == OPTIONS
        for option, roi in question["options"].items():
            x, y, w, h = roi
            assert 0 <= x < 1 and 0 <= y < 1 and w > 0 and h > 0
            assert x + w <= 1 and y + h <= 1
            regions.append((f"q{question['question_no']}:{option}", roi))
    for i, (name, a) in enumerate(regions):
        ax, ay, aw, ah = a
        for other_name, b in regions[i + 1:]:
            bx, by, bw, bh = b
            overlap = ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah
            if overlap:
                raise ValueError(f"Overlapping regions: {name} / {other_name}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("reports/omr/a4_120q_layout_draft.json"))
    args = parser.parse_args()
    layout = build_layout()
    validate_layout(layout)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(layout, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Created draft layout: {args.out}")
    print("Questions: 120 | options: 4 | columns: 3 | fiducials: 4")
    print("Status: DRAFT_NOT_APPROVED — print and scan validation is still required.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
