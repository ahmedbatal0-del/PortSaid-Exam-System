#!/usr/bin/env python3
"""Render a clearly non-production A4/80 OMR preview PDF and 300-DPI PNG."""
from __future__ import annotations

import argparse
import io
import json
import math
import sys
from pathlib import Path

import pymupdf
import qrcode

# Make both repository-level tools and the backend application importable when
# this file is executed directly by GitHub Actions (sys.path[0] is tools/omr).
REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
for import_root in (str(REPO_ROOT), str(BACKEND_ROOT)):
    if import_root not in sys.path:
        sys.path.insert(0, import_root)

from app.pdf_templates import render_answer_sheet_pdf
from tools.omr.build_a4_80_layout import FORM_LABEL_SETS, build_layout, validate_layout

OUT = Path("reports/omr/a4_80q_preview")
WIDTH_MM, HEIGHT_MM = 210, 297


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--form-labels", choices=("letters", "numbers"), default="letters")
    args = parser.parse_args()
    layout = build_layout(FORM_LABEL_SETS[args.form_labels])
    validate_layout(layout)

    qr_buffer = io.BytesIO()
    qrcode.make("PREVIEW-ONLY|NOT-A-REAL-STUDENT|A4-80Q").save(qr_buffer, format="PNG")

    template = {
        "id": "00000000-0000-0000-0000-000000000080",
        "template_code": "PSU-A4-80-PREVIEW",
        "version": 1,
        "page_width_mm": WIDTH_MM,
        "page_height_mm": HEIGHT_MM,
        "orientation": "portrait",
        "layout_sha256": "0" * 64,
        "layout": layout,
    }
    pdf_bytes = render_answer_sheet_pdf(
        template=template,
        qr_png=qr_buffer.getvalue(),
        exam_id="TEST0001",
        sheet_id="SHEET001",
    )

    OUT.mkdir(parents=True, exist_ok=True)
    pdf_path = OUT / "answer_sheet_preview.pdf"
    png_path = OUT / "answer_sheet_preview_300dpi.png"
    pdf_path.write_bytes(pdf_bytes)

    document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    if document.page_count != 1:
        raise RuntimeError(f"Expected one PDF page, got {document.page_count}")
    page = document[0]
    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(300 / 72, 300 / 72), alpha=False)
    pixmap.save(png_path)

    expected_width = math.ceil(page.rect.width * 300 / 72)
    expected_height = math.ceil(page.rect.height * 300 / 72)
    if (pixmap.width, pixmap.height) != (expected_width, expected_height):
        raise RuntimeError(
            f"Unexpected raster size {pixmap.width}x{pixmap.height}; "
            f"expected {expected_width}x{expected_height}"
        )

    manifest = {
        "status": "PREVIEW_ONLY_NOT_APPROVED",
        "questions": 80,
        "options_per_question": 4,
        "columns": 2,
        "seat_number_grid": {"columns": 4, "rows": 10, "digits": [str(n) for n in range(10)]},
        "form_number": {"rows": 1, "columns": 4,
                        "labels": layout["identity"]["form_number"]["labels"],
                        "alternative_labels": (["1", "2", "3", "4"]
                                               if args.form_labels == "letters"
                                               else ["A", "B", "C", "D"])},
        "page_mm": [WIDTH_MM, HEIGHT_MM],
        "raster_dpi": 300,
        "raster_pixels": [pixmap.width, pixmap.height],
        "qr_payload": "PREVIEW-ONLY|NOT-A-REAL-STUDENT|A4-80Q",
        "note": "Software rendering preview only; not print/scan or OMR accuracy validation.",
    }
    (OUT / "preview_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"PDF: {pdf_path}")
    print(f"300-DPI PNG: {png_path} ({pixmap.width}x{pixmap.height})")
    print("PREVIEW_ONLY_NOT_APPROVED")


if __name__ == "__main__":
    main()
