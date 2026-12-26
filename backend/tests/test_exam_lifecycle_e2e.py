"""End-to-end API lifecycle test using synthetic records and PostgreSQL."""
import os
import uuid
from datetime import date
from decimal import Decimal

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict

from backend.app.auth import hash_password
from backend.app.main import app
from backend.app.migrations import run_migrations


@pytest.fixture(scope="module")
def lifecycle_database_url():
    database_url = os.environ.get("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL lifecycle tests")
    if not conninfo_to_dict(database_url).get("dbname", "").endswith("_test"):
        pytest.fail("TEST_DATABASE_URL must point to a database ending in _test")
    run_migrations(database_url)
    return database_url


def _login(client, username, password):
    response = client.post(
        "/api/v1/auth/token",
        data={"username": username, "password": password},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_complete_exam_lifecycle_through_api(lifecycle_database_url, monkeypatch):
    # All records are synthetic and isolated by unique identifiers.
    monkeypatch.setattr("backend.app.auth.settings.database_url", lifecycle_database_url)
    monkeypatch.setattr("backend.app.routes.settings.database_url", lifecycle_database_url)
    monkeypatch.setattr("backend.app.results_routes.settings.database_url", lifecycle_database_url)

    suffix = uuid.uuid4().hex
    passwords = {
        "preparer": "synthetic-preparer-password",
        "reviewer": "synthetic-reviewer-password",
        "approver": "synthetic-approver-password",
        "publisher": "synthetic-publisher-password",
    }
    usernames = {role: f"e2e-{role}-{suffix}" for role in passwords}

    with psycopg.connect(lifecycle_database_url) as connection:
        faculty_id = connection.execute(
            "INSERT INTO faculties (code, name_ar) VALUES (%s, %s) RETURNING id",
            (f"E2E-{suffix[:12]}", "كلية اختبار اصطناعية"),
        ).fetchone()[0]
        student_id = connection.execute(
            """INSERT INTO students (student_code, full_name, faculty_id)
               VALUES (%s, %s, %s) RETURNING id""",
            (f"E2E-STU-{suffix[:12]}", "طالب اختبار شامل", faculty_id),
        ).fetchone()[0]
        late_student_id = connection.execute(
            """INSERT INTO students (student_code, full_name, faculty_id)
               VALUES (%s, %s, %s) RETURNING id""",
            (f"E2E-LATE-{suffix[:12]}", "طالب تسجيل متأخر", faculty_id),
        ).fetchone()[0]
        connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role)
               VALUES (%s, %s, %s, 'super_admin')""",
            (usernames["preparer"], hash_password(passwords["preparer"]), "E2E Preparer"),
        )
        connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role, faculty_id)
               VALUES (%s, %s, %s, 'reviewer', %s)""",
            (usernames["reviewer"], hash_password(passwords["reviewer"]), "E2E Reviewer", faculty_id),
        )
        connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role)
               VALUES (%s, %s, %s, 'super_admin')""",
            (usernames["approver"], hash_password(passwords["approver"]), "E2E Approver"),
        )
        connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role)
               VALUES (%s, %s, %s, 'university_admin')""",
            (usernames["publisher"], hash_password(passwords["publisher"]), "E2E Publisher"),
        )

    with TestClient(app) as client:
        preparer_headers = _login(client, usernames["preparer"], passwords["preparer"])

        # 1. Create exam and configure weighted answer key.
        created = client.post(
            "/api/v1/exams",
            headers=preparer_headers,
            json={
                "faculty_id": str(faculty_id),
                "course_code": f"E2E-{suffix[:8]}",
                "course_name": "Synthetic Integration Course",
                "exam_title": "Complete Lifecycle Test",
                "exam_date": date.today().isoformat(),
                "duration_minutes": 60,
                "total_marks": 10,
                "question_count": 2,
                "answer_key": {"1": "A", "2": "B"},
            },
        )
        assert created.status_code == 201, created.text
        exam_id = created.json()["id"]

        answer_key = client.put(
            f"/api/v1/exams/{exam_id}/answer-key",
            headers=preparer_headers,
            json={
                "answer_key": {"1": "A", "2": "B"},
                "question_marks": {"1": 6, "2": 4},
            },
        )
        assert answer_key.status_code == 200, answer_key.text

        # 2. Move through the permitted exam states and register the student.
        for status in ("approved", "open"):
            transition = client.patch(
                f"/api/v1/exams/{exam_id}/status",
                headers=preparer_headers,
                json={"status": status},
            )
            assert transition.status_code == 200, transition.text

        enrollment = client.post(
            f"/api/v1/exams/{exam_id}/enrollments",
            headers=preparer_headers,
            json={"student_ids": [str(student_id)]},
        )
        assert enrollment.status_code == 200, enrollment.text
        assert enrollment.json()["newly_enrolled_count"] == 1

        enrollment_list = client.get(
            f"/api/v1/exams/{exam_id}/enrollments",
            headers=preparer_headers,
        )
        assert enrollment_list.status_code == 200
        assert len(enrollment_list.json()["items"]) == 1

        closed = client.patch(
            f"/api/v1/exams/{exam_id}/status",
            headers=preparer_headers,
            json={"status": "closed"},
        )
        assert closed.status_code == 200, closed.text

        # 2a. A documented late enrollment is allowed only after closure.
        late_enrollment = client.post(
            f"/api/v1/exams/{exam_id}/late-enrollments",
            headers=preparer_headers,
            json={
                "student_id": str(late_student_id),
                "reason": "Synthetic lifecycle test for manual grading access",
            },
        )
        assert late_enrollment.status_code == 200, late_enrollment.text
        assert late_enrollment.json()["purpose"] == "manual_grading_only"
        assert late_enrollment.json()["enrollment_status"] == "late_manual_grading"
        with psycopg.connect(lifecycle_database_url) as connection:
            late_status = connection.execute(
                """SELECT status FROM exam_enrollments
                   WHERE exam_id = %s AND student_id = %s""",
                (exam_id, late_student_id),
            ).fetchone()[0]
        assert late_status == "late_manual_grading"

        # 3. Prepare a weighted grade through the public grading API.
        graded = client.post(
            f"/api/v1/exams/{exam_id}/manual-grades",
            headers=preparer_headers,
            json={"student_id": str(student_id), "answers": {"1": "A", "2": "D"}},
        )
        assert graded.status_code == 201, graded.text
        result_id = graded.json()["result_id"]
        assert Decimal(str(graded.json()["score"])) == Decimal("6")
        assert Decimal(str(graded.json()["max_score"])) == Decimal("10")

        late_graded = client.post(
            f"/api/v1/exams/{exam_id}/manual-grades",
            headers=preparer_headers,
            json={"student_id": str(late_student_id), "answers": {"1": "A", "2": "D"}},
        )
        assert late_graded.status_code == 201, late_graded.text
        late_result_id = late_graded.json()["result_id"]
        assert Decimal(str(late_graded.json()["score"])) == Decimal("6")

        result_ids = [result_id, late_result_id]
        draft_results = client.get(
            f"/api/v1/exams/{exam_id}/results?status=draft",
            headers=preparer_headers,
        )
        assert draft_results.status_code == 200, draft_results.text
        assert len(draft_results.json()["items"]) == 2

        # 4. Independent review, approval, and publication for both enrollment types.
        reviewer_headers = _login(client, usernames["reviewer"], passwords["reviewer"])
        for current_result_id in result_ids:
            reviewed = client.post(
                f"/api/v1/exam-results/{current_result_id}/review",
                headers=reviewer_headers,
                json={"note": "Synthetic end-to-end independent review"},
            )
            assert reviewed.status_code == 200, reviewed.text
            assert reviewed.json()["workflow_status"] == "reviewed"

        approver_headers = _login(client, usernames["approver"], passwords["approver"])
        for current_result_id in result_ids:
            approved = client.post(
                f"/api/v1/exam-results/{current_result_id}/approve",
                headers=approver_headers,
                json={"note": "Synthetic end-to-end independent approval"},
            )
            assert approved.status_code == 200, approved.text
            assert approved.json()["workflow_status"] == "approved"

        publisher_headers = _login(client, usernames["publisher"], passwords["publisher"])
        published = client.post(
            f"/api/v1/exams/{exam_id}/publish-results",
            headers=publisher_headers,
        )
        assert published.status_code == 200, published.text
        assert published.json()["workflow_status"] == "published"
        assert published.json()["published_count"] == 2

        # 5. Verify the published result and download the official CSV export.
        published_results = client.get(
            f"/api/v1/exams/{exam_id}/results?status=published",
            headers=publisher_headers,
        )
        assert published_results.status_code == 200, published_results.text
        assert len(published_results.json()["items"]) == 2

        exported = client.get(
            f"/api/v1/exams/{exam_id}/results/export.csv",
            headers=publisher_headers,
        )
        assert exported.status_code == 200, exported.text
        assert exported.content.startswith(b"\xef\xbb\xbf")
        csv_text = exported.content.decode("utf-8-sig")
        assert "طالب اختبار شامل" in csv_text
        assert "طالب تسجيل متأخر" in csv_text
        assert "6.00" in csv_text

    # Confirm independent actors and final persisted state, not only API responses.
    with psycopg.connect(lifecycle_database_url) as connection:
        result = connection.execute(
            """SELECT score, max_score, workflow_status, prepared_by,
                      reviewed_by, approved_by, published_by
               FROM exam_results WHERE id = %s""",
            (result_id,),
        ).fetchone()
        exam_status = connection.execute(
            "SELECT status FROM exams WHERE id = %s", (exam_id,)
        ).fetchone()[0]
        audit_actions = {
            row[0]
            for row in connection.execute(
                """SELECT action FROM audit_logs
                   WHERE entity_id = %s""",
                (exam_id,),
            ).fetchall()
        }

    assert result[0] == Decimal("6.00")
    assert result[1] == Decimal("10.00")
    assert result[2] == "published"
    assert len({str(actor_id) for actor_id in result[3:]}) == 4
    assert exam_status == "published"
    assert "exam.results.published" in audit_actions

    assert "exam.student.late_enrolled_for_manual_grading" in audit_actions
    with psycopg.connect(lifecycle_database_url) as connection:
        late_enrollment_row = connection.execute(
            """SELECT status FROM exam_enrollments
               WHERE exam_id = %s AND student_id = %s""",
            (exam_id, late_student_id),
        ).fetchone()
    assert late_enrollment_row[0] == "late_manual_grading"
