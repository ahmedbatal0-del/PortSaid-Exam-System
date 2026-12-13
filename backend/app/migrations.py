"""Apply immutable, checksummed PostgreSQL schema migrations."""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

import psycopg

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BASELINE_SCHEMA = PROJECT_ROOT / "database" / "schema.sql"
MIGRATIONS_DIRECTORY = PROJECT_ROOT / "database" / "migrations"
MIGRATION_LOCK_ID = 7_340_190_241
MIGRATION_NAME = re.compile(r"^([0-9]{3,})_[a-z0-9_]+\.sql$")


class MigrationChecksumMismatch(RuntimeError):
    """Raised when an applied migration has been edited."""


def migration_files() -> list[tuple[str, Path]]:
    if not BASELINE_SCHEMA.is_file():
        raise FileNotFoundError(f"Baseline schema is missing: {BASELINE_SCHEMA}")

    migrations = [("001_initial_schema", BASELINE_SCHEMA)]
    if MIGRATIONS_DIRECTORY.exists():
        for path in sorted(MIGRATIONS_DIRECTORY.glob("*.sql")):
            match = MIGRATION_NAME.fullmatch(path.name)
            if not match:
                raise ValueError(f"Invalid migration filename: {path.name}")
            migrations.append((path.stem, path))

    numbers = [int(name.split("_", maxsplit=1)[0]) for name, _ in migrations]
    if numbers != sorted(set(numbers)):
        raise ValueError("Migration versions must be unique and strictly increasing")
    return migrations


def run_migrations(database_url: str) -> list[str]:
    """Apply pending migrations atomically and return the versions applied."""
    applied_now = []
    with psycopg.connect(database_url) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", (MIGRATION_LOCK_ID,))
            cursor.execute(
                """CREATE TABLE IF NOT EXISTS schema_migrations (
                       version VARCHAR(100) PRIMARY KEY,
                       checksum CHAR(64) NOT NULL,
                       applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                   )"""
            )
            cursor.execute("SELECT version, checksum FROM schema_migrations")
            applied = {row[0]: row[1].strip() for row in cursor.fetchall()}

            for version, path in migration_files():
                contents = path.read_bytes()
                checksum = hashlib.sha256(contents).hexdigest()
                if version in applied:
                    if applied[version] != checksum:
                        raise MigrationChecksumMismatch(
                            f"Applied migration {version} differs from its recorded checksum"
                        )
                    continue

                cursor.execute(contents.decode("utf-8"))
                cursor.execute(
                    "INSERT INTO schema_migrations (version, checksum) VALUES (%s, %s)",
                    (version, checksum),
                )
                applied_now.append(version)
    return applied_now


def main() -> None:
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise SystemExit("DATABASE_URL must be set before applying migrations")
    applied = run_migrations(database_url)
    if applied:
        for version in applied:
            print(f"Applied database migration {version}")
    else:
        print("Database schema is up to date")


if __name__ == "__main__":
    main()
