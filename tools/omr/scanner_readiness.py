#!/usr/bin/env python3
"""Evaluate FIELD scanner TEST results against explicitly approved university criteria.

This tool never invents thresholds and never grants production authorization.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

RATE_FIELDS = ("min_registration_success_rate", "max_review_or_nonanswer_rate")
STRATA_FIELDS = {
    "scanner_code", "scanner_model", "dpi", "color_mode", "file_format",
    "compression", "pen_category", "mark_condition", "paper_condition",
    "orientation_condition", "template_id", "template_version", "split",
}


def load_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Cannot read JSON file {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{path}: top-level JSON value must be an object")
    return value


def validate_policy(policy: dict) -> None:
    for field in ("criteria_id", "approved_by", "approval_reference",
                  "approved_at", "template_id", "template_version"):
        if not str(policy.get(field, "")).strip():
            raise ValueError(f"Approved criteria missing required field: {field}")
    try:
        date.fromisoformat(policy["approved_at"][:10])
    except (TypeError, ValueError) as exc:
        raise ValueError("approved_at must begin with an ISO date YYYY-MM-DD") from exc
    entries = policy.get("scanner_criteria")
    if not isinstance(entries, list) or not entries:
        raise ValueError("scanner_criteria must be a non-empty list")
    seen = set()
    for item in entries:
        if not isinstance(item, dict):
            raise ValueError("Each scanner_criteria entry must be an object")
        for field in ("scanner_code", "scanner_model", "min_test_sheets",
                      "min_scored_questions", "max_silent_misreads",
                      "min_sheets_per_stratum", "required_strata", *RATE_FIELDS):
            if field not in item:
                raise ValueError(f"Scanner criteria missing required field: {field}")
        key = (str(item["scanner_code"]), str(item["scanner_model"]))
        if not all(key) or key in seen:
            raise ValueError(f"Invalid or duplicate scanner criteria: {key}")
        seen.add(key)
        for field in ("min_test_sheets", "min_scored_questions", "max_silent_misreads"):
            value = item[field]
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{field} must be an integer")
            if value < (0 if field == "max_silent_misreads" else 1):
                raise ValueError(f"{field} is outside its valid range")
        if (isinstance(item["min_sheets_per_stratum"], bool)
                or not isinstance(item["min_sheets_per_stratum"], int)
                or item["min_sheets_per_stratum"] < 1):
            raise ValueError("min_sheets_per_stratum must be a positive integer")
        strata = item["required_strata"]
        if not isinstance(strata, dict):
            raise ValueError("required_strata must be an object mapping dimensions to required values")
        for dimension, values in strata.items():
            if dimension not in STRATA_FIELDS:
                raise ValueError(f"Unsupported required stratum dimension: {dimension}")
            if not isinstance(values, list) or not values or any(
                not isinstance(value, str) or not value.strip() for value in values
            ):
                raise ValueError(f"required_strata[{dimension}] must be a non-empty list of strings")
        for field in RATE_FIELDS:
            value = item[field]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
                raise ValueError(f"{field} must be a number between 0 and 1")


def not_assessed_report(reason: str) -> dict:
    return {
        "report_type": "FIELD_SCANNER_CRITERIA_ASSESSMENT",
        "overall_status": "NOT_ASSESSED",
        "dataset_type": "FIELD",
        "test_split_only": True,
        "scanner_results": [],
        "authorization": "NOT_GRANTED",
        "reason": reason,
        "interpretation": "No readiness conclusion is possible without complete, valid, university-approved criteria.",
    }


def evaluate_readiness(benchmark: dict, policy: dict | None) -> dict:
    if policy is None:
        return not_assessed_report("No university-approved criteria file was supplied.")
    try:
        validate_policy(policy)
    except ValueError as exc:
        return not_assessed_report(str(exc))
    scopes = benchmark.get("template_scopes", [])
    expected = [{"template_id": policy["template_id"],
                 "template_version": str(policy["template_version"])}]
    if scopes != expected:
        return not_assessed_report(
            "Benchmark template scope does not exactly match approved criteria; "
            f"expected={expected}, found={scopes}"
        )

    by_split = benchmark.get("by_scanner_and_split", {})
    results = []
    for criteria in policy["scanner_criteria"]:
        key = f'{criteria["scanner_code"]} | {criteria["scanner_model"]} | TEST'
        metrics = by_split.get(key)
        checks = []
        if metrics is None:
            checks.append({"criterion": "TEST data exists", "passed": False,
                           "observed": None, "required": "scanner TEST metrics"})
        else:
            q = metrics.get("question_validation", {})
            processing = metrics.get("processing_ms", {})
            observed = {
                "test_sheet_count": metrics.get("manifest_sheet_count", metrics.get("sheet_count")),
                "metrics_sheet_count": metrics.get("metrics_sheet_count", metrics.get("sheet_count")),
                "missing_metrics_sheet_count": metrics.get("missing_metrics_sheet_count", 0),
                "scored_question_count": q.get("scored_question_count"),
                "silent_misread_count": q.get("silent_misread_count"),
                "registration_success_rate": metrics.get("registration_success_rate"),
                "review_or_nonanswer_rate": q.get("review_or_nonanswer_rate"),
                "registration_attempt_count": metrics.get("registration_attempt_count"),
            }
            comparisons = (
                ("all_manifest_sheets_have_metrics",
                 observed["missing_metrics_sheet_count"], 0,
                 lambda a, b: a is not None and a == b),
                ("test_sheet_count", observed["test_sheet_count"],
                 criteria["min_test_sheets"], lambda a, b: a is not None and a >= b),
                ("registration_attempt_count", observed["registration_attempt_count"],
                 criteria["min_test_sheets"], lambda a, b: a is not None and a >= b),
                ("scored_question_count", observed["scored_question_count"],
                 criteria["min_scored_questions"], lambda a, b: a is not None and a >= b),
                ("silent_misread_count", observed["silent_misread_count"],
                 criteria["max_silent_misreads"], lambda a, b: a is not None and a <= b),
                ("registration_success_rate", observed["registration_success_rate"],
                 criteria["min_registration_success_rate"], lambda a, b: a is not None and observed["registration_attempt_count"] > 0 and a >= b),
                ("review_or_nonanswer_rate", observed["review_or_nonanswer_rate"],
                 criteria["max_review_or_nonanswer_rate"], lambda a, b: a is not None and a <= b),
            )
            for name, actual, required, compare in comparisons:
                checks.append({"criterion": name, "observed": actual,
                               "required": required,
                               "passed": bool(compare(actual, required))})
            manifest_strata = benchmark.get(
                "manifest_strata_by_scanner_and_split", {}
            ).get(key, {})
            for dimension, required_values in criteria["required_strata"].items():
                observed_values = manifest_strata.get(dimension, {})
                for required_value in required_values:
                    actual_count = observed_values.get(required_value, 0)
                    minimum = criteria["min_sheets_per_stratum"]
                    checks.append({
                        "criterion": f"stratum:{dimension}:{required_value}",
                        "observed": actual_count,
                        "required": minimum,
                        "passed": actual_count >= minimum,
                    })
        evidence_checks = {
            "all_manifest_sheets_have_metrics", "test_sheet_count",
            "scored_question_count", "registration_attempt_count",
            "registration_success_rate", "silent_misread_count",
            "review_or_nonanswer_rate",
        }
        insufficient = metrics is None or any(
            (
                c["criterion"] in evidence_checks and (
                    c["observed"] is None
                    or (c["criterion"] == "all_manifest_sheets_have_metrics" and c["observed"] != 0)
                    or (c["criterion"] == "test_sheet_count" and c["observed"] < c["required"])
                    or (c["criterion"] == "scored_question_count" and c["observed"] < c["required"])
                    or (c["criterion"] == "registration_attempt_count"
                        and c["observed"] < criteria["min_test_sheets"])
                )
            ) or (
                c["criterion"].startswith("stratum:")
                and c["observed"] < c["required"]
            ) for c in checks
        )
        status = ("INSUFFICIENT_EVIDENCE" if insufficient else
                  "MEETS_PREAPPROVED_CRITERIA" if all(c["passed"] for c in checks)
                  else "NOT_READY")
        results.append({
            "scanner_code": criteria["scanner_code"],
            "scanner_model": criteria["scanner_model"],
            "status": status,
            "checks": checks,
        })

    statuses = {r["status"] for r in results}
    overall = ("INSUFFICIENT_EVIDENCE" if "INSUFFICIENT_EVIDENCE" in statuses else
               "NOT_READY" if "NOT_READY" in statuses else
               "TECHNICALLY_ELIGIBLE_FOR_REVIEW" if statuses == {"MEETS_PREAPPROVED_CRITERIA"}
               else "NOT_ASSESSED")
    return {
        "report_type": "FIELD_SCANNER_CRITERIA_ASSESSMENT",
        "criteria": {k: policy[k] for k in
                    ("criteria_id", "approved_by", "approval_reference",
                     "approved_at", "template_id", "template_version")},
        "dataset_type": "FIELD",
        "test_split_only": True,
        "scanner_results": results,
        "overall_status": overall,
        "authorization": "NOT_GRANTED",
        "interpretation": (
            "TECHNICALLY_ELIGIBLE_FOR_REVIEW means only that supplied TEST metrics meet "
            "the supplied pre-approved criteria. It is not university certification "
            "or permission for live examination grading; formal human, security, "
            "operational and governance approval remains mandatory."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Assess FIELD scanner TEST results against approved criteria."
    )
    parser.add_argument("--benchmark", type=Path, required=True)
    parser.add_argument("--criteria", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = evaluate_readiness(
        load_json(args.benchmark),
        load_json(args.criteria) if args.criteria else None,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
    print(json.dumps({"overall_status": result["overall_status"],
                      "authorization": result["authorization"]},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
