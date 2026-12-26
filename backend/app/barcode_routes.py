"""Authenticated general-purpose QR/barcode decoding for uploaded scan images.

Decoded values are untrusted data. This module deliberately does not resolve
student identity, authorize answer sheets, or consume secure answer-sheet tokens.
"""
import io
import warnings

import numpy as np
import zxingcpp
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from PIL import Image, UnidentifiedImageError

from .auth import get_current_user

router = APIRouter(
    prefix="/api/v1",
    tags=["Barcode and QR reader"],
    dependencies=[Depends(get_current_user)],
)

MAX_CODE_IMAGE_BYTES = 10 * 1024 * 1024
MAX_CODE_IMAGE_PIXELS = 20_000_000
SUPPORTED_CODE_IMAGE_FORMATS = {"JPEG", "PNG", "TIFF"}


def _position_to_dict(position):
    if position is None:
        return None
    points = {}
    for name in ("top_left", "top_right", "bottom_right", "bottom_left"):
        point = getattr(position, name, None)
        if point is not None:
            points[name] = {
                "x": int(getattr(point, "x", 0)),
                "y": int(getattr(point, "y", 0)),
            }
    return points or None


def decode_barcodes_from_image(content: bytes) -> dict:
    """Decode all supported symbols from one bounded raster page."""
    if not content:
        raise HTTPException(status_code=422, detail="Image file is empty")
    if len(content) > MAX_CODE_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image exceeds the 10 MB limit")

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content)) as image:
                image_format = image.format
                if image_format not in SUPPORTED_CODE_IMAGE_FORMATS:
                    raise HTTPException(
                        status_code=415,
                        detail="Upload a JPEG, PNG, or single-page TIFF image",
                    )
                if image.width * image.height > MAX_CODE_IMAGE_PIXELS:
                    raise HTTPException(
                        status_code=413,
                        detail="Image exceeds the 20-megapixel limit",
                    )
                if image_format == "TIFF" and getattr(image, "n_frames", 1) != 1:
                    raise HTTPException(
                        status_code=422,
                        detail="Upload one TIFF page at a time",
                    )
                image.load()
                rgb = image.convert("RGB")
                rgb.load()
                raster = np.asarray(rgb)
    except HTTPException:
        raise
    except (
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        UnidentifiedImageError,
        ValueError,
    ) as exc:
        raise HTTPException(status_code=415, detail="File is not a valid supported image") from exc

    try:
        decoded = zxingcpp.read_barcodes(raster)
    except Exception as exc:
        raise HTTPException(status_code=422, detail="Could not decode symbols from image") from exc

    items = []
    seen = set()
    for result in decoded:
        value = getattr(result, "text", "") or ""
        if not value:
            continue
        code_format = str(getattr(result, "format", "UNKNOWN"))
        key = (code_format, value)
        if key in seen:
            continue
        seen.add(key)
        items.append({
            "format": code_format,
            "text": value,
            "position": _position_to_dict(getattr(result, "position", None)),
        })
        if len(items) >= 20:
            break

    return {
        "status": "decoded" if items else "no_code_found",
        "image_format": image_format,
        "count": len(items),
        "items": items,
        "identity_verified": False,
        "notice": "Decoded code contents are untrusted and do not verify student or answer-sheet identity.",
    }


@router.post("/codes/decode")
async def decode_uploaded_codes(
    file: UploadFile = File(...),
    user=Depends(get_current_user),
):
    content = await file.read(MAX_CODE_IMAGE_BYTES + 1)
    await file.close()
    return decode_barcodes_from_image(content)
