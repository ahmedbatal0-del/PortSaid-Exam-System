import base64

import pytest

from backend.app.pdf_templates import (
    POINTS_PER_MM,
    arabic_visual_text,
    normalized_roi_to_pdf,
    render_answer_sheet_pdf,
)


def _template(orientation="portrait", width=210, height=297):
    return {
        "id": "8f8a0a62-1d8f-4a5a-8b1d-4bde12e9b3e1",
        "template_code": "PSU-TEST-A4",
        "version": 3,
        "page_width_mm": width,
        "page_height_mm": height,
        "orientation": orientation,
        "layout_sha256": "a" * 64,
        "layout": {
            "coordinate_system": "normalized",
            "page": {"width_mm": width, "height_mm": height},
            "fiducials": [
                {"id": "tl", "roi": [0.02, 0.02, 0.03, 0.03]},
                {"id": "tr", "roi": [0.95, 0.02, 0.03, 0.03]},
                {"id": "bl", "roi": [0.02, 0.95, 0.03, 0.03]},
                {"id": "br", "roi": [0.95, 0.95, 0.03, 0.03]},
            ],
            "identity": {"qr_roi": [0.80, 0.05, 0.15, 0.15]},
            "questions": [{
                "question_no": 1,
                "options": {
                    "A": [0.10, 0.30, 0.03, 0.03],
                    "B": [0.15, 0.30, 0.03, 0.03],
                    "C": [0.20, 0.30, 0.03, 0.03],
                    "D": [0.25, 0.30, 0.03, 0.03],
                },
            }],
        },
    }


def test_normalized_roi_uses_top_left_origin_and_pdf_bottom_left():
    x, y, width, height = normalized_roi_to_pdf([0.10, 0.20, 0.30, 0.10], 600, 800)
    assert x == pytest.approx(60)
    assert y == pytest.approx(560)
    assert width == pytest.approx(180)
    assert height == pytest.approx(80)


@pytest.mark.parametrize("roi", [
    [-0.1, 0.1, 0.2, 0.2],
    [0.1, 0.1, 0, 0.2],
    [0.9, 0.1, 0.2, 0.2],
    [0.1, 0.9, 0.2, 0.2],
    [0.1, 0.1, 0.2],
])
def test_invalid_normalized_roi_is_rejected(roi):
    with pytest.raises(ValueError):
        normalized_roi_to_pdf(roi, 600, 800)


def test_pdf_contains_template_traceability_and_a4_media_box():
    # A tiny valid PNG used only to exercise embedding; QR decoding is tested separately.
    qr_png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/"
        "l9sAAAAASUVORK5CYII="
    )
    pdf = render_answer_sheet_pdf(
        template=_template(),
        qr_png=qr_png,
        exam_id="12345678-1234-1234-1234-123456789012",
        sheet_id="87654321-4321-4321-4321-210987654321",
    )
    assert pdf.startswith(b"%PDF-")
    assert b"PSU-TEST-A4" in pdf
    assert b"layout-sha256:" in pdf
    assert b"a" * 64 in pdf
    assert f"{210 * POINTS_PER_MM:.4f}".encode() in pdf
    assert f"{297 * POINTS_PER_MM:.4f}".encode() in pdf


def test_landscape_page_size_is_supported():
    template = _template("landscape", 297, 210)
    qr_png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/"
        "l9sAAAAASUVORK5CYII="
    )
    pdf = render_answer_sheet_pdf(
        template=template, qr_png=qr_png, exam_id="12345678", sheet_id="87654321"
    )
    assert pdf.startswith(b"%PDF-")
    assert f"{297 * POINTS_PER_MM:.4f}".encode() in pdf
    assert f"{210 * POINTS_PER_MM:.4f}".encode() in pdf


def test_overlapping_registration_or_answer_regions_are_rejected():
    template = _template()
    template["layout"]["questions"][0]["options"]["A"] = [0.81, 0.06, 0.03, 0.03]
    with pytest.raises(ValueError, match="overlap"):
        render_answer_sheet_pdf(
            template=template, qr_png=b"invalid", exam_id="12345678", sheet_id="87654321"
        )



def test_arabic_text_is_shaped_and_reordered_for_rtl():
    source = "جامعة بورسعيد"
    visual = arabic_visual_text(source)
    assert visual != source
    assert visual


def test_answer_sheet_pdf_embeds_arabic_font_and_renders_arabic_labels():
    qr_png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/"
        "l9sAAAAASUVORK5CYII="
    )
    pdf = render_answer_sheet_pdf(
        template=_template(),
        qr_png=qr_png,
        exam_id="12345678-1234-1234-1234-123456789012",
        sheet_id="87654321-4321-4321-4321-210987654321",
    )
    assert b"/FontFile2" in pdf
    assert b"NotoNaskhArabic" in pdf
