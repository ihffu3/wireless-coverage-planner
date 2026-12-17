"""The release identifier must agree across new job and API records."""
from fastapi.testclient import TestClient


def test_release_version_matches_health_openapi_and_job_records():
    from backend import app, jobs
    assert app.SOFTWARE_VERSION == jobs.SOFTWARE_VERSION == "1.1.0"
    client = TestClient(app.app)
    assert client.get("/api/health").json()["softwareVersion"] == "1.1.0"
    assert client.get("/openapi.json").json()["info"]["version"] == "1.1.0"
