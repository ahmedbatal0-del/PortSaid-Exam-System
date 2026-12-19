#!/usr/bin/env python3
"""Validate OMR reads against independently adjudicated marks (not the exam key).

Reference CSV columns:
 sheet_id,question_no,reference_status,reference_answer,reference_marked_options,option_labels,dataset_type
Predictions CSV columns:
 sheet_id,question_no,predicted_answer,status,confidence,marked_options
reference_marked_options and marked_options are semicolon-separated option labels.
dataset_type must be SYNTHETIC or FIELD; reports are separated by dataset_type.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

STATUSES = {"ANSWER", "BLANK", "MULTIPLE", "REVIEW"}
DATASETS = {"SYNTHETIC", "FIELD"}


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames:
            raise ValueError(f"{path}: CSV has no header")
        return [{(key or "").strip(): (value or "").strip()
                 for key, value in row.items()} for row in reader]


def required(row: dict[str, str], field: str, source: str) -> str:
    value = row.get(field, "").strip()
    if not value:
        raise ValueError(f"{source}: missing required field '{field}'")
    return value


def options(value: str) -> set[str]:
    return {part.strip().upper() for part in value.split(";") if part.strip()}


def safe_rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 6) if denominator else None


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compare OMR reads with independent human-adjudicated marks.")
    parser.add_argument("--reference", required=True, type=Path,
                        help="Independent human reference marks CSV")
    parser.add_argument("--predictions", required=True, type=Path,
                        help="OMR question predictions CSV")
    parser.add_argument("--out", type=Path, default=Path("omr_validation"))
    args = parser.parse_args()

    references = {}
    sheet_splits: dict[str, str] = {}
    for row in read_csv(args.reference):
        key = (required(row, "sheet_id", "reference"),
               required(row, "question_no", "reference"))
        status = required(row, "reference_status", "reference").upper()
        dataset = required(row, "dataset_type", "reference").upper()
        if status not in STATUSES:
            raise ValueError(f"Invalid reference_status {status!r} for {key}")
        if dataset not in DATASETS:
            raise ValueError(f"dataset_type must be SYNTHETIC or FIELD for {key}")
        row["reference_status"] = status
        row["dataset_type"] = dataset
        row["reference_answer"] = row.get("reference_answer", "").strip().upper()
        row["reference_marked_options"] = ";".join(sorted(options(row.get("reference_marked_options", ""))))
        row["option_labels"] = ";".join(sorted(options(required(row, "option_labels", "reference"))))
        if not row["option_labels"] or not options(row["reference_marked_options"]).issubset(options(row["option_labels"])):
            raise ValueError(f"Invalid option_labels/reference_marked_options for {key}")
        if status == "ANSWER" and row["reference_answer"] not in options(row["option_labels"]):
            raise ValueError(f"reference_answer must be one of option_labels for {key}")
        if status == "ANSWER" and not row["reference_answer"]:
            raise ValueError(f"ANSWER reference requires reference_answer for {key}")
        if status == "ANSWER" and options(row["reference_marked_options"]) != {row["reference_answer"]}:
            raise ValueError(f"ANSWER reference must contain exactly its reference_answer in reference_marked_options for {key}")
        if status == "BLANK" and options(row["reference_marked_options"]):
            raise ValueError(f"BLANK reference cannot contain marked options for {key}")
        if status == "MULTIPLE" and len(options(row["reference_marked_options"])) < 2:
            raise ValueError(f"MULTIPLE reference requires at least two marked options for {key}")
        if status != "ANSWER" and row["reference_answer"]:
            raise ValueError(f"Only ANSWER reference rows may contain reference_answer for {key}")
        split = row.get("split", "").strip().upper()
        if split:
            previous = sheet_splits.setdefault(key[0], split)
            if previous != split:
                raise ValueError(f"Sheet {key[0]} appears in multiple splits: {previous}, {split}")
        if key in references:
            raise ValueError(f"Duplicate reference row: {key}")
        references[key] = row

    predictions = {}
    for row in read_csv(args.predictions):
        key = (required(row, "sheet_id", "predictions"),
               required(row, "question_no", "predictions"))
        status = required(row, "status", "predictions").upper()
        if status not in STATUSES:
            raise ValueError(f"Invalid prediction status {status!r} for {key}")
        row["status"] = status
        row["predicted_answer"] = row.get("predicted_answer", "").strip().upper()
        row["marked_options"] = ";".join(sorted(options(row.get("marked_options", ""))))
        predicted_marks = options(row["marked_options"])
        if status == "ANSWER":
            if not row["predicted_answer"]:
                raise ValueError(f"ANSWER prediction requires predicted_answer for {key}")
            if predicted_marks != {row["predicted_answer"]}:
                raise ValueError(f"ANSWER prediction must mark exactly predicted_answer for {key}")
        elif row["predicted_answer"]:
            raise ValueError(f"Only ANSWER predictions may contain predicted_answer for {key}")
        if status == "BLANK" and predicted_marks:
            raise ValueError(f"BLANK prediction cannot contain marked options for {key}")
        if status == "MULTIPLE" and len(predicted_marks) < 2:
            raise ValueError(f"MULTIPLE prediction requires at least two marked options for {key}")
        if key in predictions:
            raise ValueError(f"Duplicate prediction row: {key}")
        predictions[key] = row

    unknown = sorted(set(predictions) - set(references))
    if unknown:
        raise ValueError(f"Predictions have no independent reference: {unknown[:5]}")
    missing = sorted(set(references) - set(predictions))

    per_dataset = {}
    detail_rows = []
    for dataset in sorted({row["dataset_type"] for row in references.values()}):
        selected = [(key, ref) for key, ref in references.items()
                    if ref["dataset_type"] == dataset]
        counts = Counter()
        status_confusion = Counter()
        option_counts = Counter()
        determinate = 0
        exact = 0
        for key, ref in selected:
            pred = predictions.get(key)
            pstatus = pred["status"] if pred else "MISSING"
            panswer = pred["predicted_answer"] if pred else ""
            refstatus = ref["reference_status"]
            is_determinate = refstatus in {"ANSWER", "BLANK", "MULTIPLE"}
            pred_marks = options(pred.get("marked_options", "")) if pred else set()
            ref_marks = options(ref.get("reference_marked_options", ""))
            matched = (
                pred is not None
                and pstatus == refstatus
                and (
                    refstatus == "REVIEW"
                    or pred_marks == ref_marks
                )
                and (
                    refstatus != "ANSWER"
                    or panswer == ref["reference_answer"]
                )
            )
            counts[f"reference_{refstatus.lower()}"] += 1
            counts[f"prediction_{pstatus.lower()}"] += 1
            status_confusion[f"{refstatus}->{pstatus}"] += 1
            if is_determinate:
                determinate += 1
                exact += int(matched)
            if refstatus != "REVIEW":
                ref_marks = options(ref.get("reference_marked_options", ""))
                pred_marks = options(pred.get("marked_options", "")) if pred else set()
                # Use the full answer-option set declared by the independently reviewed template.
                universe = options(ref["option_labels"])
                for option in universe:
                    truth, guess = option in ref_marks, option in pred_marks
                    option_counts["tp"] += int(truth and guess)
                    option_counts["fp"] += int(not truth and guess)
                    option_counts["fn"] += int(truth and not guess)
                    option_counts["tn"] += int(not truth and not guess)
            detail_rows.append({
                "dataset_type": dataset, "sheet_id": key[0], "question_no": key[1],
                "reference_status": refstatus, "reference_answer": ref["reference_answer"],
                "reference_marked_options": ref["reference_marked_options"],
                "option_labels": ref["option_labels"],
                "predicted_status": pstatus, "predicted_answer": panswer,
                "predicted_marked_options": pred.get("marked_options", "") if pred else "",
                "exact_match": str(matched).lower() if is_determinate else "not_scored",
                "confidence_heuristic": pred.get("confidence", "") if pred else "",
            })
        tp, fp, fn, tn = (option_counts[k] for k in ("tp", "fp", "fn", "tn"))
        per_dataset[dataset] = {
            "reference_questions": len(selected),
            "missing_predictions": sum(1 for key, _ in selected if key not in predictions),
            "determinate_questions": determinate,
            "question_exact_matches": exact,
            "question_exact_match_rate": safe_rate(exact, determinate),
            "question_error_rate": safe_rate(determinate - exact, determinate),
            "status_counts": dict(counts),
            "status_confusion": dict(status_confusion),
            "option_confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
            "option_sensitivity_recall": safe_rate(tp, tp + fn),
            "option_specificity": safe_rate(tn, tn + fp),
            "option_precision": safe_rate(tp, tp + fp),
            "option_f1": safe_rate(2 * tp, 2 * tp + fp + fn),
            "note": "Question exact match is against independent human reading of the student's marks, not the exam answer key. REVIEW references are excluded from exact-match scoring."
        }

    args.out.mkdir(parents=True, exist_ok=True)
    fields = ["dataset_type", "sheet_id", "question_no", "reference_status",
              "reference_answer", "reference_marked_options", "option_labels", "predicted_status",
              "predicted_answer", "predicted_marked_options", "exact_match",
              "confidence_heuristic"]
    with (args.out / "question_level_validation.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(detail_rows)
    summary = {
        "validation_method": "independent_human_mark_reference",
        "dataset_groups_are_separate": True,
        "datasets": per_dataset,
        "missing_prediction_rows": len(missing),
        "unmatched_prediction_rows": len(unknown),
        "confidence_interpretation": "Heuristic engine scores only; no calibration metrics are reported.",
        "limitations": [
            "Option-level metrics require the complete option_labels list plus marked_options from both the independent reference and engine output.",
            "The reference option_labels field must list every available option for each question; this defines true negatives and specificity.",
            "Do not combine SYNTHETIC and FIELD results or treat synthetic tests as field validation.",
            "This report does not assess whether the student's selected answer is academically correct."
        ]
    }
    (args.out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
