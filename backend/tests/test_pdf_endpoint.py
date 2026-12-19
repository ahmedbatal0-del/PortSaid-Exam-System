import os
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict

from backend.app.auth import hash_password
from backend.app.main import app
from backend.app.migrations import run_migrations


@pytest.fixture(scope="module")
def pdf_test_database_url():
    database_url = os.environ.get("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL PDF API tests")
    if not conninfo_to_dict(database_url).get("dbname", "").endswith("_test"):
        pytest.fail("TEST_DATABASE_URL must point to a database ending in _test")
    run_migrations(database_url)
    return database_url


def test_personalized_pdf_endpoint_issues_and_audits_a_template_bound_sheet(
    pdf_test_database_url, monkeypatch
):
    monkeypatch.setattr("backend.app.auth.settings.database_url", pdf_test_database_url)
    monkeypatch.setattr("backend.app.routes.settings.database_url", pdf_test_database_url)

    suffix = uuid.uuid4().hex[:12]
    password = "synthetic-pdf-test-password"
    with psycopg.connect(pdf_test_database_url) as connection:
        faculty_id = connection.execute(
            "INSERT INTO faculties (code, name_ar) VALUES (%s, %s) RETURNING id",
            (f"PDF-{suffix}", "كلية PDF اصطناعية"),
        ).fetchone()[0]
        student_id = connection.execute(
            """INSERT INTO students (student_code, full_name, faculty_id)
               VALUES (%s, %s, %s) RETURNING id""",
            (f"PDF-STU-{suffix}", "Synthetic Student", faculty_id),
        ).fetchone()[0]
        user_id = connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role)
               VALUES (%s, %s, %s, 'super_admin') RETURNING id""",
            (f"pdf-admin-{suffix}", hash_password(password), "Synthetic PDF Admin"),
        ).fetchone()[0]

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
        "questions": [{
            "question_no": 1,
            "options": {
                "A": [0.10, 0.30, 0.03, 0.03],
                "B": [0.15, 0.30, 0.03, 0.03],
                "C": [0.20, 0.30, 0.03, 0.03],
                "D": [0.25, 0.30, 0.03, 0.03],
            },
        }],
    }

    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/token",
            data={"username": f"pdf-admin-{suffix}", "password": password},
        )
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        created = client.post(
            "/api/v1/answer-sheet-templates",
            headers=headers,
            json={
                "template_code": f"PSU-PDF-{suffix.upper()}",
                "version": 1,
                "display_name": "Synthetic PDF Template",
                "page_width_mm": 210.0,
                "page_height_mm": 297.0,
                "orientation": "portrait",
                "reference_dpi": 300,
                "layout": layout,
            },
        )
        assert created.status_code == 201, created.text
        template_id = created.json()["id"]
        approved = client.post(
            f"/api/v1/answer-sheet-templates/{template_id}/approve",
            headers=headers,
        )
        assert approved.status_code == 200, approved.text

        exam = client.post(
            "/api/v1/exams",
            headers=headers,
            json={
                "faculty_id": str(faculty_id),
                "course_code": "SYN-PDF",
                "course_name": "Synthetic Course",
                "exam_title": "PDF Generation Test",
                "exam_date": "2026-12-14",
                "duration_minutes": 60,
                "total_marks": 1,
                "question_count": 1,
                "answer_key": {"1": "A"},
                "answer_sheet_template_id": template_id,
            },
        )
        assert exam.status_code == 201, exam.text
        exam_id = exam.json()["id"]
        with psycopg.connect(pdf_test_database_url) as connection:
            connection.execute("UPDATE exams SET status = 'open' WHERE id = %s", (exam_id,))
            connection.execute(
                "INSERT INTO exam_enrollments (exam_id, student_id) VALUES (%s, %s)",
                (exam_id, student_id),
            )

        response = client.post(
            f"/api/v1/exams/{exam_id}/answer-sheet-pdfs",
            headers=headers,
            json={"student_id": str(student_id)},
        )

    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/pdf")
    assert response.content.startswith(b"%PDF-")
    assert response.headers["cache-control"] == "no-store"

    with psycopg.connect(pdf_test_database_url) as connection:
        sheet = connection.execute(
            """SELECT id, template_id, identity_token_hash, status
               FROM answer_sheets WHERE exam_id = %s AND student_id = %s""",
            (exam_id, student_id),
        ).fetchone()
        audit = connection.execute(
            """SELECT action, details FROM audit_logs
               WHERE entity_id = %s AND action = 'answer_sheet.pdf.issued'""",
            (sheet[0],),
        ).fetchone()

    assert sheet is not None
    assert str(sheet[1]) == template_id
    assert len(sheet[2]) == 32
    assert sheet[3] == "issued"
    assert audit is not None
    assert audit[1]["template_id"] == template_id
    assert audit[1]["template_version"] == 1
    assert "token" not in str(audit[1]).lower()
