from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from backend.app import auth, auth_routes
from backend.app.auth import enforce_faculty_scope, hash_password, require_roles
from backend.app.main import app


class FakeCursor:
    def __init__(self, user):
        self.user = user

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, *_args, **_kwargs):
        return None

    def fetchone(self):
        return self.user


class FakeConnection:
    def __init__(self, user):
        self.user = user

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def cursor(self):
        return FakeCursor(self.user)


def sample_user(*, active=True):
    return {
        "id": "test-user-id",
        "username": "test-admin",
        "password_hash": hash_password("test-only-password"),
        "full_name": "Test Administrator",
        "role": "super_admin",
        "faculty_id": None,
        "is_active": active,
    }


def test_login_returns_token_and_me_uses_database_account(monkeypatch):
    user = sample_user()
    connection = FakeConnection(user)
    monkeypatch.setattr(auth_routes, "get_db", lambda: connection)
    monkeypatch.setattr(auth, "get_db", lambda: connection)

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/auth/token",
            data={"username": user["username"], "password": "test-only-password"},
        )
        assert response.status_code == 200
        token = response.json()["access_token"]

        identity = client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
        )

    assert identity.status_code == 200
    assert identity.json() == {
        "username": user["username"],
        "full_name": user["full_name"],
        "role": user["role"],
        "faculty_id": None,
    }


def test_login_rejects_incorrect_password(monkeypatch):
    user = sample_user()
    monkeypatch.setattr(auth_routes, "get_db", lambda: FakeConnection(user))

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/auth/token",
            data={"username": user["username"], "password": "wrong-password"},
        )

    assert response.status_code == 401
    assert response.json()["detail"] == "Incorrect username or password"


def test_login_rejects_inactive_account_and_verifies_dummy_hash(monkeypatch):
    user = sample_user(active=False)
    verified_hashes = []
    monkeypatch.setattr(auth_routes, "get_db", lambda: FakeConnection(user))
    monkeypatch.setattr(
        auth_routes,
        "verify_password",
        lambda password, hashed: verified_hashes.append(hashed) or False,
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/auth/token",
            data={"username": user["username"], "password": "test-only-password"},
        )

    assert response.status_code == 401
    assert verified_hashes == [auth_routes.DUMMY_PASSWORD_HASH]


def test_login_rejects_unknown_account_and_performs_password_verification(monkeypatch):
    verified_hashes = []
    monkeypatch.setattr(auth_routes, "get_db", lambda: FakeConnection(None))
    monkeypatch.setattr(
        auth_routes,
        "verify_password",
        lambda password, hashed: verified_hashes.append(hashed) or False,
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/auth/token",
            data={"username": "unknown-user", "password": "test-only-password"},
        )

    assert response.status_code == 401
    assert response.json()["detail"] == "Incorrect username or password"
    assert verified_hashes == [auth_routes.DUMMY_PASSWORD_HASH]


def test_role_guard_rejects_unassigned_role():
    check_role = require_roles("super_admin")

    with pytest.raises(HTTPException) as error:
        check_role(user={"role": "faculty_admin"})
    assert error.value.status_code == 403


def test_faculty_scope_rejects_cross_faculty_access():
    with pytest.raises(HTTPException) as error:
        enforce_faculty_scope(
            {"role": "faculty_admin", "faculty_id": "faculty-one"},
            "faculty-two",
        )
    assert error.value.status_code == 403
