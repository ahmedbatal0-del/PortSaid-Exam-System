#!/usr/bin/env python3
"""Generate a draft normalized layout for a single-sided A4, 80-question OMR sheet."""
from __future__ import annotations
import argparse, json
from pathlib import Path

PAGE_WIDTH_MM, PAGE_HEIGHT_MM = 210.0, 297.0
QUESTION_COUNT = 80
OPTIONS = ("A", "B", "C", "D")
COLUMN_X_CENTERS = ((0.200, 0.245, 0.290, 0.335), (0.610, 0.655, 0.700, 0.745))
FIRST_ROW_Y, ROW_PITCH = 0.235, 0.0152
ROI_WIDTH, ROI_HEIGHT = 0.024, 0.012

def build_layout() -> dict:
    questions = []
    for number in range(1, QUESTION_COUNT + 1):
        column, row = (number - 1) // 40, (number - 1) % 40
        cy = FIRST_ROW_Y + row * ROW_PITCH
        options = {option: [round(cx - ROI_WIDTH/2, 6), round(cy - ROI_HEIGHT/2, 6),
                            ROI_WIDTH, ROI_HEIGHT]
                   for option, cx in zip(OPTIONS, COLUMN_X_CENTERS[column])}
        questions.append({"question_no": number, "options": options})
    return {
        "coordinate_system": "normalized",
        "page": {"width_mm": PAGE_WIDTH_MM, "height_mm": PAGE_HEIGHT_MM},
        "design": {"status": "DRAFT_NOT_APPROVED", "question_count": 80,
                   "option_labels": list(OPTIONS), "columns": 2, "questions_per_column": 40,
                   "column_start_questions": [1, 41], "first_row_center_y": FIRST_ROW_Y,
                   "row_pitch": ROW_PITCH, "bubble_roi_width": ROI_WIDTH,
                   "bubble_roi_height": ROI_HEIGHT, "bubble_diameter_factor": 0.78,
                   "omr_measurement_fraction": 0.60},
        "fiducials": [
            {"id": "tl", "roi": [0.018, 0.018, 0.025, 0.021]},
            {"id": "tr", "roi": [0.957, 0.018, 0.025, 0.021]},
            {"id": "bl", "roi": [0.018, 0.961, 0.025, 0.021]},
            {"id": "br", "roi": [0.957, 0.961, 0.025, 0.021]}],
        "identity": {"qr_roi": [0.805, 0.055, 0.145, 0.145]},
        "questions": questions}

def validate_layout(layout: dict) -> None:
    assert len(layout["questions"]) == 80
    assert [q["question_no"] for q in layout["questions"]] == list(range(1, 81))
    regions = [(f"fiducial:{m['id']}", m["roi"]) for m in layout["fiducials"]]
    regions.append(("identity:qr", layout["identity"]["qr_roi"]))
    for q in layout["questions"]:
        assert tuple(q["options"]) == OPTIONS
        for option, roi in q["options"].items():
            x, y, w, h = roi
            assert 0 <= x < 1 and 0 <= y < 1 and w > 0 and h > 0 and x+w <= 1 and y+h <= 1
            regions.append((f"q{q['question_no']}:{option}", roi))
    for i, (name, a) in enumerate(regions):
        ax, ay, aw, ah = a
        for other_name, b in regions[i+1:]:
            bx, by, bw, bh = b
            if ax < bx+bw and bx < ax+aw and ay < by+bh and by < ay+ah:
                raise ValueError(f"Overlapping regions: {name} / {other_name}")

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("reports/omr/a4_80q_layout_draft.json"))
    args = parser.parse_args()
    layout = build_layout()
    validate_layout(layout)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(layout, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Created draft layout: {args.out}")
    print("Questions: 80 | options: 4 | columns: 2 | questions per column: 40")
    print("DRAFT_NOT_APPROVED: print and scan validation is required.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
