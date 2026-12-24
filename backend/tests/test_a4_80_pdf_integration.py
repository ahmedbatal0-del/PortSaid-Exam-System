import base64

from backend.app.pdf_templates import render_answer_sheet_pdf
from tools.omr.build_a4_80_layout import build_layout, validate_layout


_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/"
    "l9sAAAAASUVORK5CYII="
)


def test_a4_80_question_layout_renders_as_single_page_pdf():
    """Software integration only; not a substitute for visual or field validation."""
    layout = build_layout()
    validate_layout(layout)
    template = {
        "id": "8f8a0a62-1d8f-4a5a-8b1d-4bde12e9b3e1",
        "template_code": "PSU-A4-80-DRAFT",
        "version": 1,
        "page_width_mm": 210,
        "page_height_mm": 297,
        "orientation": "portrait",
        "layout_sha256": "a" * 64,
        "layout": layout,
    }

    pdf = render_answer_sheet_pdf(
        template=template,
        qr_png=_TINY_PNG,
        exam_id="12345678-1234-1234-1234-123456789012",
        sheet_id="87654321-4321-4321-4321-210987654321",
    )

    assert pdf.startswith(b"%PDF-")
    assert b"PSU-A4-80-DRAFT" in pdf
    assert b"layout-sha256:" in pdf
