import base64
import io
import os
import uuid
from pathlib import Path
from decimal import Decimal

import psycopg
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict

from backend.app.auth import hash_password
from backend.app.main import app
from backend.app.migrations import (
    MigrationChecksumMismatch,
    migration_files,
    run_migrations,
)


@pytest.fixture(scope="session")
def test_database_url():
    database_url = os.environ.get("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL integration tests")
    database_name = conninfo_to_dict(database_url).get("dbname", "")
    if not database_name.endswith("_test"):
        pytest.fail("TEST_DATABASE_URL must point to a database ending in _test")

    run_migrations(database_url)
    return database_url


def test_postgres_migrations_are_repeatable_and_record_checksums(test_database_url):
    assert run_migrations(test_database_url) == []

    with psycopg.connect(test_database_url) as connection:
        versions = connection.execute(
            "SELECT version, checksum FROM schema_migrations ORDER BY version"
        ).fetchall()
        tables = {
            row[0]
            for row in connection.execute(
                """SELECT table_name FROM information_schema.tables
                   WHERE table_schema = 'public'"""
            ).fetchall()
        }

    expected_versions = [version for version, _ in migration_files()]
    assert [row[0] for row in versions] == expected_versions
    assert all(len(row[1].strip()) == 64 for row in versions)
    assert {"faculties", "users", "students", "exams", "audit_logs"} <= tables


def test_applied_migration_checksum_changes_are_rejected(test_database_url):
    version, _ = migration_files()[0]
    with psycopg.connect(test_database_url) as connection:
        original_checksum = connection.execute(
            "SELECT checksum FROM schema_migrations WHERE version = %s", (version,)
        ).fetchone()[0]
        connection.execute(
            "UPDATE schema_migrations SET checksum = %s WHERE version = %s",
            ("0" * 64, version),
        )

    try:
        with pytest.raises(MigrationChecksumMismatch):
            run_migrations(test_database_url)
    finally:
        with psycopg.connect(test_database_url) as connection:
            connection.execute(
                "UPDATE schema_migrations SET checksum = %s WHERE version = %s",
                (original_checksum, version),
            )


def test_database_rejects_faculty_admin_without_faculty(test_database_url):
    username = f"synthetic-{uuid.uuid4().hex}"
    with pytest.raises(psycopg.errors.CheckViolation):
        with psycopg.connect(test_database_url) as connection:
            connection.execute(
                """INSERT INTO users (username, password_hash, full_name, role)
                   VALUES (%s, %s, %s, 'faculty_admin')""",
                (username, "synthetic-hash", "Synthetic User"),
            )


def test_database_health_and_login_revocation_use_postgres(test_database_url, monkeypatch):
    monkeypatch.setattr("backend.app.auth.settings.database_url", test_database_url)
    monkeypatch.setattr("backend.app.main.settings.database_url", test_database_url)

    faculty_code = f"F-{uuid.uuid4().hex[:12]}"
    username = f"synthetic-{uuid.uuid4().hex}"
    password = "synthetic-test-password"
    with psycopg.connect(test_database_url) as connection:
        faculty_id = connection.execute(
            """INSERT INTO faculties (code, name_ar)
               VALUES (%s, %s) RETURNING id""",
            (faculty_code, "كلية اختبار اصطناعية"),
        ).fetchone()[0]
        connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role)
               VALUES (%s, %s, %s, 'super_admin')""",
            (username, hash_password(password), "Synthetic Administrator"),
        )

    with TestClient(app) as client:
        health = client.get("/api/v1/health/database")
        login = client.post(
            "/api/v1/auth/token",
            data={"username": username, "password": password},
        )
        assert health.status_code == 200
        assert login.status_code == 200
        token = login.json()["access_token"]

        with psycopg.connect(test_database_url) as connection:
            connection.execute(
                "UPDATE users SET role = 'faculty_admin', faculty_id = %s WHERE username = %s",
                (faculty_id, username),
            )
        demoted = client.post(
            "/api/v1/faculties",
            headers={"Authorization": f"Bearer {token}"},
            json={"code": f"X-{uuid.uuid4().hex[:10]}", "name_ar": "كلية اختبار"},
        )
        assert demoted.status_code == 403

        with psycopg.connect(test_database_url) as connection:
            connection.execute(
                "UPDATE users SET is_active = FALSE WHERE username = %s", (username,)
            )
        revoked = client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
        )

    assert revoked.status_code == 401


def test_student_csv_import_is_atomic_and_audited(test_database_url, monkeypatch):
    monkeypatch.setattr("backend.app.auth.settings.database_url", test_database_url)
    prefix = f"SYN-{uuid.uuid4().hex[:8].upper()}"
    with psycopg.connect(test_database_url) as connection:
        faculty_id = connection.execute(
            """INSERT INTO faculties (code, name_ar)
               VALUES (%s, %s) RETURNING id""",
            (f"F-{uuid.uuid4().hex[:12]}", "كلية استيراد اصطناعية"),
        ).fetchone()[0]
        username = f"synthetic-{uuid.uuid4().hex}"
        password = "synthetic-import-password"
        user_id = connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role)
               VALUES (%s, %s, %s, 'super_admin') RETURNING id""",
            (username, hash_password(password), "Synthetic Import Operator"),
        ).fetchone()[0]

    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/token",
            data={"username": username, "password": password},
        )
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        imported = client.post(
            "/api/v1/students/import",
            data={"faculty_id": str(faculty_id)},
            files={
                "file": (
                    "synthetic-students.csv",
                    f"student_code,full_name,academic_year\n{prefix}-001,Student One,2026\n{prefix}-002,Student Two,\n",
                    "text/csv",
                )
            },
            headers=headers,
        )
        assert imported.status_code == 201
        assert imported.json() == {"imported_count": 2}

        duplicate_existing = client.post(
            "/api/v1/students/import",
            data={"faculty_id": str(faculty_id)},
            files={
                "file": (
                    "synthetic-duplicates.csv",
                    f"student_code,full_name\n{prefix}-001,Existing Student\n{prefix}-003,New Student\n",
                    "text/csv",
                )
            },
            headers=headers,
        )
        assert duplicate_existing.status_code == 409

        duplicate_in_file = client.post(
            "/api/v1/students/import",
            data={"faculty_id": str(faculty_id)},
            files={
                "file": (
                    "synthetic-repeated.csv",
                    f"student_code,full_name\n{prefix}-004,Student A\n{prefix}-004,Student B\n",
                    "text/csv",
                )
            },
            headers=headers,
        )
        assert duplicate_in_file.status_code == 422

    with psycopg.connect(test_database_url) as connection:
        records = connection.execute(
            "SELECT student_code FROM students WHERE student_code LIKE %s",
            (f"{prefix}-%",),
        ).fetchall()
        audit_count = connection.execute(
            """SELECT COUNT(*) FROM audit_logs
               WHERE actor_id = %s AND action = 'student.imported'""",
            (user_id,),
        ).fetchone()[0]

    assert {row[0] for row in records} == {f"{prefix}-001", f"{prefix}-002"}
    assert audit_count == 2


def test_student_csv_import_enforces_faculty_scope(test_database_url, monkeypatch):
    monkeypatch.setattr("backend.app.auth.settings.database_url", test_database_url)
    student_code = f"SYN-CROSS-{uuid.uuid4().hex[:12]}"
    with psycopg.connect(test_database_url) as connection:
        allowed_faculty = connection.execute(
            """INSERT INTO faculties (code, name_ar)
               VALUES (%s, %s) RETURNING id""",
            (f"F-{uuid.uuid4().hex[:12]}", "كلية مسموحة اصطناعية"),
        ).fetchone()[0]
        other_faculty = connection.execute(
            """INSERT INTO faculties (code, name_ar)
               VALUES (%s, %s) RETURNING id""",
            (f"F-{uuid.uuid4().hex[:12]}", "كلية أخرى اصطناعية"),
        ).fetchone()[0]
        username = f"synthetic-{uuid.uuid4().hex}"
        password = "synthetic-faculty-password"
        connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role, faculty_id)
               VALUES (%s, %s, %s, 'faculty_admin', %s)""",
            (username, hash_password(password), "Synthetic Faculty Admin", allowed_faculty),
        )

    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/token",
            data={"username": username, "password": password},
        )
        response = client.post(
            "/api/v1/students/import",
            data={"faculty_id": str(other_faculty)},
            files={
                "file": (
                    "synthetic-cross-faculty.csv",
                    f"student_code,full_name\n{student_code},Student\n",
                    "text/csv",
                )
            },
            headers={"Authorization": f"Bearer {login.json()['access_token']}"},
        )

    assert response.status_code == 403
    with psycopg.connect(test_database_url) as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM students WHERE student_code = %s", (student_code,)
        ).fetchone()[0]
    assert count == 0


def test_student_csv_import_rejects_malformed_headers_and_unknown_faculty(
    test_database_url, monkeypatch
):
    monkeypatch.setattr("backend.app.auth.settings.database_url", test_database_url)
    with psycopg.connect(test_database_url) as connection:
        username = f"synthetic-{uuid.uuid4().hex}"
        password = "synthetic-header-password"
        connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role)
               VALUES (%s, %s, %s, 'super_admin')""",
            (username, hash_password(password), "Synthetic Import Operator"),
        )
    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/token",
            data={"username": username, "password": password},
        )
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        malformed = client.post(
            "/api/v1/students/import",
            data={"faculty_id": str(uuid.uuid4())},
            files={"file": ("bad.csv", "student_code,wrong\nSYN-005,Student\n", "text/csv")},
            headers=headers,
        )
        unknown_faculty = client.post(
            "/api/v1/students/import",
            data={"faculty_id": str(uuid.uuid4())},
            files={
                "file": (
                    "unknown-faculty.csv",
                    "student_code,full_name\nSYN-006,Student\n",
                    "text/csv",
                )
            },
            headers=headers,
        )

    assert malformed.status_code == 422
    assert unknown_faculty.status_code == 422


def test_answer_key_editing_is_scoped_audited_and_locked_after_sheets(
    test_database_url, monkeypatch
):
    monkeypatch.setattr("backend.app.auth.settings.database_url", test_database_url)
    with psycopg.connect(test_database_url) as connection:
        faculty_id = connection.execute(
            """INSERT INTO faculties (code, name_ar)
               VALUES (%s, %s) RETURNING id""",
            (f"F-{uuid.uuid4().hex[:12]}", "كلية امتحان اصطناعية"),
        ).fetchone()[0]
        username = f"synthetic-{uuid.uuid4().hex}"
        password = "synthetic-exam-password"
        user_id = connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role)
               VALUES (%s, %s, %s, 'super_admin') RETURNING id""",
            (username, hash_password(password), "Synthetic Exam Admin"),
        ).fetchone()[0]
        exam_id = connection.execute(
            """INSERT INTO exams
                   (faculty_id, course_name, exam_title, exam_date, duration_minutes,
                    total_marks, question_count)
               VALUES (%s, %s, %s, CURRENT_DATE, 60, 10, 3)
               RETURNING id""",
            (faculty_id, "اختبار اصطناعي", "امتحان تجريبي"),
        ).fetchone()[0]

    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/token",
            data={"username": username, "password": password},
        )
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        exam = client.get(f"/api/v1/exams/{exam_id}", headers=headers)
        assert exam.status_code == 200
        assert exam.json()["answer_key"] == {}
        assert exam.json()["question_marks"] == {}

        invalid_key = client.put(
            f"/api/v1/exams/{exam_id}/answer-key",
            headers=headers,
            json={
                "answer_key": {"4": "A"},
                "question_marks": {"1": 5, "2": 3, "3": 2},
            },
        )
        assert invalid_key.status_code == 422

        mismatched_total = client.put(
            f"/api/v1/exams/{exam_id}/answer-key",
            headers=headers,
            json={
                "answer_key": {"1": "B", "2": "A", "3": "D"},
                "question_marks": {"1": 5, "2": 3, "3": 1},
            },
        )
        assert mismatched_total.status_code == 422

        updated_key = client.put(
            f"/api/v1/exams/{exam_id}/answer-key",
            headers=headers,
            json={
                "answer_key": {"1": "B", "2": "A", "3": "D"},
                "question_marks": {"1": 5.25, "2": 3.25, "3": 1.5},
            },
        )
        assert updated_key.status_code == 200
        assert updated_key.json()["answer_key"] == {"1": "B", "2": "A", "3": "D"}
        assert updated_key.json()["question_marks"] == {"1": 5.25, "2": 3.25, "3": 1.5}

        with psycopg.connect(test_database_url) as connection:
            connection.execute(
                "INSERT INTO answer_sheets (exam_id) VALUES (%s)", (exam_id,)
            )
        locked_key = client.put(
            f"/api/v1/exams/{exam_id}/answer-key",
            headers=headers,
            json={
                "answer_key": {"1": "A", "2": "A", "3": "A"},
                "question_marks": {"1": 5, "2": 3, "3": 2},
            },
        )
        assert locked_key.status_code == 409

    with psycopg.connect(test_database_url) as connection:
        audit = connection.execute(
            """SELECT details FROM audit_logs
               WHERE actor_id = %s AND action = 'exam.answer_key.updated'""",
            (user_id,),
        ).fetchone()[0]
    assert audit == {
        "question_count": 3,
        "weight_count": 3,
        "faculty_id": str(faculty_id),
    }


def test_manual_grading_uses_question_weights_and_requires_closed_exam(
    test_database_url, monkeypatch
):
    monkeypatch.setattr("backend.app.auth.settings.database_url", test_database_url)
    with psycopg.connect(test_database_url) as connection:
        faculty_id = connection.execute(
            """INSERT INTO faculties (code, name_ar)
               VALUES (%s, %s) RETURNING id""",
            (f"F-{uuid.uuid4().hex[:12]}", "كلية تصحيح اصطناعية"),
        ).fetchone()[0]
        student_id = connection.execute(
            """INSERT INTO students (student_code, full_name, faculty_id)
               VALUES (%s, %s, %s) RETURNING id""",
            (f"SYN-{uuid.uuid4().hex[:12]}", "طالب اصطناعي", faculty_id),
        ).fetchone()[0]
        username = f"synthetic-{uuid.uuid4().hex}"
        password = "synthetic-grade-password"
        reviewer_id = connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role)
               VALUES (%s, %s, %s, 'super_admin') RETURNING id""",
            (username, hash_password(password), "Synthetic Grader"),
        ).fetchone()[0]
        review_username = f"reviewer-{uuid.uuid4().hex}"
        review_password = "synthetic-review-password"
        review_user_id = connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role, faculty_id)
               VALUES (%s, %s, %s, 'reviewer', %s) RETURNING id""",
            (review_username, hash_password(review_password), "Independent Reviewer", faculty_id),
        ).fetchone()[0]
        approver_username = f"approver-{uuid.uuid4().hex}"
        approver_password = "synthetic-approve-password"
        approver_id = connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role)
               VALUES (%s, %s, %s, 'super_admin') RETURNING id""",
            (approver_username, hash_password(approver_password), "Independent Approver"),
        ).fetchone()[0]
        publisher_username = f"publisher-{uuid.uuid4().hex}"
        publisher_password = "synthetic-publish-password"
        publisher_id = connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role)
               VALUES (%s, %s, %s, 'university_admin') RETURNING id""",
            (publisher_username, hash_password(publisher_password), "Independent Publisher"),
        ).fetchone()[0]
        exam_id = connection.execute(
            """INSERT INTO exams
                   (faculty_id, course_name, exam_title, exam_date, duration_minutes,
                    total_marks, question_count)
               VALUES (%s, %s, %s, CURRENT_DATE, 60, 10, 3)
               RETURNING id""",
            (faculty_id, "مقرر اصطناعي", "امتحان تصحيح تجريبي"),
        ).fetchone()[0]
        connection.execute(
            "INSERT INTO exam_enrollments (exam_id, student_id) VALUES (%s, %s)",
            (exam_id, student_id),
        )
    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/token",
            data={"username": username, "password": password},
        )
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        premature_approval = client.patch(
            f"/api/v1/exams/{exam_id}/status",
            headers=headers,
            json={"status": "approved"},
        )
        assert premature_approval.status_code == 409

        payload = {
            "answer_key": {"1": "B", "2": "A", "3": "D"},
            "question_marks": {"1": 5.25, "2": 3.25, "3": 1.5},
        }
        saved_key = client.put(
            f"/api/v1/exams/{exam_id}/answer-key",
            headers=headers,
            json=payload,
        )
        assert saved_key.status_code == 200

        grade_payload = {
            "student_id": str(student_id),
            "answers": {"1": "b", "2": "C", "3": None},
        }
        premature_grade = client.post(
            f"/api/v1/exams/{exam_id}/manual-grades",
            headers=headers,
            json=grade_payload,
        )
        assert premature_grade.status_code == 409

        skipped_status = client.patch(
            f"/api/v1/exams/{exam_id}/status",
            headers=headers,
            json={"status": "closed"},
        )
        assert skipped_status.status_code == 409
        for status_value in ("approved", "open", "closed"):
            transition = client.patch(
                f"/api/v1/exams/{exam_id}/status",
                headers=headers,
                json={"status": status_value},
            )
            assert transition.status_code == 200

        incomplete = client.post(
            f"/api/v1/exams/{exam_id}/manual-grades",
            headers=headers,
            json={"student_id": str(student_id), "answers": {"1": "B"}},
        )
        assert incomplete.status_code == 422

        with psycopg.connect(test_database_url) as connection:
            issued_sheet_id = connection.execute(
                """INSERT INTO answer_sheets (exam_id, student_id, status)
                   VALUES (%s, %s, 'issued') RETURNING id""",
                (exam_id, student_id),
            ).fetchone()[0]

        graded = client.post(
            f"/api/v1/exams/{exam_id}/manual-grades",
            headers=headers,
            json=grade_payload,
        )
        assert graded.status_code == 201
        assert graded.json()["score"] == 5.25
        assert graded.json()["max_score"] == 10
        assert graded.json()["correct_count"] == 1
        assert graded.json()["grading_version"] == "weighted-v1"
        assert graded.json()["answer_sheet_id"] == str(issued_sheet_id)

        duplicate = client.post(
            f"/api/v1/exams/{exam_id}/manual-grades",
            headers=headers,
            json=grade_payload,
        )
        assert duplicate.status_code == 409

        review_login = client.post(
            "/api/v1/auth/token",
            data={"username": review_username, "password": review_password},
        )
        review_headers = {"Authorization": f"Bearer {review_login.json()['access_token']}"}
        reviewed_result = client.post(
            f"/api/v1/exam-results/{graded.json()['result_id']}/review",
            headers=review_headers,
            json={"note": "Independent synthetic review"},
        )
        assert reviewed_result.status_code == 200
        assert reviewed_result.json()["workflow_status"] == "reviewed"

        approver_login = client.post(
            "/api/v1/auth/token",
            data={"username": approver_username, "password": approver_password},
        )
        approver_headers = {"Authorization": f"Bearer {approver_login.json()['access_token']}"}
        approved_result = client.post(
            f"/api/v1/exam-results/{graded.json()['result_id']}/approve",
            headers=approver_headers,
            json={"note": "Independent synthetic approval"},
        )
        assert approved_result.status_code == 200
        assert approved_result.json()["workflow_status"] == "approved"

        publisher_login = client.post(
            "/api/v1/auth/token",
            data={"username": publisher_username, "password": publisher_password},
        )
        publisher_headers = {"Authorization": f"Bearer {publisher_login.json()['access_token']}"}
        published = client.post(
            f"/api/v1/exams/{exam_id}/publish-results",
            headers=publisher_headers,
        )
        assert published.status_code == 200
        assert published.json()["published_count"] == 1
        published_list = client.get(
            f"/api/v1/exams/{exam_id}/results?status=published",
            headers=publisher_headers,
        )
        assert published_list.status_code == 200
        assert len(published_list.json()["items"]) == 1

    with psycopg.connect(test_database_url) as connection:
        result = connection.execute(
            """SELECT score, max_score, verified_by, published_at,
                      workflow_status, prepared_by, reviewed_by, approved_by, published_by
               FROM exam_results WHERE exam_id = %s AND student_id = %s""",
            (exam_id, student_id),
        ).fetchone()
        reviewed = connection.execute(
            """SELECT question_number, reviewed_answer, reviewed_by
               FROM scanned_answers
               WHERE answer_sheet_id = %s ORDER BY question_number""",
            (graded.json()["answer_sheet_id"],),
        ).fetchall()
        audit = connection.execute(
            """SELECT details FROM audit_logs
               WHERE actor_id = %s AND action = 'exam_result.manually_graded'""",
            (reviewer_id,),
        ).fetchone()[0]

    assert result[0] == Decimal("5.25")
    assert result[1] == Decimal("10.00")
    assert result[2] is None
    assert result[3] is not None
    assert result[4] == "published"
    assert result[5] == reviewer_id
    assert result[6] == review_user_id
    assert result[7] == approver_id
    assert result[8] == publisher_id
    assert [(row[0], row[1], row[2]) for row in reviewed] == [
        (1, "B", reviewer_id),
        (2, "C", reviewer_id),
        (3, None, reviewer_id),
    ]
    assert audit["score"] == "5.25"
    assert "answers" not in audit


def test_answer_sheet_identity_ticket_and_intake_are_single_use(
    test_database_url, monkeypatch, tmp_path
):
    monkeypatch.setattr("backend.app.auth.settings.database_url", test_database_url)
    monkeypatch.setattr("backend.app.routes.settings.database_url", test_database_url)
    monkeypatch.setattr(
        "backend.app.routes.settings.answer_sheet_storage_dir", tmp_path
    )
    with psycopg.connect(test_database_url) as connection:
        faculty_id = connection.execute(
            """INSERT INTO faculties (code, name_ar)
               VALUES (%s, %s) RETURNING id""",
            (f"F-{uuid.uuid4().hex[:12]}", "كلية استقبال اصطناعية"),
        ).fetchone()[0]
        student_code = f"SYN-{uuid.uuid4().hex[:12]}"
        student_id = connection.execute(
            """INSERT INTO students (student_code, full_name, faculty_id)
               VALUES (%s, %s, %s) RETURNING id""",
            (student_code, "طالب اختبار اصطناعي", faculty_id),
        ).fetchone()[0]
        other_faculty_id = connection.execute(
            """INSERT INTO faculties (code, name_ar)
               VALUES (%s, %s) RETURNING id""",
            (f"F-{uuid.uuid4().hex[:12]}", "كلية أخرى اصطناعية"),
        ).fetchone()[0]
        other_student_id = connection.execute(
            """INSERT INTO students (student_code, full_name, faculty_id)
               VALUES (%s, %s, %s) RETURNING id""",
            (f"SYN-{uuid.uuid4().hex[:12]}", "طالب من كلية أخرى", other_faculty_id),
        ).fetchone()[0]
        username = f"synthetic-{uuid.uuid4().hex}"
        password = "synthetic-intake-password"
        connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role)
               VALUES (%s, %s, %s, 'super_admin')""",
            (username, hash_password(password), "Synthetic Intake Operator"),
        )
        scoped_username = f"synthetic-scope-{uuid.uuid4().hex}"
        scoped_password = "synthetic-scoped-intake-password"
        connection.execute(
            """INSERT INTO users
                   (username, password_hash, full_name, role, faculty_id)
               VALUES (%s, %s, %s, 'faculty_admin', %s)""",
            (
                scoped_username,
                hash_password(scoped_password),
                "Synthetic Scoped Operator",
                other_faculty_id,
            ),
        )
        exam_id = connection.execute(
            """INSERT INTO exams
                   (faculty_id, course_name, exam_title, exam_date, duration_minutes,
                    total_marks, question_count, status)
               VALUES (%s, %s, %s, CURRENT_DATE, 60, 10, 3, 'open')
               RETURNING id""",
            (faculty_id, "مقرر استقبال اصطناعي", "امتحان استقبال تجريبي"),
        ).fetchone()[0]
        other_exam_id = connection.execute(
            """INSERT INTO exams
                   (faculty_id, course_name, exam_title, exam_date, duration_minutes,
                    total_marks, question_count, status)
               VALUES (%s, %s, %s, CURRENT_DATE, 60, 10, 3, 'open')
               RETURNING id""",
            (faculty_id, "مقرر آخر اصطناعي", "امتحان آخر تجريبي"),
        ).fetchone()[0]

    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/token",
            data={"username": username, "password": password},
        )
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        scanner_session = client.post(
            f"/api/v1/exams/{exam_id}/scan-sessions",
            headers=headers,
            json={
                "scanner_code": "SYN-INTAKE-01",
                "scanner_model": "Synthetic Intake Scanner",
                "source_device": "Automated integration test",
            },
        )
        assert scanner_session.status_code == 201, scanner_session.text
        scan_batch_id = scanner_session.json()["id"]
        scoped_login = client.post(
            "/api/v1/auth/token",
            data={"username": scoped_username, "password": scoped_password},
        )
        scoped_headers = {
            "Authorization": f"Bearer {scoped_login.json()['access_token']}"
        }

        forbidden_issue = client.post(
            f"/api/v1/exams/{exam_id}/answer-sheet-identities",
            headers=scoped_headers,
            json={"student_id": str(student_id)},
        )
        assert forbidden_issue.status_code == 403

        wrong_faculty_student = client.post(
            f"/api/v1/exams/{exam_id}/answer-sheet-identities",
            headers=headers,
            json={"student_id": str(other_student_id)},
        )
        assert wrong_faculty_student.status_code == 422

        unregistered_issue = client.post(
            f"/api/v1/exams/{exam_id}/answer-sheet-identities",
            headers=headers,
            json={"student_id": str(student_id)},
        )
        assert unregistered_issue.status_code == 409

        with psycopg.connect(test_database_url) as connection:
            connection.execute(
                "INSERT INTO exam_enrollments (exam_id, student_id) VALUES (%s, %s)",
                (exam_id, student_id),
            )

        issued = client.post(
            f"/api/v1/exams/{exam_id}/answer-sheet-identities",
            headers=headers,
            json={"student_id": str(student_id)},
        )
        assert issued.status_code == 201
        assert student_code not in issued.json()["qr_payload"]
        assert issued.json()["qr_payload"].startswith("portsaid-exam:v1:")

        reissued = client.post(
            f"/api/v1/exams/{exam_id}/answer-sheet-identities",
            headers=headers,
            json={"student_id": str(student_id)},
        )
        assert reissued.status_code == 201
        assert reissued.json()["answer_sheet_id"] == issued.json()["answer_sheet_id"]
        assert reissued.json()["qr_payload"] != issued.json()["qr_payload"]

        invalid_image = b"not an image"
        invalid_file = client.post(
            f"/api/v1/exams/{exam_id}/answer-sheets/intake",
            headers=headers,
            data={"scan_batch_id": scan_batch_id},
            files={"file": ("scan.png", invalid_image, "image/png")},
        )
        assert invalid_file.status_code == 415
        no_qr = Image.new("RGB", (256, 256), "white")
        no_qr_buffer = io.BytesIO()
        no_qr.save(no_qr_buffer, format="PNG")
        no_qr_response = client.post(
            f"/api/v1/exams/{exam_id}/answer-sheets/intake",
            headers=headers,
            files={"file": ("no-qr.png", no_qr_buffer.getvalue(), "image/png")},
        )
        assert no_qr_response.status_code == 422
        oversized_dimensions = Image.new("L", (4473, 4473), 255)
        oversized_buffer = io.BytesIO()
        oversized_dimensions.save(oversized_buffer, format="PNG")
        oversized_image = client.post(
            f"/api/v1/exams/{exam_id}/answer-sheets/intake",
            headers=headers,
            files={
                "file": (
                    "oversized.png",
                    oversized_buffer.getvalue(),
                    "image/png",
                )
            },
        )
        assert oversized_image.status_code == 413
        too_large = client.post(
            f"/api/v1/exams/{exam_id}/answer-sheets/intake",
            headers=headers,
            files={
                "file": (
                    "large.png",
                    b"x" * (10 * 1024 * 1024 + 1),
                    "image/png",
                )
            },
        )
        assert too_large.status_code == 413

        stale_qr = base64.b64decode(issued.json()["qr_code_png_base64"])
        wrong_exam = client.post(
            f"/api/v1/exams/{other_exam_id}/answer-sheets/intake",
            headers=headers,
            files={"file": ("scan.png", stale_qr, "image/png")},
        )
        assert wrong_exam.status_code == 422

        stale_upload = client.post(
            f"/api/v1/exams/{exam_id}/answer-sheets/intake",
            headers=headers,
            files={"file": ("scan.png", stale_qr, "image/png")},
        )
        assert stale_upload.status_code == 422

        qr_code = Image.open(
            io.BytesIO(base64.b64decode(reissued.json()["qr_code_png_base64"]))
        ).convert("RGB")
        paper = Image.new("RGB", (1200, 1600), "white")
        paper.paste(qr_code, (80, 80))
        scan_buffer = io.BytesIO()
        paper.save(scan_buffer, format="PNG")
        scan = scan_buffer.getvalue()
        # Authorization must run before QR decoding, even for malformed uploads.
        forbidden_upload = client.post(
            f"/api/v1/exams/{exam_id}/answer-sheets/intake",
            headers=scoped_headers,
            files={"file": ("malformed.png", b"not an image", "image/png")},
        )
        assert forbidden_upload.status_code == 403
        assert list(tmp_path.rglob("*")) == []

        upload = client.post(
            f"/api/v1/exams/{exam_id}/answer-sheets/intake",
            headers=headers,
            data={"scan_batch_id": scan_batch_id},
            files={"file": ("scan.png", scan, "image/png")},
        )
        assert upload.status_code == 201, upload.text
        assert upload.json()["identity_verified"] is True
        assert upload.json()["status"] == "received"

        duplicate = client.post(
            f"/api/v1/exams/{exam_id}/answer-sheets/intake",
            headers=headers,
            data={"scan_batch_id": scan_batch_id},
            files={"file": ("scan.png", scan, "image/png")},
        )
        assert duplicate.status_code == 409

    with psycopg.connect(test_database_url) as connection:
        sheet = connection.execute(
            """SELECT status, image_storage_key, image_sha256, identity_token_hash,
                      identity_verified_at, form_serial
               FROM answer_sheets WHERE id = %s""",
            (issued.json()["answer_sheet_id"],),
        ).fetchone()
        audit = connection.execute(
            """SELECT details FROM audit_logs
               WHERE entity_id = %s AND action = 'answer_sheet.received'""",
            (issued.json()["answer_sheet_id"],),
        ).fetchone()[0]

    assert sheet[0] == "received"
    assert sheet[1]
    assert sheet[2] == upload.json()["image_sha256"]
    assert sheet[3] is None
    assert sheet[4] is not None
    assert sheet[5] == issued.json()["answer_sheet_id"]
    assert (tmp_path / sheet[1]).read_bytes() == scan
    assert audit == {
        "exam_id": str(exam_id),
        "image_sha256": upload.json()["image_sha256"],
        "scan_batch_id": str(scan_batch_id),
    }
    with psycopg.connect(test_database_url) as connection:
        session = connection.execute(
            """SELECT status, total_pages, accepted_pages, rejected_pages, failed_pages
               FROM scan_batches WHERE id = %s""",
            (scan_batch_id,),
        ).fetchone()
    assert session == ("active", 3, 1, 2, 0)


def test_versioned_answer_sheet_template_is_approved_and_bound_to_issued_sheet(test_database_url, monkeypatch):
    monkeypatch.setattr("backend.app.auth.settings.database_url", test_database_url)
    monkeypatch.setattr("backend.app.routes.settings.database_url", test_database_url)
    faculty_code = f"TPL-{uuid.uuid4().hex[:10]}"
    username = f"template-admin-{uuid.uuid4().hex}"
    password = "synthetic-template-password"
    student_code = f"TPL-STU-{uuid.uuid4().hex[:10]}"
    with psycopg.connect(test_database_url) as connection:
        faculty_id = connection.execute(
            "INSERT INTO faculties (code, name_ar) VALUES (%s, %s) RETURNING id",
            (faculty_code, "كلية قوالب اختبارية"),
        ).fetchone()[0]
        student_id = connection.execute(
            """INSERT INTO students (student_code, full_name, faculty_id)
               VALUES (%s, %s, %s) RETURNING id""",
            (student_code, "طالب اختباري", faculty_id),
        ).fetchone()[0]
        connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role)
               VALUES (%s, %s, %s, 'super_admin')""",
            (username, hash_password(password), "Template Test Admin"),
        )

    layout = {
        "coordinate_system": "normalized",
        "page": {"width_mm": 210.0, "height_mm": 297.0},
        "fiducials": [
            {"id": "tl", "roi": [0.02, 0.02, 0.03, 0.03]},
            {"id": "tr", "roi": [0.95, 0.02, 0.03, 0.03]},
            {"id": "bl", "roi": [0.02, 0.95, 0.03, 0.03]},
            {"id": "br", "roi": [0.95, 0.95, 0.03, 0.03]},
        ],
        "identity": {"qr_roi": [0.80, 0.05, 0.15, 0.15]},
        "questions": [
            {"question_no": 1, "options": {
                "A": [0.10, 0.30, 0.03, 0.03],
                "B": [0.15, 0.30, 0.03, 0.03],
                "C": [0.20, 0.30, 0.03, 0.03],
                "D": [0.25, 0.30, 0.03, 0.03],
            }},
        ],
    }

    with TestClient(app) as client:
        login = client.post("/api/v1/auth/token", data={"username": username, "password": password})
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        created = client.post("/api/v1/answer-sheet-templates", headers=headers, json={
            "template_code": "PSU-TEST-A4", "version": 1, "display_name": "Synthetic A4",
            "page_width_mm": 210.0, "page_height_mm": 297.0, "orientation": "portrait",
            "reference_dpi": 300, "layout": layout,
        })
        assert created.status_code == 201, created.text
        template_id = created.json()["id"]
        approved = client.post(f"/api/v1/answer-sheet-templates/{template_id}/approve", headers=headers)
        assert approved.status_code == 200, approved.text
        assert approved.json()["status"] == "approved"

        exam = client.post("/api/v1/exams", headers=headers, json={
            "faculty_id": str(faculty_id), "course_code": "SYN-TPL",
            "course_name": "Synthetic Course", "exam_title": "Template Binding Test",
            "exam_date": "2026-12-14", "duration_minutes": 60, "total_marks": 1,
            "question_count": 1, "answer_key": {"1": "A"},
            "answer_sheet_template_id": template_id,
        })
        assert exam.status_code == 201, exam.text
        exam_id = exam.json()["id"]

        with psycopg.connect(test_database_url) as connection:
            connection.execute("UPDATE exams SET status = 'open' WHERE id = %s", (exam_id,))
            connection.execute(
                "INSERT INTO exam_enrollments (exam_id, student_id) VALUES (%s, %s)",
                (exam_id, student_id),
            )

        issued = client.post(
            f"/api/v1/exams/{exam_id}/answer-sheet-identities",
            headers=headers, json={"student_id": str(student_id)},
        )
        assert issued.status_code == 201, issued.text
        sheet_id = issued.json()["answer_sheet_id"]

    with psycopg.connect(test_database_url) as connection:
        bound_template_id = connection.execute(
            "SELECT template_id FROM answer_sheets WHERE id = %s", (sheet_id,)
        ).fetchone()[0]
    assert str(bound_template_id) == template_id


def test_approved_answer_sheet_template_cannot_be_changed_or_deleted(test_database_url):
    username = f"template-immutable-{uuid.uuid4().hex}"
    with psycopg.connect(test_database_url) as connection:
        user_id = connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role)
               VALUES (%s, %s, %s, 'super_admin') RETURNING id""",
            (username, "synthetic-hash", "Template Immutable Test"),
        ).fetchone()[0]
        template_id = connection.execute(
            """INSERT INTO answer_sheet_templates
               (template_code, version, display_name, page_width_mm, page_height_mm,
                orientation, reference_dpi, layout, layout_sha256, status, created_by,
                approved_by, approved_at)
               VALUES (%s, 1, %s, 210, 297, 'portrait', 300, '{}'::jsonb, %s,
                       'approved', %s, %s, NOW()) RETURNING id""",
            (f"IMM-{uuid.uuid4().hex[:8]}", "Immutable test", "a" * 64, user_id, user_id),
        ).fetchone()[0]

    with pytest.raises(psycopg.errors.RaiseException):
        with psycopg.connect(test_database_url) as connection:
            connection.execute(
                "UPDATE answer_sheet_templates SET display_name = 'Changed' WHERE id = %s",
                (template_id,),
            )
    with pytest.raises(psycopg.errors.RaiseException):
        with psycopg.connect(test_database_url) as connection:
            connection.execute("DELETE FROM answer_sheet_templates WHERE id = %s", (template_id,))


def test_persistent_omr_review_workflow_is_audited_and_never_creates_grades(
    test_database_url, monkeypatch, tmp_path
):
    import hashlib
    import json

    monkeypatch.setattr("backend.app.auth.settings.database_url", test_database_url)
    monkeypatch.setattr("backend.app.routes.settings.database_url", test_database_url)
    monkeypatch.setattr("backend.app.routes.settings.answer_sheet_storage_dir", tmp_path)

    faculty_code = f"OMR-{uuid.uuid4().hex[:10]}"
    username = f"omr-review-{uuid.uuid4().hex}"
    password = "synthetic-omr-review-password"
    student_code = f"OMR-STU-{uuid.uuid4().hex[:10]}"
    scan_bytes = b"synthetic OMR scan bytes for integration test"
    scan_name = f"{uuid.uuid4().hex}.png"
    (tmp_path / scan_name).write_bytes(scan_bytes)

    layout = {
        "coordinate_system": "normalized",
        "page": {"width_mm": 210.0, "height_mm": 297.0},
        "fiducials": [
            {"id": "tl", "roi": [0.01, 0.01, 0.025, 0.025]},
            {"id": "tr", "roi": [0.965, 0.01, 0.025, 0.025]},
            {"id": "bl", "roi": [0.01, 0.965, 0.025, 0.025]},
            {"id": "br", "roi": [0.965, 0.965, 0.025, 0.025]},
        ],
        "identity": {"qr_roi": [0.80, 0.05, 0.12, 0.12]},
        "questions": [
            {"question_no": number, "options": {
                "A": [0.10, 0.20 + number * 0.08, 0.025, 0.025],
                "B": [0.15, 0.20 + number * 0.08, 0.025, 0.025],
                "C": [0.20, 0.20 + number * 0.08, 0.025, 0.025],
            }} for number in range(1, 4)
        ],
    }
    layout_hash = hashlib.sha256(
        json.dumps(layout, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    image_hash = hashlib.sha256(scan_bytes).hexdigest()

    with psycopg.connect(test_database_url) as connection:
        faculty_id = connection.execute(
            "INSERT INTO faculties (code, name_ar) VALUES (%s, %s) RETURNING id",
            (faculty_code, "كلية اختبار OMR"),
        ).fetchone()[0]
        student_id = connection.execute(
            """INSERT INTO students (student_code, full_name, faculty_id)
               VALUES (%s, %s, %s) RETURNING id""",
            (student_code, "طالب اصطناعي لاختبار OMR", faculty_id),
        ).fetchone()[0]
        user_id = connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role)
               VALUES (%s, %s, %s, 'super_admin') RETURNING id""",
            (username, hash_password(password), "Synthetic OMR Reviewer"),
        ).fetchone()[0]
        template_id = connection.execute(
            """INSERT INTO answer_sheet_templates
               (template_code, version, display_name, page_width_mm, page_height_mm,
                orientation, reference_dpi, layout, layout_sha256, status,
                created_by, approved_by, approved_at)
               VALUES (%s, 1, %s, 210, 297, 'portrait', 300, %s, %s, 'approved',
                       %s, %s, NOW()) RETURNING id""",
            (f"OMR-TPL-{uuid.uuid4().hex[:8]}", "Synthetic OMR template",
             psycopg.types.json.Jsonb(layout), layout_hash, user_id, user_id),
        ).fetchone()[0]
        exam_id = connection.execute(
            """INSERT INTO exams
               (faculty_id, course_name, exam_title, exam_date, duration_minutes,
                total_marks, question_count, answer_key, answer_sheet_template_id, status)
               VALUES (%s, %s, %s, CURRENT_DATE, 60, 3, 3, %s, %s, 'open')
               RETURNING id""",
            (faculty_id, "Synthetic OMR course", "Synthetic OMR workflow",
             psycopg.types.json.Jsonb({"1": "A", "2": "B", "3": "C"}), template_id),
        ).fetchone()[0]
        sheet_id = connection.execute(
            """INSERT INTO answer_sheets
               (exam_id, student_id, image_storage_key, image_sha256, template_id,
                status, identity_verified_at, received_at)
               VALUES (%s, %s, %s, %s, %s, 'received', NOW(), NOW())
               RETURNING id""",
            (exam_id, student_id, scan_name, image_hash, template_id),
        ).fetchone()[0]

    def fake_analyze_image(*args, **kwargs):
        registered_out = kwargs.get("registered_out")
        if registered_out is not None:
            Path(registered_out).write_bytes(b"synthetic registered preview")
        return [
            {"question_no": 1, "predicted_answer": "A", "confidence": 0.99,
             "status": "ANSWER", "review_reason": None, "seat_number": "1234",
             "form_number": "A", "identity_status": "OK"},
            {"question_no": 2, "predicted_answer": None, "confidence": 0.51,
             "status": "MULTIPLE", "review_reason": "multiple_marks", "seat_number": "1234",
             "form_number": "A", "identity_status": "OK"},
            {"question_no": 3, "predicted_answer": None, "confidence": 0.12,
             "status": "BLANK", "review_reason": "no_mark", "seat_number": "1234",
             "form_number": "A", "identity_status": "OK"},
        ]

    monkeypatch.setattr("backend.app.routes.analyze_image", fake_analyze_image)

    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/token",
            data={"username": username, "password": password},
        )
        assert login.status_code == 200, login.text
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        registered_preview = client.get(
            f"/api/v1/answer-sheets/{sheet_id}/registered-scan", headers=headers
        )
        assert registered_preview.status_code == 200, registered_preview.text
        assert registered_preview.headers["content-type"].startswith("image/png")
        assert registered_preview.content == b"synthetic registered preview"

        run_response = client.post(
            f"/api/v1/answer-sheets/{sheet_id}/omr-runs", headers=headers
        )
        assert run_response.status_code == 201, run_response.text
        run_data = run_response.json()
        assert run_data["processing_status"] == "review_required"
        assert run_data["question_count"] == 3
        assert run_data["persisted"] is True
        assert run_data["grades_created"] is False
        assert run_data["detected_seat_number"] == "1234"
        assert run_data["detected_form_number"] == "A"
        assert run_data["identity_status"] == "OK"
        run_id = run_data["run_id"]

        received = client.get(
            f"/api/v1/exams/{exam_id}/received-answer-sheets", headers=headers
        )
        assert received.status_code == 200, received.text
        assert received.json()["items"][0]["detected_seat_number"] == "1234"
        assert received.json()["items"][0]["detected_form_number"] == "A"
        assert received.json()["items"][0]["identity_status"] == "OK"

        queue = client.get(
            f"/api/v1/exams/{exam_id}/omr-review-queue", headers=headers
        )
        assert queue.status_code == 200, queue.text
        assert [item["question_number"] for item in queue.json()["items"]] == [2, 3]

        with psycopg.connect(test_database_url) as connection:
            answer_result_id = connection.execute(
                """SELECT id FROM omr_question_results
                   WHERE run_id=%s AND question_number=1""", (run_id,)
            ).fetchone()[0]
            multiple_result_id = connection.execute(
                """SELECT id FROM omr_question_results
                   WHERE run_id=%s AND question_number=2""", (run_id,)
            ).fetchone()[0]
            blank_result_id = connection.execute(
                """SELECT id FROM omr_question_results
                   WHERE run_id=%s AND question_number=3""", (run_id,)
            ).fetchone()[0]

        accepted = client.post(
            f"/api/v1/omr-question-results/{answer_result_id}/review",
            headers=headers, json={"decision": "accepted", "note": "clear mark"},
        )
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()["reviewed_answer"] == "A"

        invalid = client.post(
            f"/api/v1/omr-question-results/{multiple_result_id}/review",
            headers=headers, json={"decision": "corrected", "answer": "Z"},
        )
        assert invalid.status_code == 422

        corrected = client.post(
            f"/api/v1/omr-question-results/{multiple_result_id}/review",
            headers=headers, json={"decision": "corrected", "answer": "C",
                                   "note": "human visual verification"},
        )
        assert corrected.status_code == 200, corrected.text
        corrected_again = client.post(
            f"/api/v1/omr-question-results/{multiple_result_id}/review",
            headers=headers, json={"decision": "corrected", "answer": "B",
                                   "note": "second reviewer correction"},
        )
        assert corrected_again.status_code == 200, corrected_again.text

        marked_blank = client.post(
            f"/api/v1/omr-question-results/{blank_result_id}/review",
            headers=headers, json={"decision": "marked_blank", "note": "confirmed blank"},
        )
        assert marked_blank.status_code == 200, marked_blank.text
        assert marked_blank.json()["reviewed_answer"] is None

        metrics_response = client.get(
            f"/api/v1/exams/{exam_id}/omr-quality-summary", headers=headers
        )
        assert metrics_response.status_code == 200, metrics_response.text
        metrics = metrics_response.json()["metrics"]
        assert metrics["total_questions"] == 3
        assert metrics["machine_answer_count"] == 1
        assert metrics["pending_review_count"] == 0
        assert metrics["reviewed_count"] == 3
        assert metrics["accepted_count"] == 1
        assert metrics["corrected_count"] == 1
        assert metrics["marked_blank_count"] == 1
        assert metrics["changed_count"] == 1
        assert metrics["unchanged_count"] == 2
        assert metrics["reviewed_agreement_rate"] == 0.6667
        assert "ليست قياسًا معتمدًا" in metrics["interpretation_note"]

        final_queue = client.get(
            f"/api/v1/exams/{exam_id}/omr-review-queue", headers=headers
        )
        assert final_queue.status_code == 200
        assert final_queue.json()["count"] == 0
        assert final_queue.json()["pending_count"] == 0
        assert final_queue.json()["reviewed_count"] == 2
        assert final_queue.json()["total_flagged_count"] == 2
        history_by_question = {
            item["question_number"]: item for item in final_queue.json()["items"]
        }
        assert history_by_question[2]["reviewed_answer"] == "B"
        assert history_by_question[2]["last_review_decision"] == "corrected"
        assert history_by_question[2]["last_previous_answer"] == "C"
        assert history_by_question[2]["last_new_answer"] == "B"
        assert history_by_question[3]["reviewed_answer"] == ""
        assert history_by_question[3]["last_review_decision"] == "marked_blank"

        received = client.get(
            f"/api/v1/exams/{exam_id}/received-answer-sheets", headers=headers
        )
        assert received.status_code == 200, received.text
        assert received.json()["items"][0]["received_at"] is not None

    with psycopg.connect(test_database_url) as connection:
        run_status = connection.execute(
            "SELECT processing_status FROM omr_processing_runs WHERE id=%s",
            (run_id,),
        ).fetchone()[0]
        results = connection.execute(
            """SELECT question_number, reviewed_answer, reviewed_by, reviewed_at, review_note
               FROM omr_question_results WHERE run_id=%s ORDER BY question_number""",
            (run_id,),
        ).fetchall()
        events = connection.execute(
            """SELECT previous_answer, new_answer, decision, note
               FROM omr_review_events WHERE question_result_id=%s ORDER BY id""",
            (multiple_result_id,),
        ).fetchall()
        grades = connection.execute(
            "SELECT COUNT(*) FROM exam_results WHERE exam_id=%s", (exam_id,)
        ).fetchone()[0]

    assert run_status == "completed"
    assert results[0][1] == "A" and results[0][2] == user_id and results[0][3] is not None
    assert results[1][1] == "B" and results[1][2] == user_id and results[1][3] is not None
    assert results[1][4] == "second reviewer correction"
    assert results[2][1] == "" and results[2][2] == user_id and results[2][3] is not None
    assert events == [
        (None, "C", "corrected", "human visual verification"),
        ("C", "B", "corrected", "second reviewer correction"),
    ]
    assert grades == 0



def test_scanner_session_lifecycle_is_scoped_audited_and_counted(test_database_url, monkeypatch, tmp_path):
    monkeypatch.setattr("backend.app.auth.settings.database_url", test_database_url)
    monkeypatch.setattr("backend.app.routes.settings.database_url", test_database_url)
    monkeypatch.setattr("backend.app.routes.settings.answer_sheet_storage_dir", tmp_path)
    faculty_code = f"SCAN-{uuid.uuid4().hex[:10]}"
    username = f"scanner-admin-{uuid.uuid4().hex}"
    password = "synthetic-scanner-session-password"
    with psycopg.connect(test_database_url) as connection:
        faculty_id = connection.execute(
            "INSERT INTO faculties (code, name_ar) VALUES (%s, %s) RETURNING id",
            (faculty_code, "كلية اختبار جلسات المسح"),
        ).fetchone()[0]
        student_id = connection.execute(
            """INSERT INTO students (student_code, full_name, faculty_id)
               VALUES (%s, %s, %s) RETURNING id""",
            (f"SCN-STU-{uuid.uuid4().hex[:10]}", "Synthetic Scanner Student", faculty_id),
        ).fetchone()[0]
        post_close_student_id = connection.execute(
            """INSERT INTO students (student_code, full_name, faculty_id)
               VALUES (%s, %s, %s) RETURNING id""",
            (f"SCN-CLOSED-{uuid.uuid4().hex[:10]}", "Synthetic Post-Close Student", faculty_id),
        ).fetchone()[0]
        user_id = connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role)
               VALUES (%s, %s, %s, 'super_admin') RETURNING id""",
            (username, hash_password(password), "Scanner Session Test Admin"),
        ).fetchone()[0]
        exam_id = connection.execute(
            """INSERT INTO exams
               (faculty_id, course_name, exam_title, exam_date, duration_minutes,
                total_marks, question_count, status)
               VALUES (%s, %s, %s, CURRENT_DATE, 60, 20, 20, 'open')
               RETURNING id""",
            (faculty_id, "Synthetic scanner course", "Synthetic scanner session exam"),
        ).fetchone()[0]
        connection.execute(
            "INSERT INTO exam_enrollments (exam_id, student_id) VALUES (%s, %s)",
            (exam_id, student_id),
        )
        connection.execute(
            "INSERT INTO exam_enrollments (exam_id, student_id) VALUES (%s, %s)",
            (exam_id, post_close_student_id),
        )

    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/token",
            data={"username": username, "password": password},
        )
        assert login.status_code == 200, login.text
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        created = client.post(
            f"/api/v1/exams/{exam_id}/scan-sessions",
            headers=headers,
            json={
                "scanner_code": "SCN-TEST-01",
                "scanner_model": "Synthetic Scanner Model",
                "source_device": "Lab station A",
            },
        )
        assert created.status_code == 201, created.text
        session = created.json()
        assert session["status"] == "active"
        assert session["scanner_code"] == "SCN-TEST-01"
        assert session["scanner_model"] == "Synthetic Scanner Model"
        assert session["total_pages"] == 0
        assert session["accepted_pages"] == 0
        assert session["rejected_pages"] == 0
        assert session["failed_pages"] == 0
        session_id = session["id"]

        listed = client.get(
            f"/api/v1/exams/{exam_id}/scan-sessions", headers=headers
        )
        assert listed.status_code == 200, listed.text
        assert listed.json()["count"] == 1
        assert listed.json()["items"][0]["id"] == session_id

        issued = client.post(
            f"/api/v1/exams/{exam_id}/answer-sheet-identities",
            headers=headers,
            json={"student_id": str(student_id)},
        )
        assert issued.status_code == 201, issued.text
        qr_code = Image.open(
            io.BytesIO(base64.b64decode(issued.json()["qr_code_png_base64"]))
        ).convert("RGB")
        paper = Image.new("RGB", (1200, 1600), "white")
        paper.paste(qr_code, (80, 80))
        scan_buffer = io.BytesIO()
        paper.save(scan_buffer, format="PNG")
        scan = scan_buffer.getvalue()

        accepted_upload = client.post(
            f"/api/v1/exams/{exam_id}/answer-sheets/intake",
            headers=headers,
            data={"scan_batch_id": session_id},
            files={"file": ("session-scan.png", scan, "image/png")},
        )
        assert accepted_upload.status_code == 201, accepted_upload.text
        assert accepted_upload.json()["status"] == "received"

        duplicate_upload = client.post(
            f"/api/v1/exams/{exam_id}/answer-sheets/intake",
            headers=headers,
            data={"scan_batch_id": session_id},
            files={"file": ("duplicate-scan.png", scan, "image/png")},
        )
        assert duplicate_upload.status_code == 409

        details = client.get(
            f"/api/v1/scan-sessions/{session_id}", headers=headers
        )
        assert details.status_code == 200, details.text
        assert details.json()["session"]["operator_id"] == str(user_id)
        assert details.json()["sheet_count"] == 1
        assert details.json()["session"]["total_pages"] == 2
        assert details.json()["session"]["accepted_pages"] == 1
        assert details.json()["session"]["rejected_pages"] == 1
        assert details.json()["sheets"][0]["answer_sheet_id"] == issued.json()["answer_sheet_id"]
        session_events = details.json()["events"]
        events_by_action = {event["action"]: event for event in session_events}
        assert {
            "scanner_session.started",
            "answer_sheet.received",
            "scanner_page.rejected",
        } <= set(events_by_action)
        assert events_by_action["scanner_page.rejected"]["reason_code"] == "http_409"
        assert events_by_action["answer_sheet.received"]["actor_name"] == "Scanner Session Test Admin"
        assert details.json()["events_truncated"] is False

        report = client.get(
            f"/api/v1/scan-sessions/{session_id}/report.csv", headers=headers
        )
        assert report.status_code == 200, report.text
        assert "text/csv" in report.headers["content-type"]
        assert "إجمالي محاولات الصفحات".encode("utf-8") in report.content
        assert b"scanner_session.started" in report.content
        assert b"scanner_page.rejected" in report.content
        assert b"http_409" in report.content

        aggregate = client.get(
            f"/api/v1/exams/{exam_id}/scan-sessions/aggregate", headers=headers
        )
        assert aggregate.status_code == 200, aggregate.text
        aggregate_data = aggregate.json()
        assert aggregate_data["summary"] == {
            "sessions": 1, "attempts": 2, "accepted": 1,
            "rejected": 1, "failed": 0, "unclassified": 0,
            "counter_mismatch_sessions": 0, "counter_mismatch_pages": 0,
        }
        assert aggregate_data["percentages_of_attempts"]["accepted"] == 50.0
        assert aggregate_data["percentages_of_attempts"]["rejected"] == 50.0
        assert aggregate_data["session_status_counts"] == {"active": 1}
        assert aggregate_data["reason_distribution"] == [
            {"type": "رفض", "reason_code": "http_409", "count": 1}
        ]
        assert aggregate_data["scanner_comparison"][0]["scanner_code"] == "SCN-TEST-01"
        assert aggregate_data["scanner_comparison"][0]["attempts"] == 2
        assert aggregate_data["scanner_comparison"][0]["audited_reject_fail_events"] == 1

        aggregate_csv = client.get(
            f"/api/v1/exams/{exam_id}/scan-sessions/aggregate.csv", headers=headers
        )
        assert aggregate_csv.status_code == 200, aggregate_csv.text
        assert aggregate_csv.content.startswith(bytes([239, 187, 191]))
        assert "التقرير التجميعي".encode("utf-8") in aggregate_csv.content
        assert b"SCN-TEST-01" in aggregate_csv.content

        completed = client.post(
            f"/api/v1/scan-sessions/{session_id}/complete", headers=headers
        )
        assert completed.status_code == 200, completed.text
        assert completed.json()["status"] == "completed"
        assert completed.json()["completed_at"] is not None

        repeated = client.post(
            f"/api/v1/scan-sessions/{session_id}/complete", headers=headers
        )
        assert repeated.status_code == 409

        post_close_identity = client.post(
            f"/api/v1/exams/{exam_id}/answer-sheet-identities",
            headers=headers,
            json={"student_id": str(post_close_student_id)},
        )
        assert post_close_identity.status_code == 201, post_close_identity.text
        post_close_qr = Image.open(
            io.BytesIO(base64.b64decode(post_close_identity.json()["qr_code_png_base64"]))
        ).convert("RGB")
        post_close_paper = Image.new("RGB", (1200, 1600), "white")
        post_close_paper.paste(post_close_qr, (80, 80))
        post_close_buffer = io.BytesIO()
        post_close_paper.save(post_close_buffer, format="PNG")
        rejected_after_close = client.post(
            f"/api/v1/exams/{exam_id}/answer-sheets/intake",
            headers=headers,
            data={"scan_batch_id": session_id},
            files={"file": ("post-close.png", post_close_buffer.getvalue(), "image/png")},
        )
        assert rejected_after_close.status_code == 409

    with psycopg.connect(test_database_url) as connection:
        post_close_sheet = connection.execute(
            "SELECT status, received_at FROM answer_sheets WHERE id = %s",
            (post_close_identity.json()["answer_sheet_id"],),
        ).fetchone()
        assert post_close_sheet == ("issued", None)
        stored = connection.execute(
            """SELECT status, scanner_code, scanner_model, total_pages,
                      accepted_pages, rejected_pages, failed_pages, completed_at
               FROM scan_batches WHERE id = %s""",
            (session_id,),
        ).fetchone()
        audit_actions = connection.execute(
            """SELECT action FROM audit_logs
               WHERE entity_type = 'scan_batch' AND entity_id = %s
               ORDER BY created_at""",
            (session_id,),
        ).fetchall()
        rejected_event = connection.execute(
            """SELECT details FROM audit_logs
               WHERE entity_type = 'scan_batch' AND entity_id = %s
                 AND action = 'scanner_page.rejected'""",
            (session_id,),
        ).fetchone()
    assert stored == (
        "completed", "SCN-TEST-01", "Synthetic Scanner Model",
        2, 1, 1, 0, stored[-1],
    )
    assert stored[-1] is not None
    assert [row[0] for row in audit_actions] == [
        "scanner_session.started",
        "scanner_page.rejected",
        "scanner_session.completed",
    ]
    assert rejected_event[0]["reason_code"] == "http_409"
    assert rejected_event[0]["total_pages"] == 2
    assert rejected_event[0]["rejected_pages"] == 1
    assert rejected_event[0]["failed_pages"] == 0


def test_exam_enrollment_is_faculty_scoped_idempotent_and_audited(
    test_database_url, monkeypatch
):
    monkeypatch.setattr("backend.app.auth.settings.database_url", test_database_url)
    with psycopg.connect(test_database_url) as connection:
        faculty_id = connection.execute(
            "INSERT INTO faculties (code, name_ar) VALUES (%s, %s) RETURNING id",
            (f"F-{uuid.uuid4().hex[:12]}", "كلية تسجيل اصطناعية"),
        ).fetchone()[0]
        other_faculty_id = connection.execute(
            "INSERT INTO faculties (code, name_ar) VALUES (%s, %s) RETURNING id",
            (f"F-{uuid.uuid4().hex[:12]}", "كلية أخرى اصطناعية"),
        ).fetchone()[0]
        student_ids = [
            connection.execute(
                """INSERT INTO students (student_code, full_name, faculty_id)
                   VALUES (%s, %s, %s) RETURNING id""",
                (f"SYN-{uuid.uuid4().hex[:12]}", f"Student {i}", faculty_id),
            ).fetchone()[0]
            for i in range(2)
        ]
        other_student_id = connection.execute(
            """INSERT INTO students (student_code, full_name, faculty_id)
               VALUES (%s, %s, %s) RETURNING id""",
            (f"SYN-{uuid.uuid4().hex[:12]}", "Other Faculty Student", other_faculty_id),
        ).fetchone()[0]
        username = f"synthetic-{uuid.uuid4().hex}"
        password = "synthetic-enrollment-password"
        user_id = connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role)
               VALUES (%s, %s, %s, 'super_admin') RETURNING id""",
            (username, hash_password(password), "Synthetic Enrollment Admin"),
        ).fetchone()[0]
        exam_id = connection.execute(
            """INSERT INTO exams
                   (faculty_id, course_name, exam_title, exam_date, duration_minutes,
                    total_marks, question_count, status)
               VALUES (%s, 'Course', 'Enrollment Test', CURRENT_DATE, 60, 10, 2, 'approved')
               RETURNING id""",
            (faculty_id,),
        ).fetchone()[0]

    with TestClient(app) as client:
        login = client.post("/api/v1/auth/token", data={"username": username, "password": password})
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        cross_faculty = client.post(
            f"/api/v1/exams/{exam_id}/enrollments",
            headers=headers,
            json={"student_ids": [str(student_ids[0]), str(other_student_id)]},
        )
        assert cross_faculty.status_code == 422
        assert client.post(
            f"/api/v1/exams/{exam_id}/enrollments",
            headers=headers,
            json={"student_ids": [str(student_ids[0]), str(student_ids[0])]},
        ).status_code == 422
        enrolled = client.post(
            f"/api/v1/exams/{exam_id}/enrollments",
            headers=headers,
            json={"student_ids": [str(x) for x in student_ids]},
        )
        assert enrolled.status_code == 200
        assert enrolled.json()["newly_enrolled_count"] == 2
        repeated = client.post(
            f"/api/v1/exams/{exam_id}/enrollments",
            headers=headers,
            json={"student_ids": [str(x) for x in student_ids]},
        )
        assert repeated.status_code == 200
        assert repeated.json()["newly_enrolled_count"] == 0
        assert repeated.json()["already_enrolled_count"] == 2
        listing = client.get(f"/api/v1/exams/{exam_id}/enrollments", headers=headers)
        assert listing.status_code == 200
        assert len(listing.json()["items"]) == 2

    with psycopg.connect(test_database_url) as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM exam_enrollments WHERE exam_id = %s AND status = 'enrolled'",
            (exam_id,),
        ).fetchone()[0]
        audit = connection.execute(
            """SELECT details FROM audit_logs
               WHERE actor_id = %s AND action = 'exam.students.enrolled'
               ORDER BY created_at DESC LIMIT 1""",
            (user_id,),
        ).fetchone()[0]
    assert count == 2
    assert audit["newly_enrolled_count"] == 0



def test_omr_grading_requires_completed_run_and_resolved_review_queue(test_database_url, monkeypatch):
    from psycopg.types.json import Jsonb

    monkeypatch.setattr("backend.app.auth.settings.database_url", test_database_url)
    with psycopg.connect(test_database_url) as connection:
        faculty_id = connection.execute(
            "INSERT INTO faculties (code, name_ar) VALUES (%s, %s) RETURNING id",
            (f"F-{uuid.uuid4().hex[:12]}", "كلية OMR اصطناعية"),
        ).fetchone()[0]
        student_id = connection.execute(
            """INSERT INTO students (student_code, full_name, faculty_id)
               VALUES (%s, %s, %s) RETURNING id""",
            (f"OMR-{uuid.uuid4().hex[:12]}", "طالب OMR اصطناعي", faculty_id),
        ).fetchone()[0]
        grader_username = f"omr-grader-{uuid.uuid4().hex}"
        grader_password = "synthetic-omr-grader-password"
        grader_id = connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role)
               VALUES (%s, %s, %s, 'super_admin') RETURNING id""",
            (grader_username, hash_password(grader_password), "OMR Grade Preparer"),
        ).fetchone()[0]
        reviewer_username = f"omr-reviewer-{uuid.uuid4().hex}"
        reviewer_password = "synthetic-review-password"
        reviewer_id = connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role, faculty_id)
               VALUES (%s, %s, %s, 'reviewer', %s) RETURNING id""",
            (reviewer_username, hash_password(reviewer_password), "OMR Reviewer", faculty_id),
        ).fetchone()[0]
        layout = {
            "questions": [
                {"question_no": 1, "options": ["A", "B", "C", "D"]},
                {"question_no": 2, "options": ["A", "B", "C", "D"]},
            ]
        }
        template_id = connection.execute(
            """INSERT INTO answer_sheet_templates
               (template_code, version, display_name, page_width_mm, page_height_mm,
                orientation, reference_dpi, layout, layout_sha256, status,
                created_by, approved_by, approved_at)
               VALUES (%s, 1, %s, 210, 297, 'portrait', 300, %s, %s,
                       'approved', %s, %s, NOW()) RETURNING id""",
            (f"OMR-{uuid.uuid4().hex[:8]}", "Synthetic OMR template",
             Jsonb(layout), "a" * 64, grader_id, grader_id),
        ).fetchone()[0]
        exam_id = connection.execute(
            """INSERT INTO exams
               (faculty_id, course_name, exam_title, exam_date, duration_minutes,
                total_marks, question_count, answer_key, status, answer_sheet_template_id)
               VALUES (%s, 'OMR Course', 'OMR Integration Exam', CURRENT_DATE,
                       60, 10, 2, %s, 'closed', %s) RETURNING id""",
            (faculty_id, Jsonb({"1": "B", "2": "A"}), template_id),
        ).fetchone()[0]
        connection.execute(
            "INSERT INTO exam_question_marks (exam_id, question_number, marks) VALUES (%s, 1, 5), (%s, 2, 5)",
            (exam_id, exam_id),
        )
        connection.execute(
            "INSERT INTO exam_enrollments (exam_id, student_id) VALUES (%s, %s)",
            (exam_id, student_id),
        )
        sheet_id = connection.execute(
            """INSERT INTO answer_sheets (exam_id, student_id, template_id, status)
               VALUES (%s, %s, %s, 'received') RETURNING id""",
            (exam_id, student_id, template_id),
        ).fetchone()[0]
        run_id = connection.execute(
            """INSERT INTO omr_processing_runs
               (answer_sheet_id, template_id, template_layout_sha256, image_sha256,
                engine_version, processing_status, question_count, started_by, completed_at)
               VALUES (%s, %s, %s, %s, 'synthetic-test-v1', 'review_required', 2, %s, NOW())
               RETURNING id""",
            (sheet_id, template_id, "a" * 64, "b" * 64, grader_id),
        ).fetchone()[0]
        question_one_id = connection.execute(
            """INSERT INTO omr_question_results
               (run_id, question_number, predicted_answer, confidence, result_status)
               VALUES (%s, 1, 'B', 0.99, 'ANSWER') RETURNING id""",
            (run_id,),
        ).fetchone()[0]
        question_two_id = connection.execute(
            """INSERT INTO omr_question_results
               (run_id, question_number, predicted_answer, confidence, result_status, review_reason)
               VALUES (%s, 2, NULL, 0.50, 'MULTIPLE', 'Synthetic ambiguous marks') RETURNING id""",
            (run_id,),
        ).fetchone()[0]

    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/token",
            data={"username": grader_username, "password": grader_password},
        )
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        pending = client.post(f"/api/v1/exams/{exam_id}/omr-grades", headers=headers)
        assert pending.status_code == 409

        with psycopg.connect(test_database_url) as connection:
            connection.execute(
                "UPDATE omr_processing_runs SET processing_status='completed' WHERE id=%s",
                (run_id,),
            )
        unresolved = client.post(f"/api/v1/exams/{exam_id}/omr-grades", headers=headers)
        assert unresolved.status_code == 409
        assert unresolved.json()["detail"] == "Question 2 still requires human review"

        reviewer_login = client.post(
            "/api/v1/auth/token",
            data={"username": reviewer_username, "password": reviewer_password},
        )
        assert reviewer_login.status_code == 200, reviewer_login.text
        reviewer_headers = {
            "Authorization": f"Bearer {reviewer_login.json()['access_token']}"
        }
        review = client.post(
            f"/api/v1/omr-question-results/{question_two_id}/review",
            headers=reviewer_headers,
            json={
                "decision": "corrected",
                "answer": "A",
                "note": "Synthetic integration-test human verification",
            },
        )
        assert review.status_code == 200, review.text
        assert review.json()["reviewed_answer"] == "A"
        assert review.json()["grades_created"] is False

        prepared = client.post(f"/api/v1/exams/{exam_id}/omr-grades", headers=headers)
        assert prepared.status_code == 201
        assert prepared.json()["created_count"] == 1
        assert prepared.json()["published"] is False
        results = client.get(
            f"/api/v1/exams/{exam_id}/results?status=draft",
            headers=headers,
        )
        assert results.status_code == 200
        assert len(results.json()["items"]) == 1
        assert results.json()["items"][0]["score"] == 10

    with psycopg.connect(test_database_url) as connection:
        result = connection.execute(
            """SELECT score, workflow_status, prepared_by, published_at
               FROM exam_results WHERE exam_id=%s AND student_id=%s""",
            (exam_id, student_id),
        ).fetchone()
        sheet_status = connection.execute(
            "SELECT status FROM answer_sheets WHERE id=%s", (sheet_id,)
        ).fetchone()[0]
        scan_provenance = connection.execute(
            """SELECT question_number, detected_answer, reviewed_answer,
                      reviewed_by, is_ambiguous
               FROM scanned_answers WHERE answer_sheet_id=%s ORDER BY question_number""",
            (sheet_id,),
        ).fetchall()
    assert result[0] == Decimal("10.00")
    assert result[1] == "draft"
    assert result[2] == grader_id
    assert result[3] is None
    assert sheet_status == "reviewed"
    assert [(row[0], row[1], row[2], row[3], row[4]) for row in scan_provenance] == [
        (1, "B", None, None, False),
        (2, None, "A", reviewer_id, True),
    ]



def test_results_csv_export_requires_publication_and_admin_role(test_database_url, monkeypatch):
    monkeypatch.setattr("backend.app.auth.settings.database_url", test_database_url)
    with psycopg.connect(test_database_url) as connection:
        faculty_id = connection.execute(
            "INSERT INTO faculties (code, name_ar) VALUES (%s, %s) RETURNING id",
            (f"F-{uuid.uuid4().hex[:12]}", "كلية تصدير اصطناعية"),
        ).fetchone()[0]
        student_id = connection.execute(
            """INSERT INTO students (student_code, full_name, faculty_id)
               VALUES (%s, %s, %s) RETURNING id""",
            (f"EXP-{uuid.uuid4().hex[:12]}", "طالب اختبار التصدير", faculty_id),
        ).fetchone()[0]
        admin_password = "synthetic-export-admin-password"
        admin_id = connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role)
               VALUES (%s, %s, %s, 'super_admin') RETURNING id""",
            (f"export-admin-{uuid.uuid4().hex}", hash_password(admin_password), "Export Admin"),
        ).fetchone()[0]
        reviewer_password = "synthetic-export-reviewer-password"
        reviewer_username = f"export-reviewer-{uuid.uuid4().hex}"
        connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role, faculty_id)
               VALUES (%s, %s, %s, 'reviewer', %s)""",
            (reviewer_username, hash_password(reviewer_password), "Export Reviewer", faculty_id),
        )
        exam_id = connection.execute(
            """INSERT INTO exams
               (faculty_id, course_name, exam_title, exam_date, duration_minutes,
                total_marks, question_count, status)
               VALUES (%s, 'Export Course', 'Export Test Exam', CURRENT_DATE, 60, 20, 2, 'closed')
               RETURNING id""",
            (faculty_id,),
        ).fetchone()[0]
        connection.execute(
            "INSERT INTO exam_enrollments (exam_id, student_id) VALUES (%s, %s)",
            (exam_id, student_id),
        )
        sheet_id = connection.execute(
            """INSERT INTO answer_sheets (exam_id, student_id, status)
               VALUES (%s, %s, 'graded') RETURNING id""",
            (exam_id, student_id),
        ).fetchone()[0]
        connection.execute(
            """INSERT INTO exam_results
               (answer_sheet_id, student_id, exam_id, score, max_score, grading_version,
                workflow_status, prepared_by, prepared_at)
               VALUES (%s, %s, %s, 15, 20, 'test-v1', 'draft', %s, NOW())""",
            (sheet_id, student_id, exam_id, admin_id),
        )
        admin_username = connection.execute(
            "SELECT username FROM users WHERE id=%s", (admin_id,)
        ).fetchone()[0]

    with TestClient(app) as client:
        admin_login = client.post(
            "/api/v1/auth/token",
            data={"username": admin_username, "password": admin_password},
        )
        admin_headers = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}
        blocked = client.get(
            f"/api/v1/exams/{exam_id}/results/export.csv", headers=admin_headers
        )
        assert blocked.status_code == 409

        reviewer_login = client.post(
            "/api/v1/auth/token",
            data={"username": reviewer_username, "password": reviewer_password},
        )
        reviewer_headers = {"Authorization": f"Bearer {reviewer_login.json()['access_token']}"}
        forbidden = client.get(
            f"/api/v1/exams/{exam_id}/results/export.csv", headers=reviewer_headers
        )
        assert forbidden.status_code == 403

        with psycopg.connect(test_database_url) as connection:
            connection.execute("UPDATE exams SET status='published' WHERE id=%s", (exam_id,))
            connection.execute(
                """UPDATE exam_results
                   SET workflow_status='published', published_by=%s, published_at=NOW()
                   WHERE exam_id=%s""",
                (admin_id, exam_id),
            )

        exported = client.get(
            f"/api/v1/exams/{exam_id}/results/export.csv", headers=admin_headers
        )
        assert exported.status_code == 200
        assert exported.headers["content-type"].startswith("text/csv")
        assert "attachment;" in exported.headers["content-disposition"]
        assert exported.content.startswith(b"\xef\xbb\xbf")
        assert "طالب اختبار التصدير" in exported.content.decode("utf-8-sig")
        assert "75.00" in exported.content.decode("utf-8-sig")

    with psycopg.connect(test_database_url) as connection:
        audit = connection.execute(
            """SELECT details FROM audit_logs
               WHERE actor_id=%s AND action='exam.results.exported'
                 AND entity_id=%s ORDER BY created_at DESC LIMIT 1""",
            (admin_id, exam_id),
        ).fetchone()
    assert audit is not None
    assert audit[0]["format"] == "csv"
    assert audit[0]["row_count"] == 1



def test_publication_rejects_approved_result_for_unenrolled_student(test_database_url, monkeypatch):
    monkeypatch.setattr("backend.app.auth.settings.database_url", test_database_url)
    with psycopg.connect(test_database_url) as connection:
        faculty_id = connection.execute(
            "INSERT INTO faculties (code, name_ar) VALUES (%s, %s) RETURNING id",
            (f"F-{uuid.uuid4().hex[:12]}", "كلية اختبار النشر"),
        ).fetchone()[0]
        enrolled_student_id = connection.execute(
            """INSERT INTO students (student_code, full_name, faculty_id)
               VALUES (%s, %s, %s) RETURNING id""",
            (f"ENR-{uuid.uuid4().hex[:12]}", "طالب مسجل", faculty_id),
        ).fetchone()[0]
        unregistered_student_id = connection.execute(
            """INSERT INTO students (student_code, full_name, faculty_id)
               VALUES (%s, %s, %s) RETURNING id""",
            (f"UNR-{uuid.uuid4().hex[:12]}", "طالب غير مسجل", faculty_id),
        ).fetchone()[0]
        publisher_password = "synthetic-publisher-password"
        publisher_username = f"publisher-{uuid.uuid4().hex}"
        connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role)
               VALUES (%s, %s, %s, 'super_admin')""",
            (publisher_username, hash_password(publisher_password), "Publisher"),
        )
        approver_id = connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role)
               VALUES (%s, %s, %s, 'super_admin') RETURNING id""",
            (f"approver-{uuid.uuid4().hex}", hash_password("synthetic-approver-password"), "Approver"),
        ).fetchone()[0]
        exam_id = connection.execute(
            """INSERT INTO exams
               (faculty_id, course_name, exam_title, exam_date, duration_minutes,
                total_marks, question_count, status)
               VALUES (%s, 'Course', 'Publication Integrity Test', CURRENT_DATE, 60, 10, 1, 'closed')
               RETURNING id""",
            (faculty_id,),
        ).fetchone()[0]
        connection.execute(
            "INSERT INTO exam_enrollments (exam_id, student_id) VALUES (%s, %s)",
            (exam_id, enrolled_student_id),
        )
        sheet_id = connection.execute(
            """INSERT INTO answer_sheets (exam_id, student_id, status)
               VALUES (%s, %s, 'graded') RETURNING id""",
            (exam_id, unregistered_student_id),
        ).fetchone()[0]
        connection.execute(
            """INSERT INTO exam_results
               (answer_sheet_id, student_id, exam_id, score, max_score, grading_version,
                workflow_status, prepared_by, prepared_at, reviewed_by, reviewed_at,
                approved_by, approved_at)
               VALUES (%s, %s, %s, 8, 10, 'test-v1', 'approved',
                       %s, NOW(), %s, NOW(), %s, NOW())""",
            (sheet_id, unregistered_student_id, exam_id, approver_id, approver_id, approver_id),
        )

    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/token",
            data={"username": publisher_username, "password": publisher_password},
        )
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        response = client.post(
            f"/api/v1/exams/{exam_id}/publish-results",
            headers=headers,
        )
        assert response.status_code == 409
        assert response.json()["detail"]["unregistered_result_count"] == 1

    with psycopg.connect(test_database_url) as connection:
        status = connection.execute(
            "SELECT status FROM exams WHERE id=%s", (exam_id,)
        ).fetchone()[0]
        result_status = connection.execute(
            "SELECT workflow_status FROM exam_results WHERE exam_id=%s", (exam_id,)
        ).fetchone()[0]
    assert status == "closed"
    assert result_status == "approved"


def test_scanner_session_endpoints_reject_cross_faculty_access(test_database_url, monkeypatch):
    """A faculty administrator cannot create, list, inspect, or complete another faculty's scan session."""
    monkeypatch.setattr("backend.app.auth.settings.database_url", test_database_url)
    monkeypatch.setattr("backend.app.routes.settings.database_url", test_database_url)

    password = "synthetic-cross-faculty-password"
    super_username = f"scanner-root-{uuid.uuid4().hex}"
    faculty_username = f"scanner-faculty-{uuid.uuid4().hex}"

    with psycopg.connect(test_database_url) as connection:
        own_faculty_id = connection.execute(
            "INSERT INTO faculties (code, name_ar) VALUES (%s, %s) RETURNING id",
            (f"OWN-{uuid.uuid4().hex[:10]}", "كلية المستخدم الاصطناعية"),
        ).fetchone()[0]
        target_faculty_id = connection.execute(
            "INSERT INTO faculties (code, name_ar) VALUES (%s, %s) RETURNING id",
            (f"TGT-{uuid.uuid4().hex[:10]}", "كلية الامتحان الاصطناعية"),
        ).fetchone()[0]
        connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role)
               VALUES (%s, %s, %s, 'super_admin')""",
            (super_username, hash_password(password), "Synthetic Root Operator"),
        )
        connection.execute(
            """INSERT INTO users
                   (username, password_hash, full_name, role, faculty_id)
               VALUES (%s, %s, %s, 'faculty_admin', %s)""",
            (faculty_username, hash_password(password), "Synthetic Faculty Admin", own_faculty_id),
        )
        exam_id = connection.execute(
            """INSERT INTO exams
                   (faculty_id, course_name, exam_title, exam_date, duration_minutes,
                    total_marks, question_count, status)
               VALUES (%s, %s, %s, CURRENT_DATE, 60, 20, 20, 'open')
               RETURNING id""",
            (target_faculty_id, "Synthetic course", "Cross-faculty scanner test"),
        ).fetchone()[0]

    with TestClient(app) as client:
        root_login = client.post(
            "/api/v1/auth/token",
            data={"username": super_username, "password": password},
        )
        faculty_login = client.post(
            "/api/v1/auth/token",
            data={"username": faculty_username, "password": password},
        )
        assert root_login.status_code == 200, root_login.text
        assert faculty_login.status_code == 200, faculty_login.text
        root_headers = {
            "Authorization": f"Bearer {root_login.json()['access_token']}"
        }
        faculty_headers = {
            "Authorization": f"Bearer {faculty_login.json()['access_token']}"
        }

        created = client.post(
            f"/api/v1/exams/{exam_id}/scan-sessions",
            headers=root_headers,
            json={
                "scanner_code": "SYN-CROSS-01",
                "scanner_model": "Synthetic Scanner",
                "source_device": "Synthetic test fixture",
            },
        )
        assert created.status_code == 201, created.text
        session_id = created.json()["id"]

        create_for_other_faculty = client.post(
            f"/api/v1/exams/{exam_id}/scan-sessions",
            headers=faculty_headers,
            json={
                "scanner_code": "SYN-CROSS-02",
                "scanner_model": "Synthetic Scanner",
            },
        )
        list_other_faculty = client.get(
            f"/api/v1/exams/{exam_id}/scan-sessions",
            headers=faculty_headers,
        )
        aggregate_other_faculty = client.get(
            f"/api/v1/exams/{exam_id}/scan-sessions/aggregate",
            headers=faculty_headers,
        )
        inspect_other_faculty = client.get(
            f"/api/v1/scan-sessions/{session_id}",
            headers=faculty_headers,
        )
        complete_other_faculty = client.post(
            f"/api/v1/scan-sessions/{session_id}/complete",
            headers=faculty_headers,
        )

    assert create_for_other_faculty.status_code == 403
    assert list_other_faculty.status_code == 403
    assert aggregate_other_faculty.status_code == 403
    assert inspect_other_faculty.status_code == 403
    assert complete_other_faculty.status_code == 403

    with psycopg.connect(test_database_url) as connection:
        sessions = connection.execute(
            """SELECT status, scanner_code FROM scan_batches
               WHERE exam_id = %s ORDER BY started_at, id""",
            (exam_id,),
        ).fetchall()
    assert sessions == [("active", "SYN-CROSS-01")]
