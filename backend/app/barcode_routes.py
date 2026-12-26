"""Authenticated general-purpose QR/barcode decoding for uploaded scan images.

Decoded values are untrusted data. This module deliberately does not resolve
student identity, authorize answer sheets, or consume secure answer-sheet tokens.
"""
import hashlib
import io
import warnings
from uuid import UUID

import numpy as np
import zxingcpp
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from PIL import Image, UnidentifiedImageError
from psycopg.types.json import Jsonb

from .auth import enforce_faculty_scope, get_current_user, get_db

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


@router.get("/codes/history")
def get_code_read_history(
    exam_id: UUID | None = None,
    limit: int = 30,
    user=Depends(get_current_user),
):
    """Return the current operator's recent scan metadata, never decoded values."""
    if limit < 1 or limit > 100:
        raise HTTPException(status_code=422, detail="Limit must be between 1 and 100")
    if exam_id:
        with get_db() as conn, conn.cursor() as cur:
            cur.execute("SELECT faculty_id FROM exams WHERE id=%s", (exam_id,))
            exam = cur.fetchone()
        if not exam:
            raise HTTPException(status_code=404, detail="Exam not found")
        enforce_faculty_scope(user, exam["faculty_id"])

    with get_db() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT id, created_at, details
               FROM audit_logs
               WHERE actor_id=%s AND action='barcode.decode'
                 AND (%s::text IS NULL OR details->>'exam_id'=%s)
               ORDER BY created_at DESC
               LIMIT %s""",
            (user["id"], str(exam_id) if exam_id else None,
             str(exam_id) if exam_id else None, limit),
        )
        rows = cur.fetchall()

    return {
        "count": len(rows),
        "items": [
            {
                "id": row["id"],
                "created_at": row["created_at"].isoformat(),
                "status": row["details"].get("status"),
                "image_format": row["details"].get("image_format"),
                "symbol_count": row["details"].get("symbol_count", 0),
                "formats": row["details"].get("formats", []),
                "image_sha256": row["details"].get("image_sha256"),
                "decoded_values_stored": False,
            }
            for row in rows
        ],
    }


@router.get("/codes/resolve")
def resolve_decoded_code(
    value: str,
    exam_id: UUID | None = None,
    user=Depends(get_current_user),
):
    """Look up an exact student code or exam seat number; never verifies identity."""
    value = value.strip()
    if not value or len(value) > 100:
        raise HTTPException(status_code=422, detail="Code value must contain 1 to 100 characters")

    try:
        with get_db() as conn, conn.cursor() as cur:
            if exam_id:
                cur.execute("SELECT faculty_id FROM exams WHERE id=%s", (exam_id,))
                exam = cur.fetchone()
                if not exam:
                    raise HTTPException(status_code=404, detail="Exam not found")
                enforce_faculty_scope(user, exam["faculty_id"])
                cur.execute(
                    """SELECT DISTINCT s.id, s.student_code, s.full_name,
                              a.seat_number
                       FROM students s
                       LEFT JOIN exam_student_seat_assignments a
                         ON a.student_id=s.id AND a.exam_id=%s
                       WHERE s.is_active=TRUE
                         AND (s.student_code=%s OR a.seat_number=%s)
                         AND s.faculty_id=%s
                       ORDER BY s.student_code
                       LIMIT 5""",
                    (exam_id, value, value, exam["faculty_id"]),
                )
            else:
                if user["role"] in ("super_admin", "university_admin"):
                    cur.execute(
                        """SELECT id, student_code, full_name, NULL::text AS seat_number
                           FROM students WHERE student_code=%s AND is_active=TRUE
                           LIMIT 5""",
                        (value,),
                    )
                else:
                    cur.execute(
                        """SELECT id, student_code, full_name, NULL::text AS seat_number
                           FROM students
                           WHERE student_code=%s AND is_active=TRUE AND faculty_id=%s
                           LIMIT 5""",
                        (value, user["faculty_id"]),
                    )
            candidates = cur.fetchall()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not resolve decoded code") from exc

    return {
        "match_status": "not_found" if not candidates else ("matched" if len(candidates) == 1 else "ambiguous"),
        "candidate_count": len(candidates),
        "candidates": candidates,
        "identity_verified": False,
        "notice": "This is an exact directory match only. Verify the student and answer-sheet QR separately.",
    }


@router.post("/codes/decode")
async def decode_uploaded_codes(
    file: UploadFile = File(...),
    exam_id: UUID | None = None,
    user=Depends(get_current_user),
):
    if exam_id:
        with get_db() as conn, conn.cursor() as cur:
            cur.execute("SELECT faculty_id FROM exams WHERE id=%s", (exam_id,))
            exam = cur.fetchone()
        if not exam:
            raise HTTPException(status_code=404, detail="Exam not found")
        enforce_faculty_scope(user, exam["faculty_id"])

    content = await file.read(MAX_CODE_IMAGE_BYTES + 1)
    await file.close()
    result = decode_barcodes_from_image(content)

    # Audit metadata only: never persist decoded personal/student values.
    audit_details = {
        "exam_id": str(exam_id) if exam_id else None,
        "status": result["status"],
        "image_format": result.get("image_format"),
        "symbol_count": result["count"],
        "formats": sorted({item["format"] for item in result["items"]}),
        "image_sha256": hashlib.sha256(content).hexdigest(),
        "decoded_values_stored": False,
    }
    with get_db() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
               VALUES (%s, 'barcode.decode', 'barcode_scan', NULL, %s)""",
            (user["id"], Jsonb(audit_details)),
        )
    return result
