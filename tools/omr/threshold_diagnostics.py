#!/usr/bin/env python3
"""Diagnostic-only threshold sweep for an aligned OMR image.

This tool reports per-option ink ratios at several dark-pixel thresholds. It
never changes the production reader defaults and never selects a threshold.
Use a separate calibration split before considering any threshold change.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import cv2

try:
    from .engine import load_layout, roi_ink_ratio
except ImportError:
    from engine import load_layout, roi_ink_ratio


def diagnose(image_path: Path, layout_path: Path,
             thresholds: list[int]) -> list[dict[str, str]]:
    image = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ValueError(f"Cannot read image: {image_path}")
    layout = load_layout(layout_path)
    rows: list[dict[str, str]] = []
    for question in layout["questions"]:
        for option, roi in question["options"].items():
            row = {"question_no": str(question["question_no"]), "option": str(option)}
            for threshold in thresholds:
                row[f"ink_ratio_at_{threshold}"] = f"{roi_ink_ratio(image, roi, threshold):.6f}"
            rows.append(row)
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Diagnostic OMR threshold sweep; no automatic tuning.")
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument("--layout", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--thresholds", default="140,160,180,200,220")
    args = parser.parse_args()
    thresholds = [int(value.strip()) for value in args.thresholds.split(",")]
    if not thresholds or any(value < 0 or value > 255 for value in thresholds):
        raise ValueError("Thresholds must be comma-separated integers from 0 to 255")
    if len(set(thresholds)) != len(thresholds):
        raise ValueError("Thresholds must be unique")
    rows = diagnose(args.image, args.layout, thresholds)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    fields = ["question_no", "option"] + [f"ink_ratio_at_{value}" for value in thresholds]
    with args.out.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} option diagnostics to {args.out}")
    print("Diagnostic only: no threshold was selected or applied to production OMR.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
