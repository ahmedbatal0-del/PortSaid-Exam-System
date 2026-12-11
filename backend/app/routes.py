from fastapi import APIRouter, Depends, HTTPException, Query
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from .config import settings
from .schemas import FacultyCreate, StudentCreate, ExamCreate
from .auth import get_current_user, require_roles, enforce_faculty_scope

router = APIRouter(prefix="/api/v1", tags=["Academic operations"], dependencies=[Depends(get_current_user)])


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


@router.post("/exams", status_code=201)
def create_exam(payload: ExamCreate, user=Depends(require_roles("super_admin", "university_admin", "faculty_admin"))):
    enforce_faculty_scope(user, payload.faculty_id)
    if payload.answer_key and any(
        not str(k).isdigit() or int(k) < 1 or int(k) > payload.question_count
        for k in payload.answer_key
    ):
        raise HTTPException(status_code=422, detail="Answer key question numbers must be within question_count")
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
