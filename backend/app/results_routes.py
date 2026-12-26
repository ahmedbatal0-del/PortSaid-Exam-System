"""Integrated OMR grading and staged result approval/publication workflow."""

import csv
import io
import hashlib
import hmac
import zipfile
from pathlib import Path
from decimal import Decimal
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from PIL import Image
from reportlab.lib import colors
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from pydantic import BaseModel, Field
from psycopg.types.json import Jsonb

from .auth import enforce_faculty_scope, get_current_user, require_roles
from .config import settings
from .pdf_templates import _ensure_arabic_font, arabic_visual_text, ARABIC_FONT_NAME

router = APIRouter(
    prefix="/api/v1",
    tags=["Integrated results"],
    dependencies=[Depends(get_current_user)],
)


def connect():
    return psycopg.connect(settings.database_url, row_factory=dict_row)


class WorkflowNote(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


def _get_result_for_update(cur, result_id: UUID):
    cur.execute(
        """SELECT r.id, r.exam_id, r.student_id, r.answer_sheet_id, r.score,
                  r.max_score, r.workflow_status, r.prepared_by, r.reviewed_by,
                  r.approved_by, e.faculty_id, e.status AS exam_status
           FROM exam_results r
           JOIN exams e ON e.id = r.exam_id
           WHERE r.id = %s
           FOR UPDATE OF r""",
        (result_id,),
    )
    return cur.fetchone()


@router.post("/exams/{exam_id}/omr-grades", status_code=201)
def create_omr_grades(
    exam_id: UUID,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin", "exam_operator")),
):
    """Create draft grades only from completed OMR runs and resolved review queues."""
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
                raise HTTPException(status_code=409, detail="OMR grading is available only after the exam is closed")

            expected = {str(n) for n in range(1, exam["question_count"] + 1)}
            answer_key = {str(k): str(v).strip().upper() for k, v in exam["answer_key"].items()}
            cur.execute(
                """SELECT question_number, marks FROM exam_question_marks
                   WHERE exam_id = %s ORDER BY question_number""",
                (exam_id,),
            )
            marks = {str(row["question_number"]): row["marks"] for row in cur.fetchall()}
            if set(answer_key) != expected or set(marks) != expected or sum(marks.values(), Decimal("0")) != exam["total_marks"]:
                raise HTTPException(status_code=409, detail="Complete the answer key and question weights before grading")

            cur.execute(
                """SELECT ee.student_id, s.id AS answer_sheet_id,
                          latest.id AS run_id, latest.processing_status, latest.question_count
                   FROM exam_enrollments ee
                   JOIN students st
                     ON st.id = ee.student_id
                    AND st.faculty_id = %s AND st.is_active = TRUE
                   JOIN answer_sheets s
                     ON s.exam_id = ee.exam_id AND s.student_id = ee.student_id
                   LEFT JOIN LATERAL (
                       SELECT id, processing_status, question_count
                       FROM omr_processing_runs
                       WHERE answer_sheet_id = s.id
                       ORDER BY started_at DESC, created_at DESC
                       LIMIT 1
                   ) latest ON TRUE
                   WHERE ee.exam_id = %s AND ee.status = 'enrolled'
                   ORDER BY ee.student_id
                   FOR UPDATE OF s""",
                (exam["faculty_id"], exam_id),
            )
            candidates = cur.fetchall()
            cur.execute(
                "SELECT COUNT(*) AS enrolled_count FROM exam_enrollments WHERE exam_id=%s AND status='enrolled'",
                (exam_id,),
            )
            enrolled_count = cur.fetchone()["enrolled_count"]
            if enrolled_count == 0 or len(candidates) != enrolled_count:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "message": "Every enrolled student must be active and have an answer sheet before grading",
                        "eligible_count": eligible_count,
                        "eligible_answer_sheets": len(candidates),
                    },
                )
            incomplete = [
                row for row in candidates
                if not row["run_id"] or row["processing_status"] != "completed"
                or row["question_count"] != exam["question_count"]
            ]
            if incomplete:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "message": "All enrolled students must have a completed OMR run before grading",
                        "incomplete_count": len(incomplete),
                    },
                )

            created = 0
            existing = 0
            for candidate in candidates:
                cur.execute(
                    "SELECT id FROM exam_results WHERE exam_id=%s AND student_id=%s",
                    (exam_id, candidate["student_id"]),
                )
                if cur.fetchone():
                    existing += 1
                    continue

                cur.execute(
                    """SELECT qr.question_number, qr.predicted_answer, qr.confidence, qr.result_status,
                              qr.reviewed_answer, qr.reviewed_by, qr.reviewed_at, t.layout
                       FROM omr_question_results qr
                       JOIN omr_processing_runs pr ON pr.id = qr.run_id
                       JOIN answer_sheet_templates t ON t.id = pr.template_id
                       WHERE qr.run_id = %s ORDER BY qr.question_number""",
                    (candidate["run_id"],),
                )
                question_rows = cur.fetchall()
                if len(question_rows) != exam["question_count"] or {
                    str(row["question_number"]) for row in question_rows
                } != expected:
                    raise HTTPException(status_code=409, detail="OMR run has an incomplete question set")
                answers = {}
                for row in question_rows:
                    number = str(row["question_number"])
                    question_definition = next(
                        (item for item in row["layout"]["questions"]
                         if int(item["question_no"]) == row["question_number"]),
                        None,
                    )
                    if question_definition is None:
                        raise HTTPException(status_code=409, detail=f"Question {number} is missing from the approved template")
                    options = {str(option).strip().upper() for option in question_definition["options"]}
                    if answer_key[number] not in options:
                        raise HTTPException(status_code=409, detail=f"Answer key for question {number} is not a template option")
                    if row["result_status"] == "ANSWER":
                        answer = row["reviewed_answer"] if row["reviewed_at"] else row["predicted_answer"]
                        if not answer:
                            raise HTTPException(status_code=409, detail=f"OMR answer for question {number} is missing")
                    else:
                        if row["reviewed_at"] is None:
                            raise HTTPException(
                                status_code=409,
                                detail=f"Question {number} still requires human review",
                            )
                        answer = row["reviewed_answer"]
                    normalized = str(answer or "").strip().upper()
                    if normalized and normalized not in options:
                        raise HTTPException(status_code=409, detail=f"Invalid resolved answer for question {number}")
                    answers[number] = normalized or None

                correct = {
                    q for q, answer in answers.items()
                    if answer is not None and answer == answer_key[q]
                }
                score = sum((marks[q] for q in correct), Decimal("0"))
                cur.execute(
                    """INSERT INTO exam_results
                       (answer_sheet_id, student_id, exam_id, score, max_score,
                        grading_version, prepared_by, prepared_at, workflow_status)
                       VALUES (%s,%s,%s,%s,%s,'omr-weighted-v1',%s,NOW(),'draft')
                       RETURNING id""",
                    (candidate["answer_sheet_id"], candidate["student_id"], exam_id,
                     score, exam["total_marks"], user["id"]),
                )
                result_id = cur.fetchone()["id"]
                for q in sorted(expected, key=int):
                    source_row = next(row for row in question_rows if str(row["question_number"]) == q)
                    cur.execute(
                        """INSERT INTO scanned_answers
                           (answer_sheet_id, question_number, detected_answer, confidence,
                            reviewed_answer, reviewed_by, reviewed_at, is_ambiguous)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                           ON CONFLICT (answer_sheet_id, question_number) DO UPDATE
                           SET detected_answer=EXCLUDED.detected_answer,
                               confidence=EXCLUDED.confidence,
                               reviewed_answer=EXCLUDED.reviewed_answer,
                               reviewed_by=EXCLUDED.reviewed_by,
                               reviewed_at=EXCLUDED.reviewed_at,
                               is_ambiguous=EXCLUDED.is_ambiguous""",
                        (
                            candidate["answer_sheet_id"], int(q),
                            source_row["predicted_answer"], source_row["confidence"],
                            source_row["reviewed_answer"], source_row["reviewed_by"],
                            source_row["reviewed_at"], source_row["result_status"] != "ANSWER",
                        ),
                    )
                cur.execute(
                    "UPDATE answer_sheets SET status='reviewed', review_required=FALSE WHERE id=%s",
                    (candidate["answer_sheet_id"],),
                )
                cur.execute(
                    """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
                       VALUES (%s,'exam_result.omr_prepared','exam_result',%s,%s)""",
                    (user["id"], result_id, Jsonb({
                        "exam_id": str(exam_id),
                        "student_id": str(candidate["student_id"]),
                        "score": format(score, ".2f"),
                        "max_score": format(exam["total_marks"], ".2f"),
                        "correct_count": len(correct),
                        "source_run_id": str(candidate["run_id"]),
                        "grading_version": "omr-weighted-v1",
                    })),
                )
                created += 1

            cur.execute(
                """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
                   VALUES (%s,'exam.omr_grading_prepared','exam',%s,%s)""",
                (user["id"], exam_id, Jsonb({
                    "created_count": created, "existing_count": existing,
                    "enrolled_count": len(candidates),
                })),
            )
        return {
            "exam_id": exam_id,
            "created_count": created,
            "existing_count": existing,
            "enrolled_count": len(candidates),
            "workflow_status": "draft",
            "published": False,
        }
    except HTTPException:
        raise
    except psycopg.errors.UniqueViolation as exc:
        raise HTTPException(status_code=409, detail="A result already exists for one or more students") from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not prepare OMR grades") from exc


@router.get("/exams/{exam_id}/results")
def list_exam_results(
    exam_id: UUID,
    status: str = Query(default="all", pattern="^(all|draft|reviewed|approved|published)$"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin", "exam_operator", "reviewer")),
):
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT faculty_id FROM exams WHERE id=%s", (exam_id,))
        exam = cur.fetchone()
        if not exam:
            raise HTTPException(status_code=404, detail="Exam not found")
        enforce_faculty_scope(user, exam["faculty_id"])
        params = [exam_id]
        clause = ""
        if status != "all":
            clause = " AND r.workflow_status=%s"
            params.append(status)
        params.extend([limit, offset])
        cur.execute(
            """SELECT r.id, r.student_id, s.student_code, s.full_name,
                      r.score, r.max_score, r.workflow_status, r.grading_version,
                      r.prepared_at, r.reviewed_at, r.approved_at, r.published_at
               FROM exam_results r
               JOIN students s ON s.id=r.student_id
               WHERE r.exam_id=%s""" + clause + """
               ORDER BY s.student_code LIMIT %s OFFSET %s""",
            params,
        )
        items = cur.fetchall()
    return {"exam_id": exam_id, "status_filter": status, "items": items,
            "limit": limit, "offset": offset}


@router.get("/exam-results/{result_id}")
def get_exam_result(
    result_id: UUID,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin", "exam_operator", "reviewer")),
):
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT r.*, s.student_code, s.full_name, e.faculty_id, e.answer_key,
                      preparer.full_name AS prepared_by_name,
                      reviewer.full_name AS reviewed_by_name,
                      approver.full_name AS approved_by_name,
                      publisher.full_name AS published_by_name
               FROM exam_results r
               JOIN students s ON s.id=r.student_id
               JOIN exams e ON e.id=r.exam_id
               LEFT JOIN users preparer ON preparer.id=r.prepared_by
               LEFT JOIN users reviewer ON reviewer.id=r.reviewed_by
               LEFT JOIN users approver ON approver.id=r.approved_by
               LEFT JOIN users publisher ON publisher.id=r.published_by
               WHERE r.id=%s""",
            (result_id,),
        )
        result = cur.fetchone()
        if not result:
            raise HTTPException(status_code=404, detail="Result not found")
        enforce_faculty_scope(user, result["faculty_id"])
        cur.execute(
            """SELECT a.question_number, a.detected_answer, a.reviewed_answer, a.reviewed_at,
                      a.confidence, a.is_ambiguous, m.marks AS max_marks
               FROM scanned_answers a
               LEFT JOIN exam_question_marks m
                 ON m.exam_id=%s AND m.question_number=a.question_number
               WHERE a.answer_sheet_id=%s ORDER BY a.question_number""",
            (result["exam_id"], result["answer_sheet_id"]),
        )
        answers = cur.fetchall()
        cur.execute(
            """SELECT al.action, al.details, al.created_at, u.full_name AS actor_name
               FROM audit_logs al
               LEFT JOIN users u ON u.id=al.actor_id
               WHERE al.entity_type='exam_result' AND al.entity_id=%s
                 AND al.action IN (
                   'exam_result.omr_prepared',
                   'exam_result.manually_graded',
                   'exam_result.reviewed',
                   'exam_result.approved'
                 )
               ORDER BY al.created_at, al.id""",
            (result_id,),
        )
        audit_events = cur.fetchall()

    event_labels = {
        "exam_result.omr_prepared": "إعداد نتيجة OMR",
        "exam_result.manually_graded": "إعداد وتصحيح يدوي",
        "exam_result.reviewed": "المراجعة المستقلة",
        "exam_result.approved": "الاعتماد الإداري",
    }
    workflow_events = [
        {
            "action": event["action"],
            "label": event_labels.get(event["action"], event["action"]),
            "actor_name": event["actor_name"],
            "created_at": event["created_at"],
            "note": (event["details"] or {}).get("note"),
        }
        for event in audit_events
    ]
    if result["published_at"] is not None:
        workflow_events.append({
            "action": "exam.results.published",
            "label": "نشر النتيجة",
            "actor_name": result["published_by_name"],
            "created_at": result["published_at"],
            "note": None,
        })
    workflow_events.sort(key=lambda event: event["created_at"])

    return {
        "result_id": result["id"], "exam_id": result["exam_id"],
        "student_id": result["student_id"], "student_code": result["student_code"],
        "student_name": result["full_name"], "score": result["score"],
        "max_score": result["max_score"], "workflow_status": result["workflow_status"],
        "grading_version": result["grading_version"], "prepared_by": result["prepared_by"],
        "reviewed_by": result["reviewed_by"], "approved_by": result["approved_by"],
        "published_at": result["published_at"],
        "prepared_at": result["prepared_at"], "reviewed_at": result["reviewed_at"],
        "approved_at": result["approved_at"], "published_by": result["published_by"],
        "prepared_by_name": result["prepared_by_name"],
        "reviewed_by_name": result["reviewed_by_name"],
        "approved_by_name": result["approved_by_name"],
        "published_by_name": result["published_by_name"],
        "workflow_events": workflow_events,
        "answers": [
            {
                "question_number": row["question_number"],
                "detected_answer": row["detected_answer"],
                "reviewed_answer": row["reviewed_answer"],
                "reviewed_at": row["reviewed_at"],
                "answer": row["reviewed_answer"] if row["reviewed_at"] is not None else row["detected_answer"],
                "answer_changed": (
                    row["reviewed_at"] is not None
                    and (row["detected_answer"] or "").strip().upper()
                        != (row["reviewed_answer"] or "").strip().upper()
                ),
                "correct_answer": result["answer_key"].get(str(row["question_number"])),
                "is_correct": (
                    (row["reviewed_answer"] if row["reviewed_at"] is not None else row["detected_answer"])
                    or ""
                ).strip().upper() == str(result["answer_key"].get(str(row["question_number"]), "")).strip().upper(),
                "max_marks": row["max_marks"],
                "marks_awarded": row["max_marks"] if (
                    (row["reviewed_answer"] if row["reviewed_at"] is not None else row["detected_answer"])
                    or ""
                ).strip().upper() == str(result["answer_key"].get(str(row["question_number"]), "")).strip().upper() else Decimal("0"),
                "confidence": row["confidence"],
                "is_ambiguous": row["is_ambiguous"],
            }
            for row in answers
        ],
    }


@router.get("/exam-results/{result_id}/graded-sheet.pdf")
def export_published_graded_answer_sheet(
    result_id: UUID,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin", "exam_operator", "reviewer")),
):
    """Render the immutable source scan with a separate score banner; published results only."""
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """SELECT r.id, r.score, r.max_score, r.workflow_status, r.published_at,
                          r.answer_sheet_id, s.student_code, s.full_name,
                          e.faculty_id, e.exam_title, e.course_name,
                          sheet.image_storage_key, sheet.image_sha256
                   FROM exam_results r
                   JOIN students s ON s.id=r.student_id
                   JOIN exams e ON e.id=r.exam_id
                   JOIN answer_sheets sheet ON sheet.id=r.answer_sheet_id
                   WHERE r.id=%s""",
                (result_id,),
            )
            result = cur.fetchone()
            if not result:
                raise HTTPException(status_code=404, detail="Result not found")
            enforce_faculty_scope(user, result["faculty_id"])
            if result["workflow_status"] != "published" or result["published_at"] is None:
                raise HTTPException(status_code=409, detail="The graded sheet is available only after result publication")
            if not result["image_storage_key"] or not result["image_sha256"]:
                raise HTTPException(status_code=404, detail="Original scanned answer sheet is unavailable")
            storage_root = Path(settings.answer_sheet_storage_dir).resolve()
            image_path = (storage_root / result["image_storage_key"]).resolve()
            if storage_root not in image_path.parents or not image_path.is_file():
                raise HTTPException(status_code=404, detail="Original scanned answer sheet is unavailable")
            image_bytes = image_path.read_bytes()
            digest = hashlib.sha256(image_bytes).hexdigest()
            if not hmac.compare_digest(digest, result["image_sha256"].strip()):
                raise HTTPException(status_code=409, detail="Original scanned answer sheet integrity check failed")
            score = Decimal(result["score"])
            maximum = Decimal(result["max_score"])
            published_at = result["published_at"]
            student_code = str(result["student_code"])
            student_name = str(result["full_name"])
            exam_title = str(result["exam_title"])
            course_name = str(result["course_name"])

        with Image.open(io.BytesIO(image_bytes)) as source:
            if source.format not in {"JPEG", "PNG"}:
                raise HTTPException(status_code=415, detail="Only JPEG and PNG source scans can be exported")
            source.load()
            if source.width < 100 or source.height < 100 or source.width * source.height > 50_000_000:
                raise HTTPException(status_code=422, detail="Source scan dimensions are outside supported limits")
            page_image = source.convert("RGB")

        page_width, page_height = (
            (841.89, 595.276) if page_image.width > page_image.height
            else (595.276, 841.89)
        )
        banner_height = 82.0
        image_area_height = page_height - banner_height
        scale = min(page_width / page_image.width, image_area_height / page_image.height)
        image_width = page_image.width * scale
        image_height = page_image.height * scale
        image_x = (page_width - image_width) / 2
        image_y = 0
        output = io.BytesIO()
        pdf = canvas.Canvas(output, pagesize=(page_width, page_height), pageCompression=1)
        pdf.setTitle("Published graded answer sheet " + str(result_id))
        pdf.setAuthor("Port Said University Exam System")
        pdf.setSubject("Published result overlay; original scan retained unchanged")
        pdf.drawImage(
            ImageReader(page_image), image_x, image_y,
            width=image_width, height=image_height, preserveAspectRatio=True, mask="auto",
        )
        pdf.setFillColor(colors.white)
        pdf.rect(0, image_area_height, page_width, banner_height, fill=1, stroke=0)
        pdf.setStrokeColor(colors.HexColor("#12324d"))
        pdf.setLineWidth(1)
        pdf.line(18, image_area_height + 8, page_width - 18, image_area_height + 8)
        pdf.setFillColor(colors.HexColor("#12324d"))
        pdf.setFont("Helvetica-Bold", 9)
        pdf.drawString(20, image_area_height + 64, "PORT SAID UNIVERSITY - PUBLISHED EXAM RESULT")
        pdf.setFont("Helvetica", 8)
        pdf.drawString(20, image_area_height + 48, "Student: " + student_name[:90] + " | Code: " + student_code[:40])
        pdf.drawString(20, image_area_height + 33, "Exam: " + exam_title[:85] + " | Course: " + course_name[:65])
        _ensure_arabic_font()
        pdf.setFont(ARABIC_FONT_NAME, 13)
        pdf.setFillColor(colors.HexColor("#b42318"))
        pdf.drawRightString(
            page_width - 20,
            image_area_height + 64,
            arabic_visual_text("الدرجة النهائية: " + format(score, ".2f") + " من " + format(maximum, ".2f")),
        )
        pdf.setFont("Helvetica", 7)
        pdf.setFillColor(colors.HexColor("#475569"))
        pdf.drawRightString(page_width - 20, image_area_height + 18, "Published: " + published_at.strftime("%Y-%m-%d %H:%M"))
        pdf.showPage()
        pdf.save()
        content = output.getvalue()
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
                   VALUES (%s, 'exam_result.graded_sheet.exported', 'exam_result', %s, %s)""",
                (user["id"], result_id, Jsonb({
                    "answer_sheet_id": str(result["answer_sheet_id"]),
                    "workflow_status": "published",
                    "source_image_sha256": digest,
                    "format": "pdf",
                })),
            )
        filename = "graded-answer-sheet-" + str(result_id) + ".pdf"
        return StreamingResponse(
            iter([content]),
            media_type="application/pdf",
            headers={
                "Content-Disposition": 'attachment; filename="' + filename + '"',
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )
    except HTTPException:
        raise
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Could not render the published graded answer sheet") from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not export the published graded answer sheet") from exc


@router.get("/exams/{exam_id}/graded-sheets.zip")
async def export_published_graded_answer_sheets_zip(
    exam_id: UUID,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin", "exam_operator", "reviewer")),
):
    """Export all published graded sheets for an exam in one ZIP with an index."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT faculty_id FROM exams WHERE id=%s", (exam_id,))
        exam = cur.fetchone()
        if not exam:
            raise HTTPException(status_code=404, detail="Exam not found")
        enforce_faculty_scope(user, exam["faculty_id"])
        cur.execute(
            """SELECT r.id, s.student_code, s.full_name, r.score, r.max_score
               FROM exam_results r
               JOIN students s ON s.id=r.student_id
               WHERE r.exam_id=%s AND r.workflow_status='published'
                 AND r.published_at IS NOT NULL
               ORDER BY s.student_code""",
            (exam_id,),
        )
        published_results = cur.fetchall()

    if not published_results:
        raise HTTPException(status_code=404, detail="No published results are available for export")
    if len(published_results) > 500:
        raise HTTPException(status_code=413, detail="Export is limited to 500 published answer sheets per request")

    archive_buffer = io.BytesIO()
    index_buffer = io.StringIO(newline="")
    writer = csv.writer(index_buffer)
    writer.writerow(["student_code", "student_name", "score", "max_score", "result_id", "pdf_file", "export_status"])
    exported_count = 0
    failed_count = 0

    with zipfile.ZipFile(archive_buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for item in published_results:
            result_id = item["id"]
            safe_code = "".join(ch if ch.isalnum() else "_" for ch in str(item["student_code"]))[:48] or "student"
            filename = f"graded_sheets/{safe_code}-{result_id}.pdf"
            try:
                response = export_published_graded_answer_sheet(result_id, user)
                pdf_bytes = bytearray()
                async for chunk in response.body_iterator:
                    if isinstance(chunk, str):
                        pdf_bytes.extend(chunk.encode("utf-8"))
                    else:
                        pdf_bytes.extend(chunk)
                if not pdf_bytes.startswith(b"%PDF-"):
                    raise HTTPException(status_code=502, detail="Generated PDF content is invalid")
                archive.writestr(filename, bytes(pdf_bytes))
                exported_count += 1
                writer.writerow([
                    item["student_code"], item["full_name"], format(Decimal(item["score"]), ".2f"),
                    format(Decimal(item["max_score"]), ".2f"), str(result_id), filename, "exported",
                ])
            except HTTPException as exc:
                failed_count += 1
                writer.writerow([
                    item["student_code"], item["full_name"], format(Decimal(item["score"]), ".2f"),
                    format(Decimal(item["max_score"]), ".2f"), str(result_id), "",
                    f"failed:{exc.status_code}:{str(exc.detail)[:160]}",
                ])
        archive.writestr("index.csv", "\ufeff" + index_buffer.getvalue())
        archive.writestr(
            "README.txt",
            (
                f"Exam: {exam_id}\nPublished results found: {len(published_results)}\n"
                f"PDF files exported: {exported_count}\nFailed exports: {failed_count}\n"
                "Only published results are included. The original scanned images remain unchanged.\n"
            ),
        )

    archive_bytes = archive_buffer.getvalue()
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
               VALUES (%s, 'exam_results.graded_sheets.bulk_exported', 'exam', %s, %s)""",
            (user["id"], exam_id, Jsonb({
                "published_results": len(published_results),
                "exported_count": exported_count,
                "failed_count": failed_count,
                "format": "zip",
            })),
        )
    return StreamingResponse(
        iter([archive_bytes]),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="exam-{exam_id}-graded-sheets.zip"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/exam-results/{result_id}/review")
def review_exam_result(
    result_id: UUID,
    payload: WorkflowNote,
    user=Depends(require_roles("reviewer")),
):
    try:
        with connect() as conn, conn.cursor() as cur:
            result = _get_result_for_update(cur, result_id)
            if not result:
                raise HTTPException(status_code=404, detail="Result not found")
            enforce_faculty_scope(user, result["faculty_id"])
            if result["workflow_status"] != "draft":
                raise HTTPException(status_code=409, detail="Only draft results can be reviewed")
            if result["prepared_by"] == user["id"]:
                raise HTTPException(status_code=403, detail="The preparer cannot review the same result")
            cur.execute(
                """UPDATE exam_results SET workflow_status='reviewed',
                   reviewed_by=%s, reviewed_at=NOW()
                   WHERE id=%s""",
                (user["id"], result_id),
            )
            cur.execute(
                """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
                   VALUES (%s,'exam_result.reviewed','exam_result',%s,%s)""",
                (user["id"], result_id, Jsonb({"note": payload.note})),
            )
        return {"result_id": result_id, "workflow_status": "reviewed"}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not review result") from exc


@router.post("/exam-results/{result_id}/approve")
def approve_exam_result(
    result_id: UUID,
    payload: WorkflowNote,
    user=Depends(require_roles("super_admin", "university_admin")),
):
    try:
        with connect() as conn, conn.cursor() as cur:
            result = _get_result_for_update(cur, result_id)
            if not result:
                raise HTTPException(status_code=404, detail="Result not found")
            enforce_faculty_scope(user, result["faculty_id"])
            if result["workflow_status"] != "reviewed":
                raise HTTPException(status_code=409, detail="Only reviewed results can be approved")
            if user["id"] in {result["prepared_by"], result["reviewed_by"]}:
                raise HTTPException(status_code=403, detail="Approver must be independent from preparer and reviewer")
            cur.execute(
                """UPDATE exam_results SET workflow_status='approved',
                   approved_by=%s, approved_at=NOW()
                   WHERE id=%s""",
                (user["id"], result_id),
            )
            cur.execute(
                """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
                   VALUES (%s,'exam_result.approved','exam_result',%s,%s)""",
                (user["id"], result_id, Jsonb({"note": payload.note})),
            )
        return {"result_id": result_id, "workflow_status": "approved"}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not approve result") from exc


@router.post("/exams/{exam_id}/publish-results")
def publish_exam_results(
    exam_id: UUID,
    user=Depends(require_roles("super_admin", "university_admin")),
):
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT id, faculty_id, status FROM exams WHERE id=%s FOR UPDATE",
                (exam_id,),
            )
            exam = cur.fetchone()
            if not exam:
                raise HTTPException(status_code=404, detail="Exam not found")
            enforce_faculty_scope(user, exam["faculty_id"])
            if exam["status"] != "closed":
                raise HTTPException(status_code=409, detail="Only closed exams can publish results")
            cur.execute(
                """SELECT COUNT(*) AS eligible_count
                   FROM exam_enrollments
                   WHERE exam_id=%s AND status IN ('enrolled', 'late_manual_grading')""",
                (exam_id,),
            )
            eligible = cur.fetchone()["eligible_count"]
            cur.execute(
                """SELECT COUNT(*) FILTER (WHERE ee.student_id IS NOT NULL) AS result_count,
                          COUNT(*) FILTER (
                              WHERE ee.student_id IS NOT NULL AND r.workflow_status='approved'
                          ) AS approved_count,
                          COUNT(*) FILTER (
                              WHERE ee.student_id IS NOT NULL AND r.workflow_status <> 'approved'
                          ) AS not_approved_count,
                          COUNT(*) FILTER (WHERE r.approved_by=%s) AS approved_by_publisher,
                          COUNT(*) FILTER (WHERE ee.student_id IS NULL) AS unregistered_result_count
                   FROM exam_results r
                   LEFT JOIN exam_enrollments ee
                     ON ee.exam_id=r.exam_id AND ee.student_id=r.student_id
                    AND ee.status IN ('enrolled', 'late_manual_grading')
                   WHERE r.exam_id=%s""",
                (user["id"], exam_id),
            )
            counts = cur.fetchone()
            if counts["approved_by_publisher"]:
                raise HTTPException(status_code=403, detail="Publisher must be independent from the approver")
            if (
                eligible == 0
                or counts["result_count"] != eligible
                or counts["approved_count"] != eligible
                or counts["unregistered_result_count"] != 0
            ):
                raise HTTPException(
                    status_code=409,
                    detail={
                        "message": "Every eligible enrolled or late-manual-grading student must have exactly one approved result before publication",
                        "eligible_count": eligible,
                        "result_count": counts["result_count"],
                        "approved_count": counts["approved_count"],
                        "not_approved_count": counts["not_approved_count"],
                        "unregistered_result_count": counts["unregistered_result_count"],
                    },
                )
            cur.execute(
                """UPDATE exam_results SET workflow_status='published',
                   published_by=%s, published_at=NOW()
                   WHERE exam_id=%s AND workflow_status='approved'""",
                (user["id"], exam_id),
            )
            cur.execute("UPDATE exams SET status='published' WHERE id=%s", (exam_id,))
            cur.execute(
                """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
                   VALUES (%s,'exam.results.published','exam',%s,%s)""",
                (user["id"], exam_id, Jsonb({
                    "published_count": counts["approved_count"],
                    "eligible_count": eligible,
                })),
            )
        return {"exam_id": exam_id, "workflow_status": "published",
                "published_count": counts["approved_count"]}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not publish exam results") from exc


def _csv_safe(value):
    """Prevent spreadsheet formula execution from user-controlled text cells."""
    text = "" if value is None else str(value)
    if text.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + text
    return text


@router.get("/exams/{exam_id}/results/export.csv")
def export_published_exam_results(
    exam_id: UUID,
    user=Depends(require_roles("super_admin", "university_admin", "faculty_admin")),
):
    """Export only published results; administrative access and every export are audited."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id, faculty_id, exam_title, course_name, status FROM exams WHERE id=%s",
            (exam_id,),
        )
        exam = cur.fetchone()
        if not exam:
            raise HTTPException(status_code=404, detail="Exam not found")
        enforce_faculty_scope(user, exam["faculty_id"])
        if exam["status"] != "published":
            raise HTTPException(status_code=409, detail="Only published exam results can be exported")
        cur.execute(
            """SELECT s.student_code, s.full_name, r.score, r.max_score, r.published_at
               FROM exam_enrollments ee
               JOIN students s ON s.id=ee.student_id
               JOIN exam_results r
                 ON r.exam_id=ee.exam_id AND r.student_id=ee.student_id
               WHERE ee.exam_id=%s AND ee.status IN ('enrolled', 'late_manual_grading')
                 AND r.workflow_status='published' AND r.published_at IS NOT NULL
               ORDER BY s.student_code""",
            (exam_id,),
        )
        rows = cur.fetchall()
        cur.execute(
            """SELECT COUNT(*) AS eligible_count
               FROM exam_enrollments
               WHERE exam_id=%s AND status IN ('enrolled', 'late_manual_grading')""",
            (exam_id,),
        )
        eligible_count = cur.fetchone()["eligible_count"]
        if eligible_count == 0 or len(rows) != eligible_count:
            raise HTTPException(status_code=409, detail="Published results are incomplete for eligible enrolled students")

        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["Exam", _csv_safe(exam["exam_title"])])
        writer.writerow(["Course", _csv_safe(exam["course_name"])])
        writer.writerow([])
        writer.writerow(["Student code", "Student name", "Score", "Maximum score", "Percentage", "Published at"])
        for row in rows:
            score = Decimal(row["score"])
            maximum = Decimal(row["max_score"])
            percentage = (score * Decimal("100") / maximum).quantize(Decimal("0.01"))
            writer.writerow([
                _csv_safe(row["student_code"]),
                _csv_safe(row["full_name"]),
                format(score, ".2f"),
                format(maximum, ".2f"),
                format(percentage, ".2f"),
                row["published_at"].isoformat() if row["published_at"] else "",
            ])

        cur.execute(
            """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
               VALUES (%s, 'exam.results.exported', 'exam', %s, %s)""",
            (user["id"], exam_id, Jsonb({"format": "csv", "row_count": len(rows)})),
        )

    filename = "exam-" + str(exam_id) + "-published-results.csv"
    content = output.getvalue().encode("utf-8-sig")
    return StreamingResponse(
        iter([content]),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="' + filename + '"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )

