"""M5 request compatibility and persisted seed, in an isolated synthetic database."""
import time

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.models import OptimizationRequest


def test_old_request_defaults_keep_legacy_and_zero_seed():
    request = OptimizationRequest(baselineId="old-baseline")
    values = request.model_dump()
    assert values["strategy"] == "legacy"
    assert values["seed"] == 0
    assert values["startCount"] == 4


@pytest.mark.parametrize("changes", [
    {"strategy": "unknown"}, {"seed": True}, {"seed": 1.5},
    {"startCount": 0}, {"startCount": 17}, {"startCount": False},
    {"startCount": 2.0},
])
def test_search_request_rejects_invalid_controls(changes):
    with pytest.raises(ValidationError):
        OptimizationRequest(baselineId="baseline", **changes)


def test_signed_seed_and_maximum_start_count_are_preserved():
    request = OptimizationRequest(baselineId="baseline", strategy="multistart", seed=-31, startCount=16)
    values = request.model_dump()
    assert (values["strategy"], values["seed"], values["startCount"]) == ("multistart", -31, 16)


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


def terminal(client, job_id):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in {"succeeded", "failed", "cancelled", "interrupted"}:
            assert job["status"] == "succeeded", job
            return job
        time.sleep(0.01)
    pytest.fail("isolated synthetic job did not finish")


def test_optimization_job_preserves_requested_seed_and_frozen_settings(client, monkeypatch):
    # Isolate the persistence boundary from the independently tested search algorithm.
    from backend import optimizer
    from backend.engine import simulate
    observed = []

    def search_stub(project, settings, **kwargs):
        observed.append(dict(settings))
        result = simulate(project)
        ratio = result["stats"]["coverageRatio"]
        target = settings["coverageTarget"]
        return {"stats": result["stats"], "baselineStats": result["stats"],
                "result": result, "stations": project["scene"]["stations"],
                "baselineFeasible": False, "fairComparison": False,
                "comparisonNotes": ["Synthetic persistence stub; not a search-quality test."],
                "feasible": False, "targetReached": ratio is not None and ratio >= target,
                "targetGap": None if ratio is None else max(0, target - ratio),
                "improved": False, "stopReason": "synthetic-test", "evaluations": 1,
                "bestSoFarTrace": []}

    monkeypatch.setattr(optimizer, "optimize", search_stub)
    project = client.get("/api/examples/office").json()
    simulation_response = client.post("/api/simulations", json={"project": project})
    assert simulation_response.status_code == 200, simulation_response.text
    baseline_id = terminal(client, simulation_response.json()["jobId"])["experimentId"]
    baseline_before = client.get(f"/api/experiments/{baseline_id}").content
    request = {"baselineId": baseline_id, "strategy": "multistart", "seed": -17, "startCount": 3, "maxEvaluations": 45}
    response = client.post("/api/optimizations", json=request)
    assert response.status_code == 200, response.text
    experiment_id = terminal(client, response.json()["jobId"])["experimentId"]
    experiment = client.get(f"/api/experiments/{experiment_id}").json()
    assert experiment["seed"] == -17
    assert experiment["optimizationSettings"]["seed"] == -17
    assert experiment["optimizationSettings"]["strategy"] == "multistart"
    assert experiment["optimizationSettings"]["startCount"] == 3
    assert observed[0]["seed"] == -17
    assert client.get(f"/api/experiments/{baseline_id}").content == baseline_before
    exported = client.get(f"/api/experiments/{experiment_id}/export?format=json")
    assert exported.status_code == 200
    assert exported.json()["experiment"]["seed"] == -17
