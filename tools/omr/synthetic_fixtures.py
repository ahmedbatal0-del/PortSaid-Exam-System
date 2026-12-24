#!/usr/bin/env python3
"""Generate deterministic, explicitly synthetic OMR fixtures and run the reader.

These images are engineering fixtures, not representative field scans and not
evidence of production accuracy. Difficult cases intentionally expose errors.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import cv2
import numpy as np

try:
    from .engine import analyze_image
except ImportError:
    from engine import analyze_image


WIDTH, HEIGHT = 800, 900
OPTIONS = ("A", "B", "C", "D")
CENTERS_X = (120, 300, 480, 660)
ROW_Y = (120, 240, 360, 480, 600, 720)
ROI_SIZE = 70

CASES = [
    # question, reference status, answer, selected marks, drawing recipe
    (1, "ANSWER", "A", "A", "clear"),
    (2, "BLANK", "", "", "blank"),
    (3, "MULTIPLE", "", "A;C", "multiple"),
    (4, "ANSWER", "B", "B", "faint"),
    (5, "ANSWER", "D", "D", "partially_erased"),
    (6, "ANSWER", "C", "C", "low_contrast"),
]


def layout_dict():
    questions = []
    for q_index, (question_no, *_rest) in enumerate(CASES):
        y = ROW_Y[q_index]
        rois = {}
        for option, x in zip(OPTIONS, CENTERS_X):
            rois[option] = [
                (x - ROI_SIZE / 2) / WIDTH,
                (y - ROI_SIZE / 2) / HEIGHT,
                ROI_SIZE / WIDTH,
                ROI_SIZE / HEIGHT,
            ]
        questions.append({"question_no": question_no, "options": rois})
    return {"questions": questions}


def make_image() -> np.ndarray:
    image = np.full((HEIGHT, WIDTH), 255, dtype=np.uint8)
    for q_index, (question_no, _status, _answer, _marks, recipe) in enumerate(CASES):
        y = ROW_Y[q_index]
        for x in CENTERS_X:
            cv2.circle(image, (x, y), 28, 0, 2, lineType=cv2.LINE_AA)

        if recipe == "clear":
            cv2.circle(image, (CENTERS_X[0], y), 17, 0, -1, lineType=cv2.LINE_AA)
        elif recipe == "multiple":
            cv2.circle(image, (CENTERS_X[0], y), 17, 0, -1, lineType=cv2.LINE_AA)
            cv2.circle(image, (CENTERS_X[2], y), 17, 0, -1, lineType=cv2.LINE_AA)
        elif recipe == "faint":
            # Human-visible light pencil mark; intentionally below the current
            # engine's fixed dark-pixel threshold and expected to be challenged.
            cv2.circle(image, (CENTERS_X[1], y), 17, 190, -1, lineType=cv2.LINE_AA)
        elif recipe == "partially_erased":
            cv2.circle(image, (CENTERS_X[3], y), 17, 0, -1, lineType=cv2.LINE_AA)
            cv2.line(image, (CENTERS_X[3] - 15, y), (CENTERS_X[3] + 15, y),
                     255, 8, lineType=cv2.LINE_AA)
        elif recipe == "low_contrast":
            cv2.circle(image, (CENTERS_X[2], y), 17, 95, -1, lineType=cv2.LINE_AA)

    # Global mild blur on the final row simulates a limited-quality scan.
    image[ROW_Y[-1] - 40:ROW_Y[-1] + 41, :] = cv2.GaussianBlur(
        image[ROW_Y[-1] - 40:ROW_Y[-1] + 41, :], (5, 5), 0.8)
    return image


def write_csv(path: Path, fields: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def generate(output: Path) -> tuple[Path, Path, Path]:
    output.mkdir(parents=True, exist_ok=True)
    image_path = output / "synthetic_mixed_cases.png"
    layout_path = output / "synthetic_layout.json"
    reference_path = output / "reference_marks.csv"
    if not cv2.imwrite(str(image_path), make_image()):
        raise RuntimeError("Could not write synthetic OMR image")
    layout_path.write_text(json.dumps(layout_dict(), indent=2) + "\n", encoding="utf-8")
    references = []
    for question_no, status, answer, marked, _recipe in CASES:
        references.append({
            "sheet_id": "SYN-MIXED-001",
            "question_no": str(question_no),
            "reference_status": status,
            "reference_answer": answer,
            "reference_marked_options": marked,
            "option_labels": "A;B;C;D",
            "dataset_type": "SYNTHETIC",
            "split": "TEST",
        })
    write_csv(reference_path, [
        "sheet_id", "question_no", "reference_status", "reference_answer",
        "reference_marked_options", "option_labels", "dataset_type", "split"
    ], references)
    return image_path, layout_path, reference_path


def run(output: Path) -> dict:
    image_path, layout_path, reference_path = generate(output)
    layout = json.loads(layout_path.read_text(encoding="utf-8"))
    predictions = analyze_image(image_path, layout, "SYN-MIXED-001")
    prediction_path = output / "predictions.csv"
    write_csv(prediction_path, [
        "sheet_id", "seat_number", "form_number", "identity_status", "question_no", "predicted_answer", "status",
        "confidence", "marked_options", "review_reason"
    ], predictions)
    report_path = output / "summary.json"
    # Call the same validation CLI through its public interface.
    import subprocess
    completed = subprocess.run([
        sys.executable, str(Path(__file__).with_name("validate.py")),
        "--reference", str(reference_path), "--predictions", str(prediction_path),
        "--out", str(output / "validation")
    ], capture_output=True, text=True)
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr or completed.stdout)
    summary = json.loads((output / "validation" / "summary.json").read_text(encoding="utf-8"))
    summary["fixture_id"] = "SYN-MIXED-001"
    summary["image"] = image_path.name
    summary["layout"] = layout_path.name
    summary["predictions"] = prediction_path.name
    with prediction_path.open("r", encoding="utf-8-sig", newline="") as stream:
        prediction_rows = list(csv.DictReader(stream))
    expected_by_question = {str(case[0]): case for case in CASES}
    summary["question_results"] = [
        {
            "question_no": row["question_no"],
            "scenario": expected_by_question[row["question_no"]][4],
            "reference_status": expected_by_question[row["question_no"]][1],
            "reference_answer": expected_by_question[row["question_no"]][2],
            "reference_marked_options": expected_by_question[row["question_no"]][3],
            "predicted_status": row["status"],
            "predicted_answer": row["predicted_answer"],
            "predicted_marked_options": row["marked_options"],
            "confidence_heuristic": row["confidence"],
            "review_reason": row["review_reason"],
        }
        for row in prediction_rows
    ]
    summary["fixture_cases"] = [
        {"question_no": q[0], "reference_status": q[1], "reference_answer": q[2],
         "reference_marked_options": q[3], "scenario": q[4]}
        for q in CASES
    ]
    summary["warning"] = (
        "Synthetic-only deterministic engineering fixture. It is not a field "
        "validation sample and must not be used to claim production accuracy."
    )
    report_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate and run synthetic OMR challenge fixtures.")
    parser.add_argument("--out", type=Path, default=Path("reports/omr/synthetic-mixed"))
    args = parser.parse_args()
    summary = run(args.out)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
