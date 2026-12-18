#!/usr/bin/env python3
"""Create FIELD-only, scanner/condition-stratified OMR validation reports.

Input question-level rows must come from tools.omr.validate.py and the manifest
must pass validate_field_manifest.py. Confidence intervals resample group
clusters (e.g. participant/session), not individual questions.
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

try:
    from .validate_field_manifest import validate_manifest
except ImportError:
    from validate_field_manifest import validate_manifest

STRATA = (
    "scanner_code", "scanner_model", "dpi", "color_mode", "file_format",
    "compression", "pen_category", "mark_condition", "paper_condition",
    "orientation_condition", "template_id", "template_version", "split",
)


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames:
            raise ValueError(f"{path}: missing CSV header")
        return [{(k or "").strip(): (v or "").strip() for k, v in row.items()}
                for row in reader]


def cluster_bootstrap(rows: list[dict], repetitions: int = 2000,
                      seed: int = 20261214) -> dict:
    """Percentile CI for exact-match rate, resampling independent manifest clusters."""
    clusters: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        if row["exact_match"] in {"true", "false"}:
            clusters[row["group_split_key"]].append(row)
    if len(clusters) < 2:
        return {
            "lower_95": None, "upper_95": None,
            "cluster_count": len(clusters),
            "method": "cluster percentile bootstrap; unavailable with fewer than 2 clusters",
        }
    names = sorted(clusters)
    rng = random.Random(seed)
    estimates = []
    for _ in range(repetitions):
        selected = [rng.choice(names) for _ in names]
        matched = total = 0
        for name in selected:
            for row in clusters[name]:
                total += 1
                matched += row["exact_match"] == "true"
        if total:
            estimates.append(matched / total)
    estimates.sort()
    low = estimates[int(0.025 * (len(estimates) - 1))]
    high = estimates[int(0.975 * (len(estimates) - 1))]
    return {
        "lower_95": round(low, 6), "upper_95": round(high, 6),
        "cluster_count": len(clusters),
        "method": "95% percentile cluster bootstrap, resampling group_split_key clusters",
        "repetitions": repetitions, "seed": seed,
    }


def summarize_group(rows: list[dict], repetitions: int, seed: int) -> dict:
    scored = [r for r in rows if r["exact_match"] in {"true", "false"}]
    matched = sum(r["exact_match"] == "true" for r in scored)
    tp = fp = fn = tn = 0
    for row in rows:
        # An ambiguous human reference cannot define TP/FP/FN/TN.
        if row["reference_status"] == "REVIEW":
            continue
        reference = {x for x in row["reference_marked_options"].split(";") if x}
        predicted = {x for x in row["predicted_marked_options"].split(";") if x}
        universe = {x for x in row["option_labels"].split(";") if x}
        for option in universe:
            truth, guess = option in reference, option in predicted
            tp += truth and guess
            fp += (not truth) and guess
            fn += truth and (not guess)
            tn += (not truth) and (not guess)
    rate = matched / len(scored) if scored else None
    return {
        "question_count": len(rows),
        "scored_question_count": len(scored),
        "question_exact_matches": matched,
        "question_exact_match_rate": round(rate, 6) if rate is not None else None,
        "question_exact_match_cluster_ci_95": cluster_bootstrap(rows, repetitions, seed),
        "option_confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
        "option_sensitivity_recall": round(tp / (tp + fn), 6) if tp + fn else None,
        "option_specificity": round(tn / (tn + fp), 6) if tn + fp else None,
        "option_precision": round(tp / (tp + fp), 6) if tp + fp else None,
        "option_f1": round(2 * tp / (2 * tp + fp + fn), 6) if 2 * tp + fp + fn else None,
        "review_reference_count": sum(r["reference_status"] == "REVIEW" for r in rows),
        "missing_prediction_count": sum(r["predicted_status"] == "MISSING" for r in rows),
    }


def build_report(question_csv: Path, manifest_csv: Path, output: Path,
                 repetitions: int = 2000, seed: int = 20261214) -> dict:
    manifest_validation = validate_manifest(manifest_csv)
    manifest_rows = read_rows(manifest_csv)
    by_sheet = {row["sheet_id"]: row for row in manifest_rows}
    questions = read_rows(question_csv)
    if not questions:
        raise ValueError("Question validation CSV contains no rows")
    if any(row.get("dataset_type") != "FIELD" for row in questions):
        raise ValueError("Stratified report accepts FIELD rows only; do not mix SYNTHETIC data")
    enriched = []
    unknown = []
    for row in questions:
        sheet_id = row.get("sheet_id", "")
        meta = by_sheet.get(sheet_id)
        if meta is None:
            unknown.append(sheet_id)
            continue
        item = dict(row)
        item.update({field: meta[field] for field in STRATA})
        item["group_split_key"] = meta["group_split_key"]
        enriched.append(item)
    if unknown:
        raise ValueError(f"Question rows missing from manifest: {sorted(set(unknown))[:5]}")
    if not enriched:
        raise ValueError("No matched FIELD question rows")

    overall = summarize_group(enriched, repetitions, seed)
    split_groups: dict[str, list[dict]] = defaultdict(list)
    for row in enriched:
        split_groups[row["split"]].append(row)
    by_split = {
        split: summarize_group(items, repetitions, seed)
        for split, items in sorted(split_groups.items())
    }
    stratified = {}
    for field in STRATA:
        groups: dict[str, list[dict]] = defaultdict(list)
        for row in enriched:
            groups[row[field]].append(row)
        stratified[field] = {
            value: summarize_group(items, repetitions, seed)
            for value, items in sorted(groups.items())
        }

    report = {
        "report_type": "FIELD_ONLY_STRATIFIED_VALIDATION",
        "manifest_validation": manifest_validation,
        "overall_descriptive_only": overall,
        "by_split": by_split,
        "stratified_by": stratified,
        "interpretation": [
            "Results are FIELD-only and are joined by pseudonymous sheet_id.",
            "Exact-match confidence intervals resample group_split_key clusters, not individual questions.",
            "If group_split_key is not a valid independent participant/session cluster, the interval is not valid.",
            "Strata with very small counts are descriptive and should not be used for broad claims.",
            "Use CALIBRATION for development only. TEST results must remain held out until the engine and thresholds are frozen; do not tune from TEST.",
            "The combined overall_descriptive_only section is descriptive and must not be used to select thresholds; consult by_split and keep TEST sealed.",
            "Confidence scores are not calibrated probabilities.",
        ],
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / "field_stratified_summary.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    fields = ["stratum", "value", "question_count", "scored_question_count",
              "question_exact_matches", "question_exact_match_rate",
              "ci95_lower", "ci95_upper", "cluster_count",
              "tp", "fp", "fn", "tn", "option_sensitivity_recall",
              "option_specificity", "option_precision", "option_f1",
              "review_reference_count", "missing_prediction_count"]
    with (output / "field_stratified_summary.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        groups = [("OVERALL_DESCRIPTIVE_ONLY", "ALL", overall)]
        groups.extend(("SPLIT", value, metrics) for value, metrics in by_split.items())
        for field, values in stratified.items():
            groups.extend((field, value, metrics) for value, metrics in values.items())
        for field, value, metrics in groups:
            ci = metrics["question_exact_match_cluster_ci_95"]
            confusion = metrics["option_confusion"]
            writer.writerow({
                "stratum": field, "value": value,
                "question_count": metrics["question_count"],
                "scored_question_count": metrics["scored_question_count"],
                "question_exact_matches": metrics["question_exact_matches"],
                "question_exact_match_rate": metrics["question_exact_match_rate"],
                "ci95_lower": ci["lower_95"], "ci95_upper": ci["upper_95"],
                "cluster_count": ci["cluster_count"],
                **confusion,
                "option_sensitivity_recall": metrics["option_sensitivity_recall"],
                "option_specificity": metrics["option_specificity"],
                "option_precision": metrics["option_precision"],
                "option_f1": metrics["option_f1"],
                "review_reference_count": metrics["review_reference_count"],
                "missing_prediction_count": metrics["missing_prediction_count"],
            })
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Create FIELD-only stratified OMR report.")
    parser.add_argument("--questions", type=Path, required=True,
                        help="question_level_validation.csv from validate.py")
    parser.add_argument("--manifest", type=Path, required=True,
                        help="metadata-only FIELD manifest CSV")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--bootstrap-repetitions", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=20261214)
    args = parser.parse_args()
    if args.bootstrap_repetitions < 100:
        raise ValueError("--bootstrap-repetitions must be at least 100")
    report = build_report(args.questions, args.manifest, args.out,
                          args.bootstrap_repetitions, args.seed)
    print(json.dumps({"report_type": report["report_type"],
                      "overall_descriptive_only": report["overall_descriptive_only"],
                      "by_split": {
                          split: {
                              "question_count": metrics["question_count"],
                              "question_exact_match_rate": metrics["question_exact_match_rate"],
                          }
                          for split, metrics in report["by_split"].items()
                      }}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
