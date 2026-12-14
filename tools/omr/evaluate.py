#!/usr/bin/env python3
"""Compare read student answers with the exam key; this does not measure mark-reading accuracy.

Expected answer-key CSV columns:
  sheet_id,question_no,correct_answer
Expected predictions CSV columns:
  sheet_id,question_no,predicted_answer,status,confidence

Allowed statuses: ANSWER, BLANK, MULTIPLE, REVIEW.
Only ANSWER rows are treated as automatically accepted answers. Ambiguous rows
must be emitted as BLANK, MULTIPLE, or REVIEW by the OMR engine.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

VALID_STATUSES = {"ANSWER", "BLANK", "MULTIPLE", "REVIEW"}


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            raise ValueError(f"{path}: CSV has no header")
        return [{(k or "").strip(): (v or "").strip() for k, v in row.items()} for row in reader]


def required(row: dict[str, str], key: str, source: str) -> str:
    value = row.get(key, "").strip()
    if not value:
        raise ValueError(f"{source}: required value '{key}' is missing")
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description="Score OMR-read student answers against the exam key (not OMR mark-reading accuracy).")
    parser.add_argument("--key", required=True, type=Path, help="Reference answer-key CSV")
    parser.add_argument("--predictions", required=True, type=Path, help="OMR predictions CSV")
    parser.add_argument("--out", type=Path, default=Path("omr_evaluation"))
    args = parser.parse_args()

    key_rows = read_csv(args.key)
    pred_rows = read_csv(args.predictions)
    expected: dict[tuple[str, str], str] = {}
    for row in key_rows:
        k = (required(row, "sheet_id", "answer key"), required(row, "question_no", "answer key"))
        answer = required(row, "correct_answer", "answer key").upper()
        if k in expected:
            raise ValueError(f"Duplicate answer-key entry: {k}")
        expected[k] = answer

    predicted: dict[tuple[str, str], dict[str, str]] = {}
    for row in pred_rows:
        k = (required(row, "sheet_id", "predictions"), required(row, "question_no", "predictions"))
        if k in predicted:
            raise ValueError(f"Duplicate prediction entry: {k}")
        status = required(row, "status", "predictions").upper()
        if status not in VALID_STATUSES:
            raise ValueError(f"Invalid status {status!r} for {k}; use {sorted(VALID_STATUSES)}")
        row["status"] = status
        row["predicted_answer"] = row.get("predicted_answer", "").strip().upper()
        predicted[k] = row

    unknown = sorted(set(predicted) - set(expected))
    if unknown:
        raise ValueError(f"Predictions contain {len(unknown)} question(s) absent from answer key: {unknown[:5]}")

    counts = Counter()
    details = []
    for k, correct in expected.items():
        p = predicted.get(k)
        if p is None:
            status, answer, confidence = "MISSING", "", ""
        else:
            status = p["status"]
            answer = p["predicted_answer"]
            confidence = p.get("confidence", "")
        accepted = status == "ANSWER"
        correct_auto = accepted and answer == correct
        wrong_auto = accepted and answer != correct
        counts["total_questions"] += 1
        counts[f"status_{status.lower()}"] += 1
        counts["auto_accepted"] += int(accepted)
        counts["correct_auto"] += int(correct_auto)
        counts["silent_misreads"] += int(wrong_auto)
        counts["sent_for_review_or_unprocessed"] += int(not accepted)
        counts["blank_or_multiple"] += int(status in {"BLANK", "MULTIPLE"})
        details.append({
            "sheet_id": k[0], "question_no": k[1], "correct_answer": correct,
            "predicted_answer": answer, "status": status, "confidence": confidence,
            "correct_auto": str(correct_auto).lower(),
            "silent_misread": str(wrong_auto).lower(),
        })

    total = counts["total_questions"]
    accepted = counts["auto_accepted"]
    summary = {
        "total_questions": total,
        "auto_accepted": accepted,
        "correct_auto": counts["correct_auto"],
        "silent_misreads": counts["silent_misreads"],
        "sent_for_review_or_unprocessed": counts["sent_for_review_or_unprocessed"],
        "blank_or_multiple": counts["blank_or_multiple"],
        "automatic_coverage_pct": round(100 * accepted / total, 2) if total else 0,
        "accuracy_among_auto_accepted_pct": round(100 * counts["correct_auto"] / accepted, 2) if accepted else None,
        "status_counts": {k.removeprefix("status_"): v for k, v in counts.items() if k.startswith("status_")},
        "safety_gate": "FAIL" if counts["silent_misreads"] else "PASS_ON_THIS_TEST_SET",
        "interpretation": "PASS applies only to this supplied test set; it is not production certification."
    }

    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "question_level_results.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(details[0].keys()) if details else [
            "sheet_id", "question_no", "correct_answer", "predicted_answer", "status",
            "confidence", "correct_auto", "silent_misread"])
        writer.writeheader()
        writer.writerows(details)
    (args.out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\nDetailed results: {args.out / 'question_level_results.csv'}")
    print(f"Summary: {args.out / 'summary.json'}")
    return 2 if counts["silent_misreads"] else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
