#!/usr/bin/env python3
"""Preflight a folder of TIFF scans and optionally run OMR.

Multi-page TIFF is deliberately rejected: the current OMR engine reads one
image page per path and must not silently ignore later pages. TIFF preflight
can run without a layout; OMR inference requires a reviewed matching layout.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

import cv2
from PIL import Image, UnidentifiedImageError

try:
    from .engine import analyze_image, load_layout
except ImportError:  # Support direct script execution.
    from engine import analyze_image, load_layout


CSV_FIELDS = [
    "input_file", "sheet_id", "seat_number", "form_number", "identity_status",
    "question_no", "predicted_answer", "status", "confidence", "review_reason", "marked_options",
]


def inspect_tiff(path: Path) -> dict[str, Any]:
    """Read TIFF metadata and confirm it is a single-page TIFF."""
    with Image.open(path) as image:
        info = {
            "format": image.format,
            "page_count": int(getattr(image, "n_frames", 1)),
            "width": int(image.width),
            "height": int(image.height),
            "mode": image.mode,
            "compression": str(image.info.get("compression", "unknown")),
        }
    if info["format"] != "TIFF":
        raise ValueError(f"File content is {info['format']!r}, not TIFF")
    if info["page_count"] != 1:
        raise ValueError(
            f"Multi-page TIFF is not supported by the current OMR path "
            f"(pages={info['page_count']}); split and validate each page first"
        )
    return info


def process_directory(
    input_dir: Path,
    layout_path: Path | None,
    output_csv: Path | None,
    report_json: Path,
    *,
    dark_pixel_threshold: int = 160,
    mark_ratio_min: float = 0.18,
    min_margin: float = 0.06,
    register_page: bool = False,
    dpi: int = 300,
) -> int:
    """Preflight all TIFFs; optionally run OMR. Return 1 if any file fails."""
    if not input_dir.is_dir():
        raise ValueError(f"Input directory does not exist: {input_dir}")
    if (layout_path is None) != (output_csv is None):
        raise ValueError("Provide both --layout and --out to run OMR, or neither for TIFF preflight only")
    layout = load_layout(layout_path) if layout_path is not None else None
    files = sorted(
        (p for p in input_dir.iterdir()
         if p.is_file() and p.suffix.lower() in {".tif", ".tiff"}),
        key=lambda p: p.name.casefold(),
    )
    if not files:
        raise ValueError(f"No .tif or .tiff files found in: {input_dir}")

    all_rows: list[dict[str, str]] = []
    file_results: list[dict[str, Any]] = []
    failures = 0

    for index, path in enumerate(files, start=1):
        sheet_id = f"TIFF-02-{index:03d}"
        result: dict[str, Any] = {
            "input_file": path.name,
            "sheet_id": sheet_id,
            "status": "readable",
        }
        try:
            metadata = inspect_tiff(path)
            image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
            if image is None:
                raise ValueError("OpenCV could not decode TIFF as grayscale")
            if image.shape[1] != metadata["width"] or image.shape[0] != metadata["height"]:
                raise ValueError("Pillow/OpenCV dimensions do not match")
            result["metadata"] = metadata
            result["opencv_grayscale_read"] = True
            if layout is not None:
                rows = analyze_image(
                    path, layout, sheet_id,
                    dark_pixel_threshold, mark_ratio_min, min_margin,
                    register_page, dpi, None,
                )
                result["question_rows"] = len(rows)
                result["omr_status_counts"] = {
                    status: sum(1 for row in rows if row["status"] == status)
                    for status in ("ANSWER", "BLANK", "MULTIPLE", "REVIEW")
                }
                all_rows.extend({"input_file": path.name, **row} for row in rows)
        except (OSError, ValueError, UnidentifiedImageError, cv2.error) as exc:
            failures += 1
            reason = str(exc)
            result["status"] = "failed"
            result["error"] = reason
            if layout is not None:
                for question in layout["questions"]:
                    all_rows.append({
                        "input_file": path.name,
                        "sheet_id": sheet_id,
                        "seat_number": "",
                        "form_number": "",
                        "identity_status": "REVIEW",
                        "question_no": str(question["question_no"]),
                        "predicted_answer": "",
                        "status": "REVIEW",
                        "confidence": "0.0000",
                        "review_reason": reason,
                        "marked_options": "",
                    })
        file_results.append(result)

    if output_csv is not None:
        output_csv.parent.mkdir(parents=True, exist_ok=True)
        with output_csv.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
            writer.writeheader()
            writer.writerows(all_rows)

    report = {
        "dataset_type": "SYNTHETIC_OR_AUTHORIZED_LOCAL_TEST_ONLY",
        "input_directory": str(input_dir),
        "file_count": len(files),
        "failed_file_count": failures,
        "omr_executed": layout is not None,
        "question_row_count": len(all_rows),
        "all_files_passed_preflight": failures == 0,
        "files": file_results,
        "limitations": [
            "Only single-page TIFF files are accepted.",
            "Multi-page TIFF is rejected; no page is silently skipped.",
            "Without --layout and --out, this is TIFF/OpenCV preflight only.",
            "A readable TIFF and generated CSV do not establish OMR accuracy.",
            "Review OMR output against an independent mark reference.",
        ],
    }
    report_json.parent.mkdir(parents=True, exist_ok=True)
    report_json.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    csv_note = f"; CSV: {output_csv}" if output_csv is not None else "; OMR not run (no layout)"
    print(
        f"Files: {len(files)}; failed: {failures}; "
        f"report: {report_json}{csv_note}"
    )
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Preflight TIFF files; optionally run OMR with a reviewed layout."
    )
    parser.add_argument("--input-dir", required=True, type=Path)
    parser.add_argument("--layout", type=Path, help="Reviewed layout matching the scanned synthetic sheet")
    parser.add_argument("--out", type=Path, help="Combined predictions CSV; requires --layout")
    parser.add_argument("--report", required=True, type=Path, help="JSON preflight report")
    parser.add_argument("--dark-pixel-threshold", type=int, default=160)
    parser.add_argument("--mark-ratio-min", type=float, default=0.18)
    parser.add_argument("--min-margin", type=float, default=0.06)
    parser.add_argument("--register", action="store_true")
    parser.add_argument("--dpi", type=int, default=300)
    args = parser.parse_args()
    if not 0 <= args.dark_pixel_threshold <= 255:
        raise ValueError("--dark-pixel-threshold must be 0..255")
    return process_directory(
        args.input_dir, args.layout, args.out, args.report,
        dark_pixel_threshold=args.dark_pixel_threshold,
        mark_ratio_min=args.mark_ratio_min,
        min_margin=args.min_margin,
        register_page=args.register,
        dpi=args.dpi,
    )


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
