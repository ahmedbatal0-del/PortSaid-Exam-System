import base64
import csv
import hashlib
import hmac
import io
import json
import logging
import os
import secrets
import tempfile
import warnings
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import cv2
import numpy as np
import psycopg
import qrcode
import zxingcpp
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi import File, Form, UploadFile
from fastapi.responses import Response
from PIL import Image, UnidentifiedImageError
from pydantic import ValidationError
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from .config import settings
from .pdf_templates import render_answer_sheet_pdf
from .schemas import (
    OMRReviewDecision,
    ScannerSessionCreate,

    AnswerKeyUpdate,
    AnswerSheetIdentityCreate,
    AnswerSheetTemplateCreate,
    ExamCreate,
    ExamEnrollmentCreate,
    LateExamEnrollmentCreate,
    ExamStatusUpdate,
    FacultyCreate,
    ManualGradeCreate,
    StudentCreate,
)
from .auth import get_current_user, require_roles, enforce_faculty_scope
from tools.omr.engine import analyze_image

router = APIRouter(prefix="/api/v1", tags=["Academic operations"], dependencies=[Depends(get_current_user)])
MAX_STUDENT_IMPORT_BYTES = 5 * 1024 * 1024
MAX_STUDENT_IMPORT_ROWS = 5000
MAX_ANSWER_SHEET_BYTES = 10 * 1024 * 1024
MAX_ANSWER_SHEET_PIXELS = 20_000_000
logger = logging.getLogger(__name__)


def create_identity_qr(payload: str) -> str:
    try:
        # Use a dedicated QR encoder rather than OpenCV's encoder. OpenCV's
        # encoder can produce symbols that its paired decoder intermittently
        # fails to decode for URL-safe random identity tokens.
        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=8,
            border=4,
        )
        qr.add_data(payload)
        qr.make(fit=True)
        image = qr.make_image(fill_color="black", back_color="white").convert("RGB")
        png = io.BytesIO()
        image.save(png, format="PNG")
        return base64.b64encode(png.getvalue()).decode("ascii")
    except (qrcode.exceptions.DataOverflowError, OSError, ValueError) as exc:
        raise HTTPException(
            status_code=503, detail="Could not create QR identity"
        ) from exc


def read_identity_qr(content: bytes) -> tuple[str, str, str]:
    """Decode one authorized identity QR from a bounded single-page raster image."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content)) as image:
                image_format = image.format
                if image_format not in {"JPEG", "PNG", "TIFF"}:
                    raise HTTPException(
                        status_code=415,
                        detail="Answer-sheet scans must be JPEG, PNG, or single-page TIFF images",
                    )
                if image.width * image.height > MAX_ANSWER_SHEET_PIXELS:
                    raise HTTPException(
                        status_code=413,
                        detail="Answer-sheet image exceeds the pixel limit",
                    )
                # Multi-page TIFF is rejected explicitly: silently processing only
                # frame zero could drop answer sheets from an ADF scan batch.
                if image_format == "TIFF" and getattr(image, "n_frames", 1) != 1:
                    raise HTTPException(
                        status_code=422,
                        detail="Multi-page TIFF is not accepted; upload one TIFF page per answer sheet",
                    )
                image.load()
                rgb_image = image.convert("RGB")
                rgb_image.load()
                decoded = cv2.cvtColor(np.asarray(rgb_image), cv2.COLOR_RGB2BGR)
    except HTTPException:
        raise
    except (
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        UnidentifiedImageError,
        ValueError,
    ) as exc:
        raise HTTPException(
            status_code=415, detail="Uploaded file is not a valid supported image"
        ) from exc

    try:
        if decoded is None:
            raise HTTPException(
                status_code=415, detail="Could not decode answer-sheet image"
            )

        # OpenCV's single-pass QR decoder can detect a code but return an empty
        # payload for larger QR versions or scans embedded in a full-page image.
        # Retry with grayscale and modest upscaling, and use the multi-code
        # decoder as a fallback. Do not relax any identity/token validation.
        detector = cv2.QRCodeDetector()
        candidates: list[str] = []

        def collect_qr_payloads(image: np.ndarray) -> None:
            single_payload, _, _ = detector.detectAndDecode(image)
            if single_payload:
                candidates.append(single_payload)
            try:
                found, decoded_payloads, _, _ = detector.detectAndDecodeMulti(image)
                if found:
                    candidates.extend(
                        value for value in decoded_payloads if value
                    )
            except (AttributeError, cv2.error):
                # Older OpenCV builds may not expose or support multi-decode.
                pass

        collect_qr_payloads(decoded)
        gray = cv2.cvtColor(decoded, cv2.COLOR_BGR2GRAY)
        collect_qr_payloads(gray)

        if not candidates:
            for scale in (2.0, 3.0):
                enlarged = cv2.resize(
                    gray,
                    None,
                    fx=scale,
                    fy=scale,
                    interpolation=cv2.INTER_CUBIC,
                )
                collect_qr_payloads(enlarged)
                if candidates:
                    break

        # A page containing multiple different identity codes is ambiguous and
        # must not be accepted as a single student's answer sheet.
        unique_candidates = list(dict.fromkeys(candidates))
        if len(unique_candidates) > 1:
            raise HTTPException(
                status_code=422,
                detail="Answer-sheet image contains multiple QR identities",
            )
        payload = unique_candidates[0] if unique_candidates else ""

        # OpenCV may detect but fail to decode QR symbols embedded in full-page
        # scans. Use ZXing-C++ as an independent decoder before rejecting the page.
        if not payload:
            try:
                zxing_results = zxingcpp.read_barcodes(decoded)
                zxing_candidates = [
                    result.text for result in zxing_results
                    if result.format == zxingcpp.BarcodeFormat.QRCode and result.text
                ]
                unique_zxing_candidates = list(dict.fromkeys(zxing_candidates))
                if len(unique_zxing_candidates) > 1:
                    raise HTTPException(
                        status_code=422,
                        detail="Answer-sheet image contains multiple QR identities",
                    )
                payload = unique_zxing_candidates[0] if unique_zxing_candidates else ""
            except HTTPException:
                raise
            except Exception:
                logger.exception("ZXing-C++ fallback could not decode answer-sheet QR")
    except HTTPException:
        raise
    except cv2.error as exc:
        raise HTTPException(
            status_code=415, detail="Could not decode answer-sheet image"
        ) from exc

    parts = payload.split(":")
    if len(parts) != 4 or parts[:2] != ["portsaid-exam", "v1"]:
        raise HTTPException(
            status_code=422, detail="A valid answer-sheet identity QR is required"
        )
    try:
        sheet_id = str(UUID(parts[2]))
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail="A valid answer-sheet identity QR is required"
        ) from exc
    token = parts[3]
    if len(token) != 43 or any(
        character not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-"
        for character in token
    ):
        raise HTTPException(
            status_code=422, detail="A valid answer-sheet identity QR is required"
        )
    return sheet_id, token, image_format


def cleanup_upload_paths(*paths: Path | None) -> None:
    for path in paths:
        if path is not None:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                logger.exception("Could not clean up an incomplete answer-sheet upload")



def record_scan_batch_failure(
    scan_batch_id: UUID | None,
    *,
    failed: bool,
    actor_id: UUID,
    reason_code: str,
) -> None:
    """Atomically count and audit a rejected or failed page for an active session."""
    if scan_batch_id is None:
        return
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """UPDATE scan_batches
                   SET total_pages = total_pages + 1,
                       rejected_pages = rejected_pages + %s,
                       failed_pages = failed_pages + %s
                   WHERE id = %s AND status = 'active'
                   RETURNING exam_id, total_pages, rejected_pages, failed_pages""",
                (0 if failed else 1, 1 if failed else 0, scan_batch_id),
            )
            updated = cur.fetchone()
            if updated:
                cur.execute(
                    """INSERT INTO audit_logs
                           (actor_id, action, entity_type, entity_id, details)
                       VALUES (%s, %s, 'scan_batch', %s, %s)""",
                    (
                        actor_id,
                        "scanner_page.failed" if failed else "scanner_page.rejected",
                        scan_batch_id,
                        Jsonb({
                            "exam_id": str(updated["exam_id"]),
                            "reason_code": reason_code,
                            "total_pages": updated["total_pages"],
                            "rejected_pages": updated["rejected_pages"],
                            "failed_pages": updated["failed_pages"],
                        }),
                    ),
                )
    except Exception:
        logger.exception("Could not record failed page for scanner session %s", scan_batch_id)


def validate_answer_key(answer_key: dict[str, str], question_count: int) -> None:
    if any(
        not question.isdigit()
        or int(question) < 1
        or int(question) > question_count
        or not answer.strip()
        or len(answer) > 10
        for question, answer in answer_key.items()
    ):
        raise HTTPException(
            status_code=422,
            detail="Answer key must contain non-empty answers for valid question numbers",
        )


def validate_question_marks(
    answer_key: dict[str, str],
    question_marks: dict[str, Decimal],
    question_count: int,
    total_marks: Decimal,
) -> None:
    expected_questions = {str(number) for number in range(1, question_count + 1)}
    if set(answer_key) != expected_questions or set(question_marks) != expected_questions:
        raise HTTPException(
            status_code=422,
            detail="Provide an answer and a mark for every question",
        )
    if any(
        not mark.is_finite() or mark <= 0 or mark.as_tuple().exponent < -2
        for mark in question_marks.values()
    ):
        raise HTTPException(
            status_code=422,
            detail="Question marks must be positive values with at most two decimal places",
        )
    if sum(question_marks.values(), Decimal("0")) != total_marks:
        raise HTTPException(
            status_code=422,
            detail="Question marks must sum to the exam total_marks",
        )


def connect():
    import psycopg
    return psycopg.connect(settings.database_url, row_factory=dict_row)


@router.post("/faculties", status_code=201)
def create_faculty(payload: FacultyCreate, user=Depends(require_roles("super_admin", "university_admin"))):
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """INSERT INTO faculties (code, name_ar, name_en)
                   VALUES (%s, %s, %s)
                   RETURNING id, code, name_ar, name_en, is_active, created_at""",
                (payload.code, payload.name_ar, payload.name_en),
            )
            record = cur.fetchone()
            cur.execute(
                """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
                   VALUES (%s, %s, %s, %s, %s)""",
                (user["id"], "faculty.created", "faculty", record["id"], Jsonb({"code": record["code"]})),
            )
            return record
    except Exception as exc:
        if "unique" in str(exc).lower():
            raise HTTPException(status_code=409, detail="Faculty code already exists")
        raise HTTPException(status_code=503, detail="Could not save faculty") from exc


@router.get("/faculties")
def list_faculties(user=Depends(get_current_user)):
    try:
        with connect() as conn, conn.cursor() as cur:
            if user["role"] in ("super_admin", "university_admin"):
                cur.execute("SELECT id, code, name_ar, name_en, is_active FROM faculties ORDER BY name_ar")
            else:
                cur.execute("SELECT id, code, name_ar, name_en, is_active FROM faculties WHERE id = %s", (user["faculty_id"],))
            return cur.fetchall()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Database unavailable") from exc


@router.post("/students", status_code=201)
def create_student(payload: StudentCreate, user=Depends(require_roles("super_admin", "university_admin", "faculty_admin"))):
    enforce_faculty_scope(user, payload.faculty_id)
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """INSERT INTO students (student_code, full_name, faculty_id, academic_year)
                   VALUES (%s, %s, %s, %s)
                   RETURNING id, student_code, full_name, faculty_id, academic_year, is_active""",
                (payload.student_code, payload.full_name, payload.faculty_id, payload.academic_year),
            )
            record = cur.fetchone()
            cur.execute(
                """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
                   VALUES (%s, %s, %s, %s, %s)""",
                (user["id"], "student.created", "student", record["id"], Jsonb({"student_code": record["student_code"], "faculty_id": str(record["faculty_id"])})),
            )
            return record
    except Exception as exc:
        if "unique" in str(exc).lower():
            raise HTTPException(status_code=409, detail="Student code already exists")
        if "foreign key" in str(exc).lower():
            raise HTTPException(status_code=422, detail="Unknown faculty")
        raise HTTPException(status_code=503, detail="Could not save student") from exc


@router.get("/students")
def list_students(
    faculty_id: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user=Depends(get_current_user),
):
    scoped_faculty = faculty_id
    if user["role"] not in ("super_admin", "university_admin"):
        if scoped_faculty and str(scoped_faculty) != str(user["faculty_id"]):
            raise HTTPException(status_code=403, detail="Access to this faculty is not permitted")
        scoped_faculty = str(user["faculty_id"])
    try:
        with connect() as conn, conn.cursor() as cur:
            if scoped_faculty:
                cur.execute(
                    """SELECT id, student_code, full_name, faculty_id, academic_year, is_active
                       FROM students WHERE faculty_id = %s ORDER BY student_code LIMIT %s OFFSET %s""",
                    (scoped_faculty, limit, offset),
                )
            else:
                cur.execute(
                    """SELECT id, student_code, full_name, faculty_id, academic_year, is_active
                       FROM students ORDER BY student_code LIMIT %s OFFSET %s""",
                    (limit, offset),
                )
            return cur.fetchall()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Database unavailable") from exc


@router.post("/students/import", status_code=201)
async def import_students(
    faculty_id: str = Form(...),
    file: UploadFile = File(...),
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin")),
):
    try:
        selected_faculty = UUID(faculty_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid faculty_id") from exc
    enforce_faculty_scope(user, selected_faculty)

    content = await file.read(MAX_STUDENT_IMPORT_BYTES + 1)
    await file.close()
    if len(content) > MAX_STUDENT_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail="CSV file exceeds the 5 MB limit")
    try:
        text = content.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text), strict=True)
        headers = [header.strip() if header else "" for header in (reader.fieldnames or [])]
        if (
            not {"student_code", "full_name"}.issubset(headers)
            or len(headers) != len(set(headers))
            or set(headers) - {"student_code", "full_name", "academic_year"}
        ):
            raise HTTPException(
                status_code=422,
                detail="CSV headers must be student_code, full_name, and optional academic_year",
            )
        reader.fieldnames = headers

        students = []
        seen_codes = set()
        for line_number, row in enumerate(reader, start=2):
            if line_number > MAX_STUDENT_IMPORT_ROWS + 1:
                raise HTTPException(
                    status_code=413,
                    detail=f"CSV file exceeds the {MAX_STUDENT_IMPORT_ROWS}-row limit",
                )
            if None in row:
                raise HTTPException(
                    status_code=422,
                    detail=f"CSV line {line_number} has more columns than the header",
                )
            try:
                student = StudentCreate(
                    student_code=(row.get("student_code") or "").strip(),
                    full_name=(row.get("full_name") or "").strip(),
                    faculty_id=selected_faculty,
                    academic_year=(row.get("academic_year") or "").strip() or None,
                )
            except ValidationError as exc:
                raise HTTPException(
                    status_code=422,
                    detail=f"CSV line {line_number} contains invalid student fields",
                ) from exc
            if student.student_code in seen_codes:
                raise HTTPException(
                    status_code=422,
                    detail=f"CSV line {line_number} repeats a student_code",
                )
            seen_codes.add(student.student_code)
            students.append(student)
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=422, detail="CSV file must use UTF-8 encoding") from exc
    except csv.Error as exc:
        raise HTTPException(status_code=422, detail="CSV file is malformed") from exc

    if not students:
        raise HTTPException(status_code=422, detail="CSV file contains no student records")

    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT id FROM faculties WHERE id = %s", (selected_faculty,))
            if not cur.fetchone():
                raise HTTPException(status_code=422, detail="Unknown faculty")
            student_codes = [student.student_code for student in students]
            cur.execute(
                "SELECT student_code FROM students WHERE student_code = ANY(%s)",
                (student_codes,),
            )
            duplicates = [row["student_code"] for row in cur.fetchall()]
            if duplicates:
                raise HTTPException(
                    status_code=409,
                    detail=f"Import contains {len(duplicates)} student code(s) already in the system",
                )

            for student in students:
                cur.execute(
                    """INSERT INTO students (student_code, full_name, faculty_id, academic_year)
                       VALUES (%s, %s, %s, %s)
                       RETURNING id""",
                    (
                        student.student_code,
                        student.full_name,
                        student.faculty_id,
                        student.academic_year,
                    ),
                )
                student_id = cur.fetchone()["id"]
                cur.execute(
                    """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
                       VALUES (%s, %s, %s, %s, %s)""",
                    (
                        user["id"],
                        "student.imported",
                        "student",
                        student_id,
                        Jsonb(
                            {
                                "student_code": student.student_code,
                                "faculty_id": str(selected_faculty),
                            }
                        ),
                    ),
                )
        return {"imported_count": len(students)}
    except HTTPException:
        raise
    except psycopg.errors.UniqueViolation as exc:
        raise HTTPException(
            status_code=409,
            detail="Import conflicts with a student record created concurrently",
        ) from exc
    except psycopg.errors.ForeignKeyViolation as exc:
        raise HTTPException(status_code=422, detail="Unknown faculty") from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not import students") from exc



def validate_template_layout(layout: dict, page_width_mm: Decimal, page_height_mm: Decimal, question_count: int | None = None) -> None:
    if layout.get("coordinate_system") != "normalized":
        raise HTTPException(status_code=422, detail="Template coordinates must use normalized units")
    page = layout.get("page")
    if not isinstance(page, dict):
        raise HTTPException(status_code=422, detail="Template layout must define page dimensions")
    try:
        dimensions_match = Decimal(str(page.get("width_mm"))) == page_width_mm and Decimal(str(page.get("height_mm"))) == page_height_mm
    except Exception as exc:
        raise HTTPException(status_code=422, detail="Invalid layout page dimensions") from exc
    if not dimensions_match:
        raise HTTPException(status_code=422, detail="Layout page dimensions must match template dimensions")

    def valid_roi(roi):
        return isinstance(roi, list) and len(roi) == 4 and all(isinstance(v, (int, float)) for v in roi) and all(0 <= v <= 1 for v in roi) and roi[2] > 0 and roi[3] > 0 and roi[0] + roi[2] <= 1 and roi[1] + roi[3] <= 1

    fiducials = layout.get("fiducials")
    if not isinstance(fiducials, list) or len(fiducials) != 4:
        raise HTTPException(status_code=422, detail="Exactly four fiducial regions are required by the current registration engine")
    ids = set()
    for marker in fiducials:
        if not isinstance(marker, dict) or not isinstance(marker.get("id"), str) or not valid_roi(marker.get("roi")):
            raise HTTPException(status_code=422, detail="Each fiducial requires a unique id and normalized ROI")
        if marker["id"] in ids:
            raise HTTPException(status_code=422, detail="Fiducial IDs must be unique")
        ids.add(marker["id"])
    identity = layout.get("identity")
    if not isinstance(identity, dict) or not valid_roi(identity.get("qr_roi")):
        raise HTTPException(status_code=422, detail="A normalized QR identity ROI is required")

    seat_grid = identity.get("seat_number")
    form_grid = identity.get("form_number")
    if seat_grid is not None or form_grid is not None:
        expected_digits = [str(number) for number in range(10)]
        columns = seat_grid.get("columns") if isinstance(seat_grid, dict) else None
        if (
            not isinstance(seat_grid, dict)
            or seat_grid.get("rows") != 10
            or seat_grid.get("columns_count") != 4
            or seat_grid.get("digits") != expected_digits
            or not isinstance(columns, list)
            or len(columns) != 4
        ):
            raise HTTPException(status_code=422, detail="Seat number grid must be exactly four columns by ten digits")
        for index, column in enumerate(columns, start=1):
            rois = column.get("rois") if isinstance(column, dict) else None
            if (
                not isinstance(column, dict)
                or column.get("position") != index
                or not isinstance(rois, dict)
                or list(rois.keys()) != expected_digits
                or any(not valid_roi(roi) for roi in rois.values())
            ):
                raise HTTPException(status_code=422, detail="Each seat-number column must define digit ROIs 0 through 9")
        labels = form_grid.get("labels") if isinstance(form_grid, dict) else None
        form_rois = form_grid.get("rois") if isinstance(form_grid, dict) else None
        allowed_labels = (["A", "B", "C", "D"], ["1", "2", "3", "4"])
        if (
            not isinstance(form_grid, dict)
            or labels not in allowed_labels
            or not isinstance(form_rois, dict)
            or list(form_rois.keys()) != labels
            or any(not valid_roi(roi) for roi in form_rois.values())
        ):
            raise HTTPException(status_code=422, detail="Answer form grid must contain one row with A-D or 1-4")
    questions = layout.get("questions")
    if not isinstance(questions, list) or not questions:
        raise HTTPException(status_code=422, detail="Template must define question ROIs")
    numbers = []
    for question in questions:
        if not isinstance(question, dict) or not isinstance(question.get("question_no"), int):
            raise HTTPException(status_code=422, detail="Each question requires an integer question_no")
        numbers.append(question["question_no"])
        options = question.get("options")
        if not isinstance(options, dict) or len(options) < 2:
            raise HTTPException(status_code=422, detail="Each question requires at least two answer options")
        for option, roi in options.items():
            if not isinstance(option, str) or not option or not valid_roi(roi):
                raise HTTPException(status_code=422, detail="Each answer option requires a valid normalized ROI")
    if sorted(numbers) != list(range(1, len(questions) + 1)):
        raise HTTPException(status_code=422, detail="Question numbers must be sequential starting at 1")
    if question_count is not None and len(questions) != question_count:
        raise HTTPException(status_code=422, detail="Template question count does not match the exam")


@router.post("/answer-sheet-templates", status_code=201)
def create_answer_sheet_template(payload: AnswerSheetTemplateCreate, user=Depends(require_roles("super_admin", "university_admin"))):
    validate_template_layout(payload.layout, payload.page_width_mm, payload.page_height_mm)
    canonical = json.dumps(payload.layout, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """INSERT INTO answer_sheet_templates
                   (template_code, version, display_name, page_width_mm, page_height_mm, orientation, reference_dpi, layout, layout_sha256, created_by)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   RETURNING id, template_code, version, display_name, page_width_mm, page_height_mm, orientation, reference_dpi, layout_sha256, status, created_at""",
                (payload.template_code, payload.version, payload.display_name, payload.page_width_mm, payload.page_height_mm, payload.orientation, payload.reference_dpi, Jsonb(payload.layout), digest, user["id"]),
            )
            record = cur.fetchone()
            cur.execute(
                """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
                   VALUES (%s, 'answer_sheet_template.created', 'answer_sheet_template', %s, %s)""",
                (user["id"], record["id"], Jsonb({"template_code": payload.template_code, "version": payload.version, "layout_sha256": digest})),
            )
            return record
    except psycopg.errors.UniqueViolation as exc:
        raise HTTPException(status_code=409, detail="Template code and version already exist") from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not create answer-sheet template") from exc


@router.get("/answer-sheet-templates")
def list_answer_sheet_templates(status: str | None = Query(default=None, pattern="^(draft|approved)$"), limit: int = Query(default=50, ge=1, le=200), offset: int = Query(default=0, ge=0), user=Depends(require_roles("super_admin", "university_admin", "faculty_admin", "exam_operator", "reviewer"))):
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """SELECT id, template_code, version, display_name, page_width_mm, page_height_mm, orientation, reference_dpi, layout_sha256, status, approved_at, created_at
                   FROM answer_sheet_templates WHERE (%s IS NULL OR status = %s)
                   ORDER BY template_code, version DESC LIMIT %s OFFSET %s""",
                (status, status, limit, offset),
            )
            return cur.fetchall()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not list answer-sheet templates") from exc


@router.post("/answer-sheet-templates/{template_id}/approve")
def approve_answer_sheet_template(template_id: UUID, user=Depends(require_roles("super_admin", "university_admin"))):
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT id, template_code, version, page_width_mm, page_height_mm, layout FROM answer_sheet_templates WHERE id = %s FOR UPDATE", (template_id,))
            template = cur.fetchone()
            if not template:
                raise HTTPException(status_code=404, detail="Template not found")
            validate_template_layout(template["layout"], template["page_width_mm"], template["page_height_mm"])
            cur.execute(
                """UPDATE answer_sheet_templates SET status = 'approved', approved_by = %s, approved_at = NOW()
                   WHERE id = %s AND status = 'draft'
                   RETURNING id, template_code, version, display_name, layout_sha256, status, approved_by, approved_at""",
                (user["id"], template_id),
            )
            approved = cur.fetchone()
            if not approved:
                raise HTTPException(status_code=409, detail="Only a draft template can be approved")
            cur.execute(
                """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
                   VALUES (%s, 'answer_sheet_template.approved', 'answer_sheet_template', %s, %s)""",
                (user["id"], template_id, Jsonb({"template_code": template["template_code"], "version": template["version"]})),
            )
            return approved
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not approve answer-sheet template") from exc


@router.post("/exams", status_code=201)
def create_exam(payload: ExamCreate, user=Depends(require_roles("super_admin", "university_admin", "faculty_admin"))):
    enforce_faculty_scope(user, payload.faculty_id)
    validate_answer_key(payload.answer_key, payload.question_count)
    try:
        with connect() as conn, conn.cursor() as cur:
            if payload.answer_sheet_template_id:
                cur.execute("SELECT layout, page_width_mm, page_height_mm FROM answer_sheet_templates WHERE id = %s AND status = 'approved'", (payload.answer_sheet_template_id,))
                template = cur.fetchone()
                if not template:
                    raise HTTPException(status_code=422, detail="Exam requires an approved answer-sheet template")
                validate_template_layout(template["layout"], template["page_width_mm"], template["page_height_mm"], payload.question_count)
            cur.execute(
                """INSERT INTO exams
                   (faculty_id, course_code, course_name, exam_title, exam_date,
                    duration_minutes, total_marks, question_count, answer_key, answer_sheet_template_id)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   RETURNING id, faculty_id, course_code, course_name, exam_title,
                             exam_date, duration_minutes, total_marks, question_count, answer_sheet_template_id, status, created_at""",
                (payload.faculty_id, payload.course_code, payload.course_name, payload.exam_title,
                 payload.exam_date, payload.duration_minutes, payload.total_marks,
                 payload.question_count, Jsonb(payload.answer_key), payload.answer_sheet_template_id),
            )
            record = cur.fetchone()
            cur.execute(
                """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
                   VALUES (%s, %s, %s, %s, %s)""",
                (user["id"], "exam.created", "exam", record["id"], Jsonb({"exam_title": record["exam_title"], "faculty_id": str(record["faculty_id"])})),
            )
            return record
    except HTTPException:
        raise
    except Exception as exc:
        if "foreign key" in str(exc).lower():
            raise HTTPException(status_code=422, detail="Unknown faculty")
        raise HTTPException(status_code=503, detail="Could not save exam") from exc


@router.get("/exams")
def list_exams(
    faculty_id: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user=Depends(get_current_user),
):
    scoped_faculty = faculty_id
    if user["role"] not in ("super_admin", "university_admin"):
        if scoped_faculty and str(scoped_faculty) != str(user["faculty_id"]):
            raise HTTPException(status_code=403, detail="Access to this faculty is not permitted")
        scoped_faculty = str(user["faculty_id"])
    try:
        with connect() as conn, conn.cursor() as cur:
            if scoped_faculty:
                cur.execute(
                    """SELECT id, faculty_id, course_code, course_name, exam_title, exam_date,
                              duration_minutes, total_marks, question_count, status, created_at
                       FROM exams WHERE faculty_id = %s ORDER BY exam_date DESC LIMIT %s OFFSET %s""",
                    (scoped_faculty, limit, offset),
                )
            else:
                cur.execute(
                    """SELECT id, faculty_id, course_code, course_name, exam_title, exam_date,
                              duration_minutes, total_marks, question_count, status, created_at
                       FROM exams ORDER BY exam_date DESC LIMIT %s OFFSET %s""",
                    (limit, offset),
                )
            return cur.fetchall()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Database unavailable") from exc


@router.get("/exams/{exam_id}")
def get_exam(
    exam_id: UUID,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin")),
):
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """SELECT id, faculty_id, course_code, course_name, exam_title, exam_date,
                          duration_minutes, total_marks, question_count, answer_key, status, created_at,
                          COALESCE(
                              (SELECT jsonb_object_agg(question_number::text, marks)
                               FROM exam_question_marks WHERE exam_id = exams.id),
                              '{}'::jsonb
                          ) AS question_marks
                   FROM exams WHERE id = %s""",
                (exam_id,),
            )
            exam = cur.fetchone()
            if not exam:
                raise HTTPException(status_code=404, detail="Exam not found")
            enforce_faculty_scope(user, exam["faculty_id"])
            return exam
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Database unavailable") from exc


@router.put("/exams/{exam_id}/answer-key")
def update_exam_answer_key(
    exam_id: UUID,
    payload: AnswerKeyUpdate,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin")),
):
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """SELECT id, faculty_id, question_count, total_marks, status
                   FROM exams WHERE id = %s FOR UPDATE""",
                (exam_id,),
            )
            exam = cur.fetchone()
            if not exam:
                raise HTTPException(status_code=404, detail="Exam not found")
            enforce_faculty_scope(user, exam["faculty_id"])
            if exam["status"] != "draft":
                raise HTTPException(
                    status_code=409,
                    detail="Answer keys can only be changed while an exam is a draft",
                )
            cur.execute(
                "SELECT 1 FROM answer_sheets WHERE exam_id = %s LIMIT 1",
                (exam_id,),
            )
            if cur.fetchone():
                raise HTTPException(
                    status_code=409,
                    detail="Answer keys cannot be changed after answer sheets are received",
                )
            validate_answer_key(payload.answer_key, exam["question_count"])
            validate_question_marks(
                payload.answer_key,
                payload.question_marks,
                exam["question_count"],
                exam["total_marks"],
            )
            cur.execute(
                "UPDATE exams SET answer_key = %s WHERE id = %s RETURNING answer_key",
                (Jsonb(payload.answer_key), exam_id),
            )
            answer_key = cur.fetchone()["answer_key"]
            cur.execute("DELETE FROM exam_question_marks WHERE exam_id = %s", (exam_id,))
            cur.executemany(
                """INSERT INTO exam_question_marks (exam_id, question_number, marks)
                   VALUES (%s, %s, %s)""",
                [
                    (exam_id, int(question_number), marks)
                    for question_number, marks in payload.question_marks.items()
                ],
            )
            cur.execute(
                """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
                   VALUES (%s, %s, %s, %s, %s)""",
                (
                    user["id"],
                    "exam.answer_key.updated",
                    "exam",
                    exam_id,
                    Jsonb(
                        {
                            "question_count": len(answer_key),
                            "weight_count": len(payload.question_marks),
                            "faculty_id": str(exam["faculty_id"]),
                        }
                    ),
                ),
            )
            question_marks = {
                question_number: marks
                for question_number, marks in payload.question_marks.items()
            }
            return {
                "exam_id": exam_id,
                "answer_key": answer_key,
                "question_marks": question_marks,
            }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not update answer key") from exc


@router.patch("/exams/{exam_id}/status")
def update_exam_status(
    exam_id: UUID,
    payload: ExamStatusUpdate,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin")),
):
    transitions = {
        "draft": "approved",
        "approved": "open",
        "open": "closed",
    }
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """SELECT id, faculty_id, status, question_count, total_marks, answer_key
                   FROM exams WHERE id = %s FOR UPDATE""",
                (exam_id,),
            )
            exam = cur.fetchone()
            if not exam:
                raise HTTPException(status_code=404, detail="Exam not found")
            enforce_faculty_scope(user, exam["faculty_id"])
            if transitions.get(exam["status"]) != payload.status:
                raise HTTPException(
                    status_code=409,
                    detail=f"Exam cannot transition from {exam['status']} to {payload.status}",
                )
            if payload.status in ("approved", "open"):
                cur.execute(
                    """SELECT question_number, marks FROM exam_question_marks
                       WHERE exam_id = %s""",
                    (exam_id,),
                )
                question_marks = {
                    str(row["question_number"]): row["marks"]
                    for row in cur.fetchall()
                }
                expected_questions = {
                    str(number) for number in range(1, exam["question_count"] + 1)
                }
                if (
                    set(exam["answer_key"]) != expected_questions
                    or set(question_marks) != expected_questions
                    or sum(question_marks.values(), Decimal("0"))
                    != exam["total_marks"]
                ):
                    raise HTTPException(
                        status_code=409,
                        detail="Complete the answer key and question weights before approval",
                    )
            cur.execute(
                "UPDATE exams SET status = %s WHERE id = %s",
                (payload.status, exam_id),
            )
            cur.execute(
                """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
                   VALUES (%s, %s, %s, %s, %s)""",
                (
                    user["id"],
                    "exam.status.changed",
                    "exam",
                    exam_id,
                    Jsonb({"from": exam["status"], "to": payload.status}),
                ),
            )
        return {"exam_id": exam_id, "status": payload.status}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not update exam status") from exc



@router.post("/exams/{exam_id}/answer-sheet-pdfs", status_code=200)
def generate_personalized_answer_sheet_pdf(
    exam_id: UUID,
    payload: AnswerSheetIdentityCreate,
    user=Depends(
        require_roles(
            "super_admin", "university_admin", "faculty_admin", "exam_operator"
        )
    ),
):
    """Issue/rotate a one-time identity and return its approved-template PDF."""
    token = secrets.token_urlsafe(32)
    sheet_id = uuid4()
    token_hash = hashlib.sha256(token.encode("ascii")).digest()

    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """SELECT id, faculty_id, status, answer_sheet_template_id
                   FROM exams WHERE id = %s FOR UPDATE""",
                (exam_id,),
            )
            exam = cur.fetchone()
            if not exam:
                raise HTTPException(status_code=404, detail="Exam not found")
            enforce_faculty_scope(user, exam["faculty_id"])
            if exam["status"] != "open":
                raise HTTPException(
                    status_code=409,
                    detail="PDF sheets can only be issued for open exams",
                )
            if not exam["answer_sheet_template_id"]:
                raise HTTPException(
                    status_code=409,
                    detail="The exam has no approved answer-sheet template",
                )

            cur.execute(
                """SELECT id FROM students
                   WHERE id = %s AND faculty_id = %s AND is_active = TRUE""",
                (payload.student_id, exam["faculty_id"]),
            )
            if not cur.fetchone():
                raise HTTPException(
                    status_code=422,
                    detail="Student is inactive, unknown, or belongs to another faculty",
                )
            cur.execute(
                """SELECT 1 FROM exam_enrollments
                   WHERE exam_id = %s AND student_id = %s AND status = 'enrolled'""",
                (exam_id, payload.student_id),
            )
            if not cur.fetchone():
                raise HTTPException(
                    status_code=409,
                    detail="Student must be enrolled in this exam before an answer sheet is issued",
                )

            cur.execute(
                """SELECT id, status, image_storage_key FROM answer_sheets
                   WHERE exam_id = %s AND student_id = %s FOR UPDATE""",
                (exam_id, payload.student_id),
            )
            existing_sheet = cur.fetchone()
            if existing_sheet:
                if existing_sheet["status"] != "issued" or existing_sheet["image_storage_key"]:
                    raise HTTPException(
                        status_code=409,
                        detail="An answer sheet already exists and cannot be reissued",
                    )
                sheet_id = existing_sheet["id"]

            cur.execute(
                """SELECT id, template_code, version, display_name,
                          page_width_mm, page_height_mm, orientation,
                          reference_dpi, layout, layout_sha256
                   FROM answer_sheet_templates
                   WHERE id = %s AND status = 'approved'""",
                (exam["answer_sheet_template_id"],),
            )
            template = cur.fetchone()
            if not template:
                raise HTTPException(
                    status_code=409,
                    detail="The exam template is not approved or is unavailable",
                )
            validate_template_layout(
                template["layout"],
                template["page_width_mm"],
                template["page_height_mm"],
            )

            qr_payload = f"portsaid-exam:v1:{sheet_id}:{token}"
            qr_png = base64.b64decode(create_identity_qr(qr_payload), validate=True)
            pdf_bytes = render_answer_sheet_pdf(
                template=template,
                qr_png=qr_png,
                exam_id=str(exam_id),
                sheet_id=str(sheet_id),
            )

            if existing_sheet:
                cur.execute(
                    """UPDATE answer_sheets
                       SET identity_token_hash = %s, form_serial = %s,
                           template_id = %s
                       WHERE id = %s""",
                    (token_hash, str(sheet_id), template["id"], sheet_id),
                )
                audit_action = "answer_sheet.pdf.reissued"
            else:
                cur.execute(
                    """INSERT INTO answer_sheets
                           (id, exam_id, student_id, form_serial, status,
                            identity_token_hash, template_id)
                       VALUES (%s, %s, %s, %s, 'issued', %s, %s)""",
                    (
                        sheet_id, exam_id, payload.student_id, str(sheet_id),
                        token_hash, template["id"],
                    ),
                )
                audit_action = "answer_sheet.pdf.issued"

            cur.execute(
                """INSERT INTO audit_logs
                       (actor_id, action, entity_type, entity_id, details)
                   VALUES (%s, %s, 'answer_sheet', %s, %s)""",
                (
                    user["id"],
                    audit_action,
                    sheet_id,
                    Jsonb(
                        {
                            "exam_id": str(exam_id),
                            "template_id": str(template["id"]),
                            "template_code": template["template_code"],
                            "template_version": template["version"],
                            "layout_sha256": template["layout_sha256"],
                            "output": "application/pdf",
                        }
                    ),
                ),
            )

        filename = f"answer-sheet-{str(sheet_id)}.pdf"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )
    except HTTPException:
        raise
    except psycopg.errors.UniqueViolation as exc:
        raise HTTPException(
            status_code=409,
            detail="An answer sheet already exists for this student and exam",
        ) from exc
    except Exception as exc:
        logger.exception("Could not generate personalized answer-sheet PDF")
        raise HTTPException(
            status_code=503, detail="Could not generate answer-sheet PDF"
        ) from exc


@router.post("/exams/{exam_id}/answer-sheet-identities", status_code=201)
def issue_answer_sheet_identity(
    exam_id: UUID,
    payload: AnswerSheetIdentityCreate,
    user=Depends(
        require_roles(
            "super_admin", "university_admin", "faculty_admin", "exam_operator"
        )
    ),
):
    token = secrets.token_urlsafe(32)
    sheet_id = uuid4()
    token_hash = hashlib.sha256(token.encode("ascii")).digest()

    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT id, faculty_id, status, answer_sheet_template_id FROM exams WHERE id = %s FOR UPDATE",
                (exam_id,),
            )
            exam = cur.fetchone()
            if not exam:
                raise HTTPException(status_code=404, detail="Exam not found")
            enforce_faculty_scope(user, exam["faculty_id"])
            if exam["status"] != "open":
                raise HTTPException(
                    status_code=409,
                    detail="Answer-sheet identities can only be issued for open exams",
                )

            cur.execute(
                """SELECT id FROM students
                   WHERE id = %s AND faculty_id = %s AND is_active = TRUE""",
                (payload.student_id, exam["faculty_id"]),
            )
            if not cur.fetchone():
                raise HTTPException(
                    status_code=422,
                    detail="Student is inactive, unknown, or belongs to another faculty",
                )
            cur.execute(
                """SELECT 1 FROM exam_enrollments
                   WHERE exam_id = %s AND student_id = %s AND status = 'enrolled'""",
                (exam_id, payload.student_id),
            )
            if not cur.fetchone():
                raise HTTPException(
                    status_code=409,
                    detail="Student must be enrolled in this exam before an answer sheet is issued",
                )

            cur.execute(
                """SELECT id, status, image_storage_key FROM answer_sheets
                   WHERE exam_id = %s AND student_id = %s FOR UPDATE""",
                (exam_id, payload.student_id),
            )
            existing_sheet = cur.fetchone()
            if existing_sheet:
                if existing_sheet["status"] != "issued" or existing_sheet["image_storage_key"]:
                    raise HTTPException(
                        status_code=409,
                        detail="An answer sheet already exists for this student and exam",
                    )
                sheet_id = existing_sheet["id"]
                action = "answer_sheet.identity_reissued"
            else:
                action = "answer_sheet.identity_issued"

            qr_payload = f"portsaid-exam:v1:{sheet_id}:{token}"
            qr_image = create_identity_qr(qr_payload)
            if existing_sheet:
                cur.execute(
                    """UPDATE answer_sheets
                       SET identity_token_hash = %s, form_serial = %s,
                           template_id = COALESCE(template_id, %s)
                       WHERE id = %s""",
                    (token_hash, str(sheet_id), exam["answer_sheet_template_id"], sheet_id),
                )
            else:
                cur.execute(
                    """INSERT INTO answer_sheets
                           (id, exam_id, student_id, form_serial, status,
                            identity_token_hash, template_id)
                       VALUES (%s, %s, %s, %s, 'issued', %s, %s)""",
                    (sheet_id, exam_id, payload.student_id, str(sheet_id), token_hash, exam["answer_sheet_template_id"]),
                )

            cur.execute(
                """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
                   VALUES (%s, %s, %s, %s, %s)""",
                (
                    user["id"],
                    action,
                    "answer_sheet",
                    sheet_id,
                    Jsonb({"exam_id": str(exam_id)}),
                ),
            )
        return {
            "answer_sheet_id": sheet_id,
            "exam_id": exam_id,
            "status": "issued",
            "qr_payload": qr_payload,
            "qr_code_png_base64": qr_image,
        }
    except HTTPException:
        raise
    except psycopg.errors.UniqueViolation as exc:
        raise HTTPException(
            status_code=409,
            detail="An answer sheet already exists for this student and exam",
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=503, detail="Could not issue answer-sheet identity"
        ) from exc



@router.post("/exams/{exam_id}/scan-sessions", status_code=201)
def create_scanner_session(
    exam_id: UUID,
    payload: ScannerSessionCreate,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin", "exam_operator")),
):
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT faculty_id, status, answer_sheet_template_id
               FROM exams WHERE id = %s FOR SHARE""",
            (exam_id,),
        )
        exam = cur.fetchone()
        if not exam:
            raise HTTPException(status_code=404, detail="Exam not found")
        enforce_faculty_scope(user, exam["faculty_id"])
        if exam["status"] not in ("open", "closed"):
            raise HTTPException(
                status_code=409,
                detail="Scanner sessions can only be opened for open or closed exams",
            )
        template_id = exam["answer_sheet_template_id"]
        if template_id:
            cur.execute(
                "SELECT id FROM answer_sheet_templates WHERE id = %s AND status = 'approved'",
                (template_id,),
            )
            if not cur.fetchone():
                raise HTTPException(status_code=409, detail="The exam template is not approved")
        cur.execute(
            """INSERT INTO scan_batches
                   (exam_id, operator_id, source_device, scanner_code, scanner_model,
                    template_id, status, started_at)
               VALUES (%s, %s, %s, %s, %s, %s, 'active', NOW())
               RETURNING id, exam_id, operator_id, source_device, scanner_code,
                         scanner_model, template_id, status, total_pages,
                         accepted_pages, rejected_pages, failed_pages, started_at,
                         completed_at""",
            (exam_id, user["id"], payload.source_device, payload.scanner_code,
             payload.scanner_model, template_id),
        )
        session = cur.fetchone()
        cur.execute(
            """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
               VALUES (%s, 'scanner_session.started', 'scan_batch', %s, %s)""",
            (user["id"], session["id"], Jsonb({
                "exam_id": str(exam_id),
                "scanner_code": payload.scanner_code,
                "scanner_model": payload.scanner_model,
                "template_id": str(template_id) if template_id else None,
            })),
        )
    return session


def _build_exam_scanner_aggregate(exam_id: UUID, user):
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT faculty_id FROM exams WHERE id = %s", (exam_id,))
        exam = cur.fetchone()
        if not exam:
            raise HTTPException(status_code=404, detail="Exam not found")
        enforce_faculty_scope(user, exam["faculty_id"])
        cur.execute(
            """SELECT b.id, b.status, b.scanner_code, b.scanner_model,
                      b.total_pages, b.accepted_pages, b.rejected_pages, b.failed_pages
               FROM scan_batches b WHERE b.exam_id = %s
               ORDER BY b.started_at, b.id""",
            (exam_id,),
        )
        sessions = cur.fetchall()
        cur.execute(
            """SELECT b.id AS session_id, b.scanner_code, b.scanner_model,
                      a.action, a.details->>'reason_code' AS reason_code
               FROM scan_batches b
               JOIN audit_logs a
                 ON (a.entity_type = 'scan_batch' AND a.entity_id = b.id)
                 OR (a.entity_type = 'answer_sheet'
                     AND a.details->>'scan_batch_id' = b.id::text)
               WHERE b.exam_id = %s
                 AND a.action IN ('scanner_page.rejected', 'scanner_page.failed')""",
            (exam_id,),
        )
        events = cur.fetchall()

    total = {"sessions": len(sessions), "attempts": 0, "accepted": 0,
             "rejected": 0, "failed": 0, "unclassified": 0,
             "counter_mismatch_sessions": 0, "counter_mismatch_pages": 0}
    status_counts = {}
    scanners = {}
    for row in sessions:
        status_counts[row["status"]] = status_counts.get(row["status"], 0) + 1
        attempts = int(row["total_pages"] or 0)
        accepted = int(row["accepted_pages"] or 0)
        rejected = int(row["rejected_pages"] or 0)
        failed = int(row["failed_pages"] or 0)
        classified = accepted + rejected + failed
        unclassified = max(0, attempts - classified)
        mismatch_pages = max(0, classified - attempts)
        if mismatch_pages:
            total["counter_mismatch_sessions"] += 1
            total["counter_mismatch_pages"] += mismatch_pages
        for key, value in (("attempts", attempts), ("accepted", accepted),
                           ("rejected", rejected), ("failed", failed),
                           ("unclassified", unclassified)):
            total[key] += value
        key = (row["scanner_code"] or "غير محدد", row["scanner_model"] or "غير محدد")
        item = scanners.setdefault(key, {
            "scanner_code": key[0], "scanner_model": key[1], "sessions": 0,
            "attempts": 0, "accepted": 0, "rejected": 0, "failed": 0,
            "unclassified": 0, "audited_reject_fail_events": 0,
        })
        item["sessions"] += 1
        item["attempts"] += attempts
        item["accepted"] += accepted
        item["rejected"] += rejected
        item["failed"] += failed
        item["unclassified"] += unclassified

    reasons = {}
    for event in events:
        code = event["reason_code"] or "غير مسجل"
        action_label = "رفض" if event["action"] == "scanner_page.rejected" else "فشل"
        key = (action_label, code)
        reasons[key] = reasons.get(key, 0) + 1
        scanner_key = (event["scanner_code"] or "غير محدد",
                       event["scanner_model"] or "غير محدد")
        item = scanners.get(scanner_key)
        if item:
            item["audited_reject_fail_events"] += 1

    denominator = total["attempts"]
    percentages = {
        key: round(total[key] * 100 / denominator, 2) if denominator else 0
        for key in ("accepted", "rejected", "failed", "unclassified")
    }
    scanner_rows = []
    for item in scanners.values():
        item["audit_coverage"] = (
            "توجد أحداث رفض/فشل مدققة" if item["audited_reject_fail_events"]
            else "لا توجد أحداث رفض/فشل مدققة؛ لا يمكن تقييم تغطية الأسباب"
        )
        scanner_rows.append(item)
    return {
        "exam_id": str(exam_id),
        "summary": total,
        "percentages_of_attempts": percentages,
        "session_status_counts": status_counts,
        "reason_distribution": [
            {"type": key[0], "reason_code": key[1], "count": count}
            for key, count in sorted(reasons.items())
        ],
        "scanner_comparison": sorted(
            scanner_rows, key=lambda item: (item["scanner_code"], item["scanner_model"])
        ),
        "audit_event_count": len(events),
        "dataset_scope": "جميع جلسات هذا الامتحان فقط",
        "interpretation_note": (
            "المؤشرات تصف استقبال الصفحات وسجل التدقيق، ولا تقيس دقة OMR أو صحة التصحيح. "
            "الجلسات النشطة والمكتملة معروضة ضمن الإجمالي مع فصل حالتها."
        ),
    }


@router.get("/exams/{exam_id}/scan-sessions/aggregate")
def aggregate_exam_scanner_sessions(
    exam_id: UUID,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin", "exam_operator", "reviewer")),
):
    return _build_exam_scanner_aggregate(exam_id, user)


@router.get("/exams/{exam_id}/scan-sessions/aggregate.csv")
def export_exam_scanner_aggregate(
    exam_id: UUID,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin", "exam_operator", "reviewer")),
):
    report = _build_exam_scanner_aggregate(exam_id, user)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    def write_row(values):
        writer.writerow([
            ("'" + value) if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r"))
            else value for value in values
        ])
    write_row(["نوع التقرير", "التقرير التجميعي لجلسات المسح"])
    write_row(["معرف الامتحان", report["exam_id"]])
    write_row(["عدد الجلسات", report["summary"]["sessions"]])
    write_row(["إجمالي المحاولات", report["summary"]["attempts"]])
    write_row(["مقبولة", report["summary"]["accepted"], report["percentages_of_attempts"]["accepted"]])
    write_row(["مرفوضة", report["summary"]["rejected"], report["percentages_of_attempts"]["rejected"]])
    write_row(["فاشلة", report["summary"]["failed"], report["percentages_of_attempts"]["failed"]])
    write_row(["غير مصنفة", report["summary"]["unclassified"], report["percentages_of_attempts"]["unclassified"]])
    write_row(["جلسات بها عدم اتساق في العدادات", report["summary"]["counter_mismatch_sessions"]])
    write_row(["صفحات زيادة في مجموع الفئات مقارنة بالإجمالي", report["summary"]["counter_mismatch_pages"]])
    write_row([])
    write_row(["الحالة", "عدد الجلسات"])
    for key, value in report["session_status_counts"].items():
        write_row([key, value])
    write_row([])
    write_row(["نوع الحدث", "سبب الرفض/الفشل", "عدد الأحداث"])
    for item in report["reason_distribution"]:
        write_row([item["type"], item["reason_code"], item["count"]])
    write_row([])
    write_row(["كود الماسح", "الطراز", "الجلسات", "المحاولات", "مقبولة", "مرفوضة", "فاشلة", "غير مصنفة", "أحداث رفض/فشل مدققة", "تغطية التدقيق"])
    for item in report["scanner_comparison"]:
        write_row([item["scanner_code"], item["scanner_model"], item["sessions"],
                   item["attempts"], item["accepted"], item["rejected"], item["failed"],
                   item["unclassified"], item["audited_reject_fail_events"], item["audit_coverage"]])
    content = "\ufeff" + output.getvalue()
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="exam-scan-aggregate-{exam_id}.csv"'},
    )


@router.get("/exams/{exam_id}/scan-sessions")
def list_scanner_sessions(
    exam_id: UUID,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin", "exam_operator", "reviewer")),
):
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT faculty_id FROM exams WHERE id = %s", (exam_id,))
        exam = cur.fetchone()
        if not exam:
            raise HTTPException(status_code=404, detail="Exam not found")
        enforce_faculty_scope(user, exam["faculty_id"])
        cur.execute(
            """SELECT b.id, b.exam_id, b.scanner_code, b.scanner_model,
                      b.source_device, b.template_id, b.status, b.total_pages,
                      b.accepted_pages, b.rejected_pages, b.failed_pages,
                      b.started_at, b.completed_at, b.operator_id,
                      u.full_name AS operator_name
               FROM scan_batches b
               LEFT JOIN users u ON u.id = b.operator_id
               WHERE b.exam_id = %s
               ORDER BY b.started_at DESC, b.id DESC
               LIMIT %s OFFSET %s""",
            (exam_id, limit, offset),
        )
        items = cur.fetchall()
        cur.execute("SELECT COUNT(*) AS count FROM scan_batches WHERE exam_id = %s", (exam_id,))
        count = cur.fetchone()["count"]
    return {"exam_id": exam_id, "items": items, "count": count, "limit": limit, "offset": offset}


@router.get("/scan-sessions/{session_id}")
def get_scanner_session(
    session_id: UUID,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin", "exam_operator", "reviewer")),
):
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT b.*, e.faculty_id, u.full_name AS operator_name
               FROM scan_batches b
               JOIN exams e ON e.id = b.exam_id
               LEFT JOIN users u ON u.id = b.operator_id
               WHERE b.id = %s""",
            (session_id,),
        )
        session = cur.fetchone()
        if not session:
            raise HTTPException(status_code=404, detail="Scanner session not found")
        enforce_faculty_scope(user, session["faculty_id"])
        cur.execute(
            """SELECT id AS answer_sheet_id, status, form_serial, received_at
               FROM answer_sheets WHERE scan_batch_id = %s
               ORDER BY received_at NULLS LAST, id""",
            (session_id,),
        )
        sheets = cur.fetchall()
        cur.execute(
            """SELECT a.id, a.action, a.created_at,
                      a.details->>'reason_code' AS reason_code,
                      u.full_name AS actor_name
               FROM audit_logs a
               LEFT JOIN users u ON u.id = a.actor_id
               WHERE (a.entity_type = 'scan_batch' AND a.entity_id = %s)
                  OR (a.entity_type = 'answer_sheet'
                      AND a.details->>'scan_batch_id' = %s)
               ORDER BY a.created_at DESC, a.id DESC
               LIMIT 200""",
            (session_id, str(session_id)),
        )
        events = cur.fetchall()
    session.pop("faculty_id", None)
    return {
        "session": session,
        "sheets": sheets,
        "sheet_count": len(sheets),
        "events": events,
        "events_limit": 200,
        "events_truncated": len(events) == 200,
    }


@router.get("/scan-sessions/{session_id}/report.csv")
def export_scanner_session_report(
    session_id: UUID,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin", "exam_operator", "reviewer")),
):
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT b.*, e.faculty_id, u.full_name AS operator_name
               FROM scan_batches b
               JOIN exams e ON e.id = b.exam_id
               LEFT JOIN users u ON u.id = b.operator_id
               WHERE b.id = %s""",
            (session_id,),
        )
        session = cur.fetchone()
        if not session:
            raise HTTPException(status_code=404, detail="Scanner session not found")
        enforce_faculty_scope(user, session["faculty_id"])
        cur.execute(
            """SELECT a.action, a.created_at,
                      a.details->>'reason_code' AS reason_code,
                      a.details->>'total_pages' AS total_pages,
                      a.details->>'rejected_pages' AS rejected_pages,
                      a.details->>'failed_pages' AS failed_pages,
                      u.full_name AS actor_name
               FROM audit_logs a
               LEFT JOIN users u ON u.id = a.actor_id
               WHERE (a.entity_type = 'scan_batch' AND a.entity_id = %s)
                  OR (a.entity_type = 'answer_sheet'
                      AND a.details->>'scan_batch_id' = %s)
               ORDER BY a.created_at, a.id""",
            (session_id, str(session_id)),
        )
        events = cur.fetchall()

    output = io.StringIO(newline="")
    writer = csv.writer(output)
    def write_row(values):
        safe_values = [
            ("'" + value) if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r"))
            else value
            for value in values
        ]
        writer.writerow(safe_values)
    write_row(["نوع التقرير", "تقرير جلسة مسح"])
    write_row(["معرف الجلسة", str(session["id"])])
    write_row(["معرف الامتحان", str(session["exam_id"])])
    write_row(["حالة الجلسة", session["status"]])
    write_row(["كود الماسح", session["scanner_code"] or ""])
    write_row(["طراز الماسح", session["scanner_model"] or ""])
    write_row(["جهاز المصدر", session["source_device"] or ""])
    write_row(["المشغل", session["operator_name"] or ""])
    write_row(["إجمالي محاولات الصفحات", session["total_pages"]])
    write_row(["صفحات مستلمة", session["accepted_pages"]])
    write_row(["صفحات مرفوضة", session["rejected_pages"]])
    write_row(["صفحات فشل معالجتها", session["failed_pages"]])
    write_row(["تاريخ البدء", session["started_at"].isoformat() if session["started_at"] else ""])
    write_row(["تاريخ الإنهاء", session["completed_at"].isoformat() if session["completed_at"] else ""])
    write_row([])
    write_row(["الحدث", "المستخدم", "سبب الرفض/الفشل", "التوقيت", "إجمالي المحاولات وقت الحدث", "المرفوض وقت الحدث", "الفاشل وقت الحدث"])
    for event in events:
        write_row([
            event["action"],
            event["actor_name"] or "",
            event["reason_code"] or "",
            event["created_at"].isoformat() if event["created_at"] else "",
            event["total_pages"] or "",
            event["rejected_pages"] or "",
            event["failed_pages"] or "",
        ])
    content = "\ufeff" + output.getvalue()
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="scanner-session-{session_id}.csv"'},
    )


@router.post("/scan-sessions/{session_id}/complete")
def complete_scanner_session(
    session_id: UUID,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin", "exam_operator")),
):
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT b.status, b.exam_id, e.faculty_id
               FROM scan_batches b JOIN exams e ON e.id = b.exam_id
               WHERE b.id = %s FOR UPDATE OF b""",
            (session_id,),
        )
        session = cur.fetchone()
        if not session:
            raise HTTPException(status_code=404, detail="Scanner session not found")
        enforce_faculty_scope(user, session["faculty_id"])
        if session["status"] != "active":
            raise HTTPException(status_code=409, detail="Only an active scanner session can be completed")
        cur.execute(
            """UPDATE scan_batches SET status = 'completed', completed_at = NOW()
               WHERE id = %s
               RETURNING id, exam_id, status, total_pages, accepted_pages,
                         rejected_pages, failed_pages, started_at, completed_at""",
            (session_id,),
        )
        result = cur.fetchone()
        cur.execute(
            """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
               VALUES (%s, 'scanner_session.completed', 'scan_batch', %s, %s)""",
            (user["id"], session_id, Jsonb({"exam_id": str(session["exam_id"])})),
        )
    return result


@router.post("/exams/{exam_id}/answer-sheets/intake", status_code=201)
async def receive_answer_sheet(
    exam_id: UUID,
    file: UploadFile = File(...),
    scan_batch_id: UUID | None = Form(default=None),
    user=Depends(
        require_roles(
            "super_admin", "university_admin", "faculty_admin", "exam_operator"
        )
    ),
):
    # Authorize access to the exam before reading or parsing the uploaded QR.
    # This prevents cross-faculty callers from probing ticket validity via 422/409
    # responses and avoids spending image-processing resources on unauthorized uploads.
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT faculty_id FROM exams WHERE id = %s", (exam_id,))
        exam_scope = cur.fetchone()
        if not exam_scope:
            raise HTTPException(status_code=404, detail="Exam not found")
        enforce_faculty_scope(user, exam_scope["faculty_id"])
        if scan_batch_id:
            cur.execute(
                """SELECT status, template_id FROM scan_batches
                   WHERE id = %s AND exam_id = %s""",
                (scan_batch_id, exam_id),
            )
            selected_session = cur.fetchone()
            if not selected_session:
                raise HTTPException(status_code=404, detail="Scanner session not found for this exam")
            if selected_session["status"] != "active":
                raise HTTPException(status_code=409, detail="Scanner session is not active")

    try:
        try:
            content = await file.read(MAX_ANSWER_SHEET_BYTES + 1)
        finally:
            await file.close()
        if len(content) > MAX_ANSWER_SHEET_BYTES:
            raise HTTPException(
                status_code=413, detail="Answer-sheet image exceeds the 10 MB limit"
            )
        sheet_id_text, token, image_format = read_identity_qr(content)
    except HTTPException as exc:
        record_scan_batch_failure(
            scan_batch_id,
            failed=exc.status_code >= 500,
            actor_id=user["id"],
            reason_code=f"http_{exc.status_code}",
        )
        raise
    except Exception:
        record_scan_batch_failure(
            scan_batch_id,
            failed=True,
            actor_id=user["id"],
            reason_code="processing_error",
        )
        raise
    token_hash = hashlib.sha256(token.encode("ascii")).digest()
    image_digest = hashlib.sha256(content).hexdigest()
    extension = {"JPEG": "jpg", "PNG": "png", "TIFF": "tiff"}[image_format]
    storage_key = (
        Path(str(exam_id))
        / sheet_id_text
        / f"{uuid4().hex}.{extension}"
    ).as_posix()
    storage_root = Path(settings.answer_sheet_storage_dir)
    stored_path = storage_root / storage_key
    temporary_path = None

    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """SELECT sheet.id, sheet.student_id, sheet.status, sheet.template_id,
                          sheet.identity_token_hash, exam.faculty_id,
                          exam.status AS exam_status, student.is_active,
                          student.faculty_id AS student_faculty_id
                   FROM answer_sheets AS sheet
                   JOIN exams AS exam ON exam.id = sheet.exam_id
                   JOIN students AS student ON student.id = sheet.student_id
                   WHERE sheet.id = %s AND sheet.exam_id = %s
                   FOR UPDATE OF sheet, exam""",
                (sheet_id_text, exam_id),
            )
            sheet = cur.fetchone()
            if not sheet:
                raise HTTPException(
                    status_code=422,
                    detail="Answer-sheet identity is invalid for this exam",
                )
            enforce_faculty_scope(user, sheet["faculty_id"])
            if sheet["exam_status"] not in ("open", "closed"):
                raise HTTPException(
                    status_code=409,
                    detail="Answer sheets can only be received for open or closed exams",
                )
            if scan_batch_id:
                cur.execute(
                    """SELECT status, template_id FROM scan_batches
                       WHERE id = %s AND exam_id = %s FOR UPDATE""",
                    (scan_batch_id, exam_id),
                )
                active_session = cur.fetchone()
                if not active_session or active_session["status"] != "active":
                    raise HTTPException(status_code=409, detail="Scanner session is no longer active")
                if active_session["template_id"] and active_session["template_id"] != sheet.get("template_id"):
                    raise HTTPException(status_code=409, detail="Scanner session template does not match the answer sheet")
            if sheet["status"] != "issued" or sheet["identity_token_hash"] is None:
                raise HTTPException(
                    status_code=409,
                    detail="This answer-sheet identity has already been used",
                )
            if not hmac.compare_digest(sheet["identity_token_hash"], token_hash):
                raise HTTPException(
                    status_code=422,
                    detail="Answer-sheet identity is invalid or expired",
                )
            if (
                not sheet["is_active"]
                or sheet["student_faculty_id"] != sheet["faculty_id"]
            ):
                raise HTTPException(
                    status_code=409,
                    detail="The identified student is no longer eligible for this exam",
                )

            stored_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="wb", dir=stored_path.parent, prefix=".incoming-", delete=False
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
                temporary_file.write(content)
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(temporary_path, stored_path)
            temporary_path = None

            cur.execute(
                """UPDATE answer_sheets
                   SET image_storage_key = %s, image_sha256 = %s,
                       identity_verified_at = NOW(), received_at = NOW(),
                       identity_token_hash = NULL, status = 'received',
                       scan_batch_id = COALESCE(%s, scan_batch_id)
                   WHERE id = %s AND status = 'issued'
                   RETURNING id""",
                (storage_key, image_digest, scan_batch_id, sheet_id_text),
            )
            if not cur.fetchone():
                raise HTTPException(
                    status_code=409,
                    detail="This answer-sheet identity has already been used",
                )
            if scan_batch_id:
                cur.execute(
                    """UPDATE scan_batches
                       SET total_pages = total_pages + 1,
                           accepted_pages = accepted_pages + 1
                       WHERE id = %s AND status = 'active'""",
                    (scan_batch_id,),
                )
                if cur.rowcount != 1:
                    raise HTTPException(status_code=409, detail="Scanner session is no longer active")
            audit_details = {
                "exam_id": str(exam_id),
                "image_sha256": image_digest,
            }
            if scan_batch_id:
                audit_details["scan_batch_id"] = str(scan_batch_id)
            cur.execute(
                """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
                   VALUES (%s, %s, %s, %s, %s)""",
                (
                    user["id"],
                    "answer_sheet.received",
                    "answer_sheet",
                    sheet_id_text,
                    Jsonb(audit_details),
                ),
            )
        stored_path = None
        return {
            "answer_sheet_id": sheet_id_text,
            "exam_id": exam_id,
            "status": "received",
            "identity_verified": True,
            "image_sha256": image_digest,
        }
    except HTTPException as exc:
        cleanup_upload_paths(temporary_path, stored_path)
        record_scan_batch_failure(
            scan_batch_id,
            failed=exc.status_code >= 500,
            actor_id=user["id"],
            reason_code=f"http_{exc.status_code}",
        )
        raise
    except Exception as exc:
        cleanup_upload_paths(temporary_path, stored_path)
        record_scan_batch_failure(
            scan_batch_id,
            failed=True,
            actor_id=user["id"],
            reason_code="storage_error",
        )
        raise HTTPException(
            status_code=503, detail="Could not store answer sheet"
        ) from exc


@router.post("/answer-sheets/{sheet_id}/omr-preview")
def preview_answer_sheet_omr(
    sheet_id: UUID,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin", "exam_operator", "reviewer")),
):
    """Run a non-persistent OMR preview using the exact approved template bound to the issued sheet."""
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """SELECT sheet.id, sheet.exam_id, sheet.status, sheet.image_storage_key,
                          sheet.image_sha256, sheet.template_id, exam.faculty_id, exam.status AS exam_status,
                          exam.answer_sheet_template_id, template.id AS approved_template_id,
                          template.reference_dpi, template.page_width_mm, template.page_height_mm,
                          template.layout, template.layout_sha256,
                          template.status AS template_status
                   FROM answer_sheets AS sheet
                   JOIN exams AS exam ON exam.id = sheet.exam_id
                   JOIN answer_sheet_templates AS template ON template.id = sheet.template_id
                   WHERE sheet.id = %s
                   FOR SHARE OF sheet, exam, template""",
                (sheet_id,),
            )
            record = cur.fetchone()
            if not record:
                raise HTTPException(status_code=404, detail="Answer sheet or its bound template was not found")
            enforce_faculty_scope(user, record["faculty_id"])
            if record["status"] != "received" or not record["image_storage_key"]:
                raise HTTPException(status_code=409, detail="Only received answer sheets can be processed")
            if record["exam_status"] not in ("open", "closed"):
                raise HTTPException(status_code=409, detail="Exam is not eligible for OMR preview")
            if record["template_status"] != "approved" or record["template_id"] != record["approved_template_id"] or record["answer_sheet_template_id"] != record["template_id"]:
                raise HTTPException(status_code=409, detail="Sheet, exam and approved template bindings do not match")
            canonical = json.dumps(record["layout"], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            actual_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            if not hmac.compare_digest(actual_hash, record["layout_sha256"].strip()):
                raise HTTPException(status_code=409, detail="Approved template layout hash verification failed")
            storage_root = Path(settings.answer_sheet_storage_dir).resolve()
            image_path = (storage_root / record["image_storage_key"]).resolve()
            if storage_root not in image_path.parents or not image_path.is_file():
                raise HTTPException(status_code=404, detail="Stored answer-sheet image is unavailable")
            image_digest = hashlib.sha256(image_path.read_bytes()).hexdigest()
            if not record["image_sha256"] or not hmac.compare_digest(image_digest, record["image_sha256"].strip()):
                raise HTTPException(status_code=409, detail="Stored answer-sheet image integrity check failed")
            validate_template_layout(record["layout"], record["page_width_mm"], record["page_height_mm"])
            layout = record["layout"]
            dpi = int(record["reference_dpi"])
            exam_id = record["exam_id"]
        rows = analyze_image(
            image_path, layout, str(sheet_id), register_page=True, dpi=dpi
        )
        return {
            "answer_sheet_id": str(sheet_id),
            "exam_id": str(exam_id),
            "template_id": str(record["template_id"]),
            "template_layout_sha256": actual_hash,
            "processing_mode": "preview_only",
            "persisted": False,
            "results": rows,
            "requires_human_review": any(row["status"] != "ANSWER" for row in rows),
            "warning": "Prototype OMR output only. Do not publish grades from this preview.",
        }
    except HTTPException:
        raise
    except (OSError, ValueError, cv2.error) as exc:
        raise HTTPException(status_code=422, detail="OMR preview could not be completed; send the sheet for human review") from exc
    except Exception as exc:
        logger.exception("OMR preview failed for answer sheet %s", sheet_id)
        raise HTTPException(status_code=503, detail="OMR preview service is unavailable") from exc



@router.post("/answer-sheets/{sheet_id}/omr-runs", status_code=201)
def create_persistent_omr_run(
    sheet_id: UUID,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin", "exam_operator")),
):
    """Persist prototype OMR output as review data; never create grades."""
    run_id = uuid4()
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """SELECT sheet.id, sheet.exam_id, sheet.status, sheet.image_storage_key,
                          sheet.image_sha256, sheet.template_id, exam.faculty_id, exam.status AS exam_status,
                          exam.answer_sheet_template_id, template.id AS approved_template_id,
                          template.reference_dpi, template.page_width_mm, template.page_height_mm,
                          template.layout, template.layout_sha256, template.status AS template_status
                   FROM answer_sheets AS sheet
                   JOIN exams AS exam ON exam.id = sheet.exam_id
                   JOIN answer_sheet_templates AS template ON template.id = sheet.template_id
                   WHERE sheet.id = %s FOR UPDATE OF sheet""",
                (sheet_id,),
            )
            record = cur.fetchone()
            if not record:
                raise HTTPException(status_code=404, detail="Answer sheet or template not found")
            enforce_faculty_scope(user, record["faculty_id"])
            if record["status"] != "received" or not record["image_storage_key"]:
                raise HTTPException(status_code=409, detail="Only received answer sheets can be processed")
            if record["exam_status"] not in ("open", "closed"):
                raise HTTPException(status_code=409, detail="Exam is not eligible for OMR")
            if (record["template_status"] != "approved"
                or record["template_id"] != record["approved_template_id"]
                or record["answer_sheet_template_id"] != record["template_id"]):
                raise HTTPException(status_code=409, detail="Approved template binding mismatch")
            # The answer-sheet row is locked above, so concurrent OMR requests for
            # this sheet serialize here. Never create a second run while the latest
            # run is still processing or awaiting human review.
            cur.execute(
                """SELECT id, processing_status
                   FROM omr_processing_runs
                   WHERE answer_sheet_id=%s
                   ORDER BY started_at DESC, created_at DESC
                   LIMIT 1""",
                (sheet_id,),
            )
            latest_run = cur.fetchone()
            if latest_run and latest_run["processing_status"] in ("running", "review_required"):
                raise HTTPException(
                    status_code=409,
                    detail="The latest OMR run is still processing or awaiting human review",
                )
            canonical = json.dumps(record["layout"], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            layout_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            if not hmac.compare_digest(layout_hash, record["layout_sha256"].strip()):
                raise HTTPException(status_code=409, detail="Template layout integrity check failed")
            storage_root = Path(settings.answer_sheet_storage_dir).resolve()
            image_path = (storage_root / record["image_storage_key"]).resolve()
            if storage_root not in image_path.parents or not image_path.is_file():
                raise HTTPException(status_code=404, detail="Stored scan is unavailable")
            image_hash = hashlib.sha256(image_path.read_bytes()).hexdigest()
            if not record["image_sha256"] or not hmac.compare_digest(image_hash, record["image_sha256"].strip()):
                raise HTTPException(status_code=409, detail="Stored scan integrity check failed")
            validate_template_layout(record["layout"], record["page_width_mm"], record["page_height_mm"])
            questions = record["layout"]["questions"]
            cur.execute(
                """INSERT INTO omr_processing_runs
                   (id, answer_sheet_id, template_id, template_layout_sha256, image_sha256,
                    engine_version, processing_status, question_count, started_by)
                   VALUES (%s,%s,%s,%s,%s,%s,'running',%s,%s)""",
                (run_id, sheet_id, record["template_id"], layout_hash, image_hash,
                 "omr-prototype-v0.1", len(questions), user["id"]),
            )
            layout = record["layout"]
            dpi = int(record["reference_dpi"])
        rows = analyze_image(image_path, layout, str(sheet_id), register_page=True, dpi=dpi)
        expected_numbers = {int(q["question_no"]) for q in layout["questions"]}
        actual_numbers = {int(row["question_no"]) for row in rows}
        if expected_numbers != actual_numbers or len(rows) != len(expected_numbers):
            raise ValueError("OMR engine returned an incomplete or duplicate question set")

        # Identity bubbles are supplementary to the verified QR identity.
        # Persist the repeated per-page result once on the processing run.
        identity_values = {
            (
                str(row.get("seat_number") or ""),
                str(row.get("form_number") or ""),
                str(row.get("identity_status") or "NOT_CONFIGURED"),
            )
            for row in rows
        }
        if len(identity_values) != 1:
            raise ValueError("OMR engine returned inconsistent identity values across questions")
        detected_seat_number, detected_form_number, identity_status = next(iter(identity_values))
        if identity_status not in {"OK", "REVIEW", "NOT_CONFIGURED"}:
            raise ValueError("OMR engine returned an unsupported identity status")
        if detected_seat_number and (
            len(detected_seat_number) != 4 or not detected_seat_number.isdigit()
        ):
            raise ValueError("OMR engine returned an invalid four-digit seat number")
        if detected_form_number and detected_form_number not in {"A", "B", "C", "D", "1", "2", "3", "4"}:
            raise ValueError("OMR engine returned an unsupported answer form label")
        if identity_status == "OK" and (not detected_seat_number or not detected_form_number):
            raise ValueError("OMR identity status OK requires a seat number and form label")

        needs_review = False
        with connect() as conn, conn.cursor() as cur:
            for row in rows:
                status = row["status"]
                if status not in {"ANSWER", "BLANK", "MULTIPLE", "REVIEW"}:
                    raise ValueError("OMR engine returned an unsupported status")
                confidence = Decimal(str(row["confidence"]))
                if confidence < 0 or confidence > 1:
                    raise ValueError("OMR engine returned invalid confidence")
                answer = row["predicted_answer"] or None
                if status != "ANSWER":
                    needs_review = True
                cur.execute(
                    """INSERT INTO omr_question_results
                       (run_id, question_number, predicted_answer, confidence, result_status, review_reason)
                       VALUES (%s,%s,%s,%s,%s,%s)""",
                    (run_id, int(row["question_no"]), answer, confidence, status,
                     row.get("review_reason") or None),
                )
            cur.execute(
                """UPDATE omr_processing_runs
                   SET processing_status=%s, completed_at=NOW(),
                       detected_seat_number=%s, detected_form_number=%s,
                       identity_status=%s
                   WHERE id=%s AND processing_status='running'""",
                ("review_required" if needs_review else "completed",
                 detected_seat_number or None, detected_form_number or None,
                 identity_status, run_id),
            )
            cur.execute(
                """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
                   VALUES (%s,'omr.run.completed','omr_processing_run',%s,%s)""",
                (user["id"], run_id, Jsonb({
                    "answer_sheet_id": str(sheet_id),
                    "question_count": len(rows),
                    "requires_human_review": needs_review,
                    "detected_seat_number": detected_seat_number or None,
                    "detected_form_number": detected_form_number or None,
                    "identity_status": identity_status,
                    "engine_version": "omr-prototype-v0.1",
                })),
            )
        return {"run_id": run_id, "answer_sheet_id": sheet_id,
                "processing_status": "review_required" if needs_review else "completed",
                "question_count": len(rows), "requires_human_review": needs_review,
                "detected_seat_number": detected_seat_number or None,
                "detected_form_number": detected_form_number or None,
                "identity_status": identity_status,
                "persisted": True, "grades_created": False}
    except HTTPException:
        raise
    except Exception as exc:
        try:
            with connect() as conn, conn.cursor() as cur:
                cur.execute(
                    """UPDATE omr_processing_runs SET processing_status='failed',
                       completed_at=NOW(), error_code='OMR_PROCESSING_FAILED',
                       error_message=%s WHERE id=%s AND processing_status='running'""",
                    (str(exc)[:1000], run_id),
                )
        except Exception:
            logger.exception("Could not mark OMR run %s as failed", run_id)
        logger.exception("Persistent OMR processing failed for sheet %s", sheet_id)
        raise HTTPException(status_code=422, detail="OMR processing failed; the sheet requires human review") from exc



@router.get("/exams/{exam_id}/received-answer-sheets")
def list_received_answer_sheets(
    exam_id: UUID,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin", "exam_operator", "reviewer")),
):
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT faculty_id FROM exams WHERE id=%s", (exam_id,))
        exam = cur.fetchone()
        if not exam:
            raise HTTPException(status_code=404, detail="Exam not found")
        enforce_faculty_scope(user, exam["faculty_id"])
        cur.execute(
            """SELECT s.id AS answer_sheet_id, s.status, s.received_at,
                      s.scan_batch_id, b.scanner_code, b.scanner_model,
                      st.student_code, st.full_name,
                      latest.id AS latest_run_id, latest.processing_status AS latest_run_status,
                      latest.detected_seat_number, latest.detected_form_number,
                      latest.identity_status,
                      seat_student.id AS seat_mapped_student_id,
                      seat_student.student_code AS seat_mapped_student_code,
                      seat_student.full_name AS seat_mapped_student_name,
                      CASE
                        WHEN latest.detected_seat_number IS NULL OR latest.detected_seat_number = ''
                          THEN 'UNREAD'
                        WHEN seat_map.id IS NULL THEN 'UNMAPPED'
                        WHEN seat_map.student_id = s.student_id THEN 'MATCH'
                        ELSE 'MISMATCH'
                      END AS seat_identity_match_status
               FROM answer_sheets s
               JOIN students st ON st.id=s.student_id
               LEFT JOIN scan_batches b ON b.id=s.scan_batch_id
               LEFT JOIN LATERAL (
                   SELECT id, processing_status, detected_seat_number, detected_form_number, identity_status
                   FROM omr_processing_runs
                   WHERE answer_sheet_id=s.id ORDER BY created_at DESC LIMIT 1
               ) latest ON TRUE
               LEFT JOIN exam_student_seat_assignments seat_map
                 ON seat_map.exam_id=s.exam_id
                AND seat_map.seat_number=latest.detected_seat_number
               LEFT JOIN students seat_student ON seat_student.id=seat_map.student_id
               WHERE s.exam_id=%s AND s.status='received'
               ORDER BY st.student_code""",
            (exam_id,),
        )
        rows = cur.fetchall()
    return {"exam_id": exam_id, "items": rows, "count": len(rows)}


@router.get("/answer-sheets/{sheet_id}/scan")
def get_answer_sheet_scan(
    sheet_id: UUID,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin", "exam_operator", "reviewer")),
):
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT s.image_storage_key, e.faculty_id
               FROM answer_sheets s JOIN exams e ON e.id=s.exam_id
               WHERE s.id=%s AND s.status='received'""",
            (sheet_id,),
        )
        row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Received scan not found")
        enforce_faculty_scope(user, row["faculty_id"])
        if not row["image_storage_key"]:
            raise HTTPException(status_code=404, detail="Stored scan is unavailable")
    root = Path(settings.answer_sheet_storage_dir).resolve()
    path = (root / row["image_storage_key"]).resolve()
    if root not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="Stored scan is unavailable")
    suffix = path.suffix.lower()
    media_type = "image/jpeg" if suffix in {".jpg", ".jpeg"} else "image/png"
    return Response(
        content=path.read_bytes(),
        media_type=media_type,
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )



@router.get("/answer-sheets/{sheet_id}/registered-scan")
def get_registered_answer_sheet_scan(
    sheet_id: UUID,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin", "exam_operator", "reviewer")),
):
    """Return an ephemeral, perspective-corrected preview; never persist it."""
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """SELECT s.status, s.image_storage_key, s.image_sha256, s.template_id,
                          e.faculty_id, e.answer_sheet_template_id, e.status AS exam_status,
                          t.id AS approved_template_id, t.status AS template_status,
                          t.reference_dpi, t.page_width_mm, t.page_height_mm,
                          t.layout, t.layout_sha256
                   FROM answer_sheets s
                   JOIN exams e ON e.id=s.exam_id
                   JOIN answer_sheet_templates t ON t.id=s.template_id
                   WHERE s.id=%s""",
                (sheet_id,),
            )
            record = cur.fetchone()
            if not record:
                raise HTTPException(status_code=404, detail="Answer sheet or template not found")
            enforce_faculty_scope(user, record["faculty_id"])
            if record["status"] != "received" or not record["image_storage_key"]:
                raise HTTPException(status_code=409, detail="Only received scans can be previewed")
            if record["exam_status"] not in ("open", "closed"):
                raise HTTPException(status_code=409, detail="Exam is not eligible for OMR preview")
            if (record["template_status"] != "approved"
                or record["template_id"] != record["approved_template_id"]
                or record["answer_sheet_template_id"] != record["template_id"]):
                raise HTTPException(status_code=409, detail="Approved template binding mismatch")
            canonical = json.dumps(record["layout"], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            layout_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            if not hmac.compare_digest(layout_hash, record["layout_sha256"].strip()):
                raise HTTPException(status_code=409, detail="Template layout integrity check failed")
            validate_template_layout(record["layout"], record["page_width_mm"], record["page_height_mm"])
            storage_root = Path(settings.answer_sheet_storage_dir).resolve()
            image_path = (storage_root / record["image_storage_key"]).resolve()
            if storage_root not in image_path.parents or not image_path.is_file():
                raise HTTPException(status_code=404, detail="Stored scan is unavailable")
            image_digest = hashlib.sha256(image_path.read_bytes()).hexdigest()
            if not record["image_sha256"] or not hmac.compare_digest(image_digest, record["image_sha256"].strip()):
                raise HTTPException(status_code=409, detail="Stored scan integrity check failed")
            layout = record["layout"]
            dpi = int(record["reference_dpi"])
        with tempfile.TemporaryDirectory(prefix="omr-registered-preview-") as temp_dir:
            registered_path = Path(temp_dir) / "registered.png"
            analyze_image(
                image_path, layout, str(sheet_id), register_page=True,
                dpi=dpi, registered_out=registered_path,
            )
            if not registered_path.is_file():
                raise HTTPException(status_code=422, detail="Page registration failed; visual ROI overlay is unavailable")
            content = registered_path.read_bytes()
        return Response(
            content=content,
            media_type="image/png",
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )
    except HTTPException:
        raise
    except (OSError, ValueError, cv2.error) as exc:
        raise HTTPException(status_code=422, detail="Registered scan preview could not be generated") from exc
    except Exception as exc:
        logger.exception("Registered scan preview failed for answer sheet %s", sheet_id)
        raise HTTPException(status_code=503, detail="Registered scan preview service is unavailable") from exc


@router.get("/exams/{exam_id}/omr-review-queue")
def get_omr_review_queue(
    exam_id: UUID,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin", "reviewer")),
):
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT faculty_id FROM exams WHERE id=%s", (exam_id,))
        exam = cur.fetchone()
        if not exam:
            raise HTTPException(status_code=404, detail="Exam not found")
        enforce_faculty_scope(user, exam["faculty_id"])
        cur.execute(
            """WITH latest_runs AS (
                   SELECT DISTINCT ON (r.answer_sheet_id) r.id
                   FROM omr_processing_runs r
                   JOIN answer_sheets sheet ON sheet.id=r.answer_sheet_id
                   WHERE sheet.exam_id=%s
                   ORDER BY r.answer_sheet_id, r.started_at DESC, r.created_at DESC
               )
               SELECT qr.id AS question_result_id, qr.run_id, r.answer_sheet_id,
                      qr.question_number, qr.predicted_answer, qr.confidence,
                      qr.result_status, qr.review_reason, qr.reviewed_answer,
                      qr.reviewed_by, qr.reviewed_at, qr.review_note,
                      r.detected_seat_number, r.detected_form_number, r.identity_status,
                      ev.decision AS last_review_decision,
                      ev.previous_answer AS last_previous_answer,
                      ev.new_answer AS last_new_answer,
                      ev.created_at AS last_review_event_at,
                      reviewer.full_name AS last_reviewer_name,
                      t.layout AS template_layout
               FROM omr_question_results qr
               JOIN omr_processing_runs r ON r.id=qr.run_id
               JOIN answer_sheets s ON s.id=r.answer_sheet_id
               JOIN answer_sheet_templates t ON t.id=r.template_id
               LEFT JOIN LATERAL (
                   SELECT e.decision, e.previous_answer, e.new_answer,
                          e.created_at, e.reviewer_id
                   FROM omr_review_events e
                   WHERE e.question_result_id=qr.id
                   ORDER BY e.created_at DESC, e.id DESC
                   LIMIT 1
               ) ev ON TRUE
               LEFT JOIN users reviewer ON reviewer.id=ev.reviewer_id
               WHERE s.exam_id=%s
                 AND r.id IN (SELECT id FROM latest_runs)
                 AND qr.result_status <> 'ANSWER'
               ORDER BY r.created_at, s.id, qr.question_number""",
            (exam_id, exam_id),
        )
        rows = cur.fetchall()
    pending_count = sum(1 for row in rows if row["reviewed_at"] is None)
    reviewed_count = len(rows) - pending_count
    return {"exam_id": exam_id, "items": rows, "count": pending_count,
            "pending_count": pending_count, "reviewed_count": reviewed_count,
            "total_flagged_count": len(rows)}


@router.get("/exams/{exam_id}/omr-quality-summary")
def get_omr_quality_summary(
    exam_id: UUID,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin", "reviewer")),
):
    """Descriptive OMR workflow indicators for the latest non-failed run per sheet."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT faculty_id FROM exams WHERE id=%s", (exam_id,))
        exam = cur.fetchone()
        if not exam:
            raise HTTPException(status_code=404, detail="Exam not found")
        enforce_faculty_scope(user, exam["faculty_id"])
        cur.execute(
            """WITH latest_runs AS (
                   SELECT DISTINCT ON (r.answer_sheet_id) r.id
                   FROM omr_processing_runs r
                   JOIN answer_sheets s ON s.id=r.answer_sheet_id
                   WHERE s.exam_id=%s
                     AND r.processing_status IN ('completed','review_required')
                   ORDER BY r.answer_sheet_id, r.started_at DESC, r.created_at DESC
               ), latest_decisions AS (
                   SELECT DISTINCT ON (e.question_result_id)
                          e.question_result_id, e.decision
                   FROM omr_review_events e
                   JOIN omr_question_results q ON q.id=e.question_result_id
                   JOIN latest_runs lr ON lr.id=q.run_id
                   ORDER BY e.question_result_id, e.created_at DESC, e.id DESC
               )
               SELECT COUNT(*) AS total_questions,
                      COUNT(*) FILTER (WHERE q.result_status='ANSWER') AS machine_answer_count,
                      COUNT(*) FILTER (WHERE q.result_status='BLANK') AS blank_count,
                      COUNT(*) FILTER (WHERE q.result_status='MULTIPLE') AS multiple_count,
                      COUNT(*) FILTER (WHERE q.result_status='REVIEW') AS review_count,
                      COUNT(*) FILTER (WHERE q.result_status <> 'ANSWER'
                                        AND q.reviewed_at IS NULL) AS pending_review_count,
                      COUNT(*) FILTER (WHERE q.reviewed_at IS NOT NULL) AS reviewed_count,
                      COUNT(*) FILTER (WHERE ld.decision='accepted') AS accepted_count,
                      COUNT(*) FILTER (WHERE ld.decision='corrected') AS corrected_count,
                      COUNT(*) FILTER (WHERE ld.decision='marked_blank') AS marked_blank_count,
                      COUNT(*) FILTER (WHERE q.reviewed_at IS NOT NULL
                                        AND COALESCE(q.predicted_answer,'') <>
                                            COALESCE(q.reviewed_answer,'')) AS changed_count,
                      COUNT(*) FILTER (WHERE q.reviewed_at IS NOT NULL
                                        AND COALESCE(q.predicted_answer,'') =
                                            COALESCE(q.reviewed_answer,'')) AS unchanged_count,
                      AVG(q.confidence) AS mean_engine_confidence
               FROM omr_question_results q
               JOIN latest_runs lr ON lr.id=q.run_id
               LEFT JOIN latest_decisions ld ON ld.question_result_id=q.id""",
            (exam_id,),
        )
        summary = cur.fetchone()
    data = dict(summary)
    reviewed = int(data["reviewed_count"] or 0)
    changed = int(data["changed_count"] or 0)
    data["reviewed_agreement_rate"] = (
        round((reviewed - changed) / reviewed, 4) if reviewed else None
    )
    data["mean_engine_confidence"] = (
        round(float(data["mean_engine_confidence"]), 4)
        if data["mean_engine_confidence"] is not None else None
    )
    data["interpretation_note"] = (
        "مؤشرات وصفية لسير المراجعة وليست قياسًا معتمدًا لدقة المحرك أو معايرة الثقة."
    )
    return {"exam_id": exam_id, "metrics": data}


@router.post("/omr-question-results/{result_id}/review")
def review_omr_question(
    result_id: UUID,
    payload: OMRReviewDecision,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin", "reviewer")),
):
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """SELECT qr.id, qr.run_id, qr.question_number, qr.predicted_answer,
                          qr.reviewed_answer, qr.reviewed_at, qr.result_status,
                          r.answer_sheet_id, s.exam_id, e.faculty_id,
                          t.layout
                   FROM omr_question_results qr
                   JOIN omr_processing_runs r ON r.id=qr.run_id
                   JOIN answer_sheets s ON s.id=r.answer_sheet_id
                   JOIN exams e ON e.id=s.exam_id
                   JOIN answer_sheet_templates t ON t.id=r.template_id
                   WHERE qr.id=%s FOR UPDATE OF qr""",
                (result_id,),
            )
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="OMR question result not found")
            enforce_faculty_scope(user, row["faculty_id"])
            question = next((q for q in row["layout"]["questions"]
                             if int(q["question_no"]) == row["question_number"]), None)
            if question is None:
                raise HTTPException(status_code=409, detail="Question is absent from the bound template")
            options = {str(x).upper() for x in question["options"]}
            decision = payload.decision
            if decision == "corrected":
                answer = (payload.answer or "").strip().upper()
                if answer not in options:
                    raise HTTPException(status_code=422, detail="Corrected answer is not a valid template option")
            elif decision == "accepted":
                if row["result_status"] != "ANSWER" or not row["predicted_answer"]:
                    raise HTTPException(status_code=409, detail="Only a clear OMR answer can be accepted")
                answer = row["predicted_answer"]
            else:
                answer = ""
            previous = row["reviewed_answer"] if row["reviewed_at"] is not None else row["predicted_answer"]
            cur.execute(
                """UPDATE omr_question_results
                   SET reviewed_answer=%s, reviewed_by=%s, reviewed_at=NOW(), review_note=%s
                   WHERE id=%s""",
                (answer, user["id"], payload.note, result_id),
            )
            cur.execute(
                """INSERT INTO omr_review_events
                   (question_result_id, reviewer_id, previous_answer, new_answer, decision, note)
                   VALUES (%s,%s,%s,%s,%s,%s)""",
                (result_id, user["id"], previous, answer, decision, payload.note),
            )
            cur.execute(
                """SELECT COUNT(*) AS remaining FROM omr_question_results
                   WHERE run_id=%s AND result_status <> 'ANSWER' AND reviewed_at IS NULL""",
                (row["run_id"],),
            )
            if cur.fetchone()["remaining"] == 0:
                cur.execute(
                    """UPDATE omr_processing_runs SET processing_status='completed'
                       WHERE id=%s AND processing_status='review_required'""",
                    (row["run_id"],),
                )
            cur.execute(
                """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
                   VALUES (%s,'omr.question.reviewed','omr_question_result',%s,%s)""",
                (user["id"], result_id, Jsonb({
                    "run_id": str(row["run_id"]),
                    "question_number": row["question_number"],
                    "decision": decision,
                    "previous_answer": previous,
                    "new_answer": answer,
                })),
            )
        return {"question_result_id": result_id, "decision": decision,
                "reviewed_answer": answer or None, "reviewed": True,
                "grades_created": False}
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("OMR review failed for result %s", result_id)
        raise HTTPException(status_code=503, detail="OMR review service is unavailable") from exc


@router.post("/exams/{exam_id}/manual-grades", status_code=201)
def manually_grade_exam(
    exam_id: UUID,
    payload: ManualGradeCreate,
    user=Depends(
        require_roles(
            "super_admin", "university_admin", "faculty_admin", "reviewer"
        )
    ),
):
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """SELECT id, faculty_id, status, question_count, total_marks, answer_key
                   FROM exams WHERE id = %s FOR UPDATE""",
                (exam_id,),
            )
            exam = cur.fetchone()
            if not exam:
                raise HTTPException(status_code=404, detail="Exam not found")
            enforce_faculty_scope(user, exam["faculty_id"])
            if exam["status"] != "closed":
                raise HTTPException(
                    status_code=409,
                    detail="Manual grading is available only after the exam is closed",
                )

            expected_questions = {
                str(number) for number in range(1, exam["question_count"] + 1)
            }
            if set(payload.answers) != expected_questions:
                raise HTTPException(
                    status_code=422,
                    detail="Provide an answer or null for every question",
                )
            answers = {}
            for question, answer in payload.answers.items():
                normalized_answer = answer.strip() if answer else ""
                if len(normalized_answer) > 10:
                    raise HTTPException(
                        status_code=422,
                        detail=f"Invalid answer for question {question}",
                    )
                answers[question] = normalized_answer.upper() or None

            cur.execute(
                """SELECT question_number, marks FROM exam_question_marks
                   WHERE exam_id = %s ORDER BY question_number""",
                (exam_id,),
            )
            question_marks = {
                str(row["question_number"]): row["marks"] for row in cur.fetchall()
            }
            if (
                set(exam["answer_key"]) != expected_questions
                or set(question_marks) != expected_questions
                or sum(question_marks.values(), Decimal("0")) != exam["total_marks"]
            ):
                raise HTTPException(
                    status_code=409,
                    detail="Complete the answer key and question weights before grading",
                )

            cur.execute(
                """SELECT id FROM students
                   WHERE id = %s AND faculty_id = %s AND is_active = TRUE""",
                (payload.student_id, exam["faculty_id"]),
            )
            if not cur.fetchone():
                raise HTTPException(
                    status_code=422,
                    detail="Student is inactive, unknown, or belongs to another faculty",
                )
            cur.execute(
                """SELECT 1 FROM exam_enrollments
                   WHERE exam_id = %s AND student_id = %s
                      AND status IN ('enrolled', 'late_manual_grading')""",
                (exam_id, payload.student_id),
            )
            if not cur.fetchone():
                raise HTTPException(status_code=409, detail="Student must be enrolled in this exam before grading")
            cur.execute(
                """SELECT 1 FROM exam_results
                   WHERE exam_id = %s AND student_id = %s""",
                (exam_id, payload.student_id),
            )
            if cur.fetchone():
                raise HTTPException(
                    status_code=409,
                    detail="A result already exists for this student and exam",
                )

            correct_questions = {
                question
                for question, answer in answers.items()
                if answer is not None
                and answer == exam["answer_key"][question].strip().upper()
            }
            score = sum(
                (question_marks[question] for question in correct_questions),
                Decimal("0"),
            )
            cur.execute(
                """SELECT id FROM answer_sheets
                   WHERE exam_id = %s AND student_id = %s FOR UPDATE""",
                (exam_id, payload.student_id),
            )
            existing_sheet = cur.fetchone()
            if existing_sheet:
                answer_sheet_id = existing_sheet["id"]
                cur.execute(
                    """UPDATE answer_sheets
                       SET review_required = FALSE, status = 'reviewed',
                           identity_token_hash = NULL
                       WHERE id = %s""",
                    (answer_sheet_id,),
                )
            else:
                cur.execute(
                    """INSERT INTO answer_sheets
                           (exam_id, student_id, review_required, status)
                       VALUES (%s, %s, FALSE, 'graded')
                       RETURNING id""",
                    (exam_id, payload.student_id),
                )
                answer_sheet_id = cur.fetchone()["id"]
            for question in sorted(expected_questions, key=int):
                cur.execute(
                    """INSERT INTO scanned_answers
                           (answer_sheet_id, question_number, reviewed_answer,
                            reviewed_by, reviewed_at, is_ambiguous)
                       VALUES (%s, %s, %s, %s, NOW(), FALSE)
                       ON CONFLICT (answer_sheet_id, question_number) DO UPDATE
                       SET reviewed_answer = EXCLUDED.reviewed_answer,
                           reviewed_by = EXCLUDED.reviewed_by,
                           reviewed_at = EXCLUDED.reviewed_at,
                           is_ambiguous = FALSE""",
                    (
                        answer_sheet_id,
                        int(question),
                        answers[question],
                        user["id"],
                    ),
                )
            cur.execute(
                """INSERT INTO exam_results
                       (answer_sheet_id, student_id, exam_id, score, max_score,
                        grading_version, prepared_by, prepared_at, workflow_status)
                   VALUES (%s, %s, %s, %s, %s, 'weighted-v1', %s, NOW(), 'draft')
                   RETURNING id""",
                (
                    answer_sheet_id,
                    payload.student_id,
                    exam_id,
                    score,
                    exam["total_marks"],
                    user["id"],
                ),
            )
            result_id = cur.fetchone()["id"]
            cur.execute(
                """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
                   VALUES (%s, %s, %s, %s, %s)""",
                (
                    user["id"],
                    "exam_result.manually_graded",
                    "exam_result",
                    result_id,
                    Jsonb(
                        {
                            "answer_sheet_id": str(answer_sheet_id),
                            "score": format(score, ".2f"),
                            "max_score": format(exam["total_marks"], ".2f"),
                            "correct_count": len(correct_questions),
                        }
                    ),
                ),
            )

        return {
            "result_id": result_id,
            "answer_sheet_id": answer_sheet_id,
            "student_id": payload.student_id,
            "score": score,
            "max_score": exam["total_marks"],
            "grading_version": "weighted-v1",
            "workflow_status": "draft",
            "correct_count": len(correct_questions),
            "question_results": [
                {
                    "question_number": int(question),
                    "answer": answers[question],
                    "correct_answer": exam["answer_key"][question],
                    "marks_awarded": (
                        question_marks[question]
                        if question in correct_questions
                        else Decimal("0")
                    ),
                    "max_marks": question_marks[question],
                }
                for question in sorted(expected_questions, key=int)
            ],
        }
    except HTTPException:
        raise
    except psycopg.errors.UniqueViolation as exc:
        raise HTTPException(
            status_code=409,
            detail="A result already exists for this student and exam",
        ) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not grade answer sheet") from exc


@router.post("/exams/{exam_id}/enrollments", status_code=200)
def enroll_students_in_exam(
    exam_id: UUID,
    payload: ExamEnrollmentCreate,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin")),
):
    """Register active students for one approved/open exam in a single transaction."""
    student_ids = payload.student_ids
    if len(set(student_ids)) != len(student_ids):
        raise HTTPException(status_code=422, detail="Student IDs must be unique")
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT id, faculty_id, status FROM exams WHERE id = %s FOR UPDATE",
                (exam_id,),
            )
            exam = cur.fetchone()
            if not exam:
                raise HTTPException(status_code=404, detail="Exam not found")
            enforce_faculty_scope(user, exam["faculty_id"])
            if exam["status"] not in ("approved", "open"):
                raise HTTPException(
                    status_code=409,
                    detail="Students can only be enrolled in approved or open exams",
                )
            cur.execute(
                """SELECT id FROM students
                   WHERE id = ANY(%s) AND faculty_id = %s AND is_active = TRUE""",
                (student_ids, exam["faculty_id"]),
            )
            valid_ids = {row["id"] for row in cur.fetchall()}
            if valid_ids != set(student_ids):
                raise HTTPException(
                    status_code=422,
                    detail="One or more students are inactive, unknown, or belong to another faculty",
                )
            cur.execute(
                """SELECT student_id FROM exam_enrollments
                   WHERE exam_id = %s AND student_id = ANY(%s) AND status = 'enrolled'""",
                (exam_id, student_ids),
            )
            already_enrolled = {row["student_id"] for row in cur.fetchall()}
            cur.executemany(
                """INSERT INTO exam_enrollments
                       (exam_id, student_id, status, enrolled_by)
                   VALUES (%s, %s, 'enrolled', %s)
                   ON CONFLICT (exam_id, student_id) DO UPDATE
                   SET status = 'enrolled', enrolled_by = EXCLUDED.enrolled_by,
                       enrolled_at = NOW(), updated_at = NOW()
                   WHERE exam_enrollments.status = 'withdrawn'""",
                [
                    (exam_id, student_id, user["id"])
                    for student_id in student_ids
                    if student_id not in already_enrolled
                ],
            )
            newly_enrolled = len(student_ids) - len(already_enrolled)
            cur.execute(
                """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
                   VALUES (%s, 'exam.students.enrolled', 'exam', %s, %s)""",
                (
                    user["id"],
                    exam_id,
                    Jsonb({
                        "requested_count": len(student_ids),
                        "newly_enrolled_count": newly_enrolled,
                        "already_enrolled_count": len(already_enrolled),
                    }),
                ),
            )
        return {
            "exam_id": exam_id,
            "requested_count": len(student_ids),
            "newly_enrolled_count": newly_enrolled,
            "already_enrolled_count": len(already_enrolled),
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Exam enrollment failed for exam %s", exam_id)
        raise HTTPException(status_code=503, detail="Could not enroll students") from exc


@router.post("/exams/{exam_id}/seat-assignments/import", status_code=200)
async def import_exam_seat_assignments(
    exam_id: UUID,
    file: UploadFile = File(...),
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin")),
):
    """Import exam-specific four-digit seat numbers mapped to enrolled student records."""
    content = await file.read(MAX_STUDENT_IMPORT_BYTES + 1)
    await file.close()
    if len(content) > MAX_STUDENT_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail="CSV file exceeds the 5 MB limit")
    try:
        reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
        headers = [header.strip() if header else "" for header in (reader.fieldnames or [])]
        if headers != ["seat_number", "student_code"]:
            raise HTTPException(
                status_code=422,
                detail="CSV headers must be exactly seat_number,student_code",
            )
        reader.fieldnames = headers
        assignments = []
        seen_seats, seen_codes = set(), set()
        for line_number, row in enumerate(reader, start=2):
            if line_number > MAX_STUDENT_IMPORT_ROWS + 1:
                raise HTTPException(status_code=413, detail="CSV exceeds the 5000-row limit")
            seat = (row.get("seat_number") or "").strip()
            code = (row.get("student_code") or "").strip()
            if not (len(seat) == 4 and seat.isdigit() and code):
                raise HTTPException(
                    status_code=422,
                    detail=f"CSV line {line_number} needs a four-digit seat_number and student_code",
                )
            if seat in seen_seats or code in seen_codes:
                raise HTTPException(
                    status_code=422,
                    detail=f"CSV line {line_number} duplicates a seat number or student code",
                )
            seen_seats.add(seat)
            seen_codes.add(code)
            assignments.append((seat, code))
        if not assignments:
            raise HTTPException(status_code=422, detail="CSV contains no seat assignments")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=422, detail="CSV must use UTF-8 encoding") from exc
    except csv.Error as exc:
        raise HTTPException(status_code=422, detail="CSV file is malformed") from exc

    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT id, faculty_id, status FROM exams WHERE id=%s FOR UPDATE", (exam_id,))
            exam = cur.fetchone()
            if not exam:
                raise HTTPException(status_code=404, detail="Exam not found")
            enforce_faculty_scope(user, exam["faculty_id"])
            if exam["status"] not in ("approved", "open"):
                raise HTTPException(
                    status_code=409,
                    detail="Seat assignments can only be imported before the exam is closed",
                )
            codes = [code for _, code in assignments]
            cur.execute(
                """SELECT s.id, s.student_code FROM students s
                   JOIN exam_enrollments ee ON ee.student_id=s.id
                   WHERE s.student_code = ANY(%s) AND s.faculty_id=%s
                     AND s.is_active=TRUE AND ee.exam_id=%s AND ee.status='enrolled'""",
                (codes, exam["faculty_id"], exam_id),
            )
            students_by_code = {row["student_code"]: row["id"] for row in cur.fetchall()}
            missing = sorted(set(codes) - set(students_by_code))
            if missing:
                raise HTTPException(
                    status_code=422,
                    detail=f"{len(missing)} student code(s) are unknown, inactive, outside the faculty, or not enrolled in this exam",
                )
            student_ids = [students_by_code[code] for _, code in assignments]
            seats = [seat for seat, _ in assignments]
            cur.execute(
                """SELECT seat_number, student_id FROM exam_student_seat_assignments
                   WHERE exam_id=%s AND (seat_number=ANY(%s) OR student_id=ANY(%s))""",
                (exam_id, seats, student_ids),
            )
            existing = cur.fetchall()
            by_seat = {row["seat_number"]: row["student_id"] for row in existing}
            by_student = {row["student_id"]: row["seat_number"] for row in existing}
            for seat, code in assignments:
                student_id = students_by_code[code]
                if seat in by_seat and by_seat[seat] != student_id:
                    raise HTTPException(status_code=409, detail=f"Seat {seat} is already assigned to another student")
                if student_id in by_student and by_student[student_id] != seat:
                    raise HTTPException(status_code=409, detail=f"Student {code} already has another seat number")
            new_items = [
                (exam_id, students_by_code[code], seat, user["id"])
                for seat, code in assignments
                if seat not in by_seat
            ]
            if new_items:
                cur.executemany(
                    """INSERT INTO exam_student_seat_assignments
                       (exam_id, student_id, seat_number, assigned_by)
                       VALUES (%s,%s,%s,%s)""",
                    new_items,
                )
            cur.execute(
                """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
                   VALUES (%s, 'exam.seat_assignments.imported', 'exam', %s, %s)""",
                (user["id"], exam_id, Jsonb({
                    "rows_received": len(assignments),
                    "new_assignments": len(new_items),
                    "already_matching": len(assignments) - len(new_items),
                })),
            )
        return {
            "exam_id": exam_id,
            "rows_received": len(assignments),
            "new_assignments": len(new_items),
            "already_matching": len(assignments) - len(new_items),
        }
    except HTTPException:
        raise
    except psycopg.errors.UniqueViolation as exc:
        raise HTTPException(status_code=409, detail="Seat assignment conflicts with an existing mapping") from exc
    except Exception as exc:
        logger.exception("Seat assignment import failed for exam %s", exam_id)
        raise HTTPException(status_code=503, detail="Could not import seat assignments") from exc


@router.get("/exams/{exam_id}/seat-assignments")
def list_exam_seat_assignments(
    exam_id: UUID,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin", "exam_operator", "reviewer")),
):
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT faculty_id FROM exams WHERE id=%s", (exam_id,))
        exam = cur.fetchone()
        if not exam:
            raise HTTPException(status_code=404, detail="Exam not found")
        enforce_faculty_scope(user, exam["faculty_id"])
        cur.execute(
            """SELECT a.seat_number, s.student_code, s.full_name, a.assigned_at
               FROM exam_student_seat_assignments a
               JOIN students s ON s.id=a.student_id
               WHERE a.exam_id=%s ORDER BY a.seat_number""",
            (exam_id,),
        )
        rows = cur.fetchall()
    return {"exam_id": exam_id, "items": rows, "count": len(rows)}


@router.post("/exams/{exam_id}/late-enrollments", status_code=200)
def late_enroll_student_for_manual_grading(
    exam_id: UUID,
    payload: LateExamEnrollmentCreate,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin")),
):
    """Create a separately tracked late enrollment usable only for manual grading."""
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT id, faculty_id, status FROM exams WHERE id = %s FOR UPDATE",
                (exam_id,),
            )
            exam = cur.fetchone()
            if not exam:
                raise HTTPException(status_code=404, detail="Exam not found")
            enforce_faculty_scope(user, exam["faculty_id"])
            if exam["status"] != "closed":
                raise HTTPException(
                    status_code=409,
                    detail="Late administrative enrollment is available only for closed exams",
                )
            cur.execute(
                """SELECT 1 FROM exam_results
                   WHERE exam_id = %s AND student_id = %s""",
                (exam_id, payload.student_id),
            )
            if cur.fetchone():
                raise HTTPException(
                    status_code=409,
                    detail="A result already exists; late enrollment cannot change an existing result",
                )
            cur.execute(
                """SELECT id FROM students
                   WHERE id = %s AND faculty_id = %s AND is_active = TRUE""",
                (payload.student_id, exam["faculty_id"]),
            )
            if not cur.fetchone():
                raise HTTPException(
                    status_code=422,
                    detail="Student is inactive, unknown, or belongs to another faculty",
                )
            cur.execute(
                """INSERT INTO exam_enrollments
                       (exam_id, student_id, status, enrolled_by)
                   VALUES (%s, %s, 'late_manual_grading', %s)
                   ON CONFLICT (exam_id, student_id) DO NOTHING
                   RETURNING student_id""",
                (exam_id, payload.student_id, user["id"]),
            )
            inserted = cur.fetchone()
            if not inserted:
                cur.execute(
                    """SELECT 1 FROM exam_enrollments
                       WHERE exam_id = %s AND student_id = %s
                         AND status = 'late_manual_grading'""",
                    (exam_id, payload.student_id),
                )
                if not cur.fetchone():
                    raise HTTPException(
                        status_code=409,
                        detail="Student already has a different enrollment status for this exam",
                    )
            cur.execute(
                """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
                   VALUES (%s, 'exam.student.late_enrolled_for_manual_grading', 'exam', %s, %s)""",
                (
                    user["id"],
                    exam_id,
                    Jsonb({
                        "student_id": str(payload.student_id),
                        "reason": payload.reason.strip(),
                        "purpose": "manual_grading_only",
                        "exam_status": "closed",
                        "enrollment_status": "late_manual_grading",
                    }),
                ),
            )
        return {
            "exam_id": exam_id,
            "student_id": payload.student_id,
            "enrolled": True,
            "enrollment_status": "late_manual_grading",
            "purpose": "manual_grading_only",
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Late exam enrollment failed for exam %s", exam_id)
        raise HTTPException(status_code=503, detail="Could not complete late administrative enrollment") from exc


@router.get("/exams/{exam_id}/enrollments")
def list_exam_enrollments(
    exam_id: UUID,
    status: str = Query(default="enrolled", pattern="^(enrolled|withdrawn|all)$"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin", "exam_operator", "reviewer")),
):
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT faculty_id FROM exams WHERE id = %s", (exam_id,))
            exam = cur.fetchone()
            if not exam:
                raise HTTPException(status_code=404, detail="Exam not found")
            enforce_faculty_scope(user, exam["faculty_id"])
            conditions = ["ee.exam_id = %s"]
            params = [exam_id]
            if status != "all":
                conditions.append("ee.status = %s")
                params.append(status)
            params.extend([limit, offset])
            cur.execute(
                f"""SELECT ee.id, ee.exam_id, ee.student_id, s.student_code,
                           s.full_name, s.academic_year, ee.status, ee.enrolled_at
                    FROM exam_enrollments ee
                    JOIN students s ON s.id = ee.student_id
                    WHERE {' AND '.join(conditions)}
                    ORDER BY s.student_code
                    LIMIT %s OFFSET %s""",
                params,
            )
            records = cur.fetchall()
            return {"exam_id": exam_id, "status_filter": status, "items": records,
                    "limit": limit, "offset": offset}
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Could not list exam enrollments for %s", exam_id)
        raise HTTPException(status_code=503, detail="Could not list exam enrollments") from exc
