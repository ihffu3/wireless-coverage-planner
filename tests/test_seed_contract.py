"""Seed metadata must not change deterministic propagation or optimization."""
import random
import time

import numpy as np
from fastapi.testclient import TestClient

from backend import jobs, storage
from backend.examples import get_example
from backend.optimizer import optimize


def test_distinct_recorded_simulation_seeds_leave_physics_unchanged(tmp_path, monkeypatch):
    monkeypatch.setenv("WIRELESS_DATA_DIR", str(tmp_path))
    storage.reset_for_tests()
    jobs.reset_for_tests()
    from backend.app import app
    records, results = [], []
    try:
        with TestClient(app) as client:
            project = get_example("office")
            project["radioConfig"]["gridStepM"] = 20
            for seed in (0, 987654321):
                response = client.post("/api/simulations", json={"project": project, "seed": seed})
                assert response.status_code == 200
                job_id = response.json()["jobId"]
                until = time.monotonic() + 10
                while time.monotonic() < until:
                    job = client.get(f"/api/jobs/{job_id}").json()
                    if job["status"] not in {"queued", "running"}:
                        break
                    time.sleep(.01)
                assert job["status"] == "succeeded", job
                experiment_id = job["experimentId"]
                records.append(client.get(f"/api/experiments/{experiment_id}").json())
                results.append(client.get(f"/api/experiments/{experiment_id}/result").json())
        assert [record["seed"] for record in records] == [0, 987654321]
        assert records[0]["id"] != records[1]["id"]
        assert records[0]["inputSnapshot"] == records[1]["inputSnapshot"]
        assert results[0] == results[1]
    finally:
        jobs.reset_for_tests()
        storage.reset_for_tests()


def test_optimizer_is_independent_of_process_random_seed():
    project = get_example("office")
    project["radioConfig"]["gridStepM"] = 20
    settings = {"maxStations": 2, "maxEvaluations": 35, "timeLimitSeconds": 60,
                "coverageTarget": .95, "tolerance": 1e-9}
    python_state, numpy_state = random.getstate(), np.random.get_state()
    try:
        outputs = []
        for seed in (17, 9127):
            random.seed(seed)
            np.random.seed(seed)
            outputs.append(optimize(project, settings))
        assert outputs[0] == outputs[1]
    finally:
        random.setstate(python_state)
        np.random.set_state(numpy_state)
