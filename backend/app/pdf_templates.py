"""Deterministic PDF rendering for approved, versioned answer-sheet layouts."""
from __future__ import annotations

import io
import os
from pathlib import Path
from decimal import Decimal
from typing import Any

from reportlab.lib import colors
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

import arabic_reshaper
from bidi.algorithm import get_display

POINTS_PER_MM = 72.0 / 25.4
ARABIC_FONT_NAME = "NotoNaskhArabic"
ARABIC_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoNaskhArabicUI-Regular.ttf",
)


def _arabic_font_path() -> Path:
    """Resolve the licensed Noto Naskh Arabic font installed by the runtime image."""
    configured = os.environ.get("ARABIC_FONT_PATH")
    candidates = ([Path(configured)] if configured else []) + [
        Path(candidate) for candidate in ARABIC_FONT_CANDIDATES
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise RuntimeError(
        "Arabic PDF font is unavailable. Install fonts-noto-core or set ARABIC_FONT_PATH."
    )


def _ensure_arabic_font() -> None:
    if ARABIC_FONT_NAME not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(ARABIC_FONT_NAME, str(_arabic_font_path())))


def arabic_visual_text(value: str) -> str:
    """Shape Arabic glyphs and apply the Unicode bidirectional algorithm for PDF drawing."""
    if not value:
        return value
    return get_display(arabic_reshaper.reshape(str(value)))


def _draw_arabic_right(pdf, value: str, x: float, y: float, size: float) -> None:
    _ensure_arabic_font()
    pdf.saveState()
    pdf.setFillColor(colors.black)
    pdf.setFont(ARABIC_FONT_NAME, size)
    pdf.drawRightString(x, y, arabic_visual_text(value))
    pdf.restoreState()


def normalized_roi_to_pdf(roi, page_width_pt: float, page_height_pt: float):
    """Convert [x, y, width, height] from normalized top-left to PDF bottom-left."""
    if not isinstance(roi, (list, tuple)) or len(roi) != 4:
        raise ValueError("ROI must contain four numeric normalized values")
    if any(not isinstance(value, (int, float)) for value in roi):
        raise ValueError("ROI must contain four numeric normalized values")
    x, y, width, height = (float(value) for value in roi)
    if (
        x < 0 or y < 0 or width <= 0 or height <= 0
        or x + width > 1 or y + height > 1
    ):
        raise ValueError("ROI lies outside normalized page bounds")
    return (
        x * page_width_pt,
        (1.0 - y - height) * page_height_pt,
        width * page_width_pt,
        height * page_height_pt,
    )


def _overlap(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah


def _validate_regions(layout: dict[str, Any]) -> None:
    regions = []
    for marker in layout.get("fiducials", []):
        regions.append((f"fiducial:{marker['id']}", marker["roi"]))
    regions.append(("identity:qr", layout["identity"]["qr_roi"]))
    identity = layout.get("identity", {})
    for column in identity.get("seat_number", {}).get("columns", []):
        for digit, roi in column.get("rois", {}).items():
            regions.append((f"seat:{column.get('position')}:{digit}", roi))
    for label, roi in identity.get("form_number", {}).get("rois", {}).items():
        regions.append((f"form:{label}", roi))
    for question in layout.get("questions", []):
        for option, roi in question["options"].items():
            regions.append((f"q{question['question_no']}:{option}", roi))
    for index, (name, roi) in enumerate(regions):
        for other_name, other_roi in regions[index + 1:]:
            if _overlap(tuple(roi), tuple(other_roi)):
                raise ValueError(f"Template regions overlap: {name} and {other_name}")


def render_answer_sheet_pdf(*, template, qr_png: bytes, exam_id: str, sheet_id: str) -> bytes:
    """Render one personalized PDF using an approved template snapshot."""
    width_mm = float(Decimal(str(template["page_width_mm"])))
    height_mm = float(Decimal(str(template["page_height_mm"])))
    orientation = str(template["orientation"])
    if width_mm <= 0 or height_mm <= 0:
        raise ValueError("Template page dimensions must be positive")
    if orientation == "portrait" and width_mm > height_mm:
        raise ValueError("Portrait template dimensions are inconsistent")
    if orientation == "landscape" and height_mm > width_mm:
        raise ValueError("Landscape template dimensions are inconsistent")

    layout = template["layout"]
    if layout.get("coordinate_system") != "normalized":
        raise ValueError("Only normalized template coordinates are supported")
    page = layout.get("page", {})
    if (
        Decimal(str(page.get("width_mm"))) != Decimal(str(template["page_width_mm"]))
        or Decimal(str(page.get("height_mm"))) != Decimal(str(template["page_height_mm"]))
    ):
        raise ValueError("Layout dimensions do not match the approved template")
    _validate_regions(layout)

    page_width = width_mm * POINTS_PER_MM
    page_height = height_mm * POINTS_PER_MM
    output = io.BytesIO()
    pdf = canvas.Canvas(output, pagesize=(page_width, page_height), pageCompression=1)
    pdf.setTitle(f"Answer Sheet {sheet_id}")
    pdf.setAuthor("Port Said University Exam System")
    pdf.setSubject(
        f"Template {template['template_code']} v{template['version']} | "
        f"template_id={template['id']} | layout_sha256={template['layout_sha256']}"
    )
    pdf.setKeywords(
        f"answer-sheet,template:{template['template_code']},"
        f"version:{template['version']},template-id:{template['id']},"
        f"layout-sha256:{template['layout_sha256']}"
    )

    # Arabic labels use an embedded Noto Naskh Arabic TrueType font with shaping and RTL.
    # English references remain left-aligned; no student name/code or raw identity token is printed.
    pdf.setFillColor(colors.black)
    pdf.setFont("Helvetica-Bold", 10)
    pdf.drawString(0.10 * page_width, 0.91 * page_height, "PORT SAID UNIVERSITY")
    pdf.setFont("Helvetica", 8)
    pdf.drawString(0.10 * page_width, 0.885 * page_height, "SPORTS SCIENCE FACULTY")
    pdf.drawString(0.10 * page_width, 0.86 * page_height, "ANSWER SHEET")
    pdf.drawString(0.10 * page_width, 0.835 * page_height, f"EXAM REF: {exam_id[:8].upper()}")
    pdf.drawString(0.10 * page_width, 0.81 * page_height, f"SHEET REF: {sheet_id[:8].upper()}")

    _draw_arabic_right(pdf, "جامعة بورسعيد", 0.77 * page_width, 0.91 * page_height, 11)
    _draw_arabic_right(pdf, "كلية علوم الرياضة", 0.77 * page_width, 0.885 * page_height, 9)
    _draw_arabic_right(pdf, "ورقة إجابة", 0.77 * page_width, 0.86 * page_height, 9)
    _draw_arabic_right(pdf, "رقم الامتحان", 0.77 * page_width, 0.835 * page_height, 7)

    for marker in layout["fiducials"]:
        x, y, w, h = normalized_roi_to_pdf(marker["roi"], page_width, page_height)
        pdf.setFillColor(colors.black)
        pdf.rect(x, y, w, h, stroke=0, fill=1)

    identity = layout["identity"]
    # Four-digit seat number: each column is one digit position; rows 0..9 repeat.
    seat = identity.get("seat_number", {})
    if seat:
        pdf.setFont("Helvetica-Bold", 7)
        pdf.drawCentredString(0.49 * page_width, 0.805 * page_height, "SEAT NUMBER")
        _draw_arabic_right(pdf, "رقم الجلوس", 0.77 * page_width, 0.805 * page_height, 7)
        for column in seat["columns"]:
            first_roi = next(iter(column["rois"].values()))
            cx, cy, cw, ch = normalized_roi_to_pdf(first_roi, page_width, page_height)
            pdf.setFont("Helvetica-Bold", 6)
            pdf.drawCentredString(cx + cw / 2, 0.785 * page_height, str(column["position"]))
            for digit, roi in column["rois"].items():
                x, y, w, h = normalized_roi_to_pdf(roi, page_width, page_height)
                diameter = min(w, h) * 0.78
                pdf.circle(x + w/2, y + h/2, diameter/2, stroke=1, fill=0)
                pdf.setFont("Helvetica", 5)
                pdf.drawRightString(x - 2, y + h/2 - 1.5, digit)

    # One-row answer-form identifier; the stored label set controls A-D or 1-4.
    form = identity.get("form_number", {})
    if form:
        pdf.setFont("Helvetica-Bold", 7)
        pdf.drawString(0.245 * page_width, 0.589 * page_height, "FORM")
        _draw_arabic_right(pdf, "رقم النموذج", 0.77 * page_width, 0.589 * page_height, 7)
        for label, roi in form["rois"].items():
            x, y, w, h = normalized_roi_to_pdf(roi, page_width, page_height)
            diameter = min(w, h) * 0.78
            pdf.circle(x + w/2, y + h/2, diameter/2, stroke=1, fill=0)
            pdf.setFont("Helvetica", 6)
            pdf.drawCentredString(x + w/2, y + h + 2, str(label))

    qx, qy, qw, qh = normalized_roi_to_pdf(
        identity["qr_roi"], page_width, page_height
    )
    qr_reader = ImageReader(io.BytesIO(qr_png))
    qr_width, qr_height = qr_reader.getSize()
    if qr_width <= 0 or qr_height <= 0:
        raise ValueError("QR image is empty")
    scale = min(qw / qr_width, qh / qr_height)
    draw_width, draw_height = qr_width * scale, qr_height * scale
    pdf.drawImage(
        qr_reader,
        qx + (qw - draw_width) / 2,
        qy + (qh - draw_height) / 2,
        width=draw_width,
        height=draw_height,
        preserveAspectRatio=True,
        mask="auto",
    )

    pdf.setLineWidth(0.8)
    pdf.setStrokeColor(colors.black)
    for question in layout["questions"]:
        first_roi = next(iter(question["options"].values()))
        fx, fy, fw, fh = normalized_roi_to_pdf(first_roi, page_width, page_height)
        pdf.setFillColor(colors.black)
        pdf.setFont("Helvetica-Bold", 7)
        pdf.drawRightString(max(0.06 * page_width, fx - 18), fy + fh * 0.28, str(question["question_no"]))
        # Print A/B/C/D once above each 40-question column, not beside every bubble.
        if int(question["question_no"]) in (1, 41, 81):
            header_y = fy + fh + 8
            pdf.setFont("Helvetica-Bold", 6.5)
            for option, roi in question["options"].items():
                hx, hy, hw, hh = normalized_roi_to_pdf(roi, page_width, page_height)
                pdf.drawCentredString(hx + hw / 2, header_y, str(option))
        for option, roi in question["options"].items():
            x, y, w, h = normalized_roi_to_pdf(roi, page_width, page_height)
            diameter = min(w, h) * 0.78
            center_x, center_y = x + w / 2, y + h / 2
            pdf.circle(center_x, center_y, diameter / 2, stroke=1, fill=0)

    pdf.setFont("Helvetica", 5)
    pdf.drawString(
        0.10 * page_width,
        0.015 * page_height,
        f"{template['template_code']} v{template['version']} | "
        f"TPL {str(template['id'])[:8]} | SHA {str(template['layout_sha256'])[:16]}",
    )
    pdf.showPage()
    pdf.save()
    return output.getvalue()
