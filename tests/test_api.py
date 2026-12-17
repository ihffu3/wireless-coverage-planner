import os
import time

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WIRELESS_DATA_DIR", str(tmp_path))
    from backend import storage, jobs
    storage.reset_for_tests()
    jobs.reset_for_tests()
    from backend.app import app
    with TestClient(app) as test_client:
        yield test_client
    jobs.reset_for_tests()
    storage.reset_for_tests()


def sample_project(client):
    return client.get("/api/examples/campus").json()


def test_health_examples_and_deterministic_campus_shape(client):
    assert client.get("/api/health").json() == {
        "status": "ready", "softwareVersion": "1.1.0", "modelVersion": "engineering-v1"
    }
    items = client.get("/api/examples").json()
    assert {item["id"] for item in items} == {"campus", "office", "industrial"}
    office = client.get("/api/examples/office").json()
    industrial = client.get("/api/examples/industrial").json()
    assert (len(office["scene"]["stations"]), len(office["scene"]["candidates"])) == (3, 12)
    assert (len(industrial["scene"]["stations"]), len(industrial["scene"]["candidates"])) == (3, 12)
    project = sample_project(client)
    assert project["scene"]["widthM"] == 400
    assert project["scene"]["heightM"] == 300
    assert len(project["scene"]["buildings"]) == 20
    assert len(project["scene"]["stations"]) == 3
    assert len(project["scene"]["candidates"]) == 12
    assert project == sample_project(client)


def test_project_crud_revision_and_import_export_roundtrip(client):
    project = sample_project(client)
    created = client.post("/api/projects", json=project)
    assert created.status_code == 200
    saved = created.json()
    assert saved["revision"] == 0
    assert client.get(f"/api/projects/{saved['id']}").json() == saved
    changed = dict(saved, name="Renamed")
    response = client.put(f"/api/projects/{saved['id']}", json=changed)
    assert response.status_code == 200
    assert response.json()["revision"] == 1
    stale = client.put(f"/api/projects/{saved['id']}", json=saved)
    assert stale.status_code == 409
    exported = client.get(f"/api/projects/{saved['id']}/export")
    assert exported.status_code == 200
    imported = client.post("/api/projects/import", json=exported.json())
    assert imported.status_code == 200
    assert imported.json()["scene"] == saved["scene"]
    assert imported.json()["radioConfig"] == saved["radioConfig"]
    assert imported.json()["id"] != saved["id"]


def test_project_schema_and_cross_object_validation(client):
    project = sample_project(client)
    project["unexpected"] = True
    assert client.post("/api/projects", json=project).status_code == 422

    project = sample_project(client)
    project["scene"]["stations"][0]["x"] = -1
    assert client.post("/api/projects", json=project).status_code == 422

    project = sample_project(client)
    project = sample_project(client)
    candidate = project["scene"]["candidates"][0]
    candidate["x"] = -1
    assert client.post("/api/projects", json=project).status_code == 422

    project = sample_project(client)
    building = project["scene"]["buildings"][0]
    candidate = project["scene"]["candidates"][0]
    candidate.update(x=building["x"], y=building["y"], z=5)
    assert client.post("/api/projects", json=project).status_code == 422


def test_manual_station_can_move_and_use_power_outside_candidate_levels(client):
    project = sample_project(client)
    station = project["scene"]["stations"][0]
    station.update(x=24, y=20, txPowerDbm=21)
    response = client.post("/api/projects", json=project)
    assert response.status_code == 200
    assert response.json()["scene"]["stations"][0]["txPowerDbm"] == 21


def test_import_body_limit_rejects_large_payload(client):
    response = client.post("/api/projects/import", content=b" " * (2 * 1024 * 1024 + 1),
                          headers={"content-type": "application/json"})
    assert response.status_code == 413


def test_simulation_submission_deduplicates_and_persists_real_engine_result(client, tmp_path, monkeypatch):
    project = sample_project(client)
    saved_project = client.post("/api/projects", json=project).json()
    first = client.post("/api/simulations", json={"project": project, "seed": 0}).json()["jobId"]
    second = client.post("/api/simulations", json={"project": project, "seed": 0}).json()["jobId"]
    assert first == second
    deadline = time.time() + 30
    while time.time() < deadline:
        job = client.get(f"/api/jobs/{first}").json()
        if job["status"] in {"failed", "succeeded", "interrupted"}:
            break
        time.sleep(0.02)
    assert job["status"] == "succeeded", job
    assert job["experimentId"]
    experiment = client.get(f"/api/experiments/{job['experimentId']}").json()
    result = client.get(f"/api/experiments/{job['experimentId']}/result").json()
    assert experiment["inputSnapshot"] == project
    assert result["grid"]["columns"] * result["grid"]["rows"] == len(result["points"])
    assert experiment["summary"] == result["stats"]

    # The SQLite references must remain relative when the full data directory
    # is copied to a different local path.
    import shutil
    from backend import storage
    storage.close_for_tests()
    relocated = tmp_path.parent / f"{tmp_path.name}-relocated"
    shutil.copytree(tmp_path, relocated)
    monkeypatch.setenv("WIRELESS_DATA_DIR", str(relocated))
    storage.initialize()
    assert storage.get_project(saved_project["id"]) == saved_project
    assert storage.get_experiment_result(experiment["id"]) == result


def test_compute_exception_is_failed_without_success_experiment(client, monkeypatch):
    import backend.engine

    def fail(project, progress=None, cancelled=None):
        raise RuntimeError("controlled engine failure")

    monkeypatch.setattr(backend.engine, "simulate", fail)
    response = client.post("/api/simulations", json={"project": sample_project(client), "seed": 0})
    job_id = response.json()["jobId"]
    deadline = time.time() + 5
    while time.time() < deadline:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in {"failed", "succeeded", "cancelled"}:
            break
        time.sleep(0.01)
    assert job["status"] == "failed"
    assert job["error"] == "controlled engine failure"
    assert job["experimentId"] is None
    assert client.get("/api/experiments").json() == []


def test_job_hashes_use_engine_canonical_input_and_settings_change_optimizer_key(client):
    from backend.jobs import _engine_hashes, _optimization_key
    from backend.engine import input_hash, common_hash
    project = sample_project(client)
    assert _engine_hashes(project) == (input_hash(project), common_hash(project))
    base = {"baselineId": "baseline-1", "maxStations": 2, "maxEvaluations": 100,
            "timeLimitSeconds": 20, "coverageTarget": 0.9, "tolerance": 1e-9}
    changed = dict(base, maxStations=3)
    assert _optimization_key(project, base) != _optimization_key(project, changed)


def test_cancel_is_idempotent_and_job_survives_storage_restart(client, tmp_path, monkeypatch):
    from backend import jobs, storage
    from backend.jobs import _now
    import uuid
    job_id = uuid.uuid4().hex
    now = _now()
    storage.create_job({"id": job_id, "kind": "simulation", "status": "queued",
                        "progress": 0, "stage": "queued", "experimentId": None,
                        "error": None, "inputHash": "cancel-test", "input": {},
                        "createdAt": now, "updatedAt": now})
    first = jobs.cancel(job_id)
    second = jobs.cancel(job_id)
    assert first["status"] == second["status"] == "cancelled"
    storage.close_for_tests()
    storage.initialize()
    assert storage.get_job(job_id)["status"] == "cancelled"


def test_service_restart_marks_unfinished_job_interrupted(client):
    from backend import storage
    from backend.jobs import _now
    import uuid
    job_id = uuid.uuid4().hex
    now = _now()
    storage.create_job({"id": job_id, "kind": "simulation", "status": "running",
                        "progress": 0.25, "stage": "computing", "experimentId": None,
                        "error": None, "inputHash": "restart-test", "input": {},
                        "createdAt": now, "updatedAt": now})
    storage.close_for_tests()
    storage.initialize()
    job = storage.get_job(job_id)
    assert job["status"] == "interrupted"
    assert job["stage"] == "interrupted"


def test_schemas_reject_nonfinite_values_and_buildings_outside_bounds(client):
    project = sample_project(client)
    project["radioConfig"]["frequencyHz"] = float("inf")
    import json
    response = client.post("/api/projects", content=json.dumps(project, allow_nan=True),
                           headers={"content-type": "application/json"})
    assert response.status_code == 422
    assert "inf" not in response.text.lower()
    project = sample_project(client)
    project["scene"]["buildings"][0]["x"] = 0
    project["scene"]["buildings"][0]["y"] = 0
    project["scene"]["buildings"][0]["widthM"] = 90
    assert client.post("/api/projects", json=project).status_code == 422

    project = sample_project(client)
    building = project["scene"]["buildings"][0]
    project["scene"]["stations"][0].update(x=building["x"], y=building["y"], z=5)
    assert client.post("/api/projects", json=project).status_code == 422

    project = sample_project(client)
    project["radioConfig"]["gridStepM"] = 0.5
    assert client.post("/api/projects", json=project).status_code == 422
