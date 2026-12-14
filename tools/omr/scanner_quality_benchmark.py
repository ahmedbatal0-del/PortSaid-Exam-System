#!/usr/bin/env python3
"""Build scanner operational-quality benchmark from FIELD-only metadata.

No image bytes or student identity are read. The report is descriptive and
does not certify a scanner or authorize automatic grading.
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

try:
    from .validate_field_manifest import validate_manifest
except ImportError:
    from validate_field_manifest import validate_manifest

METRIC_FIELDS = (
    "sheet_id", "capture_status", "registration_status",
    "registration_failure_reason", "processing_ms",
    "output_image_width", "output_image_height", "detected_fiducials",
)
CAPTURE = {"RECEIVED", "REJECTED", "FAILED"}
REGISTRATION = {"SUCCESS", "FAILED", "NOT_ATTEMPTED"}
CONDITION_STRATA = (
    "scanner_code", "scanner_model", "dpi", "color_mode", "file_format",
    "compression", "pen_category", "mark_condition", "paper_condition",
    "orientation_condition", "template_id", "template_version", "split",
)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames:
            raise ValueError(f"{path}: missing CSV header")
        return [{(k or "").strip(): (v or "").strip() for k, v in row.items()}
                for row in reader]


def percentile(values: list[int], p: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int((p * len(ordered)) + 0.999999) - 1))
    return ordered[index]


def summarize(rows: list[dict], question_rows: list[dict]) -> dict:
    capture_counts = {status: sum(r["capture_status"] == status for r in rows)
                      for status in sorted(CAPTURE)}
    registration_attempts = [r for r in rows if r["registration_status"] != "NOT_ATTEMPTED"]
    registration_success = sum(r["registration_status"] == "SUCCESS" for r in registration_attempts)
    processing = [int(r["processing_ms"]) for r in rows if r["processing_ms"]]
    dimensions = [
        (int(r["output_image_width"]), int(r["output_image_height"]))
        for r in rows if r["output_image_width"] and r["output_image_height"]
    ]
    fiducial_counts = {str(n): sum(
        r["detected_fiducials"] and int(r["detected_fiducials"]) == n for r in rows
    ) for n in range(5)}
    scored = [r for r in question_rows if r["exact_match"] in {"true", "false"}]
    exact = sum(r["exact_match"] == "true" for r in scored)
    review = sum(r["predicted_status"] in {"REVIEW", "MULTIPLE", "BLANK", "MISSING"}
                 for r in question_rows)
    silent_misreads = sum(
        r["predicted_status"] == "ANSWER" and r["exact_match"] == "false"
        for r in question_rows
    )
    return {
        "sheet_count": len(rows),
        "capture_status_counts": capture_counts,
        "registration_attempt_count": len(registration_attempts),
        "registration_success_count": registration_success,
        "registration_success_rate": round(registration_success / len(registration_attempts), 6)
            if registration_attempts else None,
        "registration_failure_reasons": dict(sorted({
            reason: sum(r["registration_status"] == "FAILED"
                        and r["registration_failure_reason"] == reason for r in rows)
            for reason in {r["registration_failure_reason"] for r in rows
                           if r["registration_failure_reason"]}
        }.items())),
        "processing_ms": {
            "count": len(processing),
            "mean": round(statistics.mean(processing), 2) if processing else None,
            "median": statistics.median(processing) if processing else None,
            "p95_nearest_rank": percentile(processing, 0.95),
        },
        "image_dimensions": {
            "unique_width_height_pairs": [list(pair) for pair in sorted(set(dimensions))],
            "rows_with_dimensions": len(dimensions),
        },
        "detected_fiducial_counts": fiducial_counts,
        "question_validation": {
            "question_count": len(question_rows),
            "scored_question_count": len(scored),
            "exact_match_count": exact,
            "exact_match_rate": round(exact / len(scored), 6) if scored else None,
            "review_or_nonanswer_count": review,
            "review_or_nonanswer_rate": round(review / len(question_rows), 6)
                if question_rows else None,
            "silent_misread_count": silent_misreads,
            "silent_misread_rate": round(silent_misreads / len(question_rows), 6)
                if question_rows else None,
        },
        "interpretation": (
            "Descriptive operational evidence only; no scanner pass/fail threshold or "
            "production certification is inferred."
        ),
    }


def build_benchmark(manifest_path: Path, metrics_path: Path,
                    questions_path: Path, output: Path) -> dict:
    validate_manifest(manifest_path)
    manifest_rows = read_csv(manifest_path)
    metrics_rows = read_csv(metrics_path)
    question_rows = read_csv(questions_path)
    metric_headers = set(metrics_rows[0]) if metrics_rows else set()
    missing = sorted(set(METRIC_FIELDS) - metric_headers)
    extra = sorted(metric_headers - set(METRIC_FIELDS))
    if missing or extra:
        raise ValueError(
            f"Scanner metrics columns invalid; missing={missing}, unexpected columns={extra}"
        )
    if not metrics_rows:
        raise ValueError("Scanner metrics contains no rows")
    if not question_rows:
        raise ValueError("Question validation file contains no FIELD rows")
    if any(r.get("dataset_type") != "FIELD" for r in question_rows):
        raise ValueError("Scanner benchmark accepts FIELD question rows only")

    manifest = {r["sheet_id"]: r for r in manifest_rows}
    metric_by_sheet = {}
    for row in metrics_rows:
        sheet = row["sheet_id"]
        if sheet not in manifest:
            raise ValueError(f"Scanner metrics sheet_id missing from manifest: {sheet}")
        if sheet in metric_by_sheet:
            raise ValueError(f"Duplicate scanner metrics row: {sheet}")
        if row["capture_status"] not in CAPTURE:
            raise ValueError(f"Invalid capture_status for {sheet}")
        if row["registration_status"] not in REGISTRATION:
            raise ValueError(f"Invalid registration_status for {sheet}")
        if row["registration_status"] == "FAILED" and not row["registration_failure_reason"]:
            raise ValueError(f"Registration failure requires reason for {sheet}")
        if row["registration_status"] != "FAILED" and row["registration_failure_reason"]:
            raise ValueError(f"Failure reason only allowed for FAILED registration: {sheet}")
        for field in ("processing_ms", "output_image_width", "output_image_height", "detected_fiducials"):
            if row[field]:
                value = int(row[field])
                if value < 0:
                    raise ValueError(f"{field} cannot be negative for {sheet}")
        if row["detected_fiducials"] and int(row["detected_fiducials"]) > 4:
            raise ValueError(f"detected_fiducials cannot exceed 4 for {sheet}")
        metric_by_sheet[sheet] = row

    unknown_question_sheets = sorted({r["sheet_id"] for r in question_rows}
                                     - set(manifest))
    if unknown_question_sheets:
        raise ValueError(f"Question rows missing from manifest: {unknown_question_sheets[:5]}")
    questions_by_sheet = defaultdict(list)
    for row in question_rows:
        questions_by_sheet[row["sheet_id"]].append(row)

    by_scanner = defaultdict(list)
    for sheet, metric in metric_by_sheet.items():
        meta = manifest[sheet]
        item = dict(metric)
        item["scanner_code"] = meta["scanner_code"]
        item["scanner_model"] = meta["scanner_model"]
        by_scanner[(meta["scanner_code"], meta["scanner_model"])].append(item)

    by_condition = defaultdict(list)
    by_scanner_split = defaultdict(list)
    for sheet, metric in metric_by_sheet.items():
        meta = manifest[sheet]
        item = dict(metric)
        for field in CONDITION_STRATA:
            item[field] = meta[field]
        key = tuple(meta[field] for field in CONDITION_STRATA)
        by_condition[key].append(item)
        by_scanner_split[(meta["scanner_code"], meta["scanner_model"], meta["split"])].append(item)

    report = {
        "report_type": "FIELD_SCANNER_OPERATIONAL_BENCHMARK",
        "manifest_sheet_count": len(manifest_rows),
        "metrics_sheet_count": len(metrics_rows),
        "template_scopes": sorted(
            [{"template_id": template_id, "template_version": version}
             for template_id, version in {
                 (r["template_id"], str(r["template_version"])) for r in manifest_rows
             }],
            key=lambda item: (item["template_id"], item["template_version"]),
        ),
        "sheets_without_metrics": sorted(set(manifest) - set(metric_by_sheet)),
        "overall_descriptive_only": summarize(
            list(metric_by_sheet.values()),
            [q for q in question_rows if q["sheet_id"] in metric_by_sheet],
        ),
        "by_split": {},
        "by_scanner": {},
        "by_scanner_and_split": {},
        "manifest_strata_by_scanner_and_split": {},
        "by_scanner_and_conditions": {},
        "condition_dimensions": list(CONDITION_STRATA),
        "limitations": [
            "Only sheets with scanner metrics are included in scanner summaries.",
            "Question accuracy is against independent human marks, not the academic answer key.",
            "Question rows are joined to scanner data through pseudonymous sheet_id.",
            "The report does not inspect raw images or verify actual scanner hardware settings.",
            "A missing or failed registration is not silently counted as a correct OMR read.",
            "No production approval, automatic grading permission, or pass/fail scanner decision is produced.",
        ],
    }
    for split in ("CALIBRATION", "TEST"):
        items = [r for r in metric_by_sheet.values()
                 if manifest[r["sheet_id"]]["split"] == split]
        if items:
            sheet_ids = {r["sheet_id"] for r in items}
            related_questions = [q for q in question_rows if q["sheet_id"] in sheet_ids]
            report["by_split"][split] = summarize(items, related_questions)

    for (code, model), items in sorted(by_scanner.items()):
        sheet_ids = {r["sheet_id"] for r in items}
        related_questions = [q for q in question_rows if q["sheet_id"] in sheet_ids]
        report["by_scanner"][f"{code} | {model}"] = summarize(items, related_questions)

    for (code, model, split), items in sorted(by_scanner_split.items()):
        sheet_ids = {r["sheet_id"] for r in items}
        related_questions = [q for q in question_rows if q["sheet_id"] in sheet_ids]
        report["by_scanner_and_split"][f"{code} | {model} | {split}"] = summarize(items, related_questions)

    # Preserve the full manifest denominator, including sheets with missing scanner metrics.
    manifest_split_counts = defaultdict(int)
    for meta in manifest_rows:
        manifest_split_counts[(meta["scanner_code"], meta["scanner_model"], meta["split"])] += 1
    for (code, model, split), manifest_count in sorted(manifest_split_counts.items()):
        label = f"{code} | {model} | {split}"
        metrics = report["by_scanner_and_split"].get(label)
        if metrics is None:
            metrics = {}
            report["by_scanner_and_split"][label] = metrics
        metrics["manifest_sheet_count"] = manifest_count
        metrics["metrics_sheet_count"] = sum(
            1 for sheet_id in metric_by_sheet
            if manifest[sheet_id]["scanner_code"] == code
            and manifest[sheet_id]["scanner_model"] == model
            and manifest[sheet_id]["split"] == split
        )
        metrics["missing_metrics_sheet_count"] = (
            manifest_count - metrics["metrics_sheet_count"]
        )

    manifest_strata = defaultdict(lambda: defaultdict(lambda: defaultdict(int)))
    for meta in manifest_rows:
        label = f"{meta['scanner_code']} | {meta['scanner_model']} | {meta['split']}"
        for dimension in CONDITION_STRATA:
            manifest_strata[label][dimension][meta[dimension]] += 1
    report["manifest_strata_by_scanner_and_split"] = {
        label: {
            dimension: dict(sorted(values.items()))
            for dimension, values in dimensions.items()
        }
        for label, dimensions in sorted(manifest_strata.items())
    }

    for key, items in sorted(by_condition.items()):
        label = json.dumps(list(key), ensure_ascii=False)
        sheet_ids = {r["sheet_id"] for r in items}
        related_questions = [q for q in question_rows if q["sheet_id"] in sheet_ids]
        report["by_scanner_and_conditions"][label] = summarize(items, related_questions)

    output.mkdir(parents=True, exist_ok=True)
    (output / "scanner_quality_benchmark.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    with (output / "scanner_quality_benchmark.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        fields = [
            "scanner_code", "scanner_model", "sheet_count", "received_count",
            "rejected_count", "failed_count", "registration_attempt_count",
            "registration_success_count", "registration_success_rate",
            "processing_mean_ms", "processing_median_ms", "processing_p95_ms",
            "question_count", "scored_question_count", "exact_match_count",
            "exact_match_rate", "review_or_nonanswer_count", "review_or_nonanswer_rate",
            "silent_misread_count", "silent_misread_rate",
        ]
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for label, metrics in report["by_scanner"].items():
            code, model = label.split(" | ", 1)
            counts = metrics["capture_status_counts"]
            processing = metrics["processing_ms"]
            q = metrics["question_validation"]
            writer.writerow({
                "scanner_code": code, "scanner_model": model,
                "sheet_count": metrics["sheet_count"],
                "received_count": counts["RECEIVED"],
                "rejected_count": counts["REJECTED"], "failed_count": counts["FAILED"],
                "registration_attempt_count": metrics["registration_attempt_count"],
                "registration_success_count": metrics["registration_success_count"],
                "registration_success_rate": metrics["registration_success_rate"],
                "processing_mean_ms": processing["mean"],
                "processing_median_ms": processing["median"],
                "processing_p95_ms": processing["p95_nearest_rank"],
                "question_count": q["question_count"],
                "scored_question_count": q["scored_question_count"],
                "exact_match_count": q["exact_match_count"],
                "exact_match_rate": q["exact_match_rate"],
                "review_or_nonanswer_count": q["review_or_nonanswer_count"],
                "review_or_nonanswer_rate": q["review_or_nonanswer_rate"],
                "silent_misread_count": q["silent_misread_count"],
                "silent_misread_rate": q["silent_misread_rate"],
            })
    with (output / "scanner_split_benchmark.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        fields = [
            "scanner_code", "scanner_model", "split", "sheet_count",
            "received_count", "rejected_count", "failed_count",
            "registration_attempt_count", "registration_success_count",
            "registration_success_rate", "processing_mean_ms",
            "processing_median_ms", "processing_p95_ms", "question_count",
            "scored_question_count", "exact_match_count", "exact_match_rate",
            "review_or_nonanswer_count", "review_or_nonanswer_rate",
            "silent_misread_count", "silent_misread_rate",
        ]
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for label, metrics in report["by_scanner_and_split"].items():
            code, model, split = label.split(" | ", 2)
            counts = metrics["capture_status_counts"]
            processing = metrics["processing_ms"]
            q = metrics["question_validation"]
            writer.writerow({
                "scanner_code": code, "scanner_model": model, "split": split,
                "sheet_count": metrics["sheet_count"],
                "received_count": counts["RECEIVED"],
                "rejected_count": counts["REJECTED"], "failed_count": counts["FAILED"],
                "registration_attempt_count": metrics["registration_attempt_count"],
                "registration_success_count": metrics["registration_success_count"],
                "registration_success_rate": metrics["registration_success_rate"],
                "processing_mean_ms": processing["mean"],
                "processing_median_ms": processing["median"],
                "processing_p95_ms": processing["p95_nearest_rank"],
                "question_count": q["question_count"],
                "scored_question_count": q["scored_question_count"],
                "exact_match_count": q["exact_match_count"],
                "exact_match_rate": q["exact_match_rate"],
                "review_or_nonanswer_count": q["review_or_nonanswer_count"],
                "review_or_nonanswer_rate": q["review_or_nonanswer_rate"],
                "silent_misread_count": q["silent_misread_count"],
                "silent_misread_rate": q["silent_misread_rate"],
            })
    with (output / "scanner_condition_benchmark.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        fields = list(CONDITION_STRATA) + [
            "sheet_count", "received_count", "rejected_count", "failed_count",
            "registration_attempt_count", "registration_success_count",
            "registration_success_rate", "processing_mean_ms",
            "processing_median_ms", "processing_p95_ms", "question_count",
            "scored_question_count", "exact_match_count", "exact_match_rate",
            "review_or_nonanswer_count", "review_or_nonanswer_rate",
            "silent_misread_count", "silent_misread_rate",
        ]
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for label, metrics in report["by_scanner_and_conditions"].items():
            condition_values = dict(zip(CONDITION_STRATA, json.loads(label)))
            counts = metrics["capture_status_counts"]
            processing = metrics["processing_ms"]
            q = metrics["question_validation"]
            writer.writerow({
                **condition_values, "sheet_count": metrics["sheet_count"],
                "received_count": counts["RECEIVED"],
                "rejected_count": counts["REJECTED"], "failed_count": counts["FAILED"],
                "registration_attempt_count": metrics["registration_attempt_count"],
                "registration_success_count": metrics["registration_success_count"],
                "registration_success_rate": metrics["registration_success_rate"],
                "processing_mean_ms": processing["mean"],
                "processing_median_ms": processing["median"],
                "processing_p95_ms": processing["p95_nearest_rank"],
                "question_count": q["question_count"],
                "scored_question_count": q["scored_question_count"],
                "exact_match_count": q["exact_match_count"],
                "exact_match_rate": q["exact_match_rate"],
                "review_or_nonanswer_count": q["review_or_nonanswer_count"],
                "review_or_nonanswer_rate": q["review_or_nonanswer_rate"],
                "silent_misread_count": q["silent_misread_count"],
                "silent_misread_rate": q["silent_misread_rate"],
            })
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Build FIELD scanner operational benchmark.")
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--metrics", type=Path, required=True)
    parser.add_argument("--questions", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = build_benchmark(args.manifest, args.metrics, args.questions, args.out)
    print(json.dumps({"report_type": report["report_type"],
                      "scanner_count": len(report["by_scanner"]),
                      "sheets_without_metrics": len(report["sheets_without_metrics"])},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
