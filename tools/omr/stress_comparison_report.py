#!/usr/bin/env python3
"""Summarize synthetic raw-vs-CLAHE stress diagnostics.

This is a diagnostic comparator only. It does not classify production answers,
select a threshold, or alter the OMR engine.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
from typing import Iterable

REQUIRED = {
    "scenario", "reference_type", "raw_dark_ratio", "clahe_dark_ratio",
}
COMPARATOR = 0.18  # illustrative only; not a production OMR threshold


def _read_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        missing = REQUIRED - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{path}: missing columns: {', '.join(sorted(missing))}")
        rows = list(reader)
    if not rows:
        raise ValueError(f"{path}: no diagnostic rows")
    for index, row in enumerate(rows, start=2):
        if row["reference_type"] not in {"MARK", "BLANK"}:
            raise ValueError(f"{path}:{index}: invalid reference_type")
        for field in ("raw_dark_ratio", "clahe_dark_ratio"):
            value = float(row[field])
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{path}:{index}: {field} outside [0, 1]")
    return rows


def _metrics(rows: Iterable[dict[str, str]], field: str) -> dict[str, int | float]:
    rows = list(rows)
    marks = [r for r in rows if r["reference_type"] == "MARK"]
    blanks = [r for r in rows if r["reference_type"] == "BLANK"]
    tp = sum(float(r[field]) >= COMPARATOR for r in marks)
    fn = len(marks) - tp
    fp = sum(float(r[field]) >= COMPARATOR for r in blanks)
    tn = len(blanks) - fp
    return {
        "mark_options": len(marks),
        "blank_options": len(blanks),
        "true_positive": tp,
        "false_negative": fn,
        "false_positive": fp,
        "true_negative": tn,
        "diagnostic_mark_sensitivity": round(tp / len(marks), 6) if marks else None,
        "diagnostic_blank_specificity": round(tn / len(blanks), 6) if blanks else None,
        "diagnostic_false_positive_rate": round(fp / len(blanks), 6) if blanks else None,
    }


def summarize(raw_csv: Path, output_dir: Path, clahe_csv: Path | None = None) -> dict:
    raw_rows = _read_rows(raw_csv)
    clahe_rows = _read_rows(clahe_csv or raw_csv)
    if len(raw_rows) != len(clahe_rows):
        raise ValueError("Raw and CLAHE files must have the same number of rows")
    key = lambda r: (r["scenario"], r.get("question_no"), r.get("option"), r["reference_type"])
    raw_map = {key(r): r for r in raw_rows}
    clahe_map = {key(r): r for r in clahe_rows}
    if raw_map.keys() != clahe_map.keys():
        raise ValueError("Raw and CLAHE rows do not describe the same options")

    raw = _metrics(raw_rows, "raw_dark_ratio")
    clahe = _metrics(clahe_rows, "clahe_dark_ratio")
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in raw_rows:
        grouped[row["scenario"]].append(row)

    scenario_rows = []
    for scenario, items in sorted(grouped.items()):
        keys = {key(r) for r in items}
        enhanced = [clahe_map[k] for k in keys]
        raw_m = _metrics(items, "raw_dark_ratio")
        clahe_m = _metrics(enhanced, "clahe_dark_ratio")
        scenario_rows.append({
            "scenario": scenario,
            "reference_mark_options": raw_m["mark_options"],
            "reference_blank_options": raw_m["blank_options"],
            "raw_tp": raw_m["true_positive"],
            "raw_fn": raw_m["false_negative"],
            "raw_fp": raw_m["false_positive"],
            "raw_tn": raw_m["true_negative"],
            "clahe_tp": clahe_m["true_positive"],
            "clahe_fn": clahe_m["false_negative"],
            "clahe_fp": clahe_m["false_positive"],
            "clahe_tn": clahe_m["true_negative"],
        })

    report = {
        "report_type": "SYNTHETIC_DIAGNOSTIC_ONLY",
        "illustrative_comparator": COMPARATOR,
        "comparator_is_production_threshold": False,
        "raw": raw,
        "clahe": clahe,
        "scenario_comparison": scenario_rows,
        "interpretation": (
            "These ratios and comparator counts describe only the supplied synthetic fixtures. "
            "They are not OMR answer decisions, field accuracy estimates, or a basis for changing "
            "production thresholds. Evaluate FIELD scans with an independent human reference."
        ),
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "stress_comparison_summary.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    with (output_dir / "stress_comparison_by_scenario.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=list(scenario_rows[0]))
        writer.writeheader()
        writer.writerows(scenario_rows)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Summarize synthetic OMR stress diagnostics.")
    parser.add_argument("--input", type=Path, required=True, help="Stress matrix CSV")
    parser.add_argument("--output", type=Path, required=True, help="Output directory")
    args = parser.parse_args()
    report = summarize(args.input, args.output)
    print(json.dumps({"raw": report["raw"], "clahe": report["clahe"]}, ensure_ascii=False))
    print("Diagnostic-only comparator; not a production threshold or field performance estimate.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
