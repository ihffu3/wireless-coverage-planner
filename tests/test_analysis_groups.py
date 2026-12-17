"""M6 immutable analysis groups, from real isolated simulation jobs."""
import copy
import json
import sqlite3
import time

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WIRELESS_DATA_DIR", str(tmp_path))
    from backend import jobs, storage
    jobs.reset_for_tests()
    storage.reset_for_tests()
    from backend.app import app
    with TestClient(app) as value:
        yield value
    jobs.reset_for_tests()
    storage.close_for_tests()


def project(client):
    value = client.get("/api/examples/office").json()
    value["scene"].update(widthM=11.0, heightM=7.0, buildings=[], stations=[], candidates=[])
    value["radioConfig"]["gridStepM"] = 4.0
    return value


def simulation(client, value):
    response = client.post("/api/simulations", json={"project": value})
    assert response.status_code == 200, response.text
    end = time.monotonic() + 5
    while time.monotonic() < end:
        job = client.get(f"/api/jobs/{response.json()['jobId']}").json()
        if job["status"] not in ("queued", "running"):
            assert job["status"] == "succeeded", job
            return client.get(f"/api/experiments/{job['experimentId']}").json()
        time.sleep(0.005)
    pytest.fail("synthetic analysis layer timed out")


def test_grid_groups_normalize_only_step_and_preserve_immutable_layer_hashes(client):
    coarse = project(client)
    fine = copy.deepcopy(coarse)
    fine["radioConfig"]["gridStepM"] = 2.0
    layers = [simulation(client, value) for value in (coarse, fine)]
    assert layers[0]["commonInputHash"] != layers[1]["commonInputHash"]
    original = [client.get(f"/api/experiments/{e['id']}").content for e in layers]
    response = client.post("/api/analysis-groups", json={"kind": "convergence", "experimentIds": [e["id"] for e in layers]})
    assert response.status_code == 200, response.text
    group = response.json()
    assert group["converged"] is True
    assert group["thresholds"] == {"coverageDifferencePp": 0.5, "validAreaDifferenceRatio": 0.005}
    assert [e["inputHash"] for e in group["layers"]] == [e["inputHash"] for e in layers]
    assert group["adjacentDifferences"][0]["coverageDifferencePp"] == 0.0
    assert group["adjacentDifferences"][0]["validAreaDifferenceRatio"] == 0.0
    assert client.get(f"/api/analysis-groups/{group['id']}").json() == group
    assert client.get(f"/api/analysis-groups/{group['id']}/export").json() == group
    summary = client.get("/api/analysis-groups").json()[0]
    assert summary["layerCount"] == 2 and "layers" not in summary
    assert [client.get(f"/api/experiments/{e['id']}").content for e in layers] == original


def test_height_group_is_comparison_not_a_convergence_claim(client):
    a, b = project(client), project(client)
    b["radioConfig"]["receiverHeightM"] = 4.0
    layers = [simulation(client, value) for value in (a, b)]
    response = client.post("/api/analysis-groups", json={"kind": "height", "experimentIds": [e["id"] for e in layers]})
    assert response.status_code == 200, response.text
    assert response.json()["converged"] is None
    assert [e["receiverHeightM"] for e in response.json()["layers"]] == [1.5, 4.0]


@pytest.mark.parametrize("change", ["stations", "threshold", "increasing", "same-step", "duplicate", "missing"])
def test_incompatible_or_repeated_layers_are_rejected(client, change):
    a, b = project(client), project(client)
    b["radioConfig"]["gridStepM"] = 2.0
    if change == "stations":
        b["scene"]["stations"] = client.get("/api/examples/office").json()["scene"]["stations"][:1]
        b["scene"]["stations"][0].update(x=5.0, y=3.0)
    if change == "threshold":
        b["radioConfig"]["rxThresholdDbm"] += 1
    if change == "increasing":
        b["radioConfig"]["gridStepM"] = 5.0
    if change == "same-step":
        b["radioConfig"]["gridStepM"] = 4.0
    layers = [simulation(client, value) for value in (a, b)]
    ids = [e["id"] for e in layers]
    if change == "duplicate":
        ids[1] = ids[0]
    if change == "missing":
        ids[1] = "does-not-exist"
    response = client.post("/api/analysis-groups", json={"kind": "convergence", "experimentIds": ids})
    assert response.status_code in (404, 422), response.text
    assert client.get("/api/analysis-groups").json() == []


def test_zero_valid_area_has_null_differences_and_is_not_converged(client):
    a = project(client)
    a["scene"]["buildings"] = [{"id": "mask-all", "name": "synthetic mask", "x": 5.5, "y": 3.5,
        "baseZ": 0.0, "widthM": 11.0, "depthM": 7.0, "heightM": 3.0, "yawDeg": 0.0, "obstructionLossDb": 10.0}]
    b = copy.deepcopy(a)
    b["radioConfig"]["gridStepM"] = 2.0
    layers = [simulation(client, value) for value in (a, b)]
    response = client.post("/api/analysis-groups", json={"kind": "convergence", "experimentIds": [e["id"] for e in layers]})
    assert response.status_code == 200, response.text
    group = response.json()
    assert group["converged"] is False
    difference = group["adjacentDifferences"][0]
    assert difference["coverageDifferencePp"] is None and difference["validAreaDifferenceRatio"] is None
    assert group["limitations"]


@pytest.mark.parametrize("payload", [
    {"kind": "convergence", "experimentIds": ["only-one"]},
    {"kind": "convergence", "experimentIds": ["a", "b"], "thresholds": {"coverageDifferencePp": True}},
    {"kind": "height", "experimentIds": ["a", "b"], "thresholds": {"validAreaDifferenceRatio": -1}},
])
def test_analysis_request_bounds_are_strict(client, payload):
    assert client.post("/api/analysis-groups", json=payload).status_code == 422


def test_analysis_record_writes_are_immutable_and_path_scoped(client):
    from backend import storage
    record = {"id": "record-one", "kind": "height", "createdAt": "2026-10-02T00:00:00Z", "payload": [1, 2]}
    storage.save_analysis_record("analysis-group", record["id"], record)
    with pytest.raises(ValueError):
        storage.save_analysis_record("analysis-group", record["id"], {**record, "payload": [9]})
    assert storage.get_analysis_record("analysis-group", record["id"]) == record
    with pytest.raises(ValueError):
        storage.save_analysis_record("analysis-group", "../outside", record)


def test_existing_database_is_backed_up_with_json_before_additive_schema(tmp_path, monkeypatch):
    from backend import storage
    storage.close_for_tests()
    monkeypatch.setenv("WIRELESS_DATA_DIR", str(tmp_path))
    (tmp_path / "projects").mkdir()
    (tmp_path / "projects" / "legacy.json").write_text('{"original":true}', encoding="utf-8")
    with sqlite3.connect(tmp_path / "wireless.sqlite3") as conn:
        conn.execute("CREATE TABLE projects(id TEXT PRIMARY KEY, revision INTEGER, file TEXT, created_at TEXT, updated_at TEXT)")
        conn.execute("INSERT INTO projects VALUES('old',0,'projects/legacy.json','old','old')")
    storage.initialize()
    backups = list((tmp_path / "migration-backups").glob("pre-analysis-*"))
    assert len(backups) == 1
    backup = backups[0]
    with sqlite3.connect(backup / "wireless.sqlite3") as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 1
        assert not conn.execute("SELECT name FROM sqlite_master WHERE name='analysis_records'").fetchone()
    assert json.loads((backup / "projects/legacy.json").read_text()) == {"original": True}
    storage.close_for_tests()
