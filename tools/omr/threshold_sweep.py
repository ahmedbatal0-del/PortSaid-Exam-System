#!/usr/bin/env python3
"""Diagnostic-only OMR dark-pixel threshold sweep against independent marks.

This tool never changes production defaults. Run on a calibration split only;
keep a separate held-out validation split for any candidate threshold.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

try:
    from .engine import analyze_image, load_layout
except ImportError:
    from engine import analyze_image, load_layout


def read_reference(path: Path) -> tuple[str, dict[str, dict[str, str]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    if not rows:
        raise ValueError("Reference CSV is empty")
    datasets = {row.get("dataset_type", "").strip().upper() for row in rows}
    if len(datasets) != 1 or not datasets.issubset({"SYNTHETIC", "FIELD"}):
        raise ValueError("Reference must contain exactly one dataset_type: SYNTHETIC or FIELD")
    refs = {}
    for row in rows:
        q = row["question_no"].strip()
        if q in refs:
            raise ValueError(f"Duplicate reference question: {q}")
        refs[q] = row
    return next(iter(datasets)), refs


def sweep(image: Path, layout_path: Path, reference_path: Path,
          thresholds: list[int], mark_ratio_min: float = 0.18,
          min_margin: float = 0.06) -> dict:
    layout = load_layout(layout_path)
    dataset, refs = read_reference(reference_path)
    results = []
    for threshold in thresholds:
        predictions = analyze_image(image, layout, "THRESHOLD-DIAGNOSTIC",
                                    dark_pixel_threshold=threshold,
                                    mark_ratio_min=mark_ratio_min,
                                    min_margin=min_margin)
        pred_by_q = {row["question_no"]: row for row in predictions}
        tp = fp = fn = tn = exact = determinate = 0
        for q, ref in refs.items():
            pred = pred_by_q.get(q)
            if pred is None:
                continue
            ref_status = ref["reference_status"].strip().upper()
            pred_status = pred["status"].strip().upper()
            ref_marks = {x.strip().upper() for x in ref.get("reference_marked_options", "").split(";") if x.strip()}
            pred_marks = {x.strip().upper() for x in pred.get("marked_options", "").split(";") if x.strip()}
            if ref_status in {"ANSWER", "BLANK", "MULTIPLE"}:
                determinate += 1
                matched = pred_status == ref_status and pred_marks == ref_marks
                if ref_status == "ANSWER":
                    matched = matched and pred["predicted_answer"].strip().upper() == ref.get("reference_answer", "").strip().upper()
                exact += int(matched)
            universe = {x.strip().upper() for x in ref["option_labels"].split(";") if x.strip()}
            for option in universe:
                truth, guess = option in ref_marks, option in pred_marks
                tp += int(truth and guess)
                fp += int(not truth and guess)
                fn += int(truth and not guess)
                tn += int(not truth and not guess)
        results.append({
            "dark_pixel_threshold": threshold,
            "question_exact_matches": exact,
            "determinate_questions": determinate,
            "question_exact_match_rate": round(exact / determinate, 6) if determinate else None,
            "option_tp": tp, "option_fp": fp, "option_fn": fn, "option_tn": tn,
            "option_recall": round(tp / (tp + fn), 6) if tp + fn else None,
            "option_specificity": round(tn / (tn + fp), 6) if tn + fp else None,
        })
    return {
        "dataset_type": dataset,
        "diagnostic_only": True,
        "production_threshold_changed": False,
        "thresholds": results,
        "warning": "Calibration diagnostic only. Do not select or deploy a threshold from this report; validate on an independent held-out dataset.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Diagnostic-only OMR threshold sweep.")
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument("--layout", required=True, type=Path)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--thresholds", default="140,160,180,190,200,210,220")
    parser.add_argument("--mark-ratio-min", type=float, default=0.18)
    parser.add_argument("--min-margin", type=float, default=0.06)
    args = parser.parse_args()
    thresholds = [int(v.strip()) for v in args.thresholds.split(",")]
    if not thresholds or len(set(thresholds)) != len(thresholds) or any(v < 0 or v > 255 for v in thresholds):
        raise ValueError("Thresholds must be unique integers from 0 to 255")
    report = sweep(args.image, args.layout, args.reference, thresholds,
                   args.mark_ratio_min, args.min_margin)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
