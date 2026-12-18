#!/usr/bin/env python3
"""FIELD-only OMR threshold grid evaluation on the CALIBRATION split.

This tool reports candidate performance; it never chooses or writes production
thresholds. Images remain local and are read from a caller-supplied directory.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

import cv2

try:
    from .engine import classify_scores, load_layout, roi_ink_ratio
    from .validate_field_manifest import validate_manifest
except ImportError:
    from engine import classify_scores, load_layout, roi_ink_ratio
    from validate_field_manifest import validate_manifest


REFERENCE_FIELDS = {
    "sheet_id", "question_no", "reference_status", "reference_answer",
    "reference_marked_options", "option_labels", "dataset_type",
}
ALLOWED_STATUSES = {"ANSWER", "BLANK", "MULTIPLE", "REVIEW"}
DEFAULT_DARK_THRESHOLDS = (130, 150, 170, 190, 210, 230)
DEFAULT_MARK_RATIOS = (0.08, 0.12, 0.16, 0.20, 0.24, 0.28, 0.32)
DEFAULT_MARGINS = (0.02, 0.04, 0.06, 0.08, 0.10, 0.12)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames:
            raise ValueError(f"{path}: missing CSV header")
        return [{(k or "").strip(): (v or "").strip() for k, v in row.items()}
                for row in reader]


def parse_grid(value: str, kind: str) -> tuple:
    try:
        numbers = tuple(float(part.strip()) for part in value.split(",") if part.strip())
    except ValueError as exc:
        raise ValueError(f"Invalid {kind} grid: {value}") from exc
    if not numbers:
        raise ValueError(f"{kind} grid cannot be empty")
    if len(set(numbers)) != len(numbers):
        raise ValueError(f"{kind} grid contains duplicate values")
    if kind == "dark-threshold":
        if any(not number.is_integer() or not 0 <= number <= 255 for number in numbers):
            raise ValueError("dark-threshold values must be integers from 0 to 255")
        return tuple(int(number) for number in numbers)
    if any(not 0 <= number <= 1 for number in numbers):
        raise ValueError(f"{kind} values must be between 0 and 1")
    return numbers


def load_references(path: Path, calibration_sheets: set[str]) -> dict:
    rows = read_csv(path)
    headers = set(rows[0]) if rows else set()
    allowed = REFERENCE_FIELDS | {"split"}
    missing = sorted(REFERENCE_FIELDS - headers)
    extra = sorted(headers - allowed)
    if missing or extra:
        raise ValueError(
            f"Reference CSV columns invalid; missing={missing}, unexpected columns={extra}"
        )
    references = {}
    for row in rows:
        if row["dataset_type"].upper() != "FIELD":
            raise ValueError("Calibration accepts FIELD reference rows only; SYNTHETIC is prohibited")
        sheet = row["sheet_id"]
        declared_split = row.get("split", "").upper()
        if declared_split and declared_split != "CALIBRATION":
            raise ValueError(f"Reference split must be CALIBRATION, not {declared_split}, for {sheet}")
        if sheet not in calibration_sheets:
            raise ValueError(f"Reference sheet is not in the CALIBRATION split: {sheet}")
        status = row["reference_status"].upper()
        if status not in ALLOWED_STATUSES:
            raise ValueError(f"Invalid reference status for {sheet}/{row['question_no']}")
        labels = {v.strip().upper() for v in row["option_labels"].split(";") if v.strip()}
        marks = {v.strip().upper() for v in row["reference_marked_options"].split(";") if v.strip()}
        answer = row["reference_answer"].strip().upper()
        if not labels or not marks.issubset(labels):
            raise ValueError(f"Invalid option labels/marks for {sheet}/{row['question_no']}")
        if status == "ANSWER" and (answer not in labels or marks != {answer}):
            raise ValueError(f"ANSWER reference must identify exactly one marked answer for {sheet}/{row['question_no']}")
        if status == "BLANK" and (answer or marks):
            raise ValueError(f"BLANK reference cannot contain marks or answer for {sheet}/{row['question_no']}")
        if status == "MULTIPLE" and (answer or len(marks) < 2):
            raise ValueError(f"MULTIPLE reference requires two or more marks and no answer for {sheet}/{row['question_no']}")
        if status == "REVIEW" and answer:
            raise ValueError(f"REVIEW reference cannot contain a reference answer for {sheet}/{row['question_no']}")
        key = (sheet, row["question_no"])
        if key in references:
            raise ValueError(f"Duplicate reference row: {key}")
        references[key] = {
            "status": status, "answer": answer, "marks": marks, "labels": labels,
        }
    if not references:
        raise ValueError("No independent FIELD reference rows were supplied")
    return references


def score_candidate(question_features: list[dict], references: dict,
                    preprocessing: str, dark_threshold: int,
                    mark_ratio: float, margin: float) -> dict:
    counts = Counter()
    option = Counter()
    exact_total = exact = determinate = review_total = 0
    for item in question_features:
        key = (item["sheet_id"], item["question_no"])
        ref = references[key]
        scores = item["ratios"][(preprocessing, dark_threshold)]
        status, answer, _heuristic = classify_scores(scores, mark_ratio, margin)
        marked = {name for name, value in scores.items() if value >= mark_ratio}
        counts[f"predicted_{status.lower()}"] += 1
        # Production review queue includes every non-ANSWER outcome.
        review_total += int(status != "ANSWER")
        is_determinate = ref["status"] != "REVIEW"
        if is_determinate:
            determinate += 1
            exact += int(
                status == ref["status"]
                and marked == ref["marks"]
                and (ref["status"] != "ANSWER" or answer == ref["answer"])
            )
        else:
            counts["reference_review_excluded"] += 1
        if ref["status"] != "REVIEW":
            for label in ref["labels"]:
                truth, guess = label in ref["marks"], label in marked
                option["tp"] += int(truth and guess)
                option["fp"] += int(not truth and guess)
                option["fn"] += int(truth and not guess)
                option["tn"] += int(not truth and not guess)
    tp, fp, fn, tn = (option[k] for k in ("tp", "fp", "fn", "tn"))
    return {
        "preprocessing": preprocessing,
        "dark_pixel_threshold": dark_threshold,
        "mark_ratio_min": mark_ratio,
        "min_margin": margin,
        "question_count": len(question_features),
        "determinate_question_count": determinate,
        "question_exact_match_count": exact,
        "question_exact_match_rate": round(exact / determinate, 6) if determinate else None,
        "question_error_rate": round((determinate - exact) / determinate, 6) if determinate else None,
        "human_review_queue_count": review_total,
        "human_review_queue_rate": round(review_total / len(question_features), 6) if question_features else None,
        "option_confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
        "option_sensitivity": round(tp / (tp + fn), 6) if tp + fn else None,
        "option_specificity": round(tn / (tn + fp), 6) if tn + fp else None,
        "option_precision": round(tp / (tp + fp), 6) if tp + fp else None,
        "option_f1": round(2 * tp / (2 * tp + fp + fn), 6) if 2 * tp + fp + fn else None,
        "option_false_positive_rate": round(fp / (fp + tn), 6) if fp + tn else None,
    }


def calibrate(manifest_path: Path, references_path: Path, scans_dir: Path,
              layout_path: Path, output_dir: Path, dark_grid: tuple,
              mark_grid: tuple, margin_grid: tuple,
              preprocessings: tuple = ("raw", "clahe")) -> dict:
    manifest_validation = validate_manifest(manifest_path)
    manifest_rows = read_csv(manifest_path)
    calibration_rows = [row for row in manifest_rows if row["split"].upper() == "CALIBRATION"]
    if not calibration_rows:
        raise ValueError("Manifest contains no CALIBRATION FIELD sheets")
    template_versions = {(r["template_id"], r["template_version"]) for r in calibration_rows}
    if len(template_versions) != 1:
        raise ValueError("This calibration version requires exactly one template_id/template_version")
    calibration_sheets = {r["sheet_id"] for r in calibration_rows}
    references = load_references(references_path, calibration_sheets)
    layout = load_layout(layout_path)
    layout_questions = {str(q["question_no"]): q for q in layout["questions"]}
    if len(layout_questions) != len(layout["questions"]):
        raise ValueError("Layout contains duplicate question_no values")
    expected_questions = set(layout_questions)
    by_sheet = {}
    for (sheet, question_no), reference in references.items():
        if question_no not in expected_questions:
            raise ValueError(f"Reference question is absent from template layout: {sheet}/{question_no}")
        if set(reference["labels"]) != set(layout_questions[question_no]["options"]):
            raise ValueError(f"Reference option labels do not match layout for {sheet}/{question_no}")
        by_sheet.setdefault(sheet, set()).add(question_no)
    for sheet in calibration_sheets:
        if by_sheet.get(sheet, set()) != expected_questions:
            raise ValueError(f"Reference rows do not cover every template question for sheet {sheet}")

    if not preprocessings or any(mode not in {"raw", "clahe"} for mode in preprocessings):
        raise ValueError("preprocessing must contain raw and/or clahe only")
    if len(set(preprocessings)) != len(preprocessings):
        raise ValueError("preprocessing contains duplicate modes")

    features = []
    clahe_operator = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    for sheet in sorted(calibration_sheets):
        image_path = scans_dir / f"{sheet}.png"
        if not image_path.is_file():
            image_path = scans_dir / f"{sheet}.tif"
        if not image_path.is_file():
            image_path = scans_dir / f"{sheet}.jpg"
        image = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
        if image is None:
            raise ValueError(f"Cannot read aligned scan for calibration sheet {sheet}")
        image_variants = {"raw": image}
        if "clahe" in preprocessings:
            image_variants["clahe"] = clahe_operator.apply(image)
        for question_no in sorted(expected_questions, key=lambda x: (len(x), x)):
            question = layout_questions[question_no]
            ratio_by_mode_threshold = {}
            for mode in preprocessings:
                for threshold in dark_grid:
                    ratio_by_mode_threshold[(mode, threshold)] = {
                        str(option): roi_ink_ratio(image_variants[mode], roi, threshold)
                        for option, roi in question["options"].items()
                    }
            features.append({
                "sheet_id": sheet, "question_no": question_no,
                "ratios": ratio_by_mode_threshold,
            })

    results = [
        score_candidate(features, references, mode, dark, mark, margin)
        for mode in preprocessings
        for dark in dark_grid for mark in mark_grid for margin in margin_grid
    ]
    output_dir.mkdir(parents=True, exist_ok=True)
    fields = list(results[0])
    with (output_dir / "calibration_candidate_grid.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for row in results:
            rendered = dict(row)
            rendered["option_confusion"] = json.dumps(row["option_confusion"], sort_keys=True)
            writer.writerow(rendered)
    summary = {
        "report_type": "FIELD_CALIBRATION_GRID_ONLY",
        "dataset_type": "FIELD",
        "split_used": "CALIBRATION",
        "test_split_read_or_scored": False,
        "manifest_validation": manifest_validation,
        "template_id": next(iter(template_versions))[0],
        "template_version": next(iter(template_versions))[1],
        "calibration_sheet_count": len(calibration_sheets),
        "reference_question_count": len(references),
        "candidate_count": len(results),
        "candidate_grid": {
            "preprocessing": list(preprocessings),
            "clahe_clip_limit": 2.0 if "clahe" in preprocessings else None,
            "clahe_tile_grid_size": [8, 8] if "clahe" in preprocessings else None,
            "dark_pixel_threshold": list(dark_grid),
            "mark_ratio_min": list(mark_grid),
            "min_margin": list(margin_grid),
        },
        "candidate_results_file": "calibration_candidate_grid.csv",
        "production_thresholds_changed": False,
        "automatic_candidate_selection": False,
        "confidence_interpretation": "Engine margin remains a heuristic, not a calibrated probability.",
        "limitations": [
            "Only pre-aligned local FIELD scans from CALIBRATION are read; TEST sheets are not opened.",
            "All calibration scans must use one template version and be registered before this tool is run.",
            "REVIEW human-reference rows are excluded from exact-match and option confusion metrics.",
            "Candidate grid is exploratory; it does not establish production accuracy or select a threshold.",
            "Final candidate selection requires a predeclared risk policy, adequate independent sample size, and separate untouched TEST evaluation.",
            "Raw student images and reference files must remain in an approved secure university location and must not be committed to GitHub.",
        ],
    }
    (output_dir / "calibration_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="FIELD CALIBRATION-only OMR threshold grid; no automatic selection.")
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--references", type=Path, required=True)
    parser.add_argument("--scans-dir", type=Path, required=True,
                        help="Secure local directory containing pre-aligned sheet_id.png/tif/jpg scans")
    parser.add_argument("--layout", type=Path, required=True,
                        help="Reviewed layout JSON for the single template version in this calibration set")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--dark-thresholds", default="130,150,170,190,210,230")
    parser.add_argument("--mark-ratios", default="0.08,0.12,0.16,0.20,0.24,0.28,0.32")
    parser.add_argument("--margins", default="0.02,0.04,0.06,0.08,0.10,0.12")
    parser.add_argument("--preprocessing", default="raw,clahe",
                        help="Comma-separated experimental variants: raw,clahe")
    args = parser.parse_args()
    summary = calibrate(
        args.manifest, args.references, args.scans_dir, args.layout, args.out,
        parse_grid(args.dark_thresholds, "dark-threshold"),
        parse_grid(args.mark_ratios, "mark-ratio"),
        parse_grid(args.margins, "margin"),
        tuple(part.strip().lower() for part in args.preprocessing.split(",") if part.strip()),
    )
    print(json.dumps({k: summary[k] for k in (
        "report_type", "split_used", "calibration_sheet_count",
        "reference_question_count", "candidate_count",
        "production_thresholds_changed", "automatic_candidate_selection",
    )}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
