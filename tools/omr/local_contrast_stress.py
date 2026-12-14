#!/usr/bin/env python3
"""Generate a diagnostic-only stress matrix for faint marks and blank noise.

No answers are classified and no production OMR thresholds are changed.
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

import cv2
import numpy as np


WIDTH, HEIGHT = 800, 1600
CENTERS_X = (160, 320, 480, 640)
ROW_START, ROW_STEP = 90, 100
RADIUS = 27
INTENSITIES = (230, 220, 210, 200, 190, 180, 170)
SCENARIOS = (
    ("blank_clean", None, 0.0),
    ("blank_noise_3", None, 3.0),
    ("blank_noise_8", None, 8.0),
    ("blank_noise_15", None, 15.0),
    *((f"faint_gray_{value}", value, 0.0) for value in INTENSITIES),
    *((f"faint_gray_{value}_noise8", value, 8.0) for value in (220, 200, 180)),
)


def _inner_ratio(image: np.ndarray, x: int, y: int, threshold: int) -> float:
    half = 16
    crop = image[y-half:y+half+1, x-half:x+half+1]
    return float(np.mean(crop < threshold))


def run_diagnostics(output: Path, threshold: int = 190, seed: int = 20261214) -> list[dict[str, str]]:
    if not 0 <= threshold <= 255:
        raise ValueError("threshold must be between 0 and 255")
    rng = np.random.default_rng(seed)
    image = np.full((HEIGHT, WIDTH), 255, dtype=np.uint8)
    layout_rows = []
    for index, (name, intensity, noise_sd) in enumerate(SCENARIOS):
        y = ROW_START + index * ROW_STEP
        for x in CENTERS_X:
            cv2.circle(image, (x, y), RADIUS, 0, 2, lineType=cv2.LINE_AA)
        if intensity is not None:
            cv2.circle(image, (CENTERS_X[1], y), 16, int(intensity), -1, lineType=cv2.LINE_AA)
        if noise_sd:
            y0, y1 = y - 38, y + 39
            noise = rng.normal(0.0, noise_sd, size=image[y0:y1, :].shape)
            noisy = np.clip(image[y0:y1, :].astype(np.float32) + noise, 0, 255)
            image[y0:y1, :] = noisy.astype(np.uint8)
        layout_rows.append((index + 1, name, y, intensity, noise_sd))

    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    equalized = clahe.apply(image)
    rows = []
    for question_no, name, y, intensity, noise_sd in layout_rows:
        for option_index, x in enumerate(CENTERS_X):
            raw = _inner_ratio(image, x, y, threshold)
            local = _inner_ratio(equalized, x, y, threshold)
            is_marked = option_index == 1 and intensity is not None
            rows.append({
                "scenario": name,
                "question_no": str(question_no),
                "option": "ABCD"[option_index],
                "reference_type": "MARK" if is_marked else "BLANK",
                "nominal_mark_intensity": "" if intensity is None else str(intensity),
                "noise_sd": f"{noise_sd:.1f}",
                "raw_dark_ratio": f"{raw:.6f}",
                "clahe_dark_ratio": f"{local:.6f}",
                "raw_above_018": str(raw >= 0.18).lower(),
                "clahe_above_018": str(local >= 0.18).lower(),
            })
    output.mkdir(parents=True, exist_ok=True)
    image_path = output / "local_contrast_stress_matrix.png"
    csv_path = output / "local_contrast_stress_matrix.csv"
    if not cv2.imwrite(str(image_path), image):
        raise RuntimeError("Could not write diagnostic image")
    with csv_path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Diagnostic-only faint-mark/noise stress matrix.")
    parser.add_argument("--out", type=Path, default=Path("reports/omr/local-contrast-stress"))
    parser.add_argument("--threshold", type=int, default=190)
    args = parser.parse_args()
    rows = run_diagnostics(args.out, args.threshold)
    marked = [row for row in rows if row["reference_type"] == "MARK"]
    blanks = [row for row in rows if row["reference_type"] == "BLANK"]
    print(f"Generated {len(rows)} option measurements: {len(marked)} marked, {len(blanks)} blank.")
    print("Diagnostic ratios only; the 0.18 comparison is illustrative and is not an OMR decision.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
