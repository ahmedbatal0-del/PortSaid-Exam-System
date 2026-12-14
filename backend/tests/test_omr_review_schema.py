import os

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict

from backend.app.migrations import run_migrations


@pytest.fixture(scope="module")
def omr_test_database_url():
    database_url = os.environ.get("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL integration tests")
    database_name = conninfo_to_dict(database_url).get("dbname", "")
    if not database_name.endswith("_test"):
        pytest.fail("TEST_DATABASE_URL must point to a database ending in _test")
    run_migrations(database_url)
    return database_url


def test_omr_review_schema_is_installed_and_separate_from_final_grades(omr_test_database_url):
    with psycopg.connect(omr_test_database_url) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                """SELECT table_name FROM information_schema.tables
                   WHERE table_schema = 'public'"""
            ).fetchall()
        }
        assert {
            "omr_processing_runs",
            "omr_question_results",
            "omr_review_events",
        } <= tables

        run_columns = {
            row[0]
            for row in connection.execute(
                """SELECT column_name FROM information_schema.columns
                   WHERE table_schema = 'public' AND table_name = 'omr_processing_runs'"""
            ).fetchall()
        }
        assert {
            "answer_sheet_id",
            "template_id",
            "template_layout_sha256",
            "image_sha256",
            "engine_version",
            "processing_status",
            "started_by",
            "started_at",
            "completed_at",
        } <= run_columns

        indexes = {
            row[0]
            for row in connection.execute(
                """SELECT indexname FROM pg_indexes
                   WHERE schemaname = 'public' AND tablename = 'omr_processing_runs'"""
            ).fetchall()
        }
        assert "idx_omr_one_running_per_sheet" in indexes

        triggers = connection.execute(
            """SELECT COUNT(*) FROM information_schema.triggers
               WHERE event_object_table IN
                 ('omr_processing_runs','omr_question_results','omr_review_events')
                 AND action_statement ILIKE '%exam_results%'"""
        ).fetchone()[0]
        assert triggers == 0


def test_omr_confidence_check_is_present(omr_test_database_url):
    with psycopg.connect(omr_test_database_url) as connection:
        constraints = connection.execute(
            """SELECT COUNT(*) FROM information_schema.check_constraints
               WHERE constraint_schema = 'public'
                 AND constraint_name LIKE '%confidence%'"""
        ).fetchone()[0]
    assert constraints >= 1
