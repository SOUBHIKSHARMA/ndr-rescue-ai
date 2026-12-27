import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app

client = TestClient(app)


def test_health_endpoint_responds():
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["service"] == "ndr-rescue-api"
    assert body["database"] in {"ok", "unavailable", "not_configured"}


@pytest.mark.skipif(not get_settings().database_url, reason="DATABASE_URL not set")
def test_health_reports_database_ok_when_configured():
    body = client.get("/api/health").json()
    assert body["database"] == "ok"
    assert body["status"] == "ok"

def test_bare_backend_address_redirects_to_the_api_docs():
    from fastapi.testclient import TestClient

    from app.main import app

    response = TestClient(app).get("/", follow_redirects=False)
    assert response.status_code == 307 and response.headers["location"] == "/docs"
