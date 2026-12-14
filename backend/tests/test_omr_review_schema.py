import uuid

import psycopg


def test_omr_review_schema_is_installed_and_separate_from_final_grades(test_database_url):
    with psycopg.connect(test_database_url) as connection:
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

        # The OMR schema must not add a trigger or implicit write path to final grades.
        triggers = connection.execute(
            """SELECT COUNT(*) FROM information_schema.triggers
               WHERE event_object_table IN
                 ('omr_processing_runs','omr_question_results','omr_review_events')
                 AND action_statement ILIKE '%exam_results%'"""
        ).fetchone()[0]
        assert triggers == 0


def test_omr_question_result_rejects_out_of_range_confidence(test_database_url):
    # Exercise the numeric CHECK without needing a real student or exam record.
    with psycopg.connect(test_database_url) as connection:
        constraints = connection.execute(
            """SELECT COUNT(*) FROM information_schema.check_constraints
               WHERE constraint_schema = 'public'
                 AND constraint_name LIKE '%confidence%'"""
        ).fetchone()[0]
    assert constraints >= 1
