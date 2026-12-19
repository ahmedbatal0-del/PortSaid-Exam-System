"""TIFF intake tests for the answer-sheet identity QR decoder."""

import base64
import io
from uuid import uuid4

import pytest
from fastapi import HTTPException
from PIL import Image

from backend.app.routes import read_identity_qr, create_identity_qr


def _identity_png():
    sheet_id = str(uuid4())
    token = "T" * 43
    payload = f"portsaid-exam:v1:{sheet_id}:{token}"
    png = base64.b64decode(create_identity_qr(payload))
    return sheet_id, token, png


def _as_tiff(png: bytes) -> bytes:
    source = Image.open(io.BytesIO(png)).convert("RGB")
    output = io.BytesIO()
    source.save(output, format="TIFF", compression="tiff_lzw")
    return output.getvalue()


def test_generated_identity_qr_decodes_from_single_page_tiff():
    sheet_id, token, png = _identity_png()
    tiff = _as_tiff(png)

    decoded_id, decoded_token, image_format = read_identity_qr(tiff)

    assert decoded_id == sheet_id
    assert decoded_token == token
    assert image_format == "TIFF"


def test_multi_page_tiff_is_rejected_instead_of_silently_using_first_frame():
    _, _, png = _identity_png()
    page = Image.open(io.BytesIO(png)).convert("RGB")
    second_page = Image.new("RGB", page.size, "white")
    output = io.BytesIO()
    page.save(output, format="TIFF", save_all=True, append_images=[second_page])

    with pytest.raises(HTTPException) as error:
        read_identity_qr(output.getvalue())

    assert error.value.status_code == 422
    assert "Multi-page TIFF" in error.value.detail


def test_corrupt_tiff_is_rejected():
    with pytest.raises(HTTPException) as error:
        read_identity_qr(b"II*\x00not-a-real-tiff")

    assert error.value.status_code == 415


def test_tiff_without_identity_qr_is_rejected():
    blank = Image.new("RGB", (400, 500), "white")
    output = io.BytesIO()
    blank.save(output, format="TIFF")

    with pytest.raises(HTTPException) as error:
        read_identity_qr(output.getvalue())

    assert error.value.status_code == 422
    assert "valid answer-sheet identity QR" in error.value.detail
