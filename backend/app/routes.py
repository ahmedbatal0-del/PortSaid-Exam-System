import csv
import io
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi import File, Form, UploadFile
from pydantic import ValidationError
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from .config import settings
from .schemas import AnswerKeyUpdate, FacultyCreate, StudentCreate, ExamCreate
from .auth import get_current_user, require_roles, enforce_faculty_scope

router = APIRouter(prefix="/api/v1", tags=["Academic operations"], dependencies=[Depends(get_current_user)])
MAX_STUDENT_IMPORT_BYTES = 5 * 1024 * 1024
MAX_STUDENT_IMPORT_ROWS = 5000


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


@router.post("/exams", status_code=201)
def create_exam(payload: ExamCreate, user=Depends(require_roles("super_admin", "university_admin", "faculty_admin"))):
    enforce_faculty_scope(user, payload.faculty_id)
    validate_answer_key(payload.answer_key, payload.question_count)
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """INSERT INTO exams
                   (faculty_id, course_code, course_name, exam_title, exam_date,
                    duration_minutes, total_marks, question_count, answer_key)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   RETURNING id, faculty_id, course_code, course_name, exam_title,
                             exam_date, duration_minutes, total_marks, question_count, status, created_at""",
                (payload.faculty_id, payload.course_code, payload.course_name, payload.exam_title,
                 payload.exam_date, payload.duration_minutes, payload.total_marks,
                 payload.question_count, Jsonb(payload.answer_key)),
            )
            record = cur.fetchone()
            cur.execute(
                """INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, details)
                   VALUES (%s, %s, %s, %s, %s)""",
                (user["id"], "exam.created", "exam", record["id"], Jsonb({"exam_title": record["exam_title"], "faculty_id": str(record["faculty_id"])})),
            )
            return record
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
                          duration_minutes, total_marks, question_count, answer_key, status, created_at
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
                """SELECT id, faculty_id, question_count, status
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
            cur.execute(
                "UPDATE exams SET answer_key = %s WHERE id = %s RETURNING answer_key",
                (Jsonb(payload.answer_key), exam_id),
            )
            answer_key = cur.fetchone()["answer_key"]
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
                            "faculty_id": str(exam["faculty_id"]),
                        }
                    ),
                ),
            )
            return {"exam_id": exam_id, "answer_key": answer_key}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not update answer key") from exc
