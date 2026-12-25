"""Full synthetic API journey: personalized PDF -> QR scan intake -> OMR review -> published result.

The QR is decoded from a synthetic page image. OMR output is deliberately mocked so this
test validates the API/database hand-offs, not real-image recognition accuracy.
"""
import base64
import io
import os
import uuid
import zipfile
from datetime import date
from decimal import Decimal

import psycopg
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from psycopg.conninfo import conninfo_to_dict

from backend.app.auth import hash_password
from backend.app.main import app
from backend.app.migrations import run_migrations


@pytest.fixture(scope="module")
def full_journey_database_url():
    database_url = os.environ.get("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set TEST_DATABASE_URL to run the full synthetic answer-sheet journey")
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


def test_personalized_sheet_to_published_omr_result(
    full_journey_database_url, monkeypatch, tmp_path
):
    """Exercise the connected API workflow with synthetic records and a synthetic scan."""
    from backend.app import routes

    monkeypatch.setattr("backend.app.auth.settings.database_url", full_journey_database_url)
    monkeypatch.setattr("backend.app.routes.settings.database_url", full_journey_database_url)
    monkeypatch.setattr("backend.app.results_routes.settings.database_url", full_journey_database_url)
    monkeypatch.setattr("backend.app.routes.settings.answer_sheet_storage_dir", tmp_path)

    suffix = uuid.uuid4().hex
    passwords = {
        "preparer": "synthetic-preparer-password",
        "omr_reviewer": "synthetic-omr-reviewer-password",
        "result_reviewer": "synthetic-result-reviewer-password",
        "approver": "synthetic-approver-password",
        "publisher": "synthetic-publisher-password",
    }
    usernames = {role: f"full-e2e-{role}-{suffix}" for role in passwords}

    with psycopg.connect(full_journey_database_url) as connection:
        faculty_id = connection.execute(
            "INSERT INTO faculties (code, name_ar) VALUES (%s, %s) RETURNING id",
            (f"FULL-E2E-{suffix[:10]}", "كلية اختبار اصطناعية"),
        ).fetchone()[0]
        student_id = connection.execute(
            """INSERT INTO students (student_code, full_name, faculty_id)
               VALUES (%s, %s, %s) RETURNING id""",
            (f"FULL-E2E-STU-{suffix[:10]}", "طالب اختبار دورة الورقة", faculty_id),
        ).fetchone()[0]

        connection.execute(
            """INSERT INTO users (username, password_hash, full_name, role)
               VALUES (%s, %s, %s, 'super_admin')""",
            (usernames["preparer"], hash_password(passwords["preparer"]), "E2E Preparer"),
        )
        for role, display_name in (
            ("omr_reviewer", "E2E OMR Reviewer"),
            ("result_reviewer", "E2E Result Reviewer"),
        ):
            connection.execute(
                """INSERT INTO users (username, password_hash, full_name, role, faculty_id)
                   VALUES (%s, %s, %s, 'reviewer', %s)""",
                (usernames[role], hash_password(passwords[role]), display_name, faculty_id),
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
            {
                "question_no": 1,
                "options": {
                    "A": [0.10, 0.30, 0.03, 0.03],
                    "B": [0.15, 0.30, 0.03, 0.03],
                    "C": [0.20, 0.30, 0.03, 0.03],
                    "D": [0.25, 0.30, 0.03, 0.03],
                },
            },
            {
                "question_no": 2,
                "options": {
                    "A": [0.10, 0.40, 0.03, 0.03],
                    "B": [0.15, 0.40, 0.03, 0.03],
                    "C": [0.20, 0.40, 0.03, 0.03],
                    "D": [0.25, 0.40, 0.03, 0.03],
                },
            },
        ],
    }

    captured_qr = {}
    original_qr_factory = routes.create_identity_qr

    def capture_identity_qr(payload):
        captured_qr["payload"] = payload
        return original_qr_factory(payload)

    monkeypatch.setattr("backend.app.routes.create_identity_qr", capture_identity_qr)

    def synthetic_omr_output(*args, **kwargs):
        # Deterministic test output: one clear answer and one ambiguous answer.
        return [
            {
                "question_no": "1",
                "predicted_answer": "B",
                "confidence": "0.9900",
                "status": "ANSWER",
                "review_reason": "",
            },
            {
                "question_no": "2",
                "predicted_answer": None,
                "confidence": "0.5000",
                "status": "MULTIPLE",
                "review_reason": "Synthetic multiple marks",
            },
        ]

    monkeypatch.setattr("backend.app.routes.analyze_image", synthetic_omr_output)

    with TestClient(app) as client:
        preparer_headers = _login(client, usernames["preparer"], passwords["preparer"])

        # 1. Create and approve the answer-sheet template.
        template_response = client.post(
            "/api/v1/answer-sheet-templates",
            headers=preparer_headers,
            json={
                "template_code": f"FULL-E2E-{suffix[:12].upper()}",
                "version": 1,
                "display_name": "Synthetic Full Journey Template",
                "page_width_mm": 210.0,
                "page_height_mm": 297.0,
                "orientation": "portrait",
                "reference_dpi": 300,
                "layout": layout,
            },
        )
        assert template_response.status_code == 201, template_response.text
        template_id = template_response.json()["id"]
        template_approval = client.post(
            f"/api/v1/answer-sheet-templates/{template_id}/approve",
            headers=preparer_headers,
        )
        assert template_approval.status_code == 200, template_approval.text

        # 2. Create, approve, open and enroll the synthetic student in the exam.
        exam_response = client.post(
            "/api/v1/exams",
            headers=preparer_headers,
            json={
                "faculty_id": str(faculty_id),
                "course_code": f"FULL-E2E-{suffix[:8]}",
                "course_name": "Synthetic Full Journey Course",
                "exam_title": "Synthetic Answer Sheet End-to-End",
                "exam_date": date.today().isoformat(),
                "duration_minutes": 60,
                "total_marks": 10,
                "question_count": 2,
                "answer_key": {"1": "B", "2": "A"},
                "answer_sheet_template_id": template_id,
            },
        )
        assert exam_response.status_code == 201, exam_response.text
        exam_id = exam_response.json()["id"]

        key_response = client.put(
            f"/api/v1/exams/{exam_id}/answer-key",
            headers=preparer_headers,
            json={
                "answer_key": {"1": "B", "2": "A"},
                "question_marks": {"1": 6, "2": 4},
            },
        )
        assert key_response.status_code == 200, key_response.text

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

        # 3. Issue the actual personalized PDF; retain its QR payload only in test memory.
        pdf_response = client.post(
            f"/api/v1/exams/{exam_id}/answer-sheet-pdfs",
            headers=preparer_headers,
            json={"student_id": str(student_id)},
        )
        assert pdf_response.status_code == 200, pdf_response.text
        assert pdf_response.headers["content-type"].startswith("application/pdf")
        assert pdf_response.content.startswith(b"%PDF-")
        assert captured_qr["payload"].startswith("portsaid-exam:v1:")

        # 4. Create a synthetic full-page scan containing the real one-time QR.
        qr_png = base64.b64decode(original_qr_factory(captured_qr["payload"]), validate=True)
        qr_image = Image.open(io.BytesIO(qr_png)).convert("RGB")
        qr_image = qr_image.resize((480, 480), Image.Resampling.NEAREST)
        synthetic_page = Image.new("RGB", (1800, 2546), "white")
        synthetic_page.paste(qr_image, (1200, 120))
        scan_buffer = io.BytesIO()
        synthetic_page.save(scan_buffer, format="PNG")
        scan_bytes = scan_buffer.getvalue()

        intake_response = client.post(
            f"/api/v1/exams/{exam_id}/answer-sheets/intake",
            headers=preparer_headers,
            files={"file": ("synthetic-scan.png", scan_bytes, "image/png")},
        )
        assert intake_response.status_code == 201, intake_response.text
        assert intake_response.json()["identity_verified"] is True
        assert intake_response.json()["status"] == "received"
        sheet_id = intake_response.json()["answer_sheet_id"]

        # The exam is closed before processing and grading.
        closed = client.patch(
            f"/api/v1/exams/{exam_id}/status",
            headers=preparer_headers,
            json={"status": "closed"},
        )
        assert closed.status_code == 200, closed.text

        # 5. Run OMR through the real API route; only the engine output is synthetic.
        omr_response = client.post(
            f"/api/v1/answer-sheets/{sheet_id}/omr-runs",
            headers=preparer_headers,
        )
        assert omr_response.status_code == 201, omr_response.text
        assert omr_response.json()["processing_status"] == "review_required"
        assert omr_response.json()["grades_created"] is False
        run_id = omr_response.json()["run_id"]

        with psycopg.connect(full_journey_database_url) as connection:
            ambiguous_id = connection.execute(
                """SELECT id FROM omr_question_results
                   WHERE run_id=%s AND question_number=2""",
                (run_id,),
            ).fetchone()[0]

        # 6. Human reviewer resolves the ambiguous answer through the review API.
        omr_reviewer_headers = _login(
            client, usernames["omr_reviewer"], passwords["omr_reviewer"]
        )
        omr_review = client.post(
            f"/api/v1/omr-question-results/{ambiguous_id}/review",
            headers=omr_reviewer_headers,
            json={
                "decision": "corrected",
                "answer": "A",
                "note": "Synthetic end-to-end human verification",
            },
        )
        assert omr_review.status_code == 200, omr_review.text
        assert omr_review.json()["reviewed_answer"] == "A"
        assert omr_review.json()["grades_created"] is False

        # 7. Prepare the weighted grade from reviewed OMR answers.
        grade_response = client.post(
            f"/api/v1/exams/{exam_id}/omr-grades",
            headers=preparer_headers,
        )
        assert grade_response.status_code == 201, grade_response.text
        assert grade_response.json()["created_count"] == 1
        assert grade_response.json()["published"] is False

        draft_response = client.get(
            f"/api/v1/exams/{exam_id}/results?status=draft",
            headers=preparer_headers,
        )
        assert draft_response.status_code == 200, draft_response.text
        assert len(draft_response.json()["items"]) == 1
        result = draft_response.json()["items"][0]
        result_id = result["id"]
        assert Decimal(str(result["score"])) == Decimal("10")

        # 8. Independent review, administrative approval and publication.
        result_reviewer_headers = _login(
            client, usernames["result_reviewer"], passwords["result_reviewer"]
        )
        reviewed = client.post(
            f"/api/v1/exam-results/{result_id}/review",
            headers=result_reviewer_headers,
            json={"note": "Synthetic independent result review"},
        )
        assert reviewed.status_code == 200, reviewed.text
        assert reviewed.json()["workflow_status"] == "reviewed"

        approver_headers = _login(
            client, usernames["approver"], passwords["approver"]
        )
        approved = client.post(
            f"/api/v1/exam-results/{result_id}/approve",
            headers=approver_headers,
            json={"note": "Synthetic independent administrative approval"},
        )
        assert approved.status_code == 200, approved.text
        assert approved.json()["workflow_status"] == "approved"

        # The graded-sheet PDF must remain unavailable until publication.
        premature_sheet_pdf = client.get(
            f"/api/v1/exam-results/{result_id}/graded-sheet.pdf",
            headers=approver_headers,
        )
        assert premature_sheet_pdf.status_code == 409, premature_sheet_pdf.text

        publisher_headers = _login(
            client, usernames["publisher"], passwords["publisher"]
        )
        published = client.post(
            f"/api/v1/exams/{exam_id}/publish-results",
            headers=publisher_headers,
        )
        assert published.status_code == 200, published.text
        assert published.json()["workflow_status"] == "published"
        assert published.json()["published_count"] == 1

        graded_sheet_pdf = client.get(
            f"/api/v1/exam-results/{result_id}/graded-sheet.pdf",
            headers=publisher_headers,
        )
        assert graded_sheet_pdf.status_code == 200, graded_sheet_pdf.text
        assert graded_sheet_pdf.headers["content-type"].startswith("application/pdf")
        assert graded_sheet_pdf.content.startswith(b"%PDF-")
        assert len(graded_sheet_pdf.content) > 1000

        bulk_graded_sheets = client.get(
            f"/api/v1/exams/{exam_id}/graded-sheets.zip",
            headers=publisher_headers,
        )
        assert bulk_graded_sheets.status_code == 200, bulk_graded_sheets.text
        assert bulk_graded_sheets.headers["content-type"].startswith("application/zip")
        with zipfile.ZipFile(io.BytesIO(bulk_graded_sheets.content)) as archive:
            names = archive.namelist()
            assert "index.csv" in names
            assert "README.txt" in names
            pdf_names = [name for name in names if name.endswith(".pdf")]
            assert len(pdf_names) == 1
            assert archive.read(pdf_names[0]).startswith(b"%PDF-")
            assert "طالب اختبار دورة الورقة" in archive.read("index.csv").decode("utf-8-sig")

        exported = client.get(
            f"/api/v1/exams/{exam_id}/results/export.csv",
            headers=publisher_headers,
        )
        assert exported.status_code == 200, exported.text
        assert exported.content.startswith(b"\xef\xbb\xbf")
        csv_text = exported.content.decode("utf-8-sig")
        assert "طالب اختبار دورة الورقة" in csv_text
        assert "10.00" in csv_text

    # 9. Verify persisted provenance and distinct actors in PostgreSQL.
    with psycopg.connect(full_journey_database_url) as connection:
        persisted = connection.execute(
            """SELECT score, workflow_status, prepared_by, reviewed_by,
                      approved_by, published_by
               FROM exam_results WHERE exam_id=%s AND student_id=%s""",
            (exam_id, student_id),
        ).fetchone()
        sheet = connection.execute(
            """SELECT status, image_sha256, identity_token_hash
               FROM answer_sheets WHERE id=%s""",
            (sheet_id,),
        ).fetchone()
        run_status = connection.execute(
            "SELECT processing_status FROM omr_processing_runs WHERE id=%s",
            (run_id,),
        ).fetchone()[0]
        audit_actions = {
            row[0]
            for row in connection.execute(
                "SELECT action FROM audit_logs WHERE entity_id IN (%s, %s, %s)",
                (exam_id, sheet_id, result_id),
            ).fetchall()
        }
        bulk_export_audited = connection.execute(
            "SELECT EXISTS(SELECT 1 FROM audit_logs WHERE entity_id=%s AND action='exam_results.graded_sheets.bulk_exported')",
            (exam_id,),
        ).fetchone()[0]

    assert persisted[0] == Decimal("10.00")
    assert persisted[1] == "published"
    assert len({str(actor_id) for actor_id in persisted[2:]}) == 4
    assert sheet[0] == "reviewed"
    assert sheet[1]
    assert sheet[2] is None
    assert run_status == "completed"
    assert "answer_sheet.received" in audit_actions
    assert "exam.results.published" in audit_actions
    assert "exam_result.graded_sheet.exported" in audit_actions
    assert bulk_export_audited is True
