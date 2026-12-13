import os
import uuid

import psycopg
import pytest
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
