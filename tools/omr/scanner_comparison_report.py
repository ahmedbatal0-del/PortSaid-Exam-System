#!/usr/bin/env python3
"""Assemble a cautious FIELD-only OMR scanner report from existing JSON outputs.

This tool does not inspect student images, tune thresholds, merge SYNTHETIC data,
or infer institutional approval. CALIBRATION and TEST remain separate.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def load_json(path: Path) -> dict:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return value


def _scanner_split_rows(benchmark: dict) -> list[dict]:
    rows = []
    groups = benchmark.get("by_scanner_and_split")
    if not isinstance(groups, dict):
        raise ValueError("Benchmark is missing by_scanner_and_split")
    for label, metrics in sorted(groups.items()):
        parts = label.split(" | ", 2)
        if len(parts) != 3:
            raise ValueError(f"Invalid scanner/split key: {label}")
        code, model, split = parts
        if split not in {"CALIBRATION", "TEST"}:
            raise ValueError(f"Unsupported split in benchmark: {split}")
        metrics = metrics or {}
        q = metrics.get("question_validation", {})
        processing = metrics.get("processing_ms", {})
        rows.append({
            "scanner_code": code,
            "scanner_model": model,
            "split": split,
            "manifest_sheet_count": metrics.get("manifest_sheet_count", 0),
            "metrics_sheet_count": metrics.get("metrics_sheet_count", metrics.get("sheet_count", 0)),
            "missing_metrics_sheet_count": metrics.get("missing_metrics_sheet_count", 0),
            "registration_attempt_count": metrics.get("registration_attempt_count", 0),
            "registration_success_rate": metrics.get("registration_success_rate"),
            "question_count": q.get("question_count", 0),
            "scored_question_count": q.get("scored_question_count", 0),
            "exact_match_rate": q.get("exact_match_rate"),
            "silent_misread_count": q.get("silent_misread_count"),
            "silent_misread_rate": q.get("silent_misread_rate"),
            "review_or_nonanswer_rate": q.get("review_or_nonanswer_rate"),
            "processing_p95_ms": processing.get("p95_nearest_rank"),
        })
    return rows


def build_report(benchmark: dict, stratified: dict | None = None,
                 readiness: dict | None = None) -> dict:
    if benchmark.get("report_type") != "FIELD_SCANNER_OPERATIONAL_BENCHMARK":
        raise ValueError("Input is not a FIELD scanner operational benchmark")
    if "overall_descriptive_only" not in benchmark:
        raise ValueError("Benchmark lacks the expected descriptive-only aggregate marker")
    if stratified is not None and stratified.get("report_type") != "FIELD_ONLY_STRATIFIED_VALIDATION":
        raise ValueError("Stratified input must be FIELD_ONLY_STRATIFIED_VALIDATION")
    if readiness is not None:
        if readiness.get("report_type") != "FIELD_SCANNER_CRITERIA_ASSESSMENT":
            raise ValueError("Readiness input has an unsupported report_type")
        if readiness.get("dataset_type") != "FIELD" or readiness.get("test_split_only") is not True:
            raise ValueError("Readiness input must explicitly be FIELD/TEST-only")

    rows = _scanner_split_rows(benchmark)
    split_summary = {}
    for split in ("CALIBRATION", "TEST"):
        split_summary[split] = benchmark.get("by_split", {}).get(split, {})
    missing_total = sum(row["missing_metrics_sheet_count"] for row in rows)
    metrics_total = sum(row["metrics_sheet_count"] for row in rows)
    manifest_total = sum(row["manifest_sheet_count"] for row in rows)
    return {
        "report_type": "FIELD_OMR_SCANNER_COMPARISON",
        "dataset_type": "FIELD",
        "evidence_status": "FIELD_EVIDENCE_PRESENT" if metrics_total else "NO_FIELD_EVIDENCE",
        "template_scopes": benchmark.get("template_scopes", []),
        "coverage": {
            "manifest_sheet_count": manifest_total,
            "metrics_sheet_count": metrics_total,
            "missing_metrics_sheet_count": missing_total,
            "scanner_split_group_count": len(rows),
            "condition_group_count": len(benchmark.get("by_scanner_and_conditions", {})),
        },
        "by_split": split_summary,
        "scanner_comparison": rows,
        "condition_dimensions": benchmark.get("condition_dimensions", []),
        "stratified_validation": stratified,
        "readiness_assessment": readiness,
        "interpretation": [
            "This report aggregates FIELD-only outputs; SYNTHETIC evidence is not accepted.",
            "CALIBRATION is for development and threshold selection; TEST is held-out evaluation and must not be used for tuning.",
            "Scanner comparisons must be interpreted with the displayed sample sizes and condition distributions.",
            "Missing scanner metrics remain in the manifest denominator and are reported explicitly.",
            "The descriptive aggregate across splits is not used for scanner ranking, threshold selection, or readiness decisions.",
            "No scanner approval, live-exam authorization, or final student grade is produced.",
        ],
    }


def _fmt(value):
    if value is None:
        return "غير متاح"
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def render_markdown(report: dict) -> str:
    coverage = report["coverage"]
    lines = [
        "# التقرير الموحد لمقارنة ماسحات OMR",
        "",
        f"**نوع البيانات:** FIELD فقط  ",
        f"**حالة الدليل:** {report['evidence_status']}  ",
        f"**نطاق القوالب:** {json.dumps(report['template_scopes'], ensure_ascii=False)}",
        "",
        "## اكتمال البيانات",
        "",
        "| المؤشر | العدد |",
        "|---|---:|",
        f"| أوراق manifest | {coverage['manifest_sheet_count']} |",
        f"| أوراق لها سجلات تشغيل | {coverage['metrics_sheet_count']} |",
        f"| أوراق بلا سجلات تشغيل | {coverage['missing_metrics_sheet_count']} |",
        f"| مجموعات ماسح × split | {coverage['scanner_split_group_count']} |",
        f"| مجموعات ظروف المسح | {coverage['condition_group_count']} |",
        "",
        "## مقارنة الماسحات حسب مجموعة الاختبار",
        "",
        "| الماسح | المجموعة | أوراق manifest | سجلات التشغيل | المفقود | نجاح التسجيل | تطابق السؤال | أخطاء صامتة | إحالة/غير محسوم | P95 ms |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in report["scanner_comparison"]:
        label = f"{row['scanner_code']} / {row['scanner_model']}"
        lines.append(
            f"| {label} | {row['split']} | {row['manifest_sheet_count']} | "
            f"{row['metrics_sheet_count']} | {row['missing_metrics_sheet_count']} | "
            f"{_fmt(row['registration_success_rate'])} | {_fmt(row['exact_match_rate'])} | "
            f"{_fmt(row['silent_misread_count'])} | {_fmt(row['review_or_nonanswer_rate'])} | "
            f"{_fmt(row['processing_p95_ms'])} |"
        )
    lines += [
        "",
        "## ضوابط تفسير النتائج",
        "",
        "- تُقرأ نتائج CALIBRATION منفصلة وتستخدم للتطوير فقط.",
        "- تظل نتائج TEST مستقلة ومغلقة أثناء اختيار العتبات أو تعديل المحرك.",
        "- لا تقارن ماسحين دون مراعاة اختلاف القلم والورق والاتجاه وDPI واللون والصيغة والضغط وإصدار القالب.",
        "- لا يُعامل غياب سجل التشغيل كنجاح؛ يظل ضمن مقام أوراق manifest.",
        "- قيمة الثقة الآلية ليست احتمالًا معايرًا.",
        "- أي نتيجة جاهزية مرفقة لا تعني اعتمادًا جامعيًا أو تصريحًا للتصحيح في امتحان حي.",
        "",
        "## حدود التقرير",
        "",
    ]
    lines.extend(f"- {item}" for item in report["interpretation"])
    lines += [
        "",
        "هذا التقرير أداة وصف ومراجعة للأدلة، وليس شهادة اعتماد فني أو قرارًا إداريًا.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Assemble a FIELD-only OMR scanner comparison report.")
    parser.add_argument("--benchmark", type=Path, required=True)
    parser.add_argument("--stratified", type=Path)
    parser.add_argument("--readiness", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = build_report(
        load_json(args.benchmark),
        load_json(args.stratified) if args.stratified else None,
        load_json(args.readiness) if args.readiness else None,
    )
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "field_omr_scanner_comparison.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (args.out / "field_omr_scanner_comparison.md").write_text(
        render_markdown(report), encoding="utf-8"
    )
    print(json.dumps({
        "report_type": report["report_type"],
        "evidence_status": report["evidence_status"],
        "coverage": report["coverage"],
        "output_files": [
            "field_omr_scanner_comparison.json",
            "field_omr_scanner_comparison.md",
        ],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
