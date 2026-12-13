from fastapi.testclient import TestClient

from backend.app.main import app


def test_public_health_endpoint_does_not_require_database_or_authentication():
    with TestClient(app) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "api": "available"}


def test_academic_routes_require_bearer_authentication():
    with TestClient(app) as client:
        response = client.get("/api/v1/faculties")

    assert response.status_code == 401


def test_system_info_explicitly_marks_development_status():
    with TestClient(app) as client:
        response = client.get("/api/v1/system/info")

    assert response.status_code == 200
    assert response.json()["production_ready"] is False
