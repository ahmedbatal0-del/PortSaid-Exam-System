import base64
import io
import secrets
from uuid import uuid4

from PIL import Image

from backend.app.routes import create_identity_qr, read_identity_qr


def _assert_full_page_qr_round_trip(token: str) -> None:
    sheet_id = str(uuid4())
    expected_payload = f"portsaid-exam:v1:{sheet_id}:{token}"

    qr_png = base64.b64decode(create_identity_qr(expected_payload))
    with Image.open(io.BytesIO(qr_png)) as qr_image:
        page = Image.new("RGB", (1200, 1600), "white")
        page.paste(qr_image.convert("RGB"), (80, 80))

    scan = io.BytesIO()
    page.save(scan, format="PNG")

    decoded_sheet_id, decoded_token, image_format = read_identity_qr(scan.getvalue())

    assert decoded_sheet_id == sheet_id
    assert decoded_token == token
    assert image_format == "PNG"


def test_identity_qr_is_decoded_from_full_page_scan():
    _assert_full_page_qr_round_trip("A" * 43)


def test_random_urlsafe_identity_tokens_are_decoded_from_full_page_scans():
    # Production identities use secrets.token_urlsafe(32), not a repeated
    # alphanumeric placeholder. Exercise realistic random payloads.
    for _ in range(5):
        _assert_full_page_qr_round_trip(secrets.token_urlsafe(32))
