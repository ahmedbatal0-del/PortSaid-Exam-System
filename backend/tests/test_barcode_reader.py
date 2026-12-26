import io
from types import SimpleNamespace

import pytest
import qrcode
from fastapi import HTTPException
from PIL import Image

from backend.app import barcode_routes


def _png_bytes(image):
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def test_general_reader_decodes_qr_without_marking_identity_verified():
    qr = qrcode.make("student-code:20260001").convert("RGB")
    result = barcode_routes.decode_barcodes_from_image(_png_bytes(qr))

    assert result["status"] == "decoded"
    assert result["count"] == 1
    assert result["items"][0]["text"] == "student-code:20260001"
    assert "QRCode" in result["items"][0]["format"]
    assert result["identity_verified"] is False


def test_reader_accepts_non_qr_symbology_and_returns_position(monkeypatch):
    point = SimpleNamespace(x=12, y=34)
    position = SimpleNamespace(
        top_left=point,
        top_right=SimpleNamespace(x=80, y=34),
        bottom_right=SimpleNamespace(x=80, y=60),
        bottom_left=SimpleNamespace(x=12, y=60),
    )
    fake_result = SimpleNamespace(
        text="0123456789012",
        format="EAN13",
        position=position,
    )
    monkeypatch.setattr(barcode_routes.zxingcpp, "read_barcodes", lambda image: [fake_result])

    image = Image.new("RGB", (200, 100), "white")
    result = barcode_routes.decode_barcodes_from_image(_png_bytes(image))

    assert result["count"] == 1
    assert result["items"][0]["format"] == "EAN13"
    assert result["items"][0]["text"] == "0123456789012"
    assert result["items"][0]["position"]["top_left"] == {"x": 12, "y": 34}
    assert result["identity_verified"] is False


def test_reader_reports_no_code_without_failing(monkeypatch):
    monkeypatch.setattr(barcode_routes.zxingcpp, "read_barcodes", lambda image: [])
    result = barcode_routes.decode_barcodes_from_image(
        _png_bytes(Image.new("RGB", (100, 100), "white"))
    )

    assert result["status"] == "no_code_found"
    assert result["count"] == 0
    assert result["items"] == []


def test_reader_rejects_unsupported_file():
    with pytest.raises(HTTPException) as error:
        barcode_routes.decode_barcodes_from_image(b"not an image")
    assert error.value.status_code == 415


def test_reader_rejects_oversized_upload():
    with pytest.raises(HTTPException) as error:
        barcode_routes.decode_barcodes_from_image(
            b"x" * (barcode_routes.MAX_CODE_IMAGE_BYTES + 1)
        )
    assert error.value.status_code == 413



def test_exact_student_code_lookup_does_not_verify_identity(monkeypatch):
    candidate = {
        "id": "00000000-0000-0000-0000-000000000001",
        "student_code": "20260001",
        "full_name": "طالب تجريبي",
        "seat_number": None,
    }

    class FakeCursor:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, query, params):
            self.query = query
            self.params = params

        def fetchall(self):
            return [candidate]

    class FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def cursor(self):
            return FakeCursor()

    monkeypatch.setattr(barcode_routes, "get_db", lambda: FakeConnection())
    result = barcode_routes.resolve_decoded_code(
        value="20260001",
        exam_id=None,
        user={"role": "super_admin", "faculty_id": None},
    )

    assert result["match_status"] == "matched"
    assert result["candidate_count"] == 1
    assert result["candidates"][0]["student_code"] == "20260001"
    assert result["identity_verified"] is False
