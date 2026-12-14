#!/usr/bin/env python3
"""Diagnostic comparison of raw and locally equalized bubble interiors.

This tool is for inspecting candidate signals only. It does not classify answers,
select thresholds, or alter the production OMR engine.
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

import cv2
import numpy as np

try:
    from .engine import load_layout
except ImportError:
    from engine import load_layout


def _inner_crop(gray: np.ndarray, roi: list[float], fraction: float = 0.60) -> np.ndarray:
    height, width = gray.shape[:2]
    x, y, w, h = roi
    x0, y0 = int(round(x * width)), int(round(y * height))
    x1, y1 = int(round((x + w) * width)), int(round((y + h) * height))
    crop = gray[y0:y1, x0:x1]
    if crop.size == 0 or crop.shape[0] < 3 or crop.shape[1] < 3:
        raise ValueError("ROI is empty or too small")
    inner_w = max(3, int(round(crop.shape[1] * fraction)))
    inner_h = max(3, int(round(crop.shape[0] * fraction)))
    cx, cy = crop.shape[1] // 2, crop.shape[0] // 2
    left, top = max(0, cx - inner_w // 2), max(0, cy - inner_h // 2)
    return crop[top:top + inner_h, left:left + inner_w]


def diagnose_local_contrast(image_path: Path, layout_path: Path,
                            threshold: int = 190, clip_limit: float = 2.0) -> list[dict[str, str]]:
    gray = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
    if gray is None:
        raise ValueError(f"Cannot read image: {image_path}")
    if not 0 <= threshold <= 255 or clip_limit <= 0:
        raise ValueError("threshold must be 0..255 and clip_limit must be positive")
    layout = load_layout(layout_path)
    clahe = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=(8, 8))
    equalized = clahe.apply(gray)
    rows = []
    for question in layout["questions"]:
        for option, roi in question["options"].items():
            raw = _inner_crop(gray, roi)
            local = _inner_crop(equalized, roi)
            rows.append({
                "question_no": str(question["question_no"]),
                "option": str(option),
                "raw_mean_intensity": f"{float(np.mean(raw)):.3f}",
                "raw_std_intensity": f"{float(np.std(raw)):.3f}",
                "raw_dark_ratio": f"{float(np.mean(raw < threshold)):.6f}",
                "clahe_mean_intensity": f"{float(np.mean(local)):.3f}",
                "clahe_std_intensity": f"{float(np.std(local)):.3f}",
                "clahe_dark_ratio": f"{float(np.mean(local < threshold)):.6f}",
            })
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Diagnostic-only local contrast comparison.")
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument("--layout", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--threshold", type=int, default=190)
    parser.add_argument("--clip-limit", type=float, default=2.0)
    args = parser.parse_args()
    rows = diagnose_local_contrast(args.image, args.layout, args.threshold, args.clip_limit)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    fields = list(rows[0]) if rows else []
    with args.out.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} diagnostic rows to {args.out}")
    print("Diagnostic only: CLAHE values are not used by production OMR.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
