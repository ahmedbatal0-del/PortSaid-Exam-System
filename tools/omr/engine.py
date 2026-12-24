#!/usr/bin/env python3
"""Geometry-driven OMR prototype.

This module deliberately does not guess bubble coordinates. Supply a reviewed
layout JSON whose ROIs cover the INNER fill area of each bubble, after the page
has been aligned to the exact template. Confidence is a heuristic margin, not
a calibrated probability.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

import cv2
import numpy as np

try:
    from .registration import register_scan
except ImportError:  # Support direct script execution and unittest discovery.
    from registration import register_scan


def classify_scores(scores: dict[str, float], mark_ratio_min: float = 0.18,
                    min_margin: float = 0.06) -> tuple[str, str, float]:
    """Return status, selected answer, and heuristic confidence."""
    if not scores:
        raise ValueError("A question must contain at least one option score")
    if not 0 <= mark_ratio_min <= 1 or not 0 <= min_margin <= 1:
        raise ValueError("Thresholds must be between 0 and 1")
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    marked = [name for name, score in ranked if score >= mark_ratio_min]
    if len(marked) > 1:
        return "MULTIPLE", "", 0.0
    if len(marked) == 0:
        return "BLANK", "", 0.0
    top_name, top_score = ranked[0]
    second_score = ranked[1][1] if len(ranked) > 1 else 0.0
    margin = top_score - second_score
    if margin < min_margin:
        return "REVIEW", "", round(max(0.0, margin), 4)
    return "ANSWER", top_name, round(min(1.0, margin), 4)


def load_layout(path: Path) -> dict[str, Any]:
    layout = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(layout.get("questions"), list) or not layout["questions"]:
        raise ValueError("Layout must contain a non-empty 'questions' array")
    for q in layout["questions"]:
        if "question_no" not in q or not isinstance(q.get("options"), dict) or not q["options"]:
            raise ValueError("Each question needs question_no and an options mapping")
        for option, roi in q["options"].items():
            if not isinstance(roi, list) or len(roi) != 4:
                raise ValueError(f"ROI for question {q['question_no']} option {option} must be [x,y,w,h]")
            x, y, w, h = roi
            if not all(isinstance(v, (int, float)) for v in roi) or x < 0 or y < 0 or w <= 0 or h <= 0 or x+w > 1 or y+h > 1:
                raise ValueError(f"ROI out of normalized image bounds for question {q['question_no']} option {option}")
    return layout


def roi_ink_ratio(gray: np.ndarray, roi: list[float], dark_pixel_threshold: int,
                   measurement_fraction: float = 0.60) -> float:
    """Measure ink in the central part of a bubble ROI, excluding its printed ring."""
    if not 0.2 <= measurement_fraction <= 1.0:
        raise ValueError("measurement_fraction must be between 0.2 and 1.0")
    height, width = gray.shape[:2]
    x, y, w, h = roi
    x0, y0 = int(round(x * width)), int(round(y * height))
    x1, y1 = int(round((x + w) * width)), int(round((y + h) * height))
    crop = gray[y0:y1, x0:x1]
    if crop.size == 0 or crop.shape[0] < 3 or crop.shape[1] < 3:
        raise ValueError("ROI is empty or too small; review the template geometry")
    # PDF currently draws the bubble outline inside its ROI. Use a centered inner
    # window so the printed ring does not itself cross the mark threshold.
    inner_w = max(3, int(round(crop.shape[1] * measurement_fraction)))
    inner_h = max(3, int(round(crop.shape[0] * measurement_fraction)))
    cx, cy = crop.shape[1] // 2, crop.shape[0] // 2
    left = max(0, cx - inner_w // 2)
    top = max(0, cy - inner_h // 2)
    crop = crop[top:min(crop.shape[0], top + inner_h),
                left:min(crop.shape[1], left + inner_w)]
    return float(np.mean(crop < dark_pixel_threshold))


def analyze_image(image_path: Path, layout: dict[str, Any], sheet_id: str,
                  dark_pixel_threshold: int = 160, mark_ratio_min: float = 0.18,
                  min_margin: float = 0.06, register_page: bool = False,
                  dpi: int = 300, registered_out: Path | None = None) -> list[dict[str, str]]:
    image = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ValueError(f"Cannot read image: {image_path}")
    registration_error = ""
    if register_page:
        try:
            result = register_scan(image, layout, dpi=dpi)
            image = result.aligned
            if registered_out is not None:
                registered_out.parent.mkdir(parents=True, exist_ok=True)
                if not cv2.imwrite(str(registered_out), image):
                    raise ValueError("Could not write registered image")
        except (ValueError, cv2.error) as exc:
            registration_error = str(exc)
    identity_result = {"seat_number": "", "form_number": "", "identity_status": "NOT_CONFIGURED"}
    identity = layout.get("identity", {})
    if identity.get("seat_number") and identity.get("form_number"):
        seat_digits = []
        seat_valid = True
        for column in identity["seat_number"]["columns"]:
            scores = {str(digit): roi_ink_ratio(image, roi, dark_pixel_threshold)
                      for digit, roi in column["rois"].items()}
            status, digit, _ = classify_scores(scores, mark_ratio_min, min_margin)
            if status != "ANSWER":
                seat_valid = False
                seat_digits.append("?")
            else:
                seat_digits.append(digit)
        form_scores = {str(label): roi_ink_ratio(image, roi, dark_pixel_threshold)
                       for label, roi in identity["form_number"]["rois"].items()}
        form_status, form_value, _ = classify_scores(form_scores, mark_ratio_min, min_margin)
        identity_result = {
            "seat_number": "".join(seat_digits) if seat_valid else "",
            "form_number": form_value if form_status == "ANSWER" else "",
            "identity_status": "OK" if seat_valid and form_status == "ANSWER" else "REVIEW"
        }
    if registration_error:
        identity_result = {"seat_number": "", "form_number": "", "identity_status": "REVIEW"}
    rows = []
    if registration_error:
        return [{
            "sheet_id": sheet_id,
            "question_no": str(question["question_no"]),
            "predicted_answer": "",
            "status": "REVIEW",
            "confidence": "0.0000",
            "review_reason": registration_error,
            "marked_options": "",
            **identity_result,
        } for question in layout["questions"]]
    for question in layout["questions"]:
        scores = {
            str(option): roi_ink_ratio(image, roi, dark_pixel_threshold)
            for option, roi in question["options"].items()
        }
        status, answer, confidence = classify_scores(scores, mark_ratio_min, min_margin)
        marked_options = sorted(option for option, score in scores.items() if score >= mark_ratio_min)
        rows.append({
            "sheet_id": sheet_id,
            "question_no": str(question["question_no"]),
            "predicted_answer": answer,
            "status": status,
            "confidence": f"{confidence:.4f}",
            "review_reason": "",
            "marked_options": ";".join(marked_options),
            **identity_result,
        })
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the prototype OMR bubble reader on one aligned scan.")
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument("--layout", required=True, type=Path)
    parser.add_argument("--sheet-id", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--dark-pixel-threshold", type=int, default=160)
    parser.add_argument("--mark-ratio-min", type=float, default=0.18)
    parser.add_argument("--min-margin", type=float, default=0.06)
    parser.add_argument("--register", action="store_true",
                        help="Register the scan using the template fiducials and QR position before OMR")
    parser.add_argument("--dpi", type=int, default=300,
                        help="Target template raster DPI when --register is enabled")
    parser.add_argument("--registered-out", type=Path,
                        help="Optional path to save the aligned image")
    args = parser.parse_args()
    if not 0 <= args.dark_pixel_threshold <= 255:
        raise ValueError("--dark-pixel-threshold must be 0..255")
    layout = load_layout(args.layout)
    rows = analyze_image(args.image, layout, args.sheet_id,
                         args.dark_pixel_threshold, args.mark_ratio_min, args.min_margin,
                         args.register, args.dpi, args.registered_out)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["sheet_id", "seat_number", "form_number", "identity_status", "question_no", "predicted_answer", "status", "confidence", "review_reason", "marked_options"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"Processed {len(rows)} questions. Output: {args.out}")
    if args.register:
        print("Page registration was requested; inspect REVIEW rows before any downstream use.")
    print("WARNING: prototype only; QR identity validation, threshold calibration and production validation are not included.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
