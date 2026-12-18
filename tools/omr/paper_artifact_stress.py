#!/usr/bin/env python3
"""Diagnostic-only OMR stress fixtures for paper/scan artifacts.

Measures raw and CLAHE dark-pixel ratios; does not classify answers or alter
production thresholds. All cases are synthetic and deterministic.
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

import cv2
import numpy as np

WIDTH, HEIGHT = 900, 1200
CENTERS_X = (180, 360, 540, 720)
ROW_START, ROW_STEP = 100, 105
RADIUS = 29
INNER_RADIUS = 17
THRESHOLD = 190
MARK_RATIO_REFERENCE = 0.18  # diagnostic comparator only; not a production threshold

CASES = (
    ("blank_clean", "BLANK", None, 0.0, "none"),
    ("blank_speckle_1pct", "BLANK", None, 0.01, "none"),
    ("blank_speckle_3pct", "BLANK", None, 0.03, "none"),
    ("blank_speckle_6pct", "BLANK", None, 0.06, "none"),
    ("blank_streak", "BLANK", None, 0.0, "streak"),
    ("blank_uneven_shading", "BLANK", None, 0.0, "shading"),
    ("faint_190_clean", "MARK", 190, 0.0, "none"),
    ("faint_190_speckle_3pct", "MARK", 190, 0.03, "none"),
    ("faint_180_shading", "MARK", 180, 0.0, "shading"),
)


def _dark_ratio(image: np.ndarray, x: int, y: int) -> float:
    crop = image[y-INNER_RADIUS:y+INNER_RADIUS+1,
                 x-INNER_RADIUS:x+INNER_RADIUS+1]
    return float(np.mean(crop < THRESHOLD))


def generate(output: Path, seed: int = 20261214) -> list[dict[str, str]]:
    rng = np.random.default_rng(seed)
    image = np.full((HEIGHT, WIDTH), 248, dtype=np.uint8)
    layout: list[tuple[int, str, str, int | None, float, str]] = []

    for index, (name, ref_type, mark_intensity, speckle_rate, artifact) in enumerate(CASES):
        y = ROW_START + index * ROW_STEP
        for x in CENTERS_X:
            cv2.circle(image, (x, y), RADIUS, 20, 2, lineType=cv2.LINE_AA)

        if mark_intensity is not None:
            cv2.circle(image, (CENTERS_X[1], y), INNER_RADIUS,
                       int(mark_intensity), -1, lineType=cv2.LINE_AA)

        # Dust/pencil debris: random small dark particles within each bubble.
        if speckle_rate:
            for x in CENTERS_X:
                for _ in range(int(round((2 * INNER_RADIUS + 1) ** 2 * speckle_rate))):
                    dx = int(rng.integers(-INNER_RADIUS, INNER_RADIUS + 1))
                    dy = int(rng.integers(-INNER_RADIUS, INNER_RADIUS + 1))
                    if dx * dx + dy * dy <= INNER_RADIUS * INNER_RADIUS:
                        cv2.circle(image, (x + dx, y + dy), 1,
                                   int(rng.integers(35, 150)), -1)

        if artifact == "streak":
            cv2.line(image, (CENTERS_X[0] - 17, y + 5),
                     (CENTERS_X[-1] + 17, y + 5), 125, 2, cv2.LINE_AA)

        if artifact == "shading":
            y0, y1 = y - 38, y + 39
            gradient = np.linspace(0, 42, WIDTH, dtype=np.float32)[None, :]
            band = image[y0:y1, :].astype(np.float32) - gradient
            image[y0:y1, :] = np.clip(band, 0, 255).astype(np.uint8)

        layout.append((index + 1, name, ref_type, mark_intensity, speckle_rate, artifact))

    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(image)
    rows: list[dict[str, str]] = []
    for question_no, name, ref_type, intensity, speckle, artifact in layout:
        for option_index, x in enumerate(CENTERS_X):
            raw_ratio = _dark_ratio(image, x, ROW_START + (question_no - 1) * ROW_STEP)
            clahe_ratio = _dark_ratio(enhanced, x, ROW_START + (question_no - 1) * ROW_STEP)
            is_mark = ref_type == "MARK" and option_index == 1
            rows.append({
                "scenario": name,
                "question_no": str(question_no),
                "option": "ABCD"[option_index],
                "reference_type": "MARK" if is_mark else "BLANK",
                "nominal_mark_intensity": "" if intensity is None else str(intensity),
                "speckle_rate": f"{speckle:.3f}",
                "artifact": artifact,
                "raw_dark_ratio": f"{raw_ratio:.6f}",
                "clahe_dark_ratio": f"{clahe_ratio:.6f}",
                "raw_above_reference_018": str(raw_ratio >= MARK_RATIO_REFERENCE).lower(),
                "clahe_above_reference_018": str(clahe_ratio >= MARK_RATIO_REFERENCE).lower(),
            })

    output.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(output / "paper_artifact_stress.png"), image):
        raise RuntimeError("Could not write paper artifact fixture")
    with (output / "paper_artifact_stress.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Synthetic paper/scan artifact diagnostics.")
    parser.add_argument("--out", type=Path, default=Path("reports/omr/paper-artifact-stress"))
    parser.add_argument("--seed", type=int, default=20261214)
    args = parser.parse_args()
    rows = generate(args.out, args.seed)
    marked = [r for r in rows if r["reference_type"] == "MARK"]
    blanks = [r for r in rows if r["reference_type"] == "BLANK"]
    raw_fp = sum(r["raw_above_reference_018"] == "true" for r in blanks)
    clahe_fp = sum(r["clahe_above_reference_018"] == "true" for r in blanks)
    raw_tp = sum(r["raw_above_reference_018"] == "true" for r in marked)
    clahe_tp = sum(r["clahe_above_reference_018"] == "true" for r in marked)
    print(f"Diagnostic comparisons only: blank flags raw={raw_fp}/{len(blanks)}, "
          f"CLAHE={clahe_fp}/{len(blanks)}; marked flags raw={raw_tp}/{len(marked)}, "
          f"CLAHE={clahe_tp}/{len(marked)}.")
    print("The 0.18 comparator is illustrative, not a production OMR decision threshold.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
