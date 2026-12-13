import os


os.environ.setdefault(
    "DATABASE_URL",
    os.environ.get("TEST_DATABASE_URL", "postgresql://test:test@localhost:5432/exam_system_test"),
)
os.environ.setdefault("JWT_SECRET_KEY", "test-only-signing-key-not-for-production")
